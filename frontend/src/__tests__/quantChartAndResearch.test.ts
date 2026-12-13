import { describe, expect, it } from "vitest";
import {
  extractBarAvailableAtUtc,
  findNearestBarByTime,
  parseBarTimestampSec,
  prepareChartDataset,
  resolveChartPalette,
  sliceBarsAtReplayCutoff,
} from "@/components/QuantChartEngine";
import type { V2ResearchBar } from "@/lib/apiV2";
import { atrSeries, emaSeries, rsiSeries, smaSeries } from "@/lib/indicators";
import {
  buildObjectiveInvalidationRule,
  clampPaneWidths,
  computePlanMetrics,
  computeReplayTickIntervalMs,
  deriveHistoricalAnchors,
  parsePlanQueryParams,
  parseReplayQueryParam,
  rubberband,
} from "@/pages/ResearchPage";

function makeSyntheticDailyBars(count: number, startDayIso = "2026-01-01"): V2ResearchBar[] {
  const startMs = Date.parse(`${startDayIso}T14:30:00Z`);
  const bars: V2ResearchBar[] = [];
  let price = 100;
  for (let i = 0; i < count; i += 1) {
    const tMs = startMs + i * 86_400_000;
    const dateStr = new Date(tMs).toISOString().slice(0, 10);
    const wave = Math.sin(i * 0.25) * 1.4 + 0.35;
    const open = Number(price.toFixed(4));
    const close = Number(Math.max(10, price + wave).toFixed(4));
    const high = Number((Math.max(open, close) + 1.2).toFixed(4));
    const low = Number((Math.min(open, close) - 1.1).toFixed(4));
    price = close;
    bars.push({
      date: dateStr,
      session_date: dateStr,
      bar_start_utc: `${dateStr}T14:30:00Z`,
      bar_end_utc: `${dateStr}T21:00:00Z`,
      available_at_utc: `${dateStr}T21:00:00Z`,
      open,
      high,
      low,
      close,
      volume: 1_000_000 + i * 25_000,
    });
  }
  return bars;
}

