"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  BookOpenText,
  CalendarClock,
  ChevronRight,
  Clock,
  Compass,
  Download,
  Flame,
  Layers,
  Lock,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import {
  ApiError,
  addSymbolToWatchlistGroup,
  addWatchlistItem,
  createWatchlistGroup,
  deleteWatchlistGroup,
  fetchActiveSignals,
  fetchBars,
  fetchBatchQuotes,
  fetchDailyBrief,
  fetchMacroRates,
  fetchMarketRegime,
  fetchPortfolio,
  fetchRiskPolicy,
  fetchTradeJournal,
  fetchWatchlistGroups,
  fetchWorkbenchPulse,
  importWatchlistCatalog,
  removeSymbolFromWatchlistGroup,
  removeWatchlistItem,
  type ActiveSignals,
  type Bar,
  type DailyBrief,
  type MacroRatesResponse,
  type MarketRegimeResponse,
  type MarketSession,
  type Portfolio,
  type PulseCard,
  type Quote,
  type RiskPolicyData,
  type SignalItem,
  type TradeJournalResponse,
  type WatchlistGroup,
  type WatchlistQuote,
  type WorkbenchPulse,
} from "@/lib/api";
import dynamic from "next/dynamic";
import { GlacierCardWatermark, GlacierHeroBackdrop } from "@/components/GlacierArtwork";
import { rememberSymbol } from "@/components/Navbar";
import { OnboardingGuide } from "@/components/OnboardingGuide";
import { DynamicPortfolioPerformanceCard as PortfolioPerformanceCard } from "@/components/charts/dynamicCharts";

