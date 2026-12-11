"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  ArrowLeftRight,
  Bell,
  Cloud,
  BookOpen,
  Contrast,
  Cpu,
  Eye,
  EyeOff,
  KeyRound,
  LogOut,
  Menu,
  Moon,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sun,
  UserRound,
  WifiOff,
  X,
} from "lucide-react";
import { authClient } from "@/lib/auth-client";
import {
  ApiError,
  fetchExecutionOrders,
  fetchRiskPolicy,
  fetchTrendAlerts,
  markTrendAlertsRead,
  type RiskPolicyData,
  type SubsystemV2Key,
  type TrendAlertItem,
} from "@/lib/api";
import {
  RECENT_SYMBOLS_KEY,
  contextualSymbolHref,
  contextualSymbolModuleLabel,
  isValidNavigableSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
  relativeTimeZh,
} from "@/lib/format";
import { useMarketIndexQuotes, useMarketSessions, useSwitchableMarket } from "@/lib/marketPulse";
import { MARKET_SWITCH_ITEMS, marketCodeForTab, marketLabel } from "@/lib/markets";
import { usePresence } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import { useGlobalSymbolSearch } from "@/hooks/useGlobalSymbolSearch";
import {
  clampSearchIndex,
  chooseSearchSubmission,
  nextSearchIndex,
  type GlobalSearchResult,
} from "@/lib/globalSearch";
import { liveRestrictionLabelZh } from "@/lib/accessCapabilities";
import { AsyncJobsDrawer } from "@/components/AsyncJobsDrawer";
import { SyncConflictModal } from "@/components/SyncConflictModal";
import { IconSwap, useToast } from "@/components/motion";
import { QuantPilotLogo } from "@/components/GlacierArtwork";
import { DesktopSidebar } from "@/components/shell/DesktopSidebar";
import { GlobalSymbolSearch } from "@/components/shell/GlobalSymbolSearch";
import { GlossaryPopover } from "@/components/shell/GlossaryPopover";
import { MobileNavDrawer } from "@/components/shell/MobileNavDrawer";
import { NotificationPopover } from "@/components/shell/NotificationPopover";
import { fmtNumber, fmtPct } from "@/components/ui";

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

