import { describe, expect, it } from "vitest";
import { classifyPe, formatPe } from "@/lib/financialSemantics";

describe("QP-018 financial PE semantics", () => {
  it("keeps a positive PE comparable", () => {
    expect(classifyPe(24, 1_000, "equity")).toMatchObject({
      status: "applicable",
      applicable: true,
      comparable: 24,
    });
    expect(formatPe(24, 1_000, "equity")).toBe("24.00 倍");
  });

  it("marks negative earnings as not applicable instead of a negative multiple", () => {
    expect(classifyPe(-18, -500, "equity")).toMatchObject({
      status: "not_applicable_loss",
      applicable: false,
      comparable: null,
      label: "不适用（亏损）",
    });
    expect(formatPe(-18, -500, "equity")).toBe("不适用（亏损）");
  });

  it("marks zero profit and missing values distinctly", () => {
    expect(classifyPe(0, 0, "equity").status).toBe("not_applicable_zero_profit");
    expect(classifyPe(null, null, "equity")).toMatchObject({
      status: "missing",
      label: "数据暂缺",
    });
  });

  it("does not apply corporate PE semantics to ETFs and crypto", () => {
    expect(classifyPe(12, null, "etf").status).toBe("not_applicable_asset");
    expect(classifyPe(12, null, "crypto").status).toBe("not_applicable_asset");
  });
});
