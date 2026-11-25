"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  Activity,
  BellRing,
  BookOpenText,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  History,
  Layers,
  Pause,
  Play,
  Plus,
  Radar,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  SkipBack,
  SkipForward,
  Target,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchBrokerAccounts,
  fetchTrendAlerts,
  fetchTrendAnalysis,
  fetchWatchlistTrendSummary,
  markTrendAlertsRead,
  scanWatchlistTrends,
  submitOrderIntent,
  type BrokerAccountItem,
  type ChanlunSignal,
  type ReplayOutcome,
  type TimeframeStage,
  type TrendAlertItem,
  type TrendAlertsResponse,
  type TrendAnalysisResponse,
  type WatchlistTrendRadarItem,
  type WatchlistTrendSummary,
} from "@/lib/api";
import { ChanlunChart, type ChanlunLayerToggles } from "@/components/ChanlunChart";
import { rememberSymbol } from "@/components/Navbar";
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
  type PillTone,
  fmtMoney,
  fmtPct,
  formatDateTime,
} from "@/components/ui";

type LeftTab = "radar" | "alerts";

const INTERVAL_OPTIONS = [
  { id: "1wk", label: "周线", period: "5y" },
  { id: "1d", label: "日线", period: "1y" },
  { id: "60m", label: "60分钟", period: "60d" },
  { id: "1mo", label: "月线", period: "10y" },
] as const;

