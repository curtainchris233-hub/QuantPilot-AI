"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { Time } from "lightweight-charts";
import {
  ApiError,
  addWatchlistItem,
  fetchBars,
  fetchBatchQuotes,
  fetchBrokerAccounts,
  fetchEngineFormalSignals,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchMarketNews,
  fetchQuote,
  fetchScore,
  fetchTrendAlerts,
  fetchTrendAnalysis,
  fetchWatchlistTrendSummary,
  markTrendAlertsRead,
  previewEngineIndicator,
  removeWatchlistItem,
  scanWatchlistTrends,
  submitOrderIntent,
  type Bar,
  type BrokerAccountItem,
  type ChanlunPreset,
  type ChanlunSignal,
  type MarketNewsResponse,
  type Quote,
  type ScoreResult,
  type TrendAlertItem,
  type TrendAlertsResponse,
  type TrendAnalysisResponse,
  type WatchlistTrendSummary,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  getLastSymbol,
  inferCurrencyFromSymbol,
  isValidNavigableSymbol,
  labelOrderStatus,
  normalizeSymbolInput,
  rememberSymbolGlobal as rememberSymbol,
} from "@/lib/format";
import { guardSymbolIdentity, queryKeys } from "@/lib/queryClient";
import { evaluateReplayOrderLock } from "@/lib/syncConflict";
import { useViewer } from "@/lib/viewer";
import type {
  ChanlunLayerToggles,
  ChanlunMainOverlayToggles,
  ChanlunSubPaneMode,
} from "@/components/ChanlunChart";
import { useToast } from "@/components/motion";
import {
  INTERVAL_OPTIONS,
  computeForwardPerformance,
  computeKeyLevels,
  computeMomentumSnapshot,
  type LeftTab,
} from "./trendHelpers";

/** 底部三页签：交易信号 / 指标详情 / 历史复盘（与设计稿一致）。 */
export type TrendBottomTab = "signals" | "indicator" | "replay";

/** 自选股列表行（价格与涨跌幅来自真实批量行情，走势线来自真实日线收盘）。 */
export type WatchRow = {
  symbol: string;
  name: string;
  market?: string | null;
  price: number | null;
  changePct: number | null;
  spark: (number | null)[];
  qualityStatus?: string | null;
};

function normalizeIntervalKey(value?: string | null): string {
  const s = (value || "").trim().toLowerCase();
  if (s === "1h") return "60m";
  if (s === "240m") return "4h";
  if (s === "day") return "1d";
  if (s === "week") return "1wk";
  return s;
}

