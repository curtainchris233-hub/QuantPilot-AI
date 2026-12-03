"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  ArrowLeft,
  BellPlus,
  BookOpenText,
  ClipboardCheck,
  Lock,
  RefreshCw,
  Sparkles,
  Star,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchBars,
  fetchOptionsWall,
  fetchQuote,
  fetchScore,
  fetchSrAnchors,
  fetchSymbolGuards,
  fetchSymbolPrediction,
  fetchWatchlist,
  generateTradePlan,
  removeWatchlistItem,
  type Bar,
  type OptionsWallResponse,
  type Quote,
  type ScoreProvenance,
  type ScoreResult,
  type SrAnchorResponse,
  type SymbolGuardsResponse,
  type SymbolPredictionResponse,
  type TradePlan,
} from "@/lib/api";
import {
  fmtRiskReward,
  inferCurrencyFromSymbol,
  inferMarketLabel,
  labelMetricKey,
} from "@/lib/format";
import { useViewer } from "@/lib/viewer";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { OptionsWallCard } from "@/components/OptionsWallCard";
import { DynamicOrderflowLensCard as OrderflowLensCard, DynamicSpacetimeProjectionChart as SpacetimeProjectionChart, DynamicCandlestickChart as CandlestickChart, DynamicScoreBreakdownChart as ScoreBreakdownChart } from "@/components/charts/dynamicCharts";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import { SrAnchorLadderCard } from "@/components/SrAnchorLadderCard";
import { SymbolTabStrip } from "@/components/SymbolTabStrip";
import TradePlanModal from "@/components/TradePlanModal";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import { useLiveQuotes } from "@/hooks/useLiveQuotes";
import { useQuoteStream } from "@/lib/useQuoteStream";
import {
  AnimatedNumber,
  IconSwap,
  InfoTip,
  MotionPanel,
  PriceFlash,
  useToast,
} from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  InlineSkeleton,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  QualityBadge,
  SegmentedTabs,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const CARD_HEAD = "!px-3 !pb-2 !pt-2.5";

const PERIODS = [
  { id: "1mo", label: "1 月" },
  { id: "3mo", label: "3 月" },
  { id: "6mo", label: "6 月" },
  { id: "1y", label: "1 年" },
  { id: "2y", label: "2 年" },
];

const INTERVALS = [
  { id: "1d", label: "日线" },
  { id: "1wk", label: "周线" },
  { id: "1mo", label: "月线" },
];

const TABS = [
  { id: "evidence", label: "三维评分与因子" },
  { id: "news", label: "最新动态与影响分析" },
  { id: "plan", label: "交易计划" },
] as const;

const PLAN_STATUS_LABEL: Record<string, string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

