"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  Bell,
  BookOpenText,
  ChartCandlestick,
  ChevronRight,
  CircleAlert,
  Compass,
  FlaskConical,
  Home,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Sun,
  TrendingUp,
  X,
} from "lucide-react";
import {
  fetchExecutionOrders,
  fetchHealth,
  fetchRiskPolicy,
  fetchTrendAlerts,
  type RiskPolicyData,
  type SystemHealth,
  type TrendAlertItem,
} from "@/lib/api";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";

const SIDEBAR_NAV = [
  { href: "/", label: "首页 · 投资工作台", shortLabel: "工作台", desc: "总览 · 脉搏 · 决策", icon: Home },
  { href: "/trend", label: "K 线趋势", shortLabel: "趋势", desc: "缠论 · 共振 · 回放", icon: TrendingUp },
  { href: "/research", label: "AI 研报助手", shortLabel: "研报", desc: "证据链 · 事前验尸", icon: BookOpenText },
  { href: "/screener", label: "选股雷达", shortLabel: "筛选", desc: "多因子横截面扫描", icon: Compass },
  { href: "/strategy", label: "策略实验室", shortLabel: "回测", desc: "回测 · WFO · 风险平价", icon: FlaskConical },
  { href: "/signals", label: "信号中心", shortLabel: "信号", desc: "L1 / L2 / L3 · 晨报", icon: CircleAlert },
  { href: "/trading", label: "自动交易与组合", shortLabel: "交易", desc: "券商 · 风控 · 机器人", icon: ShieldCheck },
  { href: "/settings", label: "系统配置", shortLabel: "设置", desc: "数据源 · LLM · 推送", icon: Settings2 },
] as const;

/** Top bar quick-jump tabs strictly aligned with real sidebar routes. */
const TOP_NAV = [
  { href: "/", label: "总览" },
  { href: "/trend", label: "趋势" },
  { href: "/trading", label: "组合交易" },
  { href: "/signals", label: "信号" },
  { href: "/research", label: "研报" },
  { href: "/screener", label: "选股" },
  { href: "/strategy", label: "回测" },
] as const;

