"use client";

/**
 * 대기열 화면 (기능명세서 §8, §8.3, §8.4, §8.5, §8.6)
 *
 * 구현된 요구사항:
 *  §8.2  – Job ID localStorage 복원
 *  §8.3  – useQueuePolling 훅으로 상태 폴링
 *  §8.4  – 순번/대기자 수/ETA UI 표시
 *  §8.5  – 오류 안내 + 재시도/처음부터 UX
 *  §8.6  – active 전환 시 /booking 자동 이동
 *
 * NOTE: Next.js 14 App Router에서 useSearchParams()는 반드시 <Suspense> 안에서
 *       사용해야 한다. QueuePageContent 를 Suspense 로 감싸서 export 한다.
 */

import { useEffect, useRef, useState, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQueuePolling } from "@/hooks/useQueuePolling";
import { cancelJob, claimJob } from "@/lib/api";
import type { QueueError } from "@/types/queue";

const JOB_ID_KEY = "queue_job_id";

function formatEta(seconds: number | null): string {
  if (seconds === null || seconds <= 0) return "곧 입장";
  if (seconds < 60) return `약 ${seconds}초`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s > 0 ? `약 ${m}분 ${s}초` : `약 ${m}분`;
}

// ── Suspense 래퍼 export (Next.js 14 App Router 필수) ──────────────────────
export default function QueuePage() {
  return (
    <Suspense
      fallback={
        <main className="min-h-screen flex items-center justify-center">
          <div className="text-slate-500 text-sm">로딩 중...</div>
        </main>
      }
    >
      <QueuePageContent />
    </Suspense>
  );
}