const MarketThermometerCard = dynamic(
  () => import("@/components/MarketThermometerCard").then((m) => m.MarketThermometerCard),
  { loading: () => <div className="glass-card min-h-[305px] p-4"><div className="glacier-skeleton h-5 w-40 rounded-control" /><div className="glacier-skeleton mt-3 h-52 w-full rounded-subcard" /></div> },
);
const SectorHeatmapCard = dynamic(
  () => import("@/components/SectorHeatmapCard").then((m) => m.SectorHeatmapCard),
  { loading: () => <div className="glass-card min-h-[260px] p-4"><div className="glacier-skeleton h-5 w-32 rounded-control" /><div className="glacier-skeleton mt-3 h-44 w-full rounded-subcard" /></div> },
);
const ShadowAutopilotCockpit = dynamic(
  () => import("@/components/ShadowAutopilotCockpit").then((m) => m.ShadowAutopilotCockpit),
  { loading: () => <div className="glass-card min-h-[230px] p-4"><div className="glacier-skeleton h-5 w-52 rounded-control" /><div className="glacier-skeleton mt-3 h-36 w-full rounded-subcard" /></div> },
);
const ThemeRotationCard = dynamic(
  () => import("@/components/ThemeRotationCard").then((m) => m.ThemeRotationCard),
  { loading: () => <div className="glass-card min-h-[290px] p-4"><div className="glacier-skeleton h-5 w-48 rounded-control" /><div className="glacier-skeleton mt-3 h-48 w-full rounded-subcard" /></div> },
);
const NewsFeedPanel = dynamic(
  () => import("@/components/NewsFeedPanel").then((m) => m.NewsFeedPanel),
  { loading: () => <div className="glass-card min-h-[320px] p-4"><div className="glacier-skeleton h-5 w-36 rounded-control" /><div className="glacier-skeleton mt-3 h-56 w-full rounded-subcard" /></div> },
);
const TradePlanModal = dynamic(() => import("@/components/TradePlanModal"), { ssr: false });
import {
  AnimatedNumber,
  Collapsible,
  ConfirmDialog,
  InfoTip,
  MotionBar,
  MotionPanel,
  PriceFlash,
  useToast,
} from "@/components/motion";
import {
  inferCurrencyFromSymbol,
  normalizeSymbolInput,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import {
  mergeBackendAndClientSessionClocks,
  type MarketSessionClock,
} from "@/lib/marketSession";
import { usePreferences } from "@/lib/preferences";
import { useQuoteStream } from "@/lib/useQuoteStream";
import { useViewer } from "@/lib/viewer";
import { RefreshCountdownBadge } from "@/features/workbench/RefreshCountdownBadge";
import { TrustPanel } from "@/features/workbench/TrustPanel";
import {
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  RiskGauge,
  ScoreGauge,
  SegmentedTabs,
  Sparkline,
  fmtMoney,
  fmtNumber,
  fmtPct,
  fmtPrivateMoney,
  formatDateTime,
  type PillTone,
} from "@/components/ui";

/* ------------------------------------------------------------------ types */

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

type OverviewMarketTab = "us" | "hk" | "cn" | "crypto" | "macro";
type OppFilterTab = "all" | "l2" | "l3" | "watch";
type RefreshRhythm = 0 | 60 | 300;

const SPARK_POINTS = 30;

const QUALITY_META: Record<string, { short: string; tone: PillTone; hint: string }> = {
  REALTIME: { short: "实时", tone: "positive", hint: "行情源标记为实时" },
  DELAYED: { short: "延迟", tone: "caution", hint: "行情有延迟，非盘中实时价" },
  EOD: { short: "收盘", tone: "neutral", hint: "日终已结算收盘行情" },
  STALE: { short: "缓存", tone: "caution", hint: "本地缓存行情" },
  DEFERRED: { short: "按需", tone: "neutral", hint: "切到对应分组或搜索后按需拉取最新报价" },
  UNAVAILABLE: { short: "不可用", tone: "negative", hint: "行情源暂不可用" },
};

function qualityMeta(status?: string | null) {
  return (
    (status ? QUALITY_META[status] : undefined) || {
      short: "未标注",
      tone: "neutral" as PillTone,
      hint: "后端未返回行情质量标记",
    }
  );
}

function normSymbol(raw?: string | null): string {
  return (raw || "").trim().toUpperCase();
}

function closeSeries(bars: Bar[], limit = SPARK_POINTS): (number | null)[] {
  return bars
    .slice(-limit)
    .map((b) => (b && typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null));
}

function realPointCount(series: (number | null)[]): number {
  return series.reduce<number>((n, v) => (v === null ? n : n + 1), 0);
}

function usablePrice(q?: { price?: number | null; quality_status?: string | null } | null): number | null {
  if (!q || q.quality_status === "UNAVAILABLE") return null;
  if (typeof q.price !== "number" || !Number.isFinite(q.price) || q.price <= 0) return null;
  return q.price;
}

function formatPulsePrice(card: PulseCard): string {
  if (card.price === null || card.quality_status === "UNAVAILABLE") return "不可用";
  if (card.unit === "YIELD") return `${fmtNumber(card.price, 2)}%`;
  if (card.unit === "INDEX") return fmtNumber(card.price, 2);
  return fmtMoney(card.price, 2, card.currency);
}

function sessionTone(status: string): PillTone {
  if (status === "OPEN" || status === "OPEN_24X7") return "positive";
  if (status === "PRE_MARKET" || status === "AFTER_HOURS" || status === "LUNCH_BREAK") return "caution";
  return "neutral";
}

function scoreBadgeTone(score?: number | null): PillTone {
  if (score === null || score === undefined) return "neutral";
  if (score >= 75) return "positive";
  if (score >= 55) return "accent";
  if (score >= 40) return "caution";
  return "negative";
}

function signalLevelMeta(level?: string): { text: string; tone: PillTone } {
  if (level === "L1") return { text: "L1 风险退出", tone: "negative" };
  if (level === "L2") return { text: "L2 待复核", tone: "caution" };
  return { text: "L3 观察", tone: "accent" };
}

/* ------------------------------------------------------------------- page */

export default function GlacierWorkbenchPage() {
  const { ready: viewerReady, canAccessPrivate, isVisitor } = useViewer();
  const [pulse, setPulse] = useState<LoadState<WorkbenchPulse>>({ state: "loading" });
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [journal, setJournal] = useState<TradeJournalResponse | null>(null);
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);
  const [bars, setBars] = useState<Record<string, LoadState<Bar[]>>>({});

  const [marketTab, setMarketTab] = useState<OverviewMarketTab>("us");
  const [oppTab, setOppTab] = useState<OppFilterTab>("all");
  const [baseCurrency, setBaseCurrency] = useState<DisplayCurrency>("CNY");
  const baseCurrencyRef = useRef<DisplayCurrency>("CNY");
  const [rhythm, setRhythm] = useState<RefreshRhythm>(60);
  const [countdownResetNonce, setCountdownResetNonce] = useState<number>(0);
  const [refreshTick, setRefreshTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [generatingBrief, setGeneratingBrief] = useState(false);

  const [newWatchSym, setNewWatchSym] = useState("");
  const [watchBusy, setWatchBusy] = useState(false);
  const [watchErr, setWatchErr] = useState<string | null>(null);
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);

  // OpenBB Fed H.15 Macro Yield Curve + NY Fed SOFR + v3.3 VIX Regime / Cross-Market Liquidity
  const [macroRates, setMacroRates] = useState<MacroRatesResponse | null>(null);
  const [marketRegime, setMarketRegime] = useState<MarketRegimeResponse | null>(null);

  // Multi-Group Named Watchlists (OpenStock NamedListTabs pattern + 708-stock catalog UX)
  const [watchGroups, setWatchGroups] = useState<WatchlistGroup[]>([]);
  const [activeGroupId, setActiveGroupId] = useState<string>("all");
  const [showAllGroups, setShowAllGroups] = useState(false);
  const [watchSearch, setWatchSearch] = useState("");
  const [watchVisibleCount, setWatchVisibleCount] = useState(40);
  const [deferredQuotes, setDeferredQuotes] = useState<Record<string, Quote>>({});
  const [loadingGroupQuotes, setLoadingGroupQuotes] = useState(false);
  const [importingCatalog, setImportingCatalog] = useState(false);
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [groupToDelete, setGroupToDelete] = useState<WatchlistGroup | null>(null);
  const [deletingGroupBusy, setDeletingGroupBusy] = useState(false);
  const [localWatchSymbols, setLocalWatchSymbols] = useState<string[]>([]);
  const [visitorWatchTab, setVisitorWatchTab] = useState<"core" | "local">("core");

  // Clock tick for re-evaluating session countdowns
  const [clockTick, setClockTick] = useState(0);

  const { toast } = useToast();
  const barsLoadedRef = useRef<Set<string>>(new Set());
  const deferredAttemptedRef = useRef<Set<string>>(new Set());
  const watchInputRef = useRef<HTMLInputElement | null>(null);

  /* --------------------------------------------------------- data loaders */

  const loadPulse = useCallback(async (force = false) => {
    setPulse((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      setPulse({ state: "ready", data: await fetchWorkbenchPulse(force) });
    } catch (e) {
      const err = e as ApiError;
      setPulse((prev) =>
        prev.state === "ready" && force
          ? prev
          : { state: "error", error: err?.message || "获取跨市场脉搏失败", code: err?.code },
      );
    }
  }, []);

  const loadPublicMacroAndRegime = useCallback(() => {
    fetchMacroRates(false)
      .then((res) => setMacroRates(res))
      .catch(() => {});
    fetchMarketRegime(false)
      .then((res) => setMarketRegime(res))
      .catch(() => {});
  }, []);

  const loadSignals = useCallback(async () => {
    setSignals((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      setSignals({ state: "ready", data: await fetchActiveSignals() });
    } catch (e) {
      const err = e as ApiError;
      setSignals((prev) =>
        prev.state === "ready"
          ? prev
          : { state: "error", error: err?.message || "获取量化信号失败", code: err?.code },
      );
    }
  }, []);

  const loadBrief = useCallback(
    async (force = false) => {
      if (force) setGeneratingBrief(true);
      else setBrief((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
      try {
        const data = await fetchDailyBrief(force);
        setBrief({ state: "ready", data });
        if (force) {
          toast({
            tone: "success",
            title: "站内投研晨报已更新",
            description: data.date
              ? `基线日期 ${data.date}（仅站内生成更新，未触发外部邮件投递）。`
              : "已按最新行情在站内重新生成。",
            action: { label: "查看完整晨报 →", href: "/signals?tab=brief" },
          });
        }
      } catch (e) {
        const err = e as ApiError;
        if (force) {
          toast({
            tone: "danger",
            title: "生成站内晨报失败",
            description: err?.message || "请稍后重试。",
          });
        } else {
          setBrief({ state: "error", error: err?.message || "获取投研晨报失败", code: err?.code });
        }
      } finally {
        setGeneratingBrief(false);
      }
    },
    [toast],
  );

  const loadPortfolio = useCallback(async (ccyOverride?: DisplayCurrency) => {
    const targetCcy = ccyOverride ?? baseCurrencyRef.current;
    setPortfolio((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      setPortfolio({ state: "ready", data: await fetchPortfolio(targetCcy) });
    } catch (e) {
      const err = e as ApiError;
      setPortfolio((prev) =>
        prev.state === "ready"
          ? prev
          : { state: "error", error: err?.message || "读取模拟账户失败", code: err?.code },
      );
    }
  }, []);

  const loadPrivateTradingMeta = useCallback(async (ccyOverride?: DisplayCurrency) => {
    const targetCcy = ccyOverride ?? baseCurrencyRef.current;
    fetchTradeJournal({ limit: 80, base_currency: targetCcy })
      .then((res) => setJournal(res))
      .catch(() => {});
    fetchRiskPolicy()
      .then((res) => setPolicy(res))
      .catch(() => {});
    fetchWatchlistGroups()
      .then((res) => setWatchGroups(res.groups || []))
      .catch(() => {});
  }, []);

  const handleBaseCurrencyChange = useCallback(
    (next: DisplayCurrency) => {
      baseCurrencyRef.current = next;
      saveBaseCurrency(next);
      setBaseCurrency(next);
      if (canAccessPrivate) {
        void loadPortfolio(next);
        fetchTradeJournal({ limit: 80, base_currency: next })
          .then((res) => setJournal(res))
          .catch(() => {});
      }
    },
    [canAccessPrivate, loadPortfolio],
  );

  const loadBarsFor = useCallback(async (symbols: string[]) => {
    const targets = Array.from(new Set(symbols.map(normSymbol).filter((s) => s && !s.startsWith("^"))));
    if (!targets.length) return;
    await Promise.all(
      targets.map(async (symbol) => {
        try {
          const data = await fetchBars(symbol, "3mo");
          setBars((prev) => ({
            ...prev,
            [symbol]: { state: "ready", data: Array.isArray(data) ? data : [] },
          }));
        } catch {
          setBars((prev) => ({
            ...prev,
            [symbol]: { state: "error", error: "走势暂不可用" },
          }));
        }
      }),
    );
  }, []);

  // Public pulse + macro/regime + browser local watchlist load immediately for all users (0 403s!)
  useEffect(() => {
    const saved = readSavedBaseCurrency("CNY");
    baseCurrencyRef.current = saved;
    if (saved !== "CNY") setBaseCurrency(saved);
    try {
      const rawLocal = window.localStorage.getItem("qp.localWatchlist.v70");
      if (rawLocal) {
        const parsed = JSON.parse(rawLocal);
        if (Array.isArray(parsed)) {
          const cleanSyms = Array.from(
            new Set(parsed.map((x) => String(x || "").trim().toUpperCase()).filter(Boolean)),
          );
          setLocalWatchSymbols(cleanSyms);
        }
      }
    } catch {
      /* ignore localStorage quota/parse issues */
    }
    void loadPulse(false);
    loadPublicMacroAndRegime();
  }, [loadPulse, loadPublicMacroAndRegime]);

  // Admin-only data loads ONLY after viewer capability confirms private access (P0-02)
  useEffect(() => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      setOppTab("watch");
      return;
    }
    const saved = baseCurrencyRef.current;
    void loadSignals();
    void loadBrief(false);
    void loadPortfolio(saved);
    void loadPrivateTradingMeta(saved);
  }, [viewerReady, canAccessPrivate, loadSignals, loadBrief, loadPortfolio, loadPrivateTradingMeta]);

  useEffect(() => {
    setClockTick(1);
    const id = window.setInterval(() => {
      setClockTick((t) => t + 1);
    }, 30_000);
    return () => window.clearInterval(id);
  }, []);

  const handleAutoPulseTick = useCallback(() => {
    void loadPulse(true);
  }, [loadPulse]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    barsLoadedRef.current.clear();
    deferredAttemptedRef.current.clear();
    setRefreshTick((t) => t + 1);
    loadPublicMacroAndRegime();
    if (canAccessPrivate) {
      await Promise.all([
        loadPulse(true),
        loadSignals(),
        loadBrief(false),
        loadPortfolio(),
        loadPrivateTradingMeta(),
      ]);
    } else {
      await loadPulse(true);
    }
    setCountdownResetNonce((n) => n + 1);
    setRefreshing(false);
  }, [
    canAccessPrivate,
    loadPublicMacroAndRegime,
    loadPulse,
    loadSignals,
    loadBrief,
    loadPortfolio,
    loadPrivateTradingMeta,
    rhythm,
  ]);

  const loadDeferredQuotes = useCallback(async (symbols: string[], force = false) => {
    const clean = Array.from(
      new Set(
        symbols
          .map((s) => s.trim().toUpperCase())
          .filter((s) => s && (force || !deferredAttemptedRef.current.has(s))),
      ),
    ).slice(0, 30);
    if (!clean.length) return;
    clean.forEach((s) => deferredAttemptedRef.current.add(s));
    setLoadingGroupQuotes(true);
    try {
      const res = await fetchBatchQuotes(clean);
      if (Array.isArray(res) && res.length > 0) {
        setDeferredQuotes((prev) => {
          const next = { ...prev };
          for (const q of res) {
            const key = (q?.symbol || "").trim().toUpperCase();
            if (key) next[key] = q;
          }
          return next;
        });
      }
    } catch {
      // Keep UI calm; user can manually click 刷新本组行情 to retry
    } finally {
      setLoadingGroupQuotes(false);
    }
  }, []);

  useEffect(() => {
    if (!canAccessPrivate && localWatchSymbols.length > 0) {
      void loadDeferredQuotes(localWatchSymbols.slice(0, 20), false);
    }
  }, [canAccessPrivate, localWatchSymbols, loadDeferredQuotes]);

  const handleImportCatalog = useCallback(async () => {
    if (!canAccessPrivate || importingCatalog) return;
    setImportingCatalog(true);
    setWatchErr(null);
    try {
      const res = await importWatchlistCatalog();
      deferredAttemptedRef.current.clear();
      if (res.groups?.groups) {
        setWatchGroups(res.groups.groups);
      } else {
        fetchWatchlistGroups()
          .then((g) => setWatchGroups(g.groups || []))
          .catch(() => {});
      }
      await loadPulse(true);
      const totalItems = res.watchlist?.count ?? res.watchlist?.items?.length ?? 708;
      const totalGroups = res.groups?.groups?.length ?? 19;
      toast({
        tone: "success",
        title: `已补齐全部长桥自选（共 ${totalItems} 只标的 · ${totalGroups} 个分组）`,
        description: `本次新增 ${res.added_symbols} 只股票与 ${res.added_groups} 个分组，原有个人自选已保留。`,
        durationMs: 4200,
      });
    } catch (err) {
      const msg = (err as ApiError)?.message || "导入长桥自选清单失败";
      setWatchErr(msg);
      toast({ tone: "danger", title: "导入清单失败", description: msg });
    } finally {
      setImportingCatalog(false);
    }
  }, [canAccessPrivate, importingCatalog, loadPulse, toast]);

  const handleAddWatch = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = normalizeSymbolInput(newWatchSym);
    if (!sym) return;

    if (!canAccessPrivate) {
      const upper = sym.toUpperCase();
      setLocalWatchSymbols((prev) => {
        const next = [upper, ...prev.filter((s) => s !== upper)];
        try {
          window.localStorage.setItem("qp.localWatchlist.v70", JSON.stringify(next));
        } catch {
          /* ignore */
        }
        return next;
      });
      setVisitorWatchTab("local");
      setNewWatchSym("");
      void loadDeferredQuotes([upper], true);
      toast({
        tone: "success",
        title: `已加入本地自选：${upper}`,
        description: "已保存在当前浏览器，随时可在「核心观察池 / 本地自选」间切换。",
        durationMs: 2600,
      });
      watchInputRef.current?.focus();
      return;
    }

    setWatchBusy(true);
    setWatchErr(null);
    try {
      if (activeGroupId !== "all") {
        const res = await addSymbolToWatchlistGroup(activeGroupId, sym);
        setWatchGroups(res.groups || []);
        toast({
          tone: "success",
          title: `已归档 ${sym} 至「${res.group.name}」`,
          durationMs: 2400,
        });
      } else {
        await addWatchlistItem({ symbol: sym });
        toast({ tone: "success", title: `已加入自选：${sym}`, durationMs: 2400 });
      }
      setNewWatchSym("");
      await loadPulse(true);
      watchInputRef.current?.focus();
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "添加自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const handleRemoveWatch = async (symbol: string) => {
    if (!canAccessPrivate) {
      const upper = symbol.trim().toUpperCase();
      setLocalWatchSymbols((prev) => {
        const next = prev.filter((s) => s !== upper);
        try {
          window.localStorage.setItem("qp.localWatchlist.v70", JSON.stringify(next));
        } catch {
          /* ignore */
        }
        return next;
      });
      toast({ tone: "info", title: `已从本地关注移除 ${upper}`, durationMs: 2400 });
      return;
    }

    setWatchBusy(true);
    setWatchErr(null);
    try {
      if (activeGroupId !== "all") {
        const res = await removeSymbolFromWatchlistGroup(activeGroupId, symbol);
        setWatchGroups(res.groups || []);
        toast({
          tone: "info",
          title: `已从「${res.group.name}」移出 ${symbol}`,
          durationMs: 4200,
          action: {
            label: "撤销",
            onClick: async () => {
              try {
                const back = await addSymbolToWatchlistGroup(activeGroupId, symbol);
                setWatchGroups(back.groups || []);
              } catch {
                /* ignore */
              }
            },
          },
        });
      } else {
        await removeWatchlistItem(symbol);
        await loadPulse(true);
        toast({
          tone: "info",
          title: `已从自选移除 ${symbol}`,
          description: "如需恢复可点击右侧撤销。",
          durationMs: 5500,
          action: {
            label: "撤销移除",
            onClick: async () => {
              try {
                await addWatchlistItem({ symbol });
                await loadPulse(true);
                toast({ tone: "success", title: `已恢复自选：${symbol}`, durationMs: 2200 });
              } catch {
                toast({ tone: "danger", title: `恢复 ${symbol} 失败` });
              }
            },
          },
        });
      }
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "移除自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canAccessPrivate) return;
    const name = newGroupName.trim();
    if (!name) return;
    setWatchBusy(true);
    setWatchErr(null);
    try {
      const res = await createWatchlistGroup({ name });
      setWatchGroups(res.groups || []);
      setActiveGroupId(res.group.id);
      setNewGroupName("");
      setCreatingGroup(false);
      toast({ tone: "success", title: `已创建分组「${res.group.name}」` });
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "创建分组失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const confirmDeleteGroup = async () => {
    if (!groupToDelete) return;
    setDeletingGroupBusy(true);
    try {
      const res = await deleteWatchlistGroup(groupToDelete.id);
      setWatchGroups(res.groups || []);
      if (activeGroupId === groupToDelete.id) setActiveGroupId("all");
      toast({ tone: "info", title: `已删除自选分组「${groupToDelete.name}」` });
      setGroupToDelete(null);
    } catch (err) {
      toast({ tone: "danger", title: "删除分组失败", description: (err as ApiError)?.message });
    } finally {
      setDeletingGroupBusy(false);
    }
  };

  /* ------------------------------------------------------ derived metrics */

  const { privacyMasked } = usePreferences();
  const sessions: MarketSession[] =
    pulse.state === "ready" ? pulse.data.all_sessions || pulse.data.sessions : [];
  const liveClocks: MarketSessionClock[] = useMemo(() => {
    if (clockTick === 0) return [];
    return mergeBackendAndClientSessionClocks(sessions, new Date());
  }, [sessions, clockTick]);

  const rawWatchItems: WatchlistQuote[] = pulse.state === "ready" ? pulse.data.watchlist.items : [];
  const localWatchSet = useMemo(() => new Set(localWatchSymbols), [localWatchSymbols]);

  const sseTargetSymbols = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    const marketList =
      marketTab === "us"
        ? m.us.filter((c) => c.symbol !== "^VIX").slice(0, 3)
        : marketTab === "hk"
          ? m.hk.slice(0, 3)
          : marketTab === "cn"
            ? m.cn.slice(0, 3)
            : marketTab === "crypto"
              ? (pulse.data.crypto_pulse || []).slice(0, 3)
              : [];
    const candidates = [
      ...marketList.filter((c) => c.unit !== "YIELD").map((c) => c.symbol),
      ...localWatchSymbols.slice(0, 4),
      ...rawWatchItems.slice(0, 6).map((w) => w.canonical_symbol),
    ];
    return Array.from(
      new Set(candidates.map((s) => s.trim().toUpperCase()).filter((s) => s && !s.startsWith("^"))),
    ).slice(0, 9);
  }, [pulse, marketTab, localWatchSymbols, rawWatchItems]);

  const { quotes: sseQuotes, connected: sseConnected } = useQuoteStream(sseTargetSymbols, {
    enabled: rhythm > 0,
    intervalSeconds: 5,
    maxEvents: 6,
  });

  const allWatchItems: WatchlistQuote[] = useMemo(() => {
    const existingKeys = new Set(rawWatchItems.map((it) => it.canonical_symbol.toUpperCase()));
    const localExtraItems: WatchlistQuote[] = !canAccessPrivate
      ? localWatchSymbols
          .filter((sym) => !existingKeys.has(sym))
          .map((sym) => ({
            symbol: sym,
            canonical_symbol: sym,
            name: sym,
            market: "us_equity",
            market_timezone: "America/New_York",
            currency: inferCurrencyFromSymbol(sym),
            group: "我的关注",
            note: "",
            added_at: "",
            price: null,
            change: null,
            change_percent: null,
            volume: null,
            pe_ratio: null,
            market_cap: null,
            quality_status: "DEFERRED",
            quote_deferred: true,
            source: "local_browser",
            updated_at: null,
            in_portfolio: false,
            holding_quantity: 0,
          }))
      : [];

    return [...localExtraItems, ...rawWatchItems].map((it) => {
      const symKey = it.canonical_symbol.toUpperCase();
      const fetched = deferredQuotes[symKey];
      const live = sseQuotes[symKey];
      let merged = it;
      if (fetched && typeof fetched.price === "number" && fetched.price > 0) {
        merged = {
          ...merged,
          name: merged.name && merged.name !== merged.canonical_symbol ? merged.name : fetched.name || merged.canonical_symbol,
          price: fetched.price,
          change: fetched.change ?? merged.change,
          change_percent: fetched.change_percent ?? merged.change_percent,
          quality_status: fetched.quality_status || "DELAYED",
          quote_deferred: false,
          source: fetched.source || merged.source,
          updated_at: fetched.updated_at || merged.updated_at,
        };
      }
      if (live && typeof live.price === "number" && live.price > 0) {
        merged = {
          ...merged,
          price: live.price,
          change: live.change ?? merged.change,
          change_percent: live.change_percent ?? merged.change_percent,
          quality_status: live.quality_status || merged.quality_status,
          quote_deferred: false,
          updated_at: live.updated_at || merged.updated_at,
        };
      }
      return merged;
    });
  }, [canAccessPrivate, localWatchSymbols, rawWatchItems, deferredQuotes, sseQuotes]);

  const activeCustomGroup = useMemo(
    () => watchGroups.find((g) => g.id === activeGroupId) || null,
    [watchGroups, activeGroupId],
  );
  const watchItems: WatchlistQuote[] = useMemo(() => {
    if (isVisitor) {
      if (visitorWatchTab === "local") {
        const bySym = new Map(allWatchItems.map((it) => [it.canonical_symbol.toUpperCase(), it]));
        return localWatchSymbols
          .map((sym) => bySym.get(sym.toUpperCase()))
          .filter((it): it is WatchlistQuote => Boolean(it));
      }
      // Core pool tab always shows the full public catalog (708) without being overwritten by local picks
      const coreSet = new Set(rawWatchItems.map((it) => it.canonical_symbol.toUpperCase()));
      return allWatchItems.filter((it) => coreSet.has(it.canonical_symbol.toUpperCase()));
    }
    if (!activeCustomGroup) return allWatchItems;
    const bySym = new Map(allWatchItems.map((it) => [it.canonical_symbol.toUpperCase(), it]));
    return activeCustomGroup.symbols.map(
      (sym) =>
        bySym.get(sym.toUpperCase()) || {
          symbol: sym,
          canonical_symbol: sym,
          name: sym,
          market: "us_equity",
          market_timezone: "America/New_York",
          currency: inferCurrencyFromSymbol(sym),
          group: activeCustomGroup.name,
          note: "",
          added_at: "",
          price: null,
          change: null,
          change_percent: null,
          volume: null,
          pe_ratio: null,
          market_cap: null,
          quality_status: "DEFERRED",
          quote_deferred: true,
          source: "deferred",
          updated_at: null,
          in_portfolio: false,
          holding_quantity: 0,
        },
    );
  }, [isVisitor, visitorWatchTab, localWatchSymbols, rawWatchItems, activeCustomGroup, allWatchItems]);

  const filteredWatchItems: WatchlistQuote[] = useMemo(() => {
    const q = watchSearch.trim().toLowerCase();
    if (!q) return watchItems;
    return watchItems.filter((it) => {
      return (
        it.canonical_symbol.toLowerCase().includes(q) ||
        (it.symbol || "").toLowerCase().includes(q) ||
        (it.name || "").toLowerCase().includes(q) ||
        (it.group || "").toLowerCase().includes(q)
      );
    });
  }, [watchItems, watchSearch]);

  const visibleWatchItems: WatchlistQuote[] = useMemo(
    () => filteredWatchItems.slice(0, watchVisibleCount),
    [filteredWatchItems, watchVisibleCount],
  );

  const displayedWatchGroups: WatchlistGroup[] = useMemo(() => {
    if (showAllGroups || watchGroups.length <= 5) return watchGroups;
    const top = watchGroups.slice(0, 5);
    if (activeCustomGroup && !top.some((g) => g.id === activeCustomGroup.id)) {
      return [...top, activeCustomGroup];
    }
    return top;
  }, [watchGroups, showAllGroups, activeCustomGroup]);

  useEffect(() => {
    setWatchVisibleCount(40);
  }, [activeGroupId, watchSearch]);

  // Auto-fetch quotes on demand when switching to a group, searching, or expanding beyond initial top live set
  useEffect(() => {
    if (!(oppTab === "watch" || isVisitor)) return;
    if (activeGroupId === "all" && !watchSearch.trim() && watchVisibleCount <= 40) return;
    const missing = visibleWatchItems
      .filter((it) => it.price === null && it.quote_deferred)
      .map((it) => it.canonical_symbol)
      .filter((sym) => !deferredAttemptedRef.current.has(sym.toUpperCase()));
    if (!missing.length) return;
    const timer = window.setTimeout(() => {
      void loadDeferredQuotes(missing.slice(0, 24), false);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [oppTab, isVisitor, activeGroupId, watchSearch, watchVisibleCount, visibleWatchItems, loadDeferredQuotes]);
  const vixLevel = pulse.state === "ready" && pulse.data.vix_available ? pulse.data.vix_level : null;

  const overviewCards = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    const raw =
      marketTab === "us"
        ? m.us.filter((c) => c.symbol !== "^VIX").slice(0, 3)
        : marketTab === "hk"
          ? m.hk.slice(0, 3)
          : marketTab === "cn"
            ? m.cn.slice(0, 3)
            : marketTab === "crypto"
              ? (pulse.data.crypto_pulse || []).slice(0, 3)
              : [...m.macro, ...m.us.filter((c) => c.symbol === "^VIX")].slice(0, 3);
    return raw.map((c) => {
      if (c.unit === "YIELD" || c.unit === "INDEX") return c;
      const live = sseQuotes[c.symbol.toUpperCase()];
      if (!live || typeof live.price !== "number" || live.price <= 0) return c;
      return {
        ...c,
        price: live.price,
        change: live.change ?? c.change,
        change_percent: live.change_percent ?? c.change_percent,
        quality_status: live.quality_status || c.quality_status,
      };
    });
  }, [pulse, marketTab, sseQuotes]);

  // Lazy-load 3M sparklines ONLY for the 3 currently visible Market Overview cards (P1-08)
  useEffect(() => {
    if (pulse.state !== "ready" || overviewCards.length === 0) return;
    const activeSyms = overviewCards
      .map((c) => normSymbol(c.symbol))
      .filter((s) => s && !s.startsWith("^") && !barsLoadedRef.current.has(s));
    if (!activeSyms.length) return;
    activeSyms.forEach((s) => barsLoadedRef.current.add(s));
    void loadBarsFor(activeSyms);
  }, [pulse.state, overviewCards, loadBarsFor]);

  const l1Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l1_risk_exits || [] : []),
    [canAccessPrivate, signals],
  );
  const l2Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l2_trade_opportunities || [] : []),
    [canAccessPrivate, signals],
  );
  const l3Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l3_watchlist || [] : []),
    [canAccessPrivate, signals],
  );

  const allEvaluatedSignals = useMemo(() => {
    return [...l2Items, ...l3Items, ...l1Items].sort(
      (a, b) => (b.scores?.composite ?? -1) - (a.scores?.composite ?? -1),
    );
  }, [l1Items, l2Items, l3Items]);

  const aggregateScores = useMemo(() => {
    if (allEvaluatedSignals.length === 0) return null;
    const avg = (vals: number[]) =>
      vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : null;
    const inv = allEvaluatedSignals
      .map((s) => s.scores?.investment)
      .filter((v): v is number => typeof v === "number");
    const tim = allEvaluatedSignals
      .map((s) => s.scores?.timing)
      .filter((v): v is number => typeof v === "number");
    const risk = allEvaluatedSignals
      .map((s) => s.scores?.risk)
      .filter((v): v is number => typeof v === "number");
    const comp = allEvaluatedSignals
      .map((s) => s.scores?.composite)
      .filter((v): v is number => typeof v === "number");
    const avgRisk = avg(risk);
    return {
      composite: avg(comp),
      investment: avg(inv),
      timing: avg(tim),
      risk: avgRisk,
      riskControl: avgRisk !== null ? Math.round((100 - avgRisk) * 10) / 10 : null,
      count: allEvaluatedSignals.length,
    };
  }, [allEvaluatedSignals]);

  const top3ConcentrationPct = useMemo(() => {
    if (!canAccessPrivate || portfolio.state !== "ready" || !portfolio.data.account_available) return null;
    const nav = portfolio.data.total_nav || 0;
    if (nav <= 0) return null;
    const top3 = [...(portfolio.data.holdings || [])]
      .sort((a, b) => b.market_value - a.market_value)
      .slice(0, 3)
      .reduce((sum, h) => sum + h.market_value, 0);
    return Math.round((top3 / nav) * 1000) / 10;
  }, [canAccessPrivate, portfolio]);

  const filteredOpps = useMemo(() => {
    if (oppTab === "l2") return l2Items;
    if (oppTab === "l3") return l3Items;
    return allEvaluatedSignals.slice(0, 6);
  }, [oppTab, l2Items, l3Items, allEvaluatedSignals]);

  // Honest count badges — NEVER show "0" when unauthorized, loading, or failed! (P0-02, P2-01)
  const oppCountSuffix = useMemo(() => {
    if (!viewerReady) return "检测中";
    if (!canAccessPrivate) return "需授权";
    if (signals.state === "loading") return "加载中";
    if (signals.state === "error") return "暂不可确认";
    return String(l2Items.length + l3Items.length);
  }, [viewerReady, canAccessPrivate, signals.state, l2Items.length, l3Items.length]);

  const riskCountSuffix = useMemo(() => {
    if (!viewerReady) return "检测中";
    if (!canAccessPrivate) return "需授权";
    if (signals.state === "loading") return "加载中";
    if (signals.state === "error") return "暂不可确认";
    return String(l1Items.length);
  }, [viewerReady, canAccessPrivate, signals.state, l1Items.length]);

  const dailyTakeaways = useMemo(() => {
    const spy = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "SPY") : null;
    const qqq = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "QQQ") : null;
    const btc =
      pulse.state === "ready"
        ? (pulse.data.crypto_pulse || []).find((c) => c.symbol === "BTC-USDT")
        : null;
    const marketLine =
      spy && spy.price !== null
        ? `美股风向标 SPY ${fmtPct(spy.change_percent)}、QQQ ${
            qqq && qqq.price !== null ? fmtPct(qqq.change_percent) : "—"
          }${vixLevel !== null ? `，VIX ${fmtNumber(vixLevel, 2)}` : ""}${
            btc && btc.price !== null ? `；BTC 7×24h ${fmtPct(btc.change_percent)}` : ""
          }。`
        : "正在同步美股、港股、A 股与加密现货核心风向标快照。";

    const oppLine = !canAccessPrivate
      ? "公开只读模式开放跨市场「选股雷达」与「三分钟结论研报」，可一键筛选美/港/A/加密现货及 6 大产业主题池。"
      : signals.state !== "ready"
        ? "正在扫描个人观察池 L1/L2/L3 量化信号状态，未加载完成前绝不默认显示 0。"
        : l2Items.length > 0
          ? `当前命中 ${l2Items.length} 个 L2 待人工复核候选（如 ${l2Items
              .slice(0, 2)
              .map((x) => x.symbol)
              .join(" / ")}），需人工复核图表与止损后决策。`
          : `当前观察池共追踪 ${l3Items.length} 个 L3 标的，尚无满足严苛 L2 阈值的开仓候选，保持耐心等待结构共振。`;

    const riskLine = !canAccessPrivate
      ? `跨市场波动率状态：${marketRegime?.vix_regime?.badge_zh || "实时监测中"}；私有持仓 L1 止损与急停风控需管理员登录后查看。`
      : l1Items.length > 0
        ? `触发 ${l1Items.length} 项 L1 高风险预警（${l1Items
            .map((x) => x.symbol)
            .slice(0, 3)
            .join("、")}），优先核查防守止损位。`
        : policy?.kill_switch_active
          ? "全局 Kill-Switch 急停处于激活状态，新开仓已全面锁定。"
          : `硬风控在线守护（单笔上限 ${policy?.max_risk_per_trade_pct ?? 1.5}% · -${
              policy?.halve_drawdown_pct ?? 5
            }% 半仓 / -${policy?.max_total_drawdown_pct ?? 10}% 熔断）。`;

    const stratLine =
      canAccessPrivate && journal?.by_strategy && journal.by_strategy.length > 0
        ? `实盘/模拟记分卡追踪 ${journal.by_strategy.length} 套策略，累计已实现 ${fmtPrivateMoney(
            journal.summary.total_realized_pnl,
            2,
            journal.display_currency || baseCurrency,
            privacyMasked,
            true,
          )}，平均滑点 ${
            journal.summary.avg_slippage_bps !== null
              ? `${journal.summary.avg_slippage_bps >= 0 ? "+" : ""}${journal.summary.avg_slippage_bps.toFixed(1)} bps`
              : "—"
          }。`
        : "所有候选策略均须先在「策略中心」完成扣费样本外验证与 12 阶防过拟合核验，严禁未经验证直接进入实盘。";

    return [
      { key: "市场", text: marketLine },
      { key: "机会", text: oppLine },
      { key: "风险", text: riskLine },
      { key: "策略", text: stratLine },
    ];
  }, [
    pulse,
    vixLevel,
    canAccessPrivate,
    signals.state,
    l1Items,
    l2Items,
    l3Items,
    marketRegime,
    policy,
    journal,
    baseCurrency,
    privacyMasked,
  ]);

  const riskBadge = useMemo(() => {
    if (policy?.kill_switch_active || l1Items.length > 0) {
      return { text: "高风险警戒", tone: "negative" as PillTone };
    }
    if (marketRegime?.vix_regime?.hard_brake) {
      return { text: "VIX 倒挂刹车", tone: "negative" as PillTone };
    }
    const r = aggregateScores?.risk;
    if (r === null || r === undefined) {
      if (vixLevel !== null) {
        if (vixLevel >= 25) return { text: "高波动警戒", tone: "negative" as PillTone };
        if (vixLevel >= 18) return { text: "温和波动", tone: "caution" as PillTone };
        return { text: "平稳低波", tone: "positive" as PillTone };
      }
      return { text: "监测中", tone: "neutral" as PillTone };
    }
    if (r >= 68) return { text: "偏高风险", tone: "negative" as PillTone };
    if (r >= 45) return { text: "中等风险", tone: "caution" as PillTone };
    return { text: "低风险", tone: "positive" as PillTone };
  }, [policy, l1Items, marketRegime, aggregateScores, vixLevel]);

  return (
    <div className="space-y-3.5">
      {/* L1 / Kill-Switch Above-the-Fold Urgent Banner */}
      <Collapsible open={Boolean(canAccessPrivate && policy?.kill_switch_active)}>
        {canAccessPrivate && policy?.kill_switch_active ? (
          <div
            role="alert"
            className="glass-card flex flex-wrap items-center justify-between gap-2 border-negative/40 bg-negativeSoft/90 px-4 py-2.5"
          >
            <div className="flex items-center gap-2 text-body font-semibold text-negative">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
              <span>全局 Kill-Switch 急停已激活：{policy.kill_switch_reason || "新开仓已锁定"}</span>
            </div>
            <Button size="sm" variant="danger" href="/trading?tab=risk">
              前往风控中心排查
            </Button>
          </div>
        ) : null}
      </Collapsible>

      {/* ================================================================ ROW 1 (Above the Fold): <h1> Task Summary (7 cols) + Market Overview (5 cols) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-stretch">
        {/* Today's Investment Workbench Summary */}
        <section className="glass-card relative flex min-h-[176px] flex-col justify-between overflow-hidden px-5 py-4 xl:col-span-7">
          <GlacierHeroBackdrop />

          <div className="relative z-10 max-w-[680px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-nano font-bold uppercase tracking-[0.1em] text-accentStrong">
                今日投资工作台
              </span>
              {liveClocks.map((clk) => (
                <Pill
                  key={clk.code}
                  tone={clk.tone}
                  title={`${clk.label} 当地时间 ${clk.localTime} · ${clk.countdownText}`}
                >
                  {clk.label} {clk.phaseLabel}
                  <span className="num opacity-85">· {clk.countdownText}</span>
                </Pill>
              ))}
            </div>

            <h1 className="mt-2 text-[22px] font-bold leading-snug tracking-tight text-ink sm:text-[25px]">
              看清跨市场行情、重点机会与风险
            </h1>
            <p className="mt-1 text-body text-inkSoft">
              覆盖美股、港股、A 股与加密现货，所有评分、研报与模拟交易（影子盘）均基于真实行情可核验计算，缺数直接明示。
            </p>
          </div>

          <div className="relative z-10 mt-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" size="sm" href="/signals" className="rounded-pill px-4">
                <Play className="h-3.5 w-3.5 fill-current" aria-hidden />
                今日买卖机会 ({oppCountSuffix})
              </Button>
              <Button variant="secondary" size="sm" href="/screener" className="rounded-pill">
                <Compass className="h-3.5 w-3.5 text-accent" aria-hidden />
                选股雷达
              </Button>
              <Button variant="secondary" size="sm" href="/predictions?view=report" className="rounded-pill">
                <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
                AI 研报
              </Button>
              <Button variant="secondary" size="sm" href="/signals?tab=risk" className="rounded-pill">
                <AlertTriangle
                  className={clsx("h-3.5 w-3.5", l1Items.length > 0 ? "text-negative" : "text-caution")}
                  aria-hidden
                />
                风险提醒 ({riskCountSuffix})
              </Button>
            </div>

            {/* Live Stream Indicator + Refresh Rhythm Pill */}
            <div className="flex flex-wrap items-center gap-1.5">
              {sseConnected ? (
                <Pill tone="positive" title="跨市场实时报价推送已连接">
                  <span className="inline-block h-1.5 w-1.5 rounded-full bg-positive" aria-hidden />
                  行情自动更新中
                </Pill>
              ) : null}
              <div className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid/85 p-0.5 text-nano shadow-sm">
                <Clock className="ml-1.5 h-3 w-3 text-muted" aria-hidden />
                <SegmentedTabs
                  ariaLabel="自动刷新频率"
                  size="xs"
                  value={String(rhythm) as "0" | "60" | "300"}
                  onChange={(v) => setRhythm(Number(v) as RefreshRhythm)}
                  className="border-0 bg-transparent p-0 shadow-none"
                  items={[
                    { id: "0", label: "手动" },
                    { id: "60", label: "60s" },
                    { id: "300", label: "5m" },
                  ]}
                />
                <RefreshCountdownBadge
                  rhythm={rhythm}
                  resetNonce={countdownResetNonce}
                  onTriggerRefresh={handleAutoPulseTick}
                />
                <button
                  type="button"
                  onClick={() => void refreshAll()}
                  disabled={refreshing}
                  aria-label="立即刷新全部"
                  title="立即刷新全部行情与信号"
                  className="pressable flex h-6 w-6 items-center justify-center rounded-pill text-inkSoft hover:bg-accentSoft hover:text-accentStrong"
                >
                  <RefreshCw className={clsx("h-3 w-3", refreshing && "qp-spinner")} aria-hidden />
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Market Overview: Top-Right 3 Frosted Mini Cards with Lazy Sparklines */}
        <Card className="flex min-h-[176px] flex-col justify-between xl:col-span-5">
          <CardHeader
            title="市场概览"
            aside={
              <div className="flex flex-wrap items-center gap-2">
                <SegmentedTabs
                  ariaLabel="切换市场概览区域"
                  value={marketTab}
                  onChange={setMarketTab}
                  size="xs"
                  items={[
                    { id: "us", label: "美股" },
                    { id: "hk", label: "港股" },
                    { id: "cn", label: "A 股" },
                    { id: "crypto", label: "加密" },
                    { id: "macro", label: "跨资产" },
                  ]}
                />
              </div>
            }
          />

          {pulse.state === "loading" ? (
            <LoadingBlock label="正在加载全球主要市场风向标…" rows={2} />
          ) : pulse.state === "error" ? (
            <ErrorBlock
              title="市场概览加载失败"
              message={pulse.error}
              retrying={refreshing}
              onRetry={() => void loadPulse(true)}
            />
          ) : (
            <MotionPanel panelKey={marketTab} className="px-4 pb-3.5">
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                {overviewCards.map((card) => {
                  const qm = qualityMeta(card.quality_status);
                  const symKey = normSymbol(card.symbol);
                  const barState = bars[symKey];
                  const series = barState?.state === "ready" ? closeSeries(barState.data) : [];
                  const hasSpark = realPointCount(series) >= 2;
                  const sparkTone =
                    (card.change_percent ?? 0) > 0
                      ? "positive"
                      : (card.change_percent ?? 0) < 0
                        ? "negative"
                        : "accent";
                  const clickable = !card.symbol.startsWith("^");
                  const tile = (
                    <div className="glass-subcard pressable-tile flex h-full flex-col justify-between p-3 hover:border-accent/35">
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate text-micro font-medium text-inkSoft" title={card.name}>
                          {card.name}
                        </span>
                        <Pill tone={qm.tone} title={qm.hint}>
                          {qm.short}
                        </Pill>
                      </div>
                      <div className="mt-1">
                        <PriceFlash value={card.price}>
                          <div className="num text-[20px] font-bold leading-tight tracking-tight text-ink">
                            {formatPulsePrice(card)}
                          </div>
                        </PriceFlash>
                        <div className="mt-0.5 flex items-center justify-between gap-1 text-micro">
                          {card.price !== null ? (
                            <DeltaText value={card.change_percent} />
                          ) : (
                            <span className="text-muted">—</span>
                          )}
                          <span className="num text-nano text-muted">{card.label}</span>
                        </div>
                      </div>
                      <div className="mt-2 h-8 w-full">
                        {hasSpark ? (
                          <Sparkline
                            data={series}
                            width={140}
                            height={30}
                            tone={sparkTone}
                            className="h-full w-full"
                          />
                        ) : (
                          <div className="flex h-full items-center text-nano text-mutedSoft">
                            {card.symbol.startsWith("^") ? "指数快照" : "按需加载走势"}
                          </div>
                        )}
                      </div>
                    </div>
                  );

                  return clickable ? (
                    <Link
                      key={card.symbol}
                      href={`/stock/${encodeURIComponent(card.symbol)}`}
                      onClick={() => rememberSymbol(card.symbol)}
                    >
                      {tile}
                    </Link>
                  ) : (
                    <div key={card.symbol}>{tile}</div>
                  );
                })}
              </div>

              {marketTab === "macro" && macroRates?.available ? (
                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-line bg-panelAlt/75 px-3 py-2 text-nano">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="font-semibold text-accentStrong">Fed H.15 美债曲线</span>
                    {macroRates.yields["2Y"] != null ? (
                      <span className="num text-inkSoft">
                        2Y <strong className="text-ink">{macroRates.yields["2Y"].toFixed(2)}%</strong>
                      </span>
                    ) : null}
                    {macroRates.yields["10Y"] != null ? (
                      <span className="num text-inkSoft">
                        10Y <strong className="text-ink">{macroRates.yields["10Y"].toFixed(2)}%</strong>
                      </span>
                    ) : null}
                    {macroRates.spread_10y_2y != null ? (
                      <span
                        className={clsx(
                          "num font-semibold",
                          macroRates.spread_10y_2y < 0 ? "text-negative" : "text-positive",
                        )}
                      >
                        10Y-2Y {macroRates.spread_10y_2y >= 0 ? "+" : ""}
                        {macroRates.spread_10y_2y.toFixed(2)}%
                      </span>
                    ) : null}
                    {macroRates.sofr?.rate != null ? (
                      <span className="num text-inkSoft">
                        SOFR <strong className="text-ink">{macroRates.sofr.rate.toFixed(2)}%</strong>
                      </span>
                    ) : null}
                  </div>
                  <Pill tone={macroRates.inverted ? "negative" : macroRates.curve_signal === "FLAT" ? "caution" : "positive"}>
                    {macroRates.curve_label_zh}
                  </Pill>
                </div>
              ) : null}

              <div className="mt-2 flex items-center justify-between text-nano text-muted">
                <span>
                  {marketTab === "us"
                    ? "美股采用 SPY / QQQ / DIA 真实 ETF 报价（非期货虚标）"
                    : marketTab === "hk"
                      ? "港股核心 ETF：盈富基金 2800.HK · 恒生科技 3033.HK"
                      : marketTab === "cn"
                        ? "A 股核心指数：沪深 300 · 创业板指"
                        : marketTab === "crypto"
                          ? "加密现货 7×24h 连续报价：BTC-USDT · ETH-USDT · SOL-USDT"
                          : "跨资产：美联储 H.15 利率曲线 · 黄金 GLD · 波动率 VIX"}
                </span>
                {pulse.data.as_of ? (
                  <span className="num">更新 {formatDateTime(pulse.data.as_of)}</span>
                ) : null}
              </div>
            </MotionPanel>
          )}
        </Card>
      </div>

      {/* Slim expandable onboarding strip placed below the primary above-the-fold hero */}
      <OnboardingGuide />

      {/* ================================================================ ROW 2: Portfolio/Public Hub (5) | Score + Opps (4) | Risk + Heatmap (3) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-start">
        {/* Left 5 cols: Simulated Portfolio (Admin) OR Clean Public Research & Verification Hub (Visitor) */}
        <div className="xl:col-span-5">
          {!viewerReady ? (
            <Card>
              <LoadingBlock label="正在核对工作台访问模式…" rows={3} />
            </Card>
          ) : isVisitor ? (
            <Card className="overflow-hidden">
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>公开研究与跨市场验证中心</span>
                    <Pill tone="accent">公开只读模式</Pill>
                  </span>
                }
                description="无需登录即可完整体验跨市场行情、三分钟证据链研报、主题选股雷达与真实规则历史回测。"
                aside={
                  <Button size="sm" variant="primary" href="/login?next=%2F">
                    <Lock className="h-3.5 w-3.5" aria-hidden />
                    管理员登录
                  </Button>
                }
              />
              <div className="space-y-3 border-t border-line px-4 py-3.5">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {[
                    { sym: "NVDA", tag: "美股 AI 算力", href: "/predictions?view=report&symbol=NVDA" },
                    { sym: "0700.HK", tag: "港股科技龙头", href: "/predictions?view=report&symbol=0700.HK" },
                    { sym: "600519.SH", tag: "A 股核心消费", href: "/predictions?view=report&symbol=600519.SH" },
                    { sym: "BTC-USDT", tag: "加密现货 7×24h", href: "/predictions?view=report&symbol=BTC-USDT" },
                  ].map((item) => (
                    <Link
                      key={item.sym}
                      href={item.href}
                      onClick={() => rememberSymbol(item.sym)}
                      className="glass-subcard pressable-tile flex flex-col justify-between p-2.5 hover:border-accent/40"
                    >
                      <span className="num text-label font-bold text-ink">{item.sym}</span>
                      <span className="mt-0.5 text-nano text-muted">{item.tag}</span>
                    </Link>
                  ))}
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="rounded-subcard border border-line bg-panelAlt/70 p-3 text-micro">
                    <div className="font-semibold text-ink">已向访客开放的真实能力</div>
                    <p className="mt-1 leading-relaxed text-muted">
                      跨市场选股雷达、22 项财报快照、走势结构与次日开盘统计、5 年校准概率及单股/组合历史回测。
                    </p>
                  </div>
                  <div className="rounded-subcard border border-line bg-panelAlt/70 p-3 text-micro">
                    <div className="font-semibold text-ink">需管理员授权的私有能力</div>
                    <p className="mt-1 leading-relaxed text-muted">
                      个人模拟/实盘持仓净值、持仓风控预警与待复核交易计划、每日邮件投递、分策略实盘授权与自动交易管理。
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-nano text-muted">
                  <span>支持多币种净值归因（CNY / USD / HKD）与链上现货 6 维前置风控预检</span>
                  <Link href="/trading" className="font-semibold text-accentStrong hover:underline">
                    预览组合相关性与链上风控 →
                  </Link>
                </div>
              </div>
            </Card>
          ) : (
            <PortfolioPerformanceCard
              portfolioState={portfolio}
              journal={journal}
              onRetry={() => void loadPortfolio()}
              baseCurrency={baseCurrency}
              onBaseCurrencyChange={handleBaseCurrencyChange}
            />
          )}
        </div>

        {/* Middle 4 cols: AI 3D Score Gauge + Opportunities Watch Table */}
        <div className="flex flex-col gap-3.5 xl:col-span-4">
          {/* AI Investment Score */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5">
                  <span>AI 投资评分</span>
                  <span className="text-micro font-normal text-muted">
                    {isVisitor ? "(跨市场三维体系)" : "(观察池总评)"}
                  </span>
                </span>
              }
              aside={
                <Link href="/screener" className="text-micro font-medium text-accentStrong hover:underline">
                  选股雷达 →
                </Link>
              }
            />
            {!viewerReady ? (
              <LoadingBlock label="正在初始化三维评分模块…" rows={2} />
            ) : isVisitor ? (
              <div className="space-y-2.5 px-4 pb-3.5 text-micro">
                <p className="leading-relaxed text-inkSoft">
                  三维实测模型独立评估<strong>投资价值</strong>（毛利/ROE/增速/估值）、<strong>交易时机</strong>（均线/动能/结构）与<strong>风险折算</strong>（波动/回撤/财报窗口），加密现货自动豁免公司财报指标。
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="primary" href="/screener">
                    浏览全市场实时评分榜
                  </Button>
                  <Button size="sm" variant="secondary" href="/predictions?view=report&symbol=NVDA">
                    查看 NVDA 评分拆解
                  </Button>
                </div>
              </div>
            ) : signals.state === "loading" ? (
              <LoadingBlock label="正在计算三维实测评分…" rows={2} />
            ) : signals.state === "error" ? (
              <ErrorBlock title="评分暂不可用" message={signals.error} onRetry={() => void loadSignals()} />
            ) : (
              <div className="px-4 pb-3.5">
                <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center">
                  <ScoreGauge
                    score={aggregateScores?.composite ?? null}
                    label="三维综合分"
                    size={112}
                  />
                  <div className="w-full min-w-0 flex-1 space-y-2">
                    {[
                      {
                        label: "投资价值",
                        tip: "基于真实毛利率、ROE、营收增速、现金流与估值计算，越高越优。",
                        value: aggregateScores?.investment ?? null,
                        gradient: "bg-gradient-to-r from-[#35C9C1] to-[#2486EC]",
                      },
                      {
                        label: "技术时机",
                        tip: "基于趋势均线排列、RSI/MACD 动能与突破结构计算，越高越佳。",
                        value: aggregateScores?.timing ?? null,
                        gradient: "bg-gradient-to-r from-[#45B9F5] to-[#2474E9]",
                      },
                      {
                        label: "风控安全分",
                        tip: "由 100 减去风险指数换算（越高越稳健），与右侧「风险指数（越高越险）」互为镜像。",
                        value: aggregateScores?.riskControl ?? null,
                        gradient: "bg-gradient-to-r from-[#26C9BF] to-[#13834F]",
                      },
                    ].map((dim) => (
                      <div key={dim.label} className="flex items-center gap-2">
                        <span className="inline-flex w-[74px] shrink-0 items-center gap-0.5 text-micro font-medium text-inkSoft">
                          <span className="truncate">{dim.label}</span>
                          <InfoTip text={dim.tip} />
                        </span>
                        <div className="flex-1">
                          <MotionBar percent={dim.value} barClassName={dim.gradient} />
                        </div>
                        <span className="w-7 shrink-0 text-right text-micro font-semibold text-ink">
                          <AnimatedNumber
                            value={dim.value}
                            format={(n) => String(Math.round(n))}
                            duration={440}
                          />
                        </span>
                      </div>
                    ))}
                    <div className="pt-0.5 text-nano text-muted">
                      覆盖 {signals.data.evaluated_count}/{signals.data.total_count} 标的 · 真实财报与量价多因子实测口径
                    </div>
                  </div>
                </div>
              </div>
            )}
          </Card>

          {/* Compact Opportunities & Personal/Core Watchlist Table */}
          <Card variant="dense" className="flex flex-col overflow-hidden">
            <CardHeader
              title={
                <span className="flex items-center gap-1.5">
                  <span>
                    {isVisitor
                      ? visitorWatchTab === "local"
                        ? "本地自选"
                        : "核心观察池"
                      : "投资机会观察"}
                  </span>
                  <span className="num text-micro font-normal text-muted">
                    ({oppTab === "watch" || isVisitor ? filteredWatchItems.length : allEvaluatedSignals.length})
                  </span>
                </span>
              }
              aside={
                isVisitor ? (
                  <SegmentedTabs
                    ariaLabel="切换核心观察池与本地自选"
                    value={visitorWatchTab}
                    onChange={setVisitorWatchTab}
                    size="xs"
                    items={[
                      { id: "core", label: `核心观察池 (${rawWatchItems.length})` },
                      { id: "local", label: `本地自选 (${localWatchSymbols.length})` },
                    ]}
                  />
                ) : (
                  <SegmentedTabs
                    ariaLabel="筛选机会与自选池"
                    value={oppTab}
                    onChange={setOppTab}
                    size="xs"
                    items={[
                      { id: "all", label: "全部" },
                      { id: "l2", label: `待复核 (${l2Items.length})` },
                      { id: "l3", label: "观察池" },
                      {
                        id: "watch",
                        label: allWatchItems.length > 0 ? `自选 (${allWatchItems.length})` : "自选池",
                      },
                    ]}
                  />
                )
              }
            />

            <MotionPanel panelKey={isVisitor ? `watch-${visitorWatchTab}` : oppTab} className="flex flex-col">
              {oppTab === "watch" || isVisitor ? (
                <div className="flex flex-col px-4 pb-3.5">
                  {canAccessPrivate && pulse.state === "ready" && allWatchItems.length < 50 ? (
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-accent/25 bg-accentSoft/45 px-2.5 py-2 text-nano">
                      <span className="text-inkSoft">
                        当前仅 <strong className="num text-ink">{allWatchItems.length}</strong> 只关注标的，可一键补齐内置跨市场自选清单（708 只标的）
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        loading={importingCatalog}
                        icon={<Download className="h-3 w-3" />}
                        onClick={() => void handleImportCatalog()}
                        className="h-7 px-2 text-nano"
                      >
                        一键补齐 708 只自选
                      </Button>
                    </div>
                  ) : null}

                  {canAccessPrivate ? (
                    <>
                      {/* Multi-Group Named Watchlist Tabs */}
                      <div
                        className={clsx(
                          "mb-2 flex flex-wrap items-center gap-1",
                          showAllGroups && "max-h-[126px] overflow-y-auto pr-0.5",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => setActiveGroupId("all")}
                          className={clsx(
                            "pressable rounded-pill border px-2.5 py-0.5 text-nano font-medium",
                            activeGroupId === "all"
                              ? "border-accent/40 bg-accentSoft text-accentStrong"
                              : "border-line bg-panelSolid/80 text-muted hover:text-ink",
                          )}
                        >
                          全部 ({allWatchItems.length})
                        </button>
                        {displayedWatchGroups.map((g) => {
                          const active = activeGroupId === g.id;
                          return (
                            <span
                              key={g.id}
                              className={clsx(
                                "inline-flex max-w-full items-center gap-1 rounded-pill border py-0.5 pl-2.5 pr-1.5 text-nano font-medium",
                                active
                                  ? "border-accent/40 bg-accentSoft text-accentStrong"
                                  : "border-line bg-panelSolid/80 text-muted hover:text-ink",
                              )}
                            >
                              <button
                                type="button"
                                onClick={() => setActiveGroupId(g.id)}
                                className="pressable max-w-[180px] truncate leading-none"
                                title={`${g.name} (${g.count} 只)`}
                              >
                                {g.name} ({g.count})
                              </button>
                              {active ? (
                                <button
                                  type="button"
                                  aria-label={`删除分组 ${g.name}`}
                                  title="删除此分组"
                                  onClick={() => setGroupToDelete(g)}
                                  className="pressable rounded-full p-0.5 text-muted hover:bg-negativeSoft hover:text-negative"
                                >
                                  <Trash2 className="h-2.5 w-2.5" aria-hidden />
                                </button>
                              ) : null}
                            </span>
                          );
                        })}
                        {watchGroups.length > 5 ? (
                          <button
                            type="button"
                            onClick={() => setShowAllGroups((v) => !v)}
                            className="pressable rounded-pill border border-lineStrong bg-panelAlt/85 px-2 py-0.5 text-nano font-medium text-accentStrong hover:border-accent/40"
                          >
                            {showAllGroups ? "收起分组" : `展开全部 ${watchGroups.length} 个分组`}
                          </button>
                        ) : null}
                        {creatingGroup ? (
                          <form onSubmit={handleCreateGroup} className="inline-flex items-center gap-1">
                            <input
                              autoFocus
                              aria-label="新建自选分组名称"
                              value={newGroupName}
                              onChange={(e) => setNewGroupName(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Escape") {
                                  setCreatingGroup(false);
                                  setNewGroupName("");
                                }
                              }}
                              placeholder="分组名如 半导体"
                              className="h-6 w-24 rounded-pill border border-accent/50 bg-panelSolid px-2 text-nano text-ink focus:outline-none"
                            />
                            <button
                              type="submit"
                              disabled={watchBusy}
                              className="pressable rounded-pill bg-accent px-2 py-0.5 text-nano font-medium text-white"
                            >
                              保存
                            </button>
                          </form>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setCreatingGroup(true)}
                            className="pressable inline-flex items-center gap-0.5 rounded-pill border border-dashed border-lineStrong px-2 py-0.5 text-nano text-muted hover:border-accent/40 hover:text-accentStrong"
                          >
                            <Plus className="h-2.5 w-2.5" aria-hidden />
                            新分组
                          </button>
                        )}
                      </div>
                    </>
                  ) : null}

                  <form onSubmit={handleAddWatch} className="mb-2 flex items-center gap-1.5">
                    <input
                      ref={watchInputRef}
                      aria-label="添加关注标的"
                      value={newWatchSym}
                      onChange={(e) => {
                        setNewWatchSym(e.target.value);
                        if (watchErr) setWatchErr(null);
                      }}
                      placeholder={
                        !canAccessPrivate
                          ? "添加自选代码（如 TSLA / 0700.HK / 600519.SH · 存于本地）"
                          : activeCustomGroup
                            ? `连续添加至「${activeCustomGroup.name}」（如 TSLA / 腾讯）`
                            : "输入代码或名称（TSLA / 腾讯 / 600519）"
                      }
                      autoComplete="off"
                      spellCheck={false}
                      className="h-8 min-w-0 flex-1 rounded-control border border-lineStrong bg-panelSolid px-2.5 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      variant="primary"
                      loading={watchBusy}
                      icon={<Plus className="h-3.5 w-3.5" />}
                      className="h-8 shrink-0 px-2.5"
                    >
                      添加
                    </Button>
                  </form>
                  {watchErr ? <p className="animate-qp-shake mb-1.5 text-nano text-negative">{watchErr}</p> : null}

                  {/* Fast inline search & on-demand batch quote loader for large watchlists */}
                  {watchItems.length > 10 ? (
                    <div className="mb-2 flex items-center gap-1.5">
                      <div className="relative min-w-0 flex-1">
                        <Search
                          className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                          aria-hidden
                        />
                        <input
                          value={watchSearch}
                          onChange={(e) => setWatchSearch(e.target.value)}
                          placeholder={`在当前 ${watchItems.length} 只标的中搜代码或公司名…`}
                          aria-label="在关注列表中筛选标的"
                          autoComplete="off"
                          spellCheck={false}
                          className="h-7 w-full rounded-control border border-line bg-panelAlt/70 pl-7 pr-6 text-nano text-ink placeholder:text-mutedSoft focus:border-accent focus:bg-panelSolid focus:outline-none"
                        />
                        {watchSearch ? (
                          <button
                            type="button"
                            onClick={() => setWatchSearch("")}
                            aria-label="清空筛选"
                            className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                          >
                            <X className="h-3 w-3" aria-hidden />
                          </button>
                        ) : null}
                      </div>
                      <button
                        type="button"
                        disabled={loadingGroupQuotes || visibleWatchItems.length === 0}
                        onClick={() =>
                          void loadDeferredQuotes(
                            visibleWatchItems.slice(0, 30).map((it) => it.canonical_symbol),
                            true,
                          )
                        }
                        title="拉取当前可见列表前 30 只标的的最新实时报价"
                        className="pressable inline-flex h-7 shrink-0 items-center gap-1 rounded-control border border-line bg-panelSolid px-2 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong disabled:opacity-50"
                      >
                        <RefreshCw
                          className={clsx("h-3 w-3", loadingGroupQuotes && "animate-spin")}
                          aria-hidden
                        />
                        <span>{loadingGroupQuotes ? "拉取中" : "刷本组行情"}</span>
                      </button>
                    </div>
                  ) : null}

                  {pulse.state === "loading" && watchItems.length === 0 ? (
                    <LoadingBlock label="正在读取跨市场核心观察池…" rows={3} />
                  ) : filteredWatchItems.length === 0 ? (
                    <EmptyBlock
                      title={
                        watchSearch.trim()
                          ? `未找到匹配「${watchSearch.trim()}」的标的`
                          : isVisitor && visitorWatchTab === "local"
                            ? "本地自选暂无标的"
                            : activeCustomGroup
                              ? `分组「${activeCustomGroup.name}」暂无标的`
                              : "暂无观察标的"
                      }
                      description={
                        watchSearch.trim()
                          ? "可清空筛选关键词，或直接在上方输入框把它加入关注池。"
                          : isVisitor && visitorWatchTab === "local"
                            ? "在上方输入代码（如 NVDA / 0700.HK / 600519.SH）即可免登录保存至本机浏览器，同时不影响核心观察池。"
                            : "可在上方输入代码或中文名归档美/港/A 股与加密现货。"
                      }
                    />
                  ) : (
                    <>
                      <div className="max-h-[290px] overflow-y-auto">
                        <table className="w-full table-fixed border-collapse text-micro">
                          <thead className="sr-only">
                            <tr>
                              <th scope="col">标的</th>
                              <th scope="col">最新价</th>
                              <th scope="col">涨跌幅</th>
                              {canAccessPrivate || visitorWatchTab === "local" ? (
                                <th scope="col">操作</th>
                              ) : null}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line/70">
                            {visibleWatchItems.map((it) => {
                              const wCcy = inferCurrencyFromSymbol(it.canonical_symbol, it.currency);
                              const isDeferred = Boolean(it.quote_deferred) && it.price === null;
                              const showRemoveCol = canAccessPrivate || visitorWatchTab === "local";
                              return (
                                <tr key={it.canonical_symbol} className="group transition-colors duration-fast hover:bg-accent/[0.04]">
                                  <td className="min-w-0 py-1.5 pr-2">
                                    <div className="flex min-w-0 items-baseline gap-1.5">
                                      <Link
                                        href={`/stock/${encodeURIComponent(it.canonical_symbol)}`}
                                        onClick={() => rememberSymbol(it.canonical_symbol)}
                                        className="num shrink-0 font-semibold text-ink hover:text-accentStrong"
                                      >
                                        {it.canonical_symbol}
                                      </Link>
                                      <span className="min-w-0 truncate text-nano text-muted" title={it.name}>
                                        {it.name}
                                      </span>
                                    </div>
                                  </td>
                                  <td className="num w-[86px] whitespace-nowrap py-1.5 text-right font-medium text-ink">
                                    {it.price !== null ? (
                                      <PriceFlash value={it.price}>{fmtMoney(it.price, 2, wCcy)}</PriceFlash>
                                    ) : isDeferred ? (
                                      <button
                                        type="button"
                                        onClick={() => void loadDeferredQuotes([it.canonical_symbol], true)}
                                        className="pressable text-nano font-normal text-muted hover:text-accentStrong"
                                        title="点击单独拉取最新报价"
                                      >
                                        {loadingGroupQuotes ? "加载中…" : "点此查价"}
                                      </button>
                                    ) : (
                                      <span className="text-muted">暂不可用</span>
                                    )}
                                  </td>
                                  <td className="w-[64px] whitespace-nowrap py-1.5 pl-1.5 text-right">
                                    {it.price !== null ? <DeltaText value={it.change_percent} /> : "—"}
                                  </td>
                                  {showRemoveCol ? (
                                    <td className="w-[28px] py-1.5 pl-1 text-right">
                                      {canAccessPrivate || localWatchSet.has(it.canonical_symbol.toUpperCase()) ? (
                                        <button
                                          type="button"
                                          onClick={() => void handleRemoveWatch(it.canonical_symbol)}
                                          aria-label={`移除 ${it.canonical_symbol}`}
                                          title={
                                            !canAccessPrivate
                                              ? "从本地关注移除"
                                              : activeCustomGroup
                                                ? `从「${activeCustomGroup.name}」移出`
                                                : "移除自选（支持 5 秒撤销）"
                                          }
                                          className="pressable rounded p-1 text-mutedSoft opacity-75 transition-opacity hover:bg-negativeSoft hover:text-negative sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100"
                                        >
                                          <Trash2 className="h-3 w-3" aria-hidden />
                                        </button>
                                      ) : null}
                                    </td>
                                  ) : null}
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      {filteredWatchItems.length > visibleWatchItems.length ? (
                        <div className="mt-2 flex items-center justify-between gap-2 border-t border-line/60 pt-2 text-nano text-muted">
                          <span className="num">
                            已显示 {visibleWatchItems.length} / {filteredWatchItems.length} 只
                          </span>
                          <button
                            type="button"
                            onClick={() => setWatchVisibleCount((n) => n + 40)}
                            className="pressable rounded-pill border border-lineStrong bg-panelSolid px-2.5 py-0.5 font-medium text-accentStrong hover:border-accent/40"
                          >
                            再展开 {Math.min(40, filteredWatchItems.length - visibleWatchItems.length)} 只
                          </button>
                        </div>
                      ) : filteredWatchItems.length > 10 ? (
                        <div className="mt-1.5 flex items-center justify-between border-t border-line/50 pt-1.5 text-nano text-muted">
                          <span>共 {filteredWatchItems.length} 只标的</span>
                          <span>点代码进入个股深挖与 K 线分析</span>
                        </div>
                      ) : null}
                    </>
                  )}
                </div>
              ) : signals.state === "loading" ? (
                <LoadingBlock label="正在扫描机会排行…" rows={3} />
              ) : signals.state === "error" ? (
                <ErrorBlock title="机会列表加载失败" message={signals.error} onRetry={() => void loadSignals()} />
              ) : filteredOpps.length === 0 ? (
                <EmptyBlock
                  title={oppTab === "l2" ? "当前无满足 L2 阈值的标的" : "暂无可展示标的"}
                  description="L2 为严苛量化初筛待复核候选（非买入指令），可前往「选股雷达」扩展扫描范围。"
                />
              ) : (
                <div className="overflow-x-auto px-2 pb-3">
                  <table className="w-full border-collapse text-micro">
                    <thead>
                      <tr className="border-b border-line text-nano text-muted">
                        <th className="px-1.5 py-1.5 text-left font-semibold">代码</th>
                        <th className="px-1.5 py-1.5 text-center font-semibold">评分</th>
                        <th className="px-1.5 py-1.5 text-right font-semibold">最新价</th>
                        <th className="px-1.5 py-1.5 text-right font-semibold">涨跌幅</th>
                        <th className="px-1.5 py-1.5 text-right font-semibold">等级</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line/65">
                      {filteredOpps.map((item) => {
                        const p = usablePrice(item);
                        const itemCcy = inferCurrencyFromSymbol(item.symbol);
                        const lv = signalLevelMeta(item.decision?.level);
                        const shortLv =
                          item.decision?.level === "L1"
                            ? "L1 风险"
                            : item.decision?.level === "L2"
                              ? "L2 复核"
                              : "L3 观察";
                        return (
                          <tr key={item.symbol} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                            <td className="px-1.5 py-2">
                              <Link
                                href={`/stock/${encodeURIComponent(item.symbol)}`}
                                onClick={() => rememberSymbol(item.symbol)}
                                title={`${item.symbol} · ${item.name}`}
                                className="flex items-center gap-1"
                              >
                                <span className="num font-bold text-ink hover:text-accentStrong">
                                  {item.symbol}
                                </span>
                                <span className="hidden max-w-[68px] truncate text-nano text-muted 2xl:inline">
                                  {item.name}
                                </span>
                              </Link>
                            </td>
                            <td className="px-1.5 py-2 text-center">
                              <Pill tone={scoreBadgeTone(item.scores?.composite)}>
                                <span className="num font-semibold">
                                  {item.scores?.composite !== undefined ? Math.round(item.scores.composite) : "—"}
                                </span>
                              </Pill>
                            </td>
                            <td className="num whitespace-nowrap px-1.5 py-2 text-right font-semibold text-ink">
                              {p !== null ? fmtMoney(p, 2, itemCcy) : "不可用"}
                            </td>
                            <td className="whitespace-nowrap px-1.5 py-2 text-right">
                              {p !== null ? <DeltaText value={item.change_percent} /> : "—"}
                            </td>
                            <td className="px-1.5 py-2 text-right">
                              <Pill tone={lv.tone} title={lv.text}>
                                {shortLv}
                              </Pill>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </MotionPanel>
          </Card>
        </div>

        {/* Right 3 cols: Risk Monitor + Market Thermometer + Real US Sector ETF Heatmap */}
        <div className="flex flex-col gap-3.5 xl:col-span-3">
          {/* Risk Monitoring Card */}
          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-1">
                  <span>风险监控</span>
                  <InfoTip text="风险指数越高代表波动、回撤或事件风险越大（≥70 属高风险警戒）；L1 风险标的需优先复核防守止损。" />
                </span>
              }
              aside={<Pill tone={riskBadge.tone}>{riskBadge.text}</Pill>}
            />
            <div className="px-4 pb-3.5">
              <div className="flex items-center gap-2.5">
                <RiskGauge
                  riskScore={
                    aggregateScores?.risk ??
                    (vixLevel !== null ? Math.min(95, Math.max(15, Math.round(vixLevel * 2.4))) : null)
                  }
                  label={aggregateScores?.risk != null ? "风险指数" : "VIX 折算风险"}
                  size={98}
                />
                <div className="min-w-0 flex-1 space-y-1.5 text-micro">
                  <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                    <span className="flex items-center gap-1.5 text-muted">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden />
                      市场 VIX
                    </span>
                    <span
                      className={clsx(
                        "num font-semibold",
                        marketRegime?.vix_regime?.hard_brake || (vixLevel !== null && vixLevel >= 25)
                          ? "text-negative"
                          : marketRegime?.vix_regime?.bottom_window_active
                            ? "text-positive"
                            : "text-ink",
                      )}
                    >
                      {vixLevel !== null
                        ? fmtNumber(vixLevel, 2)
                        : marketRegime?.vix_regime?.vix_spot != null
                          ? fmtNumber(marketRegime.vix_regime.vix_spot, 2)
                          : "—"}
                      {marketRegime?.vix_regime?.vix_term_ratio != null
                        ? ` · ${marketRegime.vix_regime.vix_term_ratio.toFixed(2)}`
                        : ""}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                    <span className="flex items-center gap-1.5 text-muted">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-negative" aria-hidden />
                      L1 风险
                    </span>
                    <span
                      className={clsx(
                        "num font-semibold",
                        !canAccessPrivate || signals.state !== "ready"
                          ? "text-muted"
                          : l1Items.length > 0
                            ? "text-negative"
                            : "text-positive",
                      )}
                    >
                      {!viewerReady
                        ? "检测中"
                        : !canAccessPrivate
                          ? "需授权"
                          : signals.state === "loading"
                            ? "加载中"
                            : signals.state === "error"
                              ? "暂不可确认"
                              : `${l1Items.length} 项`}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                    <span className="flex items-center gap-1.5 text-muted">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-caution" aria-hidden />
                      半仓/熔断
                    </span>
                    <span className="num font-semibold text-ink">
                      -{policy?.halve_drawdown_pct ?? 5}%/-{policy?.max_total_drawdown_pct ?? 10}%
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                    <span className="flex items-center gap-1.5 text-muted">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accentCyan" aria-hidden />
                      前3集中度
                    </span>
                    <span className="num font-semibold text-ink">
                      {top3ConcentrationPct !== null ? `${top3ConcentrationPct.toFixed(1)}%` : isVisitor ? "需授权" : "—"}
                    </span>
                  </div>
                </div>
              </div>

              {/* VIX Term-Structure & Cross-Market Liquidity Telemetry Row */}
              {marketRegime && (marketRegime.vix_regime?.available || marketRegime.cross_market_liquidity?.available) ? (
                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-line/60 pt-2 text-nano">
                  {marketRegime.vix_regime?.available ? (
                    <span className="inline-flex items-center gap-1">
                      <Pill
                        tone={
                          marketRegime.vix_regime.tone === "negative"
                            ? "negative"
                            : marketRegime.vix_regime.tone === "positive"
                              ? "positive"
                              : marketRegime.vix_regime.tone === "caution"
                                ? "caution"
                                : "neutral"
                        }
                      >
                        {marketRegime.vix_regime.badge_zh}
                      </Pill>
                      <InfoTip text={marketRegime.vix_regime.summary_zh} />
                    </span>
                  ) : null}
                  {marketRegime.cross_market_liquidity?.available ? (
                    <span className="inline-flex items-center gap-1">
                      <Pill
                        tone={
                          marketRegime.cross_market_liquidity.stress_level === "danger"
                            ? "negative"
                            : marketRegime.cross_market_liquidity.stress_level === "warn"
                              ? "caution"
                              : "positive"
                        }
                      >
                        {marketRegime.cross_market_liquidity.badge_zh}
                      </Pill>
                      <InfoTip
                        text={`${marketRegime.cross_market_liquidity.summary_zh}（HYG/IEF 5日 ${marketRegime.cross_market_liquidity.hyg_ief_5d_pct != null ? `${marketRegime.cross_market_liquidity.hyg_ief_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.hyg_ief_5d_pct}%` : "—"} · DXY 5日 ${marketRegime.cross_market_liquidity.dxy_5d_pct != null ? `${marketRegime.cross_market_liquidity.dxy_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.dxy_5d_pct}%` : "—"} · USD/JPY 5日 ${marketRegime.cross_market_liquidity.usdjpy_5d_pct != null ? `${marketRegime.cross_market_liquidity.usdjpy_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.usdjpy_5d_pct}%` : "—"}）`}
                      />
                    </span>
                  ) : null}
                </div>
              ) : null}

              {/* Conditional Macro Blackout / Defensive Flight Alert */}
              {marketRegime?.macro_calendar?.blackout_active ||
              marketRegime?.macro_calendar?.upcoming_warning ? (
                <div
                  className={clsx(
                    "mt-2 rounded-subcard border px-2.5 py-1.5 text-nano font-medium",
                    marketRegime.macro_calendar.blackout_active
                      ? "border-negative/30 bg-negativeSoft/85 text-negative"
                      : "border-caution/30 bg-cautionSoft/85 text-caution",
                  )}
                >
                  {marketRegime.macro_calendar.banner_zh}
                </div>
              ) : marketRegime?.defensive_flight?.is_alert ? (
                <div className="mt-2 rounded-subcard border border-negative/25 bg-negativeSoft/85 px-2.5 py-1.5 text-nano font-medium text-negative">
                  {marketRegime.defensive_flight.summary_zh}
                </div>
              ) : null}

              {l1Items.length > 0 ? (
                <div className="mt-2.5 flex items-center justify-between rounded-subcard border border-negative/25 bg-negativeSoft/85 px-2.5 py-1.5 text-micro text-negative">
                  <span className="truncate font-medium">
                    优先核查：{l1Items.map((x) => x.symbol).slice(0, 3).join("、")}
                  </span>
                  <Link href="/signals?tab=risk" className="shrink-0 font-semibold underline">
                    查看
                  </Link>
                </div>
              ) : null}
            </div>
          </Card>

          {/* 24H Index-Futures Lead Sentinel (NQ=F / ES=F) & 4D Pure-Equity Thermometer */}
          <MarketThermometerCard refreshSignal={refreshTick} />

          {/* Real Equal-Weight US Sector ETF Heatmap */}
          <SectorHeatmapCard refreshSignal={refreshTick} />
        </div>
      </div>

      {/* ================================================================ ROW 2.2: Compact Autonomous Shadow Cockpit Summary */}
      <ShadowAutopilotCockpit mode="compact" />

      {/* ================================================================ ROW 2.5: Multi-Horizon Theme Rotation & Breadth */}
      <ThemeRotationCard compact />

      {/* ================================================================ ROW 3: Actionable Signals/Movers (4) | Live News & Research (4) | AI Daily Highlights (4) */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 md:items-start xl:grid-cols-12 xl:items-start">
        {/* Col 1-4: Deduplicated Actionable Signals + Movers + Earnings Radar */}
        <Card className="flex flex-col xl:col-span-4">
          <CardHeader
            title="信号计划与异动雷达"
            aside={
              <Link
                href="/signals"
                className="group inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
              >
                信号中心 <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
              </Link>
            }
          />
          <div className="flex flex-col justify-between gap-3 px-4 pb-4">
            {/* Priority: risk exits or trade plans with manual review button */}
            {isVisitor ? (
              <div className="rounded-subcard border border-line bg-panelAlt/70 px-3 py-2.5 text-micro text-muted">
                个人持仓风控止损与待复核交易计划需管理员登录查看；下方展示公开核心池显著异动与近期财报窗口。
              </div>
            ) : signals.state === "loading" ? (
              <LoadingBlock label="正在核对风险提醒与交易计划…" rows={2} />
            ) : signals.state === "error" ? (
              <div className="rounded-subcard border border-caution/30 bg-cautionSoft/65 px-3 py-2.5 text-micro text-caution">
                信号服务暂不可确认（{signals.error}），未将未知状态记为 0。
              </div>
            ) : l1Items.length > 0 || l2Items.length > 0 ? (
              <ul className="space-y-2">
                {l1Items.slice(0, 2).map((item) => (
                  <li
                    key={`l1-${item.symbol}`}
                    className="flex items-center justify-between gap-2 rounded-subcard border border-negative/20 bg-negativeSoft/65 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num text-label font-bold text-ink hover:text-negative"
                        >
                          {item.symbol}
                        </Link>
                        <Pill tone="negative">优先风控退出</Pill>
                      </div>
                      <p className="mt-0.5 truncate text-nano text-inkSoft">
                        {item.decision.title || "高风险或止损条件触发"}
                      </p>
                    </div>
                    <Button size="sm" variant="secondary" href={`/stock/${encodeURIComponent(item.symbol)}`}>
                      复核
                    </Button>
                  </li>
                ))}
                {l2Items.slice(0, 3).map((item) => (
                  <li
                    key={`l2-${item.symbol}`}
                    className="glass-subcard flex items-center justify-between gap-2 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num text-label font-bold text-ink hover:text-accentStrong"
                        >
                          {item.symbol}
                        </Link>
                        <Pill tone="caution">待复核计划</Pill>
                      </div>
                      <p className="mt-0.5 truncate text-nano text-muted">
                        价值 {item.scores?.investment ?? "—"} · 时机 {item.scores?.timing ?? "—"} · 风险{" "}
                        {item.scores?.risk ?? "—"}
                      </p>
                    </div>
                    {item.trade_plan ? (
                      <Button size="sm" variant="primary" onClick={() => setActivePlan(item)}>
                        查看计划
                      </Button>
                    ) : (
                      <Button size="sm" variant="secondary" href={`/stock/${encodeURIComponent(item.symbol)}`}>
                        深挖
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="rounded-subcard border border-line bg-panelAlt/70 px-3 py-2.5 text-micro text-muted">
                当前无紧急风控退出或待复核交易计划，保持纪律等待高置信度共振信号。
              </div>
            )}

            {/* Watchlist Intraday Movers & Upcoming Earnings */}
            <div className="space-y-2 border-t border-line pt-2.5">
              <div className="flex items-center gap-1.5 text-micro font-semibold text-inkSoft">
                <Flame className="h-3.5 w-3.5 text-caution" aria-hidden />
                <span>{isVisitor ? "核心池显著异动（日涨跌 ≥ 3%）" : "自选显著异动（日涨跌 ≥ 3%）"}</span>
              </div>
              {pulse.state === "ready" && pulse.data.movers.length > 0 ? (
                <ul className="space-y-1">
                  {pulse.data.movers.slice(0, 4).map((m) => (
                    <li
                      key={m.symbol}
                      className="flex items-center justify-between gap-2 rounded-[10px] bg-panelAlt/75 px-2.5 py-1.5 text-micro"
                    >
                      <Link
                        href={`/stock/${encodeURIComponent(m.symbol)}`}
                        className="num font-semibold text-ink hover:text-accentStrong"
                      >
                        {m.symbol}
                      </Link>
                      <span className="truncate text-nano text-muted">{m.reason}</span>
                      <DeltaText value={m.change_percent} />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-nano text-muted">当前观察池暂无 ≥ 3% 显著异动。</p>
              )}

              {pulse.state === "ready" && pulse.data.earnings_radar.upcoming.length > 0 ? (
                <div className="pt-1">
                  <div className="mb-1 flex items-center gap-1 text-nano font-semibold text-muted">
                    <CalendarClock className="h-3 w-3 text-accent" aria-hidden />
                    近期财报窗口
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {pulse.data.earnings_radar.upcoming.slice(0, 4).map((e) => (
                      <Link
                        key={e.symbol}
                        href={`/predictions?view=report&symbol=${encodeURIComponent(e.symbol)}`}
                        className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid/85 px-2 py-0.5 text-nano font-medium text-ink hover:border-accent/40"
                      >
                        <span className="num font-semibold">{e.symbol}</span>
                        <span className="text-caution">
                          {e.next_earnings_days === 0 ? "今日" : `${e.next_earnings_days}天`}
                        </span>
                      </Link>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </Card>

        {/* Col 5-8: Live Market News & Event Impact Analysis */}
        <div className="xl:col-span-4">
          <NewsFeedPanel refreshSignal={refreshTick} compact />
        </div>

        {/* Col 9-12: AI Daily Highlights with Subtle Glacier Watermark */}
        <Card className="relative flex flex-col justify-between overflow-hidden md:col-span-2 xl:col-span-4">
          <GlacierCardWatermark />

          <div className="relative z-10">
            <CardHeader
              icon={<Sparkles className="h-4 w-4 text-accent" aria-hidden />}
              title="今日决策要点"
              aside={
                <Link
                  href="/predictions?view=report"
                  className="group inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
                >
                  深度研报 <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
                </Link>
              }
            />

            <ul className="space-y-3 px-4 pb-3">
              {dailyTakeaways.map((row) => (
                <li key={row.key} className="flex items-start gap-2.5 text-body leading-relaxed text-inkSoft">
                  <span
                    className="mt-2 h-2 w-2 shrink-0 rounded-full bg-gradient-to-br from-[#45B9F5] to-[#2474E9] shadow-[0_0_0_3px_rgba(36,134,236,0.14)]"
                    aria-hidden
                  />
                  <p className="min-w-0">
                    <strong className="font-semibold text-ink">{row.key}：</strong>
                    {row.text}
                  </p>
                </li>
              ))}
            </ul>
          </div>

          {/* Honest Brief Source Footer + Scoped Quick Generate (P1-05) */}
          <div className="relative z-10 mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/70 px-4 py-2.5 text-micro">
            <div className="flex items-center gap-1.5 text-muted">
              <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
              {canAccessPrivate && brief.state === "ready" && brief.data.date ? (
                <span>
                  站内晨报基线 <span className="num font-medium text-inkSoft">{brief.data.date}</span>
                </span>
              ) : (
                <span>实时规则化汇总（非主观预测）</span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {canAccessPrivate ? (
                <Button
                  size="sm"
                  variant="ghost"
                  loading={generatingBrief}
                  onClick={() => void loadBrief(true)}
                  title="仅在站内重新生成今日晨报快照，不会向外部邮箱发送邮件"
                  className="h-7 px-2 text-micro text-accentStrong"
                >
                  刷新站内晨报
                </Button>
              ) : (
                <Link
                  href="/login?next=%2F"
                  className="inline-flex items-center gap-1 text-nano font-medium text-muted hover:text-accentStrong"
                >
                  <Lock className="h-3 w-3" aria-hidden />
                  登录后生成晨报
                </Link>
              )}
              <Link
                href="/signals?tab=brief"
                className="group inline-flex items-center gap-0.5 text-micro font-medium text-inkSoft hover:text-accentStrong"
              >
                晨报中心 <ArrowRight className="qp-icon-nudge-r h-3 w-3" aria-hidden />
              </Link>
            </div>
          </div>
        </Card>
      </div>

      {/* Compact Glacier Glass Data Trust & Quality Provenance Strip */}
      <TrustPanel
        watchItems={allWatchItems}
        pulseCards={
          pulse.state === "ready"
            ? [
                ...pulse.data.markets.us,
                ...pulse.data.markets.hk,
                ...pulse.data.markets.cn,
                ...(pulse.data.crypto_pulse || []),
                ...pulse.data.markets.macro,
              ]
            : []
        }
      />

      {/* Trade Plan Confirmation Modal (kept mounted so exit transition plays smoothly) */}
      <TradePlanModal
        plan={activePlan?.trade_plan ?? null}
        open={Boolean(activePlan?.trade_plan)}
        onClose={() => setActivePlan(null)}
        onExecuted={() => {
          setActivePlan(null);
          void loadPortfolio();
          void loadSignals();
          void loadPrivateTradingMeta();
        }}
      />

      <ConfirmDialog
        open={Boolean(groupToDelete)}
        tone="danger"
        title="确认删除该自选分组？"
        description={
          groupToDelete
            ? `将删除自定义分组「${groupToDelete.name}」（包含 ${groupToDelete.count} 只标的）。全部自选池中的标的记录不受影响。`
            : ""
        }
        confirmLabel="确认删除分组"
        loading={deletingGroupBusy}
        onConfirm={confirmDeleteGroup}
        onCancel={() => setGroupToDelete(null)}
      />
    </div>
  );
}

