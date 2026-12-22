import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";
import type { V2ProviderCapabilityCard } from "./dataManager";

export interface V2ResearchBar {
  date?: string;
  timestamp?: string;
  bar_start_utc?: string;
  bar_end_utc?: string;
  available_at_utc?: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number | null;
  [key: string]: unknown;
}

export type V2ResearchIndicators = WithDefaults<"V2ResearchIndicators">;

export type V2ResonanceCell = WithDefaults<"V2ResonanceCell", "available" | "bar_count">;

export type V2ResearchStrategyMatch = DefaultedExcept<
  "V2ResearchStrategyMatch",
  "regime_label" | "evaluated_as_of_utc"
>;

export type V2EvidenceRef = WithDefaults<"V2EvidenceRef", "pit_verified" | "ai_training_allowed">;

export type V2OllamaGuardStatus = DefaultedExcept<"V2OllamaGuardStatus", "last_verified_at_utc">;

export type V2AiPrivacyStatusResponse = Replace<WithDefaults<"V2AiPrivacyStatusResponse">, {
  ollama_guard: V2OllamaGuardStatus;
  macro_compliance_policy: WithDefaults<"V2MacroCompliancePolicy">;
  egress_audit_log: WithDefaults<"V2EgressAuditEntry">[];
}>;

export type V2SecurityResearchResponse = Replace<WithDefaults<
  "V2SecurityResearchResponse",
  "split" | "available" | "replay_mode" | "paper_order_locked" | "live_execution_locked_off"
  | "bar_count"
>, {
  bars: V2ResearchBar[];
  indicators: V2ResearchIndicators;
  secondary_bars_4h: V2ResearchBar[];
  secondary_indicators?: V2ResearchIndicators | null;
  regime: WithDefaults<"V2ResearchRegime", "atr_pct" | "atr_pct_percentile" | "bar_count">;
  resonance_matrix: Record<string, V2ResonanceCell>;
  strategy_matches: V2ResearchStrategyMatch[];
  sec_fundamentals: WithDefaults<"V2SecFundamentalsSummary", "available" | "pit_verified">;
  ai_research: Replace<WithDefaults<
    "V2ResearchAiStatus",
    "external_search_disabled" | "fail_closed" | "non_pit_blocked"
  >, {
    ollama_guard?: V2OllamaGuardStatus | null;
  }>;
  evidence_refs: V2EvidenceRef[];
  data_quality: Replace<Schema<"V2ResearchDataQuality">, { prewired_tier1_slots: V2ProviderCapabilityCard[] }>;
}>;

export type V2HypothesisRecord = Replace<WithDefaults<
  "V2HypothesisRecord",
  "invalidation_rules" | "linked_trade_ids" | "anchor_price"
>, {
  check_runs: WithDefaults<"V2HypothesisCheckRun", "details">[];
  postmortem?: Schema<"V2HypothesisPostmortem"> | null;
}>;

export type V2HypothesisListResponse = Replace<WithDefaults<"V2HypothesisListResponse">, {
  items: V2HypothesisRecord[];
}>;

export type CreateHypothesisRequest = {
  symbol: string;
  thesis_text: string;
  direction?: "BULL" | "BEAR" | "NEUTRAL" | string;
  book_type?: string;
  horizon_days?: number;
  anchor_price?: number;
  invalidation_rules: Array<Record<string, unknown>>;
  linked_snapshot_id?: string | null;
  linked_opportunity_id?: string | null;
  linked_plan_id?: string | null;
  linked_trade_ids?: string[];
};

export type SavePostmortemRequest = {
  note_text: string;
  attribution_tag?: string;
};

export type V2HypothesisPostmortemResponse = Replace<Schema<"V2HypothesisPostmortemResponse">, {
  postmortem: Schema<"V2HypothesisPostmortem">;
}>;

export function fetchSecurityResearch(
  symbol: string,
  params?: { tf?: string; split?: boolean; replay_cutoff_utc?: string | null },
  signal?: AbortSignal,
): PageResult<V2SecurityResearchResponse> {
  return pageResult(openapiClient.GET("/api/v2/research/{symbol}", {
    path: { symbol: symbol.trim().toUpperCase() },
    query: {
      tf: params?.tf ?? "1d",
      split: params?.split || undefined,
      replay_cutoff_utc: params?.replay_cutoff_utc,
    },
    signal,
  }));
}

export function fetchHypotheses(symbol?: string, signal?: AbortSignal): PageResult<V2HypothesisListResponse> {
  return pageResult(openapiClient.GET("/api/v2/hypotheses", {
    query: { symbol: symbol?.trim().toUpperCase() },
    signal,
  }));
}

export function createHypothesis(body: CreateHypothesisRequest): PageResult<V2HypothesisRecord> {
  return pageResult(openapiClient.POST("/api/v2/hypotheses", { body }));
}

export function saveHypothesisPostmortem(
  id: string,
  body: SavePostmortemRequest,
): PageResult<V2HypothesisPostmortemResponse> {
  return openapiClient.POST("/api/v2/hypotheses/{hypothesis_id}/postmortem", {
    path: { hypothesis_id: id },
    body,
  });
}

export function fetchAiPrivacyStatus(signal?: AbortSignal): PageResult<V2AiPrivacyStatusResponse> {
  return pageResult(openapiClient.GET("/api/v2/ai/privacy-status", { signal }));
}
