"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchBars,
  fetchBatchQuotes,
  fetchScreenerUniverse,
  type Bar,
  type MarketSession,
  type Quote,
} from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import {
  mergeBackendAndClientSessionClocks,
  type MarketSessionClock,
} from "@/lib/marketSession";
import {
  MARKET_SESSION_QUERY_KEY,
  MARKET_SESSION_REFRESH_MS,
  fetchAuthoritativeMarketSessions,
} from "@/lib/marketSessionBootstrap";
import {
  MARKET_INDEX_SPECS,
  MARKET_LIMIT_RULES,
  isMarketTab,
  marketIndexSymbols,
  type IndexSpec,
  type MarketTab,
  type OverviewMarketTab,
} from "@/lib/markets";

/* ------------------------------------------------------------------ state */

type MarketContextValue = {
  marketTab: OverviewMarketTab;
  setMarketTab: (next: OverviewMarketTab) => void;
  /** Authoritative exchange calendar sessions reported by the backend. */
  sessions: MarketSession[] | null;
  setSessions: (next: MarketSession[] | null) => void;
  sessionState: MarketSessionSyncState;
  sessionError: string | null;
  sessionLastSuccessAt: string | null;
};

type MarketSessionSyncState = "loading" | "ready" | "stale" | "error";

const MarketContext = createContext<MarketContextValue | null>(null);

