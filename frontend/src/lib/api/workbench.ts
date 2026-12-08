/** QuantPilot AI API client — workbench domain module (split from lib/api.ts). */

import {
  AiInterpretation,
  QualityStatus,
  ResearchEvidence,
  request,
} from "./core";
import type { WatchlistGroupsResponse } from "./analytics";

/* ------------------------------------------- workbench & intelligence API */

export type MarketSession = {
  market: "us_equity" | "hk_equity" | "a_share" | "crypto" | string;
  label: string;
  timezone: string;
  local_time: string;
  status:
    | "OPEN"
    | "OPEN_24X7"
    | "PRE_MARKET"
    | "AFTER_HOURS"
    | "LUNCH_BREAK"
    | "CLOSED"
    | "HOLIDAY_CLOSED"
    | string;
  status_label: string;
  is_early_close?: boolean;
  regular_close_hhmm?: string | null;
  session_note_zh?: string | null;
};

export type PulseCard = {
  symbol: string;
  label: string;
  name: string;
  unit: "USD" | "HKD" | "CNY" | "INDEX" | "YIELD" | string;
  currency: string;
  price: number | null;
  change: number | null;
  change_percent: number | null;
  quality_status: QualityStatus;
  source: string;
  updated_at: string | null;
};

export type WatchlistItem = {
  symbol: string;
  canonical_symbol: string;
  name?: string;
  market: "us_equity" | "hk_equity" | "a_share" | "crypto" | string;
  currency: string;
  market_timezone: string;
  group: string;
  note: string;
  pinned?: boolean;
  added_at: string;
};

export type WatchlistQuote = WatchlistItem & {
  name: string;
  price: number | null;
  change: number | null;
  change_percent: number | null;
  volume: number | null;
  pe_ratio: number | null;
  market_cap: number | null;
  quality_status: QualityStatus;
  quote_deferred?: boolean;
  source: string;
  updated_at: string | null;
  in_portfolio: boolean;
  holding_quantity: number;
};

export type MoverItem = {
  symbol: string;
  name: string;
  market: string;
  currency: string;
  price: number;
  change_percent: number;
  direction: "UP" | "DOWN";
  reason: string;
  in_portfolio: boolean;
  quality_status: QualityStatus;
};

export type EarningsRadarItem = {
  symbol: string;
  name: string;
  market: string;
  next_earnings_days: number;
  in_portfolio: boolean;
  urgency: "HIGH" | "MEDIUM" | "NORMAL" | string;
  as_of: string | null;
};

export type WorkbenchPulse = {
  as_of: string;
  cache_hit: boolean;
  sessions: MarketSession[];
  all_sessions?: MarketSession[];
  vix_available: boolean;
  vix_level: number | null;
  market_regime: string | null;
  markets: {
    us: PulseCard[];
    hk: PulseCard[];
    cn: PulseCard[];
    macro: PulseCard[];
  };
  crypto_pulse?: PulseCard[];
  watchlist: {
    items: WatchlistQuote[];
    count: number;
    total_count?: number;
    loaded_count?: number;
    next_offset?: number;
    has_more?: boolean;
    pending_count?: number;
    persisted: boolean;
    updated_at: string | null;
  };
  movers: MoverItem[];
  earnings_radar: {
    upcoming: EarningsRadarItem[];
    undisclosed_symbols: string[];
    undisclosed_count: number;
  };
};

export type WatchlistResponse = {
  items: WatchlistItem[];
  count: number;
  total_count?: number;
  loaded_count?: number;
  offset?: number;
  limit?: number | null;
  has_more?: boolean;
  persisted: boolean;
  updated_at: string | null;
};

export type NewsItem = {
  news_id: string;
  title: string;
  summary: string;
  url: string | null;
  source: string;
  market: "us_equity" | "hk_equity" | "a_share" | "macro" | string;
  category: string;
  affected_symbols: string[];
  in_watchlist: boolean;
  in_portfolio: boolean;
  published_at: string;
  relevance_score?: number;
  relation_type?: "DIRECT" | "SECTOR_PEER" | "MACRO_MARKET" | "WEAK" | string;
  relation_label_zh?: string;
  match_reason_zh?: string;
  sentiment?: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  sentiment_label_zh?: string;
};

export type NewsSentimentSummary = {
  bullish_count: number;
  bearish_count: number;
  neutral_count: number;
  alignment: "BULLISH" | "BEARISH" | "MIXED" | "NEUTRAL" | string;
  alignment_label_zh: string;
  avg_relevance: number;
  scoring_method: string;
};

export type MarketNewsResponse = {
  as_of: string;
  scope: string;
  symbol: string | null;
  quality_status: QualityStatus;
  sources_used: string[];
  source_errors: string[];
  cache_hit: boolean;
  count: number;
  sentiment_summary?: NewsSentimentSummary;
  items: NewsItem[];
};

