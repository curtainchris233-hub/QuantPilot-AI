import { openapiClient, type ApiRequestBody } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type SamplePillar = Replace<Schema<"SamplePillar">, {
  pit_grade: string;
}>;

export type CostPillar = WithDefaults<"CostPillar">;

export type OosPillar = WithDefaults<"OosPillar">;

export type RegimeCell = Replace<WithDefaults<"RegimeCell">, {
  status: string;
}>;

export type CompactRegimeCell = Replace<WithDefaults<"CompactRegimeCell">, {
  status: string;
}>;

export type RegimeAdaptabilityPillar = Replace<Schema<"RegimeAdaptabilityPillar">, {
  matrix: Record<string, RegimeCell>;
  compact_cells: CompactRegimeCell[];
}>;

export type ForwardPaperPillar = Replace<WithDefaults<"ForwardPaperPillar">, {
  retention_verdict: string;
}>;

export type StrategyComparisonRecord = Replace<Schema<"StrategyComparisonRecord">, {
  sample: SamplePillar;
  cost: CostPillar;
  oos: OosPillar;
  regime_adaptability: RegimeAdaptabilityPillar;
  forward_paper: ForwardPaperPillar;
}>;

export type ComparisonRegistryResponse = Replace<WithDefaults<"ComparisonRegistryResponse">, {
  strategies: StrategyComparisonRecord[];
}>;

export type CompareStrategiesResponse = Replace<Schema<"CompareStrategiesResponse">, {
  strategies: StrategyComparisonRecord[];
  metric_comparisons: Replace<WithDefaults<"MetricComparisonRow">, { pillar: string }>[];
  regime_side_by_side: Replace<WithDefaults<"RegimeComparisonRow">, { cells: RegimeCell[] }>[];
}>;

export type V2SpecAuditIssue = WithDefaults<"V2SpecAuditIssue", "severity">;

export type V2ValidateSpecResponse = Replace<WithDefaults<"V2ValidateSpecResponse", "nl_ai_locked_to_draft">, {
  compiled_ir?: Record<string, unknown> | null;
  violations: V2SpecAuditIssue[];
  warnings: V2SpecAuditIssue[];
}>;

export type V2BacktestRequest = Replace<Schema<"V2BacktestRequest">, {
  spec?: Record<string, unknown> | null;
}>;

export type V2BacktestStressLevel = WithDefaults<"V2BacktestStressLevel">;

export type V2BacktestResponse = Replace<DefaultedExcept<"V2BacktestResponse", "snapshot_hash">, {
  metrics: WithDefaults<"V2BacktestMetrics">;
  stress_test: Replace<WithDefaults<"V2BacktestStressTest">, {
    "1x": V2BacktestStressLevel;
    "2x": V2BacktestStressLevel;
    "3x": V2BacktestStressLevel;
  }>;
  horizon_summary: WithDefaults<"V2BacktestHorizonRow">[];
  equity_curve: WithDefaults<"V2BacktestEquityPoint">[];
  trades: WithDefaults<"V2BacktestTradeRecord">[];
}>;

export type MortalityLogResponse = Replace<WithDefaults<"MortalityLogResponse">, {
  obituaries: Replace<WithDefaults<"StrategyObituaryRecord">, { status: string; retention_verdict: string }>[];
}>;

export type V2NlDraftRequest = Schema<"V2NlDraftRequest">;

export type V2NlDraftResponse = Replace<DefaultedExcept<
  "V2NlDraftResponse",
  "snapshot_hash" | "spec_dict" | "compiled_ir"
>, {
  engine: string;
  source_origin: string;
  lifecycle_stage: string;
  violations: V2SpecAuditIssue[];
  warnings: V2SpecAuditIssue[];
}>;

export type V2PlateauRequest = WithDefaults<"V2PlateauRequest", "symbol" | "strategy_id">;

export type V2WalkForwardSplitMetrics = Replace<WithDefaults<"V2WalkForwardSplitMetrics">, {
  split: string;
}>;

export type V2PlateauCell = WithDefaults<"V2PlateauCell">;

export type V2PlateauResponse = Replace<WithDefaults<"V2PlateauResponse">, {
  in_sample: V2WalkForwardSplitMetrics;
  out_of_sample: V2WalkForwardSplitMetrics;
  plateau_verdict: string;
  matrix: V2PlateauCell[][];
  cells: V2PlateauCell[];
}>;

export type V2TwelveStageStatus = Schema<"V2TwelveStageItem">["status"];

export type V2TwelveStageVerifyRequest = WithDefaults<"V2TwelveStageVerifyRequest", "strategy_id" | "mode" | "persist">;

export type V2TwelveStageItem = WithDefaults<"V2TwelveStageItem">;

export type V2TwelveStageSymbolSummary = WithDefaults<"V2TwelveStageSymbolSummary", "oos_trades">;

export type V2TwelveStageVerifyResponse = Replace<WithDefaults<"V2TwelveStageVerifyResponse">, {
  stages: V2TwelveStageItem[];
  symbol_breakdown: V2TwelveStageSymbolSummary[];
}>;

export type V2TwelveStageLatestResponse = Replace<WithDefaults<"V2TwelveStageLatestResponse">, {
  report: V2TwelveStageVerifyResponse | null;
}>;

export function fetchStrategyRegistry(signal?: AbortSignal): PageResult<ComparisonRegistryResponse> {
  return pageResult(openapiClient.GET("/api/v2/strategies/comparison-registry", {
    signal,
  }));
}

export function compareStrategies(ids: string[]): PageResult<CompareStrategiesResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/compare", {
    body: { strategy_ids: ids },
  }));
}

export function validateStrategySpec(
  spec: string | Record<string, unknown>,
): PageResult<V2ValidateSpecResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/validate-spec", {
    body: typeof spec === "string" ? { raw: spec } : { spec },
  }));
}

export function runStrategyBacktest(body: V2BacktestRequest): PageResult<V2BacktestResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/backtest", {
    // The existing editor accepts uncompiled specs; validation belongs to the server.
    body: body as ApiRequestBody<"/api/v2/strategies/backtest", "post">,
  }));
}

export function fetchStrategyMortality(signal?: AbortSignal): PageResult<MortalityLogResponse> {
  return pageResult(openapiClient.GET("/api/v2/strategies/mortality", { signal }));
}

export function draftStrategyFromNl(req: V2NlDraftRequest): PageResult<V2NlDraftResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/nl-draft", { body: req }));
}

export function runStrategyPlateau(req: V2PlateauRequest): PageResult<V2PlateauResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/plateau", { body: req }));
}

export function runTwelveStageVerification(
  req: V2TwelveStageVerifyRequest,
): PageResult<V2TwelveStageVerifyResponse> {
  return pageResult(openapiClient.POST("/api/v2/strategies/verify-12stage", {
    body: req,
  }));
}

export function fetchLatestTwelveStageReport(
  strategyId: string,
  signal?: AbortSignal,
): PageResult<V2TwelveStageLatestResponse> {
  return pageResult(openapiClient.GET("/api/v2/strategies/verify-12stage/latest", {
    query: { strategy_id: strategyId.trim() },
    signal,
  }));
}