export function useTrendWorkbenchState() {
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
  const isCloudStatic = process.env.NEXT_PUBLIC_RUNTIME_MODE === "cloud";

  const [symbol, setSymbol] = useState<string>(() =>
    !isCloudStatic && rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "NVDA",
  );

  const [interval, setIntervalState] = useState<string>("1d");
  const [linkedMtf, setLinkedMtf] = useState<boolean>(false);
  const [linkedCrosshairTime, setLinkedCrosshairTime] = useState<Time | null>(null);
  const [preset, setPreset] = useState<ChanlunPreset>("practical");
  const [maFilter, setMaFilter] = useState<boolean>(false);
  const [allowShort, setAllowShort] = useState<boolean>(false);

  const [cutoffIndex, setCutoffIndex] = useState<number | null>(null);
  const [sliderDraft, setSliderDraft] = useState<number | null>(null);
  const [playing, setPlaying] = useState<boolean>(false);
  const [revealOutcome, setRevealOutcome] = useState<boolean>(false);

  // 主图默认只画设计稿要求的要素（K 线 + 均线 + 买卖点 + 入场/风控带）；
  // 分型/笔/中枢/预判线/线段都保留，一键在「画线」面板打开。
  const [layers, setLayers] = useState<ChanlunLayerToggles>({
    fractals: false,
    strokes: false,
    segments: false,
    zhongshu: false,
    signals: true,
    pending: false,
    planZones: false,
  });
  const [mainOverlays, setMainOverlays] = useState<ChanlunMainOverlayToggles>({
    ma: true,
    ema: false,
    boll: false,
  });
  const [chartSubPane, setChartSubPane] = useState<ChanlunSubPaneMode>("volume");
  const toggleMainOverlay = useCallback((key: keyof ChanlunMainOverlayToggles) => {
    setMainOverlays((prev) => ({ ...prev, [key]: !prev[key] }));
  }, []);

  const [analysis, setAnalysis] = useState<TrendAnalysisResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const [leftTab, setLeftTab] = useState<LeftTab>("radar");
  const [radar, setRadar] = useState<WatchlistTrendSummary | null>(null);
  const [radarLoading, setRadarLoading] = useState<boolean>(false);
  const [radarErr, setRadarErr] = useState<string | null>(null);
  const [scanning, setScanning] = useState<boolean>(false);

  const [alertsData, setAlertsData] = useState<TrendAlertsResponse | null>(null);
  const [alertsLoading, setAlertsLoading] = useState<boolean>(false);
  const [watchPending, setWatchPending] = useState<boolean>(false);

  // 界面层（抽屉 / 浮层面板）
  const [bottomTab, setBottomTab] = useState<TrendBottomTab>("signals");
  const [indicatorPanelOpen, setIndicatorPanelOpen] = useState<boolean>(false);
  const [drawPanelOpen, setDrawPanelOpen] = useState<boolean>(false);
  const [planDrawerOpen, setPlanDrawerOpen] = useState<boolean>(false);
  const [alertsDrawerOpen, setAlertsDrawerOpen] = useState<boolean>(false);
  const [scorecardDrawerOpen, setScorecardDrawerOpen] = useState<boolean>(false);
  const [analysisDrawerOpen, setAnalysisDrawerOpen] = useState<boolean>(false);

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

  /**
   * 单源一致性守卫：只有「当前标的 + 当前周期」都匹配的分析结果才允许上屏。
   * 旧请求即使晚到（abort 失败 / 已 resolved）也会被 reqSeq + 本守卫双重挡掉，
   * 因此不会出现「切了周期还看到上一周期数据」或「旧标的覆盖新标的」。
   */
  const matchedAnalysis = useMemo(() => {
    const guarded = guardSymbolIdentity(symbol, analysis);
    if (!guarded) return null;
    const responseInterval = normalizeIntervalKey(
      guarded.requested_interval || guarded.effective_interval,
    );
    if (responseInterval && responseInterval !== normalizeIntervalKey(interval)) return null;
    return guarded;
  }, [analysis, symbol, interval]);

  const isReplayActive = Boolean(
    matchedAnalysis?.replay.is_replay && cutoffIndex !== null,
  );

  const companionSpec = useMemo(() => {
    if (interval === "1d") return { id: "4h", label: "4小时", period: "180d" };
    if (interval === "4h" || interval === "240m") return { id: "60m", label: "1小时", period: "60d" };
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

  useEffect(() => {
    const resolved = rawQuerySym ? normalizeSymbolInput(rawQuerySym) : getLastSymbol("NVDA");
    if (resolved && resolved !== symbol) {
      setAnalysis(null);
      setLoading(true);
      setSymbol(resolved);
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
      .catch(() => {});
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
        toast({
          tone: "danger",
          title: "硬风控已拦截",
          description: res.risk_evaluation?.summary || res.order.reject_reason || undefined,
        });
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
    const pendingQuerySym = rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "";
    if (pendingQuerySym && pendingQuerySym !== symbol) return;
    loadAnalysis({ silent: matchedAnalysis !== null });
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadAnalysis, rawQuerySym]);

  const loadRadarAndAlerts = useCallback(
    async (refreshRadar = false) => {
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
    },
    [canAccessPrivate],
  );

  useEffect(() => {
    if (viewerReady) loadRadarAndAlerts(false);
  }, [viewerReady, loadRadarAndAlerts]);

  const [selectedIndicatorRef, setSelectedIndicatorRef] = useState<string>("");
  const [showLedgerSignals, setShowLedgerSignals] = useState<boolean>(false);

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
      selectedIndicatorRef.startsWith("src:") ? customIndicatorsQuery.dataUpdatedAt : 0,
    ],
    enabled: Boolean(
      selectedIndicatorRef && matchedAnalysis && matchedAnalysis.chanlun.bars.length >= 25,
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
        if (!found) {
          throw new Error("自定义指标不存在，或指标库尚未加载完成。");
        }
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

  /* ------------------------------------------------------------------ */
  /* 表头与右栏的真实数据源（全部按当前标的查询，切换标的即换 key）        */
  /* ------------------------------------------------------------------ */

  const quoteQuery = useQuery({
    queryKey: ["trend", "quote", symbol],
    queryFn: ({ signal }) => fetchQuote(symbol, false, { signal }),
    enabled: Boolean(symbol),
    staleTime: 30_000,
    refetchInterval: 60_000,
    retry: 0,
  });

  const scoreQuery = useQuery({
    queryKey: ["trend", "score", symbol],
    queryFn: ({ signal }) => fetchScore(symbol, { signal }),
    enabled: Boolean(symbol),
    staleTime: 300_000,
    retry: 0,
  });

  const newsQuery = useQuery({
    queryKey: ["trend", "news", symbol],
    queryFn: ({ signal }) => fetchMarketNews({ symbol, limit: 3, signal }),
    enabled: Boolean(symbol),
    staleTime: 180_000,
    retry: 0,
  });

  const watchSymbols = useMemo(() => {
    if (canAccessPrivate && radar?.items?.length) {
      return radar.items.slice(0, 30).map((item) => item.symbol);
    }
    return POPULAR_SYMBOLS.slice(0, 12).map((item) => item.symbol);
  }, [canAccessPrivate, radar]);

  const watchQuotesQuery = useQuery({
    queryKey: ["trend", "watch-quotes", watchSymbols.join(",")],
    queryFn: ({ signal }) => fetchBatchQuotes(watchSymbols, { signal }),
    enabled: watchSymbols.length > 0,
    staleTime: 30_000,
    refetchInterval: 60_000,
    retry: 0,
  });

  const sparkSymbols = useMemo(() => watchSymbols.slice(0, 10), [watchSymbols]);
  const watchSparkQuery = useQuery({
    queryKey: ["trend", "watch-sparks", sparkSymbols.join(",")],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        sparkSymbols.map(async (sym) => {
          try {
            const bars: Bar[] = await fetchBars(sym, "1mo", "1d", { signal });
            const closes = (bars || [])
              .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null))
              .filter((v): v is number => v !== null);
            return [sym, closes] as const;
          } catch (err) {
            if (signal?.aborted) throw err;
            return [sym, [] as number[]] as const;
          }
        }),
      );
      return Object.fromEntries(entries) as Record<string, number[]>;
    },
    enabled: sparkSymbols.length > 0,
    staleTime: 300_000,
    retry: 0,
  });

  /* ------------------------------------------------------------------ */
  /* 派生指标：全部基于 matchedAnalysis 的真实 K 线，同一标的同一周期       */
  /* ------------------------------------------------------------------ */

  const bars = useMemo(() => matchedAnalysis?.chanlun.bars || [], [matchedAnalysis]);
  const replaySafe = matchedAnalysis?.replay ?? null;
  const planSafe = matchedAnalysis?.plan ?? null;
  const momentum = useMemo(() => computeMomentumSnapshot(bars), [bars]);
  const keyLevels = useMemo(
    () => computeKeyLevels(bars, momentum.ma.latest),
    [bars, momentum.ma.latest],
  );

  const ccy = inferCurrencyFromSymbol(
    matchedAnalysis?.canonical_symbol || symbol,
    matchedAnalysis?.currency,
  );

  const headerQuote = useMemo<{
    price: number | null;
    change: number | null;
    changePct: number | null;
    open: number | null;
    high: number | null;
    low: number | null;
    prevClose: number | null;
    volume: number | null;
    amount: number | null;
    source: string | null;
    asOf: string | null;
    fromQuote: boolean;
  }>(() => {
    const lastBar = bars.length > 0 ? bars[bars.length - 1] : null;
    const prevBar = bars.length > 1 ? bars[bars.length - 2] : null;
    if (isReplayActive) {
      // 回放截点视角：绝不用实时行情，避免泄露截点之后的信息
      return {
        price: matchedAnalysis?.replay.cutoff_close ?? lastBar?.close ?? null,
        change:
          lastBar && prevBar && Number.isFinite(lastBar.close) && Number.isFinite(prevBar.close)
            ? lastBar.close - prevBar.close
            : null,
        changePct: matchedAnalysis?.replay.cutoff_change_pct ?? null,
        open: lastBar?.open ?? null,
        high: lastBar?.high ?? null,
        low: lastBar?.low ?? null,
        prevClose: prevBar?.close ?? null,
        volume: lastBar?.volume ?? null,
        amount:
          typeof (lastBar as { amount?: number | null } | null)?.amount === "number"
            ? (lastBar as { amount?: number | null }).amount ?? null
            : null,
        source: "历史回放截点",
        asOf: matchedAnalysis?.replay.cutoff_label ?? null,
        fromQuote: false,
      };
    }
    const quote: Quote | undefined = quoteQuery.data;
    if (
      quote &&
      typeof quote.price === "number" &&
      Number.isFinite(quote.price) &&
      quote.symbol?.toUpperCase() === (matchedAnalysis?.canonical_symbol || symbol).toUpperCase()
    ) {
      return {
        price: quote.price,
        change: quote.change ?? null,
        changePct: quote.change_percent ?? null,
        open: quote.open ?? null,
        high: quote.high ?? null,
        low: quote.low ?? null,
        prevClose: quote.previous_close ?? null,
        volume: quote.volume ?? null,
        amount:
          typeof quote.amount === "number" && Number.isFinite(quote.amount) && quote.amount >= 0
            ? quote.amount
            : null,
        source: quote.source ?? null,
        asOf: quote.updated_at ?? null,
        fromQuote: true,
      };
    }
    return {
      price: lastBar?.close ?? null,
      change:
        lastBar && prevBar && Number.isFinite(lastBar.close) && Number.isFinite(prevBar.close)
          ? lastBar.close - prevBar.close
          : null,
      changePct: matchedAnalysis?.replay.cutoff_change_pct ?? null,
      open: lastBar?.open ?? null,
      high: lastBar?.high ?? null,
      low: lastBar?.low ?? null,
      prevClose: prevBar?.close ?? null,
      volume: lastBar?.volume ?? null,
      amount:
        typeof (lastBar as { amount?: number | null } | null)?.amount === "number"
          ? (lastBar as { amount?: number | null }).amount ?? null
          : null,
      source: matchedAnalysis?.data_quality.source ?? null,
      asOf: matchedAnalysis?.data_quality.fetched_at ?? null,
      fromQuote: false,
    };
  }, [bars, isReplayActive, matchedAnalysis, quoteQuery.data, symbol]);

  const signalRows = useMemo(() => {
    if (!matchedAnalysis) return [];
    return [...matchedAnalysis.chanlun.signals]
      .reverse()
      .filter((sig) => !isReplayActive || sig.bar_idx < bars.length)
      .map((sig: ChanlunSignal) => ({
        signal: sig,
        forward: computeForwardPerformance(bars, sig.bar_idx, sig.price, 10),
      }));
  }, [matchedAnalysis, bars, isReplayActive]);

  const riskScore = useMemo(() => {
    const s: ScoreResult | undefined = scoreQuery.data;
    if (!s || s.symbol?.toUpperCase() !== (matchedAnalysis?.canonical_symbol || symbol).toUpperCase()) {
      return null;
    }
    return typeof s.risk_score === "number" && Number.isFinite(s.risk_score) ? s.risk_score : null;
  }, [scoreQuery.data, matchedAnalysis, symbol]);

  const watchRows = useMemo<WatchRow[]>(() => {
    const quotes = Array.isArray(watchQuotesQuery.data) ? watchQuotesQuery.data : [];
    const quoteBySymbol = new Map<string, Quote>();
    for (const q of quotes) {
      if (q?.symbol) quoteBySymbol.set(q.symbol.toUpperCase(), q);
    }
    const sparks =
      watchSparkQuery.data && typeof watchSparkQuery.data === "object" ? watchSparkQuery.data : {};
    const base =
      canAccessPrivate && radar?.items?.length
        ? radar.items.map((item) => ({
            symbol: item.symbol,
            name: item.name,
            market: item.market,
            fallbackPrice: item.last_close ?? null,
          }))
        : POPULAR_SYMBOLS.slice(0, 12).map((item) => ({
            symbol: item.symbol,
            name: item.name,
            market: item.market,
            fallbackPrice: null as number | null,
          }));
    return base.map((row) => {
      const q = quoteBySymbol.get(row.symbol.toUpperCase());
      return {
        symbol: row.symbol,
        name: row.name,
        market: row.market,
        price: typeof q?.price === "number" ? q.price : row.fallbackPrice,
        changePct: typeof q?.change_percent === "number" ? q.change_percent : null,
        spark: sparks[row.symbol] || [],
        qualityStatus: q?.quality_status ?? null,
      };
    });
  }, [canAccessPrivate, radar, watchQuotesQuery.data, watchSparkQuery.data]);

  const nextLoginUrlValue = nextLoginUrl;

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
      setAnalysis((prev) => (prev?.canonical_symbol === clean ? prev : null));
      setLoading(true);
      setSendPanelOpen(false);
      setSendFeedback(null);
      setLiveConfirmOpen(false);
      setSymbol(clean);
      rememberSymbol(clean);
      router.replace(`/trend?symbol=${encodeURIComponent(clean)}`, { scroll: false });
    },
    [router],
  );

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
      setBottomTab("replay");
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
      router.push(nextLoginUrlValue);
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
        setAlertsDrawerOpen(true);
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
    setAlertsDrawerOpen(false);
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
      router.push(nextLoginUrlValue);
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
  const confirmedStrokeCount = useMemo(
    () => (matchedAnalysis ? matchedAnalysis.chanlun.strokes.filter((s) => s.confirmed).length : 0),
    [matchedAnalysis],
  );
  const reversedSignals = useMemo(
    () => (matchedAnalysis ? [...matchedAnalysis.chanlun.signals].reverse() : []),
    [matchedAnalysis],
  );

  const news: MarketNewsResponse | null = useMemo(() => {
    const data = newsQuery.data;
    if (!data) return null;
    if (data.symbol && data.symbol.toUpperCase() !== (matchedAnalysis?.canonical_symbol || symbol).toUpperCase()) {
      return null;
    }
    return data;
  }, [newsQuery.data, matchedAnalysis, symbol]);

  return {
    canAccessPrivate,
    canMutateLocalResearch,
    symbol,
    interval,
    linkedMtf,
    setLinkedMtf,
    linkedCrosshairTime,
    setLinkedCrosshairTime,
    preset,
    setPreset,
    maFilter,
    setMaFilter,
    allowShort,
    setAllowShort,
    cutoffIndex,
    sliderDraft,
    setSliderDraft,
    playing,
    setPlaying,
    revealOutcome,
    setRevealOutcome,
    layers,
    loading,
    refreshing,
    error,
    leftTab,
    setLeftTab,
    radar,
    radarLoading,
    radarErr,
    scanning,
    alertsData,
    alertsLoading,
    watchPending,
    brokerAccounts,
    sendPanelOpen,
    sendAccountId,
    setSendAccountId,
    sendQty,
    setSendQty,
    sendingIntent,
    liveConfirmOpen,
    setLiveConfirmOpen,
    sendFeedback,
    matchedAnalysis,
    isReplayActive,
    companionSpec,
    linkedMtfQuery,
    matchedLinkedAnalysis,
    selectedSendAccount,
    hasTradableAccount,
    nextLoginUrl: nextLoginUrlValue,
    selectedIndicatorRef,
    setSelectedIndicatorRef,
    showLedgerSignals,
    setShowLedgerSignals,
    indicatorLibQuery,
    customIndicatorsQuery,
    indicatorOverlayQuery,
    symbolLedgerSignalsQuery,
    quoteQuery,
    scoreQuery,
    newsQuery,
    watchQuotesQuery,
    watchSparkQuery,
    inWatchlist,
    unreadCount,
    ccy,
    confirmedStrokeCount,
    reversedSignals,
    // 新增派生数据（同一标的、同一周期的真实计算）
    bars,
    replaySafe,
    planSafe,
    momentum,
    keyLevels,
    headerQuote,
    signalRows,
    riskScore,
    watchRows,
    news,
    // 界面状态
    bottomTab,
    setBottomTab,
    indicatorPanelOpen,
    setIndicatorPanelOpen,
    drawPanelOpen,
    setDrawPanelOpen,
    planDrawerOpen,
    setPlanDrawerOpen,
    alertsDrawerOpen,
    setAlertsDrawerOpen,
    scorecardDrawerOpen,
    setScorecardDrawerOpen,
    analysisDrawerOpen,
    setAnalysisDrawerOpen,
    // 动作
    loadAnalysis,
    loadRadarAndAlerts,
    selectSymbol,
    handleIntervalChange,
    toggleLayer,
    mainOverlays,
    toggleMainOverlay,
    chartSubPane,
    setChartSubPane,
    enterReplay,
    exitReplay,
    stepReplay,
    handleJumpToScorecardCutoff,
    jumpBookmark,
    handleScanWatchlist,
    handleMarkAllRead,
    handleAlertClick,
    handleToggleWatch,
    handleOpenSendPlan,
    executeSendPlanToRiskQueue,
    handleSendFormSubmit,
  };
}

export type TrendWorkbenchState = ReturnType<typeof useTrendWorkbenchState>;
