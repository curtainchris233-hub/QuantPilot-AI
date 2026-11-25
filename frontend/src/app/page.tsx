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
  Flame,
  Layers,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Zap,
} from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchActiveSignals,
  fetchBars,
  fetchDailyBrief,
  fetchPortfolio,
  fetchRiskPolicy,
  fetchTradeJournal,
  fetchWorkbenchPulse,
  removeWatchlistItem,
  type ActiveSignals,
  type Bar,
  type DailyBrief,
  type MarketSession,
  type Portfolio,
  type PulseCard,
  type RiskPolicyData,
  type SignalItem,
  type TradeJournalResponse,
  type WatchlistQuote,
  type WorkbenchPulse,
} from "@/lib/api";
import { GlacierCardWatermark, GlacierHeroBackdrop } from "@/components/GlacierArtwork";
import { rememberSymbol } from "@/components/Navbar";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import { PortfolioPerformanceCard } from "@/components/PortfolioPerformanceCard";
import { SectorHeatmapCard } from "@/components/SectorHeatmapCard";
import TradePlanModal from "@/components/TradePlanModal";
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
  formatDateTime,
  type PillTone,
} from "@/components/ui";

/* ------------------------------------------------------------------ types */

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

type OverviewMarketTab = "us" | "hk" | "cn" | "macro";
type OppFilterTab = "all" | "l2" | "l3" | "watch";
type RefreshRhythm = 0 | 60 | 300;

const SPARK_POINTS = 30;

