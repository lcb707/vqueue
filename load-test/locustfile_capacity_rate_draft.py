"""
Capacity Gate + Rate Gate 검증용 Locust 초안

이 스크립트는 설계안(실서비스_유사_대기열_설계안.md) 기준의 엔드포인트를 가정한다.
현재 코드베이스에 없는 API가 포함되어 있으므로 "초안(draft)"으로 사용한다.

가정 API:
  POST /api/queue/enqueue/
  GET  /api/queue/status/{job_id}/
  POST /api/queue/claim/{job_id}/        # 설계안 신규
  POST /api/queue/heartbeat/{job_id}/    # 설계안 신규
  POST /api/queue/complete/{job_id}/     # 설계안 신규
  GET  /api/queue/stats/

목표:
  1) active_count 포화 시 new_active_per_sec가 멈추는지 확인
  2) 일부 슬롯 회수 후 입장이 다시 재개되는지 확인
"""

from __future__ import annotations

import os
import time
import random
import logging
from dataclasses import dataclass
from collections import deque
from typing import Optional

from gevent import spawn, sleep
from gevent.lock import Semaphore
from locust import HttpUser, task, between, events

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# 환경 변수 (필요 시 조정)
# ──────────────────────────────────────────────
STATUS_POLL_INTERVAL = float(os.getenv("LT_STATUS_POLL_INTERVAL", "1.0"))
MAX_WAIT_FOR_INVITE_SEC = int(os.getenv("LT_MAX_WAIT_FOR_INVITE_SEC", "180"))
HEARTBEAT_INTERVAL = float(os.getenv("LT_HEARTBEAT_INTERVAL", "10"))
STICKY_HOLD_SECONDS = int(os.getenv("LT_STICKY_HOLD_SECONDS", "300"))
NORMAL_ACTIVE_SECONDS_MIN = int(os.getenv("LT_NORMAL_ACTIVE_SECONDS_MIN", "15"))
NORMAL_ACTIVE_SECONDS_MAX = int(os.getenv("LT_NORMAL_ACTIVE_SECONDS_MAX", "40"))

# 모니터링용 샘플 윈도우 (초)
RATE_WINDOW_SEC = int(os.getenv("LT_RATE_WINDOW_SEC", "60"))


# ──────────────────────────────────────────────
# 공통 유틸
# ──────────────────────────────────────────────
@dataclass
class QueueStatus:
    job_id: str
    status: str
    position: Optional[int]
    total_waiting: Optional[int]


def parse_status(payload: dict) -> QueueStatus:
    return QueueStatus(
        job_id=str(payload.get("job_id", "")),
        status=str(payload.get("status", "")),
        position=payload.get("position"),
        total_waiting=payload.get("total_waiting"),
    )


class Counters:
    """초당 입장/완료 추이를 계산하기 위한 카운터."""

    def __init__(self) -> None:
        self._lock = Semaphore()
        self.active_now = 0
        self.invited_events: deque[float] = deque()
        self.active_events: deque[float] = deque()
        self.completed_events: deque[float] = deque()
        self.expired_events: deque[float] = deque()

    def _trim(self, dq: deque[float], now: float) -> None:
        cutoff = now - RATE_WINDOW_SEC
        while dq and dq[0] < cutoff:
            dq.popleft()

    def mark_invited(self) -> None:
        now = time.time()
        with self._lock:
            self.invited_events.append(now)
            self._trim(self.invited_events, now)

    def mark_active(self) -> None:
        now = time.time()
        with self._lock:
            self.active_now += 1
            self.active_events.append(now)
            self._trim(self.active_events, now)

    def mark_completed(self) -> None:
        now = time.time()
        with self._lock:
            self.active_now = max(0, self.active_now - 1)
            self.completed_events.append(now)
            self._trim(self.completed_events, now)

    def mark_expired_or_cancelled(self) -> None:
        now = time.time()
        with self._lock:
            self.active_now = max(0, self.active_now - 1)
            self.expired_events.append(now)
            self._trim(self.expired_events, now)

    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            self._trim(self.invited_events, now)
            self._trim(self.active_events, now)
            self._trim(self.completed_events, now)
            self._trim(self.expired_events, now)
            window = max(1, RATE_WINDOW_SEC)
            return {
                "active_now": self.active_now,
                "new_invited_per_sec": len(self.invited_events) / window,
                "new_active_per_sec": len(self.active_events) / window,
                "completed_per_sec": len(self.completed_events) / window,
                "expired_per_sec": len(self.expired_events) / window,
            }


