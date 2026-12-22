import type { V2FactorEvaluationItem, V2FactorHorizonPoint, V2FactorLabResponse } from "@/lib/apiV2";

export type FactorCostStressMode = "1x" | "2x";

export interface CanonicalFactorOption {
  readonly key: string;
  readonly labelZh: string;
}

export const CANONICAL_FACTOR_OPTIONS: ReadonlyArray<CanonicalFactorOption> = [
  { key: "momentum_5d", labelZh: "5日动量" },
  { key: "momentum_20d", labelZh: "20日动量" },
  { key: "volatility_20d", labelZh: "20日波动" },
  { key: "volume_ratio", labelZh: "量比 5/20" },
  { key: "mean_reversion_zscore", labelZh: "均值回归 Z" },
  { key: "range_compression", labelZh: "ATR 挤压" },
  { key: "wilder_rsi_14", labelZh: "Wilder RSI" },
];

export const FACTOR_LABEL_ZH: Readonly<Record<string, string>> = Object.fromEntries(
  CANONICAL_FACTOR_OPTIONS.map((item) => [item.key, item.labelZh]),
);

export function toggleFactorSelection(
  current: ReadonlyArray<string>,
  target: string,
): string[] {
  if (current.includes(target)) {
    if (current.length <= 1) return [...current];
    return current.filter((item) => item !== target);
  }
  return [...current, target];
}

export function isSurvivorshipBiased(
  res: Pick<V2FactorLabResponse, "survivorship_coverage_ratio" | "survivorship_warning" | "validity_tag">,
): boolean {
  return (
    Boolean(res.survivorship_warning) ||
    res.survivorship_coverage_ratio < 0.95 ||
    String(res.validity_tag || "").toUpperCase() === "EXPLORATORY_SURVIVORSHIP_BIASED"
  );
}

export function isVifCollinearityBlocked(
  item: Pick<V2FactorEvaluationItem, "vif" | "collinearity_blocked">,
): boolean {
  return Boolean(item.collinearity_blocked) || (typeof item.vif === "number" && item.vif > 5.0);
}

export function formatFactorDecaySummary(curve: ReadonlyArray<V2FactorHorizonPoint>): string {
  const targetHorizons = [1, 3, 5, 10];
  const byHorizon = new Map<number, number | null>();
  for (const pt of curve) {
    byHorizon.set(pt.horizon, pt.rank_ic);
  }
  return targetHorizons
    .map((h) => {
      const val = byHorizon.get(h);
      if (typeof val !== "number" || !Number.isFinite(val)) return "—";
      return `${val >= 0 ? "+" : ""}${val.toFixed(2)}`;
    })
    .join(" / ");
}

export function fmtSignedDec(val: number | null | undefined, digits = 3): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(digits)}`;
}
