import { describe, expect, it } from "vitest";
import {
  SCORE_BAND_THRESHOLDS,
  scoreBandOf,
  scoreBandOfRisk,
  scoreBandTone,
  scoreToneOf,
} from "../lib/scoreBands";
import { scoreBand as stockScoreBand } from "../features/stock/stockHelpers";
import { scoreTone as screenerScoreTone } from "../features/screener/screenerHelpers";
import { scoreBadgeTone } from "../features/workbench/workbenchHelpers";
import { dimensionStatusOf } from "../features/research/researchDerive";

describe("score bands — one table, one meaning", () => {
  it("exposes a single threshold table", () => {
    expect(SCORE_BAND_THRESHOLDS).toEqual({ strong: 75, healthy: 55, neutral: 40 });
  });

  it("maps boundaries exactly and keeps missing values missing", () => {
    expect(scoreBandOf(null)).toBeNull();
    expect(scoreBandOf(undefined)).toBeNull();
    expect(scoreBandOf(Number.NaN)).toBeNull();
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
    expect(scoreBandOfRisk(90)).toBe("weak");
    expect(scoreBandOfRisk(null)).toBeNull();
  });

  it("renders the same tone for the same score on every page", () => {
    const cases: Array<[number, "positive" | "accent" | "neutral" | "caution"]> = [
      [100, "positive"],
      [75, "positive"],
      [74, "accent"],
      [55, "accent"],
      [54, "neutral"],
      [40, "neutral"],
      [39, "caution"],
      [0, "caution"],
    ];
    for (const [score, tone] of cases) {
      expect(stockScoreBand(score).tone).toBe(tone);
      expect(scoreBadgeTone(score)).toBe(tone);
      expect(scoreToneOf(score)).toBe(tone);
      expect(screenerScoreTone(score)).toBe(tone);
      expect(scoreBandTone(scoreBandOf(score))).toBe(tone);
    }
  });

  it("keeps the research dimension status aligned with the shared bands", () => {
    expect(dimensionStatusOf(80)).toBe("strong");
    expect(dimensionStatusOf(60)).toBe("mid");
    expect(dimensionStatusOf(45)).toBe("mid");
    expect(dimensionStatusOf(39)).toBe("weak");
    expect(dimensionStatusOf(null)).toBeNull();
  });

  it("does not judge a missing score as either good or bad", () => {
    expect(stockScoreBand(null).tone).toBe("neutral");
    expect(scoreBadgeTone(null)).toBe("neutral");
    expect(scoreToneOf(null)).toBe("neutral");
    expect(screenerScoreTone(null)).toBe("neutral");
  });
});
