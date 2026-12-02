"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  ArrowLeftRight,
  Bell,
  BookOpen,
  BookOpenText,
  CheckCheck,
  ChevronRight,
  CircleAlert,
  Cloud,
  Compass,
  Contrast,
  Cpu,
  Eye,
  EyeOff,
  FlaskConical,
  HardDrive,
  Home,
  LogIn,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Star,
  Sun,
  TrendingUp,
  WifiOff,
  X,
} from "lucide-react";
import {
  fetchExecutionOrders,
  fetchRiskPolicy,
  fetchTrendAlerts,
  markTrendAlertsRead,
  type RiskPolicyData,
  type SubsystemV2Key,
  type TrendAlertItem,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  RECENT_SYMBOLS_KEY,
  contextualSymbolHref,
  contextualSymbolModuleLabel,
  isValidNavigableSymbol,
  labelTrendChange,
  normalizeSymbolInput,
  rememberSymbolGlobal,
  relativeTimeZh,
} from "@/lib/format";
import {
  INVESTOR_GLOSSARY,
  NAV_GROUPS,
  PRIMARY_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
  isNavHrefActive,
  isNavItemActive,
  resolvePageContext,
  type NavIconKey,
} from "@/lib/navigation";
import { usePresence } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import { AsyncJobsDrawer } from "@/components/AsyncJobsDrawer";
import { SyncConflictModal } from "@/components/SyncConflictModal";
import { IconSwap, useToast } from "@/components/motion";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";

const NAV_ICON_MAP: Record<NavIconKey, typeof Home> = {
  home: Home,
  screener: Compass,
  trend: TrendingUp,
  quant: Sparkles,
  research: BookOpenText,
  strategy: FlaskConical,
  signals: CircleAlert,
  shadow: ShieldCheck,
  settings: Settings2,
};

function readRecent(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_SYMBOLS_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr)
      ? arr
          .filter((x) => typeof x === "string" && isValidNavigableSymbol(x).valid)
          .map((x) => isValidNavigableSymbol(x).normalized)
          .slice(0, 6)
      : [];
  } catch {
    return [];
  }
}

export function rememberSymbol(symbol: string) {
  rememberSymbolGlobal(symbol);
}

