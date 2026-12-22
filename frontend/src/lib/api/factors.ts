import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type V2FactorLabRequest = Schema<"V2FactorLabRequest">;

export type V2FactorHorizonPoint = WithDefaults<"V2FactorHorizonPoint">;

export type V2FactorQuantileBucket = WithDefaults<"V2FactorQuantileBucket">;

export type V2FactorNetCurvePoint = WithDefaults<"V2FactorNetCurvePoint">;

export type V2FactorLongOnlyCostSummary = Replace<WithDefaults<"V2FactorLongOnlyCostSummary">, {
  curve: V2FactorNetCurvePoint[];
}>;

export type V2FactorOlsNeutralizationSummary = DefaultedExcept<"V2FactorOlsNeutralizationSummary", "is_date_cutoff">;

export type V2FactorEvaluationItem = Replace<WithDefaults<"V2FactorEvaluationItem">, {
  quantiles: V2FactorQuantileBucket[];
  decay_curve: V2FactorHorizonPoint[];
  ols_neutralization: V2FactorOlsNeutralizationSummary;
  long_only_net_curve: V2FactorLongOnlyCostSummary;
}>;

export type V2FactorDraftSpecSummary = DefaultedExcept<"V2FactorDraftSpecSummary", "snapshot_hash">;

export type V2FactorLabResponse = Replace<DefaultedExcept<
  "V2FactorLabResponse",
  "date_range" | "compiled_strategy_draft"
>, {
  factors: V2FactorEvaluationItem[];
  compiled_strategy_draft?: V2FactorDraftSpecSummary | null;
}>;

export type V2MortalityCascadeRequest = Schema<"V2MortalityCascadeRequest">;

export type V2MortalityCascadeResponse = WithDefaults<"V2MortalityCascadeResponse">;

export function evaluateFactorLab(req: V2FactorLabRequest = {}): PageResult<V2FactorLabResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/factor-lab/evaluate", {
    body: req,
  }));
}

export function retireStrategyMortality(
  req: V2MortalityCascadeRequest,
): PageResult<V2MortalityCascadeResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/mortality/retire", {
    body: req,
  }));
}
