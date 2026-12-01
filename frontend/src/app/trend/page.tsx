"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { Time } from "lightweight-charts";
import clsx from "clsx";
import {
  Activity,
  BarChart3,
  BellRing,
  BookOpenText,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  History,
  Layers,
  Link2,
  Lock,
  Pause,
  Play,
  Radar,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  SkipBack,
  SkipForward,
  Sparkles,
  Star,
  Target,
  TrendingUp,
  X,
} from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchBrokerAccounts,
  fetchEngineFormalSignals,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchTrendAlerts,
  fetchTrendAnalysis,
  fetchWatchlistTrendSummary,
  markTrendAlertsRead,
  previewEngineIndicator,
  removeWatchlistItem,
  scanWatchlistTrends,
  submitOrderIntent,
  type BrokerAccountItem,
  type ChanlunPreset,
  type ChanlunSignal,
  type ChanlunSignalEventStudy,
  type ReplayOutcome,
  type TimeframeStage,
  type TrendAlertItem,
  type TrendAlertsResponse,
  type TrendAnalysisResponse,
  type WatchlistTrendRadarItem,
  type WatchlistTrendSummary,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  fmtRiskReward,
  getLastSymbol,
  inferCurrencyFromSymbol,
  isValidNavigableSymbol,
  labelOrderStatus,
  labelTrendChange,
  normalizeSymbolInput,
  relativeTimeZh,
} from "@/lib/format";
import { guardSymbolIdentity, queryKeys } from "@/lib/queryClient";
import { evaluateReplayOrderLock } from "@/lib/syncConflict";
import { useViewer } from "@/lib/viewer";
import { ChanlunChart, type ChanlunLayerToggles } from "@/components/ChanlunChart";
import { ChanlunPendingCard } from "@/components/ChanlunPendingCard";
import { DirectionScorecardPanel } from "@/components/DirectionScorecardPanel";
import { rememberSymbol } from "@/components/Navbar";
import { PineExportAction } from "@/components/PineExportModal";
import { SymbolTabStrip } from "@/components/SymbolTabStrip";
import {
  AnimatedNumber,
  Collapsible,
  ConfirmDialog,
  IconSwap,
  InfoTip,
  MotionPanel,
  useToast,
} from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  QualityBadge,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";

type LeftTab = "radar" | "alerts";

const INTERVAL_OPTIONS = [
  { id: "1wk", label: "周线", period: "5y" },
  { id: "1d", label: "日线", period: "1y" },
  { id: "4h", label: "4小时", period: "180d" },
  { id: "60m", label: "60分钟", period: "60d" },
  { id: "1mo", label: "月线", period: "10y" },
] as const;

const PRESET_OPTIONS: { id: ChanlunPreset; label: string; hint: string }[] = [
  { id: "practical", label: "实用新笔", hint: "至少 4 根合并 K 线成笔，兼顾灵敏与稳健（默认）" },
  { id: "strict", label: "严格五K", hint: "经典严格 5 合并 K 两阶段成笔 + 孤立分型跳过与去噪过滤" },
  { id: "loose", label: "敏锐短线", hint: "3 合并 K 快速成笔，适合宽基 ETF 或 60 分钟日内结构" },
];

const LAYER_META: { key: keyof ChanlunLayerToggles; label: string; hint: string }[] = [
  { key: "fractals", label: "分型", hint: "包含处理后的顶底分型（顶▼/底▲）" },
  { key: "strokes", label: "笔(实/虚)", hint: "实线为已确认笔，虚线为未完成当下生长笔" },
  { key: "zhongshu", label: "中枢框", hint: "连续三笔重叠区间 [ZD, ZG] 矩形框与中枢级别演进" },
  { key: "signals", label: "买卖点", hint: "MACD 面积背驰与中枢离开回抽确认的 1/2/3 类买卖点及质量星标" },
  { key: "pending", label: "预判线", hint: "在主图右侧绘制下一次 1/2/3 类买卖点临界触发参考线" },
  { key: "planZones", label: "入场/风控带", hint: "当前结构计划给出的入场阴影带、止损线与 T1/T2 止盈线" },
  { key: "segments", label: "特征线段", hint: "高一级别特征序列线段（虚点靛蓝线，默认可按需开启）" },
];

function stanceTone(stance?: string | null): PillTone {
  if (stance === "BULLISH") return "positive";
  if (stance === "BEARISH") return "negative";
  if (stance === "NEUTRAL") return "caution";
  return "neutral";
}

function stanceShort(stance?: string | null): string {
  if (stance === "BULLISH") return "偏多";
  if (stance === "BEARISH") return "偏空";
  if (stance === "NEUTRAL") return "震荡";
  return "未知";
}

function planActionTone(action?: string | null): PillTone {
  if (action === "LONG_SETUP") return "positive";
  if (action === "SHORT_SETUP") return "negative";
  if (action === "WAIT_TRIGGER" || action === "WAIT_PULLBACK") return "accent";
  if (action === "AVOID_OR_REDUCE") return "negative";
  if (action === "OBSERVE_RANGE") return "caution";
  return "neutral";
}

function outcomeMeta(outcome: ReplayOutcome): { label: string; tone: PillTone } {
  switch (outcome.status) {
    case "HIT_TARGET_2":
      return { label: "验证达标 · 触及第二止盈 T2", tone: "positive" };
    case "HIT_TARGET_1":
      return { label: "验证达标 · 先触及第一止盈 T1", tone: "positive" };
    case "HIT_STOP_LOSS":
      return { label: "触发风控 · 先触及止损防守位", tone: "negative" };
    case "ENTRY_NOT_TRIGGERED":
      return { label: "挂单未触发 · 未进入入场区间", tone: "caution" };
    case "OPEN_AT_END":
      return { label: "已入场 · 演进中未触止损/止盈", tone: "accent" };
    case "NO_ACTIVE_TRADE_PLAN":
      return { label: "当时计划观望 · 未建议开仓", tone: "neutral" };
    default:
      return { label: "已至最新 K 线", tone: "neutral" };
  }
}

function severityTone(sev?: string | null): PillTone {
  if (sev === "HIGH") return "negative";
  if (sev === "MEDIUM") return "caution";
  return "accent";
}

