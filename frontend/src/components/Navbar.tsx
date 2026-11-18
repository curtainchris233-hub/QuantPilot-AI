"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  BookOpen,
  ChartCandlestick,
  ChevronRight,
  CircleAlert,
  LayoutDashboard,
  Menu,
  Search,
  Settings2,
  X,
} from "lucide-react";

const NAV = [
  { href: "/", label: "工作台", desc: "今日待复核事项", icon: LayoutDashboard },
  { href: "/screener", label: "股票筛选", desc: "多因子扫描", icon: Search },
  { href: "/strategy", label: "策略回测", desc: "历史验证", icon: ChartCandlestick },
  { href: "/signals", label: "提醒中心", desc: "L1 / L2 / 观察", icon: CircleAlert },
  { href: "/settings", label: "数据与设置", desc: "数据源与配置", icon: Settings2 },
];

const RECENT_KEY = "qp.recentSymbols";

function readRecent(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter((x) => typeof x === "string").slice(0, 6) : [];
  } catch {
    return [];
  }
}

export function rememberSymbol(symbol: string) {
  if (typeof window === "undefined") return;
  try {
    const cur = readRecent().filter((s) => s !== symbol);
    window.localStorage.setItem(RECENT_KEY, JSON.stringify([symbol, ...cur].slice(0, 6)));
  } catch {
    /* storage disabled */
  }
}

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function NavBar() {
  const pathname = usePathname();
  const router = useRouter();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setRecent(readRecent());
  }, [pathname]);

  useEffect(() => {
    setDrawerOpen(false);
  }, [pathname]);

  // Drawer: Escape to close, focus trap, body scroll lock, focus restore.
  useEffect(() => {
    if (!drawerOpen) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const node = drawerRef.current;
    const focusables = () =>
      Array.from(
        node?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input, [tabindex]:not([tabindex="-1"])',
        ) || [],
      ).filter((el) => el.offsetParent !== null);

    const timer = window.setTimeout(() => focusables()[0]?.focus(), 20);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setDrawerOpen(false);
        return;
      }
      if (e.key !== "Tab") return;
      const items = focusables();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = bodyOverflow;
      (previouslyFocused || menuButtonRef.current)?.focus?.();
    };
  }, [drawerOpen]);

  // "/" focuses the symbol search
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const submitSearch = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const symbol = query.trim().toUpperCase();
      if (!symbol) return;
      rememberSymbol(symbol);
      setQuery("");
      router.push(`/stock/${encodeURIComponent(symbol)}`);
    },
    [query, router],
  );

  return (
    <header className="bg-navBase text-white">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4">
        <button
          ref={menuButtonRef}
          type="button"
          onClick={() => setDrawerOpen(true)}
          className="rounded-control p-1.5 text-white/80 hover:bg-navHover hover:text-white md:hidden"
          aria-label="打开导航菜单"
          aria-expanded={drawerOpen}
          aria-controls="mobile-nav"
        >
          <Menu className="h-5 w-5" aria-hidden />
        </button>

        <Link href="/" className="flex shrink-0 items-center gap-2" aria-label="QuantPilot AI 工作台">
          <span className="flex h-7 w-7 items-center justify-center rounded bg-accent text-[13px] font-bold">
            Q
          </span>
          <span className="text-[15px] font-semibold tracking-tight">QuantPilot</span>
        </Link>

        <nav aria-label="主导航" className="ml-4 hidden md:block">
          <ul className="flex items-center gap-1">
            {NAV.map((item) => {
              const active = isActive(pathname, item.href);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={clsx(
                      "rounded-control px-3 py-1.5 text-body transition-colors",
                      active
                        ? "bg-white/12 font-medium text-white"
                        : "text-white/70 hover:bg-navHover hover:text-white",
                    )}
                  >
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        <form onSubmit={submitSearch} className="ml-auto flex items-center" role="search">
          <label htmlFor="symbol-search" className="sr-only">
            搜索股票代码
          </label>
          <div className="flex items-center gap-1.5 rounded-control bg-white/10 px-2 py-1 focus-within:bg-white/15">
            <Search className="h-3.5 w-3.5 text-white/60" aria-hidden />
            <input
              id="symbol-search"
              ref={searchRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="代码 / 按 /"
              autoComplete="off"
              spellCheck={false}
              className="w-24 bg-transparent text-label uppercase text-white placeholder:text-white/45 focus:outline-none sm:w-32"
            />
          </div>
          <button type="submit" className="sr-only">
            搜索
          </button>
        </form>
      </div>

      {drawerOpen ? (
        <div className="fixed inset-0 z-50 md:hidden" role="presentation">
          <div
            className="absolute inset-0 bg-ink/50"
            onClick={() => setDrawerOpen(false)}
            aria-hidden
          />
          <div
            id="mobile-nav"
            ref={drawerRef}
            role="dialog"
            aria-modal="true"
            aria-label="导航菜单"
            className="relative flex h-full w-[86%] max-w-xs flex-col bg-navBase text-white shadow-raised"
          >
            <div className="flex h-14 items-center justify-between px-4">
              <span className="text-body font-semibold">导航</span>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="rounded-control p-1.5 text-white/70 hover:bg-navHover hover:text-white"
                aria-label="关闭导航菜单"
              >
                <X className="h-5 w-5" aria-hidden />
              </button>
            </div>

            <nav aria-label="移动端导航" className="flex-1 overflow-y-auto px-2 pb-4">
              <ul className="space-y-1">
                {NAV.map((item) => {
                  const active = isActive(pathname, item.href);
                  const Icon = item.icon;
                  return (
                    <li key={item.href}>
                      <Link
                        href={item.href}
                        aria-current={active ? "page" : undefined}
                        className={clsx(
                          "flex items-center gap-3 rounded-control px-3 py-2.5",
                          active ? "bg-white/12" : "hover:bg-navHover",
                        )}
                      >
                        <Icon className="h-4 w-4 shrink-0 text-white/70" aria-hidden />
                        <span className="min-w-0 flex-1">
                          <span className="block text-body font-medium">{item.label}</span>
                          <span className="block text-micro text-white/50">{item.desc}</span>
                        </span>
                        <ChevronRight className="h-4 w-4 text-white/30" aria-hidden />
                      </Link>
                    </li>
                  );
                })}
              </ul>

              {recent.length > 0 ? (
                <div className="mt-5 px-3">
                  <div className="text-micro uppercase tracking-wide text-white/40">最近查看</div>
                  <ul className="mt-1.5 flex flex-wrap gap-1.5">
                    {recent.map((s) => (
                      <li key={s}>
                        <Link
                          href={`/stock/${encodeURIComponent(s)}`}
                          className="inline-block rounded border border-white/15 px-2 py-0.5 text-label text-white/80 hover:bg-navHover"
                        >
                          {s}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </nav>

            <div className="border-t border-white/10 px-4 py-3 text-micro text-white/45">
              模拟盘 · 非投资建议
            </div>
          </div>
        </div>
      ) : null}
    </header>
  );
}

export function FooterNote() {
  return (
    <footer className="border-t border-line bg-panel py-4">
      <div className="mx-auto max-w-7xl px-4 text-micro text-muted">
        <span className="font-medium text-inkSoft">QuantPilot AI v2.1</span>
        <span className="mx-2">·</span>
        模拟交易与量化研究工具，不构成投资建议
        <span className="mx-2">·</span>
        评分中的部分基本面分项为启发式代理值，详见各页面说明
      </div>
    </footer>
  );
}
