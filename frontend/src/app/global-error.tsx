"use client";

import Link from "next/link";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="zh-CN">
      <body className="flex min-h-screen items-center justify-center bg-[#EAF3FC] p-6 font-sans text-[#112440]">
        <main className="w-full max-w-lg rounded-[18px] border border-[#C8DAEC] bg-white p-8 text-center shadow-lg">
          <h1 className="text-[22px] font-bold">QuantPilot AI 遇到意外中断</h1>
          <p className="mt-2 text-[14.5px] leading-relaxed text-[#3E5674]">
            应用外壳在渲染时发生未捕获错误。您可以立即重试恢复，或返回首页重新进入工作台。
          </p>
          {error?.message ? (
            <p className="mt-3 rounded-[11px] bg-[#F0F7FE] px-3 py-2 text-[12.5px] text-[#263E5E]">
              {error.message}
            </p>
          ) : null}
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={() => reset()}
              className="inline-flex min-h-[44px] items-center justify-center rounded-[11px] bg-[#165EC4] px-5 py-2 text-[14.5px] font-medium text-white"
            >
              立即恢复
            </button>
            <Link
              href="/"
              className="inline-flex min-h-[44px] items-center justify-center rounded-[11px] border border-[#C8DAEC] bg-white px-5 py-2 text-[14.5px] font-medium text-[#112440]"
            >
              返回首页
            </Link>
          </div>
        </main>
      </body>
    </html>
  );
}
