"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  ChartCandlestick,
  ClipboardCheck,
  Database,
  Gauge,
  RefreshCw,
  Search,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import {
  ApiError,
  fetchActiveSignals,
  fetchBars,
  fetchBatchQuotes,
  fetchDailyBrief,
  fetchMarketOverview,
  fetchPortfolio,
  fetchStrategies,
  type ActiveSignals,
  type Bar,
  type DailyBrief,
  type Portfolio,
  type QualityStatus,
  type Quote,
  type SignalItem,
  type Strategy,
} from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";
import { BriefPreview } from "@/components/BriefMarkdown";
import { rememberSymbol } from "@/components/Navbar";
import {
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

type MarketIndexQuote = {
  symbol?: string;
  name?: string;
  price?: number | null;
  change_percent?: number | null;
  quality_status?: QualityStatus;
  updated_at?: string;
};

type MarketOverview = {
  indices?: Record<string, MarketIndexQuote>;
  market_regime?: string;
  vix_level?: number | null;
  timestamp?: string;
};

type IndexMeta = { key: string; label: string; note: string };

const DEFAULT_WATCHLIST = "NVDA,AAPL,MSFT,GOOGL,META,TSLA";
const MAX_WATCH_ROWS = 6;
const MAX_STRATEGY_ROWS = 4;
const SPARK_POINTS = 30;

const INDEX_META: IndexMeta[] = [
  { key: "SPY", label: "SPY", note: "标普 500 ETF" },
  { key: "QQQ", label: "QQQ", note: "纳指 100 ETF" },
  { key: "DIA", label: "DIA", note: "道指 ETF" },
  { key: "^VIX", label: "VIX", note: "波动率指数" },
];

/* ---------------------------------------------------------------- helpers */

function errText(e: unknown, fallback: string): { message: string; code?: string } {
  const err = e as ApiError | undefined;
  return { message: err?.message || fallback, code: err?.code };
}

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

/** Only a real, positive price that isn't flagged UNAVAILABLE counts as a quote. */
function usablePrice(
  q?: {
    price?: number | null;
    quality_status?: string | null;
    data_quality?: { quote_quality?: string | null };
  } | null,
): number | null {
  if (!q) return null;
  const quality = q.quality_status ?? q.data_quality?.quote_quality ?? null;
  if (quality === "UNAVAILABLE") return null;
  const p = q.price;
  if (typeof p !== "number" || !Number.isFinite(p) || p <= 0) return null;
  return p;
}

function usableChange(
  q?: { change_percent?: number | null } | null,
  price?: number | null,
): number | null {
  if (!q || price === null || price === undefined) return null;
  const c = q.change_percent;
  if (typeof c !== "number" || !Number.isFinite(c)) return null;
  return c;
}

function scoreText(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? String(value) : "—";
}

/**
 * Single normaliser for every symbol→bars key, on BOTH the write side
 * (`watchSymbols` / `loadBarsFor`) and the read side (`bars[key]`).
 * Normalising only on write meant a backend symbol with stray case or spaces
 * read `bars[q.symbol] === undefined` and the sparkline sat on 「读取中…」 forever
 * while the data was actually sitting under the upper-cased key.
 */
function normSymbol(raw?: string | null): string {
  return (raw || "").trim().toUpperCase();
}

/** Real closes only; a non-finite close stays null so the line breaks there. */
function closeSeries(bars: Bar[], limit = SPARK_POINTS): (number | null)[] {
  return bars.slice(-limit).map((b) =>
    b && typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null,
  );
}

function realPointCount(series: (number | null)[]): number {
  return series.reduce<number>((n, v) => (v === null ? n : n + 1), 0);
}

function regimeMeta(regime?: string | null): { text: string; tone: PillTone; hint: string } {
  switch (regime) {
    case "NORMAL":
      return { text: "市场状态 常态", tone: "neutral", hint: "网关按 VIX 阈值判定为常态波动" };
    case "HIGH_VOLATILITY":
      return { text: "市场状态 高波动", tone: "negative", hint: "网关按 VIX 阈值判定为高波动" };
    case "COMPLACENT":
      return { text: "市场状态 低波动", tone: "caution", hint: "网关按 VIX 阈值判定为低波动" };
    default:
      return {
        text: `市场状态 ${regime || "未知"}`,
        tone: "neutral",
        hint: "网关未返回可识别的市场状态",
      };
  }
}

/* ------------------------------------------------------------------- page */

export default function WorkspacePage() {
  const router = useRouter();

  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [quotes, setQuotes] = useState<LoadState<Quote[]>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [overview, setOverview] = useState<LoadState<MarketOverview>>({ state: "loading" });
  const [bars, setBars] = useState<Record<string, LoadState<Bar[]>>>({});

  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [query, setQuery] = useState("");
  const [searchError, setSearchError] = useState<string | null>(null);
  const barsLoadedRef = useRef<Set<string>>(new Set());

  /* --------------------------------------------------------- data loaders */

  const loadSignals = useCallback(async () => {
    setSignals({ state: "loading" });
    try {
      setSignals({ state: "ready", data: await fetchActiveSignals() });
    } catch (e) {
      const { message, code } = errText(e, "获取提醒失败");
      setSignals({ state: "error", error: message, code });
    }
  }, []);

  const loadQuotes = useCallback(async () => {
    setQuotes({ state: "loading" });
    try {
      const data = await fetchBatchQuotes(DEFAULT_WATCHLIST);
      setQuotes({ state: "ready", data: Array.isArray(data) ? data.filter((q) => q && q.symbol) : [] });
    } catch (e) {
      const { message, code } = errText(e, "获取行情列表失败");
      setQuotes({ state: "error", error: message, code });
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

  const loadStrategies = useCallback(async () => {
    setStrategies({ state: "loading" });
    try {
      const data = await fetchStrategies();
      setStrategies({ state: "ready", data: Array.isArray(data) ? data : [] });
    } catch (e) {
      const { message, code } = errText(e, "获取策略列表失败");
      setStrategies({ state: "error", error: message, code });
    }
  }, []);

  const loadOverview = useCallback(async () => {
    setOverview({ state: "loading" });
    try {
      setOverview({ state: "ready", data: await fetchMarketOverview<MarketOverview>() });
    } catch (e) {
      const { message, code } = errText(e, "获取市场概览失败");
      setOverview({ state: "error", error: message, code });
    }
  }, []);

  /** Bars are per-symbol so one failure only degrades one sparkline. */
  const loadBarsFor = useCallback(async (symbols: string[]) => {
    // Normalise here too: this is the write side of `bars[...]`, and the read side
    // (WatchlistPanel / TrustPanel) keys on normSymbol(). One function, both sides.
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
    loadSignals();
    loadQuotes();
    loadBrief();
    loadPortfolio();
    loadStrategies();
    loadOverview();
  }, [loadSignals, loadQuotes, loadBrief, loadPortfolio, loadStrategies, loadOverview]);

  /* --------------------------------------------------------- derived data */

  const watchSymbols = useMemo(() => {
    if (quotes.state !== "ready") return [];
    const seen = new Set<string>();
    const out: string[] = [];
    for (const q of quotes.data) {
      const symbol = normSymbol(q.symbol);
      if (!symbol || seen.has(symbol)) continue;
      seen.add(symbol);
      out.push(symbol);
      if (out.length >= MAX_WATCH_ROWS) break;
    }
    return out;
  }, [quotes]);

  useEffect(() => {
    const fresh = watchSymbols.filter((s) => !barsLoadedRef.current.has(s));
    if (!fresh.length) return;
    fresh.forEach((s) => barsLoadedRef.current.add(s));
    loadBarsFor(fresh);
  }, [watchSymbols, loadBarsFor]);

  const l1Items = signals.state === "ready" ? signals.data.l1_risk_exits || [] : [];
  const l2Items = signals.state === "ready" ? signals.data.l2_trade_opportunities || [] : [];
  const lastUpdated = signals.state === "ready" ? formatDateTime(signals.data.as_of) : "";

  const refreshAll = async () => {
    setRefreshing(true);
    // 清空已加载标记：loadQuotes 结束后 watchSymbols 会变化，下面的 effect 会重新抓 bars。
    barsLoadedRef.current.clear();
    await Promise.all([
      loadSignals(),
      loadQuotes(),
      loadBrief(),
      loadPortfolio(),
      loadStrategies(),
      loadOverview(),
    ]);
    setRefreshing(false);
  };

  const runSearch = () => {
    const symbol = query.trim().toUpperCase();
    if (!symbol) {
      setSearchError("请输入股票代码，例如 NVDA。");
      return;
    }
    if (!/^[A-Z0-9.^-]{1,12}$/.test(symbol)) {
      setSearchError("代码只能包含字母、数字、. 或 -，最长 12 位。");
      return;
    }
    setSearchError(null);
    rememberSymbol(symbol);
    router.push(`/stock/${encodeURIComponent(symbol)}`);
  };

  /* ------------------------------------------------------- top-of-page pills */

  const vixQuote =
    overview.state === "ready" ? overview.data.indices?.["^VIX"] : undefined;
  const vixIndexPrice = vixQuote ? usablePrice(vixQuote) : null;
  const vixLevel =
    overview.state === "ready" &&
    vixIndexPrice !== null &&
    typeof overview.data.vix_level === "number" &&
    Number.isFinite(overview.data.vix_level)
      ? overview.data.vix_level
      : null;

  // 后端用 vix.get("price", 18.0) 推导 regime；VIX 报价缺失时那个数不是真实值，
  // 所以 VIX 不可用就不对外断言「当前市场状态」。
  const regime =
    overview.state === "ready" && vixLevel !== null
      ? regimeMeta(overview.data.market_regime)
      : null;

  // NOTE: this element is rendered twice (desktop `<aside>` + mobile mirror below).
  // React mounts two independent instances, so `useId()` keeps the sparkline
  // gradient ids distinct (verified: no duplicate id in rendered output).
  // Safe only because these three panels are pure presentational. If any panel ever
  // gains internal state (a collapse toggle, an inline editor), switch to ONE DOM
  // subtree reordered with CSS `order` instead of duplicating the element — two
  // copies would then drift out of sync. Also note `display:none` does not remove
  // the hidden copy from Ctrl+F or print stylesheets.
  const sidePanels = (
    <>
      <WatchlistPanel
        quotes={quotes}
        bars={bars}
        onRetryQuotes={loadQuotes}
        onRetryBars={loadBarsFor}
      />
      <PortfolioPanel portfolio={portfolio} onRetry={loadPortfolio} />
      <TrustPanel
        quotes={quotes}
        signals={signals}
        bars={bars}
        watchSymbols={watchSymbols}
      />
    </>
  );

  return (
    <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:items-start lg:gap-4">
      {/* ------------------------------------------------ main column */}
      <div className="min-w-0 space-y-3">
        <header className="flex flex-wrap items-end justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
              <Gauge className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span>欢迎回来</span>
              {signals.state === "ready" ? (
                <span className="num">
                  · 覆盖 {signals.data.evaluated_count}/{signals.data.total_count} 只
                </span>
              ) : null}
              {lastUpdated ? <span className="num">· 评估于 {lastUpdated}</span> : null}
            </div>
            <h1 className="text-h1 font-semibold tracking-tight text-ink">今日工作台</h1>
            <p className="text-label text-muted">
              先看需要你决策的事项，再看行情与账户。本页只汇总规则评估与账户台账的真实结果。
            </p>
          </div>
          <Button variant="secondary" size="sm" onClick={refreshAll} loading={refreshing}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            刷新全部
          </Button>
        </header>

        {/* ------------------------------------------------ 大号搜索 */}
        <Card>
          <div className="flex flex-col gap-2 p-3 md:flex-row md:items-center">
            <form
              role="search"
              className="min-w-0 flex-1"
              onSubmit={(e) => {
                e.preventDefault();
                runSearch();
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
                  placeholder="输入股票代码，回车打开研究页（如 NVDA、AAPL）"
                  aria-invalid={searchError ? true : undefined}
                  aria-describedby={searchError ? "qp-symbol-search-error" : undefined}
                  autoComplete="off"
                  autoCapitalize="characters"
                  spellCheck={false}
                  className="h-11 w-full rounded-control border border-lineStrong bg-panel pl-9 pr-20 text-body text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
                />
                <Button
                  type="submit"
                  size="sm"
                  variant="primary"
                  className="absolute right-1.5 top-1/2 -translate-y-1/2"
                >
                  打开
                </Button>
              </div>
            </form>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5">
              {overview.state === "loading" ? <Pill tone="neutral">读取市场状态…</Pill> : null}
              {overview.state === "error" ? (
                <Pill tone="caution" title={overview.error}>
                  市场状态不可用
                </Pill>
              ) : null}
              {regime && overview.state === "ready" ? (
                <Pill tone={regime.tone} title={regime.hint}>
                  {regime.text}
                </Pill>
              ) : null}
              {overview.state === "ready" && regime === null ? (
                <Pill tone="neutral" title="^VIX 报价不可用，后台据此推导的市场状态不可信，故不展示">
                  市场状态 —
                </Pill>
              ) : null}
              {overview.state === "ready" ? (
                vixLevel === null ? (
                  <Pill tone="neutral" title="^VIX 报价不可用，因此不展示 VIX 数值">
                    VIX —
                  </Pill>
                ) : (
                  <Pill
                    tone={vixLevel >= 25 ? "negative" : vixLevel < 14 ? "caution" : "neutral"}
                    title="网关返回的 VIX 水平，用于波动率判断"
                  >
                    VIX <span className="num">{fmtNumber(vixLevel, 2)}</span>
                  </Pill>
                )
              ) : null}
            </div>
          </div>
          {searchError ? (
            <div
              id="qp-symbol-search-error"
              role="alert"
              className="border-t border-line px-3 py-1.5 text-micro text-negative"
            >
              {searchError}
            </div>
          ) : null}
          {watchSymbols.length ? (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-3 py-1.5">
              <span className="text-nano uppercase tracking-wide text-muted">快捷</span>
              {watchSymbols.slice(0, 5).map((symbol) => (
                <Link
                  key={symbol}
                  href={`/stock/${symbol}`}
                  onClick={() => rememberSymbol(symbol)}
                  className="num rounded-pill bg-canvas px-2 py-0.5 text-micro font-medium text-inkSoft hover:bg-accentSoft hover:text-accent"
                >
                  {symbol}
                </Link>
              ))}
              <span className="text-nano text-muted">
                跳转格式 /stock/&lt;代码&gt;
              </span>
            </div>
          ) : null}
        </Card>

        {/* ------------------------------------------------ 市场概览 */}
        <Card>
          <PanelHeader
            icon={<Database className="h-3.5 w-3.5 text-accent" aria-hidden />}
            title="市场概览"
            hint="指数报价来自行情网关；是否实时以下方状态胶囊为准，不可用即标为不可用。"
            aside={
              <Link href="/screener" className="text-micro font-medium text-accent hover:underline">
                去筛选
              </Link>
            }
          />
          {overview.state === "loading" ? (
            <LoadingBlock label="正在读取指数行情…" rows={2} />
          ) : null}
          {overview.state === "error" ? (
            <ErrorBlock
              title="市场概览加载失败"
              message={`${overview.error}${overview.code ? `（${overview.code}）` : ""}。此时不能认为市场处于常态。`}
              onRetry={loadOverview}
            />
          ) : null}
          {overview.state === "ready" ? (
            <>
              <div className="grid grid-cols-2 gap-2 p-3 md:grid-cols-4">
                {INDEX_META.map((meta) => (
                  <IndexCard key={meta.key} meta={meta} quote={overview.data.indices?.[meta.key]} />
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-line px-3 py-1.5 text-nano text-muted">
                <span>口径：网关返回的指数报价</span>
                {formatDateTime(overview.data.timestamp) ? (
                  <span className="num">· 快照 {formatDateTime(overview.data.timestamp)}</span>
                ) : null}
                <span>· 价格为 0 或标记 UNAVAILABLE 时整卡显示不可用</span>
              </div>
            </>
          ) : null}
        </Card>

        {/* ------------------------------------------------ L1 风险提醒 */}
        {l1Items.length > 0 ? (
          <Card>
            <PanelHeader
              icon={<AlertTriangle className="h-3.5 w-3.5 text-negative" aria-hidden />}
              title={
                <span className="flex items-center gap-1.5">
                  L1 风险提醒
                  <Pill tone="negative">{l1Items.length}</Pill>
                </span>
              }
              hint="持仓触发的风险退出条件，优先于 L2 处理。"
              aside={
                <Button size="sm" variant="secondary" href="/signals?tab=risk">
                  风险明细
                </Button>
              }
            />
            <ul className="divide-y divide-line">
              {l1Items.map((item) => {
                const price = usablePrice(item);
                const change = usableChange(item, price);
                return (
                  <li
                    key={item.symbol}
                    className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <Link
                        href={`/stock/${item.symbol}`}
                        className="num text-label font-semibold text-ink hover:text-accent"
                      >
                        {item.symbol}
                      </Link>
                      <span className="truncate text-micro text-inkSoft" title={item.decision.title}>
                        {item.decision.title || "风险退出条件触发"}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      {price === null ? (
                        <span className="text-micro text-muted">行情不可用</span>
                      ) : (
                        <>
                          <span className="num text-micro text-inkSoft">{fmtMoney(price)}</span>
                          <DeltaText value={change} />
                        </>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </Card>
        ) : null}

        {/* ------------------------------------------------ L2 待复核候选 */}
        <Card>
          <PanelHeader
            icon={<ClipboardCheck className="h-3.5 w-3.5 text-accent" aria-hidden />}
            title={
              <span className="flex items-center gap-1.5">
                L2 待复核候选
                {signals.state === "ready" ? <Pill tone="accent">{l2Items.length}</Pill> : null}
              </span>
            }
            hint="L2 仅代表规则触发，待人工复核，非买入指令。评分为规则评分，其中部分分项是启发式代理值。"
            aside={
              <div className="flex flex-wrap items-center justify-end gap-1.5">
                <Pill
                  tone="caution"
                  className="whitespace-nowrap"
                  title="L2 分组是规则触发的候选，需要人工复核后才可能下单"
                >
                  待人工复核 · 非买入指令
                </Pill>
                {signals.state === "ready" ? (
                  <Pill tone={signals.data.failed_count > 0 ? "caution" : "neutral"}>
                    覆盖 <span className="num">{signals.data.evaluated_count}/{signals.data.total_count}</span>
                  </Pill>
                ) : null}
              </div>
            }
          />
          {signals.state === "loading" ? (
            <LoadingBlock label="正在按规则评估核心股票池…" rows={3} />
          ) : null}
          {signals.state === "error" ? (
            <ErrorBlock
              title="无法获取今日提醒"
              message={`${signals.error}${signals.code ? `（${signals.code}）` : ""}。此时不能认为「今日无待复核候选」。`}
              onRetry={loadSignals}
            />
          ) : null}
          {signals.state === "ready" ? (
            <>
              {signals.data.failed_count > 0 ? (
                <div className="px-3 pt-2">
                  <Notice
                    tone="warn"
                    title={`${signals.data.failed_count} 只标的数据缺失，评估未完整覆盖`}
                  >
                    {(signals.data.errors || []).map((e) => e.symbol).join("、")} 未参与本次规则评估，
                    因此下方结论不覆盖这些标的。
                  </Notice>
                </div>
              ) : null}
              {l2Items.length === 0 ? (
                <EmptyBlock
                  title="本次评估未产生 L2 待复核候选"
                  description={
                    signals.data.failed_count > 0
                      ? `已评估 ${signals.data.evaluated_count} 只，另有 ${signals.data.failed_count} 只数据缺失未参与评估，因此不代表它们没有机会。`
                      : `已完整评估 ${signals.data.evaluated_count} 只标的，未触发 L2 规则。`
                  }
                  action={
                    <Button href="/screener" size="sm" variant="secondary">
                      去筛选股票
                    </Button>
                  }
                />
              ) : (
                <div className="grid gap-2 p-3 md:grid-cols-2">
                  {l2Items.map((item) => (
                    <L2Card
                      key={`${item.decision.level}-${item.symbol}`}
                      item={item}
                      onOpenPlan={() => setActivePlan(item)}
                    />
                  ))}
                </div>
              )}
              {l2Items.length > 0 ? (
                <div className="border-t border-line px-3 py-1.5 text-nano text-muted">
                  评分口径：投资 / 时机 / 风险为规则评分（部分分项为启发式代理值），仅表示规则触发，
                  不代表收益预期，也不构成买入建议。
                </div>
              ) : null}
            </>
          ) : null}
        </Card>

        {/* ------------------------------------------------ 策略回测快照 */}
        <Card>
          <PanelHeader
            icon={<ChartCandlestick className="h-3.5 w-3.5 text-accent" aria-hidden />}
            title="策略回测快照"
            hint="策略库中的可用策略。尚未运行回测，因此不展示任何收益率、回撤或胜率数字。"
            aside={
              <Button size="sm" variant="secondary" href="/strategy">
                去回测
              </Button>
            }
          />
          {strategies.state === "loading" ? (
            <LoadingBlock label="正在读取策略列表…" rows={3} />
          ) : null}
          {strategies.state === "error" ? (
            <ErrorBlock
              title="策略列表加载失败"
              message={`${strategies.error}${strategies.code ? `（${strategies.code}）` : ""}。此时无法确认策略库内容。`}
              onRetry={loadStrategies}
            />
          ) : null}
          {strategies.state === "ready" ? (
            strategies.data.length === 0 ? (
              <EmptyBlock
                title="策略库为空"
                description="后端未返回任何策略，因此没有可回测的策略。"
              />
            ) : (
              <>
                <ul className="divide-y divide-line">
                  {strategies.data.slice(0, MAX_STRATEGY_ROWS).map((s) => (
                    <li key={s.id}>
                      <Link
                        href="/strategy"
                        className="flex items-start justify-between gap-2 px-3 py-1.5 hover:bg-panelAlt"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-baseline gap-1.5">
                            <span className="text-label font-medium text-ink">{s.name || s.id}</span>
                            <span className="num text-nano text-muted">{s.id}</span>
                          </div>
                          <p className="line-clamp-1 text-micro text-muted" title={s.description}>
                            {s.description || "该策略未提供说明。"}
                          </p>
                        </div>
                        <ArrowRight className="mt-1 h-3.5 w-3.5 shrink-0 text-mutedSoft" aria-hidden />
                      </Link>
                    </li>
                  ))}
                </ul>
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-1.5 text-nano text-muted">
                  <span>
                    共 {strategies.data.length} 个策略，此处显示前{" "}
                    {Math.min(strategies.data.length, MAX_STRATEGY_ROWS)} 个
                  </span>
                  <span>回测结果需要在策略页实际运行后才有数字</span>
                </div>
              </>
            )
          ) : null}
        </Card>

        {/* ------------------------------------------------ 研究摘要 */}
        <Card>
          <PanelHeader
            icon={<ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />}
            title="研究摘要"
            hint="每个交易日的投研日报，仅展示已生成内容；缺失时明确说明。"
            aside={
              <Button size="sm" variant="secondary" href="/signals?tab=brief">
                完整日报
              </Button>
            }
          />
          {brief.state === "loading" ? (
            <LoadingBlock label="正在读取投研日报…" rows={3} />
          ) : null}
          {brief.state === "error" ? (
            <ErrorBlock title="日报读取失败" message={brief.error} onRetry={loadBrief} />
          ) : null}
          {brief.state === "ready" ? (
            brief.data.markdown ? (
              <div className="px-3 py-2">
                <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-micro text-muted">
                  <Pill tone="neutral">{brief.data.date || "日期未知"}</Pill>
                  {brief.data.status === "CACHED" ? <span>历史生成内容</span> : null}
                  {typeof brief.data.l2_count === "number" ? (
                    <span className="num">L2 {brief.data.l2_count}</span>
                  ) : null}
                  {typeof brief.data.failed_count === "number" && brief.data.failed_count > 0 ? (
                    <Pill tone="caution">{brief.data.failed_count} 只标的数据缺失</Pill>
                  ) : null}
                </div>
                <BriefPreview markdown={brief.data.markdown} />
                <div className="mt-2 text-micro">
                  <Link href="/signals?tab=brief" className="font-medium text-accent hover:underline">
                    查看完整日报 <ArrowRight className="inline h-3 w-3" aria-hidden />
                  </Link>
                </div>
              </div>
            ) : (
              <EmptyBlock
                title="今日日报尚未生成"
                description={brief.data.message || "可在提醒中心生成。"}
                action={
                  <Button href="/signals?tab=brief" size="sm" variant="secondary">
                    前往生成
                  </Button>
                }
              />
            )
          ) : null}
        </Card>

        {/* 移动端：右栏内容移入主栏（桌面端由右侧常驻栏呈现） */}
        <div className="space-y-3 lg:hidden">{sidePanels}</div>
      </div>

      {/* ------------------------------------------------ right context rail */}
      <aside className="hidden min-w-0 space-y-3 lg:block" aria-label="上下文：自选股、组合与数据可信度">
        {sidePanels}
      </aside>

      {activePlan?.trade_plan ? (
        <TradePlanModal
          plan={activePlan.trade_plan}
          open={!!activePlan}
          onClose={() => setActivePlan(null)}
          onExecuted={() => {
            loadPortfolio();
            loadSignals();
          }}
        />
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------- sub-blocks */

function PanelHeader({
  title,
  hint,
  aside,
  icon,
}: {
  title: ReactNode;
  hint?: ReactNode;
  aside?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-3 py-2">
      <div className="min-w-0">
        <h2 className="flex items-center gap-1.5 text-label font-semibold text-ink">
          {icon}
          {title}
        </h2>
        {hint ? <p className="mt-0.5 text-micro text-muted">{hint}</p> : null}
      </div>
      {aside ? <div className="shrink-0">{aside}</div> : null}
    </div>
  );
}

function IndexCard({ meta, quote }: { meta: IndexMeta; quote?: MarketIndexQuote }) {
  const price = usablePrice(quote);
  const change = usableChange(quote, price);
  const q = qualityMeta(quote?.quality_status);
  return (
    <div className="rounded-control border border-line bg-panelAlt px-2.5 py-2">
      <div className="flex items-center justify-between gap-1.5">
        <span className="text-micro font-semibold text-inkSoft">{meta.label}</span>
        <Pill
          tone={q.tone}
          title={quote?.updated_at ? `${q.hint} · 数据时间 ${formatDateTime(quote.updated_at)}` : q.hint}
        >
          {q.short}
        </Pill>
      </div>
      <div className="text-nano text-muted">{meta.note}</div>
      {price === null ? (
        <div className="mt-1 text-label text-muted">行情不可用</div>
      ) : (
        <div className="mt-0.5">
          <div className="num text-h3 font-semibold leading-tight text-ink">{fmtNumber(price, 2)}</div>
          <div className="text-micro">
            <DeltaText value={change} />
          </div>
        </div>
      )}
    </div>
  );
}

function L2Card({ item, onOpenPlan }: { item: SignalItem; onOpenPlan: () => void }) {
  const price = usablePrice(item);
  const change = usableChange(item, price);
  const q = qualityMeta(item.data_quality?.quote_quality);
  const rationale = item.decision.rationale || "规则未提供说明文字。";

  return (
    <div className="rounded-control border border-line bg-panel px-2.5 py-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-1.5">
            <Link
              href={`/stock/${item.symbol}`}
              className="num text-lead font-semibold text-ink hover:text-accent"
            >
              {item.symbol}
            </Link>
            {item.name ? <span className="truncate text-micro text-muted">{item.name}</span> : null}
          </div>
          <div className="truncate text-micro text-inkSoft" title={item.decision.title}>
            {item.decision.title || item.decision.type || "规则触发"}
          </div>
        </div>
        <Pill
          tone={q.tone}
          className="whitespace-nowrap"
          title={
            item.price_as_of ? `${q.hint} · 数据时间 ${formatDateTime(item.price_as_of)}` : q.hint
          }
        >
          {q.short}
        </Pill>
      </div>

      <div className="mt-1 flex items-center gap-2">
        {price === null ? (
          <div className="flex-1 rounded-control border border-dashed border-line px-1.5 py-1 text-micro text-muted">
            行情不可用，未展示价格与涨跌
          </div>
        ) : (
          <>
            <span className="num text-label font-medium text-ink">{fmtMoney(price)}</span>
            <DeltaText value={change} />
          </>
        )}
      </div>

      <dl className="mt-1.5 grid grid-cols-3 gap-1.5">
        <ScoreCell label="投资" value={item.scores?.investment} />
        <ScoreCell label="时机" value={item.scores?.timing} />
        <ScoreCell label="风险" value={item.scores?.risk} />
      </dl>

      <p className="mt-1.5 line-clamp-3 text-micro text-inkSoft" title={rationale}>
        {rationale}
      </p>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5">
        <span className="text-nano text-muted" title="综合分是规则评分加权结果，其中部分分项为启发式代理值">
          综合 <span className="num text-inkSoft">{scoreText(item.scores?.composite)}</span> · 含启发式分项
        </span>
        <div className="flex gap-1.5">
          <Button size="sm" variant="secondary" href={`/stock/${item.symbol}`}>
            研究
          </Button>
          {item.trade_plan ? (
            <Button size="sm" variant="primary" onClick={onOpenPlan}>
              复核计划
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function ScoreCell({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-control bg-panelAlt px-1.5 py-1">
      <div className="text-nano text-muted">{label}</div>
      <div className="num text-label font-semibold text-ink">{scoreText(value)}</div>
    </div>
  );
}

function WatchlistPanel({
  quotes,
  bars,
  onRetryQuotes,
  onRetryBars,
}: {
  quotes: LoadState<Quote[]>;
  bars: Record<string, LoadState<Bar[]>>;
  onRetryQuotes: () => void;
  onRetryBars: (symbols: string[]) => void;
}) {
  const rows = quotes.state === "ready" ? quotes.data.slice(0, MAX_WATCH_ROWS) : [];

  return (
    <Card>
      <PanelHeader
        icon={<ChartCandlestick className="h-3.5 w-3.5 text-accent" aria-hidden />}
        title="自选股"
        hint="价格为最近一次抓取；走势图用近 30 个交易日真实收盘价，取不到就不画。"
        aside={
          <Link href="/screener" className="text-micro font-medium text-accent hover:underline">
            全部
          </Link>
        }
      />
      {quotes.state === "loading" ? <LoadingBlock label="正在获取行情…" rows={3} /> : null}
      {quotes.state === "error" ? (
        <ErrorBlock title="自选股行情加载失败" message={quotes.error} onRetry={onRetryQuotes} />
      ) : null}
      {quotes.state === "ready" ? (
        rows.length === 0 ? (
          <EmptyBlock title="暂无可显示的行情" description="数据源未返回任何标的。" />
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((q) => {
              const price = usablePrice(q);
              const change = usableChange(q, price);
              const qm = qualityMeta(q.quality_status);
              const key = normSymbol(q.symbol);
              return (
                <li key={q.symbol} className="flex items-center gap-2 px-3 py-1.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1">
                      <Link
                        href={`/stock/${key}`}
                        className="num text-label font-semibold text-ink hover:text-accent"
                      >
                        {key}
                      </Link>
                      {q.quality_status && q.quality_status !== "REALTIME" ? (
                        <Pill tone={qm.tone} className="whitespace-nowrap" title={qm.hint}>
                          {qm.short}
                        </Pill>
                      ) : null}
                    </div>
                    <div className="truncate text-nano text-muted" title={q.name || undefined}>
                      {q.name || "名称不可用"}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    {price === null ? (
                      <span className="text-micro text-muted">行情不可用</span>
                    ) : (
                      <>
                        <div className="num text-label font-medium leading-tight text-ink">
                          {fmtNumber(price, 2)}
                        </div>
                        <div className="text-nano">
                          <DeltaText value={change} />
                        </div>
                      </>
                    )}
                  </div>
                  <div className="flex w-16 shrink-0 justify-end">
                    <SparkCell
                      symbol={key}
                      state={bars[key]}
                      onRetry={() => onRetryBars([key])}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        )
      ) : null}
      {quotes.state === "ready" && rows.length > 0 ? (
        <div className="border-t border-line px-3 py-1.5 text-nano text-muted">
          共 {quotes.data.length} 只标的 · 价格为抓取价，非实时承诺
        </div>
      ) : null}
    </Card>
  );
}

function SparkCell({
  symbol,
  state,
  onRetry,
}: {
  symbol: string;
  state?: LoadState<Bar[]>;
  onRetry: () => void;
}) {
  if (!state || state.state === "loading") {
    return <span className="text-nano text-muted">读取中…</span>;
  }
  if (state.state === "error") {
    return (
      <button
        type="button"
        onClick={onRetry}
        title={`${state.error}（点击重试）`}
        className="text-nano text-muted underline decoration-dotted hover:text-accent"
      >
        走势不可用
      </button>
    );
  }
  const series = closeSeries(state.data);
  if (realPointCount(series) < 2) {
    return (
      <span className="text-nano text-muted" title="历史日线不足 2 个点，不绘制走势">
        走势不可用
      </span>
    );
  }
  return (
    <Sparkline
      data={series}
      width={64}
      height={22}
      label={`${symbol} 近 ${series.length} 个交易日收盘走势`}
    />
  );
}

function PortfolioPanel({
  portfolio,
  onRetry,
}: {
  portfolio: LoadState<Portfolio>;
  onRetry: () => void;
}) {
  const data = portfolio.state === "ready" ? portfolio.data : null;
  const holdings = data && Array.isArray(data.holdings) ? data.holdings : null;
  const pnl = data ? data.total_unrealized_pnl : null;
  const pnlTone =
    typeof pnl === "number" && Number.isFinite(pnl)
      ? pnl > 0
        ? "text-positive"
        : pnl < 0
          ? "text-negative"
          : "text-ink"
      : "text-muted";

  return (
    <Card>
      <PanelHeader
        icon={<Wallet className="h-3.5 w-3.5 text-accent" aria-hidden />}
        title="组合摘要"
        hint="资金来自模拟账户台账，非估算值。"
        aside={
          <Link href="/signals" className="text-micro font-medium text-accent hover:underline">
            明细
          </Link>
        }
      />
      {portfolio.state === "loading" ? <LoadingBlock label="正在读取账户…" rows={3} /> : null}
      {portfolio.state === "error" ? (
        <ErrorBlock title="账户读取失败" message={portfolio.error} onRetry={onRetry} />
      ) : null}
      {data ? (
        !data.account_available ? (
          <EmptyBlock
            title="模拟账户尚未初始化"
            description={data.message || "后端未返回账户记录，因此不显示任何资金数字。"}
            action={
              <Button size="sm" variant="secondary" onClick={onRetry}>
                重新读取
              </Button>
            }
          />
        ) : (
          <>
            <dl className="space-y-1 px-3 py-2 text-label">
              <div className="flex items-baseline justify-between gap-2">
                <dt className="text-muted">总净值</dt>
                <dd className="num text-h3 font-semibold leading-tight text-ink">
                  {fmtMoney(data.total_nav)}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">未实现盈亏</dt>
                <dd className={`num font-medium ${pnlTone}`}>{fmtMoney(data.total_unrealized_pnl)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">可用现金</dt>
                <dd className="num text-ink">{fmtMoney(data.cash)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">持仓市值</dt>
                <dd className="num text-ink">{fmtMoney(data.holdings_value)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">持仓数量</dt>
                <dd className="num text-ink">{holdings ? `${holdings.length} 只` : "—"}</dd>
              </div>
              {data.realized_return_pct !== null && data.realized_return_pct !== undefined ? (
                <div className="flex justify-between gap-2">
                  <dt className="text-muted">已实现收益率</dt>
                  <dd>
                    <DeltaText value={data.realized_return_pct} />
                  </dd>
                </div>
              ) : null}
            </dl>
            {data.price_errors && data.price_errors.length > 0 ? (
              <div className="px-3 pb-2">
                <Notice tone="warn" title="部分持仓缺少最新报价">
                  {data.price_errors.map((e) => e.symbol).join("、")} 按成本价估值。
                </Notice>
              </div>
            ) : null}
            {holdings && holdings.length > 0 ? (
              <ul className="divide-y divide-line border-t border-line">
                {holdings.slice(0, 4).map((h) => (
                  <li
                    key={h.symbol}
                    className="flex items-center justify-between gap-2 px-3 py-1.5"
                  >
                    <div className="flex min-w-0 items-center gap-1.5">
                      <Link
                        href={`/stock/${h.symbol}`}
                        className="num text-label font-medium text-ink hover:text-accent"
                      >
                        {h.symbol}
                      </Link>
                      <span className="text-nano text-muted">{h.shares} 股</span>
                      {h.price_quality && h.price_quality !== "REALTIME" ? (
                        <Pill tone={qualityMeta(h.price_quality).tone}>
                          {qualityMeta(h.price_quality).short}
                        </Pill>
                      ) : null}
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <span className="num text-label font-medium text-ink">{fmtMoney(h.market_value)}</span>
                      <DeltaText value={h.pnl_percent} />
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="border-t border-line px-3 py-2 text-micro text-muted">
                当前无持仓。可在「L2 待复核候选」生成交易计划后模拟买入。
              </div>
            )}
            {holdings && holdings.length > 4 ? (
              <div className="border-t border-line px-3 py-1.5 text-nano text-muted">
                另有 {holdings.length - 4} 只持仓，见提醒中心明细
              </div>
            ) : null}
            <div className="flex items-center justify-between gap-2 border-t border-line px-3 py-1.5">
              <span className="text-nano text-muted">
                台账时间 {formatDateTime(data.as_of) || "未提供"}
              </span>
              <Button size="sm" variant="ghost" onClick={onRetry}>
                刷新账户
              </Button>
            </div>
          </>
        )
      ) : null}
    </Card>
  );
}

function TrustPanel({
  quotes,
  signals,
  bars,
  watchSymbols,
}: {
  quotes: LoadState<Quote[]>;
  signals: LoadState<ActiveSignals>;
  bars: Record<string, LoadState<Bar[]>>;
  watchSymbols: string[];
}) {
  const stats = { REALTIME: 0, DELAYED: 0, EOD: 0, STALE: 0, UNAVAILABLE: 0, UNKNOWN: 0 };
  if (quotes.state === "ready") {
    for (const q of quotes.data) {
      const k = q.quality_status;
      if (k === "REALTIME" || k === "DELAYED" || k === "EOD" || k === "STALE" || k === "UNAVAILABLE") {
        stats[k] += 1;
      } else {
        stats.UNKNOWN += 1;
      }
    }
  }

  const trendReady = watchSymbols.reduce((n, s) => {
    const state = bars[s];
    if (!state || state.state !== "ready") return n;
    return realPointCount(closeSeries(state.data)) >= 2 ? n + 1 : n;
  }, 0);

  const rows: { label: string; tone: PillTone; value: number }[] = [
    { label: "实时", tone: "positive", value: stats.REALTIME },
    { label: "延迟", tone: "caution", value: stats.DELAYED },
    { label: "收盘", tone: "neutral", value: stats.EOD },
    { label: "缓存", tone: "caution", value: stats.STALE },
    { label: "不可用", tone: "negative", value: stats.UNAVAILABLE },
  ];
  if (stats.UNKNOWN > 0) rows.push({ label: "未标注", tone: "neutral", value: stats.UNKNOWN });

  return (
    <Card>
      <PanelHeader
        icon={<ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />}
        title="数据可信度"
        hint="按本次请求返回的标的统计，不代表全市场。"
      />
      <div className="px-3 py-2">
        {quotes.state === "loading" ? <div className="text-micro text-muted">正在统计行情质量…</div> : null}
        {quotes.state === "error" ? (
          <div className="text-micro text-negative">行情源不可用，无法统计质量分布。</div>
        ) : null}
        {quotes.state === "ready" ? (
          <>
            <div className="text-nano uppercase tracking-wide text-muted">行情质量</div>
            <ul className="mt-1 space-y-1">
              {rows.map((row) => (
                <li key={row.label} className="flex items-center justify-between gap-2 text-label">
                  <span className="text-inkSoft">{row.label}</span>
                  <Pill tone={row.tone}>{row.value}</Pill>
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
      <div className="space-y-1 border-t border-line px-3 py-2 text-label">
        <div className="text-nano uppercase tracking-wide text-muted">规则评估</div>
        {signals.state === "ready" ? (
          <>
            <div className="flex items-center justify-between gap-2">
              <span className="text-inkSoft">覆盖标的</span>
              <span className="num text-ink">
                {signals.data.evaluated_count}/{signals.data.total_count}
              </span>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-inkSoft">缺失未评估</span>
              <Pill tone={signals.data.failed_count > 0 ? "caution" : "positive"}>
                {signals.data.failed_count}
              </Pill>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-inkSoft">走势可用</span>
              <span className="num text-ink">
                {watchSymbols.length ? `${trendReady}/${watchSymbols.length}` : "—"}
              </span>
            </div>
          </>
        ) : signals.state === "error" ? (
          <div className="text-micro text-negative">规则评估数据不可用，无法判断覆盖情况。</div>
        ) : (
          <div className="text-micro text-muted">正在读取评估覆盖…</div>
        )}
      </div>
      <div className="border-t border-line px-3 py-1.5 text-nano text-muted">
        评分为规则评分，部分分项为启发式代理值；本页不显示任何估算收益。
      </div>
    </Card>
  );
}