// ── 실제 페이지 구현 (useSearchParams 사용) ──────────────────────────────────
function QueuePageContent() {
  const router = useRouter();
  const params = useSearchParams();

  // §8.2 Job ID 복원: URL 파라미터 우선, 없으면 localStorage
  const [jobId, setJobId] = useState<string | null>(null);
  const [cancelLoading, setCancelLoading] = useState(false);
  const [claiming, setClaiming] = useState(false);
  // 같은 job_id에 대해 claim API를 동시에/반복 호출하지 않도록 잠금
  const claimLockedJobIdRef = useRef<string | null>(null);
  // claim in-flight 및 재시도 쿨다운 제어
  const claimInFlightRef = useRef(false);
  const nextClaimRetryAtRef = useRef(0);

  useEffect(() => {
    const fromUrl = params.get("job_id");
    if (fromUrl) {
      setJobId(fromUrl);
      localStorage.setItem(JOB_ID_KEY, fromUrl);
    } else {
      const fromStorage = localStorage.getItem(JOB_ID_KEY);
      if (fromStorage) setJobId(fromStorage);
      else router.replace("/");
    }
  }, [params, router]);

  const { data, error, isLoading, stop } = useQueuePolling(jobId);

  // job_id가 바뀌면 claim 잠금 상태를 초기화
  useEffect(() => {
    claimLockedJobIdRef.current = null;
    claimInFlightRef.current = false;
    nextClaimRetryAtRef.current = 0;
    setClaiming(false);
  }, [jobId]);

  // invited 상태에서 claim 호출 -> active 전환 유도
  useEffect(() => {
    if (!data || !jobId) return;
    if (data.status !== "invited") return;
    if (!data.claimAvailable) return;
    if (claimInFlightRef.current) return;
    if (Date.now() < nextClaimRetryAtRef.current) return;
    if (claimLockedJobIdRef.current === jobId) return;

    const runClaim = async () => {
      // 먼저 잠금해서 같은 렌더 사이클의 중복 호출을 차단
      claimLockedJobIdRef.current = jobId;
      claimInFlightRef.current = true;
      setClaiming(true);
      try {
        await claimJob(jobId);
      } catch (err) {
        // capacity_full은 포화에 따른 정상 케이스이므로
        // 즉시 재호출 대신 권장 폴링 주기 이상 쿨다운 후 재시도한다.
        const code = (err as { code?: string })?.code;
        if (code === "capacity_full") {
          claimLockedJobIdRef.current = null;
          const retryMs = Math.max(data.recommendedPollIntervalMs ?? 2000, 2000);
          nextClaimRetryAtRef.current = Date.now() + retryMs;
        } else if (code === "invalid_state") {
          // 경합으로 이미 상태가 변한 경우 다음 status 폴링 결과를 기다린다.
          claimLockedJobIdRef.current = null;
        }
      } finally {
        claimInFlightRef.current = false;
        setClaiming(false);
      }
    };
    runClaim();
  }, [data, jobId]);

  // active 전환 시 자동 이동
  useEffect(() => {
    if (!data) return;
    if (data.status === "active") {
      stop();
      router.push(`/booking?job_id=${data.jobId}`);
    }
    if (data.status === "expired" || data.status === "cancelled") {
      stop();
      localStorage.removeItem(JOB_ID_KEY);
    }
  }, [data, router, stop]);

  const handleCancel = async () => {
    if (!jobId) return;
    setCancelLoading(true);
    try {
      stop();
      await cancelJob(jobId);
      localStorage.removeItem(JOB_ID_KEY);
      router.push("/");
    } catch {
      // 취소 실패해도 홈으로
      router.push("/");
    } finally {
      setCancelLoading(false);
    }
  };

  const handleRetry = () => {
    window.location.reload();
  };

  const handleRestart = () => {
    stop();
    localStorage.removeItem(JOB_ID_KEY);
    router.push("/");
  };

  // ── 만료/취소 종료 화면 ──
  if (data?.status === "expired") {
    return <TerminalScreen title="대기 시간 초과" message="대기열에서 만료되었습니다. 다시 시도해 주세요." onRestart={handleRestart} variant="warning" />;
  }
  if (data?.status === "cancelled") {
    return <TerminalScreen title="취소됨" message="예매가 취소되었습니다." onRestart={handleRestart} variant="neutral" />;
  }

  // ── 에러 화면 (§8.5) ──
  if (error && !isLoading) {
    return (
      <ErrorScreen error={error} onRetry={handleRetry} onRestart={handleRestart} />
    );
  }

  return (
    <main className="min-h-screen flex flex-col items-center justify-center px-4">
      <div
        className="pointer-events-none fixed inset-0 opacity-15"
        style={{ background: "radial-gradient(ellipse 60% 50% at 50% 50%, #f59e0b 0%, transparent 70%)" }}
      />

      <div className="relative z-10 w-full max-w-md space-y-6">
        {/* 헤더 */}
        <div className="text-center space-y-1">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-amber-500/30 bg-amber-500/10 text-amber-400 text-xs font-medium">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
            대기열 입장 대기 중
          </div>
          <p className="text-xs text-slate-500 font-mono mt-1">
            {jobId ? `Job ID: ${jobId.slice(0, 8)}…` : ""}
          </p>
        </div>

        {/* 메인 카드 */}
        <div className="rounded-2xl border border-slate-800 bg-slate-900/80 backdrop-blur p-6 space-y-6">
          {isLoading && !data ? (
            <div className="flex flex-col items-center py-8 gap-3">
              <Spinner />
              <p className="text-slate-400 text-sm">상태를 확인하는 중...</p>
            </div>
          ) : (
            <>
              {/* 순번 표시 (§8.4) */}
              <div className="text-center">
                <p className="text-xs text-slate-500 uppercase tracking-wider mb-1">내 순번</p>
                <p className="text-6xl font-bold text-white tabular-nums">
                  {data?.position ?? "–"}
                </p>
              </div>

              {/* 대기 통계 (§8.4) */}
              <div className="grid grid-cols-2 gap-3">
                <StatCard
                  label="전체 대기자"
                  value={data?.totalWaiting !== undefined ? `${data.totalWaiting}명` : "–"}
                />
                <StatCard
                  label="예상 대기시간"
                  value={formatEta(data?.etaSeconds ?? null)}
                />
              </div>

              {/* 폴링 진행 인디케이터 */}
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <Spinner small />
                <span>
                  {data?.recommendedPollIntervalMs
                    ? `${data.recommendedPollIntervalMs / 1000}초마다 갱신`
                    : "상태 갱신 중..."}
                </span>
              </div>
            </>
          )}
        </div>

        {/* 취소 버튼 (§8.5) */}
        <button
          onClick={handleCancel}
          disabled={cancelLoading}
          className="w-full py-3 rounded-xl border border-slate-700 bg-slate-800/50
            text-slate-400 hover:text-white hover:border-slate-600
            text-sm font-medium transition-all disabled:opacity-50"
        >
          {cancelLoading ? "취소 중..." : "예매 취소하기"}
        </button>
      </div>
    </main>
  );
}

