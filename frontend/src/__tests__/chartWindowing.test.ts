import { describe, expect, it } from "vitest";
import {
  ACTIVE_VIEWPORT_BARS,
  MAX_HISTORY_BARS,
  PAN_EXPAND_CHUNK_BARS,
  classifyBarSeriesDiff,
  computeNextExpandedWindowSize,
  sliceActiveChartWindow,
} from "../lib/chartWindow";

type MockBar = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

function generateBars(count: number): MockBar[] {
  const start = Date.UTC(2020, 0, 1);
  const bars: MockBar[] = [];
  for (let i = 0; i < count; i++) {
    const base = 100 + Math.sin(i / 25) * 15 + i * 0.01;
    bars.push({
      date: new Date(start + i * 3600_000).toISOString(),
      open: Number(base.toFixed(2)),
      high: Number((base + 2.5 + (i === count - 10 ? 45 : 0)).toFixed(2)),
      low: Number((base - 2.5 - (i === count - 5 ? 30 : 0)).toFixed(2)),
      close: Number((base + 0.75).toFixed(2)),
      volume: 1000 + i,
    });
  }
  return bars;
}

describe("Windowed 2,000-bar / 10,000-bar pan & incremental bar diff engine (F15)", () => {
  it("keeps the active viewport capped at 2,000 bars while preserving exact OHLCV extremes", () => {
    const allBars = generateBars(12000);
    const sliced = sliceActiveChartWindow(allBars);

    expect(ACTIVE_VIEWPORT_BARS).toBe(2000);
    expect(MAX_HISTORY_BARS).toBe(10000);
    expect(sliced.visibleBars).toHaveLength(2000);
    expect(sliced.windowStartIndex).toBe(10000);
    expect(sliced.windowEndIndex).toBe(12000);
    expect(sliced.hasOlderHistory).toBe(true);

    // Verify no downsampling occurred: the spike high and crash low inside the active window are exact
    const expectedTail = allBars.slice(-2000);
    const expectedMaxHigh = Math.max(...expectedTail.map((b) => b.high));
    const expectedMinLow = Math.min(...expectedTail.map((b) => b.low));
    const actualMaxHigh = Math.max(...sliced.visibleBars.map((b) => b.high));
    const actualMinLow = Math.min(...sliced.visibleBars.map((b) => b.low));

    expect(actualMaxHigh).toBe(expectedMaxHigh);
    expect(actualMinLow).toBe(expectedMinLow);
  });

  it("expands historical pan window incrementally and caps cleanly at 10,000 bars", () => {
    let windowSize = ACTIVE_VIEWPORT_BARS;
    const totalAvailable = 14000;

    for (let step = 0; step < 12; step++) {
      windowSize = computeNextExpandedWindowSize(windowSize, totalAvailable, PAN_EXPAND_CHUNK_BARS);
    }

    expect(windowSize).toBe(10000);
    const expandedSlice = sliceActiveChartWindow(generateBars(totalAvailable), windowSize);
    expect(expandedSlice.visibleBars).toHaveLength(10000);
    expect(expandedSlice.hasOlderHistory).toBe(false);
  });

  it("detects in-place live bar ticks and +1 appended bars for incremental series.update()", () => {
    const base = generateBars(50);

    // Identical series => noop
    expect(classifyBarSeriesDiff(base, [...base], (b) => b.date)).toEqual({ mode: "noop" });

    // Mutate only the latest candle close/high => update_tail
    const updatedTail = base.map((b, idx) =>
      idx === base.length - 1 ? { ...b, close: b.close + 3.25, high: b.high + 3.25 } : b,
    );
    expect(classifyBarSeriesDiff(base, updatedTail, (b) => b.date)).toEqual({
      mode: "update_tail",
      tailIndex: 49,
    });

    // Append 1 new bar => update_tail
    const appended = [
      ...base,
      {
        date: "2026-06-01T00:00:00.000Z",
        open: 120,
        high: 125,
        low: 118,
        close: 123,
        volume: 9999,
      },
    ];
    expect(classifyBarSeriesDiff(base, appended, (b) => b.date)).toEqual({
      mode: "update_tail",
      tailIndex: 50,
    });

    // Symbol switch / window expansion (different first bar or >1 length delta) => full reset
    const shifted = generateBars(55);
    expect(classifyBarSeriesDiff(base, shifted, (b) => b.date)).toEqual({ mode: "reset" });
  });
});