const LAYER_META: { key: keyof ChanlunLayerToggles; label: string; hint: string }[] = [
  { key: "fractals", label: "分型", hint: "包含处理后的顶底分型（顶▼/底▲）" },
  { key: "strokes", label: "笔(实/虚)", hint: "实战新笔：实线为已确认笔，虚线为未完成当下笔" },
  { key: "zhongshu", label: "中枢框", hint: "连续三笔重叠区间 [ZD, ZG] 矩形框与中枢级别演进" },
  { key: "signals", label: "买卖点", hint: "MACD 面积背驰与中枢离开回抽确认的 1/2/3 类买卖点" },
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
  const searchParams = useSearchParams();
  const urlSym = (searchParams.get("symbol") || "NVDA").trim().toUpperCase();

  const [symbol, setSymbol] = useState<string>(urlSym || "NVDA");
  const [searchInput, setSearchInput] = useState<string>(urlSym || "NVDA");
  const [searchErr, setSearchErr] = useState<string | null>(null);

  const [interval, setIntervalState] = useState<string>("1d");
  const [allowShort, setAllowShort] = useState<boolean>(false);

  // Replay controls (null = live latest bar)
  const [cutoffIndex, setCutoffIndex] = useState<number | null>(null);
  const [sliderDraft, setSliderDraft] = useState<number | null>(null);
  const [playing, setPlaying] = useState<boolean>(false);
  const [revealOutcome, setRevealOutcome] = useState<boolean>(false);

  // Chanlun visual layers
  const [layers, setLayers] = useState<ChanlunLayerToggles>({
    fractals: true,
    strokes: true,
    segments: false,
    zhongshu: true,
    signals: true,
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
  const [radarLoading, setRadarLoading] = useState<boolean>(true);
  const [radarErr, setRadarErr] = useState<string | null>(null);
  const [scanning, setScanning] = useState<boolean>(false);
  const [scanToast, setScanToast] = useState<string | null>(null);

  const [alertsData, setAlertsData] = useState<TrendAlertsResponse | null>(null);
  const [alertsLoading, setAlertsLoading] = useState<boolean>(false);
  const [watchAdding, setWatchAdding] = useState<boolean>(false);
  const [watchAddMsg, setWatchAddMsg] = useState<string | null>(null);

  // Quick-send Structural Plan -> Trading Hub RiskGuard Queue
  const [brokerAccounts, setBrokerAccounts] = useState<BrokerAccountItem[]>([]);
  const [sendPanelOpen, setSendPanelOpen] = useState<boolean>(false);
  const [sendAccountId, setSendAccountId] = useState<string>("");
  const [sendQty, setSendQty] = useState<string>("10");
  const [sendingIntent, setSendingIntent] = useState<boolean>(false);
  const [sendFeedback, setSendFeedback] = useState<{
    tone: "success" | "warn" | "danger" | "info";
    text: string;
  } | null>(null);

  const reqSeqRef = useRef(0);

  useEffect(() => {
    fetchBrokerAccounts()
      .then((res) => {
        setBrokerAccounts(res.accounts || []);
        if (res.accounts.length) {
          setSendAccountId((prev) => prev || String(res.accounts[0].id));
        }
      })
      .catch(() => {
        /* ignore offline */
      });
  }, []);

  const handleOpenSendPlan = () => {
    if (!analysis) return;
    setSendFeedback(null);
    const isCrypto = analysis.market === "crypto";
    const entryMid = analysis.plan.entry_zone
      ? (analysis.plan.entry_zone[0] + analysis.plan.entry_zone[1]) / 2
      : analysis.replay.cutoff_close;
    // Suggest a sensible conservative default quantity (~1% risk on $100k reference or 0.05 crypto)
    if (isCrypto) {
      const approx = entryMid > 0 ? Math.max(0.001, Number((5000 / entryMid).toFixed(4))) : 0.05;
      setSendQty(String(approx));
    } else {
      const sl = analysis.plan.stop_loss;
      const riskPerShare = sl && Math.abs(entryMid - sl) > 0 ? Math.abs(entryMid - sl) : entryMid * 0.05;
      const suggested = Math.max(1, Math.min(100, Math.floor(1000 / Math.max(riskPerShare, 0.01))));
      setSendQty(String(suggested));
    }
    setSendPanelOpen((o) => !o);
  };

  const handleSendPlanToRiskQueue = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!analysis) return;
    setSendingIntent(true);
    setSendFeedback(null);
    const side = analysis.plan.direction === "SHORT" ? "SELL" : "BUY";
    const limitPx = analysis.plan.entry_zone
      ? Number(((analysis.plan.entry_zone[0] + analysis.plan.entry_zone[1]) / 2).toFixed(4))
      : analysis.replay.cutoff_close;
    try {
      const res = await submitOrderIntent({
        account_id: sendAccountId ? Number(sendAccountId) : undefined,
        symbol: analysis.canonical_symbol,
        side,
        order_type: "LIMIT",
        quantity: Number(sendQty),
        limit_price: limitPx,
        reference_price: analysis.replay.cutoff_close,
        stop_loss_price: analysis.plan.stop_loss,
        take_profit_price: analysis.plan.target_1,
        currency: analysis.currency,
        source: "TREND_PLAN",
        strategy_id: `chanlun_${analysis.effective_interval}`,
        note: `${analysis.resonance.verdict_label} · ${analysis.plan.action_label}`,
      });
      const st = res.order.status;
      if (st === "RISK_REJECTED") {
        setSendFeedback({
          tone: "danger",
          text: `硬风控已拦截：${res.risk_evaluation?.summary || res.order.reject_reason}`,
        });
      } else if (st === "PENDING_CONFIRM") {
        setSendFeedback({
          tone: "warn",
          text: "已通过硬风控初审，并进入「自动交易中心 → 待人工确认队列」。",
        });
      } else if (st === "FILLED" || st === "SUBMITTED") {
        setSendFeedback({
          tone: "success",
          text: `硬风控通过并已路由（状态：${st}，委托号：${res.order.broker_order_id || res.order.client_order_id}）。`,
        });
      } else {
        setSendFeedback({
          tone: "danger",
          text: `执行状态 ${st}：${res.order.reject_reason || "请前往自动交易中心查看审计详情。"}`,
        });
      }
    } catch (err) {
      setSendFeedback({ tone: "danger", text: (err as ApiError).message || "送入交易队列失败" });
    } finally {
      setSendingIntent(false);
    }
  };

  // Sync URL ?symbol= changes
  useEffect(() => {
    if (urlSym && urlSym !== symbol) {
      setSymbol(urlSym);
      setSearchInput(urlSym);
      setCutoffIndex(null);
      setSliderDraft(null);
      setPlaying(false);
      setRevealOutcome(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlSym]);

  const activePeriod = useMemo(
    () => INTERVAL_OPTIONS.find((o) => o.id === interval)?.period || "1y",
    [interval],
  );

  const loadAnalysis = useCallback(
    async (opts?: { forceRefresh?: boolean; silent?: boolean }) => {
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
          refresh: Boolean(opts?.forceRefresh),
        });
        if (seq !== reqSeqRef.current) return;
        setAnalysis(res);
        rememberSymbol(res.canonical_symbol);
        if (cutoffIndex !== null) {
          setSliderDraft(res.replay.cutoff_index);
        }
      } catch (e) {
        if (seq !== reqSeqRef.current) return;
        setError((e as ApiError).message || "加载 K 线趋势结构失败");
      } finally {
        if (seq === reqSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [symbol, interval, activePeriod, cutoffIndex, allowShort, revealOutcome],
  );

  useEffect(() => {
    loadAnalysis({ silent: analysis !== null && analysis.symbol === symbol });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadAnalysis]);

  const loadRadarAndAlerts = useCallback(async (refreshRadar = false) => {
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
  }, []);

  useEffect(() => {
    loadRadarAndAlerts(false);
  }, [loadRadarAndAlerts]);

  // Auto-play timer for Historical Replay
  const totalBars = analysis?.replay.total_bars ?? 0;
  useEffect(() => {
    if (!playing || cutoffIndex === null || totalBars <= 10) return;
    if (cutoffIndex >= totalBars - 1) {
      setPlaying(false);
      return;
    }
    const id = window.setInterval(() => {
      setCutoffIndex((prev) => {
        if (prev === null) return null;
        if (prev + 1 >= totalBars - 1) {
          setPlaying(false);
          return totalBars - 1;
        }
        return prev + 1;
      });
    }, 950);
    return () => window.clearInterval(id);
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
      const clean = nextSym.trim().toUpperCase();
      if (!clean) return;
      setPlaying(false);
      setCutoffIndex(null);
      setSliderDraft(null);
      setRevealOutcome(false);
      setWatchAddMsg(null);
      setSymbol(clean);
      setSearchInput(clean);
      rememberSymbol(clean);
      router.replace(`/trend?symbol=${encodeURIComponent(clean)}`, { scroll: false });
    },
    [router],
  );

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = searchInput.trim().toUpperCase();
    if (!clean) {
      setSearchErr("请输入股票代码（如 NVDA / 0700.HK / 600519.SH）");
      return;
    }
    if (!/^[A-Z0-9.^-]{1,16}$/.test(clean)) {
      setSearchErr("代码格式不正确，支持美股、港股（.HK）与 A 股（6 位代码/.SH/.SZ/.BJ）");
      return;
    }
    setSearchErr(null);
    selectSymbol(clean);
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

  const enterReplay = (targetIdx?: number) => {
    if (!analysis) return;
    const total = analysis.replay.total_bars;
    if (total < 12) return;
    const bookmarks = analysis.replay.signal_bookmarks;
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
  };

  const exitReplay = () => {
    setPlaying(false);
    setRevealOutcome(false);
    setSliderDraft(null);
    setCutoffIndex(null);
  };

  const stepReplay = (delta: number) => {
    if (!analysis) return;
    const total = analysis.replay.total_bars;
    const base = cutoffIndex ?? total - 1;
    const next = Math.max(10, Math.min(base + delta, total - 1));
    setPlaying(false);
    setSliderDraft(next);
    setCutoffIndex(next);
  };

  const jumpBookmark = (dir: -1 | 1) => {
    if (!analysis) return;
    const bookmarks = analysis.replay.signal_bookmarks;
    if (!bookmarks.length) return;
    const cur = cutoffIndex ?? analysis.replay.total_bars - 1;
    if (dir < 0) {
      const prev = [...bookmarks].reverse().find((b) => b.bar_idx < cur && b.bar_idx >= 10);
      if (prev) enterReplay(prev.bar_idx);
    } else {
      const next = bookmarks.find((b) => b.bar_idx > cur);
      if (next) {
        if (next.bar_idx >= analysis.replay.total_bars - 1) {
          exitReplay();
        } else {
          enterReplay(next.bar_idx);
        }
      }
    }
  };

  const handleScanWatchlist = async () => {
    setScanning(true);
    setScanToast(null);
    try {
      const res = await scanWatchlistTrends(true);
      setRadar(res);
      const al = await fetchTrendAlerts(false, 40);
      setAlertsData(al);
      if (res.new_alerts_count > 0) {
        setScanToast(`发现 ${res.new_alerts_count} 条新结构变化提醒！`);
        setLeftTab("alerts");
      } else {
        setScanToast("监测完成：自选结构暂无新变化，保持安静不打扰。");
      }
    } catch (e) {
      setScanToast((e as ApiError).message || "扫描自选失败");
    } finally {
      setScanning(false);
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await markTrendAlertsRead({ all: true });
      const al = await fetchTrendAlerts(false, 40);
      setAlertsData(al);
      setRadar((prev) => (prev ? { ...prev, unread_alerts_count: 0 } : prev));
    } catch {
      /* ignore */
    }
  };

  const handleAlertClick = async (item: TrendAlertItem) => {
    selectSymbol(item.symbol);
    if (!item.is_read) {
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
    if (!radar || !analysis) return false;
    return radar.items.some((i) => i.symbol === analysis.canonical_symbol);
  }, [radar, analysis]);

  const handleQuickAddWatch = async () => {
    const target = analysis?.canonical_symbol || symbol;
    setWatchAdding(true);
    setWatchAddMsg(null);
    try {
      await addWatchlistItem({ symbol: target });
      setWatchAddMsg(`已将 ${target} 加入自选监测`);
      await loadRadarAndAlerts(false);
    } catch (e) {
      setWatchAddMsg((e as ApiError).message || "加入自选失败");
    } finally {
      setWatchAdding(false);
    }
  };

  const unreadCount = alertsData?.unread_count ?? radar?.unread_alerts_count ?? 0;
  const ccy = analysis?.currency || "USD";
  const isReplayActive = Boolean(analysis?.replay.is_replay && cutoffIndex !== null);
  const confirmedStrokeCount = useMemo(
    () => (analysis ? analysis.chanlun.strokes.filter((s) => s.confirmed).length : 0),
    [analysis],
  );
  const reversedSignals = useMemo(
    () => (analysis ? [...analysis.chanlun.signals].reverse() : []),
    [analysis],
  );

  return (
    <div className="space-y-3">
      {/* ------------------------------------------------ Page Header */}
      <PageHead
        title="K 线趋势工作台"
        subtitle="缠论分型/笔/线段/中枢自动画线 · 三周期多空阶段共振 · 入场触发与止损止盈 · 零未来函数历史回放 · 自选新变化提醒"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              href={`/stock/${encodeURIComponent(analysis?.canonical_symbol || symbol)}`}
            >
              <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
              个股与三维评分
            </Button>
            <Button
              variant="secondary"
              size="sm"
              href={`/research?symbol=${encodeURIComponent(analysis?.canonical_symbol || symbol)}`}
            >
              <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
              AI 证据链研报
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => loadAnalysis({ forceRefresh: true })}
              loading={refreshing}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden />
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
            className="flex min-w-0 flex-1 items-center gap-2 lg:max-w-md"
            role="search"
          >
            <div className="relative min-w-0 flex-1">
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
                placeholder="输入代码看缠论结构（NVDA / 0700.HK / 600519.SH / BTC-USDT）"
                autoComplete="off"
                spellCheck={false}
                className="h-9 w-full rounded-control border border-lineStrong bg-white pl-8 pr-3 text-label uppercase text-ink placeholder:normal-case placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
              />
            </div>
            <Button type="submit" variant="primary" size="sm">
              切换标的
            </Button>
            {!inWatchlist && analysis ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={handleQuickAddWatch}
                loading={watchAdding}
                title="加入自选监测池，后续出现新买卖点或中枢突破才提醒"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden />
                自选监测
              </Button>
            ) : null}
          </form>

          {analysis ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-micro">
              <div className="flex items-baseline gap-1.5">
                <span className="num text-lead font-semibold text-ink">
                  {analysis.canonical_symbol}
                </span>
                <span className="max-w-[160px] truncate text-label text-muted">
                  {analysis.name}
                </span>
              </div>
              <div className="flex items-baseline gap-1.5">
                <span className="num text-h3 font-semibold text-ink">
                  {fmtMoney(analysis.replay.cutoff_close, 2, ccy)}
                </span>
                <DeltaText value={analysis.replay.cutoff_change_pct} />
              </div>
              <Pill tone={stanceTone(analysis.resonance.stance)}>
                {analysis.resonance.verdict_label}
              </Pill>
              {isReplayActive ? (
                <Pill tone="caution" title="当前处于零未来函数历史回放截断视角">
                  回放截点 · {analysis.replay.cutoff_label}
                </Pill>
              ) : (
                <QualityBadge
                  quality={analysis.data_quality.quality_status}
                  asOf={analysis.data_quality.fetched_at}
                />
              )}
            </div>
          ) : null}
        </div>
        {searchErr ? (
          <div className="border-t border-line px-3 py-1.5 text-micro text-negative" role="alert">
            {searchErr}
          </div>
        ) : null}
        {watchAddMsg ? (
          <div className="border-t border-line bg-panelAlt px-3 py-1.5 text-micro text-accent">
            {watchAddMsg}
          </div>
        ) : null}
      </Card>

      {/* ------------------------------------------------ 3-Column Workbench */}
      <div className="grid gap-3 xl:grid-cols-[288px_minmax(0,1fr)_336px] xl:items-start">
        {/* ======================== LEFT COLUMN: Watchlist Radar & Delta Alerts */}
        <aside className="order-3 space-y-3 xl:order-1 xl:sticky xl:top-4">
          <Card>
            <div className="flex items-center justify-between gap-1 border-b border-line p-2">
              <div
                className="grid flex-1 grid-cols-2 gap-1 rounded-control bg-canvas p-0.5"
                role="tablist"
                aria-label="自选趋势监测与提醒"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={leftTab === "radar"}
                  onClick={() => setLeftTab("radar")}
                  className={clsx(
                    "flex items-center justify-center gap-1 rounded px-2 py-1 text-micro font-medium transition-colors",
                    leftTab === "radar"
                      ? "bg-white text-ink shadow-sm"
                      : "text-muted hover:text-ink",
                  )}
                >
                  <Radar className="h-3.5 w-3.5 text-accent" aria-hidden />
                  自选雷达
                  {radar ? <span className="num text-nano text-muted">({radar.count})</span> : null}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={leftTab === "alerts"}
                  onClick={() => setLeftTab("alerts")}
                  className={clsx(
                    "flex items-center justify-center gap-1 rounded px-2 py-1 text-micro font-medium transition-colors",
                    leftTab === "alerts"
                      ? "bg-white text-ink shadow-sm"
                      : "text-muted hover:text-ink",
                  )}
                >
                  <BellRing className="h-3.5 w-3.5 text-accent" aria-hidden />
                  新变化
                  {unreadCount > 0 ? (
                    <span className="num rounded-full bg-negative px-1.5 py-0 text-nano font-semibold text-white">
                      {unreadCount}
                    </span>
                  ) : null}
                </button>
              </div>
            </div>

            {/* Action bar inside Left Column */}
            <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-line bg-panelAlt px-2.5 py-1.5 text-nano text-muted">
              <span>仅结构新变化才提醒</span>
              <div className="flex items-center gap-1">
                {leftTab === "alerts" && unreadCount > 0 ? (
                  <button
                    type="button"
                    onClick={handleMarkAllRead}
                    className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-nano font-medium text-inkSoft hover:bg-canvas hover:text-ink"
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

            {scanToast ? (
              <div className="border-b border-line bg-accentSoft/45 px-2.5 py-1.5 text-nano text-inkSoft">
                {scanToast}
              </div>
            ) : null}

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
                    const active = item.symbol === (analysis?.canonical_symbol || symbol);
                    const sig = item.latest_signal;
                    return (
                      <li key={item.symbol}>
                        <button
                          type="button"
                          onClick={() => selectSymbol(item.symbol)}
                          className={clsx(
                            "w-full px-3 py-2.5 text-left transition-colors",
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
                            {sig ? (
                              <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>
                                {sig.code}
                              </Badge>
                            ) : null}
                          </div>

                          <div className="mt-1 flex items-center justify-between text-nano text-muted">
                            <span>{item.plan_action_label || "观察结构"}</span>
                            <span className="num font-medium text-inkSoft">
                              {item.last_close !== null && item.last_close !== undefined
                                ? fmtMoney(item.last_close, 2, item.currency)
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
                          "w-full px-3 py-2.5 text-left transition-colors hover:bg-panelAlt",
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
                            <Pill tone={severityTone(al.severity)}>{al.change_type}</Pill>
                          </div>
                          <span className="num text-nano text-muted">
                            {formatDateTime(al.created_at)}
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
          </Card>
        </aside>

        {/* ======================== CENTER STAGE: Chanlun Chart + Historical Replay */}
        <div className="order-1 min-w-0 space-y-3 xl:order-2">
          <Card>
            {/* Chart Toolbar: Timeframes + Layer Toggles */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <div
                  className="inline-flex items-center rounded-control border border-lineStrong bg-canvas p-0.5"
                  role="tablist"
                  aria-label="K 线周期切换"
                >
                  {INTERVAL_OPTIONS.map((opt) => {
                    const active = interval === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => handleIntervalChange(opt.id)}
                        className={clsx(
                          "rounded px-2.5 py-1 text-micro font-medium transition-colors",
                          active
                            ? "bg-accent text-white shadow-sm"
                            : "text-inkSoft hover:bg-white hover:text-ink",
                        )}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>

                {analysis ? (
                  <span className="num text-nano text-muted">
                    确认笔 {confirmedStrokeCount} · 中枢 {analysis.chanlun.zhongshu.length} · 信号{" "}
                    {analysis.chanlun.signals.length}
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
                        "rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                        on
                          ? "border-accent/40 bg-accentSoft text-accentStrong"
                          : "border-line bg-white text-muted hover:text-ink",
                      )}
                    >
                      {l.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {analysis?.degraded_interval_note ? (
              <div className="border-b border-line px-3 py-2">
                <Notice tone="info">{analysis.degraded_interval_note}</Notice>
              </div>
            ) : null}

            {loading && !analysis ? (
              <LoadingBlock label={`正在计算 ${symbol} 缠论分型/笔/中枢与三周期共振…`} rows={8} />
            ) : error ? (
              <ErrorBlock
                title="趋势结构计算失败"
                message={error}
                onRetry={() => loadAnalysis({ forceRefresh: true })}
              />
            ) : analysis ? (
              <div className="p-2.5">
                <ChanlunChart
                  bars={analysis.chanlun.bars}
                  ghostFutureBars={analysis.replay.ghost_future_bars}
                  fractals={analysis.chanlun.fractals}
                  strokes={analysis.chanlun.strokes}
                  segments={analysis.chanlun.segments}
                  zhongshu={analysis.chanlun.zhongshu}
                  signals={analysis.chanlun.signals}
                  plan={analysis.plan}
                  layers={layers}
                  currency={ccy}
                  isIntraday={analysis.effective_interval === "60m"}
                  height={420}
                />
              </div>
            ) : null}
          </Card>

          {/* Historical Replay Verification Deck */}
          {analysis ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <History className="h-4 w-4 text-accent" aria-hidden />
                    历史回放检验台 · 「当时到底能不能看出来？」
                  </span>
                }
                description="严格以截断切片 bars[:cutoff+1] 重算缠论笔/中枢、高周期共振与入场风控计划，杜绝任何事后诸葛亮重绘。"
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
                      disabled={analysis.replay.total_bars < 15}
                    >
                      <History className="h-3.5 w-3.5" aria-hidden />
                      进入历史回放
                    </Button>
                  )
                }
              />

              {/* Quick Signal Bookmarks */}
              {analysis.replay.signal_bookmarks.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-3 py-2 text-nano">
                  <span className="text-muted">一键穿越至历史买卖点：</span>
                  {analysis.replay.signal_bookmarks.slice(-6).map((bm) => {
                    const selected = isReplayActive && analysis.replay.cutoff_index === bm.bar_idx;
                    return (
                      <button
                        key={`${bm.code}-${bm.bar_idx}`}
                        type="button"
                        onClick={() => enterReplay(bm.bar_idx)}
                        className={clsx(
                          "num inline-flex items-center gap-1 rounded border px-2 py-0.5 font-medium transition-colors",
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

              {isReplayActive ? (
                <div className="space-y-2.5 border-t border-line bg-panelAlt/60 px-3 py-3">
                  {/* Readout + Slider */}
                  <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="accent">
                        截点 #{analysis.replay.cutoff_index + 1} / {analysis.replay.total_bars}
                      </Badge>
                      <span className="num font-semibold text-ink">
                        {analysis.replay.cutoff_label}
                      </span>
                      <span className="num text-inkSoft">
                        收盘 {fmtMoney(analysis.replay.cutoff_close, 2, ccy)}
                      </span>
                    </div>
                    <span className="num text-nano text-muted">
                      截点后还有 {analysis.replay.remaining_future_bars} 根未知 K 线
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
                      max={Math.max(10, analysis.replay.total_bars - 2)}
                      value={sliderDraft ?? analysis.replay.cutoff_index}
                      onChange={(e) => {
                        setPlaying(false);
                        setSliderDraft(Number(e.target.value));
                      }}
                      className="h-1.5 w-full cursor-pointer accent-accent"
                    />
                  </div>

                  {/* Transport Controls */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => jumpBookmark(-1)}
                        title="跳至前一个缠论买卖点"
                      >
                        <SkipBack className="h-3.5 w-3.5" aria-hidden />
                        上一信号
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => stepReplay(-1)}>
                        <ChevronLeft className="h-3.5 w-3.5" aria-hidden />
                        退一根
                      </Button>
                      <Button
                        size="sm"
                        variant={playing ? "caution" === "caution" ? "secondary" : "primary" : "primary"}
                        onClick={() => setPlaying((p) => !p)}
                      >
                        {playing ? (
                          <>
                            <Pause className="h-3.5 w-3.5" aria-hidden />
                            暂停推演
                          </>
                        ) : (
                          <>
                            <Play className="h-3.5 w-3.5" aria-hidden />
                            逐根推演
                          </>
                        )}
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
                    >
                      {revealOutcome ? (
                        <>
                          <EyeOff className="h-3.5 w-3.5" aria-hidden />
                          隐藏后续走势
                        </>
                      ) : (
                        <>
                          <Eye className="h-3.5 w-3.5" aria-hidden />
                          揭晓后续走势与胜负
                        </>
                      )}
                    </Button>
                  </div>

                  {/* Post-cutoff Outcome Scorecard */}
                  {revealOutcome && analysis.replay.outcome ? (
                    <div className="rounded-control border border-lineStrong bg-white p-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Pill tone={outcomeMeta(analysis.replay.outcome).tone}>
                            {outcomeMeta(analysis.replay.outcome).label}
                          </Pill>
                          {analysis.replay.outcome.outcome_label ? (
                            <span className="num text-nano text-muted">
                              结果发生于 {analysis.replay.outcome.outcome_label}
                            </span>
                          ) : null}
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-nano">
                          {analysis.replay.outcome.mfe_pct !== undefined ? (
                            <span className="num text-positive">
                              最大顺向 MFE {fmtPct(analysis.replay.outcome.mfe_pct)}
                            </span>
                          ) : null}
                          {analysis.replay.outcome.mae_pct !== undefined ? (
                            <span className="num text-negative">
                              最大逆向 MAE -{Math.abs(analysis.replay.outcome.mae_pct).toFixed(2)}%
                            </span>
                          ) : null}
                          {analysis.replay.outcome.forward_return_pct !== undefined ? (
                            <span className="num text-inkSoft">
                              后续区间涨跌 {fmtPct(analysis.replay.outcome.forward_return_pct)}
                            </span>
                          ) : null}
                        </div>
                      </div>
                      <p className="mt-1.5 text-label text-inkSoft">
                        {analysis.replay.outcome.summary}
                      </p>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </Card>
          ) : null}
        </div>

        {/* ======================== RIGHT COLUMN: Multi-TF Verdict & Structural Plan */}
        <aside className="order-2 space-y-3 xl:order-3 xl:sticky xl:top-4">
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
                analysis ? (
                  <Pill tone={stanceTone(analysis.resonance.stance)}>
                    置信度 <span className="num">{analysis.resonance.confidence}%</span>
                  </Pill>
                ) : null
              }
            />

            {!analysis && loading ? (
              <LoadingBlock rows={4} />
            ) : analysis ? (
              <div className="space-y-2.5 px-3 pb-3">
                <div className="rounded-control border border-line bg-panelAlt p-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-lead font-semibold text-ink">
                      {analysis.resonance.verdict_label}
                    </span>
                    <Badge tone={stanceTone(analysis.resonance.stance)}>
                      {stanceShort(analysis.resonance.stance)}
                    </Badge>
                  </div>
                  <p className="mt-1 text-micro text-inkSoft">{analysis.resonance.summary}</p>
                  {analysis.resonance.degraded_note ? (
                    <p className="mt-1 text-nano text-muted">{analysis.resonance.degraded_note}</p>
                  ) : null}
                </div>

                {/* 3 Timeframe Stage Rows */}
                <ul className="divide-y divide-line rounded-control border border-line">
                  {analysis.resonance.levels.map((lv: TimeframeStage) => (
                    <li key={lv.interval} className="px-2.5 py-2">
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-canvas px-1.5 py-0.5 text-nano font-semibold text-ink">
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
                <div
                  className="inline-flex rounded-control border border-lineStrong bg-canvas p-0.5 text-nano"
                  role="group"
                  aria-label="计划多空模式"
                >
                  <button
                    type="button"
                    onClick={() => setAllowShort(false)}
                    className={clsx(
                      "rounded px-1.5 py-0.5 font-medium transition-colors",
                      !allowShort ? "bg-accent text-white" : "text-muted hover:text-ink",
                    )}
                  >
                    多头优先
                  </button>
                  <button
                    type="button"
                    onClick={() => setAllowShort(true)}
                    className={clsx(
                      "rounded px-1.5 py-0.5 font-medium transition-colors",
                      allowShort ? "bg-accent text-white" : "text-muted hover:text-ink",
                    )}
                  >
                    允许做空
                  </button>
                </div>
              }
            />

            {!analysis && loading ? (
              <LoadingBlock rows={4} />
            ) : analysis ? (
              <div className="space-y-2.5 px-3 pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt px-2.5 py-2">
                  <div className="flex items-center gap-1.5">
                    <Pill tone={planActionTone(analysis.plan.action)}>
                      {analysis.plan.action_label}
                    </Pill>
                    <span className="text-nano text-muted">
                      {analysis.plan.direction === "LONG"
                        ? "做多计划"
                        : analysis.plan.direction === "SHORT"
                          ? "做空计划"
                          : "观望防守"}
                    </span>
                  </div>
                  <span className="num text-micro font-semibold text-ink">
                    盈亏比{" "}
                    {analysis.plan.risk_reward_ratio !== null
                      ? `${analysis.plan.risk_reward_ratio.toFixed(2)} : 1`
                      : "—"}
                  </span>
                </div>

                {/* Price Levels 2x2 Grid */}
                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-control border border-line bg-white p-2">
                    <div className="text-nano text-muted">建议入场区间</div>
                    <div className="num mt-0.5 text-label font-semibold text-accentStrong">
                      {analysis.plan.entry_zone
                        ? `${fmtMoney(analysis.plan.entry_zone[0], 2, ccy)} ~ ${fmtMoney(analysis.plan.entry_zone[1], 2, ccy)}`
                        : "当前不开新仓"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-white p-2">
                    <div className="text-nano text-muted">止损防守位</div>
                    <div className="num mt-0.5 text-label font-semibold text-negative">
                      {analysis.plan.stop_loss !== null
                        ? fmtMoney(analysis.plan.stop_loss, 2, ccy)
                        : "—"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-white p-2">
                    <div className="text-nano text-muted">第一止盈 T1</div>
                    <div className="num mt-0.5 text-label font-semibold text-positive">
                      {analysis.plan.target_1 !== null
                        ? fmtMoney(analysis.plan.target_1, 2, ccy)
                        : "—"}
                    </div>
                  </div>

                  <div className="rounded-control border border-line bg-white p-2">
                    <div className="text-nano text-muted">第二止盈 T2</div>
                    <div className="num mt-0.5 text-label font-semibold text-positive">
                      {analysis.plan.target_2 !== null
                        ? fmtMoney(analysis.plan.target_2, 2, ccy)
                        : "—"}
                    </div>
                  </div>
                </div>

                {/* Trigger Condition */}
                <div className="rounded-control border border-accent/25 bg-accentSoft/35 p-2.5 text-micro">
                  <div className="font-semibold text-ink">触发执行条件</div>
                  <p className="mt-0.5 text-inkSoft">{analysis.plan.trigger_condition}</p>
                </div>

                {analysis.plan.invalidation_condition ? (
                  <div className="flex items-start gap-1.5 rounded-control border border-negative/20 bg-negativeSoft/45 p-2 text-nano text-inkSoft">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                    <span>
                      <strong className="font-medium text-negative">结构证伪：</strong>
                      {analysis.plan.invalidation_condition}
                    </span>
                  </div>
                ) : null}

                <p className="text-nano leading-relaxed text-muted">{analysis.plan.rationale}</p>

                {/* One-click bridge to /trading RiskGuard Queue (live view only) */}
                {!isReplayActive && analysis.plan.entry_zone && analysis.plan.stop_loss !== null ? (
                  <div className="space-y-2 border-t border-line pt-2.5">
                    <Button
                      size="sm"
                      variant={sendPanelOpen ? "secondary" : "primary"}
                      className="w-full"
                      onClick={handleOpenSendPlan}
                    >
                      <Send className="h-3.5 w-3.5" aria-hidden />
                      {sendPanelOpen ? "收起风控发单面板" : "一键送入风控交易队列"}
                    </Button>

                    {sendPanelOpen ? (
                      <form
                        onSubmit={handleSendPlanToRiskQueue}
                        className="space-y-2 rounded-control border border-lineStrong bg-panelAlt p-2.5 text-micro"
                      >
                        <div>
                          <label className="mb-1 block text-nano font-medium text-inkSoft">
                            目标账户（受三档模式与硬风控保护）
                          </label>
                          <select
                            value={sendAccountId}
                            onChange={(e) => setSendAccountId(e.target.value)}
                            className="w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                          >
                            {brokerAccounts.map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.name} ({a.environment} · {a.access_mode === "READ_ONLY" ? "只读" : "可交易"})
                              </option>
                            ))}
                          </select>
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
                              className="num w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                              required
                            />
                          </div>
                          <div>
                            <div className="mb-1 text-nano font-medium text-inkSoft">附带风控止损 / T1</div>
                            <div className="num rounded bg-white px-2 py-1 text-nano text-inkSoft">
                              SL {fmtMoney(analysis.plan.stop_loss, 2, ccy)} / T1{" "}
                              {analysis.plan.target_1 !== null
                                ? fmtMoney(analysis.plan.target_1, 2, ccy)
                                : "—"}
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center justify-between gap-2">
                          <Link
                            href="/trading"
                            className="text-nano font-medium text-accent hover:underline"
                          >
                            打开自动交易中心 →
                          </Link>
                          <Button type="submit" size="sm" variant="primary" loading={sendingIntent}>
                            提交风控校验
                          </Button>
                        </div>
                      </form>
                    ) : null}

                    {sendFeedback ? (
                      <Notice tone={sendFeedback.tone}>
                        {sendFeedback.text}{" "}
                        <Link href="/trading" className="font-medium text-accent underline">
                          前往交易中心查看
                        </Link>
                      </Notice>
                    ) : null}
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>

          {/* Card 3: Current Timeframe Chanlun Signals Log */}
          {analysis ? (
            <Card>
              <CardHeader
                title={`当前${analysis.interval_label}买卖点记录`}
                description="点击任一信号可直接回放至产生当刻，检验当时结构。"
              />
              {reversedSignals.length === 0 ? (
                <EmptyBlock
                  title="当前窗口未出现标准 1/2/3 类买卖点"
                  description="结构演进中，不强行编造信号。"
                />
              ) : (
                <ul className="max-h-64 divide-y divide-line overflow-y-auto border-t border-line">
                  {reversedSignals.slice(0, 8).map((sig: ChanlunSignal) => (
                    <li key={`${sig.code}-${sig.bar_idx}`} className="px-3 py-2">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>
                            {sig.code} · {sig.name}
                          </Badge>
                          <span className="num text-nano text-muted">{sig.label}</span>
                        </div>
                        <span className="num text-label font-semibold text-ink">
                          {fmtMoney(sig.price, 2, ccy)}
                        </span>
                      </div>
                      <p className="mt-1 text-nano text-inkSoft">{sig.reason}</p>
                      {sig.bar_idx >= 10 && sig.bar_idx < analysis.replay.total_bars - 1 ? (
                        <div className="mt-1 text-right">
                          <button
                            type="button"
                            onClick={() => enterReplay(sig.bar_idx)}
                            className="text-nano font-medium text-accent hover:underline"
                          >
                            回放至当刻验证 →
                          </button>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ) : null}
        </aside>
      </div>
    </div>
  );
}

export default function TrendWorkbenchPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化 K 线趋势工作台…" rows={6} />}>
      <TrendWorkbenchInner />
    </Suspense>
  );
}
