import { describe, expect, it } from "vitest";
import type {
  FundamentalSnapshot,
  ResearchBrief,
  ResearchDimension,
  SymbolPredictionResponse,
} from "@/lib/api";
import {
  deriveArgumentGroups,
  deriveValuationRows,
  resolveScenarioStatus,
} from "@/features/research/researchDerive";

function dimension(overrides: Partial<ResearchDimension>): ResearchDimension {
  return {
    title: "基本面",
    type: "fact",
    content: "后端证据",
    evidence_refs: ["E1"],
    ...overrides,
  } as ResearchDimension;
}

function brief(overrides: Partial<ResearchBrief> = {}): ResearchBrief {
  return {
    canonical_symbol: "NVDA",
    name: "NVIDIA",
    ten_dimensions: [],
    facts: [],
    inferences: [],
    falsification_conditions: [],
    evidences: [],
    data_quality: {},
    provenance: {},
    unavailable_metrics: [],
    ...overrides,
  } as ResearchBrief;
}

describe("QP-021 research evidence and scenario truthfulness", () => {
  it("keeps factual and inference dimensions separate and preserves evidence references", () => {
    const groups = deriveArgumentGroups(
      brief({
        ten_dimensions: [
          dimension({ title: "基本面事实", type: "fact", content: "营收事实", evidence_refs: ["E1"] }),
          dimension({ title: "估值推断", type: "inference", content: "估值推断", evidence_refs: ["E2"] }),
          dimension({ title: "技术趋势", type: "fact", content: "趋势事实", evidence_refs: ["E3"] }),
          dimension({ title: "风险证伪", type: "falsification", content: "跌破条件", evidence_refs: ["E4"] }),
        ],
      }),
      null,
    );
    expect(groups.find((g) => g.id === "fundamental")?.points).toEqual(["营收事实", "估值推断"]);
    expect(groups.find((g) => g.id === "technical")?.evidenceIds).toEqual(["E3"]);
    expect(groups.find((g) => g.id === "risk")?.points).toContain("跌破条件");
    expect(groups.find((g) => g.id === "risk")?.evidenceIds).toEqual(["E4"]);
  });

  it("does not invent a research conclusion when a factor group is absent", () => {
    const groups = deriveArgumentGroups(brief(), null);
    expect(groups.every((group) => group.points.length === 0)).toBe(true);
    expect(groups.every((group) => group.emptyReason !== null)).toBe(true);
  });

  it("keeps loss-making PE out of valuation charts", () => {
    const rows = deriveValuationRows({
      pe_ttm: -28,
      net_income: -2_000_000,
      ps_ttm: 8,
      ev_ebitda: null,
    } as FundamentalSnapshot);
    const pe = rows.find((row) => row.label.includes("P/E"));
    expect(pe).toMatchObject({ value: null, unitNote: "不适用（亏损）" });
  });

  it("withholds probability bands without a passed out-of-sample quality gate", () => {
    const missingGate = resolveScenarioStatus(
      { available: true, spacetime_15d: { available: true, points: [{}] } } as unknown as SymbolPredictionResponse,
      false,
      null,
    );
    expect(missingGate.state).toBe("unavailable");

    const failedGate = resolveScenarioStatus(
      {
        available: true,
        quality_gate: { passed: false, status: "FAILED", label_zh: "未通过", reason_zh: "样本外不足" },
        oos_scorecard: { oos_samples: 40, long_roc_auc: 0.51, long_brier_score: 0.24 },
        spacetime_15d: { available: true, points: [{}] },
      } as unknown as SymbolPredictionResponse,
      false,
      null,
    );
    expect(failedGate).toMatchObject({ state: "unavailable", reason: "样本外不足" });
  });
});