COUNTERS = Counters()


def enqueue_job(user: HttpUser) -> Optional[str]:
    with user.client.post("/api/queue/enqueue/", json={}, name="enqueue", catch_response=True) as resp:
        if resp.status_code != 201:
            resp.failure(f"enqueue 실패: {resp.status_code}")
            return None
        try:
            payload = resp.json()
            job_id = payload["job_id"]
        except Exception as exc:
            resp.failure(f"enqueue 파싱 실패: {exc}")
            return None
        resp.success()
        return job_id


def get_status(user: HttpUser, job_id: str) -> Optional[QueueStatus]:
    with user.client.get(f"/api/queue/status/{job_id}/", name="status_poll", catch_response=True) as resp:
        if resp.status_code != 200:
            resp.failure(f"status 실패: {resp.status_code}")
            return None
        try:
            status = parse_status(resp.json())
        except Exception as exc:
            resp.failure(f"status 파싱 실패: {exc}")
            return None
        resp.success()
        return status


def claim(user: HttpUser, job_id: str) -> bool:
    # 설계안 신규 API
    with user.client.post(f"/api/queue/claim/{job_id}/", json={}, name="claim", catch_response=True) as resp:
        if resp.status_code in (200, 201):
            resp.success()
            return True
        resp.failure(f"claim 실패: {resp.status_code}")
        return False


def heartbeat(user: HttpUser, job_id: str) -> bool:
    # 설계안 신규 API
    with user.client.post(
        f"/api/queue/heartbeat/{job_id}/",
        json={},
        name="heartbeat",
        catch_response=True,
    ) as resp:
        if resp.status_code in (200, 204):
            resp.success()
            return True
        resp.failure(f"heartbeat 실패: {resp.status_code}")
        return False


def complete(user: HttpUser, job_id: str) -> bool:
    # 설계안 신규 API
    with user.client.post(
        f"/api/queue/complete/{job_id}/",
        json={},
        name="complete",
        catch_response=True,
    ) as resp:
        if resp.status_code in (200, 204):
            resp.success()
            return True
        resp.failure(f"complete 실패: {resp.status_code}")
        return False


def wait_until_invited_or_active(user: HttpUser, job_id: str) -> Optional[str]:
    """waiting 상태에서 invited/active/completed/expired 중 하나가 될 때까지 폴링."""
    started = time.time()
    last_status = "unknown"

    while time.time() - started < MAX_WAIT_FOR_INVITE_SEC:
        status = get_status(user, job_id)
        if status is None:
            sleep(STATUS_POLL_INTERVAL)
            continue

        last_status = status.status
        if status.status == "invited":
            COUNTERS.mark_invited()
            return "invited"
        if status.status == "active":
            return "active"
        if status.status in ("completed", "expired", "cancelled"):
            return status.status

        sleep(STATUS_POLL_INTERVAL)

    # 초대가 안 온 경우 커스텀 실패 이벤트
    user.environment.events.request.fire(
        request_type="QUEUE_TIMEOUT",
        name="wait_invite_timeout",
        response_time=(time.time() - started) * 1000,
        response_length=0,
        exception=TimeoutError(
            f"job={job_id} invited 대기 {MAX_WAIT_FOR_INVITE_SEC}s 초과 (last={last_status})"
        ),
        context={},
    )
    return None