export default function StockPage() {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const params = useParams<{ symbol: string }>();
  const symbol = decodeURIComponent(params?.symbol || "").toUpperCase();

  const [quote, setQuote] = useState<LoadState<Quote>>({ state: "loading" });
  const [score, setScore] = useState<LoadState<ScoreResult>>({ state: "loading" });
  const [bars, setBars] = useState<LoadState<Bar[]>>({ state: "loading" });
  const [refreshing, setRefreshing] = useState(false);
  const [barsRefreshing, setBarsRefreshing] = useState(false);
  const [inWatchlist, setInWatchlist] = useState(false);
  const [watchPending, setWatchPending] = useState(false);
  const [alertModalOpen, setAlertModalOpen] = useState(false);

  const [period, setPeriod] = useState("6mo");
  const [interval, setInterval] = useState("1d");
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("evidence");
  const [plan, setPlan] = useState<TradePlan | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planLoading, setPlanLoading] = useState(false);
  const [planOpen, setPlanOpen] = useState(false);
  const [optionsWall, setOptionsWall] = useState<OptionsWallResponse | null>(null);
  const [symbolGuards, setSymbolGuards] = useState<SymbolGuardsResponse | null>(null);
  const [srAnchors, setSrAnchors] = useState<SrAnchorResponse | null>(null);
  const [symbolPred, setSymbolPred] = useState<SymbolPredictionResponse | null>(null);

  const quoteAbortRef = useRef<AbortController | null>(null);
  const scoreAbortRef = useRef<AbortController | null>(null);
  const barsAbortRef = useRef<AbortController | null>(null);

  const { quotes: sseQuoteMap, connected: sseConnected, degraded: sseDegraded } = useQuoteStream(
    symbol ? [symbol] : [],
    { enabled: Boolean(symbol), intervalSeconds: 4, maxEvents: 6 },
  );
  const { quotes: liveQuoteMap } = useLiveQuotes(symbol ? [symbol] : [], {
    intervalMs: 30_000,
    enabled: Boolean(symbol) && sseDegraded,
  });

  useEffect(() => {
    const fresh = symbol ? sseQuoteMap[symbol] ?? liveQuoteMap[symbol] : undefined;
    if (fresh && fresh.quality_status !== "UNAVAILABLE" && fresh.price && fresh.price > 0) {
      setQuote({ state: "ready", data: fresh });
    }
  }, [sseQuoteMap, liveQuoteMap, symbol]);

  useEffect(() => {
    if (symbol) rememberSymbol(symbol);
  }, [symbol]);

  // P0-05: Immediately clear previous symbol's plan & overlays on symbol switch
  useEffect(() => {
    if (!symbol) return;
    let alive = true;
    const auxAbort = new AbortController();
    setPlan(null);
    setPlanError(null);
    setPlanOpen(false);
    setOptionsWall(null);
    setSymbolGuards(null);
    setSrAnchors(null);
    setSymbolPred(null);

    fetchOptionsWall(symbol, false)
      .then((res) => {
        if (alive) setOptionsWall(res);
      })
      .catch(() => {});
    fetchSymbolGuards(symbol)
      .then((res) => {
        if (alive) setSymbolGuards(res);
      })
      .catch(() => {});
    fetchSrAnchors(symbol, false)
      .then((res) => {
        if (alive) setSrAnchors(res);
      })
      .catch(() => {});
    fetchSymbolPrediction(symbol, true, { signal: auxAbort.signal })
      .then((res) => {
        if (alive) setSymbolPred(res);
      })
      .catch(() => {});
    return () => {
      alive = false;
      auxAbort.abort();
    };
  }, [symbol]);

  useEffect(() => {
    if (!symbol || !viewerReady || !canAccessPrivate) {
      setInWatchlist(false);
      return;
    }
    let alive = true;
    fetchWatchlist()
      .then((res) => {
        if (!alive) return;
        const found = (res.items || []).some(
          (w) => w.canonical_symbol.toUpperCase() === symbol || w.symbol.toUpperCase() === symbol,
        );
        setInWatchlist(found);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [symbol, viewerReady, canAccessPrivate]);

  const loadQuote = useCallback(
    async (silent = false) => {
      if (!symbol) return;
      quoteAbortRef.current?.abort();
      const controller = new AbortController();
      quoteAbortRef.current = controller;
      if (!silent) setQuote({ state: "loading" });
      try {
        const data = await fetchQuote(symbol, false, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setQuote({ state: "ready", data });
      } catch (e) {
        if (controller.signal.aborted) return;
        const err = e as ApiError;
        setQuote({ state: "error", error: err.message, code: err.code });
      }
    },
    [symbol],
  );

  const loadScore = useCallback(
    async (silent = false) => {
      if (!symbol) return;
      scoreAbortRef.current?.abort();
      const controller = new AbortController();
      scoreAbortRef.current = controller;
      if (!silent) setScore({ state: "loading" });
      try {
        const data = await fetchScore(symbol, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setScore({ state: "ready", data });
      } catch (e) {
        if (controller.signal.aborted) return;
        const err = e as ApiError;
        setScore({ state: "error", error: err.message, code: err.code });
      }
    },
    [symbol],
  );

  const barsReqSeqRef = useRef(0);

  const loadBars = useCallback(
    async (p: string, iv: string, silent = false) => {
      if (!symbol) return;
      barsAbortRef.current?.abort();
      const controller = new AbortController();
      barsAbortRef.current = controller;
      const reqId = ++barsReqSeqRef.current;
      if (silent) setBarsRefreshing(true);
      else setBars({ state: "loading" });
      if (!silent) setBarsRefreshing(true);
      try {
        const data = await fetchBars(symbol, p, iv, { signal: controller.signal });
        if (controller.signal.aborted || reqId !== barsReqSeqRef.current) return;
        setBars({ state: "ready", data });
      } catch (e) {
        if (controller.signal.aborted || reqId !== barsReqSeqRef.current) return;
        const err = e as ApiError;
        setBars({ state: "error", error: err.message, code: err.code });
      } finally {
        if (!controller.signal.aborted && reqId === barsReqSeqRef.current) {
          setBarsRefreshing(false);
        }
      }
    },
    [symbol],
  );

  useEffect(() => {
    loadQuote(false);
    loadScore(false);
    return () => {
      quoteAbortRef.current?.abort();
      scoreAbortRef.current?.abort();
    };
  }, [loadQuote, loadScore]);

  useEffect(() => {
    loadBars(period, interval, false);
    return () => barsAbortRef.current?.abort();
  }, [loadBars, period, interval]);

  const handleRefreshAll = async () => {
    setRefreshing(true);
    try {
      await Promise.all([
        loadQuote(true),
        loadScore(true),
        loadBars(period, interval, true),
      ]);
      toast({ tone: "success", title: `${symbol} 行情与评分已刷新` });
    } finally {
      setRefreshing(false);
    }
  };

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/stock/${encodeURIComponent(symbol)}`)}`;

  const toggleWatchlist = async () => {
    if (!symbol || watchPending) return;
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setWatchPending(true);
    const prev = inWatchlist;
    setInWatchlist(!prev);
    try {
      if (prev) {
        await removeWatchlistItem(symbol);
        toast({
          tone: "info",
          title: `已将 ${symbol} 移出自选`,
          action: {
            label: "撤销",
            onClick: async () => {
              try {
                await addWatchlistItem({ symbol });
                setInWatchlist(true);
                toast({ tone: "success", title: `已恢复 ${symbol} 至自选` });
              } catch {
                /* ignore */
              }
            },
          },
        });
      } else {
        await addWatchlistItem({ symbol });
        toast({ tone: "success", title: `已将 ${symbol} 加入自选观察池` });
      }
    } catch (e) {
      setInWatchlist(prev);
      toast({
        tone: "danger",
        title: "更新自选失败",
        description: (e as ApiError).message || "请稍后重试",
      });
    } finally {
      setWatchPending(false);
    }
  };

  const handleBack = () => {
    if (typeof window !== "undefined" && window.history.length > 1) {
      router.back();
    } else {
      router.push("/");
    }
  };

  const makePlan = async () => {
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setPlanLoading(true);
    setPlanError(null);
    try {
      const p = await generateTradePlan(symbol);
      setPlan(p);
      setTab("plan");
      if (p.status === "PENDING") {
        setPlanOpen(true);
      } else {
        toast({
          tone: "warn",
          title: "交易计划暂无法执行",
          description: p.reason || "已切换至计划页查看原因",
        });
      }
    } catch (e) {
      const err = e as ApiError;
      const msg = `${err.message}${err.code ? `（${err.code}）` : ""}`;
      setPlanError(msg);
      toast({ tone: "danger", title: "生成交易计划失败", description: msg });
    } finally {
      setPlanLoading(false);
    }
  };

  const q = quote.state === "ready" && quote.data.symbol?.toUpperCase() === symbol ? quote.data : null;
  const s = score.state === "ready" && score.data.symbol?.toUpperCase() === symbol ? score.data : null;
  const ccy = inferCurrencyFromSymbol(symbol, q?.currency);
  const isCrypto = symbol.includes("-USDT") || symbol.includes("-USD");

  const quoteUnavailable = quote.state === "error" || q?.quality_status === "UNAVAILABLE";
  const quoteData = quoteUnavailable ? null : q;
  const scoreUnavailable = s?.data_quality?.score_status === "UNAVAILABLE";

  useEffect(() => {
    if (quoteUnavailable && planOpen) setPlanOpen(false);
  }, [quoteUnavailable, planOpen]);

  return (
    <div className="space-y-3">
      {symbol ? <SymbolTabStrip activeSymbol={symbol} mode="stock" /> : null}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={handleBack}
          className="group pressable inline-flex items-center gap-1 text-micro font-medium text-muted transition-colors duration-fast hover:text-ink"
        >
          <ArrowLeft className="qp-icon-nudge-l h-3.5 w-3.5" aria-hidden />
          返回上一页
        </button>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            variant={canAccessPrivate && inWatchlist ? "primary" : "secondary"}
            size="sm"
            onClick={toggleWatchlist}
            disabled={watchPending}
            aria-pressed={canAccessPrivate ? inWatchlist : undefined}
            title={!canAccessPrivate ? "登录后可管理个人自选池" : undefined}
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
            {canAccessPrivate && inWatchlist ? "已在自选" : "加入自选"}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => (canAccessPrivate ? setAlertModalOpen(true) : router.push(nextLoginUrl))}
            title={!canAccessPrivate ? "登录后可创建到价提醒" : undefined}
            icon={
              !canAccessPrivate ? (
                <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
              ) : (
                <BellPlus className="h-3.5 w-3.5 text-accent" aria-hidden />
              )
            }
          >
            创建预警
          </Button>
          <Button
            variant="secondary"
            size="sm"
            href={`/trend?symbol=${encodeURIComponent(symbol)}`}
            icon={<TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />}
          >
            缠论趋势与回放
          </Button>
          <Button
            variant="secondary"
            size="sm"
            href={`/predictions?view=report&symbol=${encodeURIComponent(symbol)}`}
            icon={<BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />}
          >
            AI 研报
          </Button>
          <Button
            variant="secondary"
            size="sm"
            loading={refreshing}
            onClick={handleRefreshAll}
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
          >
            刷新
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={makePlan}
            loading={planLoading}
            title={!canAccessPrivate ? "登录后可结合账户权益生成交易计划" : undefined}
            icon={
              !canAccessPrivate ? (
                <Lock className="h-3.5 w-3.5" aria-hidden />
              ) : (
                <ClipboardCheck className="h-3.5 w-3.5" aria-hidden />
              )
            }
          >
            生成交易计划
          </Button>
        </div>
      </div>

      <PageHead
        title={symbol || "个股研究"}
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-1.5 text-label text-muted">
            {q?.name ? (
              <span>{q.name}</span>
            ) : quote.state === "loading" ? (
              <InlineSkeleton className="h-4 w-28" />
            ) : (
              <span>标的名称不可用</span>
            )}
            <span>· {inferMarketLabel(symbol)}</span>
            <span>· {ccy}</span>
          </span>
        }
        meta={
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-micro text-muted">
            {quoteData ? (
              <>
                <PriceFlash value={quoteData.price}>
                  <span className="num text-h3 font-semibold leading-none tracking-tight text-ink">
                    <AnimatedNumber
                      value={quoteData.price}
                      format={(v) => fmtMoney(v, 2, ccy)}
                      duration={360}
                    />
                  </span>
                </PriceFlash>
                <DeltaText value={quoteData.change_percent} />
                {quoteData.quality_status ? (
                  <QualityBadge quality={quoteData.quality_status} asOf={quoteData.updated_at} />
                ) : (
                  <span className="num text-nano">
                    上一交易日收盘 {formatDateTime(quoteData.updated_at) || "时间不可用"}
                  </span>
                )}
                {sseConnected ? (
                  <Pill tone="neutral" title="已开启行情自动更新，后台切页自动休眠以节省资源">
                    <span className="h-1.5 w-1.5 rounded-full bg-positive" aria-hidden />
                    行情自动更新中
                  </Pill>
                ) : null}
                {quoteData.source ? <span className="text-nano">来源 {quoteData.source}</span> : null}
              </>
            ) : quoteUnavailable ? (
              <>
                <Pill tone="negative">行情不可用</Pill>
                <span className="text-nano">未取得有效报价，本页不展示任何价格、涨跌或市值数字。</span>
              </>
            ) : (
              <InlineSkeleton className="h-5 w-44" />
            )}
          </span>
        }
      />

      {quote.state === "error" ? (
        <Card>
          <ErrorBlock
            title="行情不可用"
            message={`${quote.error}${quote.code ? `（${quote.code}）` : ""}。没有有效价格时不生成任何仓位或计划数字。`}
            onRetry={() => loadQuote(false)}
          />
        </Card>
      ) : null}

      {q?.quality_status === "UNAVAILABLE" ? (
        <Notice tone="danger" title="行情质量标记为不可用">
          后端已把该标的的报价标记为不可用，本页因此不展示价格、涨跌与市值。请稍后刷新，或换一个数据源再判断。
        </Notice>
      ) : null}

      {planError ? (
        <Notice tone="warn" shake title="无法生成交易计划">
          {planError}
        </Notice>
      ) : null}

      {symbolGuards?.crash_halt?.halt_active || symbolGuards?.crash_halt?.cooldown_active ? (
        <Notice
          tone="danger"
          title={
            symbolGuards.crash_halt.halt_active
              ? "单标 ATR 暴跌熔断防接刀生效"
              : "3 日暴跌防接飞刀冷却保护中"
          }
        >
          {symbolGuards.crash_halt.reason}
        </Notice>
      ) : null}

      {symbolGuards?.split_guard?.split_suspect_unhealed ? (
        <Notice tone="warn" title="检测到疑似未除权拆合股跳变">
          {symbolGuards.split_guard.warning_zh}
        </Notice>
      ) : null}

      {plan && plan.status !== "PENDING" && tab !== "plan" ? (
        <Notice tone="warn" title="交易计划未生成">
          {plan.reason || "该标的当前不满足生成条件。"}
          {plan.missing_fields?.length ? ` 缺少字段：${plan.missing_fields.join("、")}。` : ""}
        </Notice>
      ) : null}

      {(() => {
        const mi = (s?.provenance?.investment?.measured_inputs || {}) as Record<string, unknown>;
        const numOf = (v: unknown): number | null =>
          typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;
        const mktCap = numOf(quoteData?.market_cap) ?? numOf(mi.market_cap);
        const peVal = numOf(quoteData?.pe_ratio) ?? numOf(mi.pe_ttm) ?? numOf(mi.forward_pe);
        const pbVal = numOf(quoteData?.pb_ratio) ?? numOf(mi.pb);
        return (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <MiniStat
              label="市值"
              value={quoteData ? (mktCap !== null ? fmtCompact(mktCap, ccy) : "—") : quoteUnavailable ? "不可用" : "—"}
            />
            <MiniStat
              label="PE（TTM）"
              value={
                isCrypto
                  ? "N/A"
                  : quoteData
                    ? peVal !== null
                      ? fmtNumber(peVal, 2)
                      : "—"
                    : quoteUnavailable
                      ? "不可用"
                      : "—"
              }
            />
            <MiniStat
              label="PB"
              value={
                isCrypto
                  ? "N/A"
                  : quoteData
                    ? pbVal !== null
                      ? fmtNumber(pbVal, 2)
                      : "—"
                    : quoteUnavailable
                      ? "不可用"
                      : "—"
              }
            />
            <MiniStat
              label="成交量"
              value={
                quoteData && quoteData.volume
                  ? quoteData.volume >= 1e6
                    ? `${(quoteData.volume / 1e6).toFixed(2)}M`
                    : quoteData.volume.toLocaleString("en-US")
                  : quoteUnavailable
                    ? "不可用"
                    : "—"
              }
            />
          </div>
        );
      })()}

      {/* Prominent Interactive Candlestick K-line Chart (TradingView Lightweight Charts) */}
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title="专业交互 K 线图（OHLC + 成交量 + MA5/20/60）"
          description="来自统一多源行情网关的真实历史 K 线，支持缩放、拖拽、全屏与十字光标查价。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <SegmentedTabs
                ariaLabel="K线周期"
                size="xs"
                value={interval}
                onChange={setInterval}
                items={INTERVALS}
              />
              <SegmentedTabs
                ariaLabel="历史区间"
                size="xs"
                variant="frosted"
                value={period}
                onChange={setPeriod}
                items={PERIODS}
              />
            </div>
          }
        />
        {quoteUnavailable ? (
          <div className="border-t border-line px-3 py-2.5">
            <Notice tone="danger" title="行情不可用，不绘制价格图">
              报价不可用时整页不展示任何价格数字，因此这里也不画 K 线。行情恢复后会自动重绘真实走势。
            </Notice>
          </div>
        ) : (
          <div
            className={clsx(
              "border-t border-line px-3 py-3 transition-opacity duration-fast",
              barsRefreshing && bars.state === "ready" && "opacity-70",
            )}
          >
            {bars.state === "loading" ? <LoadingBlock label="拉取历史 K 线…" rows={4} /> : null}
            {bars.state === "error" ? (
              <ErrorBlock
                title="历史行情不可用"
                message={bars.error}
                onRetry={() => loadBars(period, interval, false)}
              />
            ) : null}
            {bars.state === "ready" ? (
              <CandlestickChart
                bars={bars.data}
                currency={ccy}
                intervalLabel={INTERVALS.find((item) => item.id === interval)?.label || "日线"}
                height={360}
              />
            ) : null}
          </div>
        )}
      </Card>

      {/* Daily Static S/R Chip Anchor Ladder & 5-State Polarity Flip */}
      {!quoteUnavailable && srAnchors?.available ? <SrAnchorLadderCard data={srAnchors} /> : null}

      {/* Orderflow Lens: 3-Tier Provenance CVD, Delta Pulse Heatmap & Active-Leg Delta Profile */}
      {!quoteUnavailable ? <OrderflowLensCard symbol={symbol} currency={ccy} /> : null}

      {/* US Equity Options Anomaly Wall & Weekly Expected Move (silently hidden for HK/A-share/Crypto) */}
      {optionsWall ? <OptionsWallCard data={optionsWall} /> : null}

      {/* 15D Spacetime Cycle Projection & Calibrated 5Y Probabilities */}
      {!quoteUnavailable && symbolPred?.available && symbolPred.spacetime_15d?.available ? (
        <Card>
          <CardHeader
            className={CARD_HEAD}
            title={
              <span className="inline-flex flex-wrap items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                <span>15 日历史相似情景带 & 5Y 样本外概率</span>
                {symbolPred.prediction ? (
                  <Pill
                    tone={
                      symbolPred.quality_gate && !symbolPred.quality_gate.passed
                        ? "caution"
                        : symbolPred.prediction.direction === "BULLISH_SWING"
                          ? "positive"
                          : symbolPred.prediction.direction === "BEARISH_RISK"
                            ? "negative"
                            : "neutral"
                    }
                  >
                    {symbolPred.quality_gate && !symbolPred.quality_gate.passed
                      ? `${symbolPred.quality_gate.label_zh} · 仅作研究参考`
                      : `${symbolPred.prediction.direction_label_zh} · 上行 ${(symbolPred.prediction.up_probability * 100).toFixed(0)}% / 回撤 ${(symbolPred.prediction.down_probability * 100).toFixed(0)}%`}
                  </Pill>
                ) : null}
              </span>
            }
            aside={
              <Link
                href={`/predictions?symbol=${encodeURIComponent(symbol)}`}
                className="text-micro font-medium text-accentStrong hover:underline"
              >
                打开 AI 预测工作台 →
              </Link>
            }
          />
          <div className="border-t border-line px-3 py-3">
            <SpacetimeProjectionChart
              projection={symbolPred.spacetime_15d}
              symbol={symbol}
              height={240}
            />
          </div>
        </Card>
      ) : null}

      {/* Detail Tabs (GPU sliding indicator) */}
      <SegmentedTabs
        ariaLabel="个股分析视图"
        size="sm"
        variant="frosted"
        value={tab}
        onChange={setTab}
        items={TABS.map((t) => ({ id: t.id, label: t.label }))}
      />

      <MotionPanel
        panelKey={tab}
        className={clsx("space-y-2.5 transition-opacity duration-fast", refreshing && "opacity-75")}
      >
        {tab === "evidence" ? (
          <>
            {score.state === "loading" ? (
              <Card>
                <LoadingBlock label={`正在计算 ${symbol} 的三维实测评分…`} rows={4} />
              </Card>
            ) : null}

            {score.state === "error" ? (
              <Card>
                <ErrorBlock title="评分不可用" message={score.error} onRetry={() => loadScore(false)} />
              </Card>
            ) : null}

            {s ? (
              <>
                {scoreUnavailable ? (
                  <Notice tone="danger" title="评分不可用">
                    缺少有效价格数据，所有评分均已停算。下方不显示任何分数，以免被误读为真实结论。
                  </Notice>
                ) : null}

                <div className="grid grid-cols-3 gap-2">
                  <ScoreCard
                    label="投资价值"
                    value={s.investment_score}
                    hint="越高越好"
                    disabled={scoreUnavailable}
                  />
                  <ScoreCard
                    label="交易时机"
                    value={s.timing_score}
                    hint="越高越好"
                    disabled={scoreUnavailable}
                  />
                  <ScoreCard
                    label="风险指数"
                    value={s.risk_score}
                    hint="越高越危险"
                    tip="风险指数越高表示波动率、最大回撤或事件风险越大，与价值/时机分方向相反。"
                    disabled={scoreUnavailable}
                    invert
                  />
                </div>

                {!scoreUnavailable ? (
                  <Card>
                    <CardHeader
                      className={CARD_HEAD}
                      title="三维因子可视化拆解"
                      description="基于真实财报质量、技术结构与波动回撤因子的子项分布。"
                    />
                    <div className="border-t border-line px-3 py-3">
                      <ScoreBreakdownChart score={s} />
                    </div>
                  </Card>
                ) : null}

                <Card>
                  <CardHeader
                    className={CARD_HEAD}
                    title="评分口径与数据溯源"
                    description="严格披露每项实测输入、缺失项与模型限制。"
                    aside={
                      <Pill tone={statusTone(s.data_quality?.score_status)}>
                        {statusLabel(s.data_quality?.score_status)}
                      </Pill>
                    }
                  />
                  <div className="grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
                    <StatCell
                      label="综合评分"
                      value={scoreUnavailable ? "不可用" : fmtNumber(s.composite_score, 1)}
                      sub="投资与时机加权后按风险扣减"
                    />
                    <StatCell
                      label="价格时间"
                      value={formatDateTime(s.price_as_of) || "—"}
                      sub={`行情质量 ${s.data_quality?.quote_quality || "未知"}`}
                    />
                    <StatCell
                      label="历史K线"
                      value={
                        s.data_quality?.bars_count == null
                          ? "不可用"
                          : `${s.data_quality.bars_count} 根`
                      }
                      sub="用于时机与波动率计算"
                    />
                    <StatCell
                      label="VIX 恐慌指数"
                      value={s.data_quality?.vix_level == null ? "—" : fmtNumber(s.data_quality.vix_level, 1)}
                      sub={s.data_quality?.vix_available ? "真实指数读数" : "未取到，使用中性假设"}
                    />
                  </div>

                  <div className="space-y-2 px-3 py-3">
                    <ProvenanceBlock title="投资价值评分" provenance={s.provenance?.investment} />
                    <ProvenanceBlock title="交易时机评分" provenance={s.provenance?.timing} />
                    <ProvenanceBlock title="风险评分" provenance={s.provenance?.risk} />
                  </div>
                </Card>

                <Card>
                  <CardHeader title="分项数值明细" description="按实际评分方法（实测因子 / 经验代理）标注口径。" />
                  {scoreUnavailable ? (
                    <div className="border-t border-line px-3 py-2.5 text-micro text-muted">
                      评分整体不可用，因此不展示任何分项数值。
                    </div>
                  ) : (
                    <div className="grid gap-3 border-t border-line px-3 py-3 sm:grid-cols-3">
                      <Breakdown
                        title="投资价值"
                        data={s.breakdown?.investment}
                        method={s.provenance?.investment?.method}
                      />
                      <Breakdown
                        title="交易时机"
                        data={s.breakdown?.timing}
                        method={s.provenance?.timing?.method}
                      />
                      <Breakdown
                        title="风险"
                        data={s.breakdown?.risk}
                        method={s.provenance?.risk?.method}
                      />
                    </div>
                  )}
                </Card>
              </>
            ) : null}
          </>
        ) : null}

        {tab === "news" ? (
          <NewsFeedPanel
            symbol={symbol}
            title={`${symbol} 最新市场动态与事件影响分析`}
            limit={12}
          />
        ) : null}

        {tab === "plan" ? (
          <Card>
            <CardHeader
              className={CARD_HEAD}
              title="交易计划"
              description="由固定规则生成，非 AI 研报结论。生成后用真实账户权益计算仓位与止损。"
              aside={
                <Button variant="primary" size="sm" onClick={makePlan} loading={planLoading}>
                  重新生成
                </Button>
              }
            />
            {!plan ? (
              <EmptyBlock
                title={canAccessPrivate ? "尚未生成交易计划" : "登录后可结合账户权益生成交易计划"}
                description={
                  canAccessPrivate
                    ? "点击「生成交易计划」。若缺少有效价格，系统会直接说明原因而不会填入假价格。"
                    : "访客模式支持完整浏览 K 线、订单流、三维评分与缠论结构；管理员登录后可按模拟/实盘账户权益计算建议仓位与止损。"
                }
                action={
                  <Button variant="secondary" size="sm" onClick={makePlan} loading={planLoading}>
                    {canAccessPrivate ? "立即生成" : "登录解锁交易计划"}
                  </Button>
                }
              />
            ) : quoteUnavailable ? (
              <div className="border-t border-line px-3 py-2.5">
                <Notice tone="danger" title="行情不可用，不展示计划价位">
                  当前报价不可用，页面不再显示入场价、止损价与股数等数字，以免被当成仍然有效的价位。请恢复行情后重新生成计划。
                </Notice>
              </div>
            ) : (
              <div className="space-y-2 border-t border-line px-3 py-3">
                <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
                  <Pill tone={plan.status === "PENDING" ? "accent" : "negative"}>
                    {PLAN_STATUS_LABEL[plan.status] || plan.status}
                  </Pill>
                  <Pill tone="neutral">{plan.horizon}</Pill>
                  <Pill tone="neutral">固定风控规则</Pill>
                  {plan.price_quality ? (
                    <QualityBadge quality={plan.price_quality} asOf={plan.price_as_of} />
                  ) : null}
                </div>
                {plan.reason ? <Notice tone="warn">{plan.reason}</Notice> : null}
                {plan.status === "PENDING" ? (
                  <>
                    <dl className="grid gap-x-5 gap-y-1 text-label sm:grid-cols-2 lg:grid-cols-3">
                      <PlanRow label="入场参考价" value={fmtMoney(plan.entry_price, 2, ccy)} />
                      <PlanRow label="止损价" value={fmtMoney(plan.stop_loss, 2, ccy)} />
                      <PlanRow label="第一目标价" value={fmtMoney(plan.target_1, 2, ccy)} />
                      <PlanRow label="第二目标价" value={fmtMoney(plan.target_2, 2, ccy)} />
                      <PlanRow
                        label="风险收益比"
                        value={fmtRiskReward(plan.risk_reward_ratio)}
                      />
                      <PlanRow
                        label="建议股数"
                        value={plan.suggested_shares == null ? "—" : `${plan.suggested_shares} 股`}
                      />
                      <PlanRow label="预计占用资金" value={fmtMoney(plan.estimated_allocation, 2, ccy)} />
                      <PlanRow label="单笔风险预算" value={fmtMoney(plan.max_risk_dollars, 2, "USD")} />
                      <PlanRow label="账户权益" value={fmtMoney(plan.account_equity, 2, "USD")} />
                      <PlanRow label="可用现金" value={fmtMoney(plan.cash_available, 2, "USD")} />
                      <PlanRow label="计划有效期" value={plan.expiry_date || "—"} />
                    </dl>
                    {plan.thesis ? (
                      <Notice tone="info" title="计划说明（规则生成）">
                        {plan.thesis}
                      </Notice>
                    ) : null}
                    {plan.invalidation_condition ? (
                      <Notice tone="warn" title="失效条件">
                        {plan.invalidation_condition}
                      </Notice>
                    ) : null}
                    <div>
                      <Button variant="primary" size="sm" onClick={() => setPlanOpen(true)}>
                        复核并模拟下单
                      </Button>
                    </div>
                  </>
                ) : (
                  <p className="text-micro text-muted">
                    当前计划状态为「{PLAN_STATUS_LABEL[plan.status] || plan.status}」，没有可执行的股数与价位，因此不提供下单入口。
                  </p>
                )}
              </div>
            )}
          </Card>
        ) : null}
      </MotionPanel>

      <TradePlanModal
        plan={!quoteUnavailable ? plan : null}
        open={Boolean(plan && planOpen && !quoteUnavailable)}
        onClose={() => setPlanOpen(false)}
        onExecuted={() => {
          loadQuote(true);
          loadScore(true);
        }}
      />

      <PriceAlertModal
        open={alertModalOpen}
        defaultSymbol={symbol}
        currentPrice={quoteData?.price ?? null}
        currency={ccy}
        onClose={() => setAlertModalOpen(false)}
      />
    </div>
  );
}

function StatCell({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="bg-panel px-2.5 py-1.5">
      <div className="text-nano text-muted">{label}</div>
      <div className="num mt-0.5 text-lead font-semibold leading-tight tabular-nums text-ink">{value}</div>
      {sub ? <div className="mt-0.5 text-nano text-muted">{sub}</div> : null}
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="glass-card px-3.5 py-2.5">
      <div className="text-micro text-muted">{label}</div>
      <div className="num mt-0.5 text-lead font-semibold tabular-nums text-ink">{value}</div>
    </div>
  );
}

function ScoreCard({
  label,
  value,
  hint,
  tip,
  disabled,
  invert,
}: {
  label: string;
  value: number;
  hint: string;
  tip?: string;
  disabled?: boolean;
  invert?: boolean;
}) {
  const r = 34;
  const c = 2 * Math.PI * r;
  const usable = !disabled && Number.isFinite(value);
  const pct = usable ? Math.max(0, Math.min(100, value)) : 0;
  const danger = invert && pct >= 65;
  const stroke = disabled ? "#C9DAEC" : danger ? "#D74459" : invert && pct >= 45 ? "#B86A15" : "#2486EC";
  return (
    <div className="glass-card px-3 py-3 text-center">
      <div className="inline-flex items-center justify-center gap-1 text-micro font-medium text-muted">
        <span>{label}</span>
        {tip ? <InfoTip text={tip} /> : null}
      </div>
      <div className="relative mx-auto mt-1.5 h-[80px] w-[80px]">
        <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90" aria-hidden>
          <circle cx="50" cy="50" r={r} fill="none" stroke="rgba(98,132,169,0.16)" strokeWidth="9" />
          <circle
            cx="50"
            cy="50"
            r={r}
            fill="none"
            stroke={stroke}
            strokeWidth="9"
            strokeLinecap="round"
            strokeDasharray={c}
            strokeDashoffset={usable ? c - (pct / 100) * c : c}
            className="transition-[stroke-dashoffset,stroke] duration-data ease-out-expo"
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="num text-h3 font-bold leading-none text-ink">
            {usable ? (
              <AnimatedNumber value={value} format={(v) => fmtNumber(v, 0)} duration={480} />
            ) : (
              "—"
            )}
          </span>
          <span className="text-nano text-muted">{disabled ? "不可用" : "/ 100"}</span>
        </div>
      </div>
      <div className="mt-1 text-nano text-muted">{hint}</div>
    </div>
  );
}

function formatMethodLabel(method?: string | null): string {
  if (!method) return "未标明";
  if (method === "measured_v2") return "内置综合评分体系";
  if (method === "heuristic_v1" || method === "heuristic") return "经验代理口径";
  if (method === "unavailable") return "数据缺失停算";
  return "综合评估口径";
}

function ProvenanceBlock({ title, provenance }: { title: string; provenance?: ScoreProvenance | null }) {
  if (!provenance) {
    return (
      <div className="rounded-control border border-line bg-panelAlt px-2.5 py-1.5 text-micro text-muted">
        {title}：后端未返回该模块的来源说明。
      </div>
    );
  }
  const measured = provenance.measured_inputs || {};
  const heuristic = provenance.heuristic_components || [];
  const unavailable = provenance.unavailable_inputs || [];
  const assumptions = provenance.assumptions || [];
  return (
    <div className="rounded-control border border-line bg-panelAlt px-2.5 py-2 text-micro">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-ink">{title}</span>
        <span className="num text-nano text-muted">口径 {formatMethodLabel(provenance.method)}</span>
      </div>
      {provenance.limitations ? <p className="mt-1 text-inkSoft">{provenance.limitations}</p> : null}
      <div className="mt-1.5 space-y-1">
        {Object.keys(measured).length > 0 ? (
          <div>
            <span className="text-muted">实测输入：</span>
            <span className="num text-inkSoft">
              {Object.entries(measured)
                .map(([k, v]) => `${labelMetricKey(k)} ${v == null ? "—" : v}`)
                .join(" · ")}
            </span>
          </div>
        ) : null}
        {heuristic.length > 0 ? (
          <div>
            <span className="text-muted">经验代理项：</span>
            <span className="text-caution">{heuristic.join("、")}</span>
          </div>
        ) : null}
        {unavailable.length > 0 ? (
          <div>
            <span className="text-muted">缺失项：</span>
            <span className="text-muted">{unavailable.map((u) => labelMetricKey(u)).join("、")}</span>
          </div>
        ) : null}
        {assumptions.length > 0 ? (
          <div>
            <span className="text-muted">假设：</span>
            <span className="text-muted">{assumptions.join("；")}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Breakdown({
  title,
  data,
  method,
}: {
  title: string;
  data?: Record<string, number>;
  method?: string;
}) {
  const entries = Object.entries(data || {});
  const labels = method === "measured_v2" ? COMPONENT_LABEL_MEASURED_V2 : COMPONENT_LABEL;
  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 border-b border-line pb-1">
        <span className="text-label font-semibold text-ink">{title}</span>
        {method ? <span className="num text-nano text-muted">{formatMethodLabel(method)}</span> : null}
      </div>
      {entries.length === 0 ? (
        <p className="text-micro text-muted">无明细</p>
      ) : (
        <ul className="space-y-0.5">
          {entries.map(([k, v]) => (
            <li key={k} className="flex items-baseline justify-between gap-2 text-micro">
              <span className="truncate text-muted">{labels[k] || COMPONENT_LABEL[k] || k}</span>
              <span className="num shrink-0 text-right text-ink">{fmtNumber(v, 1)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const COMPONENT_LABEL: Record<string, string> = {
  quality: "基本面质量（代理）",
  profitability: "盈利能力（代理）",
  growth: "成长性（代理）",
  health: "财务健康（代理）",
  valuation: "估值合理性",
  cash_flow: "现金流质量（无数据）",
  trend: "趋势",
  ma_alignment: "均线排列",
  rsi_macd: "RSI / MACD",
  volume_surge: "成交量变化",
  breakout: "突破与回踩",
  momentum: "动量与相对强弱",
  rsi: "RSI",
  macd: "MACD",
  volume: "成交量",
  volatility: "波动率风险",
  max_drawdown: "最大回撤风险",
  valuation_risk: "估值风险",
  event_risk: "事件风险",
  systemic_risk: "大盘系统性风险",
  relative_strength: "相对强弱",
};

const COMPONENT_LABEL_MEASURED_V2: Record<string, string> = {
  ...COMPONENT_LABEL,
  quality: "基本面质量（毛利/营业利润率）",
  profitability: "盈利能力（ROE）",
  growth: "成长性（营收/利润同比）",
  health: "财务健康（负债/流动比）",
  valuation: "估值合理性（PE/PEG）",
  cash_flow: "现金流质量（FCF/营收）",
  event_risk: "事件风险（财报临近）",
};

function PlanRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-0.5">
      <dt className="text-muted">{label}</dt>
      <dd className="num shrink-0 text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

function statusLabel(status?: string) {
  if (status === "OK") return "数据完整";
  if (status === "PARTIAL") return "数据部分缺失";
  if (status === "STALE_INPUT") return "使用缓存行情";
  if (status === "UNAVAILABLE") return "无法计算";
  return "状态未知";
}

function statusTone(status?: string): "positive" | "caution" | "negative" | "neutral" {
  if (status === "OK") return "positive";
  if (status === "PARTIAL" || status === "STALE_INPUT") return "caution";
  if (status === "UNAVAILABLE") return "negative";
  return "neutral";
}
