import { describe, expect, it } from "vitest";
import type { FactorAvailabilityItem } from "@/lib/api";
import {
  factorAvailabilityLabel,
  factorAvailabilityTone,
  factorAvailabilityWindow,
  summarizeFactorAvailability,
} from "@/features/strategy/factorAvailability";

const available: FactorAvailabilityItem = {
  factor_id: "ret_20d",
  name_zh: "20日月度动量",
  available: true,
  used_in_result: true,
  reason_zh: "使用真实历史计算",
  data_as_of: "2026-12-04",
  sample_start: "2025-01-02",
  sample_end: "2026-12-04",
  observations: 480,
  coverage_pct: 98.5,
};

const unavailable: FactorAvailabilityItem = {
  factor_id: "pe_ratio",
  name_zh: "披露时点市盈率估值 PE",
  available: false,
  used_in_result: false,
  reason_zh: "未提供带真实披露日的历史序列",
  data_as_of: "2026-12-04",
  sample_start: null,
  sample_end: null,
  observations: 0,
  coverage_pct: null,
};

const sparse: FactorAvailabilityItem = {
  ...available,
  factor_id: "volatility_20d",
  name_zh: "20日波动率",
  used_in_result: false,
  reason_zh: "只有一个截面达到最少 3 只标的",
};

describe("factor availability presentation", () => {
  it("never presents an unavailable factor as used success", () => {
    expect(factorAvailabilityLabel(unavailable)).toBe("不可得");
    expect(factorAvailabilityTone(unavailable)).toBe("negative");
    expect(factorAvailabilityWindow(unavailable)).toBe("无可计算样本窗口 · 数据截至 2026-12-04");
  });

  it("labels a finite but insufficient factor as available without claiming participation", () => {
    expect(factorAvailabilityLabel(sparse)).toBe("可得但样本不足");
    expect(factorAvailabilityTone(sparse)).toBe("caution");
  });

  it("summarizes only available and actually used factors separately", () => {
    const summary = summarizeFactorAvailability([
      available,
      unavailable,
      sparse,
    ]);
    expect(summary).toEqual({
      total: 3,
      available: 2,
      used: 1,
      unavailable: 1,
      insufficient: 1,
      dataAsOf: "2026-12-04",
    });
  });
});