describe("QuantChartEngine — anti-lookahead slicing, LWC v5 dataset & palettes", () => {
  it("enforces strict available_at_utc <= replayCutoffUtc on both 1d and 4h bars", () => {
    const daily = makeSyntheticDailyBars(10, "2026-05-01");
    const cutoff = "2026-05-05T21:00:00Z";
    const slicedDaily = sliceBarsAtReplayCutoff(daily, cutoff);
    expect(slicedDaily.length).toBe(5);
    expect(slicedDaily[slicedDaily.length - 1].date).toBe("2026-05-05");

    // 4h bar that starts BEFORE cutoff but closes/becomes available AFTER cutoff MUST be excluded
    const bars4h: V2ResearchBar[] = [
      {
        date: "2026-05-05 14:30",
        bar_start_utc: "2026-05-05T14:30:00Z",
        bar_end_utc: "2026-05-05T18:30:00Z",
        available_at_utc: "2026-05-05T18:30:00Z",
        open: 100,
        high: 102,
        low: 99,
        close: 101,
        volume: 500_000,
      },
      {
        date: "2026-05-05 18:30",
        bar_start_utc: "2026-05-05T18:30:00Z",
        bar_end_utc: "2026-05-05T22:30:00Z",
        available_at_utc: "2026-05-05T22:30:00Z",
        open: 101,
        high: 105,
        low: 100,
        close: 104,
        volume: 700_000,
      },
    ];
    const sliced4h = sliceBarsAtReplayCutoff(bars4h, cutoff);
    expect(sliced4h.length).toBe(1);
    expect(sliced4h[0].available_at_utc).toBe("2026-05-05T18:30:00Z");
  });

  it("preserves warmup nulls and aligns EMA20/SMA60/RSI14/ATR14 with single-source indicators.ts", () => {
    const palette = resolveChartPalette("light", "us");
    const shortBars = makeSyntheticDailyBars(15);
    const shortDs = prepareChartDataset(shortBars, { tf: "1d", palette });

    expect(shortDs.candles.length).toBe(15);
    expect(shortDs.ema20Line.length).toBe(0);
    expect(shortDs.sma60Line.length).toBe(0);
    expect(shortDs.latestHud?.ema20).toBeNull();
    expect(shortDs.latestHud?.sma60).toBeNull();

    const longBars = makeSyntheticDailyBars(70);
    const longDs = prepareChartDataset(longBars, { tf: "1d", palette });

    const expectedEma = emaSeries(longBars.map((b) => b.close), 20);
    const expectedSma = smaSeries(longBars.map((b) => b.close), 60);
    const expectedRsi = rsiSeries(longBars.map((b) => b.close), 14);
    const expectedAtr = atrSeries(longBars, 14);

    expect(longDs.ema20Line.length).toBe(51);
    expect(longDs.sma60Line.length).toBe(11);
    expect(longDs.latestHud?.ema20).toBeCloseTo(expectedEma[69] as number, 9);
    expect(longDs.latestHud?.sma60).toBeCloseTo(expectedSma[69] as number, 9);
    expect(longDs.latestHud?.rsi14).toBeCloseTo(expectedRsi[69] as number, 9);
    expect(longDs.latestHud?.atr14).toBeCloseTo(expectedAtr[69] as number, 9);
    expect(longDs.vpocPrice).not.toBeNull();
  });

  it("sorts ascending and deduplicates duplicate timestamps for Lightweight Charts v5 safety", () => {
    const palette = resolveChartPalette("dark", "us");
    const base = makeSyntheticDailyBars(4, "2026-06-01");
    const unorderedWithDup = [base[2], base[0], base[3], base[1], { ...base[1], close: 111.5 }];
    const ds = prepareChartDataset(unorderedWithDup, { tf: "1d", palette });

    expect(ds.candles.length).toBe(4);
    for (let i = 1; i < ds.times.length; i += 1) {
      expect(ds.times[i]).toBeGreaterThan(ds.times[i - 1]);
    }
    expect(ds.candles[1].close).toBe(111.5);
  });

  it("switches US vs CN market polarity cleanly in both light and dark themes", () => {
    const lightUs = resolveChartPalette("light", "us");
    const lightCn = resolveChartPalette("light", "cn");
    expect(lightUs.up).toBe(lightCn.down);
    expect(lightUs.down).toBe(lightCn.up);
    expect(lightUs.upVol).toBe(lightCn.downVol);

    const darkUs = resolveChartPalette("dark", "us");
    const darkCn = resolveChartPalette("dark", "cn");
    expect(darkUs.background).toBe("#111318");
    expect(darkUs.up).toBe(darkCn.down);
    expect(darkUs.down).toBe(darkCn.up);
  });

  it("aligns dual-pane crosshair timestamps accurately with findNearestBarByTime", () => {
    const times = [1000, 2000, 3000, 4000];
    expect(findNearestBarByTime(times, 2000)).toBe(2000);
    expect(findNearestBarByTime(times, 2750)).toBe(2000);
    expect(findNearestBarByTime(times, 500)).toBe(1000);
    expect(findNearestBarByTime(times, 9999)).toBe(4000);
    expect(findNearestBarByTime([], 2000)).toBeNull();
  });

  it("extracts canonical timestamps from date-only and ISO bar formats", () => {
    const bar: V2ResearchBar = {
      date: "2026-12-11",
      open: 100,
      high: 105,
      low: 98,
      close: 103,
    };
    expect(extractBarAvailableAtUtc(bar)).toBe("2026-12-11T23:59:59Z");
    expect(parseBarTimestampSec(bar)).toBe(Math.floor(Date.parse("2026-12-11T00:00:00Z") / 1000));
  });
});

