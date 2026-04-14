"""
백그라운드 워커 (실서비스 유사 1차 구현)

책임:
  1. admission_loop – 토큰 버킷 + capacity gate 기반 waiting -> invited 전환
  2. cleanup_loop   – waiting/invited/active TTL 만료 정리
"""

import logging
import threading
import time
from datetime import datetime, timezone

import redis as redis_lib
from django.conf import settings

from .queue_service import (
    WAITING_QUEUE,
    INVITED_QUEUE,
    ACTIVE_SESSIONS,
    JOB_PREFIX,
    ADMISSION_BUCKET,
    _get_redis,
    _now_iso,
    _ts,
    _get_max_active_sessions,
    _get_admit_rate_per_sec,
)

logger = logging.getLogger(__name__)

ADMISSION_INTERVAL = 1.0  # 초: 입장 스케줄러 루프 주기
CLEANUP_INTERVAL = 5.0    # 초: 만료 정리 루프 주기


# ──────────────────────────────────────────────
# 루프 함수 (각각 별도 스레드에서 실행)
# ──────────────────────────────────────────────

def admission_loop(r: redis_lib.Redis) -> None:
    """
    토큰 버킷 + 활성 세션 여유를 함께 고려해 waiting -> invited 전환.
    """
    logger.info("admission_loop 시작")
    while True:
        try:
            _admit_waiting_jobs(r)
        except Exception:
            logger.exception("admission_loop 오류 – 계속 실행")
        time.sleep(ADMISSION_INTERVAL)


def cleanup_loop(r: redis_lib.Redis) -> None:
    """만료 TTL을 초과한 waiting/invited/active Job을 expired로 전환한다."""
    logger.info("cleanup_loop 시작")
    while True:
        try:
            _cleanup_expired(r)
        except Exception:
            logger.exception("cleanup_loop 오류 – 계속 실행")
        time.sleep(CLEANUP_INTERVAL)


# ──────────────────────────────────────────────
# 핵심 로직
# ──────────────────────────────────────────────

def _admit_waiting_jobs(r: redis_lib.Redis) -> None:
    """
    waiting -> invited 전환 수를 아래로 제한한다:
    1) token bucket 잔량
    2) invited backlog 상한(= active 세션 여유 + 버퍼)
    3) waiting 길이
    """
    now_ts = _ts()
    rate = _get_admit_rate_per_sec(r)
    max_active = _get_max_active_sessions(r)
    active_count = int(r.zcard(ACTIVE_SESSIONS))
    invited_count = int(r.zcard(INVITED_QUEUE))
    slots_available = max(0, max_active - active_count)

    # 핵심 보호 로직:
    # invited를 무제한으로 쌓지 않고 "active 여유 + 버퍼"만 허용한다.
    invited_buffer = max(0, int(getattr(settings, "INVITED_BUFFER_SLOTS", 2)))
    invited_limit = slots_available + invited_buffer
    invited_headroom = max(0, invited_limit - invited_count)

    if invited_headroom <= 0:
        return

    tokens = _refill_and_get_tokens(r, now_ts, rate)
    admit_count = min(int(tokens), invited_headroom, int(r.zcard(WAITING_QUEUE)))
    if admit_count <= 0:
        return

    # FIFO 보장: score(enqueue 타임스탬프) 오름차순 상위 admit_count
    to_admit = r.zrange(WAITING_QUEUE, 0, admit_count - 1)
    if not to_admit:
        return

    now_iso = _now_iso()
    invited_ttl = settings.INVITED_TTL_SECONDS

    for job_id in to_admit:
        invited_expire_ts = now_ts + invited_ttl
        invited_expires_at = datetime.fromtimestamp(invited_expire_ts, tz=timezone.utc).isoformat()

        # 전환: waiting 제거 → invited 추가 → hash 갱신
        pipe = r.pipeline()
        pipe.zrem(WAITING_QUEUE, job_id)
        pipe.zadd(INVITED_QUEUE, {job_id: invited_expire_ts})
        pipe.hset(
            f"{JOB_PREFIX}{job_id}",
            mapping={
                "status": "invited",
                "invited_at": now_iso,
                "expires_at": invited_expires_at,
            },
        )
        pipe.execute()
        logger.debug("invited job_id=%s", job_id)

    # 토큰 차감
    _consume_tokens(r, len(to_admit), now_ts)


