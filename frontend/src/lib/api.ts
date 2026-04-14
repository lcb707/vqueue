/**
 * 백엔드 API 클라이언트 (기능명세서 §11.1)
 *
 * 모든 요청은 AbortSignal을 받아 AbortController 취소를 지원한다.
 * 응답은 표준 상태 모델(QueueStatus)로 정규화해 반환한다.
 */

import type { QueueStatus, QueueStats, QueueError } from "@/types/queue";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "/api/queue";
const DEFAULT_TIMEOUT_MS = 8000;

// ──────────────────────────────────────────────
// 내부 헬퍼
// ──────────────────────────────────────────────

function normalizeStatus(raw: Record<string, unknown>): QueueStatus {
  return {
    jobId: raw.job_id as string,
    status: raw.status as QueueStatus["status"],
    position: raw.position as number | null,
    totalWaiting: raw.total_waiting as number,
    etaSeconds: raw.eta_seconds as number | null,
    recommendedPollIntervalMs: (raw.recommended_poll_interval_ms as number) ?? 2000,
    expiresAt: (raw.expires_at as string | null) ?? null,
    claimAvailable: (raw.claim_available as boolean) ?? false,
    lastUpdatedAt: raw.last_updated_at as string,
  };
}

async function request<T>(
  url: string,
  options: RequestInit & { timeoutMs?: number } = {}
): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal: externalSignal, ...rest } = options;

  // 타임아웃 + 외부 AbortSignal 합성 (기능명세서 §8.3.5)
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  // 리스너를 변수에 보관해 요청 완료 후 반드시 해제한다 (메모리 누수 방지)
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    externalSignal.addEventListener("abort", onExternalAbort);
  }

  const cleanup = () => {
    clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  };

  try {
    const res = await fetch(url, { ...rest, signal: controller.signal });
    cleanup();

    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const err: QueueError = {
        code: body.error ?? "internal_error",
        message: body.message ?? `HTTP ${res.status}`,
      };
      throw err;
    }

    return res.json() as Promise<T>;
  } catch (err: unknown) {
    cleanup();
    if (err && typeof err === "object" && "code" in err) throw err; // QueueError

    const isAbort =
      err instanceof DOMException && err.name === "AbortError";
    const queueErr: QueueError = isAbort
      ? { code: "timeout", message: "요청이 타임아웃 또는 취소되었습니다." }
      : { code: "network_error", message: "네트워크 오류가 발생했습니다." };
    throw queueErr;
  }
}

// ──────────────────────────────────────────────
// Public API
// ──────────────────────────────────────────────

/** 입장 대기 요청 – Job ID 발급 (기능명세서 §8.1, §11.1) */
export async function enqueue(signal?: AbortSignal): Promise<QueueStatus> {
  const raw = await request<Record<string, unknown>>(`${API_BASE}/enqueue/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    signal,
  });
  return normalizeStatus(raw);
}

/** Job 상태 조회 – 폴링 대상 (기능명세서 §8.3, §11.1) */
export async function getStatus(jobId: string, signal?: AbortSignal): Promise<QueueStatus> {
  const raw = await request<Record<string, unknown>>(
    `${API_BASE}/status/${jobId}/`,
    { signal }
  );
  return normalizeStatus(raw);
}

/** invited 상태를 active로 전환 */
export async function claimJob(jobId: string, signal?: AbortSignal): Promise<QueueStatus> {
  const raw = await request<Record<string, unknown>>(
    `${API_BASE}/claim/${jobId}/`,
    { method: "POST", signal }
  );
  return normalizeStatus(raw);
}

/** active 세션 만료 연장 */
export async function sendHeartbeat(jobId: string, signal?: AbortSignal): Promise<QueueStatus> {
  const raw = await request<Record<string, unknown>>(
    `${API_BASE}/heartbeat/${jobId}/`,
    { method: "POST", signal }
  );
  return normalizeStatus(raw);
}

/** active 세션 완료 */
export async function completeJob(jobId: string, signal?: AbortSignal): Promise<QueueStatus> {
  const raw = await request<Record<string, unknown>>(
    `${API_BASE}/complete/${jobId}/`,
    { method: "POST", signal }
  );
  return normalizeStatus(raw);
}

/** 취소/이탈 (기능명세서 §11.1, §11.3) */
export async function cancelJob(jobId: string, signal?: AbortSignal): Promise<void> {
  await request(`${API_BASE}/cancel/${jobId}/`, { method: "DELETE", signal });
}

/** 대기열 통계 (모니터링용) */
export async function getStats(signal?: AbortSignal): Promise<QueueStats> {
  const raw = await request<Record<string, unknown>>(`${API_BASE}/stats/`, { signal });
  return {
    totalWaiting: raw.total_waiting as number,
    totalInvited: raw.total_invited as number,
    totalActive: raw.total_active as number,
    maxActiveSessions: raw.max_active_sessions as number,
    admitRatePerSec: raw.admit_rate_per_sec as number,
    availableSlots: raw.available_slots as number,
  };
}
