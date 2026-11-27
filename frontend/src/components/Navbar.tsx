"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  Bell,
  BookOpenText,
  CheckCheck,
  ChevronRight,
  CircleAlert,
  Compass,
  Contrast,
  Eye,
  EyeOff,
  FlaskConical,
  Home,
  Menu,
  Moon,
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
  markTrendAlertsRead,
  type RiskPolicyData,
  type SystemHealth,
  type TrendAlertItem,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  RECENT_SYMBOLS_KEY,
  labelTrendChange,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
import { usePresence } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";
import { IconSwap, useToast } from "@/components/motion";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";

const SIDEBAR_NAV = [
  { href: "/", label: "投资工作台", shortLabel: "工作台", desc: "总览 · 脉搏 · 决策", icon: Home },
  { href: "/predictions", label: "AI 预测", shortLabel: "预测", desc: "5Y 校准 · 15D 推演", icon: Sparkles },
  { href: "/trend", label: "K 线趋势", shortLabel: "趋势", desc: "缠论 · 共振 · 回放", icon: TrendingUp },
  { href: "/research", label: "AI 研报", shortLabel: "研报", desc: "证据链 · 反方压测", icon: BookOpenText },
  { href: "/screener", label: "选股雷达", shortLabel: "选股", desc: "多因子横截面扫描", icon: Compass },
  { href: "/strategy", label: "策略实验室", shortLabel: "策略", desc: "回测 · WFO · 风险平价", icon: FlaskConical },
  { href: "/signals", label: "信号中心", shortLabel: "信号", desc: "L1 / L2 / 晨报 · 周报", icon: CircleAlert },
  { href: "/trading", label: "自动交易", shortLabel: "交易", desc: "券商 · 组合压测 · 机器人", icon: ShieldCheck },
  { href: "/settings", label: "系统配置", shortLabel: "配置", desc: "数据源 · LLM · 推送", icon: Settings2 },
] as const;

/** Top bar quick-jump tabs aligned 1:1 in order and terminology with the sidebar. */
const TOP_NAV = [
  { href: "/", label: "工作台" },
  { href: "/predictions", label: "AI 预测" },
  { href: "/trend", label: "K 线趋势" },
  { href: "/research", label: "AI 研报" },
  { href: "/screener", label: "选股雷达" },
  { href: "/strategy", label: "策略实验室" },
  { href: "/signals", label: "信号中心" },
  { href: "/trading", label: "自动交易" },
] as const;

const CLARITY_KEY = "qp.glacierClarity";

function readRecent(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_SYMBOLS_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter((x) => typeof x === "string").slice(0, 6) : [];
  } catch {
    return [];
  }
}