def _cleanup_expired(r: redis_lib.Redis) -> None:
    """
    TTL 초과 Job을 expired로 전환한다.
    - waiting: enqueue 시각 기준
    - invited: invited 만료 시각 기준 (INVITED_QUEUE score)
    - active : active 만료 시각 기준 (ACTIVE_SESSIONS score)
    """
    now_ts = _ts()

    # ── waiting TTL 만료 ──
    ttl_waiting = settings.JOB_TTL_WAITING_SECONDS
    cutoff_waiting = now_ts - ttl_waiting
    expired_waiting = r.zrangebyscore(WAITING_QUEUE, "-inf", cutoff_waiting)
    for job_id in expired_waiting:
        pipe = r.pipeline()
        pipe.zrem(WAITING_QUEUE, job_id)
        pipe.hset(f"{JOB_PREFIX}{job_id}", "status", "expired")
        pipe.execute()
        logger.info("waiting 만료 job_id=%s", job_id)

    # ── invited TTL 만료 (INVITED_QUEUE score 기준) ──
    expired_invited = r.zrangebyscore(INVITED_QUEUE, "-inf", now_ts)
    for job_id in expired_invited:
        pipe = r.pipeline()
        pipe.zrem(INVITED_QUEUE, job_id)
        pipe.hset(f"{JOB_PREFIX}{job_id}", "status", "expired")
        pipe.execute()
        logger.info("invited 만료 job_id=%s", job_id)

    # ── active TTL 만료 (ACTIVE_SESSIONS score 기준) ──
    expired_active = r.zrangebyscore(ACTIVE_SESSIONS, "-inf", now_ts)
    for job_id in expired_active:
        pipe = r.pipeline()
        pipe.zrem(ACTIVE_SESSIONS, job_id)
        pipe.hset(f"{JOB_PREFIX}{job_id}", "status", "expired")
        pipe.execute()
        logger.info("active 만료 job_id=%s", job_id)


def _refill_and_get_tokens(r: redis_lib.Redis, now_ts: float, rate: int) -> float:
    """
    토큰 버킷 refill 후 현재 토큰 수를 반환.
    버킷 최대치는 rate * 5 (최대 5초 버스트).
    """
    bucket = r.hgetall(ADMISSION_BUCKET)
    last_refill_ts = float(bucket.get("last_refill_ts", now_ts))
    tokens = float(bucket.get("tokens", rate))
    capacity = float(max(1, rate * 5))

    elapsed = max(0.0, now_ts - last_refill_ts)
    refill = elapsed * rate
    tokens = min(capacity, tokens + refill)

    pipe = r.pipeline()
    pipe.hset(
        ADMISSION_BUCKET,
        mapping={
            "tokens": f"{tokens:.6f}",
            "last_refill_ts": f"{now_ts:.6f}",
        },
    )
    pipe.execute()
    return tokens


def _consume_tokens(r: redis_lib.Redis, amount: int, now_ts: float) -> None:
    bucket = r.hgetall(ADMISSION_BUCKET)
    tokens = float(bucket.get("tokens", "0"))
    tokens = max(0.0, tokens - amount)
    r.hset(
        ADMISSION_BUCKET,
        mapping={
            "tokens": f"{tokens:.6f}",
            "last_refill_ts": f"{now_ts:.6f}",
        },
    )


# ──────────────────────────────────────────────
# 워커 진입점
# ──────────────────────────────────────────────

def run() -> None:
    """
    세 개의 루프를 스레드로 실행한다.
    각 루프는 독립적으로 예외를 처리하므로 하나가 실패해도 나머지가 유지된다.
    """
    r = _get_redis()
    logger.info(
        "워커 시작 (MAX_ACTIVE_SESSIONS=%d, ADMIT_RATE_PER_SEC=%d, INVITED_BUFFER_SLOTS=%d)",
        _get_max_active_sessions(r),
        _get_admit_rate_per_sec(r),
        max(0, int(getattr(settings, "INVITED_BUFFER_SLOTS", 2))),
    )

    threads = [
        threading.Thread(target=admission_loop, args=(r,), daemon=True, name="admission"),
        threading.Thread(target=cleanup_loop, args=(r,), daemon=True, name="cleanup"),
    ]

    for t in threads:
        t.start()

    for t in threads:
        t.join()