# ──────────────────────────────────────────────
# 사용자 타입 1: StickyActiveUser
# active 슬롯을 오래 점유해 포화 상태를 만들기 위한 사용자
# ──────────────────────────────────────────────
class StickyActiveUser(HttpUser):
    wait_time = between(0.5, 1.5)
    weight = int(os.getenv("LT_WEIGHT_STICKY", "4"))

    @task
    def sticky_flow(self):
        job_id = enqueue_job(self)
        if not job_id:
            return

        terminal = wait_until_invited_or_active(self, job_id)
        if terminal in (None, "completed", "expired", "cancelled"):
            return

        # invited -> active 전환
        if terminal == "invited":
            if not claim(self, job_id):
                return
            COUNTERS.mark_active()
        elif terminal == "active":
            COUNTERS.mark_active()

        # 오래 유지(포화 유도)
        started = time.time()
        while time.time() - started < STICKY_HOLD_SECONDS:
            ok = heartbeat(self, job_id)
            if not ok:
                break
            sleep(HEARTBEAT_INTERVAL)

        # 포화 해제 구간을 위해 일부는 complete 호출
        if complete(self, job_id):
            COUNTERS.mark_completed()
        else:
            COUNTERS.mark_expired_or_cancelled()


# ──────────────────────────────────────────────
# 사용자 타입 2: NormalFlowUser
# 일반 사용자 흐름으로 정상 처리율을 관찰
# ──────────────────────────────────────────────
class NormalFlowUser(HttpUser):
    wait_time = between(0.2, 1.0)
    weight = int(os.getenv("LT_WEIGHT_NORMAL", "6"))

    @task
    def normal_flow(self):
        job_id = enqueue_job(self)
        if not job_id:
            return

        terminal = wait_until_invited_or_active(self, job_id)
        if terminal in (None, "completed", "expired", "cancelled"):
            return

        if terminal == "invited":
            if not claim(self, job_id):
                return
            COUNTERS.mark_active()
        elif terminal == "active":
            COUNTERS.mark_active()

        # 정상 사용자: 짧은 활동 후 complete
        active_time = random.randint(NORMAL_ACTIVE_SECONDS_MIN, NORMAL_ACTIVE_SECONDS_MAX)
        started = time.time()
        while time.time() - started < active_time:
            ok = heartbeat(self, job_id)
            if not ok:
                break
            sleep(HEARTBEAT_INTERVAL)

        if complete(self, job_id):
            COUNTERS.mark_completed()
        else:
            COUNTERS.mark_expired_or_cancelled()


# ──────────────────────────────────────────────
# 보조 사용자: stats 조회
# ──────────────────────────────────────────────
class StatsObserver(HttpUser):
    wait_time = between(2, 5)
    weight = int(os.getenv("LT_WEIGHT_OBSERVER", "1"))

    @task
    def observe(self):
        with self.client.get("/api/queue/stats/", name="stats", catch_response=True) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"stats 실패: {resp.status_code}")


# ──────────────────────────────────────────────
# 테스트 라이프사이클 로그
# ──────────────────────────────────────────────
def _monitor_loop(env):
    """5초마다 핵심 카운터를 로그로 출력."""
    while True:
        snap = COUNTERS.snapshot()
        logger.info(
            "[rate-monitor] active_now=%d invited/s=%.2f active/s=%.2f completed/s=%.2f expired/s=%.2f",
            snap["active_now"],
            snap["new_invited_per_sec"],
            snap["new_active_per_sec"],
            snap["completed_per_sec"],
            snap["expired_per_sec"],
        )
        sleep(5)


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    logger.info(
        "capacity-rate draft test start users=%s",
        environment.runner.target_user_count if environment.runner else "unknown",
    )
    spawn(_monitor_loop, environment)


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    snap = COUNTERS.snapshot()
    logger.info(
        "capacity-rate draft test stop active_now=%d invited/s=%.2f active/s=%.2f completed/s=%.2f",
        snap["active_now"],
        snap["new_invited_per_sec"],
        snap["new_active_per_sec"],
        snap["completed_per_sec"],
    )

