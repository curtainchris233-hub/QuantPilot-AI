import { describe, expect, it } from "vitest";
import {
  formatQuantHorizonWinRate,
  quantHorizonProfitFactor,
  quantHorizonSampleCount,
  quantHorizonWinRatePct,
} from "@/features/workbench/quantAnalysisMetrics";

describe("quant analysis horizon samples", () => {
  const signal = {
    // Kept only to prove the UI never substitutes the total event count for a
    // longer-horizon settled count.
    historical_samples: 40,
    sample_count_5d: 12,
    sample_count_10d: 9,
    sample_count_20d: 10,
    win_rate_5d_pct: 66.7,
    win_rate_10d_pct: 88.9,
    win_rate_20d_pct: 60,
    profit_factor_5d: 1.8,
    profit_factor_10d: 4.5,
    profit_factor_20d: 1.4,
  };

  it("publishes each horizon only from its own settled sample count", () => {
    expect(quantHorizonSampleCount(signal, 5)).toBe(12);
    expect(quantHorizonSampleCount(signal, 10)).toBe(9);
    expect(quantHorizonSampleCount(signal, 20)).toBe(10);

    expect(formatQuantHorizonWinRate(signal, 5)).toBe("66.7%");
    expect(quantHorizonWinRatePct(signal, 10)).toBeNull();
    expect(formatQuantHorizonWinRate(signal, 10)).toBeNull();
    expect(formatQuantHorizonWinRate(signal, 20)).toBe("60.0%");
  });

  it("hides profit factors below ten samples and treats missing counts as zero", () => {
    expect(quantHorizonProfitFactor(signal, 5)).toBe(1.8);
    expect(quantHorizonProfitFactor(signal, 10)).toBeNull();
    expect(quantHorizonProfitFactor(signal, 20)).toBe(1.4);

    const legacyResponse = {
      win_rate_10d_pct: 95,
      profit_factor_10d: 9.9,
    };
    expect(quantHorizonSampleCount(legacyResponse, 10)).toBe(0);
    expect(formatQuantHorizonWinRate(legacyResponse, 10)).toBeNull();
    expect(quantHorizonProfitFactor(legacyResponse, 10)).toBeNull();
  });
});
