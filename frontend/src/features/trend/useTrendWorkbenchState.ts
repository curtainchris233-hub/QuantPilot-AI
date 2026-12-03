"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { Time } from "lightweight-charts";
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
  type TrendAlertItem,
  type TrendAlertsResponse,
  type TrendAnalysisResponse,
  type WatchlistTrendSummary,
} from "@/lib/api";
import {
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
import type { ChanlunLayerToggles } from "@/components/ChanlunChart";
import { useToast } from "@/components/motion";
import { INTERVAL_OPTIONS, type LeftTab } from "./trendHelpers";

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

  const [cutoffIndex, setCutoffIndex] = useState<number | null>(null);
  const [sliderDraft, setSliderDraft] = useState<number | null>(null);
  const [playing, setPlaying] = useState<boolean>(false);
  const [revealOutcome, setRevealOutcome] = useState<boolean>(false);

  const [layers, setLayers] = useState<ChanlunLayerToggles>({
    fractals: false,
    strokes: true,
    segments: false,
    zhongshu: true,
    signals: true,
    pending: false,
    planZones: true,
  });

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

  const matchedAnalysis = useMemo(() => guardSymbolIdentity(symbol, analysis), [analysis, symbol]);
  const isReplayActive = Boolean(matchedAnalysis?.replay.is_replay && cutoffIndex !== null);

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
    loadAnalysis({ silent: matchedAnalysis !== null });
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadAnalysis]);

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
      setSearchErr(
        check.reason || "请输入有效的股票或加密资产代码（如 NVDA / 0700.HK / 600519.SH / BTC-USDT）",
      );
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

  return {
    canAccessPrivate,
    canMutateLocalResearch,
    symbol,
    searchInput,
    setSearchInput,
    searchErr,
    setSearchErr,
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
    nextLoginUrl,
    selectedIndicatorRef,
    setSelectedIndicatorRef,
    showLedgerSignals,
    setShowLedgerSignals,
    indicatorLibQuery,
    customIndicatorsQuery,
    indicatorOverlayQuery,
    symbolLedgerSignalsQuery,
    inWatchlist,
    unreadCount,
    ccy,
    confirmedStrokeCount,
    reversedSignals,
    loadAnalysis,
    loadRadarAndAlerts,
    selectSymbol,
    handleSearchSubmit,
    handleIntervalChange,
    toggleLayer,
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