// ──────────────────────────────────────────────
// 서브 컴포넌트
// ──────────────────────────────────────────────

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-800/50 p-3 text-center">
      <p className="text-xs text-slate-500 mb-1">{label}</p>
      <p className="text-lg font-semibold text-white">{value}</p>
    </div>
  );
}

function Spinner({ small }: { small?: boolean }) {
  const size = small ? "h-3 w-3" : "h-6 w-6";
  return (
    <svg className={`animate-spin ${size} text-indigo-400`} viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
    </svg>
  );
}

function ErrorScreen({
  error,
  onRetry,
  onRestart,
}: {
  error: QueueError;
  onRetry: () => void;
  onRestart: () => void;
}) {
  const messages: Record<string, string> = {
    not_found: "대기열 정보를 찾을 수 없습니다. 만료되었을 수 있습니다.",
    network_error: "네트워크 연결을 확인해 주세요.",
    timeout: "서버 응답이 지연되고 있습니다.",
    internal_error: "서버 오류가 발생했습니다.",
    expired: "대기 시간이 초과되었습니다.",
  };

  return (
    <main className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-md space-y-4">
        <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-6 text-center space-y-3">
          <p className="text-red-400 text-2xl">⚠️</p>
          <h2 className="text-white font-semibold">오류 발생</h2>
          <p className="text-slate-400 text-sm">
            {messages[error.code] ?? error.message}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <button
            onClick={onRetry}
            className="py-3 rounded-xl border border-indigo-500/50 bg-indigo-600/20
              text-indigo-400 hover:bg-indigo-600/30 text-sm font-medium transition-all"
          >
            다시 시도
          </button>
          <button
            onClick={onRestart}
            className="py-3 rounded-xl border border-slate-700 bg-slate-800/50
              text-slate-400 hover:text-white text-sm font-medium transition-all"
          >
            처음부터
          </button>
        </div>
      </div>
    </main>
  );
}

function TerminalScreen({
  title,
  message,
  onRestart,
  variant,
}: {
  title: string;
  message: string;
  onRestart: () => void;
  variant: "warning" | "neutral";
}) {
  const colors = {
    warning: "border-amber-500/30 bg-amber-500/10 text-amber-400",
    neutral: "border-slate-700 bg-slate-800/50 text-slate-400",
  };
  return (
    <main className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-md space-y-4">
        <div className={`rounded-2xl border p-6 text-center space-y-2 ${colors[variant]}`}>
          <h2 className="text-white font-semibold">{title}</h2>
          <p className="text-sm">{message}</p>
        </div>
        <button
          onClick={onRestart}
          className="w-full py-3 rounded-xl border border-indigo-500/50 bg-indigo-600/20
            text-indigo-400 hover:bg-indigo-600/30 text-sm font-medium transition-all"
        >
          다시 예매하기
        </button>
      </div>
    </main>
  );
}
