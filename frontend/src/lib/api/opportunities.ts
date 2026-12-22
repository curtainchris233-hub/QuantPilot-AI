import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type A09OpportunityStage = Schema<"V2A09OpportunityItem">["stage"];

export type V2A09OpportunityItem = Replace<DefaultedExcept<"V2A09OpportunityItem", "expiry_reason">, {
  source: string;
  stage: string;
}>;

export type V2ScorecardTrackHorizon = WithDefaults<"V2ScorecardTrackHorizon">;

export type V2DualTrackScorecardTrack = Replace<WithDefaults<"V2DualTrackScorecardTrack">, {
  track_id: string;
  horizons: V2ScorecardTrackHorizon[];
}>;

export type V2DualTrackScorecardSummary = Replace<WithDefaults<"V2DualTrackScorecardSummary">, {
  v2_multi_h: V2DualTrackScorecardTrack;
  v1_legacy_12bar: V2DualTrackScorecardTrack;
}>;

export type V2A09OpportunityListResponse = Replace<WithDefaults<"V2A09OpportunityListResponse">, {
  opportunities: V2A09OpportunityItem[];
  scorecard: V2DualTrackScorecardSummary;
}>;

export function fetchA09Opportunities(
  params?: { stage?: string | null; timeframe?: string; symbols?: string; limit?: number },
  signal?: AbortSignal,
): PageResult<V2A09OpportunityListResponse> {
  return pageResult(openapiClient.GET("/api/v2/strategies/signals/a09", {
    query: {
      stage: params?.stage && params.stage !== "ALL" ? params.stage : undefined,
      timeframe: params?.timeframe ?? "1d",
      symbols: params?.symbols,
      limit: params?.limit ?? 60,
    },
    signal,
  }));
}
