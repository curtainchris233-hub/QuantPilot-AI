"use client";

import { createElement, useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ApiError } from "@/lib/api";

export type CompositeQueryKeyInput = {
  domain: string;
  symbol?: string | null;
  market?: string | null;
  interval?: string | null;
  adjustment?: string | null;
  currency?: string | null;
  params?: Record<string, unknown> | null;
  scope?: string | null;
};

/**
 * Deterministically serialize nested query parameter objects so identical
 * logical requests always map to the exact same TanStack Query key while
 * differing params/adjustments/scopes remain strictly isolated.
 */
export function canonicalizeQueryParams(value: unknown): unknown {
  if (value === undefined) return null;
  if (value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) {
    return value.map((item) => canonicalizeQueryParams(item));
  }
  const entries = Object.entries(value as Record<string, unknown>)
    .filter(([, v]) => v !== undefined)
    .sort(([a], [b]) => a.localeCompare(b));
  const out: Record<string, unknown> = {};
  for (const [k, v] of entries) {
    out[k] = canonicalizeQueryParams(v);
  }
  return out;
}

export function normalizeSymbolKey(raw?: string | null): string {
  return (raw || "").trim().toUpperCase();
}

export function normalizeIntervalKey(raw?: string | null): string {
  const iv = (raw || "1d").trim().toLowerCase();
  if (iv === "240m") return "4h";
  if (iv === "60m") return "1h";
  return iv || "1d";
}

/**
 * Builds a deterministic composite TanStack Query cache key covering
 * `(domain, scope, symbol, market, interval, adjustment, currency, params)`.
 */
export function buildCompositeQueryKey(input: CompositeQueryKeyInput) {
  const normalizedSymbol = normalizeSymbolKey(input.symbol);
  const normalizedMarket = (input.market || "AUTO").trim().toUpperCase();
  const normalizedInterval = normalizeIntervalKey(input.interval);
  const normalizedAdjustment = (input.adjustment || "raw").trim().toLowerCase();
  const normalizedCurrency = (input.currency || "AUTO").trim().toUpperCase();
  const normalizedScope = (input.scope || "PUBLIC").trim().toUpperCase();
  const canonicalParams = input.params ? canonicalizeQueryParams(input.params) : null;

  return [
    "qp",
    input.domain.trim().toLowerCase(),
    {
      scope: normalizedScope,
      symbol: normalizedSymbol || null,
      market: normalizedMarket,
      interval: normalizedInterval,
      adjustment: normalizedAdjustment,
      currency: normalizedCurrency,
      params: canonicalParams,
    },
  ] as const;
}

/**
 * Guards UI state against out-of-order delayed responses during rapid cross-market
 * symbol switches (e.g. NVDA -> TSLA -> 0700.HK -> 600519.SH -> BTC-USDT).
 */
export function isMatchingSymbolResponse(
  requestedSymbol: string | null | undefined,
  responseSymbol: string | null | undefined,
  canonicalSymbol?: string | null,
): boolean {
  const req = normalizeSymbolKey(requestedSymbol);
  if (!req) return false;
  const resp = normalizeSymbolKey(responseSymbol);
  const canon = normalizeSymbolKey(canonicalSymbol);
  return resp === req || (Boolean(canon) && canon === req);
}

export function guardSymbolIdentity<
  T extends { symbol?: string | null; canonical_symbol?: string | null },
>(requestedSymbol: string | null | undefined, payload: T | null | undefined): T | null {
  if (!payload) return null;
  return isMatchingSymbolResponse(requestedSymbol, payload.symbol, payload.canonical_symbol)
    ? payload
    : null;
}