const QUALITY_META: Record<string, { short: string; tone: PillTone; hint: string }> = {
  REALTIME: { short: "实时", tone: "positive", hint: "行情源标记为实时" },
  DELAYED: { short: "延迟", tone: "caution", hint: "行情有延迟，非盘中实时价" },
  EOD: { short: "收盘", tone: "neutral", hint: "日终收盘行情" },
  STALE: { short: "缓存", tone: "caution", hint: "本地缓存行情" },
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
  if (status === "OPEN") return "positive";
  if (status === "PRE_MARKET" || status === "AFTER_HOURS") return "caution";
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
  const [pulse, setPulse] = useState<LoadState<WorkbenchPulse>>({ state: "loading" });
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [journal, setJournal] = useState<TradeJournalResponse | null>(null);
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);
  const [bars, setBars] = useState<Record<string, LoadState<Bar[]>>>({});

  const [marketTab, setMarketTab] = useState<OverviewMarketTab>("us");
  const [oppTab, setOppTab] = useState<OppFilterTab>("all");
  const [rhythm, setRhythm] = useState<RefreshRhythm>(60);
  const [countdown, setCountdown] = useState<number>(60);
  const [refreshTick, setRefreshTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [generatingBrief, setGeneratingBrief] = useState(false);

  const [newWatchSym, setNewWatchSym] = useState("");
  const [watchBusy, setWatchBusy] = useState(false);
  const [watchErr, setWatchErr] = useState<string | null>(null);
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);

  const barsLoadedRef = useRef<Set<string>>(new Set());

  /* --------------------------------------------------------- data loaders */

  const loadPulse = useCallback(async (force = false) => {
    setPulse((prev) => (prev.state === "ready" && force ? prev : { state: "loading" }));
    try {
      setPulse({ state: "ready", data: await fetchWorkbenchPulse(force) });
    } catch (e) {
      const err = e as ApiError;
      setPulse({ state: "error", error: err?.message || "获取跨市场脉搏失败", code: err?.code });
    }
  }, []);

  const loadSignals = useCallback(async () => {
    setSignals({ state: "loading" });
    try {
      setSignals({ state: "ready", data: await fetchActiveSignals() });
    } catch (e) {
      const err = e as ApiError;
      setSignals({ state: "error", error: err?.message || "获取量化信号失败", code: err?.code });
    }
  }, []);

  const loadBrief = useCallback(async (force = false) => {
    if (force) setGeneratingBrief(true);
    else setBrief({ state: "loading" });
    try {
      setBrief({ state: "ready", data: await fetchDailyBrief(force) });
    } catch (e) {
      const err = e as ApiError;
      setBrief({ state: "error", error: err?.message || "获取投研晨报失败", code: err?.code });
    } finally {
      setGeneratingBrief(false);
    }
  }, []);

  const loadPortfolio = useCallback(async () => {
    setPortfolio({ state: "loading" });
    try {
      setPortfolio({ state: "ready", data: await fetchPortfolio() });
    } catch (e) {
      const err = e as ApiError;
      setPortfolio({ state: "error", error: err?.message || "读取模拟账户失败", code: err?.code });
    }
  }, []);

  const loadTradingMeta = useCallback(async () => {
    fetchTradeJournal({ limit: 80 })
      .then((res) => setJournal(res))
      .catch(() => {});
    fetchRiskPolicy()
      .then((res) => setPolicy(res))
      .catch(() => {});
  }, []);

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

  useEffect(() => {
    loadPulse(false);
    loadSignals();
    loadBrief(false);
    loadPortfolio();
    loadTradingMeta();
  }, [loadPulse, loadSignals, loadBrief, loadPortfolio, loadTradingMeta]);

  // Fetch sparkline bars for visible market overview ETFs + watchlist
  useEffect(() => {
    if (pulse.state !== "ready") return;
    const marketSyms = [
      ...pulse.data.markets.us,
      ...pulse.data.markets.hk,
      ...pulse.data.markets.cn,
      ...pulse.data.markets.macro,
    ]
      .map((c) => normSymbol(c.symbol))
      .filter((s) => s && !s.startsWith("^"));
    const watchSyms = pulse.data.watchlist.items.map((it) => normSymbol(it.canonical_symbol));
    const fresh = Array.from(new Set([...marketSyms, ...watchSyms])).filter(
      (s) => !barsLoadedRef.current.has(s),
    );
    if (!fresh.length) return;
    fresh.forEach((s) => barsLoadedRef.current.add(s));
    loadBarsFor(fresh);
  }, [pulse, loadBarsFor]);

  // Controlled auto-refresh (pauses when tab is hidden)
  useEffect(() => {
    if (rhythm === 0) return;
    setCountdown(rhythm);
    const id = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      setCountdown((prev) => {
        if (prev <= 1) {
          loadPulse(true);
          return rhythm;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [rhythm, loadPulse]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    barsLoadedRef.current.clear();
    setRefreshTick((t) => t + 1);
    await Promise.all([loadPulse(true), loadSignals(), loadBrief(false), loadPortfolio(), loadTradingMeta()]);
    setCountdown(rhythm || 60);
    setRefreshing(false);
  }, [loadPulse, loadSignals, loadBrief, loadPortfolio, loadTradingMeta, rhythm]);

  const handleAddWatch = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = newWatchSym.trim().toUpperCase();
    if (!sym) return;
    setWatchBusy(true);
    setWatchErr(null);
    try {
      await addWatchlistItem({ symbol: sym });
      setNewWatchSym("");
      await loadPulse(true);
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "添加自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const handleRemoveWatch = async (symbol: string) => {
    setWatchBusy(true);
    setWatchErr(null);
    try {
      await removeWatchlistItem(symbol);
      await loadPulse(true);
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "移除自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  /* ------------------------------------------------------ derived metrics */

  const sessions: MarketSession[] = pulse.state === "ready" ? pulse.data.sessions : [];
  const watchItems: WatchlistQuote[] = pulse.state === "ready" ? pulse.data.watchlist.items : [];
  const vixLevel = pulse.state === "ready" && pulse.data.vix_available ? pulse.data.vix_level : null;

  const overviewCards = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    if (marketTab === "us") return m.us.filter((c) => c.symbol !== "^VIX").slice(0, 3);
    if (marketTab === "hk") return m.hk.slice(0, 3);
    if (marketTab === "cn") return m.cn.slice(0, 3);
    return [...m.macro, ...m.us.filter((c) => c.symbol === "^VIX")].slice(0, 3);
  }, [pulse, marketTab]);

  const l1Items = useMemo(
    () => (signals.state === "ready" ? signals.data.l1_risk_exits || [] : []),
    [signals],
  );
  const l2Items = useMemo(
    () => (signals.state === "ready" ? signals.data.l2_trade_opportunities || [] : []),
    [signals],
  );
  const l3Items = useMemo(
    () => (signals.state === "ready" ? signals.data.l3_watchlist || [] : []),
    [signals],
  );

  const allEvaluatedSignals = useMemo(() => {
    return [...l2Items, ...l3Items, ...l1Items].sort(
      (a, b) => (b.scores?.composite ?? -1) - (a.scores?.composite ?? -1),
    );
  }, [l1Items, l2Items, l3Items]);

  // Real aggregate 3D scores across evaluated universe (never fabricated!)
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

  // Real top-3 holding concentration % from simulated portfolio
  const top3ConcentrationPct = useMemo(() => {
    if (portfolio.state !== "ready" || !portfolio.data.account_available) return null;
    const nav = portfolio.data.total_nav || 0;
    if (nav <= 0) return null;
    const top3 = [...(portfolio.data.holdings || [])]
      .sort((a, b) => b.market_value - a.market_value)
      .slice(0, 3)
      .reduce((sum, h) => sum + h.market_value, 0);
    return Math.round((top3 / nav) * 1000) / 10;
  }, [portfolio]);

  const filteredOpps = useMemo(() => {
    if (oppTab === "l2") return l2Items;
    if (oppTab === "l3") return l3Items;
    return allEvaluatedSignals.slice(0, 6);
  }, [oppTab, l2Items, l3Items, allEvaluatedSignals]);

  // Real deterministic AI Daily Highlights (Market / Opportunities / Risk / Strategy)
  const dailyTakeaways = useMemo(() => {
    const spy = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "SPY") : null;
    const qqq = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "QQQ") : null;
    const marketLine =
      spy && spy.price !== null
        ? `美股核心风向标 SPY ${fmtPct(spy.change_percent)}、QQQ ${
            qqq && qqq.price !== null ? fmtPct(qqq.change_percent) : "—"
          }${vixLevel !== null ? `，VIX 位于 ${fmtNumber(vixLevel, 2)}` : ""}。`
        : "正在同步跨市场核心指数与 ETF 快照。";

    const oppLine =
      l2Items.length > 0
        ? `当前命中 ${l2Items.length} 个 L2 待人工复核候选（如 ${l2Items
            .slice(0, 2)
            .map((x) => x.symbol)
            .join(" / ")}），需人工复核图表与止损后决策。`
        : `当前观察池共追踪 ${l3Items.length} 个 L3 标的，尚无满足严苛 L2 阈值的开仓候选，保持耐心等待结构共振。`;

    const riskLine =
      l1Items.length > 0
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
      journal?.by_strategy && journal.by_strategy.length > 0
        ? `实盘/模拟记分卡追踪 ${journal.by_strategy.length} 套策略，累计已实现 ${
            journal.summary.total_realized_pnl >= 0 ? "+" : ""
          }${fmtMoney(journal.summary.total_realized_pnl)}，平均滑点 ${
            journal.summary.avg_slippage_bps !== null
              ? `${journal.summary.avg_slippage_bps >= 0 ? "+" : ""}${journal.summary.avg_slippage_bps.toFixed(1)} bps`
              : "—"
          }。`
        : "建议先在「策略实验室」通过 Walk-Forward 样本外验证与零资金影子盘推演，再接入自动机器人。";

    return [
      { key: "市场", text: marketLine },
      { key: "机会", text: oppLine },
      { key: "风险", text: riskLine },
      { key: "策略", text: stratLine },
    ];
  }, [pulse, vixLevel, l1Items, l2Items, l3Items, policy, journal]);

  const riskBadge = useMemo(() => {
    if (policy?.kill_switch_active || l1Items.length > 0) return { text: "高风险警戒", tone: "negative" as PillTone };
    const r = aggregateScores?.risk;
    if (r === null || r === undefined) return { text: "待评估", tone: "neutral" as PillTone };
    if (r >= 68) return { text: "偏高风险", tone: "negative" as PillTone };
    if (r >= 45) return { text: "中等风险", tone: "caution" as PillTone };
    return { text: "低风险", tone: "positive" as PillTone };
  }, [policy, l1Items, aggregateScores]);

  return (
    <div className="space-y-3.5">
      {/* L1 / Kill-Switch Above-the-Fold Urgent Banner (when triggered) */}
      {policy?.kill_switch_active ? (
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

      {/* ================================================================ ROW 1: Hero (7 cols) + Market Overview (5 cols) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        {/* AI Daily Intelligence Hero Banner */}
        <section className="glass-card relative flex min-h-[192px] flex-col justify-between overflow-hidden px-5 py-4 xl:col-span-7">
          <GlacierHeroBackdrop />

          <div className="relative z-10 max-w-[640px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.11em] text-accentStrong">
                AI DAILY INTELLIGENCE · 今日投研
              </span>
              {sessions.map((s) => (
                <Pill key={s.market} tone={sessionTone(s.status)} title={`${s.timezone} ${s.local_time}`}>
                  {s.label} {s.status_label}
                  <span className="num opacity-85">{s.local_time}</span>
                </Pill>
              ))}
            </div>

            <h1 className="mt-2 text-[22px] font-bold leading-snug tracking-tight text-ink sm:text-[26px]">
              洞察结构性机会，把握下一轮产业趋势。
            </h1>
            <p className="mt-1 text-body text-inkSoft">
              AI 证据链研报 × <code className="font-mono text-micro text-accentStrong">measured_v2</code>{" "}
              多因子评分 × 生产级硬风控，构建从投研到交易的完整决策闭环。
            </p>
          </div>

          <div className="relative z-10 mt-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" size="sm" href="/research" className="rounded-pill px-4">
                <Play className="h-3.5 w-3.5 fill-current" aria-hidden />
                查看今日研报
              </Button>
              <Button variant="secondary" size="sm" href="/signals" className="rounded-pill">
                <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
                投资机会 ({l2Items.length + l3Items.length})
              </Button>
              <Button variant="secondary" size="sm" href="/signals?tab=risk" className="rounded-pill">
                <AlertTriangle
                  className={clsx("h-3.5 w-3.5", l1Items.length > 0 ? "text-negative" : "text-caution")}
                  aria-hidden
                />
                风险提示 ({l1Items.length})
              </Button>
              <Button variant="secondary" size="sm" href="/trend" className="rounded-pill">
                <Zap className="h-3.5 w-3.5 text-accent" aria-hidden />
                缠论趋势
              </Button>
              <Button variant="secondary" size="sm" href="/trading?tab=journal" className="rounded-pill">
                <BarChart3 className="h-3.5 w-3.5 text-accentCyan" aria-hidden />
                市场复盘
              </Button>
            </div>

            {/* Refresh Rhythm Pill */}
            <div className="inline-flex items-center gap-1 rounded-pill border border-white/85 bg-white/80 p-0.5 text-nano shadow-sm">
              <Clock className="ml-1.5 h-3 w-3 text-muted" aria-hidden />
              {([0, 60, 300] as RefreshRhythm[]).map((sec) => (
                <button
                  key={sec}
                  type="button"
                  onClick={() => setRhythm(sec)}
                  className={clsx(
                    "rounded-pill px-2 py-0.5 font-medium transition-colors",
                    rhythm === sec ? "bg-accent text-white" : "text-muted hover:text-ink",
                  )}
                >
                  {sec === 0 ? "手动" : sec === 60 ? "60s" : "5m"}
                </button>
              ))}
              {rhythm > 0 ? <span className="num px-1 text-[10px] text-muted">{countdown}s</span> : null}
              <button
                type="button"
                onClick={refreshAll}
                disabled={refreshing}
                aria-label="立即刷新全部"
                title="立即刷新全部行情与信号"
                className="flex h-6 w-6 items-center justify-center rounded-pill text-inkSoft hover:bg-accentSoft hover:text-accentStrong"
              >
                <RefreshCw className={clsx("h-3 w-3", refreshing && "animate-spin")} aria-hidden />
              </button>
            </div>
          </div>
        </section>

        {/* Market Overview: Top-Right 3 Frosted Mini Cards with Real Sparklines */}
        <Card className="flex flex-col justify-between xl:col-span-5">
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
                    { id: "macro", label: "跨资产" },
                  ]}
                />
              </div>
            }
          />

          {pulse.state === "loading" ? (
            <LoadingBlock label="正在加载全球主要市场风向标…" rows={2} />
          ) : pulse.state === "error" ? (
            <ErrorBlock title="市场概览加载失败" message={pulse.error} onRetry={() => loadPulse(true)} />
          ) : (
            <div className="px-4 pb-3.5">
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
                    <div className="glass-subcard flex h-full flex-col justify-between p-3 transition-all duration-150 hover:-translate-y-[1px] hover:border-accent/35">
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate text-micro font-medium text-inkSoft" title={card.name}>
                          {card.name}
                        </span>
                        <Pill tone={qm.tone} title={qm.hint}>
                          {qm.short}
                        </Pill>
                      </div>
                      <div className="mt-1">
                        <div className="num text-[20px] font-bold leading-tight tracking-tight text-ink">
                          {formatPulsePrice(card)}
                        </div>
                        <div className="mt-0.5 flex items-center justify-between gap-1 text-micro">
                          {card.price !== null ? <DeltaText value={card.change_percent} /> : <span className="text-muted">—</span>}
                          <span className="num text-[10.5px] text-muted">{card.label}</span>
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
                          <div className="flex h-full items-center text-[10.5px] text-mutedSoft">
                            {card.symbol.startsWith("^") ? "指数快照" : "暂无3M走势"}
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

              <div className="mt-2 flex items-center justify-between text-[10.5px] text-muted">
                <span>
                  {marketTab === "us"
                    ? "美股采用 SPY / QQQ / DIA 真实 ETF 报价（非期货虚标）"
                    : marketTab === "hk"
                      ? "港股核心 ETF：盈富基金 2800.HK · 恒生科技 3033.HK"
                      : marketTab === "cn"
                        ? "A 股核心指数：沪深 300 · 创业板指"
                        : "跨资产：美债 10Y · 黄金 GLD · 波动率 VIX"}
                </span>
                {pulse.data.as_of ? (
                  <span className="num">更新 {formatDateTime(pulse.data.as_of)}</span>
                ) : null}
              </div>
            </div>
          )}
        </Card>
      </div>

      {/* ================================================================ ROW 2: Portfolio (5) | Score + Opps (4) | Risk + Heatmap (3) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        {/* Left 5 cols: Simulated Portfolio Performance */}
        <div className="xl:col-span-5">
          <PortfolioPerformanceCard
            portfolioState={portfolio}
            journal={journal}
            onRetry={loadPortfolio}
          />
        </div>

        {/* Middle 4 cols: AI 3D Score Gauge + Opportunities Watch Table */}
        <div className="flex flex-col gap-3.5 xl:col-span-4">
          {/* AI Investment Score (Real measured_v2 Aggregate) */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5">
                  <span>AI 投资评分</span>
                  <span className="text-micro font-normal text-muted">(观察池总评)</span>
                </span>
              }
              aside={
                <Link href="/screener" className="text-micro font-medium text-accentStrong hover:underline">
                  因子明细 →
                </Link>
              }
            />
            {signals.state === "loading" ? (
              <LoadingBlock label="正在计算三维实测评分…" rows={2} />
            ) : signals.state === "error" ? (
              <ErrorBlock title="评分暂不可用" message={signals.error} onRetry={loadSignals} />
            ) : (
              <div className="px-4 pb-3.5">
                <div className="flex flex-col items-center gap-4 sm:flex-row">
                  <ScoreGauge
                    score={aggregateScores?.composite ?? null}
                    label="三维综合分"
                    size={122}
                  />
                  <div className="w-full min-w-0 flex-1 space-y-2.5">
                    {[
                      {
                        label: "投资价值",
                        value: aggregateScores?.investment ?? null,
                        gradient: "from-[#35C9C1] to-[#2486EC]",
                      },
                      {
                        label: "技术时机",
                        value: aggregateScores?.timing ?? null,
                        gradient: "from-[#45B9F5] to-[#2474E9]",
                      },
                      {
                        label: "风险控制",
                        value: aggregateScores?.riskControl ?? null,
                        gradient: "from-[#26C9BF] to-[#13834F]",
                      },
                    ].map((dim) => (
                      <div key={dim.label} className="flex items-center gap-2.5">
                        <span className="w-16 shrink-0 text-micro font-medium text-inkSoft">
                          {dim.label}
                        </span>
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#DCEBF9]">
                          <div
                            className={clsx(
                              "h-full rounded-full bg-gradient-to-r transition-all duration-500",
                              dim.gradient,
                            )}
                            style={{
                              width: `${dim.value !== null ? Math.max(4, Math.min(100, dim.value)) : 0}%`,
                            }}
                          />
                        </div>
                        <span className="num w-8 shrink-0 text-right text-micro font-semibold text-ink">
                          {dim.value !== null ? Math.round(dim.value) : "—"}
                        </span>
                      </div>
                    ))}
                    <div className="pt-0.5 text-[10.5px] text-muted">
                      覆盖 {signals.data.evaluated_count}/{signals.data.total_count} 标的 ·{" "}
                      <code className="font-mono text-inkSoft">measured_v2</code> 实测口径
                    </div>
                  </div>
                </div>
              </div>
            )}
          </Card>

          {/* Compact Opportunities & Personal Watchlist Table */}
          <Card variant="dense" className="flex flex-1 flex-col overflow-hidden">
            <CardHeader
              title={
                <span className="flex items-center gap-1.5">
                  <span>投资机会观察</span>
                  <span className="num text-micro font-normal text-muted">
                    ({oppTab === "watch" ? watchItems.length : allEvaluatedSignals.length})
                  </span>
                </span>
              }
              aside={
                <SegmentedTabs
                  ariaLabel="筛选机会与自选池"
                  value={oppTab}
                  onChange={setOppTab}
                  size="xs"
                  items={[
                    { id: "all", label: "全部" },
                    { id: "l2", label: `L2 (${l2Items.length})` },
                    { id: "l3", label: "L3" },
                    { id: "watch", label: "自选池" },
                  ]}
                />
              }
            />

            {oppTab === "watch" ? (
              <div className="flex flex-1 flex-col px-4 pb-3.5">
                <form onSubmit={handleAddWatch} className="mb-2.5 flex items-center gap-1.5">
                  <input
                    value={newWatchSym}
                    onChange={(e) => {
                      setNewWatchSym(e.target.value);
                      if (watchErr) setWatchErr(null);
                    }}
                    placeholder="添加代码（TSLA / 0700.HK / 600519.SH）"
                    autoComplete="off"
                    spellCheck={false}
                    className="h-8 min-w-0 flex-1 rounded-control border border-lineStrong bg-white/90 px-2.5 text-micro uppercase text-ink placeholder:normal-case placeholder:text-mutedSoft focus:border-accent focus:outline-none"
                  />
                  <Button type="submit" size="sm" variant="primary" loading={watchBusy} className="h-8 px-2.5">
                    <Plus className="h-3.5 w-3.5" aria-hidden />
                    添加
                  </Button>
                </form>
                {watchErr ? <p className="mb-1.5 text-nano text-negative">{watchErr}</p> : null}

                {watchItems.length === 0 ? (
                  <EmptyBlock title="暂无自选标的" description="可在上方输入代码添加美/港/A 股。" />
                ) : (
                  <div className="max-h-[225px] overflow-y-auto">
                    <table className="w-full border-collapse text-micro">
                      <tbody className="divide-y divide-line/70">
                        {watchItems.map((it) => (
                          <tr key={it.canonical_symbol} className="group hover:bg-accent/[0.04]">
                            <td className="py-1.5 pr-2">
                              <Link
                                href={`/stock/${encodeURIComponent(it.canonical_symbol)}`}
                                onClick={() => rememberSymbol(it.canonical_symbol)}
                                className="num font-semibold text-ink hover:text-accentStrong"
                              >
                                {it.canonical_symbol}
                              </Link>
                              <span className="ml-1.5 text-[10.5px] text-muted">{it.name}</span>
                            </td>
                            <td className="num py-1.5 text-right font-medium text-ink">
                              {it.price !== null ? fmtMoney(it.price, 2, it.currency) : "不可用"}
                            </td>
                            <td className="py-1.5 pl-2 text-right">
                              {it.price !== null ? <DeltaText value={it.change_percent} /> : "—"}
                            </td>
                            <td className="py-1.5 pl-1.5 text-right">
                              <button
                                type="button"
                                onClick={() => handleRemoveWatch(it.canonical_symbol)}
                                aria-label={`移除 ${it.canonical_symbol}`}
                                className="rounded p-1 text-mutedSoft opacity-0 transition-opacity hover:bg-negativeSoft hover:text-negative group-hover:opacity-100 focus:opacity-100"
                              >
                                <Trash2 className="h-3 w-3" aria-hidden />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ) : signals.state === "loading" ? (
              <LoadingBlock label="正在扫描机会排行…" rows={3} />
            ) : signals.state === "error" ? (
              <ErrorBlock title="机会列表加载失败" message={signals.error} onRetry={loadSignals} />
            ) : filteredOpps.length === 0 ? (
              <EmptyBlock
                title={oppTab === "l2" ? "当前无满足 L2 阈值的标的" : "暂无可展示标的"}
                description="L2 为严苛量化初筛待复核候选，可前往「选股雷达」扩展扫描范围。"
              />
            ) : (
              <div className="overflow-x-auto px-2 pb-3">
                <table className="w-full border-collapse text-micro">
                  <thead>
                    <tr className="border-b border-line text-[10.5px] text-muted">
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
                      const lv = signalLevelMeta(item.decision?.level);
                      const shortLv =
                        item.decision?.level === "L1"
                          ? "L1 风险"
                          : item.decision?.level === "L2"
                            ? "L2 复核"
                            : "L3 观察";
                      return (
                        <tr key={item.symbol} className="transition-colors hover:bg-accent/[0.045]">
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
                              <span className="hidden max-w-[68px] truncate text-[10.5px] text-muted 2xl:inline">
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
                            {p !== null ? fmtMoney(p) : "不可用"}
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
          </Card>
        </div>

        {/* Right 3 cols: Risk Monitor + Real US Sector ETF Heatmap */}
        <div className="flex flex-col gap-3.5 xl:col-span-3">
          {/* Risk Monitoring Card */}
          <Card>
            <CardHeader
              title="风险监控"
              aside={<Pill tone={riskBadge.tone}>{riskBadge.text}</Pill>}
            />
            <div className="px-4 pb-3.5">
              <div className="flex items-center gap-2.5">
                <RiskGauge
                  riskScore={aggregateScores?.risk ?? null}
                  label="风险均分"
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
                        vixLevel !== null && vixLevel >= 25 ? "text-negative" : "text-ink",
                      )}
                    >
                      {vixLevel !== null ? fmtNumber(vixLevel, 2) : "—"}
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
                        l1Items.length > 0 ? "text-negative" : "text-positive",
                      )}
                    >
                      {l1Items.length} 项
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
                      {top3ConcentrationPct !== null ? `${top3ConcentrationPct.toFixed(1)}%` : "—"}
                    </span>
                  </div>
                </div>
              </div>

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

          {/* Real Equal-Weight US Sector ETF Heatmap */}
          <SectorHeatmapCard refreshSignal={refreshTick} />
        </div>
      </div>

      {/* ================================================================ ROW 3: Actionable Signals/Movers (4) | Live News & Research (4) | AI Daily Highlights (4) */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-12">
        {/* Col 1-4: Deduplicated Actionable Signals + Movers + Earnings Radar */}
        <Card className="flex flex-col xl:col-span-4">
          <CardHeader
            title="信号计划与异动雷达"
            aside={
              <Link
                href="/signals"
                className="inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
              >
                信号中心 <ChevronRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            }
          />
          <div className="flex flex-1 flex-col justify-between gap-3 px-4 pb-4">
            {/* Priority: L1 exits or L2 trade plans with manual review button */}
            {l1Items.length > 0 || l2Items.length > 0 ? (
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
                        <Pill tone="negative">L1 风险退出</Pill>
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
                        <Pill tone="caution">L2 待复核</Pill>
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
              <div className="rounded-subcard border border-line bg-white/65 px-3 py-2.5 text-micro text-muted">
                当前无 L1 风险退出或 L2 待复核交易计划，保持纪律等待高置信度共振信号。
              </div>
            )}

            {/* Watchlist Intraday Movers & Upcoming Earnings */}
            <div className="space-y-2 border-t border-line pt-2.5">
              <div className="flex items-center gap-1.5 text-micro font-semibold text-inkSoft">
                <Flame className="h-3.5 w-3.5 text-caution" aria-hidden />
                <span>自选显著异动（日涨跌 ≥ 3%）</span>
              </div>
              {pulse.state === "ready" && pulse.data.movers.length > 0 ? (
                <ul className="space-y-1">
                  {pulse.data.movers.slice(0, 4).map((m) => (
                    <li
                      key={m.symbol}
                      className="flex items-center justify-between gap-2 rounded-[10px] bg-white/75 px-2.5 py-1.5 text-micro"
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
                <p className="text-nano text-muted">当前自选暂无 ≥ 3% 显著异动。</p>
              )}

              {pulse.state === "ready" && pulse.data.earnings_radar.upcoming.length > 0 ? (
                <div className="pt-1">
                  <div className="mb-1 flex items-center gap-1 text-[10.5px] font-semibold text-muted">
                    <CalendarClock className="h-3 w-3 text-accent" aria-hidden />
                    近期财报窗口
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {pulse.data.earnings_radar.upcoming.slice(0, 4).map((e) => (
                      <Link
                        key={e.symbol}
                        href={`/research?symbol=${encodeURIComponent(e.symbol)}`}
                        className="inline-flex items-center gap-1 rounded-pill border border-white/85 bg-white/80 px-2 py-0.5 text-nano font-medium text-ink hover:border-accent/40"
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
              title="AI 今日要点"
              aside={
                <Link
                  href="/research"
                  className="inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
                >
                  深度研报 <ChevronRight className="h-3.5 w-3.5" aria-hidden />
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

          {/* Honest Brief Source Footer + Quick Generate */}
          <div className="relative z-10 mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-line bg-white/55 px-4 py-2.5 text-micro">
            <div className="flex items-center gap-1.5 text-muted">
              <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
              {brief.state === "ready" && brief.data.date ? (
                <span>
                  晨报基线 <span className="num font-medium text-inkSoft">{brief.data.date}</span>
                </span>
              ) : (
                <span>实时规则化汇总（非主观预测）</span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => loadBrief(true)}
                disabled={generatingBrief}
                className="text-micro font-medium text-accentStrong hover:underline disabled:opacity-50"
              >
                {generatingBrief ? "生成中…" : "生成今日晨报"}
              </button>
              <Link
                href="/signals"
                className="inline-flex items-center gap-0.5 text-micro font-medium text-inkSoft hover:text-accentStrong"
              >
                全文 <ArrowRight className="h-3 w-3" aria-hidden />
              </Link>
            </div>
          </div>
        </Card>
      </div>

      {/* Compact Glacier Glass Data Trust & Quality Provenance Strip */}
      <TrustPanel
        watchItems={watchItems}
        pulseCards={
          pulse.state === "ready"
            ? [
                ...pulse.data.markets.us,
                ...pulse.data.markets.hk,
                ...pulse.data.markets.cn,
                ...pulse.data.markets.macro,
              ]
            : []
        }
      />

      {/* Trade Plan Confirmation Modal (preserves mandatory human confirmation) */}
      {activePlan?.trade_plan ? (
        <TradePlanModal
          plan={activePlan.trade_plan}
          open={Boolean(activePlan?.trade_plan)}
          onClose={() => setActivePlan(null)}
          onExecuted={() => {
            setActivePlan(null);
            loadPortfolio();
            loadSignals();
            loadTradingMeta();
          }}
        />
      ) : null}
    </div>
  );
}

function TrustPanel({
  watchItems,
  pulseCards,
}: {
  watchItems: WatchlistQuote[];
  pulseCards: PulseCard[];
}) {
  const stats = { REALTIME: 0, DELAYED: 0, EOD: 0, STALE: 0, UNAVAILABLE: 0, UNKNOWN: 0 };
  const all = [...watchItems, ...pulseCards];
  for (const q of all) {
    const k = q.quality_status;
    if (k === "REALTIME" || k === "DELAYED" || k === "EOD" || k === "STALE" || k === "UNAVAILABLE") {
      stats[k] += 1;
    } else {
      stats.UNKNOWN += 1;
    }
  }
  const rows: { label: string; tone: PillTone; value: number }[] = [
    { label: "实时", tone: "positive", value: stats.REALTIME },
    { label: "延迟", tone: "caution", value: stats.DELAYED },
    { label: "收盘", tone: "neutral", value: stats.EOD },
    { label: "缓存", tone: "caution", value: stats.STALE },
    { label: "不可用", tone: "negative", value: stats.UNAVAILABLE },
  ];

  return (
    <Card className="px-4 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2.5 text-micro">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
            <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
            数据质量与可信度分布
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            {rows.map((r) => (
              <Pill key={r.label} tone={r.value > 0 ? r.tone : "neutral"}>
                {r.label} <span className="num font-semibold">{r.value}</span>
              </Pill>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-3 text-nano text-muted">
          <span className="hidden sm:inline">缺失行情显式标注「不可用」，绝不伪造 0 或假曲线</span>
          <Link href="/settings" className="font-medium text-accentStrong hover:underline">
            数据源健康 →
          </Link>
        </div>
      </div>
    </Card>
  );
}