function TrendWorkbenchInner() {
  const router = useRouter();
  const { toast } = useToast();
  const {
    canAccessPrivate,
    canMutateLocalResearch,
    canExecuteLive,
    runtimeMode,
    ready: viewerReady,
  } = useViewer();
  const searchParams = useSearchParams();
  const rawQuerySym = searchParams.get("symbol")?.trim() || "";

  const [symbol, setSymbol] = useState<string>(() =>
    rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "NVDA",
  );
  const [searchInput, setSearchInput] = useState<string>(() =>
    rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "NVDA",
  );
  const [searchErr, setSearchErr] = useState<string | null>(null);

  const [interval, setIntervalState] = useState<string>("1d");
  const [linkedMtf, setLinkedMtf] = useState<boolean>(false);
  const [linkedCrosshairTime, setLinkedCrosshairTime] = useState<Time | null>(null);
  const [preset, setPreset] = useState<ChanlunPreset>("practical");
  const [maFilter, setMaFilter] = useState<boolean>(false);
  const [allowShort, setAllowShort] = useState<boolean>(false);

  // Replay controls (null = live latest bar)
  const [cutoffIndex, setCutoffIndex] = useState<number | null>(null);
  const [sliderDraft, setSliderDraft] = useState<number | null>(null);
  const [playing, setPlaying] = useState<boolean>(false);
  const [revealOutcome, setRevealOutcome] = useState<boolean>(false);

  // P2-03: Primary Chanlun view defaults to crisp core layers (strokes + Zhongshu + signals + planZones); fractals/pending/segments toggleable
  const [layers, setLayers] = useState<ChanlunLayerToggles>({
    fractals: false,
    strokes: true,
    segments: false,
    zhongshu: true,
    signals: true,
    pending: false,
    planZones: true,
  });

  // Main analysis state
  const [analysis, setAnalysis] = useState<TrendAnalysisResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Left monitor column state
  const [leftTab, setLeftTab] = useState<LeftTab>("radar");
  const [radar, setRadar] = useState<WatchlistTrendSummary | null>(null);
  const [radarLoading, setRadarLoading] = useState<boolean>(false);
  const [radarErr, setRadarErr] = useState<string | null>(null);
  const [scanning, setScanning] = useState<boolean>(false);

  const [alertsData, setAlertsData] = useState<TrendAlertsResponse | null>(null);
  const [alertsLoading, setAlertsLoading] = useState<boolean>(false);
  const [watchPending, setWatchPending] = useState<boolean>(false);

  // Quick-send Structural Plan -> Trading Hub RiskGuard Queue
  const [brokerAccounts, setBrokerAccounts] = useState<BrokerAccountItem[]>([]);
  const [sendPanelOpen, setSendPanelOpen] = useState<boolean>(false);
  const [sendAccountId, setSendAccountId] = useState<string>("");
  const [sendQty, setSendQty] = useState<string>("10");
  const [sendingIntent, setSendingIntent] = useState<boolean>(false);
  const [liveConfirmOpen, setLiveConfirmOpen] = useState<boolean>(false);
  const [sendFeedback, setSendFeedback] = useState<{
    tone: "success" | "warn" | "danger" | "info";
    text: string;
  } | null>(null);

  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // P0-05 / F07: Strict symbol identity guard so delayed NVDA payload can NEVER overwrite TSLA/BTC-USDT
  const matchedAnalysis = useMemo(
    () => guardSymbolIdentity(symbol, analysis),
    [analysis, symbol],
  );
  const isReplayActive = Boolean(matchedAnalysis?.replay.is_replay && cutoffIndex !== null);

  // Linked 1d / 4h / 1h companion timeframe query via TanStack Query + AbortSignal
  const companionSpec = useMemo(() => {
    if (interval === "1d") return { id: "4h", label: "4小时", period: "180d" };
    if (interval === "4h" || interval === "240m") return { id: "60m", label: "60分钟", period: "60d" };
    return { id: "1d", label: "日线", period: "1y" };
  }, [interval]);

  const linkedMtfQuery = useQuery({
    queryKey: queryKeys.trend({
      symbol,
      interval: companionSpec.id,
      period: companionSpec.period,
      preset,
      allowShort,
      maFilter,
      scope: runtimeMode,
    }),
    queryFn: ({ signal }) =>
      fetchTrendAnalysis(symbol, {
        interval: companionSpec.id,
        period: companionSpec.period,
        allow_short: allowShort,
        preset,
        ma_filter: maFilter,
        signal,
      }),
    enabled: linkedMtf && Boolean(symbol),
  });
  const matchedLinkedAnalysis = useMemo(
    () => guardSymbolIdentity(symbol, linkedMtfQuery.data || null),
    [symbol, linkedMtfQuery.data],
  );

  // Resolve URL ?symbol= or fallback to last visited symbol cleanly on mount
  useEffect(() => {
    const resolved = rawQuerySym ? normalizeSymbolInput(rawQuerySym) : getLastSymbol("NVDA");
    if (resolved && resolved !== symbol) {
      setAnalysis(null);
      setLoading(true);
      setSymbol(resolved);
      setSearchInput(resolved);
      setCutoffIndex(null);
      setSliderDraft(null);
      setPlaying(false);
      setRevealOutcome(false);
      setSendPanelOpen(false);
      setSendFeedback(null);
      setLiveConfirmOpen(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rawQuerySym]);

  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setBrokerAccounts([]);
      return;
    }
    fetchBrokerAccounts()
      .then((res) => {
        const list = res.accounts || [];
        setBrokerAccounts(list);
        const firstTradable = list.find((a) => a.access_mode !== "READ_ONLY");
        if (firstTradable) {
          setSendAccountId((prev) => prev || String(firstTradable.id));
        } else if (list.length) {
          setSendAccountId((prev) => prev || String(list[0].id));
        }
      })
      .catch(() => {
        /* ignore offline */
      });
  }, [viewerReady, canAccessPrivate]);

  const selectedSendAccount = useMemo(
    () => brokerAccounts.find((a) => String(a.id) === sendAccountId) || null,
    [brokerAccounts, sendAccountId],
  );
  const hasTradableAccount = useMemo(
    () => brokerAccounts.some((a) => a.access_mode !== "READ_ONLY"),
    [brokerAccounts],
  );

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/trend?symbol=${encodeURIComponent(symbol)}`)}`;

  const handleOpenSendPlan = () => {
    if (isReplayActive || cutoffIndex !== null) {
      toast({
        tone: "warn",
        title: "历史回放态已锁定下单",
        description: "请先退出历史回放返回最新实时 K 线，再提交交易风控队列。",
      });
      return;
    }
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    if (!matchedAnalysis || loading) return;
    setSendFeedback(null);
    const isCrypto = matchedAnalysis.market === "crypto";
    const isAShare = /\.(SH|SS|SZ|BJ)$/i.test(matchedAnalysis.canonical_symbol);
    const entryMid = matchedAnalysis.plan.entry_zone
      ? (matchedAnalysis.plan.entry_zone[0] + matchedAnalysis.plan.entry_zone[1]) / 2
      : matchedAnalysis.replay.cutoff_close;
    if (isCrypto) {
      const approx = entryMid > 0 ? Math.max(0.001, Number((5000 / entryMid).toFixed(4))) : 0.05;
      setSendQty(String(approx));
    } else {
      const sl = matchedAnalysis.plan.stop_loss;
      const riskPerShare = sl && Math.abs(entryMid - sl) > 0 ? Math.abs(entryMid - sl) : entryMid * 0.05;
      let suggested = Math.max(1, Math.min(500, Math.floor(1000 / Math.max(riskPerShare, 0.01))));
      if (isAShare) {
        suggested = Math.max(100, Math.round(suggested / 100) * 100);
      }
      setSendQty(String(suggested));
    }
    setSendPanelOpen((o) => !o);
  };

  const executeSendPlanToRiskQueue = async () => {
    if (!matchedAnalysis || loading) return;
    const replayLock = evaluateReplayOrderLock({
      isReplayActive,
      cutoffIndex,
      canExecuteLive,
      runtimeMode,
      accountEnvironment: selectedSendAccount?.environment,
    });
    if (replayLock.locked || isReplayActive || cutoffIndex !== null) {
      toast({
        tone: "warn",
        title: "回放/本地模式已锁定下单",
        description: replayLock.reason || "历史回放态严禁提交委托。",
      });
      return;
    }
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    if (selectedSendAccount?.access_mode === "READ_ONLY") {
      toast({ tone: "warn", title: "该账户为只读模式", description: "请切换为可交易账户后再提交风控校验。" });
      return;
    }
    setSendingIntent(true);
    setSendFeedback(null);
    setLiveConfirmOpen(false);
    const side = matchedAnalysis.plan.direction === "SHORT" ? "SELL" : "BUY";
    const limitPx = matchedAnalysis.plan.entry_zone
      ? Number(((matchedAnalysis.plan.entry_zone[0] + matchedAnalysis.plan.entry_zone[1]) / 2).toFixed(4))
      : matchedAnalysis.replay.cutoff_close;
    try {
      if (isReplayActive || cutoffIndex !== null) return;
      const res = await submitOrderIntent({
        account_id: sendAccountId ? Number(sendAccountId) : undefined,
        symbol: matchedAnalysis.canonical_symbol,
        side,
        order_type: "LIMIT",
        quantity: Number(sendQty),
        limit_price: limitPx,
        reference_price: matchedAnalysis.replay.cutoff_close,
        stop_loss_price: matchedAnalysis.plan.stop_loss,
        take_profit_price: matchedAnalysis.plan.target_1,
        currency: inferCurrencyFromSymbol(matchedAnalysis.canonical_symbol, matchedAnalysis.currency),
        source: "TREND_PLAN",
        strategy_id: `chanlun_${matchedAnalysis.effective_interval}`,
        note: `${matchedAnalysis.resonance.verdict_label} · ${matchedAnalysis.plan.action_label}`,
      });
      const st = res.order.status;
      if (st === "RISK_REJECTED") {
        const txt = `硬风控已拦截：${res.risk_evaluation?.summary || res.order.reject_reason}`;
        setSendFeedback({ tone: "danger", text: txt });
        toast({ tone: "danger", title: "硬风控已拦截", description: res.risk_evaluation?.summary || res.order.reject_reason || undefined });
      } else if (st === "PENDING_CONFIRM") {
        setSendFeedback({
          tone: "warn",
          text: "已通过硬风控初审，已进入「自动交易 → 待人工确认队列」。",
        });
        toast({
          tone: "warn",
          title: "已送入待人工确认队列",
          description: `${matchedAnalysis.canonical_symbol} 需人工复核后才会报单。`,
          action: { label: "前往复核 →", href: "/trading?tab=orders" },
        });
      } else if (st === "FILLED" || st === "SUBMITTED") {
        setSendFeedback({
          tone: "success",
          text: `硬风控通过并已路由（状态：${labelOrderStatus(st)}，委托号：${res.order.broker_order_id || res.order.client_order_id}）。`,
        });
        toast({
          tone: "success",
          title: `结构计划已提交（${labelOrderStatus(st)}）`,
          action: { label: "查看委托记录 →", href: "/trading?tab=orders" },
        });
      } else {
        setSendFeedback({
          tone: "danger",
          text: `执行状态 ${labelOrderStatus(st)}：${res.order.reject_reason || "请前往自动交易查看审计详情。"}`,
        });
      }
    } catch (err) {
      const msg = (err as ApiError).message || "送入交易队列失败";
      setSendFeedback({ tone: "danger", text: msg });
      toast({ tone: "danger", title: "提交失败", description: msg });
    } finally {
      setSendingIntent(false);
    }
  };

  const handleSendFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!matchedAnalysis || loading) return;
    if (selectedSendAccount?.access_mode === "READ_ONLY") {
      toast({ tone: "warn", title: "所选账户为只读状态，不能下单" });
      return;
    }
    if (selectedSendAccount?.environment === "LIVE") {
      setLiveConfirmOpen(true);
      return;
    }
    executeSendPlanToRiskQueue();
  };

  const activePeriod = useMemo(
    () => INTERVAL_OPTIONS.find((o) => o.id === interval)?.period || "1y",
    [interval],
  );

  const loadAnalysis = useCallback(
    async (opts?: { forceRefresh?: boolean; silent?: boolean }) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const seq = ++reqSeqRef.current;
      if (opts?.forceRefresh) {
        setRefreshing(true);
      } else if (!opts?.silent) {
        setLoading(true);
      }
      setError(null);
      try {
        const res = await fetchTrendAnalysis(symbol, {
          interval,
          period: activePeriod,
          cutoff_index: cutoffIndex,
          allow_short: allowShort,
          reveal_outcome: cutoffIndex !== null && revealOutcome,
          preset,
          ma_filter: maFilter,
          refresh: Boolean(opts?.forceRefresh),
          signal: controller.signal,
        });
        if (controller.signal.aborted || seq !== reqSeqRef.current) return;
        setAnalysis(res);
        rememberSymbol(res.canonical_symbol);
        if (cutoffIndex !== null) {
          setSliderDraft(res.replay.cutoff_index);
        }
        if (opts?.forceRefresh) {
          toast({ tone: "success", title: `${res.canonical_symbol} 缠论结构已刷新` });
        }
      } catch (e) {
        if (controller.signal.aborted || seq !== reqSeqRef.current) return;
        setError((e as ApiError).message || "加载 K 线趋势结构失败");
      } finally {
        if (!controller.signal.aborted && seq === reqSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [symbol, interval, activePeriod, cutoffIndex, allowShort, revealOutcome, preset, maFilter, toast],
  );

  useEffect(() => {
    loadAnalysis({ silent: matchedAnalysis !== null });
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadAnalysis]);

  const loadRadarAndAlerts = useCallback(async (refreshRadar = false) => {
    if (!canAccessPrivate) {
      setRadar(null);
      setAlertsData(null);
      setRadarLoading(false);
      setAlertsLoading(false);
      return;
    }
    setRadarLoading(true);
    setRadarErr(null);
    setAlertsLoading(true);
    try {
      const [sumRes, alRes] = await Promise.all([
        fetchWatchlistTrendSummary(refreshRadar),
        fetchTrendAlerts(false, 40),
      ]);
      setRadar(sumRes);
      setAlertsData(alRes);
    } catch (e) {
      setRadarErr((e as ApiError).message || "读取自选趋势监测失败");
    } finally {
      setRadarLoading(false);
      setAlertsLoading(false);
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    if (viewerReady) loadRadarAndAlerts(false);
  }, [viewerReady, loadRadarAndAlerts]);

  // V5.4: Unified Engine Indicator V2 Overlay & Authoritative `signal_uid` Ledger Markers
  const [selectedIndicatorRef, setSelectedIndicatorRef] = useState<string>("");
  const [showLedgerSignals, setShowLedgerSignals] = useState<boolean>(true);

  const indicatorLibQuery = useQuery({
    queryKey: ["engine", "library", "indicator"],
    queryFn: () => fetchEngineLibrary("indicator"),
    staleTime: 300_000,
  });

  const customIndicatorsQuery = useQuery({
    queryKey: ["engine", "sources", "indicator_v2"],
    queryFn: () => fetchEngineSources("indicator_v2"),
    enabled: Boolean(viewerReady && canAccessPrivate),
    staleTime: 60_000,
  });

  const activeSymKey = matchedAnalysis?.canonical_symbol || "";
  const activeIvKey = matchedAnalysis?.effective_interval || interval;
  const activeCutoffKey = matchedAnalysis?.replay.cutoff_label || "LATEST";

  const indicatorOverlayQuery = useQuery({
    queryKey: [
      "engine",
      "kline-indicator-overlay",
      activeSymKey,
      activeIvKey,
      activeCutoffKey,
      selectedIndicatorRef,
    ],
    enabled: Boolean(
      selectedIndicatorRef &&
        matchedAnalysis &&
        matchedAnalysis.chanlun.bars.length >= 25,
    ),
    staleTime: 60_000,
    queryFn: async () => {
      if (!matchedAnalysis || !selectedIndicatorRef) return null;
      const chartBars = matchedAnalysis.chanlun.bars.map((b) => ({
        date: b.label,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
      }));
      if (selectedIndicatorRef.startsWith("src:")) {
        const srcId = Number(selectedIndicatorRef.slice(4));
        const found = (customIndicatorsQuery.data?.items || []).find((it) => it.id === srcId);
        if (!found) return null;
        return previewEngineIndicator({
          symbol: matchedAnalysis.canonical_symbol,
          interval: matchedAnalysis.effective_interval,
          source_code: found.source_code,
          params: found.params,
          bars: chartBars,
        });
      }
      const tplId = selectedIndicatorRef.replace(/^tpl:/, "");
      return previewEngineIndicator({
        symbol: matchedAnalysis.canonical_symbol,
        interval: matchedAnalysis.effective_interval,
        template_id: tplId,
        bars: chartBars,
      });
    },
  });

  const symbolLedgerSignalsQuery = useQuery({
    queryKey: [
      "engine",
      "kline-ledger-signals",
      activeSymKey,
      cutoffIndex !== null ? activeCutoffKey : "LIVE",
    ],
    enabled: Boolean(viewerReady && canAccessPrivate && showLedgerSignals && activeSymKey),
    staleTime: 30_000,
    queryFn: () =>
      fetchEngineFormalSignals({
        symbol: activeSymKey,
        before_or_on_date:
          cutoffIndex !== null && matchedAnalysis?.replay.cutoff_label
            ? matchedAnalysis.replay.cutoff_label.slice(0, 10)
            : undefined,
        limit: 60,
      }),
  });

  // Auto-play timer for Historical Replay
  const totalBars = matchedAnalysis?.replay.total_bars ?? 0;
  useEffect(() => {
    if (!playing || cutoffIndex === null || totalBars <= 10) return;
    if (cutoffIndex >= totalBars - 1) {
      setPlaying(false);
      return;
    }
    const id = window.setTimeout(() => {
      const next = Math.min(totalBars - 1, cutoffIndex + 1);
      setCutoffIndex(next);
      if (next >= totalBars - 1) setPlaying(false);
    }, 950);
    return () => window.clearTimeout(id);
  }, [playing, cutoffIndex, totalBars]);

  // Debounce slider drag commits so dragging feels fluid
  useEffect(() => {
    if (sliderDraft === null || cutoffIndex === null || sliderDraft === cutoffIndex) return;
    const timer = window.setTimeout(() => {
      setCutoffIndex(sliderDraft);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [sliderDraft, cutoffIndex]);

  const selectSymbol = useCallback(
    (nextSym: string) => {
      const check = isValidNavigableSymbol(nextSym);
      if (!check.valid) return;
      const clean = check.normalized;
      setPlaying(false);
      setCutoffIndex(null);
      setSliderDraft(null);
      setRevealOutcome(false);
      // P0-05 Safety: immediately clear stale symbol analysis & close Send-to-Queue panel
      setAnalysis((prev) => (prev?.canonical_symbol === clean ? prev : null));
      setLoading(true);
      setSendPanelOpen(false);
      setSendFeedback(null);
      setLiveConfirmOpen(false);
      setSymbol(clean);
      setSearchInput(clean);
      rememberSymbol(clean);
      router.replace(`/trend?symbol=${encodeURIComponent(clean)}`, { scroll: false });
    },
    [router],
  );

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const check = isValidNavigableSymbol(searchInput);
    if (!check.valid) {
      setSearchErr(check.reason || "请输入有效的股票或加密资产代码（如 NVDA / 0700.HK / 600519.SH / BTC-USDT）");
      return;
    }
    setSearchErr(null);
    selectSymbol(check.normalized);
  };

  const handleIntervalChange = (nextIv: string) => {
    setPlaying(false);
    setCutoffIndex(null);
    setSliderDraft(null);
    setRevealOutcome(false);
    setIntervalState(nextIv);
  };

  const toggleLayer = (key: keyof ChanlunLayerToggles) => {
    setLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const enterReplay = useCallback(
    (targetIdx?: number) => {
      if (!matchedAnalysis) return;
      const total = matchedAnalysis.replay.total_bars;
      if (total < 12) return;
      const bookmarks = matchedAnalysis.replay.signal_bookmarks;
      let initial = targetIdx;
      if (initial === undefined) {
        const candidate = [...bookmarks].reverse().find((b) => b.bar_idx <= total - 8 && b.bar_idx >= 10);
        initial = candidate ? candidate.bar_idx : Math.max(10, total - 30);
      }
      const clamped = Math.max(10, Math.min(initial, total - 2));
      setPlaying(false);
      setRevealOutcome(false);
      setSliderDraft(clamped);
      setCutoffIndex(clamped);
    },
    [matchedAnalysis],
  );

  const exitReplay = useCallback(() => {
    setPlaying(false);
    setRevealOutcome(false);
    setSliderDraft(null);
    setCutoffIndex(null);
  }, []);

  const stepReplay = useCallback(
    (delta: number) => {
      if (!matchedAnalysis) return;
      const total = matchedAnalysis.replay.total_bars;
      const base = cutoffIndex ?? total - 1;
      const next = Math.max(10, Math.min(base + delta, total - 1));
      setPlaying(false);
      setSliderDraft(next);
      setCutoffIndex(next);
    },
    [matchedAnalysis, cutoffIndex],
  );

  // Keyboard shortcuts during Historical Replay (ArrowLeft/Right, Space, Escape)
  const handleJumpToScorecardCutoff = useCallback(
    (cutoffUtc: string, tf: string) => {
      const normTf = tf === "1h" ? "60m" : tf === "240m" ? "4h" : tf;
      if (normTf && normTf !== interval) {
        setIntervalState(normTf);
      }
      if (!matchedAnalysis) return;
      const targetDate = cutoffUtc.slice(0, 10);
      const targetTs = Date.parse(cutoffUtc);
      const barsList = matchedAnalysis.chanlun.bars || [];
      let bestIdx = -1;
      for (let i = 0; i < barsList.length; i += 1) {
        const b = barsList[i];
        const bDate = String(b.label || "").slice(0, 10);
        if (bDate === targetDate) {
          bestIdx = i;
        } else if (typeof b.time === "number" && Number.isFinite(targetTs)) {
          if (b.time * 1000 <= targetTs) bestIdx = i;
        }
      }
      if (bestIdx >= 10) {
        enterReplay(bestIdx);
        toast({
          tone: "info",
          title: `已定位至记分卡历史截点 ${targetDate}`,
          description: "已自动进入零未来函数历史回放并锁定实盘下单。",
        });
      } else {
        enterReplay();
      }
    },
    [interval, matchedAnalysis, enterReplay, toast],
  );

  useEffect(() => {
    if (!isReplayActive) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepReplay(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        stepReplay(1);
      } else if (e.key === " ") {
        e.preventDefault();
        setPlaying((p) => !p);
      } else if (e.key === "Escape") {
        e.preventDefault();
        exitReplay();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isReplayActive, stepReplay, exitReplay]);

  const jumpBookmark = (dir: -1 | 1) => {
    if (!matchedAnalysis) return;
    const bookmarks = matchedAnalysis.replay.signal_bookmarks;
    if (!bookmarks.length) return;
    const cur = cutoffIndex ?? matchedAnalysis.replay.total_bars - 1;
    if (dir < 0) {
      const prev = [...bookmarks].reverse().find((b) => b.bar_idx < cur && b.bar_idx >= 10);
      if (prev) enterReplay(prev.bar_idx);
    } else {
      const next = bookmarks.find((b) => b.bar_idx > cur);
      if (next) {
        if (next.bar_idx >= matchedAnalysis.replay.total_bars - 1) {
          exitReplay();
        } else {
          enterReplay(next.bar_idx);
        }
      }
    }
  };

  const handleScanWatchlist = async () => {
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setScanning(true);
    try {
      const res = await scanWatchlistTrends(true);
      setRadar(res);
      const al = await fetchTrendAlerts(false, 40);
      setAlertsData(al);
      if (res.new_alerts_count > 0) {
        toast({
          tone: "warn",
          title: `发现 ${res.new_alerts_count} 条新结构变化提醒`,
          description: "已自动切换至「新变化」时间线。",
        });
        setLeftTab("alerts");
      } else {
        toast({
          tone: "info",
          title: "自选监测完成，暂无新结构变化",
          description: "仅在出现新买卖点或中枢突破时提醒。",
        });
      }
    } catch (e) {
      toast({ tone: "danger", title: "扫描自选失败", description: (e as ApiError).message });
    } finally {
      setScanning(false);
    }
  };

  const handleMarkAllRead = async () => {
    if (!canAccessPrivate) return;
    try {
      await markTrendAlertsRead({ all: true });
      const al = await fetchTrendAlerts(false, 40);
      setAlertsData(al);
      setRadar((prev) => (prev ? { ...prev, unread_alerts_count: 0 } : prev));
      toast({ tone: "success", title: "全部结构异动已标为已读" });
    } catch {
      /* ignore */
    }
  };

  const handleAlertClick = async (item: TrendAlertItem) => {
    selectSymbol(item.symbol);
    if (!item.is_read && canAccessPrivate) {
      try {
        const res = await markTrendAlertsRead({ alert_id: item.id });
        setAlertsData((prev) =>
          prev
            ? {
                ...prev,
                unread_count: res.unread_count,
                items: prev.items.map((x) => (x.id === item.id ? { ...x, is_read: true } : x)),
              }
            : prev,
        );
      } catch {
        /* ignore */
      }
    }
  };

  const inWatchlist = useMemo(() => {
    if (!radar || !matchedAnalysis) return false;
    return radar.items.some((i) => i.symbol === matchedAnalysis.canonical_symbol);
  }, [radar, matchedAnalysis]);

  const handleToggleWatch = async () => {
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    const target = matchedAnalysis?.canonical_symbol || symbol;
    if (!target || watchPending) return;
    setWatchPending(true);
    const wasIn = inWatchlist;
    try {
      if (wasIn) {
        await removeWatchlistItem(target);
        toast({
          tone: "info",
          title: `已将 ${target} 移出自选监测`,
          action: {
            label: "撤销",
            onClick: async () => {
              try {
                await addWatchlistItem({ symbol: target });
                await loadRadarAndAlerts(false);
                toast({ tone: "success", title: `已恢复 ${target} 自选监测` });
              } catch {
                /* ignore */
              }
            },
          },
        });
      } else {
        await addWatchlistItem({ symbol: target });
        toast({ tone: "success", title: `已将 ${target} 加入自选监测` });
      }
      await loadRadarAndAlerts(false);
    } catch (e) {
      toast({
        tone: "danger",
        title: wasIn ? "移出自选失败" : "加入自选失败",
        description: (e as ApiError).message,
      });
    } finally {
      setWatchPending(false);
    }
  };

  const unreadCount = alertsData?.unread_count ?? radar?.unread_alerts_count ?? 0;
  const ccy = inferCurrencyFromSymbol(matchedAnalysis?.canonical_symbol || symbol, matchedAnalysis?.currency);
  const confirmedStrokeCount = useMemo(
    () => (matchedAnalysis ? matchedAnalysis.chanlun.strokes.filter((s) => s.confirmed).length : 0),
    [matchedAnalysis],
  );
  const reversedSignals = useMemo(
    () => (matchedAnalysis ? [...matchedAnalysis.chanlun.signals].reverse() : []),
    [matchedAnalysis],
  );

  return (
    <div className="space-y-3">
      <SymbolTabStrip
        activeSymbol={matchedAnalysis?.canonical_symbol || symbol}
        mode="trend"
        onSelectSymbol={selectSymbol}
      />
      {/* ------------------------------------------------ Page Header */}
      <PageHead
        title="K 线趋势"
        subtitle="缠论分型/笔/线段/中枢自动画线 · 三周期多空阶段共振 · 次根开盘扣费可交易性统计 · 零未来函数历史回放"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              href={`/stock/${encodeURIComponent(matchedAnalysis?.canonical_symbol || symbol)}`}
              icon={<TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              个股与三维评分
            </Button>
            <Button
              variant="secondary"
              size="sm"
              href={`/research?symbol=${encodeURIComponent(matchedAnalysis?.canonical_symbol || symbol)}`}
              icon={<BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              AI 研报
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => loadAnalysis({ forceRefresh: true })}
              loading={refreshing}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新结构
            </Button>
          </div>
        }
      />

      {/* ------------------------------------------------ Symbol Switcher & Readout Strip */}
      <Card>
        <div className="flex flex-col gap-2.5 p-3 lg:flex-row lg:items-center lg:justify-between">
          <form
            onSubmit={handleSearchSubmit}
            className="flex min-w-0 flex-1 flex-wrap items-center gap-2 sm:flex-nowrap lg:max-w-lg"
            role="search"
          >
            <div className="relative min-w-[160px] flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                id="trend-symbol-input"
                value={searchInput}
                onChange={(e) => {
                  setSearchInput(e.target.value);
                  if (searchErr) setSearchErr(null);
                }}
                placeholder="输入代码或中文名（如 NVDA / 腾讯 / 600519 / BTC-USDT）"
                autoComplete="off"
                spellCheck={false}
                className="h-9 w-full rounded-control border border-lineStrong bg-panelSolid pl-8 pr-8 text-label text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
              />
              {searchInput ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput("");
                    setSearchErr(null);
                  }}
                  aria-label="清空输入"
                  className="pressable absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              ) : null}
            </div>
            <Button type="submit" variant="primary" size="sm">
              切换标的
            </Button>
            <Button
              type="button"
              variant={canAccessPrivate && inWatchlist ? "primary" : "secondary"}
              size="sm"
              onClick={handleToggleWatch}
              loading={watchPending}
              aria-pressed={canAccessPrivate ? inWatchlist : undefined}
              title={
                !canAccessPrivate
                  ? "管理员登录后可保存个人自选监测"
                  : inWatchlist
                    ? "已在自选监测池中，点击可移出"
                    : "加入自选监测池，出现新买卖点或中枢突破才提醒"
              }
              icon={
                !canAccessPrivate ? (
                  <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                ) : (
                  <IconSwap
                    active={inWatchlist}
                    className="h-3.5 w-3.5"
                    onIcon={<Star className="h-3.5 w-3.5 fill-current" />}
                    offIcon={<Star className="h-3.5 w-3.5" />}
                  />
                )
              }
            >
              {canAccessPrivate && inWatchlist ? "已监测" : "自选监测"}
            </Button>
          </form>

          {matchedAnalysis ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-micro">
              <div className="flex items-baseline gap-1.5">
                <span className="num text-lead font-semibold text-ink">
                  {matchedAnalysis.canonical_symbol}
                </span>
                <span className="max-w-[160px] truncate text-label text-muted">
                  {matchedAnalysis.name}
                </span>
              </div>
              <div className="flex items-baseline gap-1.5">
                <span className="num text-h3 font-semibold text-ink">
                  <AnimatedNumber
                    value={matchedAnalysis.replay.cutoff_close}
                    format={(v) => fmtMoney(v, 2, ccy)}
                    duration={340}
                  />
                </span>
                <DeltaText value={matchedAnalysis.replay.cutoff_change_pct} />
              </div>
              <Pill tone={stanceTone(matchedAnalysis.resonance.stance)}>
                {matchedAnalysis.resonance.verdict_label}
              </Pill>
              {isReplayActive ? (
                <Pill tone="caution" title="当前处于零未来函数历史回放截断视角">
                  回放截点 · {matchedAnalysis.replay.cutoff_label}
                </Pill>
              ) : (
                <QualityBadge
                  quality={matchedAnalysis.data_quality.quality_status}
                  asOf={matchedAnalysis.data_quality.fetched_at}
                />
              )}
            </div>
          ) : (
            <div className="text-micro text-muted">
              正在同步 <span className="num font-semibold text-ink">{symbol}</span> 结构数据…
            </div>
          )}
        </div>
        {searchErr ? (
          <div className="animate-qp-shake border-t border-line px-3 py-1.5 text-micro text-negative" role="alert">
            {searchErr}
          </div>
        ) : null}
      </Card>

      {/* ------------------------------------------------ 3-Column Workbench */}
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[288px_minmax(0,1fr)_336px] xl:items-start">
        {/* ======================== LEFT COLUMN: Watchlist Radar & Delta Alerts (Visitor-Safe) */}
        <aside className="order-3 min-w-0 space-y-3 xl:order-1 xl:sticky xl:top-[76px]">
          {!canAccessPrivate ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <Radar className="h-4 w-4 text-accent" aria-hidden />
                    公开代表标的快捷切换
                  </span>
                }
                description="访客模式可自由切换跨市场标的检验缠论画线与历史回放；登录后解锁私有自选池与结构异动提醒。"
              />
              <ul className="divide-y divide-line border-t border-line">
                {POPULAR_SYMBOLS.slice(0, 10).map((item) => {
                  const active = item.symbol === (matchedAnalysis?.canonical_symbol || symbol);
                  return (
                    <li key={item.symbol}>
                      <button
                        type="button"
                        onClick={() => selectSymbol(item.symbol)}
                        className={clsx(
                          "pressable flex w-full items-center justify-between px-3 py-2 text-left transition-colors duration-fast",
                          active ? "border-l-2 border-accent bg-accentSoft/35" : "hover:bg-panelAlt",
                        )}
                      >
                        <div>
                          <div className="num text-label font-semibold text-ink">{item.symbol}</div>
                          <div className="text-nano text-muted">{item.name}</div>
                        </div>
                        <Badge tone="neutral">{item.market}</Badge>
                      </button>
                    </li>
                  );
                })}
              </ul>
              <div className="border-t border-line bg-panelAlt/60 p-3">
                <Button size="sm" variant="secondary" href={nextLoginUrl} className="w-full">
                  <Lock className="h-3.5 w-3.5" aria-hidden />
                  登录解锁个人自选雷达
                </Button>
              </div>
            </Card>
          ) : (
            <Card>
              <div className="border-b border-line p-2">
                <SegmentedTabs
                  ariaLabel="自选趋势监测与提醒"
                  size="xs"
                  variant="frosted"
                  className="w-full"
                  value={leftTab}
                  onChange={setLeftTab}
                  items={[
                    {
                      id: "radar" as LeftTab,
                      label: "自选雷达",
                      icon: <Radar className="h-3.5 w-3.5" aria-hidden />,
                      badge: radar ? radar.count : undefined,
                    },
                    {
                      id: "alerts" as LeftTab,
                      label: "新变化",
                      icon: <BellRing className="h-3.5 w-3.5" aria-hidden />,
                      badge: unreadCount > 0 ? unreadCount : undefined,
                      badgeTone: unreadCount > 0 ? "danger" : "neutral",
                    },
                  ]}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-line bg-panelAlt px-2.5 py-1.5 text-nano text-muted">
                <span>仅结构新变化才提醒</span>
                <div className="flex items-center gap-1">
                  {leftTab === "alerts" && unreadCount > 0 ? (
                    <button
                      type="button"
                      onClick={handleMarkAllRead}
                      className="pressable inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-nano font-medium text-inkSoft hover:bg-panelSolid hover:text-ink"
                    >
                      <CheckCheck className="h-3 w-3" aria-hidden />
                      全已读
                    </button>
                  ) : null}
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={handleScanWatchlist}
                    loading={scanning}
                    className="!px-2 !py-0.5 !text-nano"
                  >
                    扫描新变化
                  </Button>
                </div>
              </div>

              <MotionPanel panelKey={leftTab}>
                {leftTab === "radar" ? (
                  radarLoading ? (
                    <LoadingBlock label="正在扫描自选多周期结构…" rows={5} />
                  ) : radarErr ? (
                    <ErrorBlock
                      title="自选雷达加载失败"
                      message={radarErr}
                      onRetry={() => loadRadarAndAlerts(true)}
                    />
                  ) : !radar || radar.items.length === 0 ? (
                    <EmptyBlock
                      title="自选池为空"
                      description="在顶部搜索代码并点击「自选监测」，系统将持续比对结构指纹。"
                    />
                  ) : (
                    <ul className="max-h-[560px] divide-y divide-line overflow-y-auto">
                      {radar.items.map((item: WatchlistTrendRadarItem) => {
                        const active = item.symbol === (matchedAnalysis?.canonical_symbol || symbol);
                        const sig = item.latest_signal;
                        return (
                          <li key={item.symbol}>
                            <button
                              type="button"
                              onClick={() => selectSymbol(item.symbol)}
                              className={clsx(
                                "pressable w-full px-3 py-2.5 text-left transition-colors duration-fast",
                                active
                                  ? "border-l-2 border-accent bg-accentSoft/35"
                                  : "hover:bg-panelAlt",
                              )}
                            >
                              <div className="flex items-center justify-between gap-1.5">
                                <div className="flex min-w-0 items-center gap-1.5">
                                  <span className="num text-label font-semibold text-ink">
                                    {item.symbol}
                                  </span>
                                  <span className="truncate text-nano text-muted">{item.name}</span>
                                </div>
                                <Pill tone={stanceTone(item.stance)}>{item.verdict_label}</Pill>
                              </div>

                              <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano">
                                <span className="truncate text-muted">
                                  {item.levels_summary || item.daily_stage_label || "—"}
                                </span>
                                <div className="flex items-center gap-1">
                                  {item.pending_near && item.pending_near.length > 0 ? (
                                    <Badge
                                      tone="caution"
                                      title={`距 ${item.pending_near[0].name} 临界价仅 ${item.pending_near[0].abs_distance_pct.toFixed(2)}%`}
                                    >
                                      临近 {item.pending_near[0].code}
                                    </Badge>
                                  ) : null}
                                  {sig ? (
                                    <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>
                                      {sig.code}
                                    </Badge>
                                  ) : null}
                                </div>
                              </div>

                              <div className="mt-1 flex items-center justify-between text-nano text-muted">
                                <span>{item.plan_action_label || "观察结构"}</span>
                                <span className="num font-medium text-inkSoft">
                                  {item.last_close !== null && item.last_close !== undefined
                                    ? fmtMoney(item.last_close, 2, inferCurrencyFromSymbol(item.symbol, item.currency))
                                    : "—"}
                                </span>
                              </div>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )
                ) : alertsLoading ? (
                  <LoadingBlock label="读取结构异动时间线…" rows={4} />
                ) : !alertsData || alertsData.items.length === 0 ? (
                  <EmptyBlock
                    title="暂无结构新变化"
                    description="首次建立基准指纹后，只有出现新 1/2/3 类买卖点、中枢突破/跌破或多空共振反转时才会产生提醒。"
                    action={
                      <Link
                        href="/settings"
                        className="inline-flex items-center gap-1 text-micro font-medium text-accent hover:underline"
                      >
                        <Settings2 className="h-3.5 w-3.5" aria-hidden />
                        配置飞书/钉钉/Telegram 推送
                      </Link>
                    }
                  />
                ) : (
                  <div>
                    <ul className="max-h-[520px] divide-y divide-line overflow-y-auto">
                      {alertsData.items.map((al) => (
                        <li key={al.id}>
                          <button
                            type="button"
                            onClick={() => handleAlertClick(al)}
                            className={clsx(
                              "pressable w-full px-3 py-2.5 text-left transition-colors duration-fast hover:bg-panelAlt",
                              !al.is_read && "bg-accentSoft/25",
                            )}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <div className="flex items-center gap-1.5">
                                {!al.is_read ? (
                                  <span
                                    className="h-2 w-2 shrink-0 rounded-full bg-accent"
                                    aria-label="未读"
                                  />
                                ) : null}
                                <span className="num text-label font-semibold text-ink">
                                  {al.symbol}
                                </span>
                                <Pill tone={severityTone(al.severity)}>
                                  {labelTrendChange(al.change_type)}
                                </Pill>
                              </div>
                              <span className="num text-nano text-muted">
                                {relativeTimeZh(al.created_at)}
                              </span>
                            </div>
                            <div className="mt-1 text-label font-medium text-ink">{al.title}</div>
                            <p className="mt-0.5 line-clamp-2 text-nano text-muted">{al.summary}</p>
                            {al.prev_state_label ? (
                              <div className="mt-1 text-nano text-inkSoft">
                                {al.prev_state_label} → <span className="font-medium">{al.new_state_label}</span>
                              </div>
                            ) : null}
                          </button>
                        </li>
                      ))}
                    </ul>
                    <div className="border-t border-line px-3 py-2 text-right">
                      <Link
                        href="/settings"
                        className="inline-flex items-center gap-1 text-nano font-medium text-accent hover:underline"
                      >
                        <Settings2 className="h-3 w-3" aria-hidden />
                        Webhook 外部推送设置
                      </Link>
                    </div>
                  </div>
                )}
              </MotionPanel>
            </Card>
          )}
        </aside>

        {/* ======================== CENTER STAGE: Chanlun Chart + Replay + Tradability Event Study */}
        <div className="order-1 min-w-0 space-y-3 xl:order-2">
          <Card>
            {/* Chart Toolbar: Timeframes + Chanlun Pro Presets + Layer Toggles */}
            <div className="space-y-2 border-b border-line px-3 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <SegmentedTabs
                    ariaLabel="K 线周期切换"
                    size="xs"
                    value={interval}
                    onChange={handleIntervalChange}
                    items={INTERVAL_OPTIONS.map((opt) => ({ id: opt.id, label: opt.label }))}
                  />

                  <SegmentedTabs
                    ariaLabel="缠论成笔口径切换"
                    size="xs"
                    variant="frosted"
                    value={preset}
                    onChange={(next) => setPreset(next as ChanlunPreset)}
                    items={PRESET_OPTIONS.map((opt) => ({ id: opt.id, label: opt.label }))}
                  />

                  <div className="inline-flex items-center gap-1">
                    <button
                      type="button"
                      aria-pressed={maFilter}
                      onClick={() => setMaFilter((v) => !v)}
                      className={clsx(
                        "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                        maFilter
                          ? "border-caution/45 bg-cautionSoft text-caution"
                          : "border-line bg-panelSolid text-muted hover:text-ink",
                      )}
                    >
                      MA60 逆势标注
                    </button>
                    <InfoTip text="开启后不隐藏逆势买卖点，仅对低于 MA60 的买点或高于 MA60 的卖点附加逆势风险标签，兼顾抄底一买与顺势风控。" />
                  </div>

                  <button
                    type="button"
                    aria-pressed={linkedMtf}
                    onClick={() => {
                      setLinkedMtf((v) => !v);
                      setLinkedCrosshairTime(null);
                    }}
                    className={clsx(
                      "pressable inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                      linkedMtf
                        ? "border-accent/45 bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                    title="开启 1d / 4h / 1h 双周期因果联动十字准星对比"
                  >
                    <Link2 className="h-3 w-3" aria-hidden />
                    MTF 联动 ({companionSpec.label})
                  </button>
                </div>

                {matchedAnalysis ? (
                  <span className="num inline-flex items-center gap-1 text-nano text-muted">
                    <span>
                      确认笔 {confirmedStrokeCount} · 中枢 {matchedAnalysis.chanlun.zhongshu.length} · 信号{" "}
                      {matchedAnalysis.chanlun.signals.length}
                    </span>
                    <InfoTip text="中枢是连续三笔价格重叠形成的多空筹码密集区 [ZD, ZG]。实用新笔需 4 合并 K 成笔，严格五K采用经典 5 合并 K 两阶段扫描并过滤孤立噪点。" />
                  </span>
                ) : null}
              </div>

              <div className="flex flex-wrap items-center gap-1" aria-label="缠论画线图层开关">
                <Layers className="mr-0.5 h-3.5 w-3.5 text-muted" aria-hidden />
                {LAYER_META.map((l) => {
                  const on = layers[l.key];
                  return (
                    <button
                      key={l.key}
                      type="button"
                      title={l.hint}
                      aria-pressed={on}
                      onClick={() => toggleLayer(l.key)}
                      className={clsx(
                        "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                        on
                          ? "border-accent/40 bg-accentSoft text-accentStrong"
                          : "border-line bg-panelSolid text-muted hover:text-ink",
                      )}
                    >
                      {l.label}
                    </button>
                  );
                })}
              </div>

              {/* V5.4: Unified Engine Indicator V2 Curves & Authoritative `signal_uid` Ledger Overlay */}
              <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-nano">
                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 font-medium text-inkSoft">
                    <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                    叠加指标脚本
                  </span>
                  <select
                    aria-label="选择叠加到 K 线的 Indicator V2 指标"
                    value={selectedIndicatorRef}
                    onChange={(e) => setSelectedIndicatorRef(e.target.value)}
                    className="h-7 min-w-0 max-w-full rounded-control border border-lineStrong bg-panelSolid px-2 text-nano text-ink outline-none focus:border-accent sm:max-w-[260px]"
                  >
                    <option value="">不叠加 Indicator V2（仅看缠论 + MACD）</option>
                    <optgroup label="内置 Indicator V2 指标库">
                      {(indicatorLibQuery.data?.indicators || []).map((ind) => (
                        <option key={ind.id} value={`tpl:${ind.id}`}>
                          {ind.name_zh}
                        </option>
                      ))}
                    </optgroup>
                    {(customIndicatorsQuery.data?.items || []).length > 0 ? (
                      <optgroup label="我保存的自定义指标">
                        {(customIndicatorsQuery.data?.items || []).map((src) => (
                          <option key={src.id} value={`src:${src.id}`}>
                            {src.name_zh}
                          </option>
                        ))}
                      </optgroup>
                    ) : null}
                  </select>
                  {selectedIndicatorRef ? (
                    <button
                      type="button"
                      onClick={() => setSelectedIndicatorRef("")}
                      className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-muted hover:text-ink"
                    >
                      清除指标
                    </button>
                  ) : null}
                  {indicatorOverlayQuery.isFetching ? (
                    <Badge tone="neutral">沙箱计算指标中…</Badge>
                  ) : indicatorOverlayQuery.data ? (
                    <Badge tone="accent">
                      已叠：{indicatorOverlayQuery.data.name_zh}（预览点 {indicatorOverlayQuery.data.signals.length}）
                    </Badge>
                  ) : null}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {canAccessPrivate ? (
                    <>
                      <button
                        type="button"
                        aria-pressed={showLedgerSignals}
                        onClick={() => setShowLedgerSignals((v) => !v)}
                        className={clsx(
                          "pressable inline-flex items-center gap-1 rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                          showLedgerSignals
                            ? "border-positive/45 bg-positiveSoft/70 text-positive"
                            : "border-line bg-panelSolid text-muted hover:text-ink",
                        )}
                        title="在 K 线上标注当前标的已写入 V5.3 权威账本的正式/虚拟策略信号（含 signal_uid），与历史指标预览严格分色区分"
                      >
                        策略账本信号
                        {symbolLedgerSignalsQuery.data
                          ? ` (${symbolLedgerSignalsQuery.data.items.length})`
                          : ""}
                      </button>
                      {(symbolLedgerSignalsQuery.data?.items.length || 0) > 0 ? (
                        <Link
                          href="/signals?tab=formal"
                          className="pressable text-accent hover:underline"
                        >
                          查看账本详情 →
                        </Link>
                      ) : null}
                    </>
                  ) : (
                    <span className="text-muted">圆点=指标历史回溯预览</span>
                  )}
                </div>
              </div>
            </div>

            {/* P2-03 / F15: High-contrast Historical Replay Active & Order-Lock Banner directly above K-line chart */}
            {isReplayActive && matchedAnalysis ? (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-caution/40 bg-cautionSoft/45 px-3 py-2 text-micro">
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone="caution">历史回放模式生效中 · 下单已锁定</Pill>
                  <span className="font-semibold text-ink">
                    当前截断日期：<span className="num">{matchedAnalysis.replay.cutoff_label}</span>
                  </span>
                  <span className="num text-inkSoft">
                    截点收盘 {fmtMoney(matchedAnalysis.replay.cutoff_close, 2, ccy)} · 隐藏后续{" "}
                    {matchedAnalysis.replay.remaining_future_bars} 根 K 线（零未来函数重算）
                  </span>
                </div>
                <Button size="sm" variant="secondary" onClick={exitReplay}>
                  退出回放返回最新 K 线
                </Button>
              </div>
            ) : null}

            {matchedAnalysis?.degraded_interval_note ? (
              <div className="border-b border-line px-3 py-2">
                <Notice tone="info">{matchedAnalysis.degraded_interval_note}</Notice>
              </div>
            ) : null}

            {loading && !matchedAnalysis ? (
              <LoadingBlock label={`正在计算 ${symbol} 缠论分型/笔/中枢与三周期共振…`} rows={8} />
            ) : error ? (
              <ErrorBlock
                title="趋势结构计算失败"
                message={error}
                onRetry={() => loadAnalysis({ forceRefresh: true })}
              />
            ) : matchedAnalysis ? (
              <div className={clsx("space-y-3 p-2.5 transition-opacity duration-fast", refreshing && "opacity-75")}>
                <ChanlunChart
                  bars={matchedAnalysis.chanlun.bars}
                  symbol={matchedAnalysis.canonical_symbol}
                  ghostFutureBars={matchedAnalysis.replay.ghost_future_bars}
                  fractals={matchedAnalysis.chanlun.fractals}
                  strokes={matchedAnalysis.chanlun.strokes}
                  segments={matchedAnalysis.chanlun.segments}
                  zhongshu={matchedAnalysis.chanlun.zhongshu}
                  signals={matchedAnalysis.chanlun.signals}
                  pending={matchedAnalysis.chanlun.pending || []}
                  plan={matchedAnalysis.plan}
                  layers={layers}
                  currency={ccy}
                  intervalLabel={matchedAnalysis.interval_label}
                  isIntraday={
                    matchedAnalysis.effective_interval === "60m" ||
                    matchedAnalysis.effective_interval === "4h" ||
                    matchedAnalysis.effective_interval === "240m"
                  }
                  replayMode={isReplayActive}
                  replayCutoffLabel={matchedAnalysis.replay.cutoff_label}
                  linkedCrosshairTime={linkedMtf ? linkedCrosshairTime : null}
                  onCrosshairTimeChange={linkedMtf ? setLinkedCrosshairTime : undefined}
                  indicatorOverlay={selectedIndicatorRef ? indicatorOverlayQuery.data || null : null}
                  ledgerSignals={
                    canAccessPrivate && showLedgerSignals
                      ? symbolLedgerSignalsQuery.data?.items || []
                      : []
                  }
                  height={420}
                />

                {linkedMtf ? (
                  <div className="rounded-subcard border border-accent/30 bg-panelAlt/40 p-2.5">
                    <div className="mb-2 flex items-center justify-between text-nano">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-accentStrong">
                        <Link2 className="h-3.5 w-3.5" aria-hidden />
                        联动次周期（{companionSpec.label} · {companionSpec.id}）因果十字准星对齐
                      </span>
                      <span className="text-muted">仅对齐已闭合完成 K 线，杜绝高周期前视</span>
                    </div>
                    {linkedMtfQuery.isLoading ? (
                      <LoadingBlock label={`正在同步 ${symbol} ${companionSpec.label} 结构…`} rows={3} />
                    ) : matchedLinkedAnalysis ? (
                      <ChanlunChart
                        bars={matchedLinkedAnalysis.chanlun.bars}
                        symbol={matchedLinkedAnalysis.canonical_symbol}
                        fractals={matchedLinkedAnalysis.chanlun.fractals}
                        strokes={matchedLinkedAnalysis.chanlun.strokes}
                        segments={matchedLinkedAnalysis.chanlun.segments}
                        zhongshu={matchedLinkedAnalysis.chanlun.zhongshu}
                        signals={matchedLinkedAnalysis.chanlun.signals}
                        pending={matchedLinkedAnalysis.chanlun.pending || []}
                        plan={matchedLinkedAnalysis.plan}
                        layers={layers}
                        currency={ccy}
                        intervalLabel={matchedLinkedAnalysis.interval_label}
                        isIntraday={
                          matchedLinkedAnalysis.effective_interval === "60m" ||
                          matchedLinkedAnalysis.effective_interval === "4h" ||
                          matchedLinkedAnalysis.effective_interval === "240m"
                        }
                        replayMode={isReplayActive}
                        linkedCrosshairTime={linkedCrosshairTime}
                        onCrosshairTimeChange={setLinkedCrosshairTime}
                        height={280}
                      />
                    ) : null}
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>

          {/* P1-04 / T13: Post-Confirmation NEXT_OPEN Tradability Event Study Card */}
          {matchedAnalysis?.chanlun.signal_stats ? (
            <ChanlunEventStudyCard
              stats={matchedAnalysis.chanlun.signal_stats}
              intervalLabel={matchedAnalysis.interval_label}
            />
          ) : null}

          {/* Live Causal Pending Triggers + Trend/Consolidation Divergence + Diagnostics */}
          {matchedAnalysis ? (
            <ChanlunPendingCard
              pending={matchedAnalysis.chanlun.pending || []}
              divergences={matchedAnalysis.chanlun.divergences || []}
              diagnostics={matchedAnalysis.chanlun.diagnostics}
              currency={ccy}
              onJumpBar={enterReplay}
              totalBars={matchedAnalysis.replay.total_bars}
            />
          ) : null}

          {/* Historical Replay Verification Deck */}
          {matchedAnalysis ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <History className="h-4 w-4 text-accent" aria-hidden />
                    历史回放检验台 · 「当时到底能不能看出来？」
                  </span>
                }
                description="严格以截断切片重算笔/中枢、共振与风控计划，杜绝事后重绘；支持键盘 ← / → 单步、Space 播放、Esc 退出。"
                aside={
                  isReplayActive ? (
                    <Button size="sm" variant="secondary" onClick={exitReplay}>
                      退出回放返回最新
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => enterReplay()}
                      disabled={matchedAnalysis.replay.total_bars < 15}
                      icon={<History className="h-3.5 w-3.5" aria-hidden />}
                    >
                      进入历史回放
                    </Button>
                  )
                }
              />

              {(matchedAnalysis.replay.signal_bookmarks || []).length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-3 py-2 text-nano">
                  <span className="text-muted">一键穿越至历史买卖点：</span>
                  {(matchedAnalysis.replay.signal_bookmarks || []).slice(-6).map((bm) => {
                    const selected = isReplayActive && matchedAnalysis.replay.cutoff_index === bm.bar_idx;
                    return (
                      <button
                        key={`${bm.code}-${bm.bar_idx}`}
                        type="button"
                        aria-pressed={selected}
                        title={selected ? "再次点击退出回放" : `穿越至 ${bm.label} ${bm.code}`}
                        onClick={() => (selected ? exitReplay() : enterReplay(bm.bar_idx))}
                        className={clsx(
                          "pressable num inline-flex items-center gap-1 rounded border px-2 py-0.5 font-medium transition-colors duration-fast",
                          selected
                            ? "border-accent bg-accent text-white"
                            : bm.side === "BUY"
                              ? "border-positive/30 bg-positiveSoft text-positive hover:border-positive"
                              : "border-negative/30 bg-negativeSoft text-negative hover:border-negative",
                        )}
                      >
                        <span>{bm.code}</span>
                        <span className="opacity-85">{bm.label}</span>
                      </button>
                    );
                  })}
                </div>
              ) : null}

              <Collapsible open={isReplayActive}>
                <div className="space-y-2.5 border-t border-line bg-panelAlt/60 px-3 py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="accent">
                        截点 #{matchedAnalysis.replay.cutoff_index + 1} / {matchedAnalysis.replay.total_bars}
                      </Badge>
                      <span className="num font-semibold text-ink">
                        {matchedAnalysis.replay.cutoff_label}
                      </span>
                      <span className="num text-inkSoft">
                        收盘 {fmtMoney(matchedAnalysis.replay.cutoff_close, 2, ccy)}
                      </span>
                    </div>
                    <span className="num text-nano text-muted">
                      截点后还有 {matchedAnalysis.replay.remaining_future_bars} 根未知 K 线
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    <label htmlFor="replay-cutoff-slider" className="sr-only">
                      历史回放 K 线位置滑块
                    </label>
                    <input
                      id="replay-cutoff-slider"
                      type="range"
                      min={10}
                      max={Math.max(10, matchedAnalysis.replay.total_bars - 2)}
                      value={sliderDraft ?? matchedAnalysis.replay.cutoff_index}
                      onChange={(e) => {
                        setPlaying(false);
                        setSliderDraft(Number(e.target.value));
                      }}
                      className="h-1.5 w-full cursor-pointer accent-accent"
                    />
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => jumpBookmark(-1)}
                        title="跳至前一个缠论买卖点"
                        icon={<SkipBack className="h-3.5 w-3.5" aria-hidden />}
                      >
                        上一信号
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => stepReplay(-1)}
                        icon={<ChevronLeft className="h-3.5 w-3.5" aria-hidden />}
                      >
                        退一根
                      </Button>
                      <Button
                        size="sm"
                        variant={playing ? "secondary" : "primary"}
                        onClick={() => setPlaying((p) => !p)}
                        icon={
                          <IconSwap
                            active={playing}
                            className="h-3.5 w-3.5"
                            onIcon={<Pause className="h-3.5 w-3.5" />}
                            offIcon={<Play className="h-3.5 w-3.5" />}
                          />
                        }
                      >
                        {playing ? "暂停推演" : "逐根推演"}
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => stepReplay(1)}>
                        进一根
                        <ChevronRight className="h-3.5 w-3.5" aria-hidden />
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => jumpBookmark(1)}
                        title="跳至后一个缠论买卖点"
                      >
                        下一信号
                        <SkipForward className="h-3.5 w-3.5" aria-hidden />
                      </Button>
                    </div>

                    <Button
                      size="sm"
                      variant={revealOutcome ? "primary" : "secondary"}
                      onClick={() => setRevealOutcome((r) => !r)}
                      icon={
                        <IconSwap
                          active={revealOutcome}
                          className="h-3.5 w-3.5"
                          onIcon={<EyeOff className="h-3.5 w-3.5" />}
                          offIcon={<Eye className="h-3.5 w-3.5" />}
                        />
                      }
                    >
                      {revealOutcome ? "隐藏后续走势" : "揭晓后续走势与胜负"}
                    </Button>
                  </div>

                  <Collapsible open={Boolean(revealOutcome && matchedAnalysis.replay.outcome)}>
                    {matchedAnalysis.replay.outcome ? (
                      <div className="rounded-control border border-lineStrong bg-panelSolid p-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Pill tone={outcomeMeta(matchedAnalysis.replay.outcome).tone}>
                              {outcomeMeta(matchedAnalysis.replay.outcome).label}
                            </Pill>
                            {matchedAnalysis.replay.outcome.outcome_label ? (
                              <span className="num text-nano text-muted">
                                结果发生于 {matchedAnalysis.replay.outcome.outcome_label}
                              </span>
                            ) : null}
                          </div>
                          <div className="flex flex-wrap items-center gap-3 text-nano">
                            {matchedAnalysis.replay.outcome.mfe_pct !== undefined ? (
                              <span className="num inline-flex items-center gap-1 text-positive">
                                <span>最大顺向 MFE {fmtPct(matchedAnalysis.replay.outcome.mfe_pct)}</span>
                                <InfoTip text="MFE（最大顺向浮盈）为入场后曾经达到过的最高有利涨幅；MAE（最大逆向浮亏）为曾经承受过的最大不利回撤。" />
                              </span>
                            ) : null}
                            {matchedAnalysis.replay.outcome.mae_pct !== undefined ? (
                              <span className="num text-negative">
                                最大逆向 MAE -{Math.abs(matchedAnalysis.replay.outcome.mae_pct).toFixed(2)}%
                              </span>
                            ) : null}
                            {matchedAnalysis.replay.outcome.forward_return_pct !== undefined ? (
                              <span className="num text-inkSoft">
                                后续区间涨跌 {fmtPct(matchedAnalysis.replay.outcome.forward_return_pct)}
                              </span>
                            ) : null}
                          </div>
                        </div>
                        <p className="mt-1.5 text-label text-inkSoft">
                          {matchedAnalysis.replay.outcome.summary}
                        </p>
                      </div>
                    ) : null}
                  </Collapsible>
                </div>
              </Collapsible>
            </Card>
          ) : null}

          {/* Frozen 12-Bar Direction Scorecard Ledger & Bidirectional Chart Jump (F16) */}
          {matchedAnalysis ? (
            <DirectionScorecardPanel
              symbol={matchedAnalysis.canonical_symbol}
              interval={matchedAnalysis.effective_interval || interval}
              anchorPrice={matchedAnalysis.replay.cutoff_close}
              stopPrice={matchedAnalysis.plan.stop_loss}
              targetPrice={matchedAnalysis.plan.target_1}
              defaultDirection={
                matchedAnalysis.resonance.stance === "BULLISH"
                  ? "UP"
                  : matchedAnalysis.resonance.stance === "BEARISH"
                    ? "DOWN"
                    : "NEUTRAL"
              }
              currency={ccy}
              canMutate={canMutateLocalResearch}
              onJumpToCutoffUtc={handleJumpToScorecardCutoff}
            />
          ) : null}
        </div>

        {/* ======================== RIGHT COLUMN: Multi-TF Verdict & Structural Plan */}
        <aside className="order-2 min-w-0 space-y-3 xl:order-3 xl:sticky xl:top-[76px]">
          {/* Card 1: Multi-Timeframe Resonance Verdict */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <Activity className="h-4 w-4 text-accent" aria-hidden />
                  多周期多空阶段判断
                </span>
              }
              aside={
                matchedAnalysis ? (
                  <span className="inline-flex items-center gap-1">
                    <Pill tone={stanceTone(matchedAnalysis.resonance.stance)}>
                      共振强度 <span className="num">{matchedAnalysis.resonance.confidence}</span> 分（规则评分）
                    </Pill>
                    <InfoTip text="基于周线/日线/60分钟三周期结构一致性计算的规则评分（0–100），用于衡量结构共振强度，不代表样本外胜率概率。" />
                  </span>
                ) : null
              }
            />

            {!matchedAnalysis && loading ? (
              <LoadingBlock rows={4} />
            ) : matchedAnalysis ? (
              <div className="space-y-2.5 px-3 pb-3">
                <div className="rounded-control border border-line bg-panelAlt p-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-lead font-semibold text-ink">
                      {matchedAnalysis.resonance.verdict_label}
                    </span>
                    <Badge tone={stanceTone(matchedAnalysis.resonance.stance)}>
                      {stanceShort(matchedAnalysis.resonance.stance)}
                    </Badge>
                  </div>
                  <p className="mt-1 text-micro text-inkSoft">{matchedAnalysis.resonance.summary}</p>
                  {matchedAnalysis.resonance.degraded_note ? (
                    <p className="mt-1 text-nano text-muted">{matchedAnalysis.resonance.degraded_note}</p>
                  ) : null}
                </div>

                <ul className="divide-y divide-line rounded-control border border-line">
                  {(matchedAnalysis.resonance.levels || []).map((lv: TimeframeStage) => (
                    <li key={lv.interval} className="px-2.5 py-2">
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-panelAlt px-1.5 py-0.5 text-nano font-semibold text-ink">
                            {lv.interval_label}
                          </span>
                          <span className="text-label font-medium text-ink">{lv.stage_label}</span>
                        </div>
                        <div className="flex items-center gap-1">
                          {lv.latest_signal ? (
                            <Badge tone={lv.latest_signal.side === "BUY" ? "positive" : "negative"}>
                              {lv.latest_signal.code}
                            </Badge>
                          ) : null}
                          <Pill tone={stanceTone(lv.stance)}>{stanceShort(lv.stance)}</Pill>
                        </div>
                      </div>

                      <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                        <span>
                          {lv.latest_zhongshu
                            ? `${lv.latest_zhongshu.label} [${fmtMoney(lv.latest_zhongshu.zd, 2, ccy)} ~ ${fmtMoney(lv.latest_zhongshu.zg, 2, ccy)}]`
                            : "尚未构筑三笔中枢"}
                        </span>
                        {lv.active_stroke_dir ? (
                          <span
                            className={clsx(
                              "font-medium",
                              lv.active_stroke_dir === "UP" ? "text-positive" : "text-negative",
                            )}
                          >
                            {lv.active_stroke_dir === "UP" ? "向上一笔 ↑" : "向下一笔 ↓"}
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-0.5 text-nano text-inkSoft">{lv.summary}</p>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </Card>

          {/* Card 2: Auto Structural Execution Plan */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <Target className="h-4 w-4 text-accent" aria-hidden />
                  结构交易计划
                </span>
              }
              aside={
                <SegmentedTabs
                  ariaLabel="计划多空模式"
                  size="xs"
                  value={allowShort ? "short" : "long"}
                  onChange={(v) => setAllowShort(v === "short")}
                  items={[
                    { id: "long", label: "多头优先" },
                    { id: "short", label: "允许做空" },
                  ]}
                />
              }
            />

            {!matchedAnalysis && loading ? (
              <LoadingBlock rows={4} />
            ) : matchedAnalysis ? (
              <div className="space-y-2.5 px-3 pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt px-2.5 py-2">
                  <div className="flex items-center gap-1.5">
                    <Pill tone={planActionTone(matchedAnalysis.plan.action)}>
                      {matchedAnalysis.plan.action_label}
                    </Pill>
                    <span className="text-nano text-muted">
                      {matchedAnalysis.plan.direction === "LONG"
                        ? "做多计划"
                        : matchedAnalysis.plan.direction === "SHORT"
                          ? "做空计划"
                          : "观望防守"}
                    </span>
                  </div>
                  <span className="num text-micro font-semibold text-ink">
                    盈亏比 {fmtRiskReward(matchedAnalysis.plan.risk_reward_ratio)}
                  </span>
                </div>

                {/* Price Levels 2x2 Grid */}
                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-control border border-line bg-panelSolid p-2">
                    <div className="text-nano text-muted">建议入场区间</div>
                    <div className="num mt-0.5 text-label font-semibold text-accentStrong">
                      {matchedAnalysis.plan.entry_zone
                        ? `${fmtMoney(matchedAnalysis.plan.entry_zone[0], 2, ccy)} ~ ${fmtMoney(matchedAnalysis.plan.entry_zone[1], 2, ccy)}`
                        : "当前不开新仓"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-panelSolid p-2">
                    <div className="text-nano text-muted">止损防守位</div>
                    <div className="num mt-0.5 text-label font-semibold text-negative">
                      {matchedAnalysis.plan.stop_loss !== null
                        ? fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy)
                        : "—"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-panelSolid p-2">
                    <div className="text-nano text-muted">第一止盈 T1</div>
                    <div className="num mt-0.5 text-label font-semibold text-positive">
                      {matchedAnalysis.plan.target_1 !== null
                        ? fmtMoney(matchedAnalysis.plan.target_1, 2, ccy)
                        : "—"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-panelSolid p-2">
                    <div className="text-nano text-muted">第二止盈 T2</div>
                    <div className="num mt-0.5 text-label font-semibold text-positive">
                      {matchedAnalysis.plan.target_2 !== null
                        ? fmtMoney(matchedAnalysis.plan.target_2, 2, ccy)
                        : "—"}
                    </div>
                  </div>
                </div>

                {/* Trigger Condition */}
                <div className="rounded-control border border-accent/25 bg-accentSoft/35 p-2.5 text-micro">
                  <div className="font-semibold text-ink">触发执行条件</div>
                  <p className="mt-0.5 text-inkSoft">{matchedAnalysis.plan.trigger_condition}</p>
                </div>

                {matchedAnalysis.plan.invalidation_condition ? (
                  <div className="flex items-start gap-1.5 rounded-control border border-negative/20 bg-negativeSoft/45 p-2 text-nano text-inkSoft">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                    <span>
                      <strong className="font-medium text-negative">结构证伪：</strong>
                      {matchedAnalysis.plan.invalidation_condition}
                    </span>
                  </div>
                ) : null}

                <p className="text-nano leading-relaxed text-muted">{matchedAnalysis.plan.rationale}</p>

                {/* Explicit Live-Order Action Lock when Replay Mode is active (F15) */}
                {isReplayActive ? (
                  <div className="flex items-start gap-2 rounded-control border border-caution/45 bg-cautionSoft/40 px-2.5 py-2 text-nano text-ink">
                    <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                    <span>
                      <strong>历史回放已锁定下单动作：</strong>
                      当前处于历史截点视角，严禁送入交易队列；退出回放后恢复。
                    </span>
                  </div>
                ) : null}

                {/* One-click bridge to /trading RiskGuard Queue (live view only, visitor-safe, stale-symbol guarded) */}
                {!isReplayActive && matchedAnalysis.plan.entry_zone && matchedAnalysis.plan.stop_loss !== null ? (
                  <div className="space-y-2 border-t border-line pt-2.5">
                    <Button
                      size="sm"
                      variant={sendPanelOpen ? "secondary" : "primary"}
                      className="w-full"
                      disabled={loading || !matchedAnalysis}
                      onClick={handleOpenSendPlan}
                      icon={
                        !canAccessPrivate ? (
                          <Lock className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <Send className="h-3.5 w-3.5" aria-hidden />
                        )
                      }
                    >
                      {!canAccessPrivate
                        ? "登录解锁送入风控交易队列"
                        : sendPanelOpen
                          ? "收起风控发单面板"
                          : `送入风控交易队列 (${matchedAnalysis.canonical_symbol})`}
                    </Button>

                    {canAccessPrivate ? (
                      <Collapsible open={sendPanelOpen}>
                        <form
                          onSubmit={handleSendFormSubmit}
                          className="mt-1 space-y-2 rounded-control border border-lineStrong bg-panelAlt p-2.5 text-micro"
                        >
                          <div>
                            <label className="mb-1 block text-nano font-medium text-inkSoft">
                              目标账户（受三档模式与硬风控保护）
                            </label>
                            <select
                              value={sendAccountId}
                              onChange={(e) => setSendAccountId(e.target.value)}
                              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                            >
                              {brokerAccounts.map((a) => (
                                <option
                                  key={a.id}
                                  value={a.id}
                                  disabled={a.access_mode === "READ_ONLY"}
                                >
                                  {a.name} ({a.environment === "LIVE" ? "实盘 LIVE" : a.environment} ·{" "}
                                  {a.access_mode === "READ_ONLY" ? "只读不可下单" : "可交易"})
                                </option>
                              ))}
                            </select>
                            {!hasTradableAccount ? (
                              <p className="mt-1 text-nano text-caution">
                                当前所有账户均为只读模式，请前往「自动交易」开启可交易权限。
                              </p>
                            ) : selectedSendAccount?.environment === "LIVE" ? (
                              <p className="mt-1 text-nano font-medium text-negative">
                                注意：已选择实盘账户（LIVE），提交前将进行二次确认。
                              </p>
                            ) : null}
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            <div>
                              <label className="mb-1 block text-nano font-medium text-inkSoft">
                                委托数量
                              </label>
                              <input
                                type="number"
                                step="any"
                                min="0.000001"
                                value={sendQty}
                                onChange={(e) => setSendQty(e.target.value)}
                                className="num w-full rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                                required
                              />
                            </div>
                            <div>
                              <div className="mb-1 text-nano font-medium text-inkSoft">附带风控止损 / T1</div>
                              <div className="num rounded bg-panelSolid px-2 py-1 text-nano text-inkSoft">
                                SL {fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy)} / T1{" "}
                                {matchedAnalysis.plan.target_1 !== null
                                  ? fmtMoney(matchedAnalysis.plan.target_1, 2, ccy)
                                  : "—"}
                              </div>
                            </div>
                          </div>
                          <div className="flex items-center justify-between gap-2">
                            <Link
                              href="/trading?tab=orders"
                              className="text-nano font-medium text-accent hover:underline"
                            >
                              打开自动交易队列 →
                            </Link>
                            <Button
                              type="submit"
                              size="sm"
                              variant={selectedSendAccount?.environment === "LIVE" ? "danger" : "primary"}
                              loading={sendingIntent}
                              disabled={!hasTradableAccount || selectedSendAccount?.access_mode === "READ_ONLY"}
                            >
                              提交风控校验
                            </Button>
                          </div>
                        </form>
                      </Collapsible>
                    ) : null}

                    {sendFeedback ? (
                      <Notice tone={sendFeedback.tone}>
                        {sendFeedback.text}{" "}
                        <Link href="/trading?tab=orders" className="font-medium text-accent underline">
                          前往交易队列查看
                        </Link>
                      </Notice>
                    ) : null}
                  </div>
                ) : null}

                <div className="border-t border-line pt-2.5">
                  <PineExportAction
                    symbol={matchedAnalysis.canonical_symbol}
                    interval={matchedAnalysis.effective_interval}
                    allowShort={allowShort}
                    preset={preset}
                  />
                </div>
              </div>
            ) : null}
          </Card>

          {/* Card 3: Current Timeframe Chanlun Signals Log */}
          {matchedAnalysis ? (
            <Card>
              <CardHeader
                title={`当前${matchedAnalysis.interval_label}买卖点记录`}
                description="附带因果质量评分（0–100）与方向一致的结构止损，点击可回放至产生当刻。"
              />
              {reversedSignals.length === 0 ? (
                <EmptyBlock
                  title="当前窗口未出现标准 1/2/3 类买卖点"
                  description="结构演进中，不强行编造信号。"
                />
              ) : (
                <ul className="max-h-80 divide-y divide-line overflow-y-auto border-t border-line">
                  {reversedSignals.slice(0, 8).map((sig: ChanlunSignal) => {
                    const qScore = sig.quality_score;
                    const qTone: PillTone =
                      qScore == null ? "neutral" : qScore >= 75 ? "positive" : qScore >= 50 ? "caution" : "neutral";
                    const bd = sig.quality_breakdown;
                    const qHint = bd
                      ? `质量分拆分：结构/背驰 ${bd.divergence_pts} + 中枢成熟度 ${bd.zhongshu_pts} + 趋势顺向 ${bd.trend_pts}${bd.orderflow_bonus > 0 ? ` + 订单流共振 ${bd.orderflow_bonus}` : ""}`
                      : undefined;
                    const stopDistLabel =
                      sig.stop_direction_label_zh ||
                      (sig.stop_distance_pct != null
                        ? sig.side === "SELL"
                          ? `上方止损 +${Math.abs(sig.stop_distance_pct).toFixed(1)}%`
                          : `下方止损 -${Math.abs(sig.stop_distance_pct).toFixed(1)}%`
                        : "");
                    return (
                      <li key={`${sig.code}-${sig.bar_idx}`} className="px-3 py-2.5">
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1">
                            <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>
                              {sig.code} · {sig.name}
                            </Badge>
                            {qScore != null ? (
                              <Pill tone={qTone} title={qHint}>
                                ★ {qScore}
                              </Pill>
                            ) : null}
                            {sig.orderflow_resonance?.confirmed ? (
                              <Pill
                                tone="accent"
                                title={`因果订单流共振加分 +${sig.orderflow_resonance.bonus_pts}（${sig.orderflow_resonance.label_zh}）`}
                              >
                                {sig.orderflow_resonance.label_zh} +{sig.orderflow_resonance.bonus_pts}
                              </Pill>
                            ) : null}
                            {sig.filtered_by && sig.filtered_by.length > 0 ? (
                              <Pill tone="caution" title="与因果 MA60 趋势方向相反，仅供参考谨慎介入">
                                MA60 逆势
                              </Pill>
                            ) : null}
                          </div>
                          <span className="num shrink-0 text-label font-semibold text-ink">
                            {fmtMoney(sig.price, 2, ccy)}
                          </span>
                        </div>

                        <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                          <span className="num">{sig.label}</span>
                          {sig.stop_ref != null ? (
                            <span className="num text-negative">
                              参考止损 {fmtMoney(sig.stop_ref, 2, ccy)}
                              {stopDistLabel ? ` (${stopDistLabel})` : ""}
                            </span>
                          ) : null}
                        </div>

                        <p className="mt-1 text-nano leading-relaxed text-inkSoft">{sig.reason}</p>

                        {sig.bar_idx >= 10 && sig.bar_idx < matchedAnalysis.replay.total_bars - 1 ? (
                          <div className="mt-1 text-right">
                            <button
                              type="button"
                              onClick={() => enterReplay(sig.bar_idx)}
                              className="pressable text-nano font-medium text-accent hover:underline"
                            >
                              回放至当刻验证 →
                            </button>
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>
          ) : null}
        </aside>
      </div>

      {/* Anti-misclick Confirmation when routing a trend plan to a LIVE account */}
      <ConfirmDialog
        open={liveConfirmOpen}
        tone="danger"
        title="确认将结构计划提交至实盘账户（LIVE）？"
        description={
          matchedAnalysis ? (
            <div className="space-y-1.5">
              <p>
                目标账户：<strong>{selectedSendAccount?.name}</strong>（实盘环境）。
              </p>
              <p className="num">
                {matchedAnalysis.plan.direction === "SHORT" ? "卖出" : "买入"} {matchedAnalysis.canonical_symbol} · 数量{" "}
                {sendQty} · 止损 {matchedAnalysis.plan.stop_loss != null ? fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy) : "—"}
              </p>
              <p className="text-micro text-muted">
                系统仍会强制执行硬风控校验；若当前处于「半自动模式」，该单将先进入待人工确认队列。
              </p>
            </div>
          ) : (
            ""
          )
        }
        confirmLabel="确认提交实盘校验"
        cancelLabel="取消"
        loading={sendingIntent}
        onConfirm={executeSendPlanToRiskQueue}
        onCancel={() => setLiveConfirmOpen(false)}
      />
    </div>
  );
}

function ChanlunEventStudyCard({
  stats,
  intervalLabel,
}: {
  stats: ChanlunSignalEventStudy;
  intervalLabel: string;
}) {
  const codeRows = Object.entries(stats.by_code || {}).filter(([, b]) => b.settled_count > 0);
  const fmtOptPct = (v: number | null | undefined) =>
    v == null || !Number.isFinite(v) ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5 text-body">
            <BarChart3 className="h-4 w-4 text-accent" aria-hidden />
            <span>{intervalLabel}缠论买卖点历史可交易性统计（事件研究）</span>
            {stats.small_sample ? (
              <Pill tone="caution">已结案样本 {stats.settled_count} 笔 · 小样本仅作观察</Pill>
            ) : (
              <Pill tone="positive">已结案样本 {stats.settled_count} 笔</Pill>
            )}
          </span>
        }
        description={`${stats.entry_basis_label_zh} · 已扣除双边真实交易摩擦 ${stats.roundtrip_cost_pct.toFixed(2)}%，严禁使用分型极值点理想价成交。`}
      />
      {stats.settled_count === 0 ? (
        <div className="border-t border-line px-4 py-3 text-micro text-muted">
          当前窗口检测到 {stats.total_detected} 个缠论买卖点，尚无满足后续观察窗口的已结案样本。
        </div>
      ) : (
        <div className="space-y-2.5 border-t border-line p-3">
          <div className="grid grid-cols-2 gap-2 text-micro sm:grid-cols-4">
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">确认滞后 / 极值偏离</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {stats.avg_confirmation_lag_bars != null ? `${fmtNumber(stats.avg_confirmation_lag_bars, 1)} 根` : "—"} /{" "}
                {stats.avg_entry_vs_extremum_pct != null ? `${fmtNumber(stats.avg_entry_vs_extremum_pct, 2)}%` : "—"}
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">5 根 K 线扣费胜率 / 均值</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {stats.overall.win_rate_5b_pct != null ? `${stats.overall.win_rate_5b_pct.toFixed(0)}%` : "—"} ·{" "}
                <span
                  className={
                    (stats.overall.avg_net_ret_5b_pct ?? 0) >= 0 ? "text-positive" : "text-negative"
                  }
                >
                  {fmtOptPct(stats.overall.avg_net_ret_5b_pct)}
                </span>
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">10 根 K 线扣费胜率 / 均值</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {stats.overall.win_rate_10b_pct != null ? `${stats.overall.win_rate_10b_pct.toFixed(0)}%` : "—"} ·{" "}
                <span
                  className={
                    (stats.overall.avg_net_ret_10b_pct ?? 0) >= 0 ? "text-positive" : "text-negative"
                  }
                >
                  {fmtOptPct(stats.overall.avg_net_ret_10b_pct)}
                </span>
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">先达 2R 盈亏比占比</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {stats.overall.hit_2r_before_stop_pct != null
                  ? `${stats.overall.hit_2r_before_stop_pct.toFixed(0)}%`
                  : "—"}
              </div>
            </div>
          </div>

          {codeRows.length > 0 ? (
            <TableWrap>
              <thead>
                <tr>
                  <Th>信号类型</Th>
                  <Th align="right">样本数</Th>
                  <Th align="right">5K 净均值</Th>
                  <Th align="right">10K 净均值</Th>
                  <Th align="right">20K 净均值</Th>
                  <Th align="right">平均顺向 MFE</Th>
                  <Th align="right">平均逆向 MAE</Th>
                </tr>
              </thead>
              <tbody>
                {codeRows.map(([code, b]) => (
                  <tr key={code} className="border-t border-line/60">
                    <Td>
                      <Badge tone={code.endsWith("B") ? "positive" : "negative"}>{code}</Badge>
                      {b.small_sample ? (
                        <span className="ml-1.5 text-nano text-muted">小样本</span>
                      ) : null}
                    </Td>
                    <Td align="right" className="num text-inkSoft">
                      {b.settled_count}
                    </Td>
                    <Td
                      align="right"
                      className={clsx(
                        "num",
                        (b.avg_net_ret_5b_pct ?? 0) >= 0 ? "text-positive" : "text-negative",
                      )}
                    >
                      {fmtOptPct(b.avg_net_ret_5b_pct)}
                    </Td>
                    <Td
                      align="right"
                      className={clsx(
                        "num",
                        (b.avg_net_ret_10b_pct ?? 0) >= 0 ? "text-positive" : "text-negative",
                      )}
                    >
                      {fmtOptPct(b.avg_net_ret_10b_pct)}
                    </Td>
                    <Td
                      align="right"
                      className={clsx(
                        "num",
                        (b.avg_net_ret_20b_pct ?? 0) >= 0 ? "text-positive" : "text-negative",
                      )}
                    >
                      {fmtOptPct(b.avg_net_ret_20b_pct)}
                    </Td>
                    <Td align="right" className="num text-positive">
                      {fmtOptPct(b.mean_mfe_pct)}
                    </Td>
                    <Td align="right" className="num text-negative">
                      {b.mean_mae_pct != null ? `-${Math.abs(b.mean_mae_pct).toFixed(2)}%` : "—"}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          ) : null}
        </div>
      )}
    </Card>
  );
}

export default function TrendWorkbenchPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化 K 线趋势工作台…" rows={6} />}>
      <TrendWorkbenchInner />
    </Suspense>
  );
}