export function rememberSymbol(symbol: string) {
  rememberSymbolGlobal(symbol);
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

type HealthStatus = "checking" | "ok" | "degraded" | "offline";

export function NavBar({
  collapsed = false,
  onToggleCollapse,
}: {
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { toast } = useToast();
  const { isDark, toggleTheme, privacyMasked, togglePrivacy } = usePreferences();

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeSearchIdx, setActiveSearchIdx] = useState(0);
  const [crispMode, setCrispMode] = useState(false);

  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const [trendUnread, setTrendUnread] = useState<number>(0);
  const [recentAlerts, setRecentAlerts] = useState<TrendAlertItem[]>([]);
  const [pendingOrders, setPendingOrders] = useState<number>(0);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [healthStatus, setHealthStatus] = useState<HealthStatus>("checking");
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);
  const [markingAll, setMarkingAll] = useState(false);

  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const notifRef = useRef<HTMLDivElement | null>(null);
  const mobileNotifRef = useRef<HTMLDivElement | null>(null);
  const topSearchRef = useRef<HTMLInputElement | null>(null);
  const mobileSearchRef = useRef<HTMLInputElement | null>(null);

  // Presence lifecycles for interruptible enter & exit animations
  const searchDropdownOpen = searchFocused;
  const searchPresence = usePresence(searchDropdownOpen, 170);
  const notifPresence = usePresence(notifOpen, 170);
  const drawerPresence = usePresence(drawerOpen, 260);

  // Sliding frosted capsule indicator for desktop TOP_NAV
  const topNavRef = useRef<HTMLElement | null>(null);
  const topNavItemRefs = useRef<Record<string, HTMLAnchorElement | null>>({});
  const topNavMeasured = useRef(false);
  const [topPill, setTopPill] = useState({ x: 0, w: 0, ready: false, animate: false });

  const activeTopHref = useMemo(
    () => TOP_NAV.find((t) => isActive(pathname, t.href))?.href || null,
    [pathname],
  );

  const measureTopNav = useCallback(
    (animate: boolean) => {
      if (!activeTopHref) {
        setTopPill((p) => (p.ready ? { ...p, ready: false } : p));
        return;
      }
      const el = topNavItemRefs.current[activeTopHref];
      if (!el) return;
      const x = el.offsetLeft;
      const w = el.offsetWidth;
      setTopPill((prev) => {
        if (prev.ready && prev.x === x && prev.w === w) return prev;
        return { x, w, ready: true, animate: animate && topNavMeasured.current };
      });
      topNavMeasured.current = true;
    },
    [activeTopHref],
  );

  useLayoutEffect(() => {
    measureTopNav(true);
  }, [measureTopNav]);

  useEffect(() => {
    const node = topNavRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measureTopNav(false));
    ro.observe(node);
    return () => ro.disconnect();
  }, [measureTopNav]);

  // Sliding blue pill indicator for desktop SIDEBAR_NAV
  const sideListRef = useRef<HTMLDivElement | null>(null);
  const sideItemRefs = useRef<Record<string, HTMLAnchorElement | null>>({});
  const sideMeasured = useRef(false);
  const [sidePill, setSidePill] = useState({ y: 0, h: 0, ready: false, animate: false });

  const activeSideHref = useMemo(
    () => SIDEBAR_NAV.find((t) => isActive(pathname, t.href))?.href || null,
    [pathname],
  );

  const measureSideNav = useCallback(
    (animate: boolean) => {
      if (!activeSideHref) {
        setSidePill((p) => (p.ready ? { ...p, ready: false } : p));
        return;
      }
      const listEl = sideListRef.current;
      const el = sideItemRefs.current[activeSideHref];
      if (!listEl || !el) return;
      const listRect = listEl.getBoundingClientRect();
      const itemRect = el.getBoundingClientRect();
      const y = Math.round((itemRect.top - listRect.top) * 10) / 10;
      const h = Math.round(itemRect.height * 10) / 10;
      if (h <= 0) return;
      setSidePill((prev) => {
        if (prev.ready && prev.y === y && prev.h === h) return prev;
        return { y, h, ready: true, animate: animate && sideMeasured.current };
      });
      sideMeasured.current = true;
    },
    [activeSideHref],
  );

  useLayoutEffect(() => {
    measureSideNav(true);
  }, [measureSideNav, collapsed]);

  useEffect(() => {
    const node = sideListRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measureSideNav(false));
    ro.observe(node);
    return () => ro.disconnect();
  }, [measureSideNav]);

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
    const next = !crispMode;
    setCrispMode(next);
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
    toast({
      tone: "info",
      title: next ? "已切换为高清晰读数模式" : "已切回冰川通透模式",
      description: next ? "已降低玻璃透明感以提升密集表格对比度。" : "恢复冰川晨光半透明磨砂层次。",
      durationMs: 2400,
    });
  };

  // Fetch real unread counts, risk mode & system health (never hangs silently when offline)
  useEffect(() => {
    let cancelled = false;
    fetchTrendAlerts(true, 6)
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
        if (!cancelled) {
          setHealth(res);
          setHealthStatus(res.database_connected && res.status === "HEALTHY" ? "ok" : "degraded");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHealth(null);
          setHealthStatus("offline");
        }
      });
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
      const target = e.target as Node;
      const inDesktop = notifRef.current?.contains(target);
      const inMobile = mobileNotifRef.current?.contains(target);
      if (!inDesktop && !inMobile) setNotifOpen(false);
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

  // Drawer accessibility: Escape, focus trap, scroll lock (reads drawerRef lazily after portal mount)
  useEffect(() => {
    if (!drawerOpen || !drawerPresence.mounted) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const desktop = window.matchMedia?.("(min-width: 768px)");
    const onBreakpoint = () => {
      if (desktop?.matches) setDrawerOpen(false);
    };
    desktop?.addEventListener?.("change", onBreakpoint);

    const focusables = () =>
      Array.from(
        drawerRef.current?.querySelectorAll<HTMLElement>(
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
      desktop?.removeEventListener?.("change", onBreakpoint);
      document.body.style.overflow = bodyOverflow;
      (previouslyFocused || menuButtonRef.current)?.focus?.();
    };
  }, [drawerOpen, drawerPresence.mounted]);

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

  // Smart symbol suggestions matching ticker, Chinese/English names, and numeric A/HK codes
  const normalizedQuery = useMemo(() => normalizeSymbolInput(query), [query]);
  const [hasKeyboardSelection, setHasKeyboardSelection] = useState(false);
  const matchedSymbols = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return POPULAR_SYMBOLS.slice(0, 6);
    return POPULAR_SYMBOLS.filter(
      (p) =>
        p.symbol.toLowerCase().includes(q) ||
        p.name.toLowerCase().includes(q) ||
        p.aliases.some((a) => a.includes(q)),
    ).slice(0, 5);
  }, [query]);

  useEffect(() => {
    setActiveSearchIdx(0);
    setHasKeyboardSelection(false);
  }, [query]);

  const navigateSymbol = useCallback(
    (raw: string, dest: "stock" | "trend" | "research" = "stock") => {
      const symbol = normalizeSymbolInput(raw);
      if (!symbol) return;
      rememberSymbolGlobal(symbol);
      setRecent(readRecent());
      setQuery("");
      setSearchFocused(false);
      setHasKeyboardSelection(false);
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
      const raw = query.trim();
      if (!raw) return;
      if (hasKeyboardSelection && matchedSymbols[activeSearchIdx]) {
        navigateSymbol(matchedSymbols[activeSearchIdx].symbol, "stock");
        return;
      }
      const qLow = raw.toLowerCase();
      const exactMatch = POPULAR_SYMBOLS.find(
        (p) =>
          p.symbol.toLowerCase() === qLow ||
          p.name.toLowerCase() === qLow ||
          p.aliases.some((a) => a.toLowerCase() === qLow),
      );
      if (exactMatch) {
        navigateSymbol(exactMatch.symbol, "stock");
        return;
      }
      navigateSymbol(raw, "stock");
    },
    [query, hasKeyboardSelection, matchedSymbols, activeSearchIdx, navigateSymbol],
  );

  const handleMarkAllRead = async () => {
    if (markingAll || trendUnread === 0) return;
    setMarkingAll(true);
    try {
      await markTrendAlertsRead({ all: true });
      setTrendUnread(0);
      setRecentAlerts([]);
      toast({ tone: "success", title: "已将所有结构提醒标为已读", durationMs: 2500 });
    } catch {
      toast({ tone: "danger", title: "标记已读失败", description: "请稍后重试。" });
    } finally {
      setMarkingAll(false);
    }
  };

  const handleClickAlert = (al: TrendAlertItem) => {
    setNotifOpen(false);
    markTrendAlertsRead({ alert_id: al.id })
      .then((r) => {
        setTrendUnread(r.unread_count);
        setRecentAlerts((prev) => prev.filter((x) => x.id !== al.id));
      })
      .catch(() => {});
  };

  const totalNotif = trendUnread + pendingOrders;
  const modeMeta = modeBadgeMeta(policy);

  const renderNotifPopover = (alignClass = "right-0 top-11") =>
    notifPresence.mounted ? (
      <div
        className={clsx(
          "glass-card-dense absolute z-50 w-[min(330px,calc(100vw-24px))] origin-top-right overflow-hidden shadow-raised",
          "transition-[transform,opacity] duration-fast ease-out-expo",
          alignClass,
          notifPresence.state === "open"
            ? "translate-y-0 scale-100 opacity-100"
            : "-translate-y-1.5 scale-[0.96] opacity-0",
        )}
      >
        <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
          <span className="text-label font-semibold text-ink">
            实时提醒与待审批
            {totalNotif > 0 ? (
              <span className="num ml-1.5 rounded-pill bg-accentSoft px-1.5 py-0.5 text-[10px] font-semibold text-accentStrong">
                {totalNotif}
              </span>
            ) : null}
          </span>
          {trendUnread > 0 ? (
            <button
              type="button"
              disabled={markingAll}
              onClick={handleMarkAllRead}
              className="pressable inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-nano font-medium text-accentStrong hover:bg-accentSoft/80 disabled:opacity-50"
            >
              <CheckCheck className="h-3 w-3" aria-hidden />
              全部已读
            </button>
          ) : (
            <span className="text-nano text-muted">已清空</span>
          )}
        </div>
        <div className="max-h-72 space-y-1.5 overflow-y-auto p-2.5">
          {pendingOrders > 0 ? (
            <Link
              href="/trading?tab=orders"
              onClick={() => setNotifOpen(false)}
              className="pressable flex items-center justify-between rounded-subcard border border-caution/25 bg-cautionSoft/85 px-3 py-2 text-label text-ink hover:bg-cautionSoft"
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
                onClick={() => handleClickAlert(al)}
                className="pressable block rounded-subcard border border-line bg-white/85 px-3 py-2 hover:bg-accentSoft/45"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="num text-label font-semibold text-ink">{al.symbol}</span>
                  <span className="text-nano font-medium text-accentStrong">
                    {al.new_state_label || labelTrendChange(al.change_type)}
                  </span>
                </div>
                <p className="mt-0.5 line-clamp-2 text-micro text-muted">{al.title}</p>
              </Link>
            ))
          ) : pendingOrders === 0 ? (
            <div className="py-5 text-center text-label text-muted">暂无未读结构变化或待审单</div>
          ) : null}
        </div>
        <div className="flex items-center justify-between border-t border-line bg-[#F1F7FD]/85 px-3.5 py-2 text-micro dark:bg-panelAlt/90">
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
            className="group inline-flex items-center gap-0.5 font-medium text-accentStrong hover:underline"
          >
            查看趋势监测
            <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
      </div>
    ) : null;

  return (
    <>
      {/* Desktop (md+): Glacier Glass Left Sidebar (220px expanded <-> 68px icon rail) */}
      <aside
        aria-label="侧边栏"
        className={clsx(
          "glass-sidebar fixed left-0 top-0 z-40 hidden h-screen flex-col transition-[width] duration-gentle ease-in-out-apple md:flex",
          collapsed ? "w-[68px]" : "w-[220px]",
        )}
      >
        {/* Translucent glacier snow-peak & ice lake illustration smoothly fades during collapse */}
        <div
          className={clsx(
            "pointer-events-none transition-opacity duration-normal ease-in-out-apple",
            collapsed ? "opacity-0" : "opacity-100",
          )}
        >
          <GlacierSidebarBackdrop />
        </div>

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
            className="pressable flex min-w-0 items-center gap-2.5"
          >
            <QuantPilotLogo className="h-9 w-9" />
            <span
              className={clsx(
                "min-w-0 overflow-hidden transition-[opacity,max-width] duration-normal ease-in-out-apple",
                collapsed ? "max-w-0 opacity-0" : "max-w-[130px] opacity-100",
              )}
            >
              <span className="block truncate text-[15px] font-bold tracking-tight text-ink">
                QuantPilot AI
              </span>
              <span className="block truncate text-[10.5px] tracking-[0.02em] text-muted">
                AI 投研 · 量化决策
              </span>
            </span>
          </Link>
          {!collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="折叠侧边栏"
              aria-label="折叠侧边栏"
              className="pressable rounded-control p-1.5 text-muted hover:bg-white/75 hover:text-ink"
            >
              <PanelLeftClose className="h-4 w-4" aria-hidden />
            </button>
          ) : null}
        </div>

        {/* Navigation Links with Smooth Vertical Sliding Active Pill */}
        <nav aria-label="主导航" className="relative z-10 min-h-0 w-full flex-1 overflow-y-auto px-2.5 py-2">
          <div ref={sideListRef} className="relative">
            {sidePill.ready ? (
              <span
                aria-hidden
                data-qp-sidebar-pill="true"
                style={{
                  height: sidePill.h,
                  transform: `translate3d(0, ${sidePill.y}px, 0)`,
                }}
                className={clsx(
                  "pointer-events-none absolute inset-x-0 top-0 z-0 rounded-[12px] bg-gradient-to-r from-[#45B9F5] to-[#2474E9] shadow-[0_6px_16px_rgba(36,116,233,0.28)]",
                  sidePill.animate && "transition-[transform,height] duration-normal ease-spring",
                )}
              />
            ) : null}
            <ul className="relative z-10 flex flex-col gap-1">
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
                      ref={(el) => {
                        sideItemRefs.current[item.href] = el;
                      }}
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      aria-label={`${item.label}（${item.desc}）`}
                      title={collapsed ? `${item.label} · ${item.desc}` : undefined}
                      className={clsx(
                        "pressable relative flex w-full rounded-[12px]",
                        collapsed
                          ? "flex-col items-center gap-1 px-1 py-2"
                          : "items-center gap-2.5 px-3 py-2.5",
                        active ? "text-white" : "text-inkSoft hover:bg-white/65 hover:text-ink",
                      )}
                    >
                      <Icon
                        className={clsx(
                          "shrink-0 transition-colors duration-fast",
                          collapsed ? "h-[18px] w-[18px]" : "h-[17px] w-[17px]",
                          active ? "text-white" : "text-[#47688C] dark:text-inkSoft",
                        )}
                        aria-hidden
                      />
                      {collapsed ? (
                        <>
                          <span className="whitespace-nowrap text-[10.5px] font-medium leading-none tracking-tight">
                            {item.shortLabel}
                          </span>
                          {badge > 0 ? (
                            <span className="num animate-qp-badge-pop absolute right-1.5 top-1.5 rounded-full bg-negative px-1 text-[9px] font-semibold leading-tight text-white shadow-sm">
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
                                "num animate-qp-badge-pop rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold leading-none",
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
          </div>

          {/* Recent Symbols */}
          {!collapsed && recent.length > 0 ? (
            <div className="mt-4 border-t border-line px-1 pt-3">
              <div className="text-[10.5px] font-medium uppercase tracking-wider text-muted">最近查看</div>
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {recent.map((s) => (
                  <li key={s}>
                    <Link
                      href={`/stock/${encodeURIComponent(s)}`}
                      className="num pressable inline-block rounded-pill border border-white/85 bg-white/80 px-2.5 py-0.5 text-micro font-medium text-inkSoft shadow-sm hover:-translate-y-[1px] hover:border-accent/40 hover:bg-white hover:text-accentStrong"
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
              className="pressable rounded-control p-2 text-muted hover:bg-white/80 hover:text-ink"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden />
            </button>
          ) : (
            <Link
              href="/settings"
              className="pressable-tile block rounded-[14px] border border-white/88 bg-white/84 px-3 py-2.5 shadow-subcard backdrop-blur-md hover:bg-white/95 dark:border-line dark:bg-panelAlt/90 dark:hover:bg-panel"
              title="查看系统健康与数据源状态"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-label font-semibold text-ink">QuantPilot AI</span>
                <span className="rounded-pill bg-accentSoft px-1.5 py-0.5 text-[10px] font-semibold text-accentStrong">
                  v{health?.version || "3.8.0"}
                </span>
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 text-micro text-muted">
                <span
                  className={clsx(
                    "h-2 w-2 shrink-0 rounded-full",
                    healthStatus === "ok"
                      ? "bg-positive shadow-[0_0_0_3px_rgba(19,131,79,0.16)]"
                      : healthStatus === "degraded"
                        ? "bg-caution"
                        : healthStatus === "offline"
                          ? "bg-negative shadow-[0_0_0_3px_rgba(199,50,73,0.18)]"
                          : "animate-pulse bg-mutedSoft",
                  )}
                  aria-hidden
                />
                <span className="truncate">
                  {healthStatus === "ok"
                    ? "系统运行正常"
                    : healthStatus === "degraded"
                      ? "部分服务降级 · 点击排查"
                      : healthStatus === "offline"
                        ? "后端服务未连接 · 点击排查"
                        : "正在检测服务状态…"}
                </span>
              </div>
            </Link>
          )}
        </div>
      </aside>

      {/* Desktop (md+) Sticky Glacier Top Toolbar */}
      <header
        className={clsx(
          "glass-topbar sticky top-0 z-30 hidden h-[60px] items-center transition-[padding-left] duration-gentle ease-in-out-apple md:flex",
          collapsed ? "pl-[68px]" : "pl-[220px]",
        )}
      >
        <div className="mx-auto flex w-full max-w-[1620px] items-center justify-between gap-3 px-4 lg:px-5">
          {/* Quick Route Tabs with GPU Sliding Frosted Pill + Blue Hairline */}
          <nav ref={topNavRef} aria-label="快捷导航" className="relative flex items-center gap-1 overflow-x-auto py-0.5">
            {topPill.ready ? (
              <span
                aria-hidden
                style={{
                  width: topPill.w,
                  transform: `translate3d(${topPill.x}px, 0, 0)`,
                }}
                className={clsx(
                  "pointer-events-none absolute inset-y-0.5 left-0 z-0 rounded-pill bg-white/95 shadow-[0_3px_12px_rgba(50,96,150,0.09)] ring-1 ring-white",
                  topPill.animate && "transition-[transform,width] duration-normal ease-spring",
                )}
              >
                <span className="absolute bottom-0.5 left-1/2 h-[2.5px] w-5 -translate-x-1/2 rounded-full bg-accent" />
              </span>
            ) : null}
            {TOP_NAV.map((tab) => {
              const active = isActive(pathname, tab.href);
              return (
                <Link
                  key={tab.href}
                  ref={(el) => {
                    topNavItemRefs.current[tab.href] = el;
                  }}
                  href={tab.href}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "pressable relative z-10 whitespace-nowrap rounded-pill px-3.5 py-1.5 text-body font-medium",
                    active ? "font-semibold text-ink" : "text-inkSoft hover:bg-white/50 hover:text-ink",
                  )}
                >
                  {tab.label}
                </Link>
              );
            })}
          </nav>

          {/* Right Controls: Global Search (⌘K) + Notifications + Clarity Toggle + Execution Mode */}
          <div className="flex shrink-0 items-center gap-2">
            {/* Global Symbol Search Pill with Smart Alias/Chinese Matching */}
            <div
              className="relative"
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                  setSearchFocused(false);
                }
              }}
            >
              <form role="search" onSubmit={submitSearch}>
                <label htmlFor="glacier-global-search" className="sr-only">
                  搜索股票代码或名称
                </label>
                <div
                  className={clsx(
                    "flex h-9 w-[230px] items-center gap-2 rounded-pill border bg-white/82 px-3 shadow-[inset_0_1px_2px_rgba(50,96,150,0.06)] transition-[border-color,background-color] duration-fast ease-snappy lg:w-[280px]",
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
                    onChange={(e) => setQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        setSearchFocused(false);
                        setHasKeyboardSelection(false);
                        e.currentTarget.blur();
                      } else if (e.key === "ArrowDown" && matchedSymbols.length > 0) {
                        e.preventDefault();
                        setHasKeyboardSelection(true);
                        setActiveSearchIdx((i) => (i + 1) % matchedSymbols.length);
                      } else if (e.key === "ArrowUp" && matchedSymbols.length > 0) {
                        e.preventDefault();
                        setHasKeyboardSelection(true);
                        setActiveSearchIdx((i) => (i - 1 + matchedSymbols.length) % matchedSymbols.length);
                      }
                    }}
                    placeholder="搜代码或名称（NVDA / 腾讯 / 600519）"
                    autoComplete="off"
                    spellCheck={false}
                    className="w-full min-w-0 bg-transparent text-label text-ink placeholder:text-mutedSoft focus:outline-none"
                  />
                  {query ? (
                    <button
                      type="button"
                      aria-label="清空搜索"
                      onClick={() => {
                        setQuery("");
                        topSearchRef.current?.focus();
                      }}
                      className="pressable rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
                    >
                      <X className="h-3 w-3" aria-hidden />
                    </button>
                  ) : (
                    <kbd className="hidden shrink-0 rounded-md border border-line bg-[#EEF5FC] px-1.5 py-0.5 font-sans text-[10px] font-medium text-muted dark:bg-panelAlt sm:inline-block">
                      ⌘K
                    </kbd>
                  )}
                </div>
              </form>

              {/* Interruptible Presence Dropdown */}
              {searchPresence.mounted ? (
                <div
                  className={clsx(
                    "glass-card-dense absolute right-0 top-11 z-50 w-[320px] origin-top-right p-2.5 shadow-raised",
                    "transition-[transform,opacity] duration-fast ease-out-expo",
                    searchPresence.state === "open"
                      ? "translate-y-0 scale-100 opacity-100"
                      : "-translate-y-1.5 scale-[0.96] opacity-0",
                  )}
                >
                  {query.trim() ? (
                    <div className="space-y-1.5">
                      {matchedSymbols.length > 0 ? (
                        <div>
                          <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">匹配标的（↑↓ 选择）</div>
                          <div className="mt-1 space-y-0.5">
                            {matchedSymbols.map((m, idx) => (
                              <button
                                key={m.symbol}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  navigateSymbol(m.symbol, "stock");
                                }}
                                onMouseEnter={() => setActiveSearchIdx(idx)}
                                className={clsx(
                                  "pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label",
                                  idx === activeSearchIdx ? "bg-accentSoft/85 text-ink" : "text-inkSoft hover:bg-panelAlt",
                                )}
                              >
                                <span className="flex min-w-0 items-center gap-2">
                                  <strong className="num font-semibold text-ink">{m.symbol}</strong>
                                  <span className="truncate text-micro text-muted">{m.name}</span>
                                </span>
                                <span className="rounded-pill bg-white/80 px-1.5 py-0.5 text-[10px] text-muted">
                                  {m.market}
                                </span>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      <div className="border-t border-line pt-1.5">
                        <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">
                          快速直达 · <span className="num text-ink">{normalizedQuery}</span>
                        </div>
                        <button
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            navigateSymbol(normalizedQuery, "stock");
                          }}
                          className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                        >
                          <span>个股评分与 K 线</span>
                          <span className="text-nano text-muted">Enter</span>
                        </button>
                        <button
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            navigateSymbol(normalizedQuery, "trend");
                          }}
                          className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                        >
                          <span>缠论结构与共振</span>
                          <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                        </button>
                        <button
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            navigateSymbol(normalizedQuery, "research");
                          }}
                          className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                        >
                          <span>AI 证据链深度研报</span>
                          <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {recent.length > 0 ? (
                        <div>
                          <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">最近查看</div>
                          <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                            {recent.map((sym) => (
                              <button
                                key={sym}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  navigateSymbol(sym, "stock");
                                }}
                                className="num pressable rounded-pill border border-line bg-white px-2.5 py-1 text-micro font-medium text-ink hover:border-accent hover:text-accentStrong"
                              >
                                {sym}
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      <div>
                        <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">常用跨市场标的</div>
                        <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                          {POPULAR_SYMBOLS.slice(0, 6).map((p) => (
                            <button
                              key={p.symbol}
                              type="button"
                              onMouseDown={(e) => {
                                e.preventDefault();
                                navigateSymbol(p.symbol, "stock");
                              }}
                              className="pressable rounded-pill border border-line bg-panelAlt/80 px-2.5 py-1 text-micro text-inkSoft hover:border-accent hover:bg-white hover:text-accentStrong"
                            >
                              <span className="num font-semibold text-ink">{p.symbol}</span>{" "}
                              <span className="text-nano text-muted">{p.name.split(" ")[0]}</span>
                            </button>
                          ))}
                        </div>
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
                className="pressable relative flex h-9 w-9 items-center justify-center rounded-pill border border-white/85 bg-white/82 text-inkSoft shadow-sm hover:bg-white hover:text-ink"
              >
                <Bell className="h-4 w-4" aria-hidden />
                {totalNotif > 0 ? (
                  <span
                    className="animate-qp-badge-pop absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-negative ring-2 ring-white"
                    aria-hidden
                  />
                ) : null}
              </button>
              {renderNotifPopover("right-0 top-11")}
            </div>

            {/* Zen Amount Privacy Mask Toggle (Cmd+Shift+H) */}
            <button
              type="button"
              onClick={togglePrivacy}
              title={
                privacyMasked
                  ? "已开启金额隐私脱敏（点击或按 ⌘+Shift+H 恢复真实金额）"
                  : "禅意隐私脱敏：隐藏账户净值与盈亏金额，保留股价与涨跌幅（⌘+Shift+H）"
              }
              aria-label="切换金额隐私脱敏"
              aria-pressed={privacyMasked}
              className={clsx(
                "pressable flex h-9 w-9 items-center justify-center rounded-pill border shadow-sm",
                privacyMasked
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-white/85 bg-white/82 text-inkSoft hover:bg-white hover:text-accentStrong",
              )}
            >
              <IconSwap
                active={privacyMasked}
                onIcon={<EyeOff className="h-4 w-4 text-accentStrong" />}
                offIcon={<Eye className="h-4 w-4" />}
              />
            </button>

            {/* Glacier Dark / Light Polar Theme Toggle */}
            <button
              type="button"
              onClick={toggleTheme}
              title={isDark ? "当前：Glacier Dark 极地暗夜主题（点击切回冰川晨光）" : "切换为 Glacier Dark 极地暗夜主题"}
              aria-label="切换冰川暗夜与晨光主题"
              aria-pressed={isDark}
              className={clsx(
                "pressable flex h-9 w-9 items-center justify-center rounded-pill border shadow-sm",
                isDark
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-white/85 bg-white/82 text-inkSoft hover:bg-white hover:text-accentStrong",
              )}
            >
              <IconSwap
                active={isDark}
                onIcon={<Sun className="h-4 w-4 text-accentStrong" />}
                offIcon={<Moon className="h-4 w-4" />}
              />
            </button>

            {/* Glass Clarity Mode Toggle with Smooth IconSwap */}
            <button
              type="button"
              onClick={toggleClarity}
              title={crispMode ? "当前：高清晰读数模式（点击切回冰川通透）" : "当前：冰川通透模式（点击切换高清晰）"}
              aria-label="切换玻璃清晰度模式"
              aria-pressed={crispMode}
              className="pressable flex h-9 w-9 items-center justify-center rounded-pill border border-white/85 bg-white/82 text-inkSoft shadow-sm hover:bg-white hover:text-accentStrong"
            >
              <IconSwap
                active={crispMode}
                onIcon={<Sparkles className="h-4 w-4 text-accent" />}
                offIcon={<Contrast className="h-4 w-4" />}
              />
            </button>

            {/* Execution Mode / Account Pill */}
            <Link
              href="/trading?tab=accounts"
              title="点击管理券商账户与三档交易安全模式"
              className="pressable flex h-9 items-center gap-2 rounded-pill border border-white/90 bg-white/85 pl-1.5 pr-3 shadow-sm hover:bg-white"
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
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-1.5 px-2.5">
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="pressable flex h-10 w-10 shrink-0 items-center justify-center rounded-control text-inkSoft hover:bg-white/75 hover:text-ink"
            aria-label="打开导航菜单"
            aria-expanded={drawerOpen}
            aria-controls={drawerOpen ? "mobile-nav" : undefined}
          >
            <Menu className="h-5 w-5" aria-hidden />
          </button>

          <Link href="/" className="pressable flex shrink-0 items-center gap-1.5" aria-label="QuantPilot AI 工作台">
            <QuantPilotLogo className="h-7 w-7" />
            <span className="hidden text-[14px] font-bold tracking-tight text-ink sm:inline">QuantPilot AI</span>
          </Link>

          <form onSubmit={submitSearch} className="ml-auto flex min-w-0 flex-1 justify-end" role="search">
            <label htmlFor="symbol-search-mobile" className="sr-only">
              搜索股票代码或名称
            </label>
            <div className="flex h-9 w-full max-w-[136px] items-center gap-1.5 rounded-pill border border-white/90 bg-white/85 px-2.5 shadow-sm focus-within:border-accent/50 sm:max-w-[180px]">
              <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
              <input
                id="symbol-search-mobile"
                ref={mobileSearchRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜代码/名称"
                autoComplete="off"
                spellCheck={false}
                className="w-full min-w-0 bg-transparent text-label text-ink placeholder:text-mutedSoft focus:outline-none"
              />
              {query ? (
                <button
                  type="button"
                  aria-label="清空搜索"
                  onClick={() => setQuery("")}
                  className="shrink-0 text-muted hover:text-ink"
                >
                  <X className="h-3 w-3" aria-hidden />
                </button>
              ) : null}
            </div>
            <button type="submit" className="sr-only">
              搜索
            </button>
          </form>

          {/* Mobile Privacy Mask Toggle */}
          <button
            type="button"
            onClick={togglePrivacy}
            aria-label={privacyMasked ? "恢复显示账户金额" : "隐藏账户金额"}
            aria-pressed={privacyMasked}
            className={clsx(
              "pressable flex h-9 w-9 shrink-0 items-center justify-center rounded-pill border",
              privacyMasked
                ? "border-accent/45 bg-accentSoft text-accentStrong"
                : "border-white/85 bg-white/82 text-inkSoft",
            )}
          >
            <IconSwap
              active={privacyMasked}
              onIcon={<EyeOff className="h-4 w-4" />}
              offIcon={<Eye className="h-4 w-4" />}
            />
          </button>

          {/* Mobile Glacier Dark <-> Light Toggle */}
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={isDark ? "切回冰川晨光主题" : "切换为极地暗夜主题"}
            aria-pressed={isDark}
            className={clsx(
              "pressable flex h-9 w-9 shrink-0 items-center justify-center rounded-pill border",
              isDark
                ? "border-accent/45 bg-accentSoft text-accentStrong"
                : "border-white/85 bg-white/82 text-inkSoft",
            )}
          >
            <IconSwap
              active={isDark}
              onIcon={<Sun className="h-4 w-4" />}
              offIcon={<Moon className="h-4 w-4" />}
            />
          </button>

          {/* Consistent Mobile Notification Popover (same alerts + pending orders as Desktop) */}
          <div ref={mobileNotifRef} className="relative shrink-0">
            <button
              type="button"
              onClick={() => setNotifOpen((o) => !o)}
              aria-label="查看结构变化与待审批提醒"
              aria-expanded={notifOpen}
              className="pressable relative flex h-9 w-9 items-center justify-center rounded-pill border border-white/85 bg-white/82 text-inkSoft"
            >
              <Bell className="h-4 w-4" aria-hidden />
              {totalNotif > 0 ? (
                <span className="animate-qp-badge-pop absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-negative ring-2 ring-white" />
              ) : null}
            </button>
            {renderNotifPopover("right-0 top-12")}
          </div>
        </div>
      </header>

      {/* Interruptible Left-Edge Slide-Over Drawer (Portaled to document.body to escape header backdrop-filter) */}
      {drawerPresence.mounted && typeof document !== "undefined"
        ? createPortal(
            <div className="fixed inset-0 z-50 md:hidden" role="presentation">
              <div
                className={clsx(
                  "absolute inset-0 bg-[#112440]/45 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
                  drawerPresence.state === "open" ? "opacity-100" : "opacity-0",
                )}
                onClick={() => setDrawerOpen(false)}
                aria-hidden
              />
              <div
                id="mobile-nav"
                ref={drawerRef}
                role="dialog"
                aria-modal="true"
                aria-label="导航菜单"
                className={clsx(
                  "glass-sidebar relative flex h-full w-[86%] max-w-xs flex-col shadow-raised will-change-transform",
                  "transition-transform duration-gentle ease-out-expo",
                  drawerPresence.state === "open" ? "translate-x-0" : "-translate-x-full",
                )}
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
                    className="pressable flex h-10 w-10 items-center justify-center rounded-control text-muted hover:bg-white/75 hover:text-ink"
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
                              "group pressable flex min-h-[44px] items-center gap-3 rounded-[12px] px-3 py-2.5",
                              active
                                ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                                : "text-inkSoft hover:bg-white/70 hover:text-ink",
                            )}
                          >
                            <Icon className="h-4 w-4 shrink-0" aria-hidden />
                            <div className="min-w-0 flex-1">
                              <div className="text-body font-medium leading-tight">{item.label}</div>
                              <div className={clsx("text-nano", active ? "text-white/85" : "text-muted")}>
                                {item.desc}
                              </div>
                            </div>
                            {badge > 0 ? (
                              <span
                                className={clsx(
                                  "num rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold leading-none",
                                  active ? "bg-white/25 text-white" : "bg-negative text-white",
                                )}
                              >
                                {badge}
                              </span>
                            ) : (
                              <ChevronRight
                                className={clsx(
                                  "qp-icon-nudge-r h-4 w-4",
                                  active ? "text-white/80" : "text-mutedSoft",
                                )}
                                aria-hidden
                              />
                            )}
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </nav>

                <div className="relative z-10 space-y-2 border-t border-line px-4 py-3 text-micro text-muted">
                  <div className="grid grid-cols-3 gap-1.5">
                    <button
                      type="button"
                      onClick={toggleTheme}
                      className="pressable rounded-control border border-line bg-panelAlt px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {isDark ? "晨光模式" : "暗夜模式"}
                    </button>
                    <button
                      type="button"
                      onClick={togglePrivacy}
                      className="pressable rounded-control border border-line bg-panelAlt px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {privacyMasked ? "显示金额" : "金额脱敏"}
                    </button>
                    <button
                      type="button"
                      onClick={toggleClarity}
                      className="pressable rounded-control border border-line bg-panelAlt px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {crispMode ? "冰川磨砂" : "高清读数"}
                    </button>
                  </div>
                  <div>
                    当前执行模式：<strong className="text-ink">{modeMeta.label}</strong>
                  </div>
                </div>
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}

export function FooterNote() {
  return (
    <footer className="mt-8 border-t border-white/75 bg-white/45 backdrop-blur-sm dark:border-line dark:bg-panel/65">
      <div className="mx-auto flex max-w-[1620px] flex-wrap items-center justify-between gap-2 px-4 py-3.5 text-micro text-muted lg:px-6">
        <span>
          <strong className="font-semibold text-inkSoft">QuantPilot AI v3.8</strong> · 跨市场投研与生产级量化交易工作台（measured_v2 + 5Y 校准预测 + 缠论 Pro + 订单流透镜 + 组合相关性压测 + Pine v6 双向告警 + 每周归因周报 + Glacier Dark）
        </span>
        <span>仅作研究与模拟盘验证，不构成任何投资建议</span>
      </div>
    </footer>
  );
}
