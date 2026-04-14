"use client";

/**
 * Job 상태 폴링 커스텀 훅 (기능명세서 §8.3)
 *
 * 구현된 요구사항:
 *  §8.3.1 – 서버 권장 폴링 주기 우선 + 에러 시 백오프
 *  §8.3.2 – AbortController 기반 요청 취소 (페이지 이탈/종료 조건)
 *  §8.3.3 – 표준 상태 모델(QueueStatus)로 정규화 반환
 *  §8.3.4 – 동일 Job ID에 폴링 1개만 실행 (ref 플래그로 중복 방지)
 *  §8.3.5 – 요청 타임아웃/연속 실패 시 백오프 또는 중단
 */

import { useEffect, useRef, useState, useCallback } from "react";
import { getStatus } from "@/lib/api";
import type { QueueStatus, QueueError, UseQueuePollingResult } from "@/types/queue";

const DEFAULT_POLL_INTERVAL_MS = 2000;
const MAX_BACKOFF_MS = 30_000;
const MAX_CONSECUTIVE_FAILURES = 5;

export function useQueuePolling(jobId: string | null): UseQueuePollingResult {
  const [data, setData] = useState<QueueStatus | null>(null);
  const [error, setError] = useState<QueueError | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);

  // §8.3.4 중복 폴링 방지 플래그
  const isPollingRef = useRef(false);
  // AbortController ref: 언마운트/stop 시 진행 중인 요청 즉시 취소
  const abortControllerRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 연속 실패 카운터 (§8.3.5)
  const failureCountRef = useRef(0);

  const stop = useCallback(() => {
    isPollingRef.current = false;
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    // §8.3.2 AbortController로 진행 중 요청 즉시 취소
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
  }, []);

  useEffect(() => {
    if (!jobId) return;

    // §8.3.4 이미 폴링 중이면 중복 실행 방지
    if (isPollingRef.current) return;
    isPollingRef.current = true;
    failureCountRef.current = 0;
    setIsLoading(true);
    setError(null);

    const poll = async () => {
      if (!isPollingRef.current) return;

      // §8.3.2 매 요청마다 새 AbortController 생성
      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        const status = await getStatus(jobId, controller.signal);

        if (!isPollingRef.current) return;

        setData(status);
        setError(null);
        setIsLoading(false);
        failureCountRef.current = 0;

        // 종료 조건: active/완료/만료/취소 (§8.3.2)
        const terminal: QueueStatus["status"][] = [
          "active",
          "completed",
          "expired",
          "cancelled",
        ];
        if (terminal.includes(status.status)) {
          stop();
          return;
        }

        // §8.3.1 서버 권장 주기 우선 적용
        const nextInterval = status.recommendedPollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS;
        timerRef.current = setTimeout(poll, nextInterval);
      } catch (err: unknown) {
        if (!isPollingRef.current) return;

        const queueErr = err as QueueError;

        // §8.3.5 타임아웃/취소는 폴링 중단 아닌 AbortError이면 그냥 무시
        if (queueErr.code === "timeout" && abortControllerRef.current?.signal.aborted) {
          return;
        }

        failureCountRef.current += 1;
        setError(queueErr);

        // §8.3.5 연속 실패 MAX 초과 → 폴링 중단
        if (failureCountRef.current >= MAX_CONSECUTIVE_FAILURES) {
          setIsLoading(false);
          stop();
          return;
        }

        // §8.3.1 에러 시 지수 백오프
        const backoff = Math.min(
          DEFAULT_POLL_INTERVAL_MS * Math.pow(2, failureCountRef.current),
          MAX_BACKOFF_MS
        );
        setIsLoading(false);
        timerRef.current = setTimeout(poll, backoff);
      }
    };

    poll();

    // §8.3.2 페이지 이탈(언마운트) 시 폴링 중단
    return () => {
      stop();
    };
  }, [jobId, stop]);

  return { data, error, isLoading, stop };
}
