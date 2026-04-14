"use client";

/**
 * 예매 완료 화면 (기능명세서 §8.6, §3)
 * Job 상태가 active로 전환된 후 이동되는 페이지.
 *
 * NOTE: Next.js 14 App Router에서 useSearchParams()는 반드시 <Suspense> 안에서
 *       사용해야 한다.
 */

import { Suspense, useEffect, useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { completeJob, sendHeartbeat } from "@/lib/api";

// ── Suspense 래퍼 export (Next.js 14 App Router 필수) ──────────────────────
export default function BookingPage() {
  return (
    <Suspense
      fallback={
        <main className="min-h-screen flex items-center justify-center">
          <div className="text-slate-500 text-sm">로딩 중...</div>
        </main>
      }
    >
      <BookingPageContent />
    </Suspense>
  );
}

// ── 실제 페이지 구현 (useSearchParams 사용) ──────────────────────────────────
function BookingPageContent() {
  const params = useSearchParams();
  const router = useRouter();
  const jobId = params.get("job_id");
  const [booked, setBooked] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // active 세션 유지용 heartbeat
  useEffect(() => {
    if (!jobId || booked) return;

    const id = setInterval(() => {
      sendHeartbeat(jobId).catch(() => {
        // heartbeat 실패 시 다음 tick에서 재시도
      });
    }, 10_000);

    return () => clearInterval(id);
  }, [jobId, booked]);

  const handleComplete = async () => {
    if (!jobId) return;
    setSubmitting(true);
    try {
      await completeJob(jobId);
      setBooked(true);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRestart = () => {
    router.push("/");
  };

  if (booked) {
    return (
      <main className="min-h-screen flex items-center justify-center px-4">
        <div
          className="pointer-events-none fixed inset-0 opacity-15"
          style={{ background: "radial-gradient(ellipse 60% 50% at 50% 50%, #10b981 0%, transparent 70%)" }}
        />
        <div className="relative z-10 w-full max-w-md text-center space-y-6">
          <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-8 space-y-4">
            <div className="text-5xl">🎉</div>
            <h1 className="text-2xl font-bold text-white">예매 완료!</h1>
            <p className="text-slate-400 text-sm">
              성공적으로 예매가 완료되었습니다.
            </p>
            {jobId && (
              <p className="text-xs text-slate-500 font-mono">
                확인번호: {jobId.slice(0, 12).toUpperCase()}
              </p>
            )}
          </div>
          <button
            onClick={handleRestart}
            className="w-full py-3 rounded-xl border border-slate-700 bg-slate-800/50
              text-slate-400 hover:text-white text-sm font-medium transition-all"
          >
            홈으로 돌아가기
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen flex items-center justify-center px-4">
      <div
        className="pointer-events-none fixed inset-0 opacity-15"
        style={{ background: "radial-gradient(ellipse 60% 50% at 50% 50%, #6366f1 0%, transparent 70%)" }}
      />
      <div className="relative z-10 w-full max-w-md space-y-6">
        <div className="rounded-2xl border border-indigo-500/30 bg-indigo-500/10 p-8 text-center space-y-4">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-xs font-medium">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
            입장 허용됨
          </div>
          <h1 className="text-2xl font-bold text-white">예매 페이지</h1>
          <p className="text-slate-400 text-sm">
            대기열을 통과했습니다. 지금 예매를 진행할 수 있습니다.
          </p>
          {jobId && (
            <p className="text-xs text-slate-500 font-mono">
              Job ID: {jobId.slice(0, 8)}…
            </p>
          )}
        </div>

        <button
          onClick={handleComplete}
          disabled={submitting}
          className="w-full py-4 rounded-2xl font-semibold text-white text-lg
            bg-indigo-600 hover:bg-indigo-500 transition-all duration-200
            shadow-lg shadow-indigo-500/20
            focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 focus:ring-offset-[#0a0a0f]
            disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {submitting ? "완료 처리 중..." : "예매 완료하기"}
        </button>

        <button
          onClick={handleRestart}
          className="w-full py-3 rounded-xl border border-slate-700 bg-slate-800/50
            text-slate-400 hover:text-white text-sm font-medium transition-all"
        >
          홈으로 돌아가기
        </button>
      </div>
    </main>
  );
}
