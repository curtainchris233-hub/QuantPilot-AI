"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  ArrowLeftRight,
  Bell,
  BookOpen,
  Cloud,
  Contrast,
  Cpu,
  Eye,
  EyeOff,
  HardDrive,
  KeyRound,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Sun,
  WifiOff,
  X,
} from "lucide-react";
import { authClient } from "@/lib/auth-client";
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
  normalizeSymbolInput,
  rememberSymbolGlobal,
  relativeTimeZh,
} from "@/lib/format";
import { resolvePageContext } from "@/lib/navigation";
import { usePresence } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import { AsyncJobsDrawer } from "@/components/AsyncJobsDrawer";
import { SyncConflictModal } from "@/components/SyncConflictModal";
import { IconSwap, useToast } from "@/components/motion";
import { QuantPilotLogo } from "@/components/GlacierArtwork";
import { DesktopSidebar } from "@/components/shell/DesktopSidebar";
import { GlobalSymbolSearch } from "@/components/shell/GlobalSymbolSearch";
import { GlossaryPopover } from "@/components/shell/GlossaryPopover";
import { MobileNavDrawer } from "@/components/shell/MobileNavDrawer";
import { NotificationPopover } from "@/components/shell/NotificationPopover";

export { FooterNote } from "@/components/shell/FooterNote";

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
  if (!policy) return { label: "模拟交易", dot: "bg-accent" };
  if (policy.kill_switch_active) return { label: "急停锁定", dot: "bg-negative" };
  if (policy.execution_mode === "LIVE_AUTO") return { label: "全自动实盘", dot: "bg-positive" };
  if (policy.execution_mode === "SEMI_AUTO") return { label: "人工确认执行", dot: "bg-caution" };
  return { label: "模拟交易", dot: "bg-accent" };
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
    role,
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
  const isAdmin = role === "admin";

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [healthPopoverOpen, setHealthPopoverOpen] = useState(false);
  const [adminMenuOpen, setAdminMenuOpen] = useState(false);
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
  const adminMenuRef = useRef<HTMLDivElement | null>(null);
  const topSearchRef = useRef<HTMLInputElement | null>(null);
  const mobileSearchRef = useRef<HTMLInputElement | null>(null);

  const searchDropdownOpen = searchFocused;
  const searchPresence = usePresence(searchDropdownOpen, 170);
  const notifPresence = usePresence(notifOpen, 170);
  const glossaryPresence = usePresence(glossaryOpen, 170);
  const drawerPresence = usePresence(drawerOpen, 260);

  useEffect(() => {
    setRecent(readRecent());
    setDrawerOpen(false);
    setNotifOpen(false);
    setGlossaryOpen(false);
    setHealthPopoverOpen(false);
    setAdminMenuOpen(false);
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
    if (!notifOpen && !glossaryOpen && !healthPopoverOpen && !adminMenuOpen) return;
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
      if (adminMenuOpen && !adminMenuRef.current?.contains(target)) {
        setAdminMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setNotifOpen(false);
        setGlossaryOpen(false);
        setHealthPopoverOpen(false);
        setAdminMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [notifOpen, glossaryOpen, healthPopoverOpen, adminMenuOpen]);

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

    const menuButtonEl = menuButtonRef.current;
    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
      desktop?.removeEventListener?.("change", onBreakpoint);
      document.body.style.overflow = bodyOverflow;
      (previouslyFocused || menuButtonEl)?.focus?.();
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
        router.push(`/predictions?view=report&symbol=${encodeURIComponent(symbol)}`);
      } else if (dest === "predictions") {
        router.push(`/predictions?symbol=${encodeURIComponent(symbol)}`);
      } else {
        router.push(`/stock/${encodeURIComponent(symbol)}`);
      }
    },
    [router, pathname],
  );

  const loginHref = useMemo(() => {
    if (pathname === "/login") return "/login";
    const target = `${pathname}${currentSearchStr}`;
    return `/login?next=${encodeURIComponent(target)}`;
  }, [pathname, currentSearchStr]);

  const navigateAdminLogin = useCallback(() => {
    setQuery("");
    setSearchError(null);
    setSearchFocused(false);
    setHasKeyboardSelection(false);
    router.push(loginHref);
  }, [router, loginHref]);

  const submitSearch = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const raw = query.trim();
      if (!raw) return;
      const qLow = raw.toLowerCase();
      if (["登录", "管理员", "管理员登录", "admin", "login", "signin"].includes(qLow)) {
        navigateAdminLogin();
        return;
      }
      if (hasKeyboardSelection && matchedSymbols[activeSearchIdx]) {
        navigateSymbol(matchedSymbols[activeSearchIdx].symbol, "contextual");
        return;
      }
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
    [query, hasKeyboardSelection, matchedSymbols, activeSearchIdx, navigateSymbol, navigateAdminLogin],
  );

  const handleSignOut = useCallback(async () => {
    setAdminMenuOpen(false);
    try {
      await authClient.signOut();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("qp:auth-changed"));
      }
      toast({
        tone: "info",
        title: "已退出管理员登录",
        description: "当前已切换回公开浏览模式。",
        durationMs: 2500,
      });
      router.refresh();
    } catch {
      toast({ tone: "danger", title: "退出登录失败", description: "请稍后重试。" });
    }
  }, [router, toast]);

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

  const renderNotifPopover = (alignClass = "right-0 top-11") => (
    <NotificationPopover
      mounted={notifPresence.mounted}
      state={notifPresence.state}
      alignClass={alignClass}
      totalNotif={totalNotif}
      canAccessPrivate={canAccessPrivate}
      isVisitor={isVisitor}
      trendUnread={trendUnread}
      pendingOrders={pendingOrders}
      recentAlerts={recentAlerts}
      markingAll={markingAll}
      loginHref={loginHref}
      onMarkAllRead={handleMarkAllRead}
      onClickAlert={handleClickAlert}
      onClose={() => setNotifOpen(false)}
    />
  );

  return (
    <>
      <DesktopSidebar
        collapsed={collapsed}
        onToggleCollapse={onToggleCollapse}
        pathname={pathname}
        trendUnread={trendUnread}
        pendingOrders={pendingOrders}
        recent={recent}
        recentModuleLabel={recentModuleLabel}
        isVisitor={isVisitor}
        isAdmin={isAdmin}
        userEmail={user?.email}
        loginHref={loginHref}
        onSignOut={() => void handleSignOut()}
        healthCardRef={healthCardRef}
        healthStatus={healthStatus}
        healthStatusLabelZh={healthStatusLabelZh}
        healthImpactNoteZh={healthImpactNoteZh}
        lastHealthCheckedAt={lastHealthCheckedAt}
        probeLatencyMs={health?.probe_latency_ms}
        healthPopoverOpen={healthPopoverOpen}
        probingHealth={probingHealth}
        subsystemRows={subsystemRows}
        onToggleHealthPopover={() => setHealthPopoverOpen((v) => !v)}
        onCloseHealthPopover={() => setHealthPopoverOpen(false)}
        onManualHealthProbe={handleManualHealthProbe}
      />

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
                    "inline-flex shrink-0 items-center gap-1.5 rounded-pill border px-2 py-0.5 text-nano font-semibold",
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
                <span className="hidden rounded-pill border border-line bg-panelAlt/85 px-2 py-0.5 text-nano font-medium text-muted 2xl:inline-flex">
                  {pageCtx.desc}
                </span>
              </div>
            </div>
          </div>

          {/* Right Controls: Global Search (⌘K) + (Admin/Local: Jobs + Sync) + Glossary + Notifications + Privacy/Theme/Clarity + Prominent Admin Login */}
          <div className="flex shrink-0 items-center gap-1.5 lg:gap-2">
            {/* Global Symbol Search Pill with Format Validation & Contextual Routing */}
            <GlobalSymbolSearch
              topSearchRef={topSearchRef}
              query={query}
              normalizedQuery={normalizedQuery}
              queryValid={queryValidation.valid}
              searchFocused={searchFocused}
              searchError={searchError}
              presenceMounted={searchPresence.mounted}
              presenceState={searchPresence.state}
              matchedSymbols={matchedSymbols}
              activeSearchIdx={activeSearchIdx}
              pinnedSymbols={pinnedSymbols}
              recent={recent}
              recentModuleLabel={recentModuleLabel}
              onFocusChange={setSearchFocused}
              onQueryChange={(val) => {
                setQuery(val);
                if (searchError) setSearchError(null);
              }}
              onClear={() => {
                setQuery("");
                setSearchError(null);
                topSearchRef.current?.focus();
              }}
              onSubmit={submitSearch}
              onArrowMove={(delta) => {
                setHasKeyboardSelection(true);
                setActiveSearchIdx((i) => (i + delta + matchedSymbols.length) % matchedSymbols.length);
              }}
              onEscape={() => {
                setSearchFocused(false);
                setHasKeyboardSelection(false);
                setSearchError(null);
              }}
              onHoverIdx={setActiveSearchIdx}
              onNavigate={navigateSymbol}
              onNavigateAdminLogin={navigateAdminLogin}
              onTogglePin={togglePinSymbol}
            />

            {/* Background Tasks & Cloud Sync — Hidden for public visitors to eliminate doomed 403 clicks */}
            {canMutateLocalResearch ? (
              <>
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
              </>
            ) : null}

            {/* Plain-Chinese Investor Glossary Popover */}
            <div ref={glossaryRef} className="relative">
              <button
                type="button"
                onClick={() => setGlossaryOpen((v) => !v)}
                aria-label="查看常用术语速查"
                aria-expanded={glossaryOpen}
                title="常用投资与风控术语速查（模拟盘 / 移动止盈 / 样本外检验 / 风险分级）"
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

              <GlossaryPopover
                mounted={glossaryPresence.mounted}
                state={glossaryPresence.state}
                onClose={() => setGlossaryOpen(false)}
              />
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

            {/* ② Prominent Topbar Rightmost Admin Login / Admin Quick Menu */}
            {isVisitor ? (
              <Link
                href={loginHref}
                data-testid="topbar-admin-login"
                title="管理员登录：配置邮件推送、管理共享模拟盘与风控闸门（公开研究功能无需登录）"
                className="pressable inline-flex h-9 shrink-0 items-center gap-1.5 rounded-pill bg-[#165EC4] px-3.5 text-micro font-semibold text-white shadow-cta hover:bg-[#124FA8]"
              >
                <KeyRound className="h-3.5 w-3.5 shrink-0" aria-hidden />
                <span className="whitespace-nowrap">管理员登录</span>
              </Link>
            ) : isAdmin ? (
              <div ref={adminMenuRef} className="relative">
                <button
                  type="button"
                  data-testid="topbar-admin-menu"
                  onClick={() => setAdminMenuOpen((v) => !v)}
                  aria-expanded={adminMenuOpen}
                  aria-haspopup="menu"
                  title={user?.email ? `管理员已登录（${user.email}）` : "管理员已登录"}
                  className="pressable inline-flex h-9 shrink-0 items-center gap-1.5 rounded-pill border border-positive/40 bg-positiveSoft/85 px-3 text-micro font-semibold text-positive shadow-sm hover:bg-positiveSoft"
                >
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden />
                  <span className="whitespace-nowrap">管理员</span>
                </button>
                {adminMenuOpen ? (
                  <div
                    role="menu"
                    aria-label="管理员快捷菜单"
                    className="absolute right-0 top-11 z-50 w-52 rounded-[14px] border border-lineStrong bg-panelSolid/95 p-1.5 shadow-raised backdrop-blur-md"
                  >
                    {user?.email ? (
                      <div className="num border-b border-line px-2.5 py-2 text-nano text-muted">
                        {user.email}
                      </div>
                    ) : null}
                    <Link
                      href="/settings"
                      role="menuitem"
                      onClick={() => setAdminMenuOpen(false)}
                      className="flex items-center gap-2 rounded-control px-2.5 py-2 text-micro font-medium text-ink hover:bg-panelAlt"
                    >
                      <Settings2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                      <span>系统设置与邮件配置</span>
                    </Link>
                    <Link
                      href="/login"
                      role="menuitem"
                      onClick={() => setAdminMenuOpen(false)}
                      className="flex items-center gap-2 rounded-control px-2.5 py-2 text-micro font-medium text-ink hover:bg-panelAlt"
                    >
                      <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
                      <span>账户与权限状态</span>
                    </Link>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => void handleSignOut()}
                      className="mt-1 flex w-full items-center gap-2 rounded-control border-t border-line px-2.5 py-2 text-left text-micro font-medium text-negative hover:bg-negativeSoft/60"
                    >
                      <LogOut className="h-3.5 w-3.5" aria-hidden />
                      <span>退出登录</span>
                    </button>
                  </div>
                ) : null}
              </div>
            ) : (
              <Link
                href="/trading"
                title="本地研究工作站 · 点击查看模拟交易与风控模式"
                className="pressable flex h-9 items-center gap-2 rounded-pill border border-line bg-panelSolid/95 pl-1.5 pr-2.5 shadow-sm hover:border-accent/40"
              >
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#165EC4] text-nano font-bold text-white shadow-sm">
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

      <MobileNavDrawer
        mounted={drawerPresence.mounted}
        state={drawerPresence.state}
        drawerRef={drawerRef}
        pathname={pathname}
        trendUnread={trendUnread}
        pendingOrders={pendingOrders}
        isDark={isDark}
        privacyMasked={privacyMasked}
        crispMode={crispMode}
        isVisitor={isVisitor}
        isAdmin={isAdmin}
        userEmail={user?.email}
        canMutateLocalResearch={canMutateLocalResearch}
        loginHref={loginHref}
        runtimeLabelZh={runtimeBanner.labelZh}
        healthStatusLabelZh={healthStatusLabelZh}
        modeLabel={modeMeta.label}
        onClose={() => setDrawerOpen(false)}
        onSignOut={() => void handleSignOut()}
        onToggleTheme={toggleTheme}
        onTogglePrivacy={togglePrivacy}
        onToggleClarity={toggleClarity}
        onOpenJobs={() => setJobsOpen(true)}
        onOpenSync={() => setSyncOpen(true)}
      />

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
