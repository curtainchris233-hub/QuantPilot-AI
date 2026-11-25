"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import {
  AlertTriangle,
  ArrowRight,
  BookOpenText,
  CalendarClock,
  ClipboardCheck,
  Clock,
  Flame,
  Gauge,
  Globe2,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  Wallet,
} from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchActiveSignals,
  fetchBars,
  fetchDailyBrief,
  fetchPortfolio,
  fetchWorkbenchPulse,
  removeWatchlistItem,
  type ActiveSignals,
  type Bar,
  type DailyBrief,
  type MarketSession,
  type Portfolio,
  type PulseCard,
  type QualityStatus,
  type SignalItem,
  type WatchlistQuote,
  type WorkbenchPulse,
} from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";
import { BriefPreview } from "@/components/BriefMarkdown";
import { rememberSymbol } from "@/components/Navbar";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import {
  Badge,
  Button,
  Card,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  Sparkline,
  fmtMoney,
  fmtNumber,
  formatDateTime,
  type PillTone,
} from "@/components/ui";

/* ------------------------------------------------------------------ types */

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

type PulseRegionTab = "all" | "us" | "hk" | "cn" | "macro";
type WatchFilter = "all" | "us_equity" | "hk_equity" | "a_share";
type RefreshRhythm = 0 | 60 | 300;

const SPARK_POINTS = 30;

const PULSE_TABS: { id: PulseRegionTab; label: string }[] = [
  { id: "all", label: "全球总览" },
  { id: "us", label: "美股" },
  { id: "hk", label: "港股" },
  { id: "cn", label: "A 股" },
  { id: "macro", label: "跨资产" },
];

const WATCH_FILTERS: { id: WatchFilter; label: string }[] = [
  { id: "all", label: "全部" },
  { id: "us_equity", label: "美股" },
  { id: "hk_equity", label: "港股" },
  { id: "a_share", label: "A 股" },
];

