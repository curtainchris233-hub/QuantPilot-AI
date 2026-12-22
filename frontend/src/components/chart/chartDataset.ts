import type { CandlestickData, HistogramData, LineData, Time, UTCTimestamp } from "lightweight-charts";
import type { V2ResearchBar, V2ResearchIndicators } from "@/lib/apiV2";
import { atrSeries, emaSeries, rsiSeries, smaSeries } from "@/lib/indicators";
import { isBarVisibleAtCutoff } from "@/lib/ReplayBarrierContext";
import type { ChartHudSnapshot, ChartPalette, PreparedChartDataset } from "./chartTypes";

/**
 * Canonical causal availability timestamp for anti-lookahead replay checks.
 */
export function extractBarAvailableAtUtc(bar: V2ResearchBar): string | null {
  if (typeof bar.available_at_utc === "string" && bar.available_at_utc.trim()) {
    return bar.available_at_utc.trim();
  }
  if (typeof bar.bar_end_utc === "string" && bar.bar_end_utc.trim()) {
    return bar.bar_end_utc.trim();
  }
  if (typeof bar.timestamp === "string" && bar.timestamp.trim()) {
    return bar.timestamp.trim();
  }
  const rawDate =
    typeof bar.session_date === "string" && bar.session_date.trim()
      ? bar.session_date.trim()
      : typeof bar.date === "string" && bar.date.trim()
        ? bar.date.trim()
        : "";
  if (!rawDate) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(rawDate)) {
    return `${rawDate}T23:59:59Z`;
  }
  if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$/.test(rawDate)) {
    const normalized = rawDate.replace(" ", "T");
    return normalized.length === 16 ? `${normalized}:00Z` : `${normalized}Z`;
  }
  return rawDate;
}

/**
 * Parse a bar's horizontal-axis UTC epoch timestamp (seconds) for Lightweight Charts v5.
 */
export function parseBarTimestampSec(bar: V2ResearchBar): number | null {
  const candidates = [
    bar.bar_start_utc,
    bar.timestamp,
    bar.date,
    bar.session_date,
    bar.bar_end_utc,
    bar.available_at_utc,
  ];
  for (const raw of candidates) {
    if (typeof raw === "number" && Number.isFinite(raw)) {
      return raw > 1e11 ? Math.floor(raw / 1000) : Math.floor(raw);
    }
    if (typeof raw !== "string") continue;
    const trimmed = raw.trim();
    if (!trimmed) continue;
    if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
      const ms = Date.parse(`${trimmed}T00:00:00Z`);
      if (Number.isFinite(ms)) return Math.floor(ms / 1000);
    }
    const isoCandidate = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(trimmed)
      ? `${trimmed.replace(" ", "T")}${trimmed.endsWith("Z") ? "" : "Z"}`
      : trimmed;
    const ms = Date.parse(isoCandidate);
    if (Number.isFinite(ms)) return Math.floor(ms / 1000);
  }
  return null;
}

/**
 * Strictly filter bars by `available_at_utc <= replayCutoffUtc`.
 */
export function sliceBarsAtReplayCutoff(
  bars: readonly V2ResearchBar[],
  replayCutoffUtc: string | null | undefined,
): V2ResearchBar[] {
  if (!replayCutoffUtc) return bars.slice();
  return bars.filter((bar) => isBarVisibleAtCutoff(extractBarAvailableAtUtc(bar), replayCutoffUtc));
}

export function isFiniteNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Deterministic Bar-Proxy VPOC estimation strictly over the visible closed bars.
 */
function computeCausalBarProxyVpoc(bars: readonly V2ResearchBar[]): number | null {
  const windowBars = bars.slice(-120);
  if (windowBars.length < 10) return null;
  let minP = Infinity;
  let maxP = -Infinity;
  for (const b of windowBars) {
    if (isFiniteNum(b.low) && b.low < minP) minP = b.low;
    if (isFiniteNum(b.high) && b.high > maxP) maxP = b.high;
  }
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || maxP <= minP) return null;

  const bucketCount = 24;
  const step = (maxP - minP) / bucketCount;
  const buckets = new Array<number>(bucketCount).fill(0);

  for (const b of windowBars) {
    const vol = isFiniteNum(b.volume) && b.volume > 0 ? b.volume : 1;
    const typical = (b.high + b.low + b.close) / 3;
    const idx = Math.max(0, Math.min(bucketCount - 1, Math.floor((typical - minP) / step)));
    buckets[idx] += vol;
  }

  let bestIdx = 0;
  for (let i = 1; i < bucketCount; i += 1) {
    if (buckets[i] > buckets[bestIdx]) bestIdx = i;
  }
  return Number((minP + (bestIdx + 0.5) * step).toFixed(4));
}

