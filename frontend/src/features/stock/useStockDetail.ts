"use client";

/**
 * 07 个股详情 · 数据层（单源）
 *
 * 设计约束（已批准设计 + 布局合同 §2/§4）：
 * - 一个标的一个口径：行情用 `/api/market/quote/{symbol}`，评分用 `/api/scoring/evaluate/{symbol}`，
 *   财务快照用 `/api/market/fundamentals/{symbol}`，与 01 选股雷达 / 02 K线趋势 / 03 投研分析 调的是同一批接口。
 * - 切标的时旧请求不得覆盖新数据：所有查询 key 都带 `symbol`，TanStack Query 按 key 隔离，
 *   实时推送按 symbol 建索引后按当前 symbol 取值，不写进「当前标的」的 state。
 * - 缺失就留空：拿不到的数字不落 0、不拿现价冒充昨收/开高低。
 */

import { useCallback, useMemo } from "react";
import {
  fetchBars,
  fetchEngineFormalSignals,
  fetchFundamentals,
  fetchMarketNews,
  fetchQuote,
  fetchScore,
  fetchSymbolGuards,
  fetchTrendTimeframes,
  type Bar,
  type EngineFormalSignalItem,
  type FundamentalSnapshot,
  type MarketNewsResponse,
  type Quote,
  type ScoreResult,
  type SymbolGuardsResponse,
  type TrendTimeframesResponse,
} from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useLiveQuotes } from "@/hooks/useLiveQuotes";
import { useQuoteStream } from "@/lib/useQuoteStream";
import { useViewer } from "@/lib/viewer";
import { marketCodeOf, usableNumber, type StockMarketCode } from "./stockHelpers";

/** 后端 `/api/market/fundamentals` 实际还会返回这几项，前端 barrel 类型尚未覆盖，这里补齐而不改共享契约。 */
export type StockFundamentals = FundamentalSnapshot & {
  name?: string | null;
  market?: string | null;
  market_timezone?: string | null;
  operating_cash_flow?: number | null;
  total_assets?: number | null;
  total_liabilities?: number | null;
  shareholders_equity?: number | null;
  roic?: number | null;
  not_applicable_fields?: string[] | null;
  available_at_utc?: string | null;
};

export type StockSignals = {
  items: EngineFormalSignalItem[];
  formalCount: number;
  researchCount: number;
};

export type StockDetail = {
  symbol: string;
  marketCode: StockMarketCode;
  currency: string;
  /** 行情：`data` 只保留与当前标的匹配、且价格可用的报价。 */
  quote: {
    data: Quote | null;
    loading: boolean;
    refreshing: boolean;
    error: string | null;
    /** 有响应但价格/质量明确不可用 → 页面显示「行情不可用」，不显示任何价格数字。 */
    unavailable: boolean;
    streamConnected: boolean;
    refresh: () => Promise<unknown>;
  };
  score: {
    data: ScoreResult | null;
    loading: boolean;
    error: string | null;
    /** 后端 `data_quality.score_status === "UNAVAILABLE"`：评分停算。 */
    unavailable: boolean;
  };
  fundamentals: {
    data: StockFundamentals | null;
    loading: boolean;
    error: string | null;
    unavailable: boolean;
    /** 不可用原因（人话）。 */
    reason: string | null;
  };
  signals: {
    data: StockSignals | null;
    loading: boolean;
    error: string | null;
  };
  news: {
    data: MarketNewsResponse | null;
    loading: boolean;
    error: string | null;
  };
  /** 逐周期分析（1d/4h/1h，只用闭合 K 线）；不可用周期由后端给原因。 */
  timeframes: {
    data: TrendTimeframesResponse | null;
    loading: boolean;
    error: string | null;
  };
  guards: SymbolGuardsResponse | null;
  refreshAll: () => Promise<void>;
  anyRefreshing: boolean;
};

const CRYPTO_RE = /-USDT$|-USD$|-USDC$/i;