function modeBadgeMeta(policy: RiskPolicyData | null): { label: string; dot: string } {
  if (!policy) return { label: "自动影子盘", dot: "bg-accent" };
  if (policy.kill_switch_active) return { label: "急停锁定", dot: "bg-negative" };
  if (policy.execution_mode === "LIVE_AUTO") return { label: "全自动实盘", dot: "bg-positive" };
  if (policy.execution_mode === "SEMI_AUTO") return { label: "人工确认执行", dot: "bg-caution" };
  return { label: "影子模拟", dot: "bg-accent" };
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
  const { toast } = useToast();
  const { isDark, toggleTheme, crispMode, toggleClarity, privacyMasked, togglePrivacy } =
    usePreferences();
  const {
    ready: viewerReady,
    accessTier,
    runtimeMode,
    canAccessPrivate,
    canMutateLocalResearch,
    isOffline,
    isVisitor,
    user,
    health,
    healthStatus,
    healthStatusLabelZh,
    healthImpactNoteZh,
    lastHealthCheckedAt,
    refreshHealth,
  } = useViewer();

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [healthPopoverOpen, setHealthPopoverOpen] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeSearchIdx, setActiveSearchIdx] = useState(0);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [currentSearchStr, setCurrentSearchStr] = useState("");

  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const [pinnedSymbols, setPinnedSymbols] = useState<string[]>(["NVDA", "0700.HK", "600519.SH"]);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem("qp.pinnedSymbols.v1");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          setPinnedSymbols(parsed.filter((x): x is string => typeof x === "string").slice(0, 8));
        }
      }
    } catch {
      /* ignore */
    }
  }, []);

  const togglePinSymbol = useCallback((sym: string) => {
    const clean = sym.trim().toUpperCase();
    if (!clean) return;
    setPinnedSymbols((prev) => {
      const next = prev.includes(clean) ? prev.filter((x) => x !== clean) : [clean, ...prev].slice(0, 8);
      try {
        window.localStorage.setItem("qp.pinnedSymbols.v1", JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const [trendUnread, setTrendUnread] = useState<number>(0);
  const [recentAlerts, setRecentAlerts] = useState<TrendAlertItem[]>([]);
  const [pendingOrders, setPendingOrders] = useState<number>(0);
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [probingHealth, setProbingHealth] = useState(false);

  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const notifRef = useRef<HTMLDivElement | null>(null);
  const mobileNotifRef = useRef<HTMLDivElement | null>(null);
  const glossaryRef = useRef<HTMLDivElement | null>(null);
  const healthCardRef = useRef<HTMLDivElement | null>(null);
  const topSearchRef = useRef<HTMLInputElement | null>(null);
  const mobileSearchRef = useRef<HTMLInputElement | null>(null);

  const searchDropdownOpen = searchFocused;
  const searchPresence = usePresence(searchDropdownOpen, 170);
  const notifPresence = usePresence(notifOpen, 170);
  const glossaryPresence = usePresence(glossaryOpen, 170);
  const drawerPresence = usePresence(drawerOpen, 260);

  // Sliding blue pill indicator for desktop SIDEBAR_NAV
  const sideListRef = useRef<HTMLDivElement | null>(null);
  const sideItemRefs = useRef<Record<string, HTMLAnchorElement | null>>({});
  const sideMeasured = useRef(false);
  const [sidePill, setSidePill] = useState({ y: 0, h: 0, ready: false, animate: false });

  const activeSideHref = useMemo(
    () => PRIMARY_NAV_ITEMS.find((t) => isNavItemActive(pathname, t))?.href || null,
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
    setGlossaryOpen(false);
    setHealthPopoverOpen(false);
    setSearchError(null);
    if (typeof window !== "undefined") {
      setCurrentSearchStr(window.location.search || "");
    }
  }, [pathname]);

  // Fetch private unread counts & risk policy ONLY when viewer is authorized (zero doomed 403s for visitors!)
  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setTrendUnread(0);
      setRecentAlerts([]);
      setPendingOrders(0);
      setPolicy(null);
      return;
    }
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
    fetchRiskPolicy()
      .then((res) => {
        if (!cancelled) setPolicy(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [pathname, viewerReady, canAccessPrivate]);

  // Close popovers on outside click or Escape
  useEffect(() => {
    if (!notifOpen && !glossaryOpen && !healthPopoverOpen) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (notifOpen) {
        const inDesktop = notifRef.current?.contains(target);
        const inMobile = mobileNotifRef.current?.contains(target);
        if (!inDesktop && !inMobile) setNotifOpen(false);
      }
      if (glossaryOpen && !glossaryRef.current?.contains(target)) {
        setGlossaryOpen(false);
      }
      if (healthPopoverOpen && !healthCardRef.current?.contains(target)) {
        setHealthPopoverOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setNotifOpen(false);
        setGlossaryOpen(false);
        setHealthPopoverOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [notifOpen, glossaryOpen, healthPopoverOpen]);

  // Drawer accessibility: Escape, focus trap, scroll lock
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
  const queryValidation = useMemo(() => isValidNavigableSymbol(query), [query]);
  const [hasKeyboardSelection, setHasKeyboardSelection] = useState(false);
  const matchedSymbols = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return POPULAR_SYMBOLS.slice(0, 6);
    return POPULAR_SYMBOLS.filter(
      (p) =>
        p.symbol.toLowerCase().includes(q) ||
        p.name.toLowerCase().includes(q) ||
        p.aliases.some((a) => a.includes(q)),
    ).slice(0, 6);
  }, [query]);

  useEffect(() => {
    setActiveSearchIdx(0);
    setHasKeyboardSelection(false);
    if (!query.trim()) setSearchError(null);
  }, [query]);

  const navigateSymbol = useCallback(
    (raw: string, dest: "contextual" | "stock" | "trend" | "research" | "predictions" = "stock") => {
      const check = isValidNavigableSymbol(raw);
      if (!check.valid) {
        setSearchError(check.reason || "未识别标的代码格式");
        setSearchFocused(true);
        return;
      }
      const symbol = check.normalized;
      rememberSymbolGlobal(symbol);
      setRecent(readRecent());
      setQuery("");
      setSearchError(null);
      setSearchFocused(false);
      setHasKeyboardSelection(false);
      if (dest === "contextual") {
        router.push(contextualSymbolHref(symbol, pathname));
      } else if (dest === "trend") {
        router.push(`/trend?symbol=${encodeURIComponent(symbol)}`);
      } else if (dest === "research") {
        router.push(`/research?symbol=${encodeURIComponent(symbol)}`);
      } else if (dest === "predictions") {
        router.push(`/predictions?symbol=${encodeURIComponent(symbol)}`);
      } else {
        router.push(`/stock/${encodeURIComponent(symbol)}`);
      }
    },
    [router, pathname],
  );

  const submitSearch = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const raw = query.trim();
      if (!raw) return;
      if (hasKeyboardSelection && matchedSymbols[activeSearchIdx]) {
        navigateSymbol(matchedSymbols[activeSearchIdx].symbol, "contextual");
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
        navigateSymbol(exactMatch.symbol, "contextual");
        return;
      }
      const check = isValidNavigableSymbol(raw);
      if (!check.valid) {
        setSearchError(check.reason || `未找到匹配标的「${raw}」`);
        setSearchFocused(true);
        return;
      }
      navigateSymbol(check.normalized, "contextual");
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

  const handleManualHealthProbe = async () => {
    if (probingHealth) return;
    setProbingHealth(true);
    try {
      await refreshHealth();
    } finally {
      setProbingHealth(false);
    }
  };

  const totalNotif = trendUnread + pendingOrders;
  const modeMeta = modeBadgeMeta(policy);
  const pageCtx = useMemo(() => resolvePageContext(pathname), [pathname]);
  const recentModuleLabel = useMemo(() => contextualSymbolModuleLabel(pathname), [pathname]);
  const loginHref = useMemo(() => {
    if (pathname === "/login") return "/login";
    const target = `${pathname}${currentSearchStr}`;
    return `/login?next=${encodeURIComponent(target)}`;
  }, [pathname, currentSearchStr]);

  const runtimeBanner = useMemo(() => {
    if (isOffline) {
      return {
        labelZh: "离线快照",
        labelEn: "Offline Snapshot",
        toneClass: "border-caution/40 bg-cautionSoft/85 text-caution",
        dotClass: "bg-caution",
        Icon: WifiOff,
      };
    }
    if (runtimeMode === "local_research") {
      return {
        labelZh: "本地研究",
        labelEn: "Local Research",
        toneClass: "border-accent/35 bg-accentSoft/85 text-accentStrong",
        dotClass: "bg-accent",
        Icon: HardDrive,
      };
    }
    return {
      labelZh: "云端已连接",
      labelEn: "Cloud Connected",
      toneClass: "border-positive/35 bg-positiveSoft/85 text-positive",
      dotClass: "bg-positive",
      Icon: Cloud,
    };
  }, [isOffline, runtimeMode]);

  const subsystemRows = useMemo(() => {
    const subV2 = health?.subsystems_v2;
    const legacy = health?.subsystems;
    const labels: { key: SubsystemV2Key; name: string; fallbackDesc: string; fallbackStatus: string }[] = [
      {
        key: "auth",
        name: "访问模式与权限",
        fallbackDesc: isVisitor
          ? "公开研究模式（自动影子盘免登录可用）"
          : runtimeMode === "local_research"
            ? "本地研究模式（真实券商已隔离）"
            : "已授权账户模式",
        fallbackStatus: legacy?.auth_role?.status || (isVisitor ? "PUBLIC_READ_ONLY" : "OK"),
      },
      {
        key: "local_engine",
        name: "本地分析引擎",
        fallbackDesc: "历史行情读取、回测与后台任务处理",
        fallbackStatus: health ? "OK" : "STANDBY",
      },
      {
        key: "data_feeds",
        name: "多市场行情源",
        fallbackDesc: legacy?.market_data?.label_zh || "美股、港股、A 股与加密行情获取",
        fallbackStatus: legacy?.market_data?.status || (health ? "OK" : "UNKNOWN"),
      },
      {
        key: "cloud_api",
        name: "云端同步服务",
        fallbackDesc: "自选清单、偏好与策略草稿同步",
        fallbackStatus: isOffline ? "OFFLINE" : health ? "OK" : "STANDBY",
      },
      {
        key: "background_scan",
        name: "后台巡检任务",
        fallbackDesc: legacy?.scheduler_worker?.label_zh || "定时扫描跨市场异动与策略信号",
        fallbackStatus: legacy?.scheduler_worker?.status || "STANDBY",
      },
      {
        key: "daily_report_scheduler",
        name: "每日早报定时",
        fallbackDesc: "每天 08:00 自动生成跨市场行动早报",
        fallbackStatus: runtimeMode === "local_research" ? "DISABLED_LOCAL" : "STANDBY",
      },
      {
        key: "notification_channels",
        name: "邮件提醒通道",
        fallbackDesc: legacy?.email_push?.label_zh || "交易机会提醒与早报邮件发送",
        fallbackStatus: legacy?.email_push?.status || "UNCONFIGURED",
      },
      {
        key: "broker_execution",
        name: "风控与实盘安全锁",
        fallbackDesc: legacy?.broker_trading?.label_zh || "真实资金默认关闭，服务端风控守护",
        fallbackStatus: legacy?.broker_trading?.status || "READY",
      },
      {
        key: "database",
        name: "数据存储服务",
        fallbackDesc: health?.database_connected ? "策略账本与历史记录正常落盘" : "等待数据库连接",
        fallbackStatus: health?.database_connected ? "OK" : health ? "DEGRADED" : "UNKNOWN",
      },
    ];
    return labels.map((item) => {
      const entry = subV2?.[item.key];
      return {
        key: item.key,
        name: item.name,
        status: entry?.status || item.fallbackStatus,
        desc: entry?.label_zh || entry?.message || entry?.detail || item.fallbackDesc,
      };
    });
  }, [health, isVisitor, runtimeMode, isOffline]);

  const renderNotifPopover = (alignClass = "right-0 top-11") =>
    notifPresence.mounted ? (
      <div
        className={clsx(
          "glass-card-dense absolute z-50 w-[min(340px,calc(100vw-24px))] origin-top-right overflow-hidden shadow-raised",
          "transition-[transform,opacity] duration-fast ease-out-expo",
          alignClass,
          notifPresence.state === "open"
            ? "translate-y-0 scale-100 opacity-100"
            : "-translate-y-1.5 scale-[0.96] opacity-0",
        )}
      >
        <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
          <span className="text-label font-semibold text-ink">
            提醒与待确认
            {totalNotif > 0 ? (
              <span className="num ml-1.5 rounded-pill bg-accentSoft px-1.5 py-0.5 text-[10px] font-semibold text-accentStrong">
                {totalNotif}
              </span>
            ) : null}
          </span>
          {canAccessPrivate && trendUnread > 0 ? (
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
            <span className="text-nano text-muted">
              {isVisitor ? "自动影子盘开放中" : "已全部查看"}
            </span>
          )}
        </div>
        <div className="max-h-72 space-y-1.5 overflow-y-auto p-2.5">
          {isVisitor ? (
            <div className="rounded-subcard border border-line bg-panelAlt/80 p-3 text-micro leading-relaxed text-inkSoft">
              <div className="font-semibold text-ink">影子盘买卖机会已免登录开放</div>
              <p className="mt-1 text-muted">
                前往「信号中心」即可查看今日机会、每日早晚报与盘中异动；如需同步个人专属价格预警或待审实盘单，再登录账户即可。
              </p>
              <div className="mt-2.5 flex items-center gap-2">
                <Link
                  href="/signals"
                  onClick={() => setNotifOpen(false)}
                  className="btn-glacier-primary inline-flex items-center gap-1 rounded-pill px-2.5 py-1 text-nano font-semibold"
                >
                  查看今日买卖机会
                </Link>
                <Link
                  href={loginHref}
                  onClick={() => setNotifOpen(false)}
                  className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-nano font-medium text-inkSoft hover:text-accentStrong"
                >
                  <LogIn className="h-3 w-3" aria-hidden />
                  账户登录
                </Link>
              </div>
            </div>
          ) : (
            <>
              {pendingOrders > 0 ? (
                <Link
                  href="/trading?tab=orders"
                  onClick={() => setNotifOpen(false)}
                  className="pressable flex items-center justify-between rounded-subcard border border-caution/25 bg-cautionSoft/85 px-3 py-2 text-label text-ink hover:bg-cautionSoft"
                >
                  <span className="font-medium">待人工确认委托</span>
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
                    className="pressable block rounded-subcard border border-line bg-panelSolid px-3 py-2 hover:bg-accentSoft/45"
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
                <div className="py-5 text-center text-label text-muted">暂无新的走势提醒或待审委托</div>
              ) : null}
            </>
          )}
        </div>
        <div className="flex items-center justify-between border-t border-line bg-panelAlt/90 px-3.5 py-2 text-micro">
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
            查看 K 线趋势
            <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
      </div>
    ) : null;

  return (
    <>
      {/* Desktop (md+): Single Primary Glacier Left Sidebar (220px expanded <-> 68px icon rail) */}
      <aside
        aria-label="侧边栏"
        className={clsx(
          "glass-sidebar fixed left-0 top-0 z-40 hidden h-screen flex-col transition-[width] duration-gentle ease-in-out-apple md:flex",
          collapsed ? "w-[68px]" : "w-[220px]",
        )}
      >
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
                多市场投研 · 影子盘验真
              </span>
            </span>
          </Link>
          {!collapsed && onToggleCollapse ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              title="折叠侧边栏"
              aria-label="折叠侧边栏"
              className="pressable rounded-control p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <PanelLeftClose className="h-4 w-4" aria-hidden />
            </button>
          ) : null}
        </div>

        {/* Primary Navigation Links (4-Stage Investor Workflow) */}
        <nav aria-label="主导航" className="relative z-10 min-h-0 w-full flex-1 overflow-y-auto px-2.5 py-1.5">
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
            <div className="relative z-10 space-y-2.5">
              {NAV_GROUPS.map((group, groupIdx) => (
                <div key={group.id}>
                  {collapsed ? (
                    groupIdx > 0 ? (
                      <div className="mx-2 my-1.5 h-px bg-line/70" aria-hidden />
                    ) : null
                  ) : (
                    <div
                      className={clsx(
                        "px-3 pb-1 text-[10.5px] font-semibold tracking-[0.06em] text-muted/85",
                        groupIdx > 0 && "pt-0.5",
                      )}
                    >
                      {group.label}
                    </div>
                  )}
                  <ul className="flex flex-col gap-0.5">
                    {group.items.map((item) => {
                      const active = isNavItemActive(pathname, item);
                      const Icon = NAV_ICON_MAP[item.iconKey];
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
                                : "items-center gap-2.5 px-3 py-2",
                              active ? "text-white" : "text-inkSoft hover:bg-panelAlt/80 hover:text-ink",
                            )}
                          >
                            <Icon
                              className={clsx(
                                "shrink-0 transition-colors duration-fast",
                                collapsed ? "h-[18px] w-[18px]" : "h-[16.5px] w-[16.5px]",
                                active ? "text-white" : "text-inkSoft",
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
              ))}
            </div>
          </div>

          {/* Contextual Recent Symbols (preserves Research / Trend / Predictions module!) */}
          {!collapsed && recent.length > 0 ? (
            <div className="mt-4 border-t border-line px-1 pt-3">
              <div className="flex items-center justify-between text-[10.5px] font-medium text-muted">
                <span>最近查看</span>
                <span className="text-[10px] text-mutedSoft">直达{recentModuleLabel}</span>
              </div>
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {recent.map((s) => (
                  <li key={s}>
                    <Link
                      href={contextualSymbolHref(s, pathname)}
                      title={`在${recentModuleLabel}中查看 ${s}`}
                      className="num pressable inline-block rounded-pill border border-line bg-panelSolid px-2.5 py-0.5 text-micro font-medium text-inkSoft shadow-sm hover:-translate-y-[1px] hover:border-accent/45 hover:text-accentStrong"
                    >
                      {s}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </nav>

        {/* Bottom Utility Dock: 系统设置 + 系统状态 (or collapsed utility buttons) */}
        <div
          ref={healthCardRef}
          className={clsx(
            "relative z-10 w-full shrink-0",
            collapsed ? "flex flex-col items-center gap-1.5 border-t border-line py-2.5" : "space-y-2 border-t border-line/70 p-3",
          )}
        >
          {collapsed && onToggleCollapse ? (
            <>
              <Link
                href={SETTINGS_NAV_ITEM.href}
                aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
                aria-label={`${SETTINGS_NAV_ITEM.label}（${SETTINGS_NAV_ITEM.desc}）`}
                title={`${SETTINGS_NAV_ITEM.label} · ${SETTINGS_NAV_ITEM.desc}`}
                className={clsx(
                  "pressable flex flex-col items-center gap-1 rounded-[12px] px-2 py-1.5",
                  isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                    ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                    : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                )}
              >
                <Settings2 className="h-[17px] w-[17px]" aria-hidden />
                <span className="text-[10px] font-medium leading-none">{SETTINGS_NAV_ITEM.shortLabel}</span>
              </Link>
              <button
                type="button"
                onClick={onToggleCollapse}
                title={`展开侧边栏（${healthStatusLabelZh}）`}
                aria-label="展开侧边栏"
                className="pressable rounded-control p-2 text-muted hover:bg-panelAlt hover:text-ink"
              >
                <PanelLeftOpen className="h-4 w-4" aria-hidden />
              </button>
            </>
          ) : (
            <>
              <Link
                href={SETTINGS_NAV_ITEM.href}
                aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
                aria-label={`${SETTINGS_NAV_ITEM.label}（${SETTINGS_NAV_ITEM.desc}）`}
                className={clsx(
                  "pressable flex w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-[13px] font-medium",
                  isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                    ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                    : "border border-line bg-panelSolid/80 text-inkSoft hover:border-accent/35 hover:text-ink",
                )}
              >
                <Settings2 className="h-4 w-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1 truncate">{SETTINGS_NAV_ITEM.label}</span>
                <span
                  className={clsx(
                    "text-[10.5px]",
                    isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "text-white/85" : "text-muted",
                  )}
                >
                  配色/通知
                </span>
              </Link>

              <button
                type="button"
                onClick={() => setHealthPopoverOpen((v) => !v)}
                aria-expanded={healthPopoverOpen}
                className="pressable-tile w-full rounded-[14px] border border-line bg-panelSolid/90 px-3 py-2.5 text-left shadow-subcard backdrop-blur-md hover:border-accent/35"
                title="点击查看各项服务运行状态与最近检查时间"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-label font-semibold text-ink">系统状态</span>
                  <span className="text-[10.5px] font-medium text-accentStrong">详情</span>
                </div>
                <div className="mt-1.5 flex items-center gap-1.5 text-micro text-inkSoft">
                  <span
                    className={clsx(
                      "h-2 w-2 shrink-0 rounded-full",
                      healthStatus === "ok"
                        ? "bg-positive shadow-[0_0_0_3px_rgba(19,131,79,0.16)]"
                        : healthStatus === "degraded" || healthStatus === "stale"
                          ? "bg-caution"
                          : healthStatus === "restricted"
                            ? "bg-accent"
                            : healthStatus === "offline"
                              ? "bg-negative shadow-[0_0_0_3px_rgba(199,50,73,0.18)]"
                              : "animate-pulse bg-mutedSoft",
                    )}
                    aria-hidden
                  />
                  <span className="truncate font-medium">{healthStatusLabelZh}</span>
                </div>
                {lastHealthCheckedAt ? (
                  <div className="num mt-0.5 truncate text-[10px] text-muted">
                    更新：{relativeTimeZh(lastHealthCheckedAt)}
                  </div>
                ) : null}
              </button>

              {healthPopoverOpen ? (
                <div
                  role="dialog"
                  aria-label="系统运行状态详情"
                  className="glass-card-dense absolute bottom-full left-3 z-50 mb-2 w-[300px] p-3 shadow-raised"
                >
                  <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
                    <div>
                      <div className="text-label font-semibold text-ink">{healthStatusLabelZh}</div>
                      <div className="num text-[10px] text-muted">
                        检查时间：{lastHealthCheckedAt ? relativeTimeZh(lastHealthCheckedAt) : "检测中"}
                        {typeof health?.probe_latency_ms === "number"
                          ? ` · 响应 ${health.probe_latency_ms.toFixed(0)}ms`
                          : ""}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={handleManualHealthProbe}
                      disabled={probingHealth}
                      aria-label="立即重新检查系统状态"
                      className="pressable rounded-pill border border-line bg-panelAlt p-1.5 text-inkSoft hover:text-accentStrong disabled:opacity-50"
                    >
                      <RefreshCw className={clsx("h-3.5 w-3.5", probingHealth && "qp-spinner")} aria-hidden />
                    </button>
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-muted">{healthImpactNoteZh}</p>
                  <ul className="mt-2 max-h-[260px] space-y-1.5 overflow-y-auto pr-0.5">
                    {subsystemRows.map((row) => {
                      const st = String(row.status || "").toUpperCase();
                      const ok =
                        st === "OK" ||
                        st === "HEALTHY" ||
                        st === "READY" ||
                        st === "ACTIVE" ||
                        st === "ADMIN" ||
                        st === "LOCAL_OWNER" ||
                        st === "LOCAL_RESEARCH" ||
                        st === "LOCAL_DEV" ||
                        st === "PUBLIC_READ_ONLY";
                      const warn =
                        st === "DEGRADED" ||
                        st === "STANDBY" ||
                        st === "RESTRICTED" ||
                        st === "STALE" ||
                        st === "DISABLED_LOCAL" ||
                        st === "UNCONFIGURED";
                      return (
                        <li
                          key={row.key}
                          className="rounded-control border border-line/75 bg-panelAlt/75 px-2.5 py-1.5 text-micro"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-ink">{row.name}</span>
                            <span
                              className={clsx(
                                "rounded-pill px-1.5 py-0.5 text-[10px] font-semibold",
                                ok
                                  ? "bg-positiveSoft text-positive"
                                  : warn
                                    ? "bg-cautionSoft text-caution"
                                    : "bg-negativeSoft text-negative",
                              )}
                            >
                              {ok ? "正常" : warn ? "待命/受限" : "异常"}
                            </span>
                          </div>
                          <div className="mt-0.5 text-[10.5px] text-muted">{row.desc}</div>
                        </li>
                      );
                    })}
                  </ul>
                  <div className="mt-2.5 flex items-center justify-between border-t border-line pt-2 text-micro">
                    <Link
                      href="/settings"
                      onClick={() => setHealthPopoverOpen(false)}
                      className="font-medium text-accentStrong hover:underline"
                    >
                      前往系统设置与诊断 →
                    </Link>
                  </div>
                </div>
              ) : null}
            </>
          )}
        </div>
      </aside>

      {/* Desktop (md+) Sticky Glacier Top Toolbar — Single Nav Architecture */}
      <header
        className={clsx(
          "glass-topbar sticky top-0 z-30 hidden h-[60px] items-center transition-[padding-left] duration-gentle ease-in-out-apple md:flex",
          collapsed ? "pl-[68px]" : "pl-[220px]",
        )}
      >
        <div className="mx-auto flex w-full max-w-[1620px] items-center justify-between gap-3 px-4 lg:px-6">
          {/* Left Contextual Workspace Breadcrumb + Runtime Mode Banner */}
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="glacier-accent-bar" aria-hidden />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                {pageCtx.stageLabel ? (
                  <span className="hidden text-micro font-medium text-muted xl:inline">
                    {pageCtx.stageLabel} /
                  </span>
                ) : null}
                <span className="truncate text-lead font-semibold tracking-tight text-ink">
                  {pageCtx.title}
                </span>
                <span
                  data-testid="runtime-mode-banner"
                  title={`${runtimeBanner.labelZh} (${runtimeBanner.labelEn}) · 状态更新时间：${lastHealthCheckedAt || "检测中"}`}
                  className={clsx(
                    "inline-flex shrink-0 items-center gap-1.5 rounded-pill border px-2 py-0.5 text-[10.5px] font-semibold",
                    runtimeBanner.toneClass,
                  )}
                >
                  <runtimeBanner.Icon className="h-3 w-3" aria-hidden />
                  <span>{runtimeBanner.labelZh}</span>
                  {lastHealthCheckedAt ? (
                    <span className="num hidden opacity-80 xl:inline">
                      · {relativeTimeZh(lastHealthCheckedAt)}
                    </span>
                  ) : null}
                </span>
                <span className="hidden rounded-pill border border-line bg-panelAlt/85 px-2 py-0.5 text-[10.5px] font-medium text-muted 2xl:inline-flex">
                  {pageCtx.desc}
                </span>
              </div>
            </div>
          </div>

          {/* Right Controls: Global Search (⌘K) + Async Jobs + Sync + Quant Glossary + Notifications + Theme/Clarity/Privacy + Role/Login */}
          <div className="flex shrink-0 items-center gap-1.5 lg:gap-2">
            {/* Global Symbol Search Pill with Format Validation & Contextual Routing */}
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
                    "flex h-9 w-[172px] items-center gap-2 rounded-pill border bg-panelSolid/90 px-3 shadow-[inset_0_1px_2px_rgba(50,96,150,0.06)] transition-[border-color,background-color] duration-fast ease-snappy lg:w-[296px]",
                    searchError
                      ? "border-negative/60 ring-2 ring-negative/20"
                      : searchFocused
                        ? "border-accent/55 bg-panelSolid ring-2 ring-accent/20"
                        : "border-line hover:border-lineStrong",
                  )}
                >
                  <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
                  <input
                    id="glacier-global-search"
                    ref={topSearchRef}
                    value={query}
                    onFocus={() => setSearchFocused(true)}
                    onChange={(e) => {
                      setQuery(e.target.value);
                      if (searchError) setSearchError(null);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        setSearchFocused(false);
                        setHasKeyboardSelection(false);
                        setSearchError(null);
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
                        setSearchError(null);
                        topSearchRef.current?.focus();
                      }}
                      className="pressable rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
                    >
                      <X className="h-3 w-3" aria-hidden />
                    </button>
                  ) : (
                    <kbd className="hidden shrink-0 rounded-md border border-line bg-panelAlt px-1.5 py-0.5 font-sans text-[10px] font-medium text-muted sm:inline-block">
                      ⌘K
                    </kbd>
                  )}
                </div>
              </form>

              {/* Search Dropdown with Validated Empty State */}
              {searchPresence.mounted ? (
                <div
                  className={clsx(
                    "glass-card-dense absolute right-0 top-11 z-50 w-[336px] origin-top-right p-2.5 shadow-raised",
                    "transition-[transform,opacity] duration-fast ease-out-expo",
                    searchPresence.state === "open"
                      ? "translate-y-0 scale-100 opacity-100"
                      : "-translate-y-1.5 scale-[0.96] opacity-0",
                  )}
                >
                  {searchError ? (
                    <div
                      role="alert"
                      className="mb-2 rounded-control border border-negative/30 bg-negativeSoft/85 px-2.5 py-2 text-micro text-negative"
                    >
                      {searchError}
                    </div>
                  ) : null}

                  {query.trim() ? (
                    <div className="space-y-1.5">
                      {matchedSymbols.length > 0 ? (
                        <div>
                          <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">
                            匹配标的（↑↓ 选择，Enter 直达{recentModuleLabel}）
                          </div>
                          <div className="mt-1 space-y-0.5">
                            {matchedSymbols.map((m, idx) => (
                              <button
                                key={m.symbol}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  navigateSymbol(m.symbol, "contextual");
                                }}
                                onMouseEnter={() => setActiveSearchIdx(idx)}
                                className={clsx(
                                  "pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label",
                                  idx === activeSearchIdx
                                    ? "bg-accentSoft/85 text-ink"
                                    : "text-inkSoft hover:bg-panelAlt",
                                )}
                              >
                                <span className="flex min-w-0 items-center gap-2">
                                  <strong className="num font-semibold text-ink">{m.symbol}</strong>
                                  <span className="truncate text-micro text-muted">{m.name}</span>
                                </span>
                                <span className="rounded-pill border border-line bg-panelSolid px-1.5 py-0.5 text-[10px] text-muted">
                                  {m.market}
                                </span>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : !queryValidation.valid ? (
                        <div className="rounded-control border border-line bg-panelAlt/80 px-3 py-2.5 text-micro text-inkSoft">
                          <div className="font-semibold text-ink">
                            未找到匹配标的「{query.trim()}」
                          </div>
                          <p className="mt-1 text-muted">
                            请输入有效美股（AAPL/NVDA）、港股（0700.HK）、A股（600519.SH）或加密代码（BTC-USDT），或点击下方常用标的：
                          </p>
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {["NVDA", "AAPL", "0700.HK", "600519.SH", "BTC-USDT"].map((sym) => (
                              <button
                                key={sym}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  navigateSymbol(sym, "contextual");
                                }}
                                className="num pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-[11px] font-medium text-ink hover:border-accent hover:text-accentStrong"
                              >
                                {sym}
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}

                      {queryValidation.valid ? (
                        <div className="border-t border-line pt-1.5">
                          <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">
                            快速直达 · <span className="num font-semibold text-ink">{normalizedQuery}</span>
                          </div>
                          <button
                            type="button"
                            onMouseDown={(e) => {
                              e.preventDefault();
                              navigateSymbol(normalizedQuery, "stock");
                            }}
                            className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                          >
                            <span>个股详情与综合评分</span>
                            <ChevronRight className="h-3.5 w-3.5 text-muted" aria-hidden />
                          </button>
                          <button
                            type="button"
                            onMouseDown={(e) => {
                              e.preventDefault();
                              navigateSymbol(normalizedQuery, "trend");
                            }}
                            className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                          >
                            <span>K 线趋势与历史复盘</span>
                            <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                          </button>
                          <button
                            type="button"
                            onMouseDown={(e) => {
                              e.preventDefault();
                              navigateSymbol(normalizedQuery, "predictions");
                            }}
                            className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                          >
                            <span>量化分析与历史胜率</span>
                            <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                          </button>
                          <button
                            type="button"
                            onMouseDown={(e) => {
                              e.preventDefault();
                              navigateSymbol(normalizedQuery, "research");
                            }}
                            className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                          >
                            <span>AI 研报与证据来源</span>
                            <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
                          </button>
                        </div>
                      ) : null}
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {pinnedSymbols.length > 0 ? (
                        <div>
                          <div className="flex items-center justify-between px-2 py-0.5 text-[10.5px] font-medium text-muted">
                            <span className="inline-flex items-center gap-1">
                              <Star className="h-3 w-3 fill-caution text-caution" aria-hidden />
                              我的常用
                            </span>
                            <span>点击星标可增删</span>
                          </div>
                          <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                            {pinnedSymbols.map((sym) => (
                              <span
                                key={sym}
                                className="inline-flex items-center rounded-pill border border-accent/35 bg-accentSoft/45 pl-2.5 pr-1 py-0.5 text-micro font-medium text-ink"
                              >
                                <button
                                  type="button"
                                  onMouseDown={(e) => {
                                    e.preventDefault();
                                    navigateSymbol(sym, "contextual");
                                  }}
                                  className="num hover:text-accentStrong"
                                >
                                  {sym}
                                </button>
                                <button
                                  type="button"
                                  aria-label={`从我的常用移除 ${sym}`}
                                  onMouseDown={(e) => {
                                    e.preventDefault();
                                    togglePinSymbol(sym);
                                  }}
                                  className="ml-1 rounded-full p-0.5 text-muted hover:text-ink"
                                >
                                  <X className="h-2.5 w-2.5" aria-hidden />
                                </button>
                              </span>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      {recent.length > 0 ? (
                        <div>
                          <div className="flex items-center justify-between px-2 py-0.5 text-[10.5px] font-medium text-muted">
                            <span>最近查看</span>
                            <span>直达{recentModuleLabel}</span>
                          </div>
                          <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                            {recent.map((sym) => (
                              <button
                                key={sym}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  navigateSymbol(sym, "contextual");
                                }}
                                className="num pressable rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-micro font-medium text-ink hover:border-accent hover:text-accentStrong"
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
                          {POPULAR_SYMBOLS.slice(0, 6).map((p) => {
                            const pinned = pinnedSymbols.includes(p.symbol);
                            return (
                              <span
                                key={p.symbol}
                                className="inline-flex items-center rounded-pill border border-line bg-panelAlt/85 pl-2.5 pr-1 py-0.5 text-micro text-inkSoft hover:border-accent hover:bg-panelSolid"
                              >
                                <button
                                  type="button"
                                  onMouseDown={(e) => {
                                    e.preventDefault();
                                    navigateSymbol(p.symbol, "contextual");
                                  }}
                                  className="hover:text-accentStrong"
                                >
                                  <span className="num font-semibold text-ink">{p.symbol}</span>{" "}
                                  <span className="text-nano text-muted">{p.name.split(" ")[0]}</span>
                                </button>
                                <button
                                  type="button"
                                  aria-label={pinned ? `取消收藏 ${p.symbol}` : `加入我的常用 ${p.symbol}`}
                                  onMouseDown={(e) => {
                                    e.preventDefault();
                                    togglePinSymbol(p.symbol);
                                  }}
                                  className="ml-1 rounded-full p-0.5 text-muted hover:text-caution"
                                >
                                  <Star
                                    className={clsx("h-3 w-3", pinned && "fill-caution text-caution")}
                                    aria-hidden
                                  />
                                </button>
                              </span>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              ) : null}
            </div>

            {/* Background Tasks Center Trigger */}
            <button
              type="button"
              onClick={() => setJobsOpen(true)}
              aria-label="打开运行任务"
              title="运行任务：查看或取消正在执行的回测与选股扫描"
              className="pressable inline-flex h-9 items-center gap-1.5 rounded-pill border border-line bg-panelSolid/90 px-2.5 text-micro font-medium text-inkSoft shadow-sm hover:border-lineStrong hover:text-ink"
            >
              <Cpu className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span className="hidden xl:inline">任务</span>
            </button>

            {/* Local-Cloud Backup Sync Trigger */}
            <button
              type="button"
              onClick={() => setSyncOpen(true)}
              aria-label="打开云端同步"
              title="云端同步：备份和同步自选股、界面偏好与研究笔记"
              className="pressable inline-flex h-9 items-center gap-1.5 rounded-pill border border-line bg-panelSolid/90 px-2.5 text-micro font-medium text-inkSoft shadow-sm hover:border-lineStrong hover:text-ink"
            >
              <ArrowLeftRight className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span className="hidden xl:inline">同步</span>
            </button>

            {/* Plain-Chinese Investor Glossary Popover */}
            <div ref={glossaryRef} className="relative">
              <button
                type="button"
                onClick={() => setGlossaryOpen((v) => !v)}
                aria-label="查看常用术语速查"
                aria-expanded={glossaryOpen}
                title="常用投资与风控术语速查（影子盘 / 移动止盈 / 样本外检验 / 风险分级）"
                className={clsx(
                  "pressable inline-flex h-9 items-center gap-1.5 rounded-pill border px-2.5 text-micro font-medium shadow-sm",
                  glossaryOpen
                    ? "border-accent/45 bg-accentSoft text-accentStrong"
                    : "border-line bg-panelSolid/90 text-inkSoft hover:border-lineStrong hover:text-ink",
                )}
              >
                <BookOpen className="h-3.5 w-3.5 text-accent" aria-hidden />
                <span className="hidden lg:inline">术语</span>
              </button>

              {glossaryPresence.mounted ? (
                <div
                  role="dialog"
                  aria-label="常用投资与风控术语速查"
                  className={clsx(
                    "glass-card-dense absolute right-0 top-11 z-50 w-[min(410px,calc(100vw-24px))] origin-top-right overflow-hidden shadow-raised",
                    "transition-[transform,opacity] duration-fast ease-out-expo",
                    glossaryPresence.state === "open"
                      ? "translate-y-0 scale-100 opacity-100"
                      : "-translate-y-1.5 scale-[0.96] opacity-0",
                  )}
                >
                  <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
                    <div>
                      <div className="text-label font-semibold text-ink">常用术语与风控边界速查</div>
                      <div className="text-[10.5px] text-muted">用大白话讲清每个指标的含义与使用边界</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setGlossaryOpen(false)}
                      aria-label="关闭术语速查"
                      className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </div>
                  <div className="max-h-[400px] space-y-2 overflow-y-auto p-3">
                    {INVESTOR_GLOSSARY.map((g) => (
                      <div
                        key={g.term}
                        className="rounded-subcard border border-line/80 bg-panelAlt/75 px-3 py-2 text-micro"
                      >
                        <div className="font-semibold text-ink">{g.term}</div>
                        <p className="mt-0.5 leading-relaxed text-inkSoft">{g.summary}</p>
                        <p className="mt-1 text-[10.5px] text-muted">风险边界：{g.boundary}</p>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>

            {/* Notification Bell Popover */}
            <div ref={notifRef} className="relative">
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                aria-label="查看提醒与待确认"
                aria-expanded={notifOpen}
                className="pressable relative flex h-9 w-9 items-center justify-center rounded-pill border border-line bg-panelSolid/90 text-inkSoft shadow-sm hover:border-lineStrong hover:text-ink"
              >
                <Bell className="h-4 w-4" aria-hidden />
                {totalNotif > 0 ? (
                  <span
                    className="animate-qp-badge-pop absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-negative ring-2 ring-panelSolid"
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
                  ? "已开启金额隐私遮罩（点击或按 ⌘+Shift+H 恢复显示）"
                  : "金额隐私遮罩：隐藏账户净值与盈亏金额，保留股价与涨跌幅（⌘+Shift+H）"
              }
              aria-label="切换金额隐私遮罩"
              aria-pressed={privacyMasked}
              className={clsx(
                "pressable flex h-9 w-9 items-center justify-center rounded-pill border shadow-sm",
                privacyMasked
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid/90 text-inkSoft hover:border-lineStrong hover:text-accentStrong",
              )}
            >
              <IconSwap
                active={privacyMasked}
                onIcon={<EyeOff className="h-4 w-4 text-accentStrong" />}
                offIcon={<Eye className="h-4 w-4" />}
              />
            </button>

            {/* Glacier Dark / Light Theme Toggle */}
            <button
              type="button"
              onClick={toggleTheme}
              title={isDark ? "当前：深色极夜主题（点击切回浅色晨光）" : "切换为深色极夜主题"}
              aria-label="切换浅色与深色主题"
              aria-pressed={isDark}
              className={clsx(
                "pressable flex h-9 w-9 items-center justify-center rounded-pill border shadow-sm",
                isDark
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid/90 text-inkSoft hover:border-lineStrong hover:text-accentStrong",
              )}
            >
              <IconSwap
                active={isDark}
                onIcon={<Sun className="h-4 w-4 text-accentStrong" />}
                offIcon={<Moon className="h-4 w-4" />}
              />
            </button>

            {/* Glass Clarity Mode Toggle */}
            <button
              type="button"
              onClick={toggleClarity}
              title={crispMode ? "当前：高对比读数模式（点击切回通透玻璃）" : "当前：通透玻璃模式（点击切换高对比）"}
              aria-label="切换界面清晰度"
              aria-pressed={crispMode}
              className={clsx(
                "pressable flex h-9 w-9 items-center justify-center rounded-pill border shadow-sm",
                crispMode
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid/90 text-inkSoft hover:border-lineStrong hover:text-accentStrong",
              )}
            >
              <IconSwap
                active={crispMode}
                onIcon={<Sparkles className="h-4 w-4 text-accentStrong" />}
                offIcon={<Contrast className="h-4 w-4" />}
              />
            </button>

            {/* Role-Aware Account / Visitor Login Entry */}
            {isVisitor ? (
              <Link
                href={loginHref}
                title="自动影子盘与投研功能已免登录开放；登录账户可管理私有自选分组与高级风控设置"
                className="pressable inline-flex h-9 items-center gap-1.5 rounded-pill border border-accent/40 bg-accentSoft/90 px-2.5 text-micro font-semibold text-accentStrong shadow-sm hover:bg-accent hover:text-white lg:px-3"
              >
                <LogIn className="h-3.5 w-3.5" aria-hidden />
                <span>
                  <span className="hidden lg:inline">账户 · </span>登录
                </span>
              </Link>
            ) : (
              <Link
                href="/trading"
                title={
                  user?.email
                    ? `当前账户 ${user.email} · 点击查看影子盘与风控状态`
                    : "查看影子盘与风控安全模式"
                }
                className="pressable flex h-9 items-center gap-2 rounded-pill border border-line bg-panelSolid/95 pl-1.5 pr-2 shadow-sm hover:border-accent/40 lg:pr-3"
              >
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-[#45B9F5] to-[#2474E9] text-[11px] font-bold text-white shadow-sm">
                  QP
                </span>
                <span className="flex items-center gap-1.5 text-micro font-medium text-ink">
                  <span className={clsx("h-1.5 w-1.5 rounded-full", modeMeta.dot)} aria-hidden />
                  <span className="hidden lg:inline">{modeMeta.label}</span>
                </span>
              </Link>
            )}
          </div>
        </div>
      </header>

      {/* Mobile / Narrow (< md): Glacier Top Bar + Slide-over Drawer (all touch targets >= 44px) */}
      <header className="glass-topbar sticky top-0 z-30 md:hidden">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-1.5 px-2">
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="pressable flex h-11 w-11 shrink-0 items-center justify-center rounded-control text-inkSoft hover:bg-panelAlt hover:text-ink"
            aria-label="打开导航菜单"
            aria-expanded={drawerOpen}
            aria-controls={drawerOpen ? "mobile-nav" : undefined}
          >
            <Menu className="h-5 w-5" aria-hidden />
          </button>

          <Link href="/" className="pressable flex shrink-0 items-center gap-1.5" aria-label="QuantPilot AI 投资工作台">
            <QuantPilotLogo className="h-7 w-7" />
            <span className="hidden text-[14px] font-bold tracking-tight text-ink sm:inline">QuantPilot AI</span>
          </Link>

          <form onSubmit={submitSearch} className="ml-auto flex min-w-0 flex-1 justify-end" role="search">
            <label htmlFor="symbol-search-mobile" className="sr-only">
              搜索股票代码或名称
            </label>
            <div
              className={clsx(
                "flex h-10 w-full max-w-[144px] items-center gap-1.5 rounded-pill border bg-panelSolid/90 px-2.5 shadow-sm sm:max-w-[196px]",
                searchError ? "border-negative/60" : "border-line focus-within:border-accent/55",
              )}
            >
              <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
              <input
                id="symbol-search-mobile"
                ref={mobileSearchRef}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  if (searchError) setSearchError(null);
                }}
                placeholder="搜代码/名称"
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
                    setSearchError(null);
                  }}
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

          {/* Mobile Glacier Dark <-> Light Toggle (44x44 touch target) */}
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={isDark ? "切回浅色晨光主题" : "切换为深色极夜主题"}
            aria-pressed={isDark}
            className={clsx(
              "pressable flex h-11 w-11 shrink-0 items-center justify-center rounded-pill border",
              isDark
                ? "border-accent/45 bg-accentSoft text-accentStrong"
                : "border-line bg-panelSolid/90 text-inkSoft",
            )}
          >
            <IconSwap
              active={isDark}
              onIcon={<Sun className="h-4 w-4" />}
              offIcon={<Moon className="h-4 w-4" />}
            />
          </button>

          {/* Mobile Notification Popover (44x44 touch target) */}
          <div ref={mobileNotifRef} className="relative shrink-0">
            <button
              type="button"
              onClick={() => setNotifOpen((o) => !o)}
              aria-label="查看提醒与待确认"
              aria-expanded={notifOpen}
              className="pressable relative flex h-11 w-11 items-center justify-center rounded-pill border border-line bg-panelSolid/90 text-inkSoft"
            >
              <Bell className="h-4 w-4" aria-hidden />
              {totalNotif > 0 ? (
                <span className="animate-qp-badge-pop absolute right-2.5 top-2.5 h-2 w-2 rounded-full bg-negative ring-2 ring-panelSolid" />
              ) : null}
            </button>
            {renderNotifPopover("right-0 top-12")}
          </div>
        </div>

        {/* Mobile inline validation feedback if an invalid ticker was submitted */}
        {searchError ? (
          <div
            role="alert"
            className="flex items-center justify-between gap-2 border-t border-negative/25 bg-negativeSoft px-3 py-1.5 text-micro text-negative"
          >
            <span className="truncate">{searchError}</span>
            <button
              type="button"
              onClick={() => setSearchError(null)}
              aria-label="关闭搜索提示"
              className="shrink-0 p-1"
            >
              <X className="h-3.5 w-3.5" aria-hidden />
            </button>
          </div>
        ) : null}
      </header>

      {/* Mobile Left-Edge Slide-Over Drawer (matches 4-stage desktop IA) */}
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
                    className="pressable flex h-11 w-11 items-center justify-center rounded-control text-muted hover:bg-panelAlt hover:text-ink"
                    aria-label="关闭导航菜单"
                  >
                    <X className="h-5 w-5" aria-hidden />
                  </button>
                </div>

                <nav aria-label="移动端导航" className="relative z-10 flex-1 overflow-y-auto px-2.5 py-3">
                  <div className="space-y-3">
                    {NAV_GROUPS.map((group) => (
                      <div key={group.id}>
                        <div className="px-3 pb-1 text-[10.5px] font-semibold tracking-[0.06em] text-muted">
                          {group.label}
                        </div>
                        <ul className="space-y-1">
                          {group.items.map((item) => {
                            const active = isNavItemActive(pathname, item);
                            const Icon = NAV_ICON_MAP[item.iconKey];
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
                                      : "text-inkSoft hover:bg-panelAlt hover:text-ink",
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
                      </div>
                    ))}
                  </div>
                </nav>

                <div className="relative z-10 space-y-2 border-t border-line px-4 py-3 text-micro text-muted">
                  <Link
                    href={SETTINGS_NAV_ITEM.href}
                    onClick={() => setDrawerOpen(false)}
                    aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
                    className={clsx(
                      "pressable flex min-h-[44px] w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-body font-medium",
                      isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                        ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                        : "border border-line bg-panelSolid text-ink hover:border-accent/40",
                    )}
                  >
                    <Settings2 className="h-4 w-4 shrink-0" aria-hidden />
                    <span className="flex-1">{SETTINGS_NAV_ITEM.label}</span>
                    <span
                      className={clsx(
                        "text-nano",
                        isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "text-white/85" : "text-muted",
                      )}
                    >
                      配色 · 邮件 · 体检
                    </span>
                  </Link>
                  <div className="grid grid-cols-3 gap-1.5">
                    <button
                      type="button"
                      onClick={toggleTheme}
                      className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {isDark ? "浅色主题" : "深色主题"}
                    </button>
                    <button
                      type="button"
                      onClick={togglePrivacy}
                      className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {privacyMasked ? "显示金额" : "隐藏金额"}
                    </button>
                    <button
                      type="button"
                      onClick={toggleClarity}
                      className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
                    >
                      {crispMode ? "通透玻璃" : "高对比"}
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setDrawerOpen(false);
                        setJobsOpen(true);
                      }}
                      className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1 text-center text-nano font-medium text-ink"
                    >
                      运行任务
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setDrawerOpen(false);
                        setSyncOpen(true);
                      }}
                      className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1 text-center text-nano font-medium text-ink"
                    >
                      云端同步
                    </button>
                  </div>
                  <div className="flex items-center justify-between gap-2 pt-0.5">
                    <span>
                      {runtimeBanner.labelZh} · <strong className="text-ink">{healthStatusLabelZh}</strong>
                    </span>
                    {isVisitor ? (
                      <Link
                        href={loginHref}
                        onClick={() => setDrawerOpen(false)}
                        className="inline-flex min-h-[36px] items-center gap-1 rounded-pill bg-accentSoft px-3 py-1 text-nano font-semibold text-accentStrong"
                      >
                        <LogIn className="h-3 w-3" aria-hidden />
                        账户登录
                      </Link>
                    ) : (
                      <span className="text-inkSoft">模式：{modeMeta.label}</span>
                    )}
                  </div>
                </div>
              </div>
            </div>,
            document.body,
          )
        : null}

      <AsyncJobsDrawer
        open={jobsOpen}
        onClose={() => setJobsOpen(false)}
        canMutate={canMutateLocalResearch}
        scope={accessTier}
      />
      <SyncConflictModal
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        runtimeMode={runtimeMode}
      />
    </>
  );
}

export function FooterNote() {
  return (
    <footer className="mt-8 border-t border-line bg-panel/65 backdrop-blur-sm">
      <div className="mx-auto flex max-w-[1620px] flex-wrap items-center justify-between gap-2 px-4 py-3.5 text-micro text-muted lg:px-6">
        <span>
          <strong className="font-semibold text-inkSoft">QuantPilot AI</strong> · 结论可追溯至真实数据，策略先经历史成本与影子盘验证，真实交易默认关闭
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <span>所有分析与模拟结果仅供个人研究参考，不构成投资建议</span>
          <span aria-hidden className="text-lineStrong">·</span>
          <Link href="/terms" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            使用条款与风险声明
          </Link>
          <Link href="/privacy" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            隐私说明
          </Link>
          <Link href="/settings" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            系统设置与诊断
          </Link>
        </div>
      </div>
    </footer>
  );
}