const QUALITY_META: Record<string, { short: string; tone: PillTone; hint: string }> = {
  REALTIME: { short: "实时", tone: "positive", hint: "行情源标记为实时" },
  DELAYED: { short: "延迟", tone: "caution", hint: "行情有延迟，不是实时价" },
  EOD: { short: "收盘", tone: "neutral", hint: "日终收盘行情（非盘中实时）" },
  STALE: { short: "缓存", tone: "caution", hint: "来自本地缓存的旧行情" },
  UNAVAILABLE: { short: "不可用", tone: "negative", hint: "网关未取到有效行情" },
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

function errText(e: unknown, fallback: string): { message: string; code?: string } {
  const err = e as ApiError | undefined;
  return { message: err?.message || fallback, code: err?.code };
}

function normSymbol(raw?: string | null): string {
  return (raw || "").trim().toUpperCase();
}

function closeSeries(bars: Bar[], limit = SPARK_POINTS): (number | null)[] {
  return bars.slice(-limit).map((b) =>
    b && typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null,
  );
}

function realPointCount(series: (number | null)[]): number {
  return series.reduce<number>((n, v) => (v === null ? n : n + 1), 0);
}

function usablePrice(q?: { price?: number | null; quality_status?: string | null } | null): number | null {
  if (!q || q.quality_status === "UNAVAILABLE") return null;
  if (typeof q.price !== "number" || !Number.isFinite(q.price) || q.price <= 0) return null;
  return q.price;
}

function usableChange(q?: { change_percent?: number | null } | null, price?: number | null): number | null {
  if (!q || price === null || price === undefined) return null;
  if (typeof q.change_percent !== "number" || !Number.isFinite(q.change_percent)) return null;
  return q.change_percent;
}

function regimeMeta(regime?: string | null): { text: string; tone: PillTone; hint: string } {
  switch (regime) {
    case "NORMAL":
      return { text: "常态波动", tone: "neutral", hint: "网关按 VIX 阈值判定为常态波动" };
    case "HIGH_VOLATILITY":
      return { text: "高波动警戒", tone: "negative", hint: "VIX > 25，高波动环境" };
    case "COMPLACENT":
      return { text: "低波动平稳", tone: "caution", hint: "VIX < 14，市场波动偏低" };
    default:
      return { text: "市场状态 —", tone: "neutral", hint: "VIX 不可用时不做臆测" };
  }
}

function sessionTone(status: string): PillTone {
  if (status === "OPEN") return "positive";
  if (status === "PRE_MARKET" || status === "AFTER_HOURS") return "caution";
  return "neutral";
}

function formatPulsePrice(card: PulseCard): string {
  if (card.price === null || card.quality_status === "UNAVAILABLE") return "不可用";
  if (card.unit === "YIELD") return `${fmtNumber(card.price, 2)}%`;
  if (card.unit === "INDEX") return fmtNumber(card.price, 2);
  return fmtMoney(card.price, 2, card.currency);
}

/* ------------------------------------------------------------------- page */

export default function WorkspacePage() {
  const router = useRouter();

  const [pulse, setPulse] = useState<LoadState<WorkbenchPulse>>({ state: "loading" });
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [bars, setBars] = useState<Record<string, LoadState<Bar[]>>>({});

  const [pulseTab, setPulseTab] = useState<PulseRegionTab>("all");
  const [watchFilter, setWatchFilter] = useState<WatchFilter>("all");
  const [rhythm, setRhythm] = useState<RefreshRhythm>(60);
  const [countdown, setCountdown] = useState<number>(60);
  const [newsRefreshTick, setNewsRefreshTick] = useState(0);

  const [query, setQuery] = useState("");
  const [searchError, setSearchError] = useState<string | null>(null);
  const [newWatchSym, setNewWatchSym] = useState("");
  const [watchBusy, setWatchBusy] = useState(false);
  const [watchErr, setWatchErr] = useState<string | null>(null);

  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const barsLoadedRef = useRef<Set<string>>(new Set());

  /* --------------------------------------------------------- data loaders */

  const loadPulse = useCallback(async (force = false) => {
    setPulse((prev) => (prev.state === "ready" && force ? prev : { state: "loading" }));
    try {
      setPulse({ state: "ready", data: await fetchWorkbenchPulse(force) });
    } catch (e) {
      const { message, code } = errText(e, "获取跨市场脉搏失败");
      setPulse({ state: "error", error: message, code });
    }
  }, []);

  const loadSignals = useCallback(async () => {
    setSignals({ state: "loading" });
    try {
      setSignals({ state: "ready", data: await fetchActiveSignals() });
    } catch (e) {
      const { message, code } = errText(e, "获取提醒失败");
      setSignals({ state: "error", error: message, code });
    }
  }, []);

  const loadBrief = useCallback(async () => {
    setBrief({ state: "loading" });
    try {
      setBrief({ state: "ready", data: await fetchDailyBrief(false) });
    } catch (e) {
      const { message, code } = errText(e, "获取投研日报失败");
      setBrief({ state: "error", error: message, code });
    }
  }, []);

  const loadPortfolio = useCallback(async () => {
    setPortfolio({ state: "loading" });
    try {
      setPortfolio({ state: "ready", data: await fetchPortfolio() });
    } catch (e) {
      const { message, code } = errText(e, "获取模拟账户失败");
      setPortfolio({ state: "error", error: message, code });
    }
  }, []);

  const loadBarsFor = useCallback(async (symbols: string[]) => {
    const targets = Array.from(new Set(symbols.map(normSymbol).filter(Boolean)));
    if (!targets.length) return;
    setBars((prev) => {
      const next = { ...prev };
      for (const s of targets) next[s] = { state: "loading" };
      return next;
    });
    await Promise.all(
      targets.map(async (symbol) => {
        try {
          const data = await fetchBars(symbol, "3mo");
          setBars((prev) => ({
            ...prev,
            [symbol]: { state: "ready", data: Array.isArray(data) ? data : [] },
          }));
        } catch (e) {
          const { message, code } = errText(e, `获取 ${symbol} 历史行情失败`);
          setBars((prev) => ({ ...prev, [symbol]: { state: "error", error: message, code } }));
        }
      }),
    );
  }, []);

  useEffect(() => {
    loadPulse(false);
    loadSignals();
    loadBrief();
    loadPortfolio();
  }, [loadPulse, loadSignals, loadBrief, loadPortfolio]);

  const watchItems = useMemo(
    () => (pulse.state === "ready" ? pulse.data.watchlist.items : []),
    [pulse],
  );

  useEffect(() => {
    const syms = watchItems.map((it) => normSymbol(it.canonical_symbol));
    const fresh = syms.filter((s) => !barsLoadedRef.current.has(s));
    if (!fresh.length) return;
    fresh.forEach((s) => barsLoadedRef.current.add(s));
    loadBarsFor(fresh);
  }, [watchItems, loadBarsFor]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    barsLoadedRef.current.clear();
    setNewsRefreshTick((t) => t + 1);
    await Promise.all([loadPulse(true), loadSignals(), loadBrief(), loadPortfolio()]);
    setCountdown(rhythm || 60);
    setRefreshing(false);
  }, [loadPulse, loadSignals, loadBrief, loadPortfolio, rhythm]);

  // Controlled auto-refresh timer (automatically pauses when tab is hidden)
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

  const runSearch = (dest: "stock" | "trend" | "research" = "stock") => {
    const symbol = query.trim().toUpperCase();
    if (!symbol) {
      setSearchError("请输入股票代码，如 NVDA、0700.HK 或 600519.SH。");
      return;
    }
    if (!/^[A-Z0-9.^-]{1,16}$/.test(symbol)) {
      setSearchError("代码格式不正确，支持美股、港股（.HK）与 A 股（6 位数字/.SH/.SZ/.BJ）。");
      return;
    }
    setSearchError(null);
    rememberSymbol(symbol);
    if (dest === "research") {
      router.push(`/research?symbol=${encodeURIComponent(symbol)}`);
    } else if (dest === "trend") {
      router.push(`/trend?symbol=${encodeURIComponent(symbol)}`);
    } else {
      router.push(`/stock/${encodeURIComponent(symbol)}`);
    }
  };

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
      setWatchErr((err as ApiError).message || "添加自选失败");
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
      setWatchErr((err as ApiError).message || "移除自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const pulseCards = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    if (pulseTab === "all") return [...m.us, ...m.hk, ...m.cn, ...m.macro];
    return m[pulseTab] || [];
  }, [pulse, pulseTab]);

  const filteredWatch = useMemo(() => {
    if (watchFilter === "all") return watchItems;
    return watchItems.filter((it) => it.market === watchFilter);
  }, [watchItems, watchFilter]);

  const l1Items = signals.state === "ready" ? signals.data.l1_risk_exits || [] : [];
  const l2Items = signals.state === "ready" ? signals.data.l2_trade_opportunities || [] : [];
  const sessions: MarketSession[] = pulse.state === "ready" ? pulse.data.sessions : [];
  const vixLevel = pulse.state === "ready" && pulse.data.vix_available ? pulse.data.vix_level : null;
  const regime =
    pulse.state === "ready" && vixLevel !== null ? regimeMeta(pulse.data.market_regime) : null;

  return (
    <div className="space-y-3">
      {/* ------------------------------------------------ Header & Session Clock */}
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
            <Gauge className="h-3.5 w-3.5 text-accent" aria-hidden />
            <span>个人跨市场投资工作台</span>
            {sessions.map((s) => (
              <Pill key={s.market} tone={sessionTone(s.status)} title={`${s.timezone} ${s.local_time}`}>
                {s.label} {s.status_label}
                <span className="num opacity-80">{s.local_time}</span>
              </Pill>
            ))}
          </div>
          <h1 className="mt-1 text-h1 font-semibold tracking-tight text-ink">今日市场动态与分析</h1>
          <p className="text-label text-muted">
            先扫美/港/A 股脉搏与实时快讯，一键展开证据链影响分析或进入专业 K 线与 AI 研报。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className="inline-flex items-center rounded-control border border-lineStrong bg-white p-0.5 text-micro"
            role="group"
            aria-label="自动刷新节奏"
          >
            <Clock className="mx-1.5 h-3.5 w-3.5 text-muted" aria-hidden />
            {([0, 60, 300] as RefreshRhythm[]).map((sec) => (
              <button
                key={sec}
                type="button"
                onClick={() => setRhythm(sec)}
                className={clsx(
                  "rounded px-2 py-0.5 font-medium transition-colors",
                  rhythm === sec ? "bg-accent text-white" : "text-inkSoft hover:bg-canvas",
                )}
              >
                {sec === 0 ? "手动" : sec === 60 ? "60s" : "5m"}
              </button>
            ))}
            {rhythm > 0 ? (
              <span className="num px-1.5 text-nano text-muted">{countdown}s</span>
            ) : null}
          </div>

          <Button variant="secondary" size="sm" onClick={refreshAll} loading={refreshing}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            刷新全部
          </Button>
        </div>
      </header>

      {/* ------------------------------------------------ Quick Search + VIX Bar */}
      <Card>
        <div className="flex flex-col gap-2 p-3 md:flex-row md:items-center">
          <form
            role="search"
            className="min-w-0 flex-1"
            onSubmit={(e) => {
              e.preventDefault();
              runSearch("stock");
            }}
          >
            <label htmlFor="qp-symbol-search" className="sr-only">
              按股票代码打开研究页
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                id="qp-symbol-search"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  if (searchError) setSearchError(null);
                }}
                placeholder="输入代码直达个股、缠论趋势或 AI 研报（美股 NVDA / 港股 0700.HK / A股 600519.SH）"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                className="h-10 w-full rounded-control border border-lineStrong bg-panel pl-9 pr-56 text-body text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
              />
              <div className="absolute right-1.5 top-1/2 flex -translate-y-1/2 items-center gap-1">
                <Button type="button" size="sm" variant="secondary" onClick={() => runSearch("trend")}>
                  缠论趋势
                </Button>
                <Button type="button" size="sm" variant="secondary" onClick={() => runSearch("research")}>
                  AI 研报
                </Button>
                <Button type="submit" size="sm" variant="primary">
                  看个股
                </Button>
              </div>
            </div>
          </form>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            {regime ? (
              <Pill tone={regime.tone} title={regime.hint}>
                {regime.text}
              </Pill>
            ) : (
              <Pill tone="neutral" title="^VIX 不可用时不臆测市场状态">
                市场状态 —
              </Pill>
            )}
            <Pill
              tone={
                vixLevel === null
                  ? "neutral"
                  : vixLevel >= 25
                    ? "negative"
                    : vixLevel < 14
                      ? "caution"
                      : "neutral"
              }
            >
              VIX <span className="num">{vixLevel !== null ? fmtNumber(vixLevel, 2) : "—"}</span>
            </Pill>
          </div>
        </div>
        {searchError ? (
          <div role="alert" className="border-t border-line px-3 py-1.5 text-micro text-negative">
            {searchError}
          </div>
        ) : null}
      </Card>

      {/* ------------------------------------------------ Cross-Market Global Pulse */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
          <div className="flex items-center gap-2">
            <Globe2 className="h-4 w-4 text-accent" aria-hidden />
            <h2 className="text-body font-semibold text-ink">全球跨市场脉搏</h2>
            {pulse.state === "ready" ? (
              <span className="num text-nano text-muted">
                快照 {formatDateTime(pulse.data.as_of)}
              </span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label="市场脉搏分区">
            {PULSE_TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={pulseTab === t.id}
                onClick={() => setPulseTab(t.id)}
                className={clsx(
                  "rounded-control px-2 py-0.5 text-micro font-medium transition-colors",
                  pulseTab === t.id
                    ? "bg-accent text-white"
                    : "text-inkSoft hover:bg-canvas",
                )}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {pulse.state === "loading" ? (
          <LoadingBlock label="正在读取美/港/A 股与跨资产风向标…" rows={2} />
        ) : pulse.state === "error" ? (
          <ErrorBlock title="跨市场脉搏加载失败" message={pulse.error} onRetry={() => loadPulse(true)} />
        ) : (
          <div className="grid grid-cols-2 gap-2 p-3 sm:grid-cols-3 lg:grid-cols-5">
            {pulseCards.map((card) => {
              const qm = qualityMeta(card.quality_status);
              const clickable = !card.symbol.startsWith("^");
              const inner = (
                <div className="flex h-full flex-col justify-between rounded-control border border-line bg-panelAlt px-2.5 py-2 transition-colors hover:border-accent/50">
                  <div className="flex items-center justify-between gap-1">
                    <span className="num text-label font-semibold text-ink">{card.label}</span>
                    <Pill tone={qm.tone} title={qm.hint}>
                      {qm.short}
                    </Pill>
                  </div>
                  <div className="truncate text-nano text-muted">{card.name}</div>
                  <div className="mt-1.5 flex items-baseline justify-between gap-1">
                    <span className="num text-body font-semibold text-ink">
                      {formatPulsePrice(card)}
                    </span>
                    {card.price !== null ? <DeltaText value={card.change_percent} /> : null}
                  </div>
                </div>
              );
              return clickable ? (
                <Link
                  key={card.symbol}
                  href={`/stock/${encodeURIComponent(card.symbol)}`}
                  onClick={() => rememberSymbol(card.symbol)}
                >
                  {inner}
                </Link>
              ) : (
                <div key={card.symbol}>{inner}</div>
              );
            })}
          </div>
        )}
      </Card>

      {/* ------------------------------------------------ Main 2-Column Workbench */}
      <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start lg:gap-4">
        {/* Main Column */}
        <div className="min-w-0 space-y-3">
          {/* L1 Risk Alerts (top priority when triggered) */}
          {l1Items.length > 0 ? (
            <Card>
              <PanelHeader
                icon={<AlertTriangle className="h-3.5 w-3.5 text-negative" aria-hidden />}
                title={
                  <span className="flex items-center gap-1.5">
                    L1 风险预警（优先复核）
                    <Pill tone="negative">{l1Items.length}</Pill>
                  </span>
                }
                hint="触发风险退出或高波动条件的标的，请优先于机会信号核查。"
                aside={
                  <Button size="sm" variant="secondary" href="/signals?tab=risk">
                    风险明细
                  </Button>
                }
              />
              <ul className="divide-y divide-line">
                {l1Items.map((item) => {
                  const p = usablePrice(item);
                  const chg = usableChange(item, p);
                  return (
                    <li
                      key={item.symbol}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num text-label font-semibold text-ink hover:text-accent"
                        >
                          {item.symbol}
                        </Link>
                        <span className="truncate text-micro text-inkSoft">
                          {item.decision.title || "风险条件触发"}
                        </span>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="num text-label font-medium text-ink">
                          {p !== null ? fmtMoney(p) : "不可用"}
                        </span>
                        {chg !== null ? <DeltaText value={chg} /> : null}
                        <Pill tone="negative">风险 {item.scores?.risk ?? "—"}</Pill>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </Card>
          ) : null}

          {/* Core: Live Market News & Impact Analysis Feed */}
          <NewsFeedPanel refreshSignal={newsRefreshTick} />

          {/* L2 Review Candidates */}
          <Card>
            <PanelHeader
              icon={<ClipboardCheck className="h-3.5 w-3.5 text-accent" aria-hidden />}
              title={
                <span className="flex items-center gap-1.5">
                  L2 待人工复核机会
                  <Pill tone={l2Items.length ? "accent" : "neutral"}>{l2Items.length}</Pill>
                </span>
              }
              hint="仅代表量化规则命中，须人工复核图表、财报与风险收益比后再决定是否模拟下单。"
              aside={
                <Link href="/signals" className="text-micro font-medium text-accent hover:underline">
                  提醒中心 →
                </Link>
              }
            />
            {signals.state === "loading" ? (
              <LoadingBlock label="正在评估量化信号…" rows={2} />
            ) : signals.state === "error" ? (
              <ErrorBlock title="提醒加载失败" message={signals.error} onRetry={loadSignals} />
            ) : l2Items.length === 0 ? (
              <EmptyBlock
                title="当前没有满足 L2 阈值的标的"
                description="可在「股票筛选」扫描更多市场，或在「数据与设置」调整阈值。"
                action={
                  <Button size="sm" variant="secondary" href="/screener">
                    打开多因子筛选
                  </Button>
                }
              />
            ) : (
              <ul className="divide-y divide-line">
                {l2Items.map((item) => {
                  const p = usablePrice(item);
                  return (
                    <li
                      key={item.symbol}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Link
                            href={`/stock/${encodeURIComponent(item.symbol)}`}
                            className="num text-label font-semibold text-ink hover:text-accent"
                          >
                            {item.symbol}
                          </Link>
                          <span className="truncate text-micro text-muted">{item.name}</span>
                          <Badge tone="accent">待人工复核</Badge>
                        </div>
                        <div className="mt-0.5 flex flex-wrap gap-2 text-nano text-muted">
                          <span className="num">价值 {item.scores?.investment ?? "—"}</span>
                          <span className="num">时机 {item.scores?.timing ?? "—"}</span>
                          <span className="num">风险 {item.scores?.risk ?? "—"}</span>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="ghost"
                          href={`/research?symbol=${encodeURIComponent(item.symbol)}`}
                        >
                          AI 研报
                        </Button>
                        {item.trade_plan ? (
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={p === null}
                            onClick={() => setActivePlan(item)}
                          >
                            查看计划
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="primary"
                            href={`/stock/${encodeURIComponent(item.symbol)}`}
                          >
                            个股研究
                          </Button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          {/* Daily Brief */}
          <Card>
            <PanelHeader
              icon={<BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />}
              title="每日投研晨报（规则化汇总）"
              hint="基于最新行情与三维评分拼装的每日复盘摘要；深度个股研报请使用「AI 研报」中心。"
              aside={
                <Link href="/research" className="text-micro font-medium text-accent hover:underline">
                  进入 AI 研报中心 →
                </Link>
              }
            />
            {brief.state === "loading" ? (
              <LoadingBlock label="正在加载每日晨报…" rows={3} />
            ) : brief.state === "error" ? (
              <ErrorBlock title="晨报加载失败" message={brief.error} onRetry={loadBrief} />
            ) : (
              <div className="px-3 pb-3">
                <BriefPreview markdown={brief.data.markdown || ""} />
              </div>
            )}
          </Card>
        </div>

        {/* Right Rail */}
        <aside className="mt-3 space-y-3 lg:sticky lg:top-4 lg:mt-0">
          {/* Interactive Personal Multi-Market Watchlist */}
          <Card>
            <div className="border-b border-line px-3 py-2.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-body font-semibold text-ink">
                  我的自选池
                  <span className="num ml-1.5 text-micro font-normal text-muted">
                    ({watchItems.length})
                  </span>
                </h2>
                <div className="flex items-center gap-0.5">
                  {WATCH_FILTERS.map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setWatchFilter(f.id)}
                      className={clsx(
                        "rounded px-1.5 py-0.5 text-nano font-medium transition-colors",
                        watchFilter === f.id
                          ? "bg-accentSoft text-accentStrong"
                          : "text-muted hover:bg-canvas hover:text-ink",
                      )}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>

              <form onSubmit={handleAddWatch} className="mt-2 flex items-center gap-1.5">
                <input
                  value={newWatchSym}
                  onChange={(e) => {
                    setNewWatchSym(e.target.value);
                    if (watchErr) setWatchErr(null);
                  }}
                  placeholder="添加代码（如 TSLA / 3690.HK / 000858）"
                  autoComplete="off"
                  spellCheck={false}
                  className="min-w-0 flex-1 rounded-control border border-lineStrong bg-white px-2 py-1 text-micro uppercase text-ink placeholder:normal-case placeholder:text-mutedSoft focus:border-accent focus:outline-none"
                />
                <Button type="submit" size="sm" variant="primary" loading={watchBusy}>
                  <Plus className="h-3.5 w-3.5" aria-hidden />
                  添加
                </Button>
              </form>
              {watchErr ? <p className="mt-1 text-nano text-negative">{watchErr}</p> : null}
            </div>

            {pulse.state === "loading" ? (
              <LoadingBlock rows={4} />
            ) : filteredWatch.length === 0 ? (
              <EmptyBlock title="暂无自选标的" description="可在上方输入美/港/A 股代码一键添加。" />
            ) : (
              <ul className="divide-y divide-line">
                {filteredWatch.map((item: WatchlistQuote) => {
                  const key = normSymbol(item.canonical_symbol);
                  const barState = bars[key];
                  const series = barState?.state === "ready" ? closeSeries(barState.data) : [];
                  const hasSpark = realPointCount(series) >= 2;
                  const qm = qualityMeta(item.quality_status);
                  return (
                    <li
                      key={item.canonical_symbol}
                      className="group flex items-center justify-between gap-2 px-3 py-2 transition-colors hover:bg-panelAlt"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <Link
                            href={`/stock/${encodeURIComponent(item.canonical_symbol)}`}
                            onClick={() => rememberSymbol(item.canonical_symbol)}
                            className="num text-label font-semibold text-ink hover:text-accent"
                          >
                            {item.canonical_symbol}
                          </Link>
                          {item.in_portfolio ? <Pill tone="accent">持仓</Pill> : null}
                          <span className="truncate text-nano text-muted">{item.name}</span>
                        </div>
                        <div className="mt-0.5 flex items-center gap-2 text-nano text-muted">
                          <span title={qm.hint}>{qm.short}</span>
                          <Link
                            href={`/trend?symbol=${encodeURIComponent(item.canonical_symbol)}`}
                            onClick={() => rememberSymbol(item.canonical_symbol)}
                            className="text-accent hover:underline"
                          >
                            缠论趋势
                          </Link>
                          <Link
                            href={`/research?symbol=${encodeURIComponent(item.canonical_symbol)}`}
                            className="text-accent hover:underline"
                          >
                            AI 研报
                          </Link>
                        </div>
                      </div>

                      <div className="hidden w-14 shrink-0 sm:block">
                        {hasSpark ? (
                          <Sparkline data={series} width={56} height={22} />
                        ) : (
                          <span className="text-nano text-mutedSoft">—</span>
                        )}
                      </div>

                      <div className="shrink-0 text-right">
                        <div className="num text-label font-semibold text-ink">
                          {item.price !== null
                            ? fmtMoney(item.price, 2, item.currency)
                            : "不可用"}
                        </div>
                        <div className="text-nano">
                          {item.price !== null ? <DeltaText value={item.change_percent} /> : "—"}
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => handleRemoveWatch(item.canonical_symbol)}
                        title={`从自选移除 ${item.canonical_symbol}`}
                        aria-label={`移除 ${item.canonical_symbol}`}
                        className="rounded p-1 text-mutedSoft opacity-0 transition-opacity hover:bg-negativeSoft hover:text-negative group-hover:opacity-100 focus:opacity-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          {/* Intraday Movers + Upcoming Earnings Radar */}
          <Card>
            <PanelHeader
              icon={<Flame className="h-3.5 w-3.5 text-caution" aria-hidden />}
              title="异动与近期财报雷达"
              hint="仅展示实盘日涨跌 ≥ 3% 的自选异动及已披露的真实财报倒计时。"
            />
            <div className="space-y-3 border-t border-line px-3 py-2.5">
              {/* Movers */}
              <div>
                <div className="text-nano font-semibold uppercase tracking-wide text-muted">
                  自选显著异动
                </div>
                {pulse.state === "ready" && pulse.data.movers.length > 0 ? (
                  <ul className="mt-1.5 space-y-1">
                    {pulse.data.movers.map((m) => (
                      <li
                        key={m.symbol}
                        className="flex items-center justify-between gap-2 rounded bg-panelAlt px-2 py-1 text-micro"
                      >
                        <Link
                          href={`/stock/${encodeURIComponent(m.symbol)}`}
                          className="num font-semibold text-ink hover:text-accent"
                        >
                          {m.symbol}
                        </Link>
                        <span className="truncate text-nano text-muted">{m.reason}</span>
                        <DeltaText value={m.change_percent} />
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-micro text-muted">当前自选暂无 ≥ 3% 的显著日内异动。</p>
                )}
              </div>

              {/* Earnings Countdown */}
              <div className="border-t border-line/70 pt-2.5">
                <div className="flex items-center gap-1 text-nano font-semibold uppercase tracking-wide text-muted">
                  <CalendarClock className="h-3 w-3 text-accent" aria-hidden />
                  近期财报倒计时
                </div>
                {pulse.state === "ready" && pulse.data.earnings_radar.upcoming.length > 0 ? (
                  <ul className="mt-1.5 space-y-1">
                    {pulse.data.earnings_radar.upcoming.slice(0, 6).map((e) => (
                      <li
                        key={e.symbol}
                        className="flex items-center justify-between gap-2 rounded bg-panelAlt px-2 py-1 text-micro"
                      >
                        <div className="flex items-center gap-1.5">
                          <Link
                            href={`/research?symbol=${encodeURIComponent(e.symbol)}`}
                            className="num font-semibold text-ink hover:text-accent"
                          >
                            {e.symbol}
                          </Link>
                          {e.in_portfolio ? <Pill tone="accent">持仓</Pill> : null}
                        </div>
                        <Pill tone={e.urgency === "HIGH" ? "negative" : e.urgency === "MEDIUM" ? "caution" : "neutral"}>
                          {e.next_earnings_days === 0 ? "今日财报" : `${e.next_earnings_days} 天后`}
                        </Pill>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-micro text-muted">
                    暂无已入库的近期财报日期（访问个股页或研报页后会自动同步真实财报日程）。
                  </p>
                )}
              </div>
            </div>
          </Card>

          {/* Simulated Portfolio */}
          <Card>
            <PanelHeader
              icon={<Wallet className="h-3.5 w-3.5 text-accent" aria-hidden />}
              title="模拟账户"
              aside={
                <Link href="/signals" className="text-micro font-medium text-accent hover:underline">
                  订单与持仓
                </Link>
              }
            />
            {portfolio.state === "loading" ? (
              <LoadingBlock rows={2} />
            ) : portfolio.state === "error" ? (
              <ErrorBlock title="账户读取失败" message={portfolio.error} onRetry={loadPortfolio} />
            ) : !portfolio.data.account_available ? (
              <div className="px-3 pb-3">
                <Notice tone="warn" title="模拟账户暂不可用">
                  无法读取账户台账，请检查后端数据库连接。
                </Notice>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-2 border-t border-line p-3 text-micro">
                <div>
                  <div className="text-nano text-muted">总权益</div>
                  <div className="num text-body font-semibold text-ink">
                    {fmtMoney(portfolio.data.total_nav)}
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">可用现金</div>
                  <div className="num text-body font-semibold text-ink">
                    {fmtMoney(portfolio.data.cash)}
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">持仓市值</div>
                  <div className="num text-label text-inkSoft">
                    {fmtMoney(portfolio.data.holdings_value)}
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">持仓标的</div>
                  <div className="num text-label text-inkSoft">
                    {portfolio.data.holdings?.length || 0} 只
                  </div>
                </div>
              </div>
            )}
          </Card>

          {/* Data Trust Live Panel */}
          <TrustPanel watchItems={watchItems} pulseCards={pulseCards} />
        </aside>
      </div>

      {activePlan?.trade_plan ? (
        <TradePlanModal
          plan={activePlan.trade_plan}
          open={Boolean(activePlan?.trade_plan)}
          onClose={() => setActivePlan(null)}
          onExecuted={() => {
            setActivePlan(null);
            loadPortfolio();
            loadSignals();
          }}
        />
      ) : null}
    </div>
  );
}

function PanelHeader({
  icon,
  title,
  hint,
  aside,
}: {
  icon?: ReactNode;
  title: ReactNode;
  hint?: string;
  aside?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 px-3 py-2.5">
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
          {icon}
          <span>{title}</span>
        </div>
        {hint ? <p className="mt-0.5 text-nano text-muted">{hint}</p> : null}
      </div>
      {aside ? <div className="shrink-0">{aside}</div> : null}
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
    <Card>
      <PanelHeader
        icon={<ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />}
        title="数据可信度"
        aside={
          <Link href="/settings" className="text-micro font-medium text-accent hover:underline">
            设置 <ArrowRight className="inline h-3 w-3" aria-hidden />
          </Link>
        }
      />
      <div className="space-y-2 border-t border-line px-3 py-2.5">
        <div className="flex flex-wrap gap-1.5">
          {rows.map((r) => (
            <Pill key={r.label} tone={r.value > 0 ? r.tone : "neutral"}>
              {r.label} <span className="num">{r.value}</span>
            </Pill>
          ))}
        </div>
        <p className="text-nano text-muted">
          统计当前自选与全球脉搏行情质量；缺失项显式展示「不可用」或「数据暂缺」，绝不使用哨兵值替代。
        </p>
      </div>
    </Card>
  );
}
