"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  BookOpenText,
  ChartCandlestick,
  ChevronRight,
  CircleAlert,
  LayoutDashboard,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings2,
  ShieldCheck,
  TrendingUp,
  X,
} from "lucide-react";
import { fetchExecutionOrders, fetchTrendAlerts } from "@/lib/api";

const NAV = [
  { href: "/", label: "投资工作台", shortLabel: "工作台", desc: "动态 · 异动 · 决策", icon: LayoutDashboard },
  { href: "/trend", label: "K 线趋势", shortLabel: "趋势", desc: "缠论 · 共振 · 回放", icon: TrendingUp },
  { href: "/trading", label: "自动交易", shortLabel: "交易", desc: "账户 · 风控 · 执行", icon: ShieldCheck },
  { href: "/research", label: "AI 研报", shortLabel: "研报", desc: "证据链十维分析", icon: BookOpenText },
  { href: "/screener", label: "股票筛选", shortLabel: "筛选", desc: "多因子扫描", icon: Search },
  { href: "/strategy", label: "策略回测", shortLabel: "回测", desc: "历史验证", icon: ChartCandlestick },
  { href: "/signals", label: "提醒中心", shortLabel: "提醒", desc: "L1 / L2 / 观察", icon: CircleAlert },
  { href: "/settings", label: "数据与设置", shortLabel: "设置", desc: "数据源 · LLM · 推送", icon: Settings2 },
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

function BrandMark({ className }: { className?: string }) {
  return (
    <span
      className={clsx(
        "flex shrink-0 items-center justify-center rounded bg-accent font-bold text-white shadow-sm",
        className,
      )}
      aria-hidden
    >
      Q
    </span>
  );
}

export function NavBar({
  collapsed = false,
  onToggleCollapse,
}: {
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const [trendUnread, setTrendUnread] = useState<number>(0);
  const [pendingOrders, setPendingOrders] = useState<number>(0);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const mobileSearchRef = useRef<HTMLInputElement | null>(null);
  const railSearchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setRecent(readRecent());
  }, [pathname]);

  useEffect(() => {
    let cancelled = false;
    fetchTrendAlerts(true, 1)
      .then((res) => {
        if (!cancelled) setTrendUnread(res.unread_count || 0);
      })
      .catch(() => {
        /* ignore offline/startup */
      });
    fetchExecutionOrders({ status: "PENDING_CONFIRM", limit: 1 })
      .then((res) => {
        if (!cancelled) setPendingOrders(res.pending_confirm_count || 0);
      })
      .catch(() => {
        /* ignore offline/startup */
      });
    return () => {
      cancelled = true;
    };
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

    const desktop = window.matchMedia?.("(min-width: 768px)");
    const onBreakpoint = () => {
      if (desktop?.matches) setDrawerOpen(false);
    };
    desktop?.addEventListener?.("change", onBreakpoint);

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

  // "/" focuses the symbol search (sidebar input on md+, top bar input below md)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      if (e.key === "/" && !typing && !drawerOpen) {
        e.preventDefault();
        const rail = window.matchMedia?.("(min-width: 768px)").matches ?? false;
        const el = rail ? railSearchRef.current : mobileSearchRef.current;
        el?.focus();
        el?.select();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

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
    <>
      {/* Desktop (md+): collapsible left sidebar (220px expanded <-> 64px icon rail) */}
      <aside
        aria-label="侧边栏"
        className={clsx(
          "fixed left-0 top-0 z-40 hidden h-screen flex-col border-r border-white/10 bg-navBase text-white/75 transition-[width] duration-200 md:flex",
          collapsed ? "w-16 items-center" : "w-[220px]",
        )}
      >
        <div
          className={clsx(
            "flex h-14 w-full shrink-0 items-center border-b border-white/10",
            collapsed ? "justify-center px-1" : "justify-between px-3.5",
          )}
        >
          <Link
            href="/"
            aria-label="QuantPilot AI 投资工作台"
            className="flex min-w-0 items-center gap-2.5"
          >
            <BrandMark className="h-8 w-8 text-[14px]" />
            {!collapsed ? (
              <span className="min-w-0">
                <span className="block truncate text-[14px] font-semibold tracking-tight text-white">
                  QuantPilot
                </span>
                <span className="block truncate text-nano text-white/45">个人投研工作台</span>
              </span>
            ) : null}
          </Link>
          {!collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="折叠侧边栏"
              aria-label="折叠侧边栏"
              className="rounded-control p-1.5 text-white/55 transition-colors hover:bg-navHover hover:text-white"
            >
              <PanelLeftClose className="h-4 w-4" aria-hidden />
            </button>
          ) : null}
        </div>

        {/* Quick Search */}
        <div className={clsx("w-full shrink-0", collapsed ? "relative h-12" : "px-3 pt-3 pb-1")}>
          <form
            role="search"
            onSubmit={submitSearch}
            className={collapsed ? "absolute left-2 top-2 z-20" : "w-full"}
          >
            <label
              htmlFor="symbol-search-rail"
              title="搜索股票代码（美/港/A股，按 / 聚焦）"
              className={clsx(
                "flex cursor-text items-center gap-2 overflow-hidden rounded-control bg-white/10 transition-[width,background-color] duration-150 hover:bg-navHover focus-within:bg-navHover focus-within:ring-1 focus-within:ring-accent",
                collapsed
                  ? "w-12 px-3 py-2 focus-within:w-60 focus-within:bg-navBase focus-within:shadow-raised"
                  : "w-full px-2.5 py-1.5",
              )}
            >
              <Search className="h-4 w-4 shrink-0 text-white/60" aria-hidden />
              <span className="sr-only">搜索股票代码</span>
              <input
                id="symbol-search-rail"
                ref={railSearchRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") e.currentTarget.blur();
                }}
                placeholder={collapsed ? "代码 / 按 /" : "搜索 NVDA / 0700.HK / 按 /"}
                autoComplete="off"
                spellCheck={false}
                className="w-full min-w-0 bg-transparent text-label uppercase text-white placeholder:normal-case placeholder:text-white/45 focus:outline-none"
              />
            </label>
            <button type="submit" className="sr-only">
              搜索
            </button>
          </form>
        </div>

        {/* Navigation Links */}
        <nav aria-label="主导航" className="min-h-0 w-full flex-1 overflow-y-auto px-2 py-2">
          <ul className="space-y-1">
            {NAV.map((item) => {
              const active = isActive(pathname, item.href);
              const Icon = item.icon;
              const badge =
                item.href === "/trend"
                  ? trendUnread
                  : item.href === "/trading"
                    ? pendingOrders
                    : 0;
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    aria-label={`${item.label}（${item.desc}）`}
                    title={collapsed ? `${item.label} · ${item.desc}` : undefined}
                    className={clsx(
                      "relative flex w-full rounded-control transition-colors",
                      collapsed
                        ? "flex-col items-center gap-1 px-0.5 py-2"
                        : "items-center gap-2.5 px-2.5 py-2",
                      active
                        ? "bg-white/[0.12] text-white"
                        : "text-white/70 hover:bg-navHover hover:text-white",
                    )}
                  >
                    {active ? (
                      <span
                        aria-hidden
                        className="absolute bottom-1.5 left-0 top-1.5 w-[3px] rounded-full bg-accent"
                      />
                    ) : null}
                    <Icon
                      className={clsx("shrink-0", collapsed ? "h-5 w-5" : "h-4 w-4", active ? "text-accentSoft" : "")}
                      aria-hidden
                    />
                    {collapsed ? (
                      <>
                        <span className="whitespace-nowrap text-nano leading-none tracking-tight">
                          {item.shortLabel}
                        </span>
                        {badge > 0 ? (
                          <span className="num absolute right-1.5 top-1.5 rounded-full bg-negative px-1 text-[9px] font-semibold leading-tight text-white">
                            {badge > 9 ? "9+" : badge}
                          </span>
                        ) : null}
                      </>
                    ) : (
                      <>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-label font-medium leading-tight">
                            {item.label}
                          </span>
                          <span className="block truncate text-nano text-white/45">{item.desc}</span>
                        </span>
                        {badge > 0 ? (
                          <span className="num rounded-full bg-negative px-1.5 py-0.5 text-nano font-semibold leading-none text-white">
                            {badge}
                          </span>
                        ) : null}
                      </>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>

          {!collapsed && recent.length > 0 ? (
            <div className="mt-5 border-t border-white/10 px-1 pt-3">
              <div className="text-nano uppercase tracking-wider text-white/40">最近查看</div>
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {recent.map((s) => (
                  <li key={s}>
                    <Link
                      href={`/stock/${encodeURIComponent(s)}`}
                      className="num inline-block rounded border border-white/15 bg-white/[0.04] px-2 py-0.5 text-micro text-white/80 transition-colors hover:border-accent hover:bg-navHover hover:text-white"
                    >
                      {s}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </nav>

        {/* Bottom expand button (when collapsed) or version footnote (when expanded) */}
        <div
          className={clsx(
            "w-full shrink-0 border-t border-white/10",
            collapsed ? "flex justify-center py-2.5" : "px-3.5 py-2.5",
          )}
        >
          {collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="展开侧边栏"
              aria-label="展开侧边栏"
              className="rounded-control p-2 text-white/60 transition-colors hover:bg-navHover hover:text-white"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden />
            </button>
          ) : (
            <div className="flex items-center justify-between text-nano text-white/45">
              <span>QuantPilot v2.2</span>
              <span>US · HK · CN</span>
            </div>
          )}
        </div>
      </aside>

      {/* Mobile / narrow (< md): top bar + hamburger drawer */}
      <header className="bg-navBase text-white md:hidden">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4">
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="rounded-control p-1.5 text-white/80 hover:bg-navHover hover:text-white"
            aria-label="打开导航菜单"
            aria-expanded={drawerOpen}
            aria-controls={drawerOpen ? "mobile-nav" : undefined}
          >
            <Menu className="h-5 w-5" aria-hidden />
          </button>

          <Link href="/" className="flex shrink-0 items-center gap-2" aria-label="QuantPilot AI 工作台">
            <BrandMark className="h-7 w-7 text-[13px]" />
            <span className="text-[15px] font-semibold tracking-tight">QuantPilot</span>
          </Link>

          <form onSubmit={submitSearch} className="ml-auto flex items-center" role="search">
            <label htmlFor="symbol-search" className="sr-only">
              搜索股票代码
            </label>
            <div className="flex items-center gap-1.5 rounded-control bg-white/10 px-2 py-1 focus-within:bg-white/15">
              <Search className="h-3.5 w-3.5 text-white/60" aria-hidden />
              <input
                id="symbol-search"
                ref={mobileSearchRef}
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
                    const badge =
                      item.href === "/trend"
                        ? trendUnread
                        : item.href === "/trading"
                          ? pendingOrders
                          : 0;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          className={clsx(
                            "flex items-center gap-3 rounded-control px-3 py-2.5",
                            active ? "bg-white/[0.12]" : "hover:bg-navHover",
                          )}
                        >
                          <Icon className="h-4 w-4 shrink-0 text-white/70" aria-hidden />
                          <span className="min-w-0 flex-1">
                            <span className="block text-body font-medium">{item.label}</span>
                            <span className="block text-micro text-white/50">{item.desc}</span>
                          </span>
                          {badge > 0 ? (
                            <span className="num rounded-full bg-negative px-1.5 py-0.5 text-nano font-semibold text-white">
                              {badge}
                            </span>
                          ) : null}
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
                模拟盘 · 证据链研究 · 非投资建议
              </div>
            </div>
          </div>
        ) : null}
      </header>
    </>
  );
}

export function FooterNote() {
  return (
    <footer className="border-t border-line bg-panel px-4 py-3.5 md:px-5">
      <div className="mx-auto w-full max-w-[1600px] text-micro text-muted">
        <span className="font-medium text-inkSoft">QuantPilot AI v2.2</span>
        <span className="mx-2">·</span>
        跨市场投研工作台（实测三维评分 <code className="font-mono text-inkSoft">measured_v2</code> + 证据链分析）
        <span className="mx-2">·</span>
        仅作研究与模拟盘验证，不构成任何投资建议
      </div>
    </footer>
  );
}