export type EventAssetImpact = {
  symbol: string;
  name: string;
  currency: string;
  price: number | null;
  change_percent: number | null;
  quality_status: QualityStatus;
  composite_score: number | null;
  risk_score: number | null;
  next_earnings_days: number | null;
  in_watchlist: boolean;
  in_portfolio: boolean;
  holding_quantity: number;
};

export type EventAnalysis = {
  generated_at: string;
  cache_hit: boolean;
  generation_mode: "deterministic_event_brief" | "llm_synthesized" | string;
  llm_configured: boolean;
  llm_provider: string | null;
  llm_model: string | null;
  llm_status: "not_configured" | "ok" | "error_fallback" | string;
  llm_error: string | null;
  event_fact: {
    news_id: string;
    title: string;
    summary: string;
    source: string;
    url: string | null;
    published_at: string;
    market: string;
    category: string;
  };
  affected_assets: EventAssetImpact[];
  evidences: ResearchEvidence[];
  deterministic_analysis: {
    type: "inference";
    event_category: string;
    exposure_summary: string;
    impact_dimensions: string[];
    watch_triggers: string[];
    falsification_conditions: string[];
    evidence_refs: string[];
  };
  ai_interpretation: AiInterpretation | null;
  unavailable_metrics: string[];
  disclaimer: string;
};

export type LlmSettingsPublic = {
  configured: boolean;
  provider: string;
  base_url: string;
  model: string;
  timeout_seconds: number;
  key_source: "saved" | "env" | "none" | string;
  api_key_masked: string;
  supported_providers: string[];
  provider_defaults: Record<string, { base_url: string; model: string }>;
  updated_at: string | null;
};

export type LlmTestResult = {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  message: string;
};

export function fetchWorkbenchPulse(refresh = false): Promise<WorkbenchPulse> {
  const qs = refresh ? "?refresh=true" : "";
  return request<WorkbenchPulse>(`/api/workbench/pulse${qs}`, { timeoutMs: 45_000 });
}

export function fetchWatchlist(params?: {
  offset?: number;
  limit?: number;
}): Promise<WatchlistResponse> {
  const qs = new URLSearchParams();
  if (typeof params?.offset === "number" && params.offset > 0) qs.set("offset", String(params.offset));
  if (typeof params?.limit === "number" && params.limit > 0) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<WatchlistResponse>(`/api/workbench/watchlist${suffix}`, { timeoutMs: 30_000 });
}

export function addWatchlistItem(payload: {
  symbol: string;
  group?: string;
  note?: string;
}): Promise<{ status: string; item: WatchlistItem; watchlist: WatchlistResponse }> {
  return request("/api/workbench/watchlist/items", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function removeWatchlistItem(
  symbol: string,
): Promise<{ status: string; watchlist: WatchlistResponse }> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  return request(`/api/workbench/watchlist/items/${sym}`, { method: "DELETE" });
}

export type WatchlistCatalogImportResponse = {
  status: string;
  added_symbols: number;
  added_groups: number;
  watchlist: WatchlistResponse;
  groups: WatchlistGroupsResponse;
};

export function importWatchlistCatalog(): Promise<WatchlistCatalogImportResponse> {
  return request<WatchlistCatalogImportResponse>("/api/workbench/watchlist/import-catalog", {
    method: "POST",
    timeoutMs: 30_000,
  });
}

export function fetchMarketNews(params?: {
  scope?: "all" | "watchlist" | "us" | "hk" | "cn" | "macro";
  symbol?: string;
  limit?: number;
  refresh?: boolean;
  signal?: AbortSignal;
}): Promise<MarketNewsResponse> {
  const qs = new URLSearchParams();
  if (params?.scope) qs.set("scope", params.scope);
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<MarketNewsResponse>(`/api/intelligence/news${suffix}`, {
    timeoutMs: 30_000,
    signal: params?.signal,
  });
}

export function analyzeMarketEvent(payload: {
  news_id?: string;
  title?: string;
  summary?: string;
  source?: string;
  url?: string | null;
  published_at?: string;
  market?: string;
  category?: string;
  symbols?: string[];
  refresh?: boolean;
}): Promise<EventAnalysis> {
  return request<EventAnalysis>("/api/intelligence/analyze-event", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function fetchLlmSettings(): Promise<LlmSettingsPublic> {
  return request<LlmSettingsPublic>("/api/settings/llm");
}

export function updateLlmSettings(payload: {
  provider?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
  timeout_seconds?: number;
  clear_api_key?: boolean;
}): Promise<{ status: string; llm: LlmSettingsPublic; message: string }> {
  return request("/api/settings/llm", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function testLlmConnection(payload?: {
  provider?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
}): Promise<LlmTestResult> {
  return request<LlmTestResult>("/api/settings/llm/test", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 25_000,
  });
}