export const queryKeys = {
  snapshot: (opts: {
    symbol: string;
    market?: string | null;
    interval?: string | null;
    adjustment?: string | null;
    currency?: string | null;
    datasetVersion?: string | null;
    start?: string | null;
    end?: string | null;
    scope?: string | null;
  }) =>
    buildCompositeQueryKey({
      domain: "market.snapshot",
      symbol: opts.symbol,
      market: opts.market,
      interval: opts.interval || "1d",
      adjustment: opts.adjustment || "raw",
      currency: opts.currency,
      scope: opts.scope,
      params: {
        dataset_version: opts.datasetVersion || null,
        start: opts.start || null,
        end: opts.end || null,
      },
    }),

  bars: (opts: {
    symbol: string;
    period?: string;
    interval?: string;
    adjustment?: string;
    currency?: string | null;
    scope?: string | null;
  }) =>
    buildCompositeQueryKey({
      domain: "market.bars",
      symbol: opts.symbol,
      interval: opts.interval || "1d",
      adjustment: opts.adjustment || "raw",
      currency: opts.currency,
      scope: opts.scope,
      params: { period: opts.period || "1y" },
    }),

  trend: (opts: {
    symbol: string;
    interval: string;
    period?: string;
    preset?: string;
    cutoffIndex?: number | null;
    allowShort?: boolean;
    revealOutcome?: boolean;
    maFilter?: boolean;
    scope?: string | null;
  }) =>
    buildCompositeQueryKey({
      domain: "trend.analyze",
      symbol: opts.symbol,
      interval: opts.interval,
      adjustment: "raw",
      scope: opts.scope,
      params: {
        period: opts.period || "1y",
        preset: opts.preset || "practical",
        cutoff_index: opts.cutoffIndex ?? null,
        allow_short: Boolean(opts.allowShort),
        reveal_outcome: Boolean(opts.revealOutcome),
        ma_filter: Boolean(opts.maFilter),
      },
    }),

  scorecard: (opts: { symbol?: string; timeframe?: string; scope?: string | null }) =>
    buildCompositeQueryKey({
      domain: "trend.scorecard",
      symbol: opts.symbol || "",
      interval: opts.timeframe || "1d",
      adjustment: "raw",
      scope: opts.scope,
    }),

  prediction: (opts: { symbol: string; reanchorLive?: boolean; scope?: string | null }) =>
    buildCompositeQueryKey({
      domain: "predictions.symbol",
      symbol: opts.symbol,
      interval: "1d",
      adjustment: "raw",
      scope: opts.scope,
      params: { reanchor_live: opts.reanchorLive !== false },
    }),

  jobs: (opts?: { status?: string | null; jobType?: string | null; scope?: string | null }) =>
    buildCompositeQueryKey({
      domain: "jobs.list",
      scope: opts?.scope || "LOCAL_RESEARCH",
      interval: "none",
      adjustment: "none",
      params: {
        status: opts?.status || null,
        job_type: opts?.jobType || null,
      },
    }),

  syncPull: (opts?: { cursor?: string | null; types?: string | null; scope?: string | null }) =>
    buildCompositeQueryKey({
      domain: "sync.pull",
      scope: opts?.scope || "CLOUD",
      interval: "none",
      adjustment: "none",
      params: {
        cursor: opts?.cursor || "",
        types: opts?.types || "",
      },
    }),

  health: (scope?: string | null) =>
    buildCompositeQueryKey({
      domain: "settings.health",
      scope: scope || "SYSTEM",
      interval: "none",
      adjustment: "none",
    }),
};

const NON_RETRYABLE_STATUS = new Set([400, 401, 403, 404, 405, 409, 422]);

export function createQuantPilotQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 10 * 60_000,
        refetchOnWindowFocus: false,
        refetchOnReconnect: true,
        retry: (failureCount, error) => {
          const err = error as ApiError | undefined;
          if (err?.code === "ABORTED") return false;
          if (typeof err?.status === "number" && NON_RETRYABLE_STATUS.has(err.status)) {
            return false;
          }
          return failureCount < 1;
        },
      },
      mutations: {
        retry: false,
      },
    },
  });
}

let browserQueryClient: QueryClient | undefined;

export function getQueryClient(): QueryClient {
  if (typeof window === "undefined") {
    return createQuantPilotQueryClient();
  }
  if (!browserQueryClient) {
    browserQueryClient = createQuantPilotQueryClient();
  }
  return browserQueryClient;
}

export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState<QueryClient>(() => getQueryClient());
  return createElement(QueryClientProvider, { client }, children);
}