export function useStockDetail(rawSymbol: string): StockDetail {
  const { accessTier } = useViewer();
  const isPublicShowcase = accessTier === "PUBLIC_READ_ONLY";
  const symbol = (rawSymbol || "").trim().toUpperCase();
  const marketCode = marketCodeOf(symbol);
  const isCrypto = CRYPTO_RE.test(symbol) || marketCode === "CRYPTO";

  const restQuote = useResource<Quote>({
    queryKey: ["stock", "quote", symbol],
    queryFn: ({ signal }) => fetchQuote(symbol, false, { signal }),
    freshness: "realtime",
    enabled: Boolean(symbol),
  });

  const scoreRes = useResource<ScoreResult>({
    queryKey: ["stock", "score", symbol],
    queryFn: ({ signal }) => fetchScore(symbol, { signal }),
    freshness: "standard",
    enabled: Boolean(symbol),
  });

  const fundamentalsRes = useResource<StockFundamentals>({
    queryKey: ["stock", "fundamentals", symbol],
    queryFn: ({ signal }) => fetchFundamentals(symbol, false, { signal }) as Promise<StockFundamentals>,
    freshness: "slow",
    // 加密资产没有财报，直接不发请求，避免把 404 当成「故障」展示。
    enabled: Boolean(symbol) && !isCrypto,
  });

  const signalsRes = useResource<StockSignals>({
    queryKey: ["stock", "formal-signals", symbol],
    queryFn: async ({ signal }) => {
      void signal;
      const res = await fetchEngineFormalSignals({ symbol, limit: 30 });
      const items = (res.items || [])
        .filter((item) => (item.symbol || "").trim().toUpperCase() === symbol)
        .sort((a, b) => String(b.created_at || b.bar_date).localeCompare(String(a.created_at || a.bar_date)));
      return {
        items,
        formalCount: items.filter((i) => i.classification === "FORMAL").length,
        researchCount: items.filter((i) => i.classification !== "FORMAL").length,
      };
    },
    freshness: "standard",
    enabled: Boolean(symbol),
  });

  const timeframesRes = useResource<TrendTimeframesResponse>({
    queryKey: ["stock", "timeframes", symbol],
    queryFn: ({ signal }) => fetchTrendTimeframes(symbol, { signal }),
    freshness: "standard",
    enabled: Boolean(symbol),
  });

  const newsRes = useResource<MarketNewsResponse>({
    queryKey: ["stock", "news", symbol],
    queryFn: ({ signal }) => fetchMarketNews({ scope: "all", symbol, limit: 12, signal }),
    freshness: "slow",
    enabled: Boolean(symbol),
  });

  const guardsRes = useResource<SymbolGuardsResponse>({
    queryKey: ["stock", "guards", symbol],
    queryFn: ({ signal }) => {
      void signal;
      return fetchSymbolGuards(symbol);
    },
    freshness: "slow",
    enabled: Boolean(symbol),
  });

  const { quotes: sseQuoteMap, connected: streamConnected, degraded } = useQuoteStream(
    symbol ? [symbol] : [],
    {
      enabled: Boolean(symbol) && !symbol.startsWith("^") && !isPublicShowcase,
      intervalSeconds: 4,
      maxEvents: 6,
    },
  );
  const { quotes: liveQuoteMap } = useLiveQuotes(symbol ? [symbol] : [], {
    intervalMs: 30_000,
    enabled: Boolean(symbol) && degraded && !isPublicShowcase,
  });

  /**
   * 实时推送只在「这条推送就是当前标的、且价格可用」时覆盖 REST 报价，
   * 因此切换标的后上一只票的推送不可能写进新标的。
   */
  const quote = useMemo<Quote | null>(() => {
    const isUsableQuote = (candidate: Quote | null | undefined): boolean =>
      Boolean(candidate) &&
      (candidate as Quote).symbol?.toUpperCase() === symbol &&
      usableNumber((candidate as Quote).price) !== null &&
      (candidate as Quote).quality_status !== "UNAVAILABLE";

    const live = symbol ? sseQuoteMap[symbol] ?? liveQuoteMap[symbol] : undefined;
    if (live && isUsableQuote(live)) return live;
    const rest = restQuote.data;
    if (rest && isUsableQuote(rest)) return rest;
    // 价格不可用时仍返回原始对象，供「质量=不可用」文案使用；价格字段由调用方判空。
    if (rest && rest.symbol?.toUpperCase() === symbol) return rest;
    return null;
  }, [symbol, sseQuoteMap, liveQuoteMap, restQuote.data]);

  const priceAvailable = Boolean(quote && usableNumber(quote.price) !== null);
  const quoteUnavailable = !restQuote.loading && (restQuote.error !== null || (Boolean(quote) && !priceAvailable));

  const score = scoreRes.data && scoreRes.data.symbol?.toUpperCase() === symbol ? scoreRes.data : null;
  const scoreUnavailable = score?.data_quality?.score_status === "UNAVAILABLE";

  const fundamentals =
    fundamentalsRes.data && (fundamentalsRes.data.symbol || "").toUpperCase() === symbol
      ? fundamentalsRes.data
      : null;
  const fundamentalsUnavailable = isCrypto
    ? true
    : fundamentals
      ? fundamentals.fundamentals_applicable === false || fundamentals.roe === null && fundamentals.total_revenue === null && fundamentals.pe_ttm === null
      : !fundamentalsRes.loading;
  const fundamentalsReason = isCrypto
    ? "加密资产没有财报口径，本节不适用"
    : fundamentalsRes.errorMessage
      ? fundamentalsRes.errorMessage
      : "后端未返回该标的的财务快照";

  const signals = signalsRes.data ?? null;
  // 新闻响应的 `symbol` 可能为 null（非标的维度回退），只要请求是当前标的就是同一口径。
  const news = newsRes.data ?? null;

  const currency = (
    quote?.currency ||
    fundamentals?.currency ||
    (marketCode === "HK" ? "HKD" : marketCode === "CN" ? "CNY" : "USD")
  ).toUpperCase();

  const refreshAll = useCallback(async () => {
    await Promise.allSettled([
      restQuote.refetch(),
      scoreRes.refetch(),
      fundamentalsRes.refetch(),
      signalsRes.refetch(),
      guardsRes.refetch(),
    ]);
  }, [restQuote, scoreRes, fundamentalsRes, signalsRes, guardsRes]);

  return {
    symbol,
    marketCode,
    currency,
    quote: {
      data: quote,
      loading: restQuote.loading && !quote,
      refreshing: restQuote.refreshing || scoreRes.refreshing,
      error: restQuote.errorMessage,
      unavailable: quoteUnavailable,
      streamConnected,
      refresh: () => restQuote.refetch(),
    },
    score: {
      data: score,
      loading: scoreRes.loading,
      error: scoreRes.errorMessage,
      unavailable: Boolean(scoreUnavailable),
    },
    fundamentals: {
      data: fundamentals,
      loading: fundamentalsRes.loading,
      error: fundamentalsRes.errorMessage,
      unavailable: fundamentalsUnavailable,
      reason: fundamentalsUnavailable ? fundamentalsReason : null,
    },
    signals: {
      data: signals ?? null,
      loading: signalsRes.loading,
      error: signalsRes.errorMessage,
    },
    news: {
      data: news,
      loading: newsRes.loading,
      error: newsRes.errorMessage,
    },
    timeframes: {
      data: timeframesRes.data ?? null,
      loading: timeframesRes.loading,
      error: timeframesRes.errorMessage,
    },
    guards: guardsRes.data ?? null,
    refreshAll,
    anyRefreshing:
      restQuote.refreshing ||
      scoreRes.refreshing ||
      fundamentalsRes.refreshing ||
      signalsRes.refreshing ||
      timeframesRes.refreshing,
  };
}

/** K 线：与 02 K线趋势 同一接口同一参数，用于本页任意页签复用。 */
export function useStockBars(symbol: string, period: string, interval: string, enabled = true) {
  const clean = (symbol || "").trim().toUpperCase();
  const res = useResource({
    queryKey: ["stock", "bars", clean, period, interval],
    queryFn: ({ signal }) => fetchBars(clean, period, interval, { signal }),
    freshness: "standard",
    enabled: Boolean(clean) && enabled,
  });
  const raw = res.data as
    | Bar[]
    | { bars?: Bar[]; available?: boolean; degraded_reason?: string | null }
    | null
    | undefined;
  const bars = Array.isArray(raw) ? raw : Array.isArray(raw?.bars) ? raw.bars : [];
  const degradedReason =
    !Array.isArray(raw) && raw && typeof raw.degraded_reason === "string" && raw.degraded_reason.trim()
      ? raw.degraded_reason.trim()
      : null;
  return {
    bars,
    degradedReason,
    loading: res.loading,
    refreshing: res.refreshing,
    error: res.errorMessage,
    refetch: res.refetch,
  };
}
