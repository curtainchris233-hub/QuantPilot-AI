import { describe, expect, it } from "vitest";
import {
  SCORE_BAND_LABEL_ZH,
  SCORE_BAND_THRESHOLDS,
  scoreBandOf,
  scoreBandOfRisk,
  scoreBandTone,
  scoreToneOf,
} from "../lib/scoreBands";

describe("score bands — single source of truth", () => {
  it("exposes a single threshold table", () => {
    expect(SCORE_BAND_THRESHOLDS).toEqual({ strong: 75, healthy: 55, neutral: 40 });
    expect(SCORE_BAND_LABEL_ZH).toEqual({
      strong: "强",
      healthy: "较好",
      neutral: "中性",
      weak: "偏弱",
    });
  });

  it("maps boundaries exactly and keeps missing values null", () => {
    expect(scoreBandOf(null)).toBeNull();
    expect(scoreBandOf(undefined)).toBeNull();
    expect(scoreBandOf(Number.NaN)).toBeNull();
    expect(scoreBandOf(Number.POSITIVE_INFINITY)).toBeNull();
    expect(scoreBandOf(39.99)).toBe("weak");
    expect(scoreBandOf(40)).toBe("neutral");
    expect(scoreBandOf(54.99)).toBe("neutral");
    expect(scoreBandOf(55)).toBe("healthy");
    expect(scoreBandOf(74.99)).toBe("healthy");
    expect(scoreBandOf(75)).toBe("strong");
    expect(scoreBandOf(100)).toBe("strong");
  });

  it("inverts risk scores so lower risk is better without a second table", () => {
    expect(scoreBandOfRisk(10)).toBe("strong");
    expect(scoreBandOfRisk(45)).toBe("healthy");
    expect(scoreBandOfRisk(60)).toBe("neutral");
    expect(scoreBandOfRisk(90)).toBe("weak");
    expect(scoreBandOfRisk(null)).toBeNull();
  });

  it("maps every score consistently to its semantic tone", () => {
    const cases: Array<[number | null, "positive" | "accent" | "neutral" | "caution"]> = [
      [100, "positive"],
      [75, "positive"],
      [74, "accent"],
      [55, "accent"],
      [54, "neutral"],
      [40, "neutral"],
      [39, "caution"],
      [0, "caution"],
      [null, "neutral"],
    ];
    for (const [score, tone] of cases) {
      expect(scoreToneOf(score)).toBe(tone);
      expect(scoreBandTone(scoreBandOf(score))).toBe(tone);
    }
  });
});
