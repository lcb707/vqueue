"""
Locust 부하 테스트 스크립트 (기능명세서 §3, §11.8)

시나리오:
  1. POST /api/queue/enqueue/  – 입장 대기 요청 → job_id 저장
  2. GET  /api/queue/status/{job_id}/  – 상태 폴링 (2초 간격, 최대 60초)
  3. status가 invited면 POST /api/queue/claim/{job_id}/ 호출
  4. active 상태에서 heartbeat 후 complete

목표 (기능명세서 §11.8):
  - 5,000 동시 사용자, spawn rate 100/s
  - enqueue 및 status 폴링의 응답시간·오류율 모니터링

실행 예시:
  locust -f locustfile.py --host=http://localhost \
         --users=5000 --spawn-rate=100 \
         --run-time=120s --headless
"""

import time
import logging

from locust import HttpUser, task, between, events

logger = logging.getLogger(__name__)

POLL_INTERVAL = 2       # 초
MAX_POLL_SECONDS = 60   # 폴링 최대 대기 시간


class QueueUser(HttpUser):
    """
    가상 사용자: 대기열 입장 → 상태 폴링 → 결과 확인 시나리오
    wait_time: 각 태스크 사이 0.5~2초 대기 (실제 사용자 패턴 모사)
    """

    wait_time = between(0.5, 2)

    @task
    def full_queue_flow(self):
        # ── 1. 입장 대기 요청 ──
        with self.client.post(
            "/api/queue/enqueue/",
            json={},
            name="enqueue",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"enqueue 실패: {resp.status_code} {resp.text[:200]}")
                return
            try:
                data = resp.json()
                job_id = data.get("job_id")
            except Exception as exc:
                resp.failure(f"enqueue 응답 파싱 실패: {exc}")
                return
            resp.success()

        if not job_id:
            return

        # ── 2. 상태 폴링 ──
        start = time.time()
        poll_count = 0

        while time.time() - start < MAX_POLL_SECONDS:
            time.sleep(POLL_INTERVAL)
            poll_count += 1

            with self.client.get(
                f"/api/queue/status/{job_id}/",
                name="status_poll",
                catch_response=True,
            ) as status_resp:
                if status_resp.status_code == 404:
                    status_resp.failure("Job 만료 또는 없음")
                    return

                if status_resp.status_code != 200:
                    status_resp.failure(
                        f"status 조회 실패: {status_resp.status_code}"
                    )
                    continue

                try:
                    status_data = status_resp.json()
                except Exception as exc:
                    status_resp.failure(f"status 응답 파싱 실패: {exc}")
                    continue

                job_status = status_data.get("status", "")
                status_resp.success()

                # ── 3. 종료 조건 ──
                if job_status == "invited":
                    with self.client.post(
                        f"/api/queue/claim/{job_id}/",
                        name="claim",
                        catch_response=True,
                    ) as claim_resp:
                        if claim_resp.status_code in (200, 201):
                            claim_resp.success()
                        else:
                            claim_resp.failure(
                                f"claim 실패: {claim_resp.status_code}"
                            )
                    continue

                if job_status == "active":
                    # active 유지 확인 heartbeat
                    with self.client.post(
                        f"/api/queue/heartbeat/{job_id}/",
                        name="heartbeat",
                        catch_response=True,
                    ) as hb_resp:
                        if hb_resp.status_code in (200, 204):
                            hb_resp.success()
                        else:
                            hb_resp.failure(
                                f"heartbeat 실패: {hb_resp.status_code}"
                            )

                    # 완료 처리
                    with self.client.post(
                        f"/api/queue/complete/{job_id}/",
                        name="complete",
                        catch_response=True,
                    ) as complete_resp:
                        if complete_resp.status_code in (200, 204):
                            complete_resp.success()
                        else:
                            complete_resp.failure(
                                f"complete 실패: {complete_resp.status_code}"
                            )
                    return

                if job_status == "completed":
                    return

                if job_status in ("expired", "cancelled"):
                    # 실패 흐름 기록 (시스템 이슈가 아닌 TTL/취소)
                    logger.warning("job %s 종료 상태: %s", job_id, job_status)
                    return

        # ── 타임아웃 ──
        # 폴링 최대 시간을 넘겼을 때 별도 실패 이벤트 발행
        self.environment.events.request.fire(
            request_type="POLL_TIMEOUT",
            name="queue_timeout",
            response_time=(time.time() - start) * 1000,
            response_length=0,
            exception=TimeoutError(f"job {job_id} 폴링 {MAX_POLL_SECONDS}초 초과"),
            context={},
        )


class StatsChecker(HttpUser):
    """
    관리/모니터링용 사용자: 대기열 통계를 주기적으로 확인.
    부하 테스트 중 실시간 모니터링 가능 여부 검증 (기능명세서 §3.2).
    """

    wait_time = between(5, 10)
    weight = 1  # 전체 사용자 중 소수만 통계 조회

    @task
    def check_stats(self):
        with self.client.get(
            "/api/queue/stats/",
            name="stats",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"stats 실패: {resp.status_code}")


# ──────────────────────────────────────────────
# 커스텀 이벤트 훅 – 테스트 시작/종료 요약 출력
# ──────────────────────────────────────────────

@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    logger.info(
        "부하 테스트 시작 – 목표: %d 사용자",
        environment.runner.target_user_count if environment.runner else 0,
    )


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    stats = environment.runner.stats if environment.runner else None
    if stats:
        total = stats.total
        logger.info(
            "부하 테스트 종료 – 총요청: %d / 실패: %d / 평균응답: %.0fms / RPS: %.1f",
            total.num_requests,
            total.num_failures,
            total.avg_response_time,
            total.current_rps,
        )
