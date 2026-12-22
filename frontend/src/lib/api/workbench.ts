import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type V2MarketRegime = WithDefaults<"V2MarketRegime", "bars_used" | "evidence">;

export type V2MacroPulseItem = DefaultedExcept<"V2MacroPulseItem", "as_of_date">;

export type V2TodayDeltaItem = WithDefaults<"V2TodayDeltaItem", "read">;

export type V2LedgerBookBucket = WithDefaults<"V2LedgerBookBucket">;

export type V2LedgerSummary = Replace<WithDefaults<
  "V2LedgerSummary",
  "live_execution_locked_off" | "cross_book_sum_forbidden"
>, {
  local_paper: V2LedgerBookBucket;
  manual_imported: V2LedgerBookBucket;
  broker_readonly: V2LedgerBookBucket;
}>;

export type V2StrategyHealthSummary = WithDefaults<"V2StrategyHealthSummary">;

export type V2TodayBriefResponse = Replace<WithDefaults<"V2TodayBriefResponse">, {
  market_regime: V2MarketRegime;
  macro_pulse: V2MacroPulseItem[];
  deltas: V2TodayDeltaItem[];
  ledger_summary: V2LedgerSummary;
  strategy_health: V2StrategyHealthSummary;
}>;

export type V2SearchSymbolHit = DefaultedExcept<"V2SearchSymbolHit", "as_of_date">;

export type V2SearchThemeHit = WithDefaults<"V2SearchThemeHit">;

export type V2SearchStrategyHit = Schema<"V2SearchStrategyHit">;

export type V2SearchHypothesisHit = WithDefaults<"V2SearchHypothesisHit", "book_type">;

export type V2SearchCommandHit = Schema<"V2SearchCommandHit">;

export type V2SearchResponse = Replace<WithDefaults<"V2SearchResponse">, {
  symbols: V2SearchSymbolHit[];
  themes: V2SearchThemeHit[];
  strategies: V2SearchStrategyHit[];
  hypotheses: V2SearchHypothesisHit[];
  commands: V2SearchCommandHit[];
}>;

export function fetchTodayBrief(signal?: AbortSignal): PageResult<V2TodayBriefResponse> {
  return pageResult(openapiClient.GET("/api/v2/today/brief", { signal }));
}

export function searchLocal(q: string, limit = 20, signal?: AbortSignal): PageResult<V2SearchResponse> {
  return pageResult(openapiClient.GET("/api/v2/search", { query: { q, limit }, signal }));
}