function MarketSessionBootstrap({
  onSessions,
  onError,
}: {
  onSessions: (next: MarketSession[]) => void;
  onError: (message: string) => void;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const query = useQuery({
    queryKey: MARKET_SESSION_QUERY_KEY,
    queryFn: ({ signal }) => fetchAuthoritativeMarketSessions({ signal }),
    enabled: mounted,
    staleTime: MARKET_SESSION_REFRESH_MS / 2,
    refetchInterval: MARKET_SESSION_REFRESH_MS,
    refetchOnWindowFocus: "always",
    retry: 1,
  });

  useEffect(() => {
    if (query.data) onSessions(query.data);
  }, [query.data, onSessions]);

  useEffect(() => {
    if (query.error) {
      onError(query.error instanceof Error ? query.error.message : "交易所日历加载失败。");
    }
  }, [query.error, onError]);

  return null;
}

/**
 * Holds the single market selection shared by the global top bar and every
 * workbench panel. Mounted once in the app shell so the top bar switch and the
 * in-page market panels can never disagree.
 */
export function MarketTabProvider({
  children,
  initial = "us",
}: {
  children: ReactNode;
  initial?: OverviewMarketTab;
}) {
  const [marketTab, setMarketTabState] = useState<OverviewMarketTab>(initial);
  const [sessionFeed, setSessionFeed] = useState<{
    sessions: MarketSession[] | null;
    error: string | null;
    lastSuccessAt: string | null;
  }>({ sessions: null, error: null, lastSuccessAt: null });
  const setMarketTab = useCallback((next: OverviewMarketTab) => setMarketTabState(next), []);
  const setSessions = useCallback((next: MarketSession[] | null) => {
    if (!Array.isArray(next) || next.length === 0) return;
    setSessionFeed({
      sessions: next,
      error: null,
      lastSuccessAt: new Date().toISOString(),
    });
  }, []);
  const setSessionError = useCallback((message: string) => {
    setSessionFeed((prev) => ({ ...prev, error: message }));
  }, []);
  const sessionState: MarketSessionSyncState = sessionFeed.sessions
    ? sessionFeed.error
      ? "stale"
      : "ready"
    : sessionFeed.error
      ? "error"
      : "loading";
  const value = useMemo(
    () => ({
      marketTab,
      setMarketTab,
      sessions: sessionFeed.sessions,
      setSessions,
      sessionState,
      sessionError: sessionFeed.error,
      sessionLastSuccessAt: sessionFeed.lastSuccessAt,
    }),
    [marketTab, setMarketTab, sessionFeed, setSessions, sessionState],
  );
  return (
    <MarketContext.Provider value={value}>
      <MarketSessionBootstrap onSessions={setSessions} onError={setSessionError} />
      {children}
    </MarketContext.Provider>
  );
}

export function useMarketTab(): MarketContextValue {
  const ctx = useContext(MarketContext);
  if (!ctx) {
    // Defensive fallback keeps isolated renders (tests/storybook) working without a provider.
    return {
      marketTab: "us",
      setMarketTab: () => {},
      sessions: null,
      setSessions: () => {},
      sessionState: "error",
      sessionError: "交易所日历 provider 未挂载。",
      sessionLastSuccessAt: null,
    };
  }
  return ctx;
}

/** Narrows the shared selection to a switchable market (drops the 跨资产 view). */
export function useSwitchableMarket(): [MarketTab, (next: MarketTab) => void] {
  const { marketTab, setMarketTab } = useMarketTab();
  const active: MarketTab = isMarketTab(marketTab) ? marketTab : "us";
  const select = useCallback(
    (next: MarketTab) => {
      setMarketTab(next);
    },
    [setMarketTab],
  );
  return [active, select];
}

/* -------------------------------------------------- trading session clocks */

/**
 * Live session clocks for the four markets. The app shell loads backend
 * `exchange_calendars` sessions for every route, including direct deep links.
 */
export function useMarketSessions() {
  const { sessions, sessionState, sessionError, sessionLastSuccessAt } = useMarketTab();
  const clocks = useMemo<MarketSessionClock[]>(
    () => mergeBackendAndClientSessionClocks(sessions),
    [sessions],
  );
  return {
    clocks,
    state: sessionState,
    error: sessionError,
    lastSuccessAt: sessionLastSuccessAt,
  };
}

/* ------------------------------------------------------- market index data */

export interface IndexQuoteRow {
  quote: Quote | null;
  failed: boolean;
}

const subscribeToRenderSnapshot = () => () => {};

/**
 * Real quotes for the six index cards of the selected market.
 * Cached per market so the top bar and the workbench overview share one request.
 */
export function useMarketIndexQuotes(market: MarketTab) {
  const symbols = useMemo(() => marketIndexSymbols(market), [market]);
  const specs = MARKET_INDEX_SPECS[market];
  const res = useResource<Quote[]>({
    queryKey: ["market", "index-quotes", market],
    queryFn: ({ signal }) => fetchBatchQuotes(symbols, { signal }),
    freshness: "realtime",
    isEmpty: (d) => !Array.isArray(d) || d.length === 0,
  });

  // The top bar can fill this cache while the home page is still hydrating.
  // Each consumer starts with the server's pending view, then reads the live cache.
  const showQuotes = useSyncExternalStore(subscribeToRenderSnapshot, () => true, () => false);
  const quotes = showQuotes ? res.data : undefined;
  const bySymbol = useMemo(() => {
    const map = new Map<string, Quote>();
    const list = Array.isArray(quotes) ? quotes : [];
    for (const q of list) {
      const key = (q.symbol || "").trim().toUpperCase();
      if (key) map.set(key, q);
    }
    return map;
  }, [quotes]);

  const rows = useMemo(() => {
    return specs.map((spec) => {
      const quote = bySymbol.get(spec.symbol.toUpperCase()) || null;
      return {
        spec,
        quote,
        usable: Boolean(quote && quote.quality_status !== "UNAVAILABLE" && typeof quote.price === "number" && quote.price > 0),
      };
    });
  }, [specs, bySymbol]);

  return {
    rows,
    loading: !showQuotes || res.loading,
    error: showQuotes ? res.errorMessage : null,
    refetch: res.refetch,
    asOf: rows.find((r) => r.quote?.updated_at)?.quote?.updated_at || null,
  };
}

export interface IndexSeriesRow {
  spec: IndexSpec;
  bars: Bar[];
}

/** 1-month daily bars for the six index cards — powers sparklines and the 20-day comparison. */
export function useMarketIndexBars(market: MarketTab) {
  const symbols = useMemo(() => marketIndexSymbols(market), [market]);
  const specs = MARKET_INDEX_SPECS[market];
  const res = useResource<Record<string, Bar[]>>({
    queryKey: ["market", "index-bars", symbols.join(",")],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        specs.map(async (spec) => {
          try {
            const bars = await fetchBars(spec.symbol, "1mo", "1d", { signal });
            return [spec.symbol, Array.isArray(bars) ? bars : []] as const;
          } catch {
            return [spec.symbol, [] as Bar[]] as const;
          }
        }),
      );
      return Object.fromEntries(entries) as Record<string, Bar[]>;
    },
    freshness: "standard",
  });

  return {
    barsBySymbol: (res.data && !Array.isArray(res.data) ? res.data : {}) as Record<string, Bar[]>,
    loading: res.loading,
    error: res.errorMessage,
    refetch: res.refetch,
  };
}

