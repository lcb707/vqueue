"use client";

/**
 * 메인 페이지 (기능명세서 §8.1)
 * 예매 버튼 클릭 → enqueue API 호출 → Job ID 저장 → /queue 이동
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { enqueue } from "@/lib/api";
import type { QueueError } from "@/types/queue";

const JOB_ID_KEY = "queue_job_id";

export default function MainPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleEnqueue = async () => {
    setLoading(true);
    setError(null);
    try {
      const status = await enqueue();
      // §8.2 Job ID를 localStorage에 저장 (새로고침/재방문 복원 지원)
      localStorage.setItem(JOB_ID_KEY, status.jobId);
      router.push(`/queue?job_id=${status.jobId}`);
    } catch (err: unknown) {
      const qErr = err as QueueError;
      setError(qErr.message ?? "요청 중 오류가 발생했습니다. 다시 시도해 주세요.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="min-h-screen flex flex-col items-center justify-center px-4">
      {/* 배경 그라데이션 장식 */}
      <div
        className="pointer-events-none fixed inset-0 opacity-20"
        style={{
          background:
            "radial-gradient(ellipse 80% 60% at 50% -10%, #6366f1 0%, transparent 70%)",
        }}
      />

      <div className="relative z-10 w-full max-w-lg text-center space-y-10">
        {/* 헤더 */}
        <div className="space-y-3">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-indigo-500/30 bg-indigo-500/10 text-indigo-400 text-xs font-medium tracking-wider uppercase">
            <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
            가상 대기열 시스템 데모
          </div>
          <h1 className="text-4xl font-bold tracking-tight text-white">
            티켓 예매
          </h1>
          <p className="text-slate-400 text-sm leading-relaxed max-w-sm mx-auto">
            동시에 수천 명이 접속하는 상황에서도 서버가 안정적으로 요청을 처리합니다.
            예매 버튼을 클릭하면 대기열에 입장합니다.
          </p>
        </div>

        {/* 예매 버튼 (§8.1) */}
        <button
          onClick={handleEnqueue}
          disabled={loading}
          className="w-full py-4 px-8 rounded-2xl font-semibold text-white text-lg
            bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed
            transition-all duration-200 shadow-lg shadow-indigo-500/20
            focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 focus:ring-offset-[#0a0a0f]"
        >
          {loading ? (
            <span className="flex items-center justify-center gap-2">
              <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24" fill="none">
                <circle
                  className="opacity-25"
                  cx="12" cy="12" r="10"
                  stroke="currentColor" strokeWidth="4"
                />
                <path
                  className="opacity-75"
                  fill="currentColor"
                  d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
                />
              </svg>
              대기열 입장 중...
            </span>
          ) : (
            "예매 시작하기"
          )}
        </button>

        {/* 에러 메시지 */}
        {error && (
          <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-red-400 text-sm">
            {error}
          </div>
        )}

        {/* 시스템 정보 */}
        <div className="grid grid-cols-3 gap-3 text-center">
          {[
            { label: "동시 처리", value: "선착순" },
            { label: "기술 스택", value: "DRF + Redis" },
            { label: "부하 테스트", value: "Locust" },
          ].map((item) => (
            <div
              key={item.label}
              className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 space-y-1"
            >
              <p className="text-xs text-slate-500">{item.label}</p>
              <p className="text-sm font-medium text-slate-300">{item.value}</p>
            </div>
          ))}
        </div>
      </div>
    </main>
  );
}
