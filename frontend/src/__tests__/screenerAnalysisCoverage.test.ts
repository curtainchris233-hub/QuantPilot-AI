import { describe, expect, it } from "vitest";
import type { ScreenerItem } from "@/lib/api";
import {
  DEFAULT_FORM,
  PRESETS,
  buildFilters,
  evaluateClientFilters,
  financialCoverageDisplay,
  nextEarningsLabelZh,
  normalizeThresholds,
  peTtmStatusLabelZh,
} from "@/features/screener/screenerHelpers";

function item(overrides: Partial<ScreenerItem> = {}): ScreenerItem {
  return {
    symbol: "AAPL",
    name: "Apple",
    price: 100,
    change_percent: 1,
    investment_score: 80,
    timing_score: 70,
    risk_score: 30,
    composite_score: 75,
    ...overrides,
  };
}

describe("QP-017 screener analysis completeness", () => {
  it("sends complete_analysis_only through buildFilters", () => {
    const filters = buildFilters({
      ...DEFAULT_FORM,
      complete_analysis_only: true,
    });
    expect(filters.complete_analysis_only).toBe(true);
    expect(filters.market).toBe("US");
  });

  it("filters incomplete rows locally with an incomplete_data exclusion reason", () => {
    const complete = item({
      symbol: "AAPL",
      analysis_status: "COMPLETE",
      financial_inputs_measured: 10,
      financial_inputs_expected: 10,
      financial_coverage_pct: 100,
      financial_coverage_status: "COMPLETE",
    });
    const riskGapOnly = item({
      symbol: "MSFT",
      analysis_status: "PARTIAL",
      financial_inputs_measured: 10,
      financial_inputs_expected: 10,
      financial_coverage_pct: 100,
      financial_coverage_status: "COMPLETE",
      risk_unavailable_inputs: ["systemic_risk"],
    });

    const result = evaluateClientFilters([complete, riskGapOnly], {
      ...DEFAULT_FORM,
      complete_analysis_only: true,
    });

    expect(result.matched.map((row) => row.symbol)).toEqual(["AAPL"]);
    expect(result.excluded.incomplete_data).toBe(1);
    expect(result.nearMisses).toEqual([]);
  });

  it("renders an ETF financial denominator as N/A instead of fake coverage", () => {
    const etf = item({
      symbol: "QQQ",
      asset_class: "etf",
      analysis_status: "COMPLETE",
      valuation_applicable: false,
      financial_inputs_measured: 0,
      financial_inputs_expected: 0,
      financial_coverage_pct: null,
      financial_coverage_status: "NOT_APPLICABLE",
      not_applicable_inputs: ["gross_margin", "roe", "pe_ttm"],
      not_applicable_input_labels_zh: ["毛利率", "净资产收益率", "滚动市盈率"],
      pe_ttm_status: "not_applicable_asset",
      pe_ttm_label_zh: "不适用（非公司资产）",
      next_earnings_days: null,
    });

    const display = financialCoverageDisplay(etf);
    expect(display.summary).toBe("财务输入 N/A");
    expect(display.summary).not.toContain("100");
    expect(display.detail).toContain("3 项");
    expect(peTtmStatusLabelZh(etf)).toBe("不适用（非公司资产）");
    expect(nextEarningsLabelZh(etf)).toBe("不适用（非单一经营公司）");
  });

  it("migrates old saved presets and preserves the new switch across presets", () => {
    const migrated = normalizeThresholds({
      min_investment_score: "68",
      min_timing_score: "",
      max_risk_score: "60",
      min_composite_score: "55",
      max_pe: "35",
      max_pb: "",
      sort_by: "investment_score",
      sort_desc: true,
    });
    expect(migrated.complete_analysis_only).toBe(false);
    expect(migrated.min_investment_score).toBe("68");

    const completePreset = PRESETS.find((preset) => preset.id === "complete");
    expect(completePreset?.thresholds.complete_analysis_only).toBe(true);
    expect(PRESETS.every((preset) => typeof preset.thresholds.complete_analysis_only === "boolean")).toBe(true);
  });
});