describe("ResearchPage — Apple physics splitters, plan R-Multiple, replay params & anchors", () => {
  it("applies symmetric sublinear Apple rubberband damping at soft boundaries", () => {
    expect(rubberband(0, 180, 0.55)).toBe(0);
    const pos = rubberband(90, 180, 0.55);
    const neg = rubberband(-90, 180, 0.55);
    expect(pos).toBeGreaterThan(0);
    expect(pos).toBeLessThan(90);
    expect(neg).toBeCloseTo(-pos, 10);
    expect(rubberband(240, 180, 0.55)).toBeGreaterThan(pos);
    expect(rubberband(240, 180, 0.55)).toBeLessThan(240);
  });

  it("strictly enforces center chart width >= 58% across desktop viewport sizes", () => {
    for (const width of [1536, 1440, 1280, 1024]) {
      const res = clampPaneWidths({
        containerWidth: width,
        watchlistWidth: 300,
        inspectorWidth: 380,
        watchlistCollapsed: false,
        inspectorCollapsed: false,
        minCenterRatio: 0.58,
      });
      expect(res.centerRatio).toBeGreaterThanOrEqual(0.58 - 1e-6);
    }
  });

  it("computes accurate Entry / Stop / Target / R-Multiple sizing and risk bar ratio", () => {
    const m = computePlanMetrics({
      entry: 120,
      stop: 115,
      target: 135,
      riskBudget: 500,
      accountEquity: 100_000,
    });
    expect(m.riskPerShare).toBe(5);
    expect(m.rewardPerShare).toBe(15);
    expect(m.rMultiple).toBeCloseTo(3.0, 6);
    expect(m.shares).toBe(100);
    expect(m.notional).toBe(12_000);
    expect(m.riskPct).toBeCloseTo(0.5, 6);
    expect(m.riskBarPct).toBeCloseTo(25, 4);
  });

  it("emits strictly objective invalidation rules compatible with POST /api/v2/hypotheses", () => {
    const priceRule = buildObjectiveInvalidationRule("PRICE_BELOW", { stop: 118.4, timeframe: "1d" });
    expect(priceRule.type).toBe("PRICE_BELOW");
    expect(priceRule.threshold).toBe(118.4);

    const emaRule = buildObjectiveInvalidationRule("EMA_LOSS", { stop: 118.4, timeframe: "4h" });
    expect(emaRule.type).toBe("EMA_LOSS");
    expect(emaRule.timeframe).toBe("4h");
    expect(JSON.stringify(emaRule)).not.toContain("SCORE_3D");
  });

  it("parses replay query parameters cleanly for 1-click journal/anchor jumps", () => {
    expect(parseReplayQueryParam({ replay_cutoff_utc: "2026-10-15T21:00:00Z" })).toEqual({
      action: "set_cutoff",
      cutoffUtc: "2026-10-15T21:00:00Z",
    });
    expect(parseReplayQueryParam({ replay: "2026-10-15" })).toEqual({
      action: "set_cutoff",
      cutoffUtc: "2026-10-15T23:59:59Z",
    });
    expect(parseReplayQueryParam({ replay: "toggle" })).toEqual({
      action: "toggle",
      cutoffUtc: null,
    });
    expect(parseReplayQueryParam({ replay: "true" })).toEqual({
      action: "enter_default",
      cutoffUtc: null,
    });
    expect(parseReplayQueryParam({})).toEqual({
      action: "none",
      cutoffUtc: null,
    });
  });

  it("computes bar replay playback cadences and parses deep-linked trade plan query params", () => {
    expect(computeReplayTickIntervalMs(1)).toBe(900);
    expect(computeReplayTickIntervalMs(2)).toBe(450);
    expect(computeReplayTickIntervalMs(4)).toBe(225);

    expect(parsePlanQueryParams({ entry: "142.506", stop: "135.2", target: "164.4" })).toEqual({
      entry: 142.51,
      stop: 135.2,
      target: 164.4,
    });
    expect(parsePlanQueryParams({ entry: "142.5", stop: "0", target: "160" })).toBeNull();
    expect(parsePlanQueryParams({})).toBeNull();
  });

  it("derives real causal historical anchors without fabricating dates", () => {
    const bars = makeSyntheticDailyBars(45, "2026-02-01");
    const rsi = rsiSeries(bars.map((b) => b.close), 14);
    const anchors = deriveHistoricalAnchors(bars, rsi, 4);
    expect(anchors.length).toBeGreaterThan(0);
    expect(anchors.length).toBeLessThanOrEqual(4);
    const validDates = new Set(bars.map((b) => b.date));
    for (const anchor of anchors) {
      expect(validDates.has(anchor.dateLabel)).toBe(true);
      expect(anchor.availableAtUtc).toContain(anchor.dateLabel);
    }
  });
});
