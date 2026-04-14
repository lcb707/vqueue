# 동시 접속 제어를 위한 가상 대기열 시스템

## 아키텍처 개요

```
[사용자] → Nginx(80) → ┬─ /api/* → backend(DRF/Gunicorn)
                       └─ /*     → frontend(Next.js)
                                       ↕ Redis
                                    worker(admission/cleanup)
```

## 빠른 시작

```bash
# 1. 환경변수 복사 (선택)
cp .env.example .env

# 2. 빌드 및 실행
docker compose up --build

# 3. 브라우저에서 확인
open http://localhost
```

## 서비스 구성 (기능명세서 §11.7)

| 서비스 | 역할 | 포트 |
|---|---|---|
| nginx | 리버스 프록시 | 80 (외부) |
| backend | Django DRF + Gunicorn 4 workers | 8000 (내부) |
| worker | 입장허용/만료 워커 | – |
| frontend | Next.js | 3000 (내부) |
| redis | 큐·상태 저장소 | 6379 (내부) |

## 환경 변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `MAX_ACTIVE_SESSIONS` | 10 | 활성 세션 상한 (Capacity Gate) |
| `ADMIT_RATE_PER_SEC` | 5 | 초당 입장 허용 수 (Rate Gate) |
| `INVITED_BUFFER_SLOTS` | 2 | invited 과적재 방지 버퍼 (`active 여유 + 버퍼`까지만 invited 발급) |
| `INVITED_TTL_SECONDS` | 45 | invited 상태 유지 시간 |
| `ACTIVE_TTL_SECONDS` | 300 | active 상태 유지 시간 |
| `JOB_TTL_WAITING_SECONDS` | 1800 | 대기 만료 TTL (30분) |
| `RECOMMENDED_POLL_INTERVAL_MS` | 2000 | 클라이언트 권장 폴링 주기 |

## API 엔드포인트 (기능명세서 §11.1)

```
POST   /api/queue/enqueue/          입장 대기 요청
GET    /api/queue/status/{job_id}/  Job 상태 조회 (폴링 대상)
POST   /api/queue/claim/{job_id}/   invited -> active 전환
POST   /api/queue/heartbeat/{job_id}/ active 세션 TTL 연장
POST   /api/queue/complete/{job_id}/  active 세션 완료
DELETE /api/queue/cancel/{job_id}/  취소/이탈
GET    /api/queue/stats/            대기열 통계
```

## 부하 테스트 (기능명세서 §11.8)

```bash
cd load-test
pip install -r requirements.txt

# 5,000 동시 사용자 / spawn rate 100/s / 120초
locust -f locustfile.py --host=http://localhost \
       --users=5000 --spawn-rate=100 \
       --run-time=120s --headless

# Web UI로 실행 (기본 포트 8089)
locust -f locustfile.py --host=http://localhost
```

## 유저 플로우

```
메인 페이지 → 예매 버튼 클릭
  → enqueue API → Job ID 발급
  → 대기열 화면 (폴링: 순번/ETA 표시)
  → invited 상태 수신 시 claim 호출
  → active 상태 → 예매 페이지 자동 이동
  → 예매 완료
```

## 실행 검증 체크리스트

아래 순서대로 확인하면 설계안 기반 변경(`waiting -> invited -> active`)이 정상인지 빠르게 검증할 수 있다.

### 1) 컨테이너 및 헬스 체크

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f worker
```

- `backend`, `worker`, `redis`, `frontend`, `nginx` 모두 `Up` 상태여야 한다.
- worker 로그에 `admission_loop 시작`, `cleanup_loop 시작`이 보여야 한다.

### 2) API 시퀀스 검증 (curl)

```bash
# 1. enqueue
curl -s -X POST http://localhost/api/queue/enqueue/

# 응답에서 job_id 추출 후 아래에 대입
JOB_ID="<발급받은 job_id>"

# 2. status 폴링 (invited가 올 때까지 반복)
curl -s http://localhost/api/queue/status/$JOB_ID/

# 3. invited 상태면 claim
curl -s -X POST http://localhost/api/queue/claim/$JOB_ID/

# 4. active 유지 heartbeat
curl -s -X POST http://localhost/api/queue/heartbeat/$JOB_ID/

# 5. 완료 처리
curl -s -X POST http://localhost/api/queue/complete/$JOB_ID/

# 6. stats 확인
curl -s http://localhost/api/queue/stats/
```

검증 포인트:
- 상태 전이: `waiting -> invited -> active -> completed`
- `stats` 지표에서 active 증가/완료에 따라 사용 슬롯이 감소/회복
- invited 또는 active TTL 초과 시 `expired` 전환

### 3) 브라우저 UX 검증

1. `http://localhost` 접속 후 예매 버튼 클릭
2. 대기열 페이지에서 순번/ETA 갱신 확인
3. invited 상태에서 자동 claim 후 booking 이동 확인
4. booking 페이지에서 10초마다 heartbeat 전송(네트워크 탭)
5. 예매 완료 버튼으로 complete 호출 후 완료 화면 확인

### 4) 포화(capacity full) 검증

```bash
# 슬롯을 낮춰 포화 상황 재현
export MAX_ACTIVE_SESSIONS=2
export ADMIT_RATE_PER_SEC=10
docker compose up --build -d
```

- 여러 브라우저/부하로 동시 요청 시 `active=2`를 넘지 않아야 한다.
- `active`가 가득 찼을 때 claim이 `429 capacity_full`로 실패하는지 확인.

### 5) 부하 테스트 검증

```bash
cd load-test
pip install -r requirements.txt
locust -f locustfile.py --host=http://localhost --users=500 --spawn-rate=20 --run-time=120s --headless
```

확인 지표:
- enqueue/status/claim/heartbeat/complete 성공률
- `POLL_TIMEOUT` 빈도
- 포화 구간에서 `new_active_per_sec` 저하 및 슬롯 회수 후 재상승

### 6) Redis 상태 확인

```bash
docker compose exec redis redis-cli
ZCARD queue:waiting
ZCARD queue:invited
ZCARD sessions:active
HGETALL bucket:admission
```

기대값:
- 부하 중 waiting/invited/active가 설계 의도대로 변동
- 토큰 버킷(`bucket:admission`) 값이 시간에 따라 refill/consume