function formatBarDateLabel(bar: V2ResearchBar, timeSec: number, isIntraday: boolean): string {
  if (typeof bar.date === "string" && bar.date.trim()) {
    return bar.date.trim().slice(0, isIntraday ? 16 : 10);
  }
  const iso = new Date(timeSec * 1000).toISOString();
  return isIntraday ? iso.slice(0, 16).replace("T", " ") : iso.slice(0, 10);
}

/**
 * Pure dataset transformer: enforces anti-lookahead slicing, monotonic ascending unique UTC timestamps,
 * canonical indicator alignment (via `frontend/src/lib/indicators.ts` fallback), and warmup null preservation.
 */
export function prepareChartDataset(
  rawBars: readonly V2ResearchBar[],
  options: {
    readonly tf: string;
    readonly apiIndicators?: V2ResearchIndicators | null;
    readonly replayCutoffUtc?: string | null;
    readonly palette: ChartPalette;
  },
): PreparedChartDataset {
  const sliced = sliceBarsAtReplayCutoff(rawBars, options.replayCutoffUtc);
  const isIntraday = options.tf !== "1d" && options.tf !== "1w" && options.tf !== "1wk";

  // Check if API indicator arrays match rawBars index-for-index
  const apiSeries = options.apiIndicators?.series;
  const canUseApiSeriesDirectly =
    Boolean(apiSeries) &&
    !options.replayCutoffUtc &&
    Array.isArray(apiSeries?.ema20) &&
    apiSeries.ema20.length === rawBars.length &&
    Array.isArray(apiSeries?.sma60) &&
    apiSeries.sma60.length === rawBars.length &&
    Array.isArray(apiSeries?.rsi14) &&
    apiSeries.rsi14.length === rawBars.length &&
    Array.isArray(apiSeries?.atr14) &&
    apiSeries.atr14.length === rawBars.length;

  // Build deduplicated ascending rows
  interface IndexedBar {
    readonly bar: V2ResearchBar;
    readonly timeSec: number;
    readonly origIdx: number;
  }

  const dedupMap = new Map<number, IndexedBar>();
  for (let i = 0; i < sliced.length; i += 1) {
    const bar = sliced[i];
    if (
      !isFiniteNum(bar.open) ||
      !isFiniteNum(bar.high) ||
      !isFiniteNum(bar.low) ||
      !isFiniteNum(bar.close)
    ) {
      continue;
    }
    const timeSec = parseBarTimestampSec(bar);
    if (timeSec === null) continue;
    dedupMap.set(timeSec, { bar, timeSec, origIdx: i });
  }

  const sorted = Array.from(dedupMap.values()).sort((a, b) => a.timeSec - b.timeSec);
  const bars = sorted.map((item) => item.bar);
  const times = sorted.map((item) => item.timeSec);

  // Use API indicators if aligned 1:1; otherwise compute from single-source `@/lib/indicators`
  let ema20Vals: Array<number | null>;
  let sma60Vals: Array<number | null>;
  let rsi14Vals: Array<number | null>;
  let atr14Vals: Array<number | null>;

  const apiAligned =
    canUseApiSeriesDirectly &&
    sorted.length === rawBars.length &&
    sorted.every((item, idx) => item.origIdx === idx);

  if (apiAligned && apiSeries) {
    ema20Vals = apiSeries.ema20;
    sma60Vals = apiSeries.sma60;
    rsi14Vals = apiSeries.rsi14;
    atr14Vals = apiSeries.atr14;
  } else {
    const closes = bars.map((b) => b.close);
    ema20Vals = emaSeries(closes, 20);
    sma60Vals = smaSeries(closes, 60);
    rsi14Vals = rsiSeries(closes, 14);
    atr14Vals = atrSeries(bars, 14);
  }

  const candles: CandlestickData<UTCTimestamp>[] = [];
  const volumes: HistogramData<UTCTimestamp>[] = [];
  const ema20Line: LineData<UTCTimestamp>[] = [];
  const sma60Line: LineData<UTCTimestamp>[] = [];
  const hudByTime = new Map<number, ChartHudSnapshot>();

  for (let i = 0; i < sorted.length; i += 1) {
    const { bar, timeSec } = sorted[i];
    const t = timeSec as UTCTimestamp;
    const isUp = bar.close >= bar.open;
    const vol = isFiniteNum(bar.volume) ? Math.max(0, bar.volume) : 0;

    candles.push({
      time: t,
      open: bar.open,
      high: bar.high,
      low: bar.low,
      close: bar.close,
    });

    volumes.push({
      time: t,
      value: vol,
      color: isUp ? options.palette.upVol : options.palette.downVol,
    });

    const emaV = ema20Vals[i] ?? null;
    if (isFiniteNum(emaV)) {
      ema20Line.push({ time: t, value: emaV });
    }

    const smaV = sma60Vals[i] ?? null;
    if (isFiniteNum(smaV)) {
      sma60Line.push({ time: t, value: smaV });
    }

    const prevClose = i > 0 ? sorted[i - 1].bar.close : null;
    const changePct =
      prevClose !== null && prevClose > 0
        ? ((bar.close - prevClose) / prevClose) * 100
        : null;

    hudByTime.set(timeSec, {
      timeSec,
      dateLabel: formatBarDateLabel(bar, timeSec, isIntraday),
      open: bar.open,
      high: bar.high,
      low: bar.low,
      close: bar.close,
      changePct,
      volume: vol,
      ema20: isFiniteNum(emaV) ? emaV : null,
      sma60: isFiniteNum(smaV) ? smaV : null,
      rsi14: isFiniteNum(rsi14Vals[i]) ? (rsi14Vals[i] as number) : null,
      atr14: isFiniteNum(atr14Vals[i]) ? (atr14Vals[i] as number) : null,
      availableAtUtc: extractBarAvailableAtUtc(bar),
    });
  }

  const lastCandle = candles.length > 0 ? candles[candles.length - 1] : null;
  const baseLatestHud = lastCandle ? (hudByTime.get(Number(lastCandle.time)) ?? null) : null;
  // Reconcile HUD OHLC strictly with the exact final candle passed into LWC v5
  const latestHud =
    lastCandle && baseLatestHud
      ? {
          ...baseLatestHud,
          open: lastCandle.open,
          high: lastCandle.high,
          low: lastCandle.low,
          close: lastCandle.close,
        }
      : baseLatestHud;
  const vpocPrice = computeCausalBarProxyVpoc(bars);

  return {
    bars,
    times,
    candles,
    volumes,
    ema20Line,
    sma60Line,
    hudByTime,
    latestHud,
    vpocPrice,
    firstTime: times.length > 0 ? times[0] : null,
    lastTime: times.length > 0 ? times[times.length - 1] : null,
  };
}

/**
 * Binary search finding the nearest timestamp <= targetTime (or closest boundary)
 * for accurate `1d` <-> `4h` crosshair & time-range sync.
 */
export function findNearestBarByTime(
  sortedTimes: readonly number[],
  targetTime: number,
): number | null {
  const n = sortedTimes.length;
  if (n === 0 || !Number.isFinite(targetTime)) return null;
  if (targetTime <= sortedTimes[0]) return sortedTimes[0];
  if (targetTime >= sortedTimes[n - 1]) return sortedTimes[n - 1];

  let lo = 0;
  let hi = n - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const val = sortedTimes[mid];
    if (val === targetTime) return val;
    if (val < targetTime) lo = mid + 1;
    else hi = mid - 1;
  }
  return sortedTimes[Math.max(0, hi)];
}

export function toNumericTime(time: Time | undefined): number | null {
  if (typeof time === "number" && Number.isFinite(time)) return time;
  if (typeof time === "string") {
    const ms = Date.parse(time.length === 10 ? `${time}T00:00:00Z` : time);
    return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
  }
  if (time && typeof time === "object" && "year" in time) {
    return Math.floor(Date.UTC(time.year, time.month - 1, time.day) / 1000);
  }
  return null;
}
