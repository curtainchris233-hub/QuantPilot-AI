import type { EngineQuantSymbolAnalysisResponse } from "@/lib/api";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";

export type QuantAnalysisHorizon = 5 | 10 | 20;

/**
 * Additive wire fields for the quant-analysis signal table. They remain optional
 * so cached or older responses do not inherit the total event count for every
 * holding horizon.
 */
export type QuantAnalysisSignalWithHorizonSamples =
  EngineQuantSymbolAnalysisResponse["signals_backtest"][number] & {
    sample_count_5d?: number;
    sample_count_10d?: number;
    sample_count_20d?: number;
    avg_ret_5d_pct?: number | null;
    profit_factor_5d?: number | null;
    profit_factor_10d?: number | null;
    profit_factor_20d?: number | null;
  };

export type QuantAnalysisHorizonMetrics = Pick<
  QuantAnalysisSignalWithHorizonSamples,
  | "sample_count_5d"
  | "sample_count_10d"
  | "sample_count_20d"
  | "win_rate_5d_pct"
  | "win_rate_10d_pct"
  | "win_rate_20d_pct"
  | "profit_factor_5d"
  | "profit_factor_10d"
  | "profit_factor_20d"
>;

const SAMPLE_FIELD: Record<QuantAnalysisHorizon, keyof QuantAnalysisHorizonMetrics> = {
  5: "sample_count_5d",
  10: "sample_count_10d",
  20: "sample_count_20d",
};

const WIN_RATE_FIELD: Record<QuantAnalysisHorizon, keyof QuantAnalysisHorizonMetrics> = {
  5: "win_rate_5d_pct",
  10: "win_rate_10d_pct",
  20: "win_rate_20d_pct",
};

const PROFIT_FACTOR_FIELD: Record<QuantAnalysisHorizon, keyof QuantAnalysisHorizonMetrics> = {
  5: "profit_factor_5d",
  10: "profit_factor_10d",
  20: "profit_factor_20d",
};

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** Missing counts are treated as zero, never backfilled from total signal events. */
export function quantHorizonSampleCount(
  signal: Partial<QuantAnalysisHorizonMetrics>,
  horizon: QuantAnalysisHorizon,
): number {
  const raw = finiteNumber(signal[SAMPLE_FIELD[horizon]]);
  return raw !== null && raw >= 0 ? Math.floor(raw) : 0;
}

export function quantHorizonWinRatePct(
  signal: Partial<QuantAnalysisHorizonMetrics>,
  horizon: QuantAnalysisHorizon,
): number | null {
  if (quantHorizonSampleCount(signal, horizon) < MIN_WIN_RATE_SAMPLES) return null;
  return finiteNumber(signal[WIN_RATE_FIELD[horizon]]);
}

export function formatQuantHorizonWinRate(
  signal: Partial<QuantAnalysisHorizonMetrics>,
  horizon: QuantAnalysisHorizon,
): string | null {
  return formatWinRateText(
    quantHorizonWinRatePct(signal, horizon),
    quantHorizonSampleCount(signal, horizon),
  );
}

export function quantHorizonProfitFactor(
  signal: Partial<QuantAnalysisHorizonMetrics>,
  horizon: QuantAnalysisHorizon,
): number | null {
  if (quantHorizonSampleCount(signal, horizon) < MIN_WIN_RATE_SAMPLES) return null;
  return finiteNumber(signal[PROFIT_FACTOR_FIELD[horizon]]);
}
