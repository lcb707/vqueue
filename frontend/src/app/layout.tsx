import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "가상 대기열 시스템",
  description: "동시 접속 제어를 위한 가상 대기열 시스템 데모",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