/* --------------------------------------------------------- market breadth */

export interface MarketBreadth {
  universeLabel: string;
  universeSize: number;
  quotedCount: number;
  up: number;
  down: number;
  flat: number;
  strong: number;
  weak: number;
  newHigh: number;
  newLow: number;
  strongLabel: string;
  weakLabel: string;
  limitPct: number | null;
  qualityNotes: string[];
}

const UNIVERSE_POOL_BY_MARKET: Record<MarketTab, string> = {
  us: "US_BROAD",
  hk: "HK",
  cn: "CN",
  crypto: "CRYPTO",
};

/**
 * Real advancers/decliners + strong/weak + 52-week high/low counts for the
 * selected market, computed from live quotes of that market's screener pool.
 * Nothing is estimated: only symbols that returned a usable quote are counted.
 */
export function useMarketBreadth(market: MarketTab) {
  const poolId = UNIVERSE_POOL_BY_MARKET[market];

  const universe = useResource<{ id: string; label_zh: string; symbols: string[] } | null>({
    queryKey: ["screener", "universe", poolId],
    queryFn: async ({ signal }) => {
      const list = await fetchScreenerUniverse();
      const pool = (list.markets || []).find((m) => m.id === poolId);
      if (!pool) return null;
      void signal;
      return { id: pool.id, label_zh: pool.label_zh, symbols: pool.symbols || [] };
    },
    freshness: "slow",
  });

  const symbols = universe.data?.symbols || [];
  const quotes = useResource<Quote[]>({
    queryKey: ["market", "breadth-quotes", poolId, symbols.length],
    queryFn: ({ signal }) => fetchBatchQuotes(symbols.slice(0, 60), { signal }),
    freshness: "standard",
    enabled: symbols.length > 0,
  });

  const breadth = useMemo<MarketBreadth | null>(() => {
    if (!universe.data || !quotes.data) return null;
    const usable = (Array.isArray(quotes.data) ? quotes.data : []).filter(
      (q) =>
        q &&
        q.quality_status !== "UNAVAILABLE" &&
        typeof q.price === "number" &&
        q.price > 0,
    );
    if (usable.length === 0) return null;

    const rule = MARKET_LIMIT_RULES[market];
    const strongThresholdPct = rule.strongThresholdPct;

    let up = 0;
    let down = 0;
    let flat = 0;
    let strong = 0;
    let weak = 0;
    let newHigh = 0;
    let newLow = 0;
    const qualityNotes = new Set<string>();

    for (const q of usable) {
      const chg = typeof q.change_percent === "number" ? q.change_percent : null;
      if (chg === null) {
        flat += 1;
      } else if (chg > 0) {
        up += 1;
      } else if (chg < 0) {
        down += 1;
      } else {
        flat += 1;
      }
      if (chg !== null && chg >= rule.strongThresholdPct) strong += 1;
      if (chg !== null && chg <= -rule.strongThresholdPct) weak += 1;

      const high = typeof q.fifty_two_week_high === "number" ? q.fifty_two_week_high : null;
      const low = typeof q.fifty_two_week_low === "number" ? q.fifty_two_week_low : null;
      const price = typeof q.price === "number" ? q.price : null;
      if (price !== null && high !== null && high > 0 && price >= high * 0.995) newHigh += 1;
      if (price !== null && low !== null && low > 0 && price <= low * 1.005) newLow += 1;
      if (q.quality_status) qualityNotes.add(q.quality_status);
    }

    return {
      universeLabel: universe.data.label_zh,
      universeSize: universe.data.symbols.length,
      quotedCount: usable.length,
      up,
      down,
      flat,
      strong,
      weak,
      newHigh,
      newLow,
      strongLabel: rule.strongLabel,
      weakLabel: rule.weakLabel,
      limitPct: rule.limitPct,
      qualityNotes: Array.from(qualityNotes),
    };
  }, [universe.data, quotes.data, market]);

  return {
    breadth,
    universeLabel: universe.data?.label_zh || null,
    loading: universe.loading || quotes.loading,
    error: universe.errorMessage || quotes.errorMessage,
    refetch: async () => {
      await universe.refetch();
      await quotes.refetch();
    },
  };
}
