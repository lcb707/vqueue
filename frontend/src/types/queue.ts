/**
 * 표준 상태 모델 (기능명세서 §11.2, §8.3.3)
 * 백엔드 응답을 이 인터페이스로 정규화해 UI가 의존한다.
 */
export type JobStatus =
  | "waiting"
  | "invited"
  | "active"
  | "completed"
  | "expired"
  | "cancelled";

export interface QueueStatus {
  jobId: string;
  status: JobStatus;
  /** 대기 중일 때만 정수; 그 외 null */
  position: number | null;
  totalWaiting: number;
  /** 대기 중일 때만 정수(초); 그 외 null */
  etaSeconds: number | null;
  /** 서버 권장 폴링 주기(ms) – 클라이언트는 이 값을 우선 사용 */
  recommendedPollIntervalMs: number;
  /** 입장 허용 후 슬롯 만료 시각 (ISO 8601); 대기 중에는 null */
  expiresAt: string | null;
  /** invited 상태에서 claim 호출 가능 여부 */
  claimAvailable?: boolean;
  lastUpdatedAt: string;
}

export interface QueueStats {
  totalWaiting: number;
  totalInvited: number;
  totalActive: number;
  maxActiveSessions: number;
  admitRatePerSec: number;
  availableSlots: number;
}

/** 에러 분류 (기능명세서 §8.5, §11.4) */
export type QueueErrorCode =
  | "not_found"
  | "invalid_state"
  | "capacity_full"
  | "internal_error"
  | "network_error"
  | "timeout"
  | "expired";

export interface QueueError {
  code: QueueErrorCode;
  message: string;
}

/** 폴링 훅이 반환하는 상태 (기능명세서 §8.3) */
export interface UseQueuePollingResult {
  data: QueueStatus | null;
  error: QueueError | null;
  isLoading: boolean;
  stop: () => void;
}
