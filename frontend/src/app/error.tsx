"use client";

import { useEffect } from "react";
import Link from "next/link";
import { AlertTriangle, Home, RefreshCw } from "lucide-react";

export default function AppErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("[QuantPilot ErrorBoundary]", error);
  }, [error]);

  return (
    <div className="mx-auto flex min-h-[60vh] max-w-xl flex-col items-center justify-center px-4 py-12 text-center">
      <div className="glass-card w-full p-8">
        <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-negativeSoft text-negative">
          <AlertTriangle className="h-6 w-6" aria-hidden />
        </div>
        <h1 className="mt-4 text-h2 font-bold text-ink">页面加载遇到临时异常</h1>
        <p className="mt-2 text-body text-muted">
          系统已自动拦截本次渲染异常，您的本地自选与模拟数据不受影响。可点击下方按钮重试或返回首页。
        </p>
        {error?.message ? (
          <p className="mt-3 rounded-subcard border border-line bg-panelAlt/70 px-3 py-2 text-micro text-inkSoft">
            异常摘要：{error.message}
          </p>
        ) : null}
        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          <button
            type="button"
            onClick={() => reset()}
            className="btn-glacier-primary inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-4 py-2 text-body font-medium"
          >
            <RefreshCw className="h-4 w-4" aria-hidden />
            重新加载本页
          </button>
          <Link
            href="/"
            className="btn-glacier-secondary inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-4 py-2 text-body font-medium"
          >
            <Home className="h-4 w-4 text-accent" aria-hidden />
            返回投资工作台
          </Link>
        </div>
      </div>
    </div>
  );
}