const RECENT_KEY = "qp.recentSymbols";
const CLARITY_KEY = "qp.glacierClarity";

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
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const cur = readRecent().filter((s) => s !== clean);
    window.localStorage.setItem(RECENT_KEY, JSON.stringify([clean, ...cur].slice(0, 6)));
  } catch {
    /* storage disabled */
  }
}

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function modeBadgeMeta(policy: RiskPolicyData | null): { label: string; dot: string } {
  if (!policy) return { label: "模拟盘", dot: "bg-accent" };
  if (policy.kill_switch_active) return { label: "急停锁定", dot: "bg-negative" };
  if (policy.execution_mode === "LIVE_AUTO") return { label: "全自动实盘", dot: "bg-positive" };
  if (policy.execution_mode === "SEMI_AUTO") return { label: "半自动审批", dot: "bg-caution" };
  return { label: "只读模拟", dot: "bg-accent" };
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
  const [notifOpen, setNotifOpen] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const [crispMode, setCrispMode] = useState(false);

  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const [trendUnread, setTrendUnread] = useState<number>(0);
  const [recentAlerts, setRecentAlerts] = useState<TrendAlertItem[]>([]);
  const [pendingOrders, setPendingOrders] = useState<number>(0);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);

  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const notifRef = useRef<HTMLDivElement | null>(null);
  const topSearchRef = useRef<HTMLInputElement | null>(null);
  const mobileSearchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setRecent(readRecent());
    setDrawerOpen(false);
    setNotifOpen(false);
  }, [pathname]);

  // Restore glacier clarity preference
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(CLARITY_KEY);
      if (saved === "crisp") {
        setCrispMode(true);
        document.documentElement.setAttribute("data-clarity", "crisp");
      }
    } catch {
      /* ignore */
    }
  }, []);

  const toggleClarity = () => {
    setCrispMode((prev) => {
      const next = !prev;
      try {
        if (next) {
          document.documentElement.setAttribute("data-clarity", "crisp");
          window.localStorage.setItem(CLARITY_KEY, "crisp");
        } else {
          document.documentElement.removeAttribute("data-clarity");
          window.localStorage.setItem(CLARITY_KEY, "glass");
        }
      } catch {
        /* ignore */
      }
      return next;
    });
  };

  // Fetch real unread counts, risk mode & system health
  useEffect(() => {
    let cancelled = false;
    fetchTrendAlerts(true, 5)
      .then((res) => {
        if (!cancelled) {
          setTrendUnread(res.unread_count || 0);
          setRecentAlerts(res.items || []);
        }
      })
      .catch(() => {});
    fetchExecutionOrders({ status: "PENDING_CONFIRM", limit: 1 })
      .then((res) => {
        if (!cancelled) setPendingOrders(res.pending_confirm_count || 0);
      })
      .catch(() => {});
    fetchHealth()
      .then((res) => {
        if (!cancelled) setHealth(res);
      })
      .catch(() => {});
    fetchRiskPolicy()
      .then((res) => {
        if (!cancelled) setPolicy(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  // Close notification popover on outside click or Escape
  useEffect(() => {
    if (!notifOpen) return;
    const onDown = (e: MouseEvent) => {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setNotifOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [notifOpen]);

  // Drawer accessibility: Escape, focus trap, scroll lock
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

  // Global keyboard shortcuts: Cmd/Ctrl+K or "/" focuses symbol search
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      const isCmdK = (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k";
      const isSlash = e.key === "/" && !typing;
      if ((isCmdK || isSlash) && !drawerOpen) {
        e.preventDefault();
        const isMd = window.matchMedia?.("(min-width: 768px)").matches ?? true;
        const el = isMd ? topSearchRef.current : mobileSearchRef.current;
        el?.focus();
        el?.select();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  const navigateSymbol = useCallback(
    (raw: string, dest: "stock" | "trend" | "research" = "stock") => {
      const symbol = raw.trim().toUpperCase();
      if (!symbol) return;
      rememberSymbol(symbol);
      setQuery("");
      setSearchFocused(false);
      if (dest === "trend") {
        router.push(`/trend?symbol=${encodeURIComponent(symbol)}`);
      } else if (dest === "research") {
        router.push(`/research?symbol=${encodeURIComponent(symbol)}`);
      } else {
        router.push(`/stock/${encodeURIComponent(symbol)}`);
      }
    },
    [router],
  );

  const submitSearch = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      navigateSymbol(query, "stock");
    },
    [query, navigateSymbol],
  );

  const totalNotif = trendUnread + pendingOrders;
  const modeMeta = modeBadgeMeta(policy);
  const healthOk = health ? health.database_connected && health.status === "HEALTHY" : null;

  return (
    <>
      {/* Desktop (md+): Glacier Glass Left Sidebar (220px expanded <-> 68px icon rail) */}
      <aside
        aria-label="侧边栏"
        className={clsx(
          "glass-sidebar fixed left-0 top-0 z-40 hidden h-screen flex-col transition-[width] duration-200 md:flex",
          collapsed ? "w-[68px] items-center" : "w-[220px]",
        )}
      >
        {/* Translucent glacier snow-peak & ice lake illustration at bottom of sidebar */}
        {!collapsed ? <GlacierSidebarBackdrop /> : null}

        {/* Top Brand Lockup */}
        <div
          className={clsx(
            "relative z-10 flex h-[60px] w-full shrink-0 items-center",
            collapsed ? "justify-center px-1" : "justify-between px-3.5",
          )}
        >
          <Link
            href="/"
            aria-label="QuantPilot AI 投资工作台"
            className="flex min-w-0 items-center gap-2.5"
          >
            <QuantPilotLogo className="h-9 w-9" />
            {!collapsed ? (
              <span className="min-w-0">
                <span className="block truncate text-[15px] font-bold tracking-tight text-ink">
                  QuantPilot AI
                </span>
                <span className="block truncate text-[10.5px] tracking-[0.02em] text-muted">
                  AI 投研 · 量化决策
                </span>
              </span>
            ) : null}
          </Link>
          {!collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="折叠侧边栏"
              aria-label="折叠侧边栏"
              className="rounded-control p-1.5 text-muted transition-colors hover:bg-white/70 hover:text-ink"
            >
              <PanelLeftClose className="h-4 w-4" aria-hidden />
            </button>
          ) : null}
        </div>

        {/* Navigation Links */}
        <nav aria-label="主导航" className="relative z-10 min-h-0 w-full flex-1 overflow-y-auto px-2.5 py-2">
          <ul className="space-y-1">
            {SIDEBAR_NAV.map((item) => {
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
                      "relative flex w-full rounded-[12px] transition-all duration-150",
                      collapsed
                        ? "flex-col items-center gap-1 px-1 py-2"
                        : "items-center gap-2.5 px-3 py-2.5",
                      active
                        ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-[0_6px_16px_rgba(36,116,233,0.28)]"
                        : "text-inkSoft hover:bg-white/65 hover:text-ink",
                    )}
                  >
                    <Icon
                      className={clsx(
                        "shrink-0",
                        collapsed ? "h-[18px] w-[18px]" : "h-[17px] w-[17px]",
                        active ? "text-white" : "text-[#47688C]",
                      )}
                      aria-hidden
                    />
                    {collapsed ? (
                      <>
                        <span className="whitespace-nowrap text-[10.5px] font-medium leading-none tracking-tight">
                          {item.shortLabel}
                        </span>
                        {badge > 0 ? (
                          <span className="num absolute right-1.5 top-1.5 rounded-full bg-negative px-1 text-[9px] font-semibold leading-tight text-white shadow-sm">
                            {badge > 9 ? "9+" : badge}
                          </span>
                        ) : null}
                      </>
                    ) : (
                      <>
                        <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium leading-tight">
                          {item.label}
                        </span>
                        {badge > 0 ? (
                          <span
                            className={clsx(
                              "num rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold leading-none",
                              active ? "bg-white/25 text-white" : "bg-negative text-white",
                            )}
                          >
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

          {/* Recent Symbols */}
          {!collapsed && recent.length > 0 ? (
            <div className="mt-4 border-t border-line px-1 pt-3">
              <div className="text-[10.5px] font-medium uppercase tracking-wider text-muted">最近查看</div>
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {recent.map((s) => (
                  <li key={s}>
                    <Link
                      href={`/stock/${encodeURIComponent(s)}`}
                      className="num inline-block rounded-pill border border-white/80 bg-white/75 px-2.5 py-0.5 text-micro font-medium text-inkSoft shadow-sm transition-all hover:-translate-y-[1px] hover:border-accent/40 hover:bg-white hover:text-accentStrong"
                    >
                      {s}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </nav>

        {/* Bottom System Health Card (or Expand Button when collapsed) */}
        <div
          className={clsx(
            "relative z-10 w-full shrink-0",
            collapsed ? "flex justify-center border-t border-line py-2.5" : "p-3",
          )}
        >
          {collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="展开侧边栏"
              aria-label="展开侧边栏"
              className="rounded-control p-2 text-muted transition-colors hover:bg-white/75 hover:text-ink"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden />
            </button>
          ) : (
            <Link
              href="/settings"
              className="block rounded-[14px] border border-white/88 bg-white/82 px-3 py-2.5 shadow-subcard backdrop-blur-md transition-all hover:bg-white/95"
              title="查看系统健康与数据源状态"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-label font-semibold text-ink">QuantPilot AI</span>
                <span className="rounded-pill bg-accentSoft px-1.5 py-0.5 text-[10px] font-semibold text-accentStrong">
                  v{health?.version || "3.0"}
                </span>
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 text-micro text-muted">
                <span
                  className={clsx(
                    "h-2 w-2 shrink-0 rounded-full",
                    healthOk === true
                      ? "bg-positive shadow-[0_0_0_3px_rgba(19,131,79,0.16)]"
                      : healthOk === false
                        ? "bg-caution"
                        : "bg-mutedSoft",
                  )}
                  aria-hidden
                />
                <span className="truncate">
                  {healthOk === true
                    ? "系统运行正常"
                    : healthOk === false
                      ? "部分服务降级"
                      : "正在检测服务状态"}
                </span>
              </div>
            </Link>
          )}
        </div>
      </aside>

      {/* Desktop (md+) Sticky Glacier Top Toolbar */}
      <header
        className={clsx(
          "glass-topbar sticky top-0 z-30 hidden h-[60px] items-center transition-[padding-left] duration-200 md:flex",
          collapsed ? "pl-[68px]" : "pl-[220px]",
        )}
      >
        <div className="mx-auto flex w-full max-w-[1620px] items-center justify-between gap-3 px-4 lg:px-5">
          {/* Quick Route Tabs (white capsule + centered blue underline for active) */}
          <nav aria-label="快捷导航" className="flex items-center gap-1 overflow-x-auto">
            {TOP_NAV.map((tab) => {
              const active = isActive(pathname, tab.href);
              return (
                <Link
                  key={tab.href}
                  href={tab.href}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "relative whitespace-nowrap rounded-pill px-3.5 py-1.5 text-body font-medium transition-all duration-150",
                    active
                      ? "bg-white/95 font-semibold text-ink shadow-[0_3px_12px_rgba(50,96,150,0.09)] ring-1 ring-white"
                      : "text-inkSoft hover:bg-white/55 hover:text-ink",
                  )}
                >
                  {tab.label}
                  {active ? (
                    <span
                      aria-hidden
                      className="absolute bottom-0.5 left-1/2 h-[2.5px] w-5 -translate-x-1/2 rounded-full bg-accent"
                    />
                  ) : null}
                </Link>
              );
            })}
          </nav>

          {/* Right Controls: Global Search (⌘K) + Notifications + Clarity Toggle + Execution Mode */}
          <div className="flex shrink-0 items-center gap-2">
            {/* Global Symbol Search Pill */}
            <div className="relative">
              <form role="search" onSubmit={submitSearch}>
                <label htmlFor="glacier-global-search" className="sr-only">
                  搜索股票代码
                </label>
                <div
                  className={clsx(
                    "flex h-9 w-[220px] items-center gap-2 rounded-pill border bg-white/80 px-3 shadow-[inset_0_1px_2px_rgba(50,96,150,0.06)] transition-all lg:w-[270px]",
                    searchFocused
                      ? "border-accent/55 bg-white ring-2 ring-accent/20"
                      : "border-white/90 hover:bg-white/95",
                  )}
                >
                  <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
                  <input
                    id="glacier-global-search"
                    ref={topSearchRef}
                    value={query}
                    onFocus={() => setSearchFocused(true)}
                    onBlur={() => window.setTimeout(() => setSearchFocused(false), 160)}
                    onChange={(e) => setQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        setSearchFocused(false);
                        e.currentTarget.blur();
                      }
                    }}
                    placeholder="搜索股票 / 代码 / 研报..."
                    autoComplete="off"
                    spellCheck={false}
                    className="w-full min-w-0 bg-transparent text-label text-ink placeholder:text-mutedSoft focus:outline-none"
                  />
                  <kbd className="hidden shrink-0 rounded-md border border-line bg-[#EEF5FC] px-1.5 py-0.5 font-sans text-[10px] font-medium text-muted sm:inline-block">
                    ⌘K
                  </kbd>
                </div>
              </form>

              {/* Quick action dropdown when typing or focused */}
              {searchFocused && (query.trim().length > 0 || recent.length > 0) ? (
                <div className="glass-card-dense absolute right-0 top-11 z-50 w-[300px] p-2.5 shadow-raised">
                  {query.trim() ? (
                    <div className="space-y-1">
                      <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">直达标的</div>
                      <button
                        type="button"
                        onMouseDown={() => navigateSymbol(query, "stock")}
                        className="flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                      >
                        <span>
                          个股深挖 · <strong className="num uppercase">{query.trim()}</strong>
                        </span>
                        <span className="text-nano text-muted">Enter</span>
                      </button>
                      <button
                        type="button"
                        onMouseDown={() => navigateSymbol(query, "trend")}
                        className="flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                      >
                        <span>
                          缠论 K 线趋势 · <strong className="num uppercase">{query.trim()}</strong>
                        </span>
                        <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                      </button>
                      <button
                        type="button"
                        onMouseDown={() => navigateSymbol(query, "research")}
                        className="flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                      >
                        <span>
                          AI 证据链研报 · <strong className="num uppercase">{query.trim()}</strong>
                        </span>
                        <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
                      </button>
                    </div>
                  ) : (
                    <div>
                      <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">最近查看</div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5 px-1">
                        {recent.map((sym) => (
                          <button
                            key={sym}
                            type="button"
                            onMouseDown={() => navigateSymbol(sym, "stock")}
                            className="num rounded-pill border border-line bg-white px-2.5 py-1 text-micro font-medium text-ink hover:border-accent hover:text-accentStrong"
                          >
                            {sym}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : null}
            </div>

            {/* Notification Bell Popover */}
            <div ref={notifRef} className="relative">
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                aria-label="查看结构变化与待审批提醒"
                aria-expanded={notifOpen}
                className="relative flex h-9 w-9 items-center justify-center rounded-pill border border-white/85 bg-white/80 text-inkSoft shadow-sm transition-all hover:bg-white hover:text-ink"
              >
                <Bell className="h-4 w-4" aria-hidden />
                {totalNotif > 0 ? (
                  <span
                    className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-negative ring-2 ring-white"
                    aria-hidden
                  />
                ) : null}
              </button>

              {notifOpen ? (
                <div className="glass-card-dense absolute right-0 top-11 z-50 w-[330px] overflow-hidden shadow-raised">
                  <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
                    <span className="text-label font-semibold text-ink">实时提醒与待审批</span>
                    <span className="num text-nano text-muted">共 {totalNotif} 项</span>
                  </div>
                  <div className="max-h-72 space-y-1.5 overflow-y-auto p-2.5">
                    {pendingOrders > 0 ? (
                      <Link
                        href="/trading?tab=orders"
                        onClick={() => setNotifOpen(false)}
                        className="flex items-center justify-between rounded-subcard border border-caution/25 bg-cautionSoft/80 px-3 py-2 text-label text-ink hover:bg-cautionSoft"
                      >
                        <span className="font-medium">半自动待人工确认委托</span>
                        <span className="num rounded-pill bg-caution px-2 py-0.5 text-nano font-semibold text-white">
                          {pendingOrders} 笔
                        </span>
                      </Link>
                    ) : null}
                    {recentAlerts.length > 0 ? (
                      recentAlerts.map((al) => (
                        <Link
                          key={al.id}
                          href={`/trend?symbol=${encodeURIComponent(al.symbol)}`}
                          onClick={() => setNotifOpen(false)}
                          className="block rounded-subcard border border-line bg-white/80 px-3 py-2 transition-colors hover:bg-accentSoft/45"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="num text-label font-semibold text-ink">{al.symbol}</span>
                            <span className="text-nano text-accentStrong">{al.new_state_label}</span>
                          </div>
                          <p className="mt-0.5 line-clamp-2 text-micro text-muted">{al.title}</p>
                        </Link>
                      ))
                    ) : pendingOrders === 0 ? (
                      <div className="py-5 text-center text-label text-muted">暂无未读结构变化或待审单</div>
                    ) : null}
                  </div>
                  <div className="flex items-center justify-between border-t border-line bg-[#F1F7FD]/80 px-3.5 py-2 text-micro">
                    <Link
                      href="/signals"
                      onClick={() => setNotifOpen(false)}
                      className="font-medium text-accentStrong hover:underline"
                    >
                      前往信号中心
                    </Link>
                    <Link
                      href="/trend"
                      onClick={() => setNotifOpen(false)}
                      className="font-medium text-accentStrong hover:underline"
                    >
                      查看趋势监测 →
                    </Link>
                  </div>
                </div>
              ) : null}
            </div>

            {/* Glass Clarity Mode Toggle */}
            <button
              type="button"
              onClick={toggleClarity}
              title={crispMode ? "当前：高清晰玻璃模式（点击切回通透冰川）" : "当前：通透冰川模式（点击切换高清晰）"}
              aria-label="切换玻璃通透度"
              className="flex h-9 w-9 items-center justify-center rounded-pill border border-white/85 bg-white/80 text-inkSoft shadow-sm transition-all hover:bg-white hover:text-accentStrong"
            >
              {crispMode ? (
                <Sparkles className="h-4 w-4 text-accent" aria-hidden />
              ) : (
                <Sun className="h-4 w-4" aria-hidden />
              )}
            </button>

            {/* Execution Mode / Account Pill */}
            <Link
              href="/trading?tab=accounts"
              title="点击管理券商账户与三档交易安全模式"
              className="flex h-9 items-center gap-2 rounded-pill border border-white/90 bg-white/85 pl-1.5 pr-3 shadow-sm transition-all hover:bg-white hover:shadow-subcard"
            >
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-[#45B9F5] to-[#2474E9] text-[11px] font-bold text-white shadow-sm">
                QP
              </span>
              <span className="flex items-center gap-1.5 text-micro font-medium text-ink">
                <span className={clsx("h-1.5 w-1.5 rounded-full", modeMeta.dot)} aria-hidden />
                {modeMeta.label}
              </span>
            </Link>
          </div>
        </div>
      </header>

      {/* Mobile / Narrow (< md): Glacier Glass Top Bar + Slide-over Drawer */}
      <header className="glass-topbar sticky top-0 z-30 md:hidden">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-2.5 px-3">
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="flex h-11 w-11 items-center justify-center rounded-control text-inkSoft hover:bg-white/70 hover:text-ink"
            aria-label="打开导航菜单"
            aria-expanded={drawerOpen}
            aria-controls={drawerOpen ? "mobile-nav" : undefined}
          >
            <Menu className="h-5 w-5" aria-hidden />
          </button>

          <Link href="/" className="flex shrink-0 items-center gap-1.5" aria-label="QuantPilot AI 工作台">
            <QuantPilotLogo className="h-7 w-7" />
            <span className="text-[14px] font-bold tracking-tight text-ink">QuantPilot AI</span>
          </Link>

          <form onSubmit={submitSearch} className="ml-auto flex items-center" role="search">
            <label htmlFor="symbol-search-mobile" className="sr-only">
              搜索股票代码
            </label>
            <div className="flex h-9 items-center gap-1.5 rounded-pill border border-white/90 bg-white/85 px-2.5 shadow-sm focus-within:border-accent/50">
              <Search className="h-3.5 w-3.5 text-muted" aria-hidden />
              <input
                id="symbol-search-mobile"
                ref={mobileSearchRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜代码..."
                autoComplete="off"
                spellCheck={false}
                className="w-24 bg-transparent text-label uppercase text-ink placeholder:normal-case placeholder:text-mutedSoft focus:outline-none sm:w-32"
              />
            </div>
            <button type="submit" className="sr-only">
              搜索
            </button>
          </form>

          <Link
            href="/signals"
            aria-label="提醒中心"
            className="relative flex h-10 w-10 items-center justify-center rounded-pill border border-white/85 bg-white/80 text-inkSoft"
          >
            <Bell className="h-4 w-4" aria-hidden />
            {totalNotif > 0 ? (
              <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-negative ring-2 ring-white" />
            ) : null}
          </Link>
        </div>

        {drawerOpen ? (
          <div className="fixed inset-0 z-50 md:hidden" role="presentation">
            <div
              className="absolute inset-0 bg-[#112440]/35 backdrop-blur-[3px]"
              onClick={() => setDrawerOpen(false)}
              aria-hidden
            />
            <div
              id="mobile-nav"
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-label="导航菜单"
              className="glass-sidebar relative flex h-full w-[86%] max-w-xs flex-col shadow-raised"
            >
              <GlacierSidebarBackdrop />
              <div className="relative z-10 flex h-14 items-center justify-between border-b border-line px-4">
                <div className="flex items-center gap-2">
                  <QuantPilotLogo className="h-7 w-7" />
                  <span className="text-body font-bold text-ink">QuantPilot AI</span>
                </div>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  className="flex h-10 w-10 items-center justify-center rounded-control text-muted hover:bg-white/75 hover:text-ink"
                  aria-label="关闭导航菜单"
                >
                  <X className="h-5 w-5" aria-hidden />
                </button>
              </div>

              <nav aria-label="移动端导航" className="relative z-10 flex-1 overflow-y-auto px-2.5 py-3">
                <ul className="space-y-1">
                  {SIDEBAR_NAV.map((item) => {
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
                            "flex min-h-[44px] items-center gap-3 rounded-[12px] px-3 py-2.5 transition-all",
                            active
                              ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                              : "text-inkSoft hover:bg-white/70 hover:text-ink",
                          )}
                        >
                          <Icon className={clsx("h-4 w-4 shrink-0", active ? "text-white" : "text-muted")} aria-hidden />
                          <span className="min-w-0 flex-1">
                            <span className="block text-body font-medium">{item.label}</span>
                            <span className={clsx("block text-nano", active ? "text-white/80" : "text-muted")}>
                              {item.desc}
                            </span>
                          </span>
                          {badge > 0 ? (
                            <span className="num rounded-full bg-negative px-1.5 py-0.5 text-nano font-semibold text-white">
                              {badge}
                            </span>
                          ) : null}
                          <ChevronRight className={clsx("h-4 w-4", active ? "text-white/75" : "text-mutedSoft")} aria-hidden />
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </nav>

              <div className="relative z-10 border-t border-line bg-white/75 px-4 py-3 text-micro text-muted">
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
    <footer className="border-t border-white/70 bg-white/55 px-4 py-3.5 backdrop-blur-md md:px-5">
      <div className="mx-auto flex w-full max-w-[1620px] flex-wrap items-center justify-between gap-2 text-micro text-muted">
        <div>
          <span className="font-semibold text-ink">QuantPilot AI v3.0</span>
          <span className="mx-2">·</span>
          跨市场投研与生产级量化交易工作台（<code className="font-mono text-inkSoft">measured_v2</code> + 缠论结构 + 硬风控保护）
        </div>
        <div>仅作研究与模拟盘验证，不构成任何投资建议</div>
      </div>
    </footer>
  );
}
