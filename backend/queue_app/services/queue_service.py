"""
가상 대기열 핵심 서비스 (실서비스 유사 설계안 1차 구현)

Redis 자료구조:
  queue:waiting          ZSET  {job_id: enqueue_timestamp}      – 선착순 대기열
  queue:invited          ZSET  {job_id: invited_expire_ts}      – 입장권 발급 후 만료 관리
  sessions:active        ZSET  {job_id: active_expire_ts}       – 활성 세션(슬롯 점유)
  job:{job_id}           HASH  – Job 상태/메타
  bucket:admission       HASH  {tokens,last_refill_ts}          – 초당 입장 제어 토큰 버킷
"""

import time
import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

import redis as redis_lib
from django.conf import settings

logger = logging.getLogger(__name__)

# Redis 키 상수
WAITING_QUEUE = "queue:waiting"
INVITED_QUEUE = "queue:invited"
ACTIVE_SESSIONS = "sessions:active"
JOB_PREFIX = "job:"
CFG_MAX_ACTIVE_SESSIONS = "config:max_active_sessions"
CFG_ADMIT_RATE_PER_SEC = "config:admit_rate_per_sec"
ADMISSION_BUCKET = "bucket:admission"


def _get_redis() -> redis_lib.Redis:
    return redis_lib.from_url(settings.REDIS_URL, decode_responses=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ts() -> float:
    return time.time()


# ──────────────────────────────────────────────
# Public API (views.py 에서 호출)
# ──────────────────────────────────────────────

def enqueue() -> dict:
    """
    새 Job을 대기열에 추가한다 (기능명세서 §1, §4, §11.1).
    - 요청 도착 순서대로 ZSET에 추가 (score = 현재 타임스탬프)
    - 고유 Job ID(UUID4) 부여
    - 즉시 표준 상태 모델 반환 (Non-blocking)
    """
    r = _get_redis()
    job_id = str(uuid.uuid4())
    now_ts = _ts()
    now_iso = _now_iso()

    pipe = r.pipeline()
    pipe.zadd(WAITING_QUEUE, {job_id: now_ts})
    pipe.hset(
        f"{JOB_PREFIX}{job_id}",
        mapping={
            "status": "waiting",
            "enqueued_at": now_iso,
            "invited_at": "",
            "active_at": "",
            "completed_at": "",
            "expires_at": "",
        },
    )
    pipe.execute()

    return _build_status_response(r, job_id)


def get_status(job_id: str) -> Optional[dict]:
    """
    Job 상태를 조회한다 (기능명세서 §4, §5, §11.2).
    Job이 없거나 만료되면 None 반환.
    """
    r = _get_redis()
    job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None
    return _build_status_response(r, job_id, job)


def cancel(job_id: str) -> Optional[dict]:
    """
    대기 중인 Job을 취소한다 (기능명세서 §11.3 상태 전이).
    waiting/invited/active 상태에서 취소 가능.
    """
    r = _get_redis()
    job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None

    status = job.get("status", "")
    if status in ("completed", "expired", "cancelled"):
        return {"job_id": job_id, "status": status, "error": "invalid_state"}

    pipe = r.pipeline()
    pipe.zrem(WAITING_QUEUE, job_id)
    pipe.zrem(INVITED_QUEUE, job_id)
    pipe.zrem(ACTIVE_SESSIONS, job_id)
    pipe.hset(f"{JOB_PREFIX}{job_id}", "status", "cancelled")
    pipe.execute()

    return {"job_id": job_id, "status": "cancelled"}


def claim(job_id: str) -> Optional[dict]:
    """
    invited 상태 Job을 active로 전환한다.
    """
    r = _get_redis()
    job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None

    status = job.get("status", "")
    if status != "invited":
        return {"job_id": job_id, "status": status, "error": "invalid_state"}

    invited_expire_ts = r.zscore(INVITED_QUEUE, job_id)
    now_ts = _ts()
    if invited_expire_ts is None or now_ts > float(invited_expire_ts):
        pipe = r.pipeline()
        pipe.zrem(INVITED_QUEUE, job_id)
        pipe.hset(f"{JOB_PREFIX}{job_id}", "status", "expired")
        pipe.execute()
        return {"job_id": job_id, "status": "expired", "error": "expired"}

    max_active = _get_max_active_sessions(r)
    active_count = r.zcard(ACTIVE_SESSIONS)
    if active_count >= max_active:
        return {"job_id": job_id, "status": "invited", "error": "capacity_full"}

    now_iso = _now_iso()
    active_expire_ts = now_ts + settings.ACTIVE_TTL_SECONDS
    expires_at = datetime.fromtimestamp(active_expire_ts, tz=timezone.utc).isoformat()

    pipe = r.pipeline()
    pipe.zrem(INVITED_QUEUE, job_id)
    pipe.zadd(ACTIVE_SESSIONS, {job_id: active_expire_ts})
    pipe.hset(
        f"{JOB_PREFIX}{job_id}",
        mapping={
            "status": "active",
            "active_at": now_iso,
            "expires_at": expires_at,
        },
    )
    pipe.execute()
    return _build_status_response(r, job_id)


def heartbeat(job_id: str) -> Optional[dict]:
    """
    active 세션의 만료시간을 연장한다.
    """
    r = _get_redis()
    job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None
    if job.get("status") != "active":
        return {"job_id": job_id, "status": job.get("status", ""), "error": "invalid_state"}

    now_ts = _ts()
    active_expire_ts = now_ts + settings.ACTIVE_TTL_SECONDS
    expires_at = datetime.fromtimestamp(active_expire_ts, tz=timezone.utc).isoformat()

    pipe = r.pipeline()
    pipe.zadd(ACTIVE_SESSIONS, {job_id: active_expire_ts})
    pipe.hset(f"{JOB_PREFIX}{job_id}", mapping={"expires_at": expires_at})
    pipe.execute()
    return _build_status_response(r, job_id)


def complete(job_id: str) -> Optional[dict]:
    """
    active 세션을 완료로 전환하고 슬롯을 반환한다.
    """
    r = _get_redis()
    job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None
    if job.get("status") != "active":
        return {"job_id": job_id, "status": job.get("status", ""), "error": "invalid_state"}

    pipe = r.pipeline()
    pipe.zrem(ACTIVE_SESSIONS, job_id)
    pipe.hset(
        f"{JOB_PREFIX}{job_id}",
        mapping={"status": "completed", "completed_at": _now_iso()},
    )
    pipe.execute()
    return _build_status_response(r, job_id)


def get_stats() -> dict:
    """
    대기열 모니터링 통계 반환 (기능명세서 §11.1, §10.1).
    """
    r = _get_redis()
    max_active = _get_max_active_sessions(r)
    admit_rate = _get_admit_rate_per_sec(r)
    total_waiting = r.zcard(WAITING_QUEUE)
    total_invited = r.zcard(INVITED_QUEUE)
    total_active = r.zcard(ACTIVE_SESSIONS)

    return {
        "total_waiting": total_waiting,
        "total_invited": total_invited,
        "total_active": total_active,
        "max_active_sessions": max_active,
        "admit_rate_per_sec": admit_rate,
        "available_slots": max(0, max_active - total_active),
    }


# ──────────────────────────────────────────────
# 내부 헬퍼
# ──────────────────────────────────────────────

def _build_status_response(r: redis_lib.Redis, job_id: str, job: Optional[dict] = None) -> dict:
    """표준 상태 모델(기능명세서 §11.2, §8.3.3)을 구성해 반환한다."""
    if job is None:
        job = r.hgetall(f"{JOB_PREFIX}{job_id}")
    if not job:
        return None

    status = job.get("status", "waiting")
    position = None
    total_waiting = int(r.zcard(WAITING_QUEUE))
    eta_seconds = None
    expires_at = job.get("expires_at") or None
    poll_ms = settings.RECOMMENDED_POLL_INTERVAL_MS
    claim_available = False

    if status == "waiting":
        rank = r.zrank(WAITING_QUEUE, job_id)
        if rank is not None:
            position = rank + 1
            admit_rate = max(1, _get_admit_rate_per_sec(r))
            # 속도 기반 ETA: 내 앞 인원 / 입장속도
            eta_seconds = max(0, int(position / admit_rate))
    elif status == "invited":
        claim_available = True

    return {
        "job_id": job_id,
        "status": status,
        "position": position,
        "total_waiting": total_waiting,
        "eta_seconds": eta_seconds,
        "recommended_poll_interval_ms": poll_ms,
        "expires_at": expires_at if expires_at else None,
        "claim_available": claim_available,
        "last_updated_at": _now_iso(),
    }


def _get_max_active_sessions(r: redis_lib.Redis) -> int:
    val = r.get(CFG_MAX_ACTIVE_SESSIONS)
    if val is not None:
        try:
            return int(val)
        except ValueError:
            pass
    return settings.MAX_ACTIVE_SESSIONS


def _get_admit_rate_per_sec(r: redis_lib.Redis) -> int:
    val = r.get(CFG_ADMIT_RATE_PER_SEC)
    if val is not None:
        try:
            return max(1, int(val))
        except ValueError:
            pass
    return max(1, settings.ADMIT_RATE_PER_SEC)
