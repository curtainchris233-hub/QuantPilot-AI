import Link from "next/link";
import { Compass, Home, Search } from "lucide-react";

export default function NotFound() {
  return (
    <div className="mx-auto flex min-h-[60vh] max-w-xl flex-col items-center justify-center px-4 py-12 text-center">
      <div className="glass-card w-full p-8">
        <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-accentSoft text-accentStrong">
          <Search className="h-6 w-6" aria-hidden />
        </div>
        <h1 className="mt-4 text-h2 font-bold text-ink">未找到该页面（404）</h1>
        <p className="mt-2 text-body text-muted">
          您访问的链接可能已迁移或输入有误。可直接返回投资工作台，或使用选股雷达与投研分析继续研究。
        </p>
        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          <Link
            href="/"
            className="btn-glacier-primary inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-4 py-2 text-body font-medium"
          >
            <Home className="h-4 w-4" aria-hidden />
            返回投资工作台
          </Link>
          <Link
            href="/screener"
            className="btn-glacier-secondary inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-4 py-2 text-body font-medium"
          >
            <Compass className="h-4 w-4 text-accent" aria-hidden />
            前往选股雷达
          </Link>
        </div>
      </div>
    </div>
  );
}