function modeBadgeMeta(
  policy: RiskPolicyData | null,
  error?: string | null,
): { label: string; dot: string } {
  if (!policy) {
    return error
      ? { label: "风控状态未知 · 实盘关闭", dot: "bg-caution" }
      : { label: "风控状态未加载 · 实盘关闭", dot: "bg-lineStrong" };
  }
  if (policy.kill_switch_active) return { label: "急停锁定", dot: "bg-negative" };
  if (policy.execution_mode === "LIVE_AUTO") {
    return { label: "后端请求全自动 · 前端实盘关闭", dot: "bg-caution" };
  }
  if (policy.execution_mode === "SEMI_AUTO") {
    return { label: "半自动设置 · 前端实盘关闭", dot: "bg-caution" };
  }
  if (policy.execution_mode === "READ_ONLY_PAPER") {
    return { label: "模拟盘 · 实盘固定关闭", dot: "bg-accent" };
  }
  return { label: "风控模式未识别 · 实盘关闭", dot: "bg-caution" };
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
    canManageCloud,
    canMutateLocalResearch,
    canManagePaperAccount,
    liveChannelEnabled,
    canExecuteLive,
    canPlaceRealOrders,
    liveRestrictionReason,
    isOffline,
    isVisitor,
    user,
    health,
    healthStatus,
    healthStatusLabelZh,
    healthImpactNoteZh,
    lastHealthCheckedAt,
    sessionError,
    refreshHealth,
  } = useViewer();
  const isAdmin = role === "admin";

  const [market, setMarket] = useSwitchableMarket();
  const { clocks: sessionClocks } = useMarketSessions();
  const { rows: indexRows } = useMarketIndexQuotes(market);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [healthPopoverOpen, setHealthPopoverOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeSearchIdx, setActiveSearchIdx] = useState(0);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [currentSearchStr, setCurrentSearchStr] = useState("");
  /** 顶栏玻璃只在内容真正滚到其下方时出现（Apple 玻璃白名单①）。 */
  const [topbarScrolled, setTopbarScrolled] = useState(false);

  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const [pinnedSymbols, setPinnedSymbols] = useState<string[]>(["NVDA", "0700.HK", "600519.SH"]);

  useEffect(() => {
    const onScroll = () => setTopbarScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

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
  const [privateDataError, setPrivateDataError] = useState<string | null>(null);
  const [policyError, setPolicyError] = useState<string | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [probingHealth, setProbingHealth] = useState(false);

  const drawerRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const notifRef = useRef<HTMLDivElement | null>(null);
  const mobileNotifRef = useRef<HTMLDivElement | null>(null);
  const glossaryRef = useRef<HTMLDivElement | null>(null);
  const healthCardRef = useRef<HTMLDivElement | null>(null);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);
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
    setAccountMenuOpen(false);
    setSearchError(null);
    if (typeof window !== "undefined") {
      setCurrentSearchStr(window.location.search || "");
    }
    if (pathname && pathname.startsWith("/stock/")) {
      const rawSeg = pathname.slice("/stock/".length).split("/")[0] || "";
      let sym = rawSeg.toUpperCase();
      try {
        sym = decodeURIComponent(rawSeg).trim().toUpperCase();
      } catch {
        /* ignore malformed uri */
      }
      if (sym) {
        if (sym.endsWith("-USDT") || sym.endsWith("-USD") || sym.endsWith("USDT")) {
          setMarket("crypto");
        } else if (sym.endsWith(".HK") || sym === "^HSI") {
          setMarket("hk");
        } else if (sym.endsWith(".SH") || sym.endsWith(".SZ") || sym.endsWith(".SS") || sym.endsWith(".BJ")) {
          setMarket("cn");
        } else {
          setMarket("us");
        }
      }
    }
  }, [pathname, setMarket]);

  // Fetch private unread counts & risk policy ONLY when viewer is authorized (zero doomed 403s for visitors)
  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setTrendUnread(0);
      setRecentAlerts([]);
      setPendingOrders(0);
      setPolicy(null);
      setPrivateDataError(null);
      setPolicyError(null);
      return;
    }
    let cancelled = false;
    void Promise.allSettled([
      fetchTrendAlerts(true, 6),
      fetchExecutionOrders({ status: "PENDING_CONFIRM", limit: 1 }),
      fetchRiskPolicy(),
    ]).then(([alertsResult, ordersResult, policyResult]) => {
      if (cancelled) return;
      const failed: string[] = [];
      if (alertsResult.status === "fulfilled") {
        setTrendUnread(alertsResult.value.unread_count ?? 0);
        setRecentAlerts(alertsResult.value.items ?? []);
      } else {
        setTrendUnread(0);
        setRecentAlerts([]);
        failed.push("走势提醒");
      }
      if (ordersResult.status === "fulfilled") {
        setPendingOrders(ordersResult.value.pending_confirm_count ?? 0);
      } else {
        setPendingOrders(0);
        failed.push("待确认委托");
      }
      if (policyResult.status === "fulfilled") {
        setPolicy(policyResult.value);
        setPolicyError(null);
      } else {
        setPolicy(null);
        setPolicyError(
          (policyResult.reason as ApiError)?.message || "风控策略读取失败",
        );
        failed.push("风控策略");
      }
      setPrivateDataError(
        failed.length > 0 ? `${failed.join("、")}读取失败，相关数量未知。` : null,
      );
    });
    return () => {
      cancelled = true;
    };
  }, [pathname, viewerReady, canAccessPrivate]);

  // Close popovers on outside click or Escape
  useEffect(() => {
    if (!notifOpen && !glossaryOpen && !healthPopoverOpen && !accountMenuOpen) return;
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
      if (accountMenuOpen && !accountMenuRef.current?.contains(target)) {
        setAccountMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setNotifOpen(false);
        setGlossaryOpen(false);
        setHealthPopoverOpen(false);
        setAccountMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [notifOpen, glossaryOpen, healthPopoverOpen, accountMenuOpen]);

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

  // Search results come from the backend symbol index. The explicitly-labelled
  // local shortcuts below the search box never impersonate a backend result.
  const normalizedQuery = useMemo(() => normalizeSymbolInput(query), [query]);
  const queryValidation = useMemo(() => isValidNavigableSymbol(query), [query]);
  const [hasKeyboardSelection, setHasKeyboardSelection] = useState(false);
  const remoteSearch = useGlobalSymbolSearch(query);
  const matchedSymbols = remoteSearch.items;

  useEffect(() => {
    setActiveSearchIdx(0);
    setHasKeyboardSelection(false);
    if (!query.trim()) setSearchError(null);
  }, [query, matchedSymbols]);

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

  const activateSearchResult = useCallback(
    (match: GlobalSearchResult) => {
      if (!match.selectable) {
        setSearchError(
          `${match.symbol} 当前为「${match.supportLabel}」${
            match.reasonZh ? `：${match.reasonZh}` : "，暂不能直接打开。"
          }`,
        );
        setSearchFocused(true);
        return;
      }
      navigateSymbol(match.canonicalSymbol || match.symbol, "contextual");
    },
    [navigateSymbol],
  );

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
        activateSearchResult(matchedSymbols[activeSearchIdx]);
        return;
      }
      const choice = chooseSearchSubmission(raw, matchedSymbols);
      if (choice.kind === "result") {
        activateSearchResult(choice.match);
        return;
      }
      if (choice.kind === "disambiguate") {
        setSearchError(
          `找到 ${choice.count} 个可能匹配的标的，请用 ↑↓ 选择后再按 Enter。`,
        );
        setSearchFocused(true);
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
    [
      query,
      hasKeyboardSelection,
      matchedSymbols,
      activeSearchIdx,
      activateSearchResult,
      navigateSymbol,
      navigateAdminLogin,
    ],
  );

  const handleSignOut = useCallback(async () => {
    setAccountMenuOpen(false);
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
    } catch (e) {
      toast({
        tone: "danger",
        title: "标记已读失败",
        description: (e as ApiError)?.message || "请稍后重试。",
      });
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
      .catch((e) => {
        toast({
          tone: "danger",
          title: "提醒状态更新失败",
          description: (e as ApiError)?.message || "提醒内容仍保留，请稍后重试。",
        });
      });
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
  const modeMeta = modeBadgeMeta(policy, policyError);
  const recentModuleLabel = useMemo(() => contextualSymbolModuleLabel(pathname), [pathname]);

  const currentSession = useMemo(
    () => sessionClocks.find((c) => marketCodeForTab(market) === c.code) || null,
    [sessionClocks, market],
  );

  const runtimeBanner = useMemo(() => {
    if (isOffline) {
      return {
        labelZh: "离线快照",
        toneClass: "border-caution/40 bg-cautionSoft/85 text-caution",
        dotClass: "bg-caution",
        Icon: WifiOff,
      };
    }
    if (healthStatus === "stale") {
      return {
        labelZh: "状态快照已过期",
        toneClass: "border-caution/40 bg-cautionSoft/85 text-caution",
        dotClass: "bg-caution",
        Icon: RefreshCw,
      };
    }
    if (healthStatus === "degraded") {
      return {
        labelZh: "部分服务降级或受限",
        toneClass: "border-caution/40 bg-cautionSoft/85 text-caution",
        dotClass: "bg-caution",
        Icon: RefreshCw,
      };
    }
    if (healthStatus === "unknown" || healthStatus === "checking") {
      return {
        labelZh:
          healthStatus === "checking" ? "正在核验服务状态" : "服务状态未知",
        toneClass: "border-lineStrong bg-panelAlt text-inkSoft",
        dotClass: "bg-lineStrong",
        Icon: RefreshCw,
      };
    }
    if (healthStatus === "restricted") {
      return {
        labelZh: "公开只读 · 诊断受限",
        toneClass: "border-accent/35 bg-accentSoft/85 text-accentStrong",
        dotClass: "bg-accent",
        Icon: ShieldCheck,
      };
    }
    if (runtimeMode === "local_research") {
      return {
        labelZh: "本地研究",
        toneClass: "border-accent/35 bg-accentSoft/85 text-accentStrong",
        dotClass: "bg-accent",
        Icon: Cloud,
      };
    }
    return {
      labelZh:
        runtimeMode === "cloud"
          ? "云端后端状态已明确确认"
          : "开发环境后端状态已明确确认",
      toneClass: "border-positive/35 bg-positiveSoft/85 text-positive",
      dotClass: "bg-positive",
      Icon: Cloud,
    };
  }, [isOffline, runtimeMode, healthStatus]);

  const subsystemRows = useMemo(() => {
    const subV2 = health?.subsystems_v2;
    const legacy = health?.subsystems;
    const labels: { key: SubsystemV2Key; name: string; fallbackDesc: string; fallbackStatus: string }[] = [
      {
        key: "auth",
        name: "访问模式与权限",
        fallbackDesc: isVisitor
          ? "公开研究模式（模拟交易免登录可用）"
          : runtimeMode === "local_research"
            ? "本地研究模式（真实券商已隔离）"
            : "已授权账户模式",
        fallbackStatus: legacy?.auth_role?.status || accessTier,
      },
      {
        key: "local_engine",
        name: "本地分析引擎",
        fallbackDesc: "历史行情读取、回测与后台任务处理",
        fallbackStatus: "UNKNOWN",
      },
      {
        key: "data_feeds",
        name: "多市场行情源",
        fallbackDesc: legacy?.market_data?.label_zh || "美股、港股、A 股与加密行情获取",
        fallbackStatus: legacy?.market_data?.status || "UNKNOWN",
      },
      {
        key: "cloud_api",
        name: "云端同步服务",
        fallbackDesc: "自选清单、偏好与策略草稿同步",
        fallbackStatus: isOffline ? "OFFLINE" : "UNKNOWN",
      },
      {
        key: "background_scan",
        name: "后台巡检任务",
        fallbackDesc: legacy?.scheduler_worker?.label_zh || "定时扫描跨市场异动与策略信号",
        fallbackStatus: legacy?.scheduler_worker?.status || "UNKNOWN",
      },
      {
        key: "daily_report_scheduler",
        name: "每日早报定时",
        fallbackDesc: "每天自动生成跨市场行动早报",
        fallbackStatus: runtimeMode === "local_research" ? "DISABLED_LOCAL" : "UNKNOWN",
      },
      {
        key: "notification_channels",
        name: "邮件提醒通道",
        fallbackDesc: legacy?.email_push?.label_zh || "交易机会提醒与早报邮件发送",
        fallbackStatus: legacy?.email_push?.status || "UNKNOWN",
      },
      {
        key: "broker_execution",
        name: "风控与实盘安全锁",
        fallbackDesc:
          legacy?.broker_trading?.label_zh ||
          "真实资金通道固定关闭，前端不提供真实下单入口",
        fallbackStatus: legacy?.broker_trading?.status || "UNKNOWN",
      },
      {
        key: "database",
        name: "数据存储服务",
        fallbackDesc: health?.database_connected ? "策略账本与历史记录正常落盘" : "等待数据库连接",
        fallbackStatus:
          typeof health?.database_connected === "boolean"
            ? health.database_connected
              ? "OK"
              : "DEGRADED"
            : "UNKNOWN",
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
  }, [accessTier, health, isVisitor, runtimeMode, isOffline]);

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
      dataError={privateDataError}
      loginHref={loginHref}
      onMarkAllRead={handleMarkAllRead}
      onClickAlert={handleClickAlert}
      onClose={() => setNotifOpen(false)}
    />
  );

  /* -------------------------------------------------------------- helper UI */

  const marketSwitch = (compact = false) => (
    <div
      role="group"
      aria-label="切换市场"
      className={clsx(
        "flex shrink-0 items-center rounded-[10px] bg-panelAlt p-[3px]",
        compact ? "gap-0.5" : "gap-0.5",
      )}
    >
      {MARKET_SWITCH_ITEMS.map((item) => {
        const active = market === item.id;
        return (
          <button
            key={item.id}
            type="button"
            data-market-switch={item.id}
            aria-pressed={active}
            onClick={() => setMarket(item.id)}
            className={clsx(
              "qp-hit-44 pressable rounded-[8px] font-semibold transition-colors duration-fast",
              compact ? "px-2 py-1.5 text-nano min-h-[36px]" : "px-3 py-[5px] text-micro",
              active ? "bg-accent text-onAccent shadow-sm" : "text-inkSoft hover:text-ink",
            )}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );

  const marketStatus = (
    <div
      data-market-status
      title={
        currentSession
          ? `${marketLabel(market)}：${currentSession.phaseLabel}${currentSession.countdownText ? ` · ${currentSession.countdownText}` : ""}（交易时段按交易所时区实时计算）`
          : `${marketLabel(market)}：交易时段计算中`
      }
      className="flex shrink-0 items-center gap-1.5"
    >
      <span
        className={clsx(
          "h-1.5 w-1.5 shrink-0 rounded-full",
          currentSession?.isOpen ? "bg-positive" : "bg-mutedSoft",
        )}
        aria-hidden
      />
      <span
        className={clsx(
          "whitespace-nowrap text-micro font-medium",
          currentSession?.isOpen ? "text-positive" : "text-inkSoft",
        )}
      >
        {marketLabel(market)}
        <span className="ml-1">{currentSession?.phaseLabel || "计算中"}</span>
      </span>
    </div>
  );

  const indexSummary = (visibleClass: string, idx: number) => {
    const row = indexRows[idx];
    if (!row) return null;
    const price = row.usable ? row.quote?.price ?? null : null;
    const chg = row.usable ? row.quote?.change_percent ?? null : null;
    const tone =
      chg === null ? "text-muted" : chg > 0 ? "text-up" : chg < 0 ? "text-down" : "text-muted";
    return (
      <li key={row.spec.symbol} className={clsx("flex shrink-0 items-center gap-1.5", visibleClass)}>
        <span className="whitespace-nowrap text-label font-medium text-inkSoft">{row.spec.label}</span>
        <span className="num whitespace-nowrap text-label font-semibold text-ink">
          {price !== null ? fmtNumber(price, 2) : "不可用"}
        </span>
        <span className={clsx("num whitespace-nowrap text-micro font-semibold", tone)}>
          {chg !== null ? fmtPct(chg) : "—"}
        </span>
      </li>
    );
  };

  return (
    <>
      <DesktopSidebar
        collapsed={collapsed}
        onToggleCollapse={onToggleCollapse}
        pathname={pathname}
        trendUnread={trendUnread}
        pendingOrders={pendingOrders}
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

      {/* Desktop sticky top bar — brand / market switch / market status / indices / search / bell / account */}
      <header
        data-design-shell="topbar"
        data-scrolled={topbarScrolled ? "true" : "false"}
        className="qp-topbar sticky top-0 z-30 hidden h-[60px] shrink-0 items-center md:flex"
      >
        <div className="flex h-full w-full min-w-0 items-center gap-3 px-4">
          <Link
            href="/"
            title="QuantPilot AI 投资工作台"
            aria-label="QuantPilot AI 投资工作台"
            className="pressable flex shrink-0 items-center gap-2"
          >
            <QuantPilotLogo className="h-7 w-7" />
            <span className="hidden whitespace-nowrap text-[17px] font-bold tracking-tight text-ink lg:inline">
              QuantPilot AI
            </span>
          </Link>

          <span className="h-5 w-px shrink-0 bg-line" aria-hidden />

          {marketSwitch()}

          {marketStatus}

          <span className="h-5 w-px shrink-0 bg-line" aria-hidden />

          <ul className="flex min-w-0 items-center gap-3">
            {indexSummary("hidden xl:flex", 0)}
            {indexSummary("hidden 2xl:flex", 1)}
            {indexSummary("hidden 2xl:flex", 2)}
          </ul>

          <div className="ml-auto flex shrink-0 items-center gap-2">
            <GlobalSymbolSearch
              topSearchRef={topSearchRef}
              query={query}
              normalizedQuery={normalizedQuery}
              queryValid={queryValidation.valid}
              searchFocused={searchFocused}
              searchError={searchError}
              remoteSearchError={remoteSearch.error}
              searchLoading={remoteSearch.loading}
              searchDebouncing={remoteSearch.debouncing}
              searchPartial={remoteSearch.partial}
              searchTotal={remoteSearch.total}
              searchWarnings={remoteSearch.warnings}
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
                if (matchedSymbols.length === 0) return;
                setHasKeyboardSelection(true);
                setActiveSearchIdx((i) =>
                  nextSearchIndex(i, delta, matchedSymbols.length),
                );
              }}
              onEscape={() => {
                setSearchFocused(false);
                setHasKeyboardSelection(false);
                setSearchError(null);
              }}
              onHoverIdx={(idx) => {
                setHasKeyboardSelection(true);
                setActiveSearchIdx(clampSearchIndex(idx, matchedSymbols.length));
              }}
              onNavigate={navigateSymbol}
              onActivateResult={activateSearchResult}
              onUnsupportedResult={activateSearchResult}
              onNavigateAdminLogin={navigateAdminLogin}
              onRetrySearch={remoteSearch.retry}
              onTogglePin={togglePinSymbol}
            />

            <div ref={notifRef} className="relative">
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                aria-label={
                  canAccessPrivate && privateDataError
                    ? "查看提醒与待确认，部分数据读取失败"
                    : "查看提醒与待确认"
                }
                aria-expanded={notifOpen}
                className="qp-hit-44 pressable relative flex h-8 w-8 items-center justify-center rounded-control text-inkSoft hover:bg-panelAlt hover:text-ink"
              >
                <Bell className="h-[18px] w-[18px]" aria-hidden />
                {totalNotif > 0 ? (
                  <span
                    className="animate-qp-badge-pop absolute right-1 top-1 h-2 w-2 rounded-full bg-negative ring-2 ring-panelSolid"
                    aria-hidden
                  />
                ) : canAccessPrivate && privateDataError ? (
                  <span
                    className="absolute right-1 top-1 h-2 w-2 rounded-full bg-caution ring-2 ring-panelSolid"
                    aria-hidden
                  />
                ) : null}
              </button>
              {renderNotifPopover("right-0 top-10")}
            </div>

            {/* Account avatar: admin login entry + low-priority tools that no longer fit the bar */}
            <div ref={accountMenuRef} className="relative">
              <button
                type="button"
                data-testid="topbar-account-menu"
                onClick={() => setAccountMenuOpen((v) => !v)}
                aria-expanded={accountMenuOpen}
                aria-haspopup="menu"
                aria-label="账户菜单"
                title={
                  isVisitor
                    ? "访客浏览模式 · 管理员登录与更多工具"
                    : user?.email
                      ? `已登录（${user.email}）`
                      : "账户与更多工具"
                }
                className="pressable flex h-8 w-8 items-center justify-center rounded-full bg-accent text-onAccent shadow-[0_2px_8px_rgba(49,92,245,0.28)] hover:bg-accentStrong"
              >
                <UserRound className="h-4 w-4" aria-hidden />
              </button>
              {accountMenuOpen ? (
                <div
                  role="menu"
                  aria-label="账户菜单"
                  className="absolute right-0 top-10 z-50 max-h-[calc(100vh-72px)] w-60 overflow-y-auto rounded-card border border-line bg-panelSolid p-1.5 shadow-raised"
                >
                  <div className="border-b border-line px-2.5 py-2">
                    <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                      <span className={clsx("h-1.5 w-1.5 rounded-full", modeMeta.dot)} aria-hidden />
                      <span>{isVisitor ? "访客浏览模式" : isAdmin ? "管理员已登录" : "本地研究模式"}</span>
                    </div>
                    <div className="num mt-0.5 truncate text-nano text-muted">
                      {user?.email || runtimeBanner.labelZh}
                    </div>
                    {sessionError ? (
                      <div
                        role="alert"
                        className="mt-1 rounded-control border border-negative/30 bg-negativeSoft/80 px-1.5 py-1 text-nano leading-relaxed text-negative"
                      >
                        {sessionError}
                      </div>
                    ) : null}
                    <dl className="mt-1.5 space-y-0.5 text-nano">
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-muted">云端管理</dt>
                        <dd className={canManageCloud ? "text-positive" : "text-muted"}>
                          {canManageCloud ? "允许" : "未授权或未确认"}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-muted">模拟盘管理</dt>
                        <dd className={canManagePaperAccount ? "text-positive" : "text-muted"}>
                          {canManagePaperAccount ? "允许" : "未授权或未确认"}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-muted">实盘通道</dt>
                        <dd className={liveChannelEnabled ? "text-caution" : "text-muted"}>
                          {liveChannelEnabled ? "后端报告已配置 · 前端锁定" : "固定关闭或未确认"}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-muted">真实下单</dt>
                        <dd className="text-muted">
                          {canPlaceRealOrders ? "已授权" : "不提供 · 前端硬锁"}
                        </dd>
                      </div>
                    </dl>
                    <p className="mt-1 text-nano leading-relaxed text-muted">
                      {canExecuteLive
                        ? "后端报告实盘执行能力已明确满足；本前端仍不提供真实下单入口。"
                        : `管理员角色不等于实盘许可。${liveRestrictionLabelZh(liveRestrictionReason)}`}
                    </p>
                  </div>

                  <Link
                    href="/settings"
                    role="menuitem"
                    onClick={() => setAccountMenuOpen(false)}
                    className="flex items-center gap-2 rounded-control px-2.5 py-2 text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    <Settings2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                    <span>系统设置与邮件配置</span>
                  </Link>
                  <Link
                    href="/login"
                    role="menuitem"
                    onClick={() => setAccountMenuOpen(false)}
                    className="flex items-center gap-2 rounded-control px-2.5 py-2 text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
                    <span>账户与权限状态</span>
                  </Link>

                  <div className="my-1 h-px bg-line" aria-hidden />

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      setGlossaryOpen(true);
                    }}
                    className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    <BookOpen className="h-3.5 w-3.5 text-accent" aria-hidden />
                    <span>术语速查</span>
                  </button>
                  {canMutateLocalResearch ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setAccountMenuOpen(false);
                        setJobsOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                    >
                      <Cpu className="h-3.5 w-3.5 text-accent" aria-hidden />
                      <span>运行任务</span>
                    </button>
                  ) : null}
                  {canMutateLocalResearch ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setAccountMenuOpen(false);
                        setSyncOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                    >
                      <ArrowLeftRight className="h-3.5 w-3.5 text-accent" aria-hidden />
                      <span>云端同步</span>
                    </button>
                  ) : null}
                  <button
                    type="button"
                    role="menuitemcheckbox"
                    onClick={toggleTheme}
                    aria-checked={isDark}
                    className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    {isDark ? (
                      <Sun className="h-3.5 w-3.5 text-accent" aria-hidden />
                    ) : (
                      <Moon className="h-3.5 w-3.5 text-accent" aria-hidden />
                    )}
                    <span>{isDark ? "切换到浅色主题" : "切换到深色主题"}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitemcheckbox"
                    onClick={togglePrivacy}
                    aria-checked={privacyMasked}
                    className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    {privacyMasked ? (
                      <EyeOff className="h-3.5 w-3.5 text-accent" aria-hidden />
                    ) : (
                      <Eye className="h-3.5 w-3.5 text-accent" aria-hidden />
                    )}
                    <span>{privacyMasked ? "显示金额" : "隐藏金额"}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitemcheckbox"
                    onClick={toggleClarity}
                    aria-checked={crispMode}
                    className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    <Contrast className="h-3.5 w-3.5 text-accent" aria-hidden />
                    <span>{crispMode ? "切回通透模式" : "高对比读数模式"}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      setHealthPopoverOpen(true);
                    }}
                    className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-ink hover:bg-panelAlt"
                  >
                    <RefreshCw className="h-3.5 w-3.5 text-accent" aria-hidden />
                    <span>系统状态：{healthStatusLabelZh}</span>
                  </button>

                  <div className="my-1 h-px bg-line" aria-hidden />
                  {isVisitor ? (
                    <Link
                      href={loginHref}
                      role="menuitem"
                      data-testid="topbar-admin-login"
                      onClick={() => setAccountMenuOpen(false)}
                      className="flex items-center gap-2 rounded-control bg-accent px-2.5 py-2 text-micro font-semibold text-onAccent hover:bg-accentStrong"
                    >
                      <KeyRound className="h-3.5 w-3.5" aria-hidden />
                      <span>管理员登录</span>
                    </Link>
                  ) : isAdmin ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => void handleSignOut()}
                      className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-micro font-medium text-negative hover:bg-negativeSoft/60"
                    >
                      <LogOut className="h-3.5 w-3.5" aria-hidden />
                      <span>退出登录</span>
                    </button>
                  ) : (
                    <Link
                      href="/login"
                      role="menuitem"
                      onClick={() => setAccountMenuOpen(false)}
                      className="flex items-center gap-2 rounded-control bg-accent px-2.5 py-2 text-micro font-semibold text-onAccent hover:bg-accentStrong"
                    >
                      <KeyRound className="h-3.5 w-3.5" aria-hidden />
                      <span>登录管理员账户</span>
                    </Link>
                  )}
                </div>
              ) : null}
            </div>
            {/* Glossary popover anchor (opened from the account menu) */}
            <div ref={glossaryRef} className="relative">
              {glossaryOpen ? (
                <GlossaryPopover
                  mounted={glossaryPresence.mounted}
                  state={glossaryPresence.state}
                  onClose={() => setGlossaryOpen(false)}
                />
              ) : null}
            </div>
          </div>
        </div>
      </header>

      {/* Mobile / Narrow (< md): brand + market switch + search + bell + account */}
      <header className="qp-topbar sticky top-0 z-30 md:hidden">
        <div className="flex h-14 items-center gap-1.5 px-2">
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

          <Link href="/" className="pressable flex shrink-0 items-center" aria-label="QuantPilot AI 投资工作台">
            <QuantPilotLogo className="h-7 w-7" />
          </Link>

          <div className="ml-1 min-w-0 flex-1 overflow-x-auto">{marketSwitch(true)}</div>

          <div ref={mobileNotifRef} className="relative shrink-0">
            <button
              type="button"
              onClick={() => setNotifOpen((o) => !o)}
              aria-label={
                canAccessPrivate && privateDataError
                  ? "查看提醒与待确认，部分数据读取失败"
                  : "查看提醒与待确认"
              }
              aria-expanded={notifOpen}
              className="pressable relative flex h-10 w-10 items-center justify-center rounded-control text-inkSoft hover:bg-panelAlt"
            >
              <Bell className="h-4 w-4" aria-hidden />
              {totalNotif > 0 ? (
                <span className="animate-qp-badge-pop absolute right-2 top-2 h-2 w-2 rounded-full bg-negative ring-2 ring-panelSolid" />
              ) : canAccessPrivate && privateDataError ? (
                <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-caution ring-2 ring-panelSolid" />
              ) : null}
            </button>
            {renderNotifPopover("right-0 top-11")}
          </div>

          <Link
            href={isVisitor ? loginHref : "/login"}
            aria-label={isVisitor ? "管理员登录" : "账户与权限"}
            title={isVisitor ? "管理员登录" : "账户与权限"}
            className="pressable flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent text-onAccent"
          >
            <UserRound className="h-4 w-4" aria-hidden />
          </Link>
        </div>

        <div className="flex items-center gap-2 border-t border-line px-2 py-1.5">
          <div className="min-w-0 flex-1">
            <GlobalSymbolSearch
              compact
              inputId="glacier-global-search-mobile"
              listboxId="glacier-global-search-mobile-listbox"
              topSearchRef={mobileSearchRef}
              query={query}
              normalizedQuery={normalizedQuery}
              queryValid={queryValidation.valid}
              searchFocused={searchFocused}
              searchError={searchError}
              remoteSearchError={remoteSearch.error}
              searchLoading={remoteSearch.loading}
              searchDebouncing={remoteSearch.debouncing}
              searchPartial={remoteSearch.partial}
              searchTotal={remoteSearch.total}
              searchWarnings={remoteSearch.warnings}
              presenceMounted={searchPresence.mounted}
              presenceState={searchPresence.state}
              matchedSymbols={matchedSymbols}
              activeSearchIdx={activeSearchIdx}
              pinnedSymbols={pinnedSymbols}
              recent={recent}
              recentModuleLabel={recentModuleLabel}
              onFocusChange={setSearchFocused}
              onQueryChange={(value) => {
                setQuery(value);
                if (searchError) setSearchError(null);
              }}
              onClear={() => {
                setQuery("");
                setSearchError(null);
                mobileSearchRef.current?.focus();
              }}
              onSubmit={submitSearch}
              onArrowMove={(delta) => {
                if (matchedSymbols.length === 0) return;
                setHasKeyboardSelection(true);
                setActiveSearchIdx((index) =>
                  nextSearchIndex(index, delta, matchedSymbols.length),
                );
              }}
              onEscape={() => {
                setSearchFocused(false);
                setHasKeyboardSelection(false);
                setSearchError(null);
              }}
              onHoverIdx={(idx) => {
                setHasKeyboardSelection(true);
                setActiveSearchIdx(clampSearchIndex(idx, matchedSymbols.length));
              }}
              onNavigate={navigateSymbol}
              onActivateResult={activateSearchResult}
              onUnsupportedResult={activateSearchResult}
              onNavigateAdminLogin={navigateAdminLogin}
              onRetrySearch={remoteSearch.retry}
              onTogglePin={togglePinSymbol}
            />
          </div>
          <>{marketStatus}</>
        </div>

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
