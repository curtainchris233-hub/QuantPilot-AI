import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  type CandlestickData,
  type HistogramData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineData,
  type LogicalRange,
  type MouseEventParams,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { V2ResearchBar, V2ResearchIndicators } from "@/lib/apiV2";
import { atrSeries, emaSeries, rsiSeries, smaSeries } from "@/lib/indicators";
import { isBarVisibleAtCutoff } from "@/lib/ReplayBarrierContext";
import type { MarketColorConvention, ThemeMode } from "@/lib/workbenchContext";

export interface ChartPriceLevels {
  readonly entry?: number | null;
  readonly stop?: number | null;
  readonly target?: number | null;
  readonly vpoc?: number | null;
}

export type PlanPickRole = "entry" | "stop" | "target";
export type ChartDrawMode = "none" | "hline" | "trendline";

export const CHART_DRAWINGS_STORAGE_KEY = "qp_chart_drawings_v2";

export interface ChartHorizontalDrawing {
  readonly id: string;
  readonly kind: "hline";
  readonly price: number;
  readonly createdAtUtc: string;
}

export interface ChartTrendlineDrawing {
  readonly id: string;
  readonly kind: "trendline";
  readonly p1: { readonly timeSec: number; readonly price: number };
  readonly p2: { readonly timeSec: number; readonly price: number };
  readonly createdAtUtc: string;
}

export type ChartDrawingItem = ChartHorizontalDrawing | ChartTrendlineDrawing;

export interface VolumeProfileBucket {
  readonly index: number;
  readonly priceLow: number;
  readonly priceHigh: number;
  readonly priceMid: number;
  readonly volume: number;
  readonly ratio: number;
  readonly inValueArea: boolean;
  readonly isPoc: boolean;
}

export interface BarVolumeProfileResult {
  readonly approximationTag: "BAR_APPROXIMATION";
  readonly minLow: number | null;
  readonly maxHigh: number | null;
  readonly totalVolume: number;
  readonly pocPrice: number | null;
  readonly pocBucketIndex: number | null;
  readonly vah: number | null;
  readonly val: number | null;
  readonly buckets: readonly VolumeProfileBucket[];
}

export interface ChartHudSnapshot {
  readonly timeSec: number;
  readonly dateLabel: string;
  readonly open: number;
  readonly high: number;
  readonly low: number;
  readonly close: number;
  readonly changePct: number | null;
  readonly volume: number;
  readonly ema20: number | null;
  readonly sma60: number | null;
  readonly rsi14: number | null;
  readonly atr14: number | null;
  readonly availableAtUtc: string | null;
}

export interface ChartPalette {
  readonly background: string;
  readonly text: string;
  readonly grid: string;
  readonly border: string;
  readonly crosshair: string;
  readonly crosshairLabelBg: string;
  readonly up: string;
  readonly down: string;
  readonly upVol: string;
  readonly downVol: string;
  readonly ema20: string;
  readonly sma60: string;
  readonly avwap: string;
  readonly vpoc: string;
  readonly vpBar: string;
  readonly vpValueArea: string;
  readonly vpPoc: string;
  readonly drawingLine: string;
  readonly entry: string;
  readonly stop: string;
  readonly target: string;
}

export interface PreparedChartDataset {
  readonly bars: V2ResearchBar[];
  readonly times: number[];
  readonly candles: CandlestickData<UTCTimestamp>[];
  readonly volumes: HistogramData<UTCTimestamp>[];
  readonly ema20Line: LineData<UTCTimestamp>[];
  readonly sma60Line: LineData<UTCTimestamp>[];
  readonly hudByTime: Map<number, ChartHudSnapshot>;
  readonly latestHud: ChartHudSnapshot | null;
  readonly vpocPrice: number | null;
  readonly firstTime: number | null;
  readonly lastTime: number | null;
}

export interface QuantChartEngineProps {
  readonly symbol: string;
  readonly currencySymbol: string;
  readonly primaryTf: string;
  readonly primaryBars: readonly V2ResearchBar[];
  readonly primaryIndicators?: V2ResearchIndicators | null;
  readonly splitMode: boolean;
  readonly secondaryTf?: string;
  readonly secondaryBars?: readonly V2ResearchBar[];
  readonly secondaryIndicators?: V2ResearchIndicators | null;
  readonly theme: ThemeMode;
  readonly marketColors: MarketColorConvention;
  readonly replayCutoffUtc?: string | null;
  readonly priceLevels?: ChartPriceLevels;
  readonly isLoading?: boolean;
  readonly unavailableReason?: string | null;
  readonly onCrosshairTimeChange?: (tsUtc: string | null) => void;
  readonly externalCrosshairTsUtc?: string | null;
  readonly onRequestBackfill?: (tf: string) => void;
  readonly activePlanPickRole?: PlanPickRole | null;
  readonly onPickPlanLevel?: (role: PlanPickRole, price: number) => void;
}

/**
 * Pure theme + US/CN polarity color palette matching globals.css Apple tokens.
 */
export function resolveChartPalette(
  theme: ThemeMode,
  marketColors: MarketColorConvention,
): ChartPalette {
  const isDark = theme === "dark";
  const pos = isDark ? "#22C55E" : "#15803D";
  const neg = isDark ? "#FB7185" : "#DC2626";
  const posVol = isDark ? "rgba(34, 197, 94, 0.24)" : "rgba(21, 128, 61, 0.22)";
  const negVol = isDark ? "rgba(251, 113, 133, 0.25)" : "rgba(220, 38, 38, 0.22)";

  const up = marketColors === "cn" ? neg : pos;
  const down = marketColors === "cn" ? pos : neg;
  const upVol = marketColors === "cn" ? negVol : posVol;
  const downVol = marketColors === "cn" ? posVol : negVol;

  return {
    background: isDark ? "#111318" : "#FFFFFF",
    text: isDark ? "#7C879B" : "#71717A",
    grid: isDark ? "rgba(255, 255, 255, 0.048)" : "rgba(0, 0, 0, 0.038)",
    border: isDark ? "rgba(255, 255, 255, 0.09)" : "rgba(0, 0, 0, 0.075)",
    crosshair: isDark ? "rgba(244, 246, 250, 0.34)" : "rgba(17, 19, 24, 0.28)",
    crosshairLabelBg: isDark ? "#1C2331" : "#1F2430",
    up,
    down,
    upVol,
    downVol,
    ema20: isDark ? "#38BDF8" : "#0071E3",
    sma60: isDark ? "#C084FC" : "#9333EA",
    avwap: isDark ? "#F59E0B" : "#B45309",
    vpoc: isDark ? "#F59E0B" : "#B45309",
    vpBar: isDark ? "rgba(148, 163, 184, 0.14)" : "rgba(113, 113, 122, 0.12)",
    vpValueArea: isDark ? "rgba(56, 189, 248, 0.22)" : "rgba(0, 113, 227, 0.17)",
    vpPoc: isDark ? "rgba(245, 158, 11, 0.42)" : "rgba(180, 83, 9, 0.36)",
    drawingLine: isDark ? "#A5B4FC" : "#4338CA",
    entry: isDark ? "#0A84FF" : "#0071E3",
    stop: neg,
    target: pos,
  };
}

function resolveRuntimeChartBg(theme: ThemeMode, fallback: string): string {
  if (typeof window === "undefined" || typeof document === "undefined") return fallback;
  const cssBg = window.getComputedStyle(document.documentElement).getPropertyValue("--chart-bg").trim();
  if (cssBg) return cssBg;
  return theme === "dark" ? "#0B0F17" : fallback;
}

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

function isFiniteNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Pure strictly-causal Anchored VWAP series:
 * Computes `sum(typicalPrice * volume) / sum(volume)` from `anchorIndex` forward
 * where `typicalPrice = (high + low + close) / 3`.
 * Returns `null` before `anchorIndex` and skips non-finite / zero-volume bars safely.
 * Appending future bars NEVER alters earlier output values.
 */
export function computeAnchoredVwapSeries(
  bars: readonly V2ResearchBar[],
  anchorIndex: number,
): Array<number | null> {
  const n = bars.length;
  if (n === 0) return [];
  const out = new Array<number | null>(n).fill(null);
  if (!Number.isFinite(anchorIndex)) return out;
  const start = Math.max(0, Math.floor(anchorIndex));
  if (start >= n) return out;

  let cumPriceVol = 0;
  let cumVol = 0;
  for (let i = start; i < n; i += 1) {
    const b = bars[i];
    if (b && isFiniteNum(b.high) && isFiniteNum(b.low) && isFiniteNum(b.close)) {
      const vol = isFiniteNum(b.volume) && b.volume > 0 ? b.volume : 0;
      if (vol > 0) {
        const typicalPrice = (b.high + b.low + b.close) / 3;
        if (Number.isFinite(typicalPrice)) {
          cumPriceVol += typicalPrice * vol;
          cumVol += vol;
        }
      }
    }
    out[i] = cumVol > 0 ? cumPriceVol / cumVol : null;
  }
  return out;
}

/**
 * Pure causal OHLCV Bar-Approximation Volume Profile across `[minLow, maxHigh]`.
 * Explicitly tagged `approximationTag: "BAR_APPROXIMATION"` (never claims tick/L2 orderflow).
 * Computes normalized bucket ratios, POC price, and 70% Value Area (`VAH` / `VAL`).
 */
export function computeBarVolumeProfile(
  bars: readonly V2ResearchBar[],
  bucketCount = 24,
): BarVolumeProfileResult {
  const count = Math.max(
    1,
    Math.min(200, Math.floor(Number.isFinite(bucketCount) ? bucketCount : 24)),
  );
  const empty: BarVolumeProfileResult = {
    approximationTag: "BAR_APPROXIMATION",
    minLow: null,
    maxHigh: null,
    totalVolume: 0,
    pocPrice: null,
    pocBucketIndex: null,
    vah: null,
    val: null,
    buckets: [],
  };

  const validBars: V2ResearchBar[] = [];
  let minLow = Infinity;
  let maxHigh = -Infinity;

  for (const b of bars) {
    if (!b || !isFiniteNum(b.high) || !isFiniteNum(b.low) || !isFiniteNum(b.close)) continue;
    const lo = Math.min(b.low, b.high);
    const hi = Math.max(b.low, b.high);
    if (lo < minLow) minLow = lo;
    if (hi > maxHigh) maxHigh = hi;
    validBars.push(b);
  }

  if (validBars.length === 0 || !Number.isFinite(minLow) || !Number.isFinite(maxHigh)) {
    return empty;
  }

  // Degenerate flat price range (all valid bars share the exact same price)
  if (maxHigh <= minLow) {
    let flatVol = 0;
    for (const b of validBars) {
      if (isFiniteNum(b.volume) && b.volume > 0) flatVol += b.volume;
    }
    if (flatVol <= 0) {
      return { ...empty, minLow, maxHigh };
    }
    const price = Number(minLow.toFixed(4));
    return {
      approximationTag: "BAR_APPROXIMATION",
      minLow,
      maxHigh,
      totalVolume: flatVol,
      pocPrice: price,
      pocBucketIndex: 0,
      vah: price,
      val: price,
      buckets: [
        {
          index: 0,
          priceLow: minLow,
          priceHigh: maxHigh,
          priceMid: price,
          volume: flatVol,
          ratio: 1,
          inValueArea: true,
          isPoc: true,
        },
      ],
    };
  }

  const step = (maxHigh - minLow) / count;
  const rawVolumes = new Array<number>(count).fill(0);

  for (const b of validBars) {
    const vol = isFiniteNum(b.volume) && b.volume > 0 ? b.volume : 0;
    if (vol <= 0) continue;
    const lo = Math.min(b.low, b.high);
    const hi = Math.max(b.low, b.high);

    if (hi > lo) {
      const startBin = Math.max(0, Math.min(count - 1, Math.floor((lo - minLow) / step)));
      const endBin = Math.max(0, Math.min(count - 1, Math.floor((hi - minLow) / step)));
      const span = hi - lo;
      for (let idx = startBin; idx <= endBin; idx += 1) {
        const bLow = minLow + idx * step;
        const bHigh = idx === count - 1 ? maxHigh : minLow + (idx + 1) * step;
        const overlap = Math.max(0, Math.min(hi, bHigh) - Math.max(lo, bLow));
        if (overlap > 0) {
          rawVolumes[idx] += vol * (overlap / span);
        }
      }
    } else {
      const idx = Math.max(0, Math.min(count - 1, Math.floor((b.close - minLow) / step)));
      rawVolumes[idx] += vol;
    }
  }

  let totalVolume = 0;
  let pocIdx = 0;
  let maxBucketVol = 0;
  for (let i = 0; i < count; i += 1) {
    totalVolume += rawVolumes[i];
    if (rawVolumes[i] > maxBucketVol) {
      maxBucketVol = rawVolumes[i];
      pocIdx = i;
    }
  }

  if (totalVolume <= 0 || maxBucketVol <= 0) {
    return { ...empty, minLow, maxHigh };
  }

  // Standard 70% Value Area expansion outward from POC
  const targetVol = totalVolume * 0.7;
  let vaLowIdx = pocIdx;
  let vaHighIdx = pocIdx;
  let accVol = rawVolumes[pocIdx];

  while (accVol < targetVol && (vaLowIdx > 0 || vaHighIdx < count - 1)) {
    const lowerCandidate = vaLowIdx > 0 ? rawVolumes[vaLowIdx - 1] : -1;
    const upperCandidate = vaHighIdx < count - 1 ? rawVolumes[vaHighIdx + 1] : -1;
    if (upperCandidate >= lowerCandidate && vaHighIdx < count - 1) {
      vaHighIdx += 1;
      accVol += rawVolumes[vaHighIdx];
    } else if (vaLowIdx > 0) {
      vaLowIdx -= 1;
      accVol += rawVolumes[vaLowIdx];
    } else {
      break;
    }
  }

  const pocPrice = Number((minLow + (pocIdx + 0.5) * step).toFixed(4));
  const val = Number((minLow + vaLowIdx * step).toFixed(4));
  const vah = Number((vaHighIdx === count - 1 ? maxHigh : minLow + (vaHighIdx + 1) * step).toFixed(4));

  const buckets: VolumeProfileBucket[] = rawVolumes.map((vol, index) => {
    const priceLow = minLow + index * step;
    const priceHigh = index === count - 1 ? maxHigh : minLow + (index + 1) * step;
    return {
      index,
      priceLow,
      priceHigh,
      priceMid: (priceLow + priceHigh) / 2,
      volume: vol,
      ratio: maxBucketVol > 0 ? vol / maxBucketVol : 0,
      inValueArea: index >= vaLowIdx && index <= vaHighIdx,
      isPoc: index === pocIdx,
    };
  });

  return {
    approximationTag: "BAR_APPROXIMATION",
    minLow,
    maxHigh,
    totalVolume,
    pocPrice,
    pocBucketIndex: pocIdx,
    vah,
    val,
    buckets,
  };
}

export function loadSymbolDrawings(symbol: string): ChartDrawingItem[] {
  if (typeof window === "undefined" || !window.localStorage) return [];
  const key = symbol.trim().toUpperCase();
  if (!key) return [];
  try {
    const raw = window.localStorage.getItem(CHART_DRAWINGS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const list = parsed?.[key];
    if (!Array.isArray(list)) return [];
    return list.filter((item): item is ChartDrawingItem => {
      if (!item || typeof item !== "object") return false;
      const obj = item as Record<string, unknown>;
      if (obj.kind === "hline") {
        return typeof obj.id === "string" && isFiniteNum(obj.price) && obj.price > 0;
      }
      if (obj.kind === "trendline") {
        const p1 = obj.p1 as Record<string, unknown> | undefined;
        const p2 = obj.p2 as Record<string, unknown> | undefined;
        return (
          typeof obj.id === "string" &&
          Boolean(p1) &&
          Boolean(p2) &&
          isFiniteNum(p1?.timeSec) &&
          isFiniteNum(p1?.price) &&
          isFiniteNum(p2?.timeSec) &&
          isFiniteNum(p2?.price) &&
          p1.timeSec !== p2.timeSec
        );
      }
      return false;
    });
  } catch {
    return [];
  }
}

export function saveSymbolDrawings(symbol: string, drawings: readonly ChartDrawingItem[]): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  const key = symbol.trim().toUpperCase();
  if (!key) return;
  try {
    const raw = window.localStorage.getItem(CHART_DRAWINGS_STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, ChartDrawingItem[]>) : {};
    const store = parsed && typeof parsed === "object" ? parsed : {};
    if (drawings.length === 0) {
      delete store[key];
    } else {
      store[key] = drawings.slice(-40);
    }
    window.localStorage.setItem(CHART_DRAWINGS_STORAGE_KEY, JSON.stringify(store));
  } catch {
    // Ignore storage quota errors
  }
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

function toNumericTime(time: Time | undefined): number | null {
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

function fmtHudPrice(val: number | null | undefined, cur: string): string {
  if (!isFiniteNum(val)) return "—";
  if (Math.abs(val) >= 1000) {
    return `${cur}${val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  return `${cur}${val.toFixed(2)}`;
}

function fmtHudVolume(vol: number | null | undefined): string {
  if (!isFiniteNum(vol)) return "—";
  if (vol >= 1e9) return `${(vol / 1e9).toFixed(2)}B`;
  if (vol >= 1e6) return `${(vol / 1e6).toFixed(2)}M`;
  if (vol >= 1e3) return `${(vol / 1e3).toFixed(1)}K`;
  return String(Math.round(vol));
}

interface ChartPaneHandles {
  chart: IChartApi;
  candles: ISeriesApi<"Candlestick">;
  volume: ISeriesApi<"Histogram">;
  ema20: ISeriesApi<"Line">;
  sma60: ISeriesApi<"Line">;
  avwap: ISeriesApi<"Line">;
  priceLines: IPriceLine[];
  drawingPriceLines: IPriceLine[];
  trendlineSeries: ISeriesApi<"Line">[];
}

function buildChartOptions(palette: ChartPalette, isIntraday: boolean, width: number, height: number) {
  return {
    width: Math.max(10, Math.floor(width)),
    height: Math.max(10, Math.floor(height)),
    layout: {
      background: { type: ColorType.Solid, color: palette.background },
      textColor: palette.text,
      fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif',
      fontSize: 11,
      attributionLogo: false,
    },
    grid: {
      vertLines: { color: palette.grid },
      horzLines: { color: palette.grid },
    },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: {
        color: palette.crosshair,
        width: 1 as const,
        style: LineStyle.Dashed,
        labelBackgroundColor: palette.crosshairLabelBg,
      },
      horzLine: {
        color: palette.crosshair,
        width: 1 as const,
        style: LineStyle.Dashed,
        labelBackgroundColor: palette.crosshairLabelBg,
      },
    },
    rightPriceScale: {
      borderColor: palette.border,
      borderVisible: false,
      scaleMargins: { top: 0.12, bottom: 0.22 },
    },
    timeScale: {
      borderColor: palette.border,
      borderVisible: false,
      timeVisible: isIntraday,
      secondsVisible: false,
      rightOffset: 6,
      minBarSpacing: 2.5,
    },
    handleScroll: {
      mouseWheel: true,
      pressedMouseMove: true,
      horzTouchDrag: true,
      vertTouchDrag: false,
    },
    handleScale: {
      axisPressedMouseMove: true,
      mouseWheel: true,
      pinch: true,
    },
  };
}

function mountChartPane(
  container: HTMLElement,
  palette: ChartPalette,
  isIntraday: boolean,
): ChartPaneHandles {
  const rect = container.getBoundingClientRect();
  const chart = createChart(
    container,
    buildChartOptions(palette, isIntraday, rect.width || 640, rect.height || 340),
  );

  const candles = chart.addSeries(CandlestickSeries, {
    upColor: palette.up,
    downColor: palette.down,
    borderUpColor: palette.up,
    borderDownColor: palette.down,
    wickUpColor: palette.up,
    wickDownColor: palette.down,
    priceLineVisible: true,
    lastValueVisible: true,
  });

  const volume = chart.addSeries(HistogramSeries, {
    priceFormat: { type: "volume" },
    priceScaleId: "volume",
    priceLineVisible: false,
    lastValueVisible: false,
  });

  chart.priceScale("right").applyOptions({
    scaleMargins: { top: 0.12, bottom: 0.22 },
    borderVisible: false,
  });

  chart.priceScale("volume").applyOptions({
    scaleMargins: { top: 0.84, bottom: 0 },
    borderVisible: false,
  });

  const ema20 = chart.addSeries(LineSeries, {
    color: palette.ema20,
    lineWidth: 2,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: true,
    crosshairMarkerRadius: 3,
  });

  const sma60 = chart.addSeries(LineSeries, {
    color: palette.sma60,
    lineWidth: 1,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: true,
    crosshairMarkerRadius: 3,
  });

  const avwap = chart.addSeries(LineSeries, {
    color: palette.avwap,
    lineWidth: 1,
    lineStyle: LineStyle.Solid,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: true,
    crosshairMarkerRadius: 3,
    visible: false,
  });

  return {
    chart,
    candles,
    volume,
    ema20,
    sma60,
    avwap,
    priceLines: [],
    drawingPriceLines: [],
    trendlineSeries: [],
  };
}

function applyPaletteToPane(
  pane: ChartPaneHandles,
  palette: ChartPalette,
  isIntraday: boolean,
  dataset: PreparedChartDataset,
): void {
  pane.chart.applyOptions({
    layout: {
      background: { type: ColorType.Solid, color: palette.background },
      textColor: palette.text,
    },
    grid: {
      vertLines: { color: palette.grid },
      horzLines: { color: palette.grid },
    },
    crosshair: {
      vertLine: {
        color: palette.crosshair,
        labelBackgroundColor: palette.crosshairLabelBg,
      },
      horzLine: {
        color: palette.crosshair,
        labelBackgroundColor: palette.crosshairLabelBg,
      },
    },
    rightPriceScale: {
      borderColor: palette.border,
      scaleMargins: { top: 0.12, bottom: 0.22 },
    },
    timeScale: {
      borderColor: palette.border,
      timeVisible: isIntraday,
      secondsVisible: false,
    },
  });

  pane.chart.priceScale("volume").applyOptions({
    scaleMargins: { top: 0.84, bottom: 0 },
    borderVisible: false,
  });

  pane.candles.applyOptions({
    upColor: palette.up,
    downColor: palette.down,
    borderUpColor: palette.up,
    borderDownColor: palette.down,
    wickUpColor: palette.up,
    wickDownColor: palette.down,
  });

  pane.ema20.applyOptions({ color: palette.ema20 });
  pane.sma60.applyOptions({ color: palette.sma60 });
  pane.avwap.applyOptions({ color: palette.avwap });
  for (const trend of pane.trendlineSeries) {
    trend.applyOptions({ color: palette.drawingLine });
  }

  // Update volume bar polarity colors in place without rebuilding the chart
  if (dataset.volumes.length > 0) {
    pane.volume.setData(dataset.volumes);
  }
}

function syncPriceLines(
  pane: ChartPaneHandles,
  palette: ChartPalette,
  levels: ChartPriceLevels | undefined,
  fallbackVpoc: number | null,
  replayActive: boolean,
): void {
  for (const oldLine of pane.priceLines) {
    try {
      pane.candles.removePriceLine(oldLine);
    } catch {
      // Ignore already-removed line
    }
  }
  pane.priceLines = [];

  const vpocVal = isFiniteNum(levels?.vpoc) ? levels?.vpoc : fallbackVpoc;
  // In anti-lookahead Replay Mode, strictly suppress post-cutoff trade-plan lines; plot only causal VPOC
  const specs: Array<{
    price: number | null | undefined;
    title: string;
    color: string;
    style: LineStyle;
  }> = replayActive
    ? [{ price: vpocVal, title: "VPOC", color: palette.vpoc, style: LineStyle.Dotted }]
    : [
        { price: levels?.entry, title: "入场", color: palette.entry, style: LineStyle.Dashed },
        { price: levels?.stop, title: "止损", color: palette.stop, style: LineStyle.Dashed },
        { price: levels?.target, title: "目标", color: palette.target, style: LineStyle.Dashed },
        { price: vpocVal, title: "VPOC", color: palette.vpoc, style: LineStyle.Dotted },
      ];

  for (const s of specs) {
    if (!isFiniteNum(s.price) || s.price <= 0) continue;
    const line = pane.candles.createPriceLine({
      price: s.price,
      color: s.color,
      lineWidth: 1,
      lineStyle: s.style,
      axisLabelVisible: false,
      title: `${s.title} ${s.price.toFixed(2)}`,
    });
    pane.priceLines.push(line);
  }
}

function syncChartDrawings(
  pane: ChartPaneHandles,
  palette: ChartPalette,
  drawings: readonly ChartDrawingItem[],
  replayActive: boolean,
  lastCausalTimeSec: number | null,
): void {
  // 1. Update persistent horizontal price lines in place (zero chart.remove!)
  for (const oldLine of pane.drawingPriceLines) {
    try {
      pane.candles.removePriceLine(oldLine);
    } catch {
      // Ignore already removed line
    }
  }
  pane.drawingPriceLines = [];

  const hlines = drawings.filter((d): d is ChartHorizontalDrawing => d.kind === "hline");
  for (const h of hlines) {
    if (!isFiniteNum(h.price) || h.price <= 0) continue;
    const line = pane.candles.createPriceLine({
      price: h.price,
      color: palette.drawingLine,
      lineWidth: 1,
      lineStyle: LineStyle.Solid,
      axisLabelVisible: true,
      title: `水平线 ${h.price.toFixed(2)}`,
    });
    pane.drawingPriceLines.push(line);
  }

  // 2. Update persistent 2-point trendline series in place (zero chart.remove!)
  const visibleTrendlines = drawings.filter((d): d is ChartTrendlineDrawing => {
    if (d.kind !== "trendline") return false;
    if (d.p1.timeSec === d.p2.timeSec) return false;
    if (replayActive && lastCausalTimeSec !== null) {
      return Math.max(d.p1.timeSec, d.p2.timeSec) <= lastCausalTimeSec;
    }
    return true;
  });

  while (pane.trendlineSeries.length > visibleTrendlines.length) {
    const excess = pane.trendlineSeries.pop();
    if (excess) {
      try {
        pane.chart.removeSeries(excess);
      } catch {
        // Ignore already removed series
      }
    }
  }

  for (let i = 0; i < visibleTrendlines.length; i += 1) {
    const item = visibleTrendlines[i];
    const [first, second] =
      item.p1.timeSec < item.p2.timeSec ? [item.p1, item.p2] : [item.p2, item.p1];
    let series = pane.trendlineSeries[i];
    if (!series) {
      series = pane.chart.addSeries(LineSeries, {
        color: palette.drawingLine,
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      pane.trendlineSeries.push(series);
    } else {
      series.applyOptions({ color: palette.drawingLine });
    }
    series.setData([
      { time: first.timeSec as UTCTimestamp, value: first.price },
      { time: second.timeSec as UTCTimestamp, value: second.price },
    ]);
  }
}

const PLAN_ROLE_LABEL: Readonly<Record<PlanPickRole, string>> = Object.freeze({
  entry: "入场价",
  stop: "止损位",
  target: "目标位",
});

const ChartHudBar: React.FC<{
  tf: string;
  hud: ChartHudSnapshot | null;
  currencySymbol: string;
  avwapValue?: number | null;
  showAvwap?: boolean;
  showVp?: boolean;
  vpPocPrice?: number | null;
  controls?: React.ReactNode;
}> = ({ tf, hud, currencySymbol, avwapValue, showAvwap = false, showVp = false, vpPocPrice, controls }) => {
  const chgClass =
    !hud || hud.changePct === null
      ? "txt-muted"
      : hud.changePct > 0
        ? "txt-up"
        : hud.changePct < 0
          ? "txt-down"
          : "txt-muted";

  return (
    <div className="chart-hud chart-hud-split" aria-live="off">
      <div className="chart-hud-metrics">
        <span className="hud-tf-tag">{tf}</span>
        {!hud ? (
          <span className="txt-muted">等待本地已收盘 K 线…</span>
        ) : (
          <>
            <span className="txt-muted">{hud.dateLabel}</span>
            <span className="hud-kv">
              <span className="hud-lbl">O</span> <b>{fmtHudPrice(hud.open, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">H</span> <b>{fmtHudPrice(hud.high, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">L</span> <b>{fmtHudPrice(hud.low, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">C</span> <b className={chgClass}>{fmtHudPrice(hud.close, currencySymbol)}</b>
            </span>
            {hud.changePct !== null ? (
              <span className={chgClass}>
                {hud.changePct > 0 ? "+" : ""}
                {hud.changePct.toFixed(2)}%
              </span>
            ) : null}
            <span className="hud-kv">
              <span className="hud-lbl">Vol</span> <b>{fmtHudVolume(hud.volume)}</b>
            </span>
            <span className="hud-ema">
              <i className="hud-dot hud-dot-ema" aria-hidden="true" />
              <span className="hud-lbl">EMA20</span>
              <b>{fmtHudPrice(hud.ema20, currencySymbol)}</b>
            </span>
            <span className="hud-sma">
              <i className="hud-dot hud-dot-sma" aria-hidden="true" />
              <span className="hud-lbl">SMA60</span>
              <b>{fmtHudPrice(hud.sma60, currencySymbol)}</b>
            </span>
            {showAvwap ? (
              <span className="hud-avwap">
                <i className="hud-dot hud-dot-avwap" aria-hidden="true" />
                <span className="hud-lbl">AVWAP</span>
                <b>{fmtHudPrice(avwapValue, currencySymbol)}</b>
              </span>
            ) : null}
            <span className="hud-kv">
              <span className="hud-lbl">RSI14</span> <b>{isFiniteNum(hud.rsi14) ? hud.rsi14.toFixed(1) : "—"}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">ATR14</span> <b>{fmtHudPrice(hud.atr14, currencySymbol)}</b>
            </span>
            {showVp ? (
              <span
                className="hud-vp-pill"
                title="基于可见已收盘 K 线 OHLCV 柱内分桶近似估算，非交易所逐笔 L2 订单簿"
              >
                BAR_APPROXIMATION{isFiniteNum(vpPocPrice) ? ` · POC ${fmtHudPrice(vpPocPrice, currencySymbol)}` : ""}
              </span>
            ) : null}
          </>
        )}
      </div>
      {controls ? <div className="chart-overlay-tools">{controls}</div> : null}
    </div>
  );
};

export const QuantChartEngine: React.FC<QuantChartEngineProps> = ({
  symbol,
  currencySymbol,
  primaryTf,
  primaryBars,
  primaryIndicators,
  splitMode,
  secondaryTf = "4h",
  secondaryBars = [],
  secondaryIndicators,
  theme,
  marketColors,
  replayCutoffUtc,
  priceLevels,
  isLoading = false,
  unavailableReason,
  onCrosshairTimeChange,
  externalCrosshairTsUtc,
  onRequestBackfill,
  activePlanPickRole = null,
  onPickPlanLevel,
}) => {
  const isReplay = Boolean(replayCutoffUtc);
  const effectivePlanPickRole: PlanPickRole | null = isReplay ? null : activePlanPickRole;

  const palette = useMemo(() => {
    const base = resolveChartPalette(theme, marketColors);
    return {
      ...base,
      background: resolveRuntimeChartBg(theme, base.background),
    };
  }, [theme, marketColors]);

  const primaryDataset = useMemo(
    () =>
      prepareChartDataset(primaryBars, {
        tf: primaryTf,
        apiIndicators: primaryIndicators,
        replayCutoffUtc,
        palette,
      }),
    [primaryBars, primaryTf, primaryIndicators, replayCutoffUtc, palette],
  );

  const secondaryDataset = useMemo(
    () =>
      splitMode
        ? prepareChartDataset(secondaryBars, {
            tf: secondaryTf,
            apiIndicators: secondaryIndicators,
            replayCutoffUtc,
            palette,
          })
        : null,
    [splitMode, secondaryBars, secondaryTf, secondaryIndicators, replayCutoffUtc, palette],
  );

  // Pro chart primitive toggles & persistent drawings (zero chart.remove()!)
  const [showAvwap, setShowAvwap] = useState<boolean>(false);
  const [showVp, setShowVp] = useState<boolean>(false);
  const [drawMode, setDrawMode] = useState<ChartDrawMode>("none");
  const [pendingTrendPoint, setPendingTrendPoint] = useState<{
    readonly timeSec: number;
    readonly price: number;
  } | null>(null);
  const [symbolDrawings, setSymbolDrawings] = useState<ChartDrawingItem[]>(() =>
    loadSymbolDrawings(symbol),
  );

  // Reload per-symbol drawings cleanly when symbol changes
  useEffect(() => {
    setSymbolDrawings(loadSymbolDrawings(symbol));
    setDrawMode("none");
    setPendingTrendPoint(null);
  }, [symbol]);

  // Pressing Esc exits active drawing mode cleanly
  useEffect(() => {
    if (drawMode === "none" && !pendingTrendPoint) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setDrawMode("none");
        setPendingTrendPoint(null);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [drawMode, pendingTrendPoint]);

  // Strictly causal Anchored VWAP computed ONLY from replay-sliced `primaryDataset.bars`
  const avwapComputed = useMemo(() => {
    const bars = primaryDataset.bars;
    const times = primaryDataset.times;
    if (bars.length === 0) {
      return { line: [] as LineData<UTCTimestamp>[], byTime: new Map<number, number>(), latest: null as number | null };
    }
    const anchorIndex = bars.length > 60 ? bars.length - 60 : 0;
    const values = computeAnchoredVwapSeries(bars, anchorIndex);
    const line: LineData<UTCTimestamp>[] = [];
    const byTime = new Map<number, number>();
    let latest: number | null = null;
    for (let i = 0; i < values.length; i += 1) {
      const v = values[i];
      if (isFiniteNum(v)) {
        line.push({ time: times[i] as UTCTimestamp, value: v });
        byTime.set(times[i], v);
        latest = v;
      }
    }
    return { line, byTime, latest };
  }, [primaryDataset.bars, primaryDataset.times]);

  // Default causal Volume Profile summary over latest visible closed bars (always BAR_APPROXIMATION)
  const fallbackVpProfile = useMemo(
    () => computeBarVolumeProfile(primaryDataset.bars.slice(-120), 24),
    [primaryDataset.bars],
  );
  const [liveVpPoc, setLiveVpPoc] = useState<number | null>(null);

  const primaryContainerRef = useRef<HTMLDivElement | null>(null);
  const vpCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const secondaryContainerRef = useRef<HTMLDivElement | null>(null);
  const primaryPaneRef = useRef<ChartPaneHandles | null>(null);
  const secondaryPaneRef = useRef<ChartPaneHandles | null>(null);

  // Refs for latest state inside chart event callbacks without recreating charts
  const primaryDatasetRef = useRef(primaryDataset);
  primaryDatasetRef.current = primaryDataset;
  const secondaryDatasetRef = useRef(secondaryDataset);
  secondaryDatasetRef.current = secondaryDataset;
  const onCrosshairRef = useRef(onCrosshairTimeChange);
  onCrosshairRef.current = onCrosshairTimeChange;
  const paletteRef = useRef(palette);
  paletteRef.current = palette;
  const showVpRef = useRef(showVp);
  showVpRef.current = showVp;
  const isReplayRef = useRef(isReplay);
  isReplayRef.current = isReplay;
  const effectivePlanPickRoleRef = useRef(effectivePlanPickRole);
  effectivePlanPickRoleRef.current = effectivePlanPickRole;
  const onPickPlanLevelRef = useRef(onPickPlanLevel);
  onPickPlanLevelRef.current = onPickPlanLevel;
  const drawModeRef = useRef(drawMode);
  drawModeRef.current = drawMode;
  const pendingTrendPointRef = useRef(pendingTrendPoint);
  pendingTrendPointRef.current = pendingTrendPoint;
  const symbolRef = useRef(symbol);
  symbolRef.current = symbol;

  const lastEmittedCrosshairRef = useRef<string | null>(null);
  const vpRafRef = useRef<number | null>(null);

  // Draw translucent right-aligned Volume Profile histogram canvas overlay strictly over visible causal bars
  const renderVpOverlay = useCallback(() => {
    const canvas = vpCanvasRef.current;
    const container = primaryContainerRef.current;
    const pane = primaryPaneRef.current;
    if (!canvas || !container || !pane) return;

    const rect = container.getBoundingClientRect();
    const cssW = Math.max(0, Math.floor(rect.width));
    const cssH = Math.max(0, Math.floor(rect.height));
    const dpr = typeof window !== "undefined" ? Math.min(2, window.devicePixelRatio || 1) : 1;

    if (!showVpRef.current || cssW < 40 || cssH < 40) {
      if (canvas.width !== 0 || canvas.height !== 0) {
        const ctx = canvas.getContext("2d");
        ctx?.clearRect(0, 0, canvas.width, canvas.height);
        canvas.width = 0;
        canvas.height = 0;
      }
      return;
    }

    if (canvas.width !== Math.floor(cssW * dpr) || canvas.height !== Math.floor(cssH * dpr)) {
      canvas.width = Math.floor(cssW * dpr);
      canvas.height = Math.floor(cssH * dpr);
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, cssW, cssH);

    const ds = primaryDatasetRef.current;
    if (ds.bars.length === 0) {
      ctx.restore();
      return;
    }

    let visibleBars: readonly V2ResearchBar[] = ds.bars.slice(-120);
    try {
      const range = pane.chart.timeScale().getVisibleLogicalRange();
      if (range) {
        const fromIdx = Math.max(0, Math.min(ds.bars.length - 1, Math.floor(range.from)));
        const toIdx = Math.max(fromIdx, Math.min(ds.bars.length - 1, Math.ceil(range.to)));
        const slice = ds.bars.slice(fromIdx, toIdx + 1);
        if (slice.length > 0) visibleBars = slice;
      }
    } catch {
      // Fallback to trailing causal window
    }

    const profile = computeBarVolumeProfile(visibleBars, 24);
    setLiveVpPoc((prev) => (prev === profile.pocPrice ? prev : profile.pocPrice));
    if (profile.buckets.length === 0) {
      ctx.restore();
      return;
    }

    let priceScaleW = 62;
    try {
      const measured = pane.chart.priceScale("right").width();
      if (isFiniteNum(measured) && measured > 20) priceScaleW = measured;
    } catch {
      // Fallback width
    }

    const rightEdge = Math.max(40, cssW - priceScaleW - 2);
    const maxBarWidth = Math.max(28, Math.min(116, Math.floor((cssW - priceScaleW) * 0.18)));
    const pal = paletteRef.current;

    for (const bucket of profile.buckets) {
      if (bucket.ratio <= 0) continue;
      const yTop = pane.candles.priceToCoordinate(bucket.priceHigh);
      const yBot = pane.candles.priceToCoordinate(bucket.priceLow);
      if (yTop === null || yBot === null || !Number.isFinite(yTop) || !Number.isFinite(yBot)) continue;

      const top = Math.min(yTop, yBot);
      const height = Math.max(1.5, Math.abs(yBot - yTop) - 1);
      const barW = Math.max(2, bucket.ratio * maxBarWidth);
      const x = rightEdge - barW;

      ctx.fillStyle = bucket.isPoc
        ? pal.vpPoc
        : bucket.inValueArea
          ? pal.vpValueArea
          : pal.vpBar;
      ctx.fillRect(x, top, barW, height);

      if (bucket.isPoc) {
        const yMid = (top + top + height) / 2;
        ctx.strokeStyle = pal.vpoc;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, yMid);
        ctx.lineTo(rightEdge, yMid);
        ctx.stroke();
      }
    }

    ctx.restore();
  }, []);

  const scheduleVpOverlay = useCallback(() => {
    if (typeof window === "undefined") return;
    if (vpRafRef.current !== null) cancelAnimationFrame(vpRafRef.current);
    vpRafRef.current = requestAnimationFrame(() => {
      vpRafRef.current = null;
      renderVpOverlay();
    });
  }, [renderVpOverlay]);

  const scheduleVpOverlayRef = useRef(scheduleVpOverlay);
  scheduleVpOverlayRef.current = scheduleVpOverlay;

  const syncingCrosshairRef = useRef(false);
  const syncingRangeRef = useRef(false);
  const lastFittedKeyRef = useRef<string>("");

  const [hoverPrimaryHud, setHoverPrimaryHud] = useState<ChartHudSnapshot | null>(null);
  const [hoverSecondaryHud, setHoverSecondaryHud] = useState<ChartHudSnapshot | null>(null);

  const primaryIsIntraday = primaryTf !== "1d" && primaryTf !== "1w" && primaryTf !== "1wk";
  const secondaryIsIntraday = secondaryTf !== "1d" && secondaryTf !== "1w" && secondaryTf !== "1wk";
  const primaryIsIntradayRef = useRef(primaryIsIntraday);
  primaryIsIntradayRef.current = primaryIsIntraday;

  // 1. Mount primary LWC v5 chart ONCE (never torn down on theme / polarity / data updates)
  useEffect(() => {
    const el = primaryContainerRef.current;
    if (!el) return;

    const pane = mountChartPane(el, palette, primaryIsIntraday);
    primaryPaneRef.current = pane;

    const handleCrosshair = (param: MouseEventParams<Time>) => {
      const ds = primaryDatasetRef.current;
      const numTime = toNumericTime(param.time);
      if (!param.point || numTime === null) {
        setHoverPrimaryHud(null);
        if (!syncingCrosshairRef.current) {
          lastEmittedCrosshairRef.current = null;
          onCrosshairRef.current?.(null);
          const secPane = secondaryPaneRef.current;
          if (secPane) {
            syncingCrosshairRef.current = true;
            try {
              secPane.chart.clearCrosshairPosition();
              setHoverSecondaryHud(null);
            } finally {
              syncingCrosshairRef.current = false;
            }
          }
        }
        return;
      }

      const snap = ds.hudByTime.get(numTime) ?? null;
      setHoverPrimaryHud(snap);
      if (!syncingCrosshairRef.current) {
        const emittedTs = snap?.availableAtUtc ?? new Date(numTime * 1000).toISOString();
        lastEmittedCrosshairRef.current = emittedTs;
        onCrosshairRef.current?.(emittedTs);
        const secPane = secondaryPaneRef.current;
        const secDs = secondaryDatasetRef.current;
        if (secPane && secDs && secDs.times.length > 0) {
          const matchedTime = findNearestBarByTime(secDs.times, numTime);
          const secSnap = matchedTime !== null ? secDs.hudByTime.get(matchedTime) : null;
          if (matchedTime !== null && secSnap) {
            syncingCrosshairRef.current = true;
            try {
              secPane.chart.setCrosshairPosition(
                secSnap.close,
                matchedTime as UTCTimestamp,
                secPane.candles,
              );
              setHoverSecondaryHud(secSnap);
            } catch {
              // Ignore out-of-range crosshair sync
            } finally {
              syncingCrosshairRef.current = false;
            }
          }
        }
      }
    };

    const handleRangeChange = (range: LogicalRange | null) => {
      if (showVpRef.current) {
        scheduleVpOverlayRef.current();
      }
      if (!range || syncingRangeRef.current) return;
      const secPane = secondaryPaneRef.current;
      const secDs = secondaryDatasetRef.current;
      const pDs = primaryDatasetRef.current;
      if (!secPane || !secDs || secDs.times.length < 2 || pDs.times.length < 2) return;

      const fromIdx = Math.max(0, Math.min(pDs.times.length - 1, Math.floor(range.from)));
      const toIdx = Math.max(0, Math.min(pDs.times.length - 1, Math.ceil(range.to)));
      const fromT = pDs.times[fromIdx];
      const toT = pDs.times[toIdx];
      const secFirst = secDs.firstTime;
      const secLast = secDs.lastTime;
      if (secFirst === null || secLast === null || toT + 86_399 < secFirst || fromT > secLast) return;

      const clampedFrom = Math.max(secFirst, fromT);
      // Include all intraday bars of the rightmost session day so the final 4h bar is never clipped
      const atRightEdge = range.to >= pDs.times.length - 1.5;
      const effectiveTo = atRightEdge
        ? secLast
        : !primaryIsIntradayRef.current
          ? toT + 86_399
          : toT;
      const clampedTo = Math.min(secLast, effectiveTo);
      if (clampedTo <= clampedFrom) return;

      syncingRangeRef.current = true;
      try {
        secPane.chart.timeScale().setVisibleRange({
          from: clampedFrom as UTCTimestamp,
          to: clampedTo as UTCTimestamp,
        });
      } catch {
        // Ignore transient range bounds
      } finally {
        syncingRangeRef.current = false;
      }
    };

    const handleChartClick = (param: MouseEventParams<Time>) => {
      if (!param.point) return;
      const priceRaw = pane.candles.coordinateToPrice(param.point.y);
      if (priceRaw === null || !Number.isFinite(priceRaw) || priceRaw <= 0) return;
      const price = Number(priceRaw.toFixed(2));

      // Priority 1: Trade Plan interactive level picking (strictly blocked in Replay Mode!)
      const pickRole = effectivePlanPickRoleRef.current;
      if (pickRole && !isReplayRef.current && onPickPlanLevelRef.current) {
        onPickPlanLevelRef.current(pickRole, price);
        return;
      }

      // Priority 2: Chart drawing primitives (horizontal line 1-click / trendline 2-click)
      const mode = drawModeRef.current;
      if (mode === "hline") {
        const item: ChartHorizontalDrawing = {
          id: `hline_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
          kind: "hline",
          price,
          createdAtUtc: new Date().toISOString(),
        };
        setSymbolDrawings((prev) => {
          const next = [...prev, item];
          saveSymbolDrawings(symbolRef.current, next);
          return next;
        });
        setDrawMode("none");
        return;
      }

      if (mode === "trendline") {
        const ds = primaryDatasetRef.current;
        let timeSec = toNumericTime(param.time);
        if (timeSec === null && ds.times.length > 0) {
          const logical = pane.chart.timeScale().coordinateToLogical(param.point.x);
          if (logical !== null && Number.isFinite(logical)) {
            const idx = Math.max(0, Math.min(ds.times.length - 1, Math.round(logical)));
            timeSec = ds.times[idx];
          }
        }
        if (timeSec === null) return;

        const firstPt = pendingTrendPointRef.current;
        if (!firstPt) {
          setPendingTrendPoint({ timeSec, price });
          return;
        }
        if (firstPt.timeSec === timeSec) {
          return;
        }
        const [p1, p2] =
          firstPt.timeSec < timeSec
            ? [firstPt, { timeSec, price }]
            : [{ timeSec, price }, firstPt];
        const item: ChartTrendlineDrawing = {
          id: `trend_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
          kind: "trendline",
          p1,
          p2,
          createdAtUtc: new Date().toISOString(),
        };
        setSymbolDrawings((prev) => {
          const next = [...prev, item];
          saveSymbolDrawings(symbolRef.current, next);
          return next;
        });
        setPendingTrendPoint(null);
        setDrawMode("none");
      }
    };

    pane.chart.subscribeClick(handleChartClick);
    pane.chart.subscribeCrosshairMove(handleCrosshair);
    pane.chart.timeScale().subscribeVisibleLogicalRangeChange(handleRangeChange);

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver((entries) => {
        const entry = entries[0];
        if (!entry || !primaryPaneRef.current) return;
        const { width, height } = entry.contentRect;
        if (width > 10 && height > 10) {
          primaryPaneRef.current.chart.resize(Math.floor(width), Math.floor(height));
          if (showVpRef.current) {
            scheduleVpOverlayRef.current();
          }
        }
      });
      ro.observe(el);
    }

    return () => {
      if (vpRafRef.current !== null) {
        cancelAnimationFrame(vpRafRef.current);
        vpRafRef.current = null;
      }
      ro?.disconnect();
      pane.chart.unsubscribeClick(handleChartClick);
      pane.chart.unsubscribeCrosshairMove(handleCrosshair);
      pane.chart.timeScale().unsubscribeVisibleLogicalRangeChange(handleRangeChange);
      pane.chart.remove();
      primaryPaneRef.current = null;
    };
    // Intentionally mounted once per component lifecycle; options & data update via applyOptions/setData
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 2. Mount secondary LWC v5 pane when splitMode === true (synced 1d + 4h)
  useEffect(() => {
    if (!splitMode) {
      setHoverSecondaryHud(null);
      return;
    }
    const el = secondaryContainerRef.current;
    if (!el) return;

    const pane = mountChartPane(el, palette, secondaryIsIntraday);
    secondaryPaneRef.current = pane;

    const handleCrosshair = (param: MouseEventParams<Time>) => {
      const secDs = secondaryDatasetRef.current;
      const numTime = toNumericTime(param.time);
      if (!param.point || numTime === null || !secDs) {
        setHoverSecondaryHud(null);
        if (!syncingCrosshairRef.current) {
          const priPane = primaryPaneRef.current;
          if (priPane) {
            syncingCrosshairRef.current = true;
            try {
              priPane.chart.clearCrosshairPosition();
              setHoverPrimaryHud(null);
            } finally {
              syncingCrosshairRef.current = false;
            }
          }
        }
        return;
      }

      const snap = secDs.hudByTime.get(numTime) ?? null;
      setHoverSecondaryHud(snap);
      if (!syncingCrosshairRef.current) {
        onCrosshairRef.current?.(snap?.availableAtUtc ?? new Date(numTime * 1000).toISOString());
        const priPane = primaryPaneRef.current;
        const pDs = primaryDatasetRef.current;
        if (priPane && pDs.times.length > 0) {
          const matchedTime = findNearestBarByTime(pDs.times, numTime);
          const priSnap = matchedTime !== null ? pDs.hudByTime.get(matchedTime) : null;
          if (matchedTime !== null && priSnap) {
            syncingCrosshairRef.current = true;
            try {
              priPane.chart.setCrosshairPosition(
                priSnap.close,
                matchedTime as UTCTimestamp,
                priPane.candles,
              );
              setHoverPrimaryHud(priSnap);
            } catch {
              // Ignore out-of-range crosshair sync
            } finally {
              syncingCrosshairRef.current = false;
            }
          }
        }
      }
    };

    const handleRangeChange = (range: LogicalRange | null) => {
      if (showVpRef.current) {
        scheduleVpOverlayRef.current();
      }
      if (!range || syncingRangeRef.current) return;
      const priPane = primaryPaneRef.current;
      const secDs = secondaryDatasetRef.current;
      const pDs = primaryDatasetRef.current;
      if (!priPane || !secDs || secDs.times.length < 2 || pDs.times.length < 2) return;

      const fromIdx = Math.max(0, Math.min(secDs.times.length - 1, Math.floor(range.from)));
      const toIdx = Math.max(0, Math.min(secDs.times.length - 1, Math.ceil(range.to)));
      const fromT = secDs.times[fromIdx];
      const toT = secDs.times[toIdx];
      const pFirst = pDs.firstTime;
      const pLast = pDs.lastTime;
      if (pFirst === null || pLast === null || toT < pFirst || fromT > pLast) return;

      const clampedFrom = Math.max(pFirst, fromT);
      const clampedTo = Math.min(pLast, toT);
      if (clampedTo <= clampedFrom) return;

      syncingRangeRef.current = true;
      try {
        priPane.chart.timeScale().setVisibleRange({
          from: clampedFrom as UTCTimestamp,
          to: clampedTo as UTCTimestamp,
        });
      } catch {
        // Ignore transient range bounds
      } finally {
        syncingRangeRef.current = false;
      }
    };

    pane.chart.subscribeCrosshairMove(handleCrosshair);
    pane.chart.timeScale().subscribeVisibleLogicalRangeChange(handleRangeChange);

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver((entries) => {
        const entry = entries[0];
        if (!entry || !secondaryPaneRef.current) return;
        const { width, height } = entry.contentRect;
        if (width > 10 && height > 10) {
          secondaryPaneRef.current.chart.resize(Math.floor(width), Math.floor(height));
        }
      });
      ro.observe(el);
    }

    return () => {
      ro?.disconnect();
      pane.chart.unsubscribeCrosshairMove(handleCrosshair);
      pane.chart.timeScale().unsubscribeVisibleLogicalRangeChange(handleRangeChange);
      pane.chart.remove();
      secondaryPaneRef.current = null;
    };
    // Only remount secondary pane when splitMode flips
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [splitMode]);

  // 3. Push primary data updates cleanly without tearing down the chart
  useEffect(() => {
    const pane = primaryPaneRef.current;
    if (!pane) return;

    pane.candles.setData(primaryDataset.candles);
    pane.volume.setData(primaryDataset.volumes);
    pane.ema20.setData(primaryDataset.ema20Line);
    pane.sma60.setData(primaryDataset.sma60Line);
    pane.chart.clearCrosshairPosition();
    setHoverPrimaryHud(null);
    setHoverSecondaryHud(null);

    const fitKey = `${symbol}:${primaryTf}:${replayCutoffUtc ?? ""}`;
    if (primaryDataset.candles.length > 0 && lastFittedKeyRef.current !== fitKey) {
      lastFittedKeyRef.current = fitKey;
      const total = primaryDataset.candles.length;
      if (total > 120) {
        pane.chart.timeScale().setVisibleLogicalRange({
          from: Math.max(0, total - 96),
          to: total + 4,
        });
      } else {
        pane.chart.timeScale().fitContent();
      }
    }
  }, [primaryDataset, symbol, primaryTf, replayCutoffUtc]);

  // 4. Push secondary data updates when splitMode is active
  useEffect(() => {
    const pane = secondaryPaneRef.current;
    if (!splitMode || !pane || !secondaryDataset) return;

    pane.candles.setData(secondaryDataset.candles);
    pane.volume.setData(secondaryDataset.volumes);
    pane.ema20.setData(secondaryDataset.ema20Line);
    pane.sma60.setData(secondaryDataset.sma60Line);
    pane.chart.clearCrosshairPosition();
    setHoverSecondaryHud(null);

    if (secondaryDataset.candles.length > 0) {
      const total = secondaryDataset.candles.length;
      if (total > 120) {
        pane.chart.timeScale().setVisibleLogicalRange({
          from: Math.max(0, total - 96),
          to: total + 4,
        });
      } else {
        pane.chart.timeScale().fitContent();
      }
    }
  }, [splitMode, secondaryDataset]);

  // 5. Apply theme & US/CN polarity changes strictly via applyOptions() — ZERO chart teardown!
  useEffect(() => {
    if (primaryPaneRef.current) {
      applyPaletteToPane(primaryPaneRef.current, palette, primaryIsIntraday, primaryDataset);
    }
    if (secondaryPaneRef.current && secondaryDataset) {
      applyPaletteToPane(secondaryPaneRef.current, palette, secondaryIsIntraday, secondaryDataset);
    }
  }, [palette, theme, marketColors, primaryIsIntraday, secondaryIsIntraday, primaryDataset, secondaryDataset]);

  // 6. Sync inline price lines (Entry / Stop / Target / VPOC) without polluting right price axis
  useEffect(() => {
    if (primaryPaneRef.current) {
      syncPriceLines(primaryPaneRef.current, palette, priceLevels, primaryDataset.vpocPrice, isReplay);
    }
    if (secondaryPaneRef.current && secondaryDataset) {
      syncPriceLines(
        secondaryPaneRef.current,
        palette,
        { vpoc: secondaryDataset.vpocPrice },
        secondaryDataset.vpocPrice,
        true,
      );
    }
  }, [palette, priceLevels, primaryDataset.vpocPrice, secondaryDataset, splitMode, isReplay]);

  // 7. Toggle / update causal Anchored VWAP line series in place (ZERO chart.remove!)
  useEffect(() => {
    const pane = primaryPaneRef.current;
    if (!pane) return;
    pane.avwap.applyOptions({ visible: showAvwap, color: palette.avwap });
    pane.avwap.setData(showAvwap ? avwapComputed.line : []);
  }, [showAvwap, avwapComputed.line, palette.avwap]);

  // 8. Redraw translucent right-aligned Volume Profile canvas overlay in place (ZERO chart.remove!)
  useEffect(() => {
    scheduleVpOverlay();
  }, [showVp, primaryDataset, palette, scheduleVpOverlay]);

  // 9. Sync persistent symbol drawings (horizontal lines & 2-point trendlines) in place (ZERO chart.remove!)
  useEffect(() => {
    const pane = primaryPaneRef.current;
    if (!pane) return;
    syncChartDrawings(pane, palette, symbolDrawings, isReplay, primaryDataset.lastTime);
  }, [symbolDrawings, palette, isReplay, primaryDataset.lastTime]);

  // 10. Apply incoming cross-window crosshair sync from BroadcastChannel('qp_terminal_sync_v2')
  useEffect(() => {
    const pane = primaryPaneRef.current;
    if (!pane) return;
    if (externalCrosshairTsUtc === undefined) return;
    if (externalCrosshairTsUtc === lastEmittedCrosshairRef.current) return;

    if (!externalCrosshairTsUtc) {
      syncingCrosshairRef.current = true;
      try {
        pane.chart.clearCrosshairPosition();
        setHoverPrimaryHud(null);
      } finally {
        syncingCrosshairRef.current = false;
      }
      return;
    }

    const ms = Date.parse(externalCrosshairTsUtc);
    if (!Number.isFinite(ms) || primaryDataset.times.length === 0) return;
    const matched = findNearestBarByTime(primaryDataset.times, Math.floor(ms / 1000));
    const snap = matched !== null ? primaryDataset.hudByTime.get(matched) : null;
    if (matched !== null && snap) {
      syncingCrosshairRef.current = true;
      try {
        pane.chart.setCrosshairPosition(snap.close, matched as UTCTimestamp, pane.candles);
        setHoverPrimaryHud(snap);
      } catch {
        // Ignore out-of-range crosshair sync
      } finally {
        syncingCrosshairRef.current = false;
      }
    }
  }, [externalCrosshairTsUtc, primaryDataset.times, primaryDataset.hudByTime]);

  const handleClearDrawings = useCallback(() => {
    setSymbolDrawings([]);
    saveSymbolDrawings(symbol, []);
    setDrawMode("none");
    setPendingTrendPoint(null);
  }, [symbol]);

  const primaryEmpty = !isLoading && primaryDataset.candles.length === 0;
  const secondaryEmpty = splitMode && !isLoading && (!secondaryDataset || secondaryDataset.candles.length === 0);

  const activePrimaryHud =
    (hoverPrimaryHud && primaryDataset.hudByTime.get(hoverPrimaryHud.timeSec)) ||
    primaryDataset.latestHud;
  const activeAvwapValue =
    activePrimaryHud !== null
      ? (avwapComputed.byTime.get(activePrimaryHud.timeSec) ?? avwapComputed.latest)
      : avwapComputed.latest;
  const activeSecondaryHud =
    (hoverSecondaryHud && secondaryDataset?.hudByTime.get(hoverSecondaryHud.timeSec)) ||
    secondaryDataset?.latestHud ||
    null;

  const activeModeBanner = effectivePlanPickRole
    ? `点击 K 线设定${PLAN_ROLE_LABEL[effectivePlanPickRole]} · Esc 取消`
    : drawMode === "hline"
      ? "水平线：点击 K 线添加 · Esc 退出"
      : drawMode === "trendline"
        ? pendingTrendPoint
          ? "趋势线：点击第 2 点完成 · Esc 退出"
          : "趋势线：点击第 1 点 · Esc 退出"
        : null;

  const primaryOverlayControls = (
    <>
      <button
        type="button"
        className={`chart-tool-btn ${showAvwap ? "is-active" : ""}`}
        aria-pressed={showAvwap}
        title="锚定成交量加权均价（严格因果，按当前已收盘序列计算）"
        onClick={() => setShowAvwap((prev) => !prev)}
      >
        AVWAP
      </button>
      <button
        type="button"
        className={`chart-tool-btn ${showVp ? "is-active" : ""}`}
        aria-pressed={showVp}
        title="成交量分布直方图（OHLCV 柱内分桶近似 BAR_APPROXIMATION）"
        onClick={() => setShowVp((prev) => !prev)}
      >
        VP
      </button>
      <span className="chart-tool-sep" aria-hidden="true" />
      <button
        type="button"
        className={`chart-tool-btn chart-tool-icon ${drawMode === "hline" ? "is-active" : ""}`}
        aria-pressed={drawMode === "hline"}
        aria-label="水平线"
        title="水平线：点击 K 线添加持久化价格线（Esc 退出）"
        onClick={() => {
          setPendingTrendPoint(null);
          setDrawMode((prev) => (prev === "hline" ? "none" : "hline"));
        }}
      >
        <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
          <line x1="1.5" y1="7" x2="12.5" y2="7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          <circle cx="7" cy="7" r="1.5" fill="currentColor" />
        </svg>
        <span className="chart-tool-lbl">水平线</span>
      </button>
      <button
        type="button"
        className={`chart-tool-btn chart-tool-icon ${drawMode === "trendline" ? "is-active" : ""}`}
        aria-pressed={drawMode === "trendline"}
        aria-label="趋势线"
        title="趋势线：在主图点击两点绘制持久化趋势线（Esc 退出）"
        onClick={() => {
          setPendingTrendPoint(null);
          setDrawMode((prev) => (prev === "trendline" ? "none" : "trendline"));
        }}
      >
        <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
          <line x1="2.5" y1="11.5" x2="11.5" y2="2.5" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" />
          <circle cx="2.5" cy="11.5" r="1.4" fill="currentColor" />
          <circle cx="11.5" cy="2.5" r="1.4" fill="currentColor" />
        </svg>
        <span className="chart-tool-lbl">趋势线</span>
      </button>
      {symbolDrawings.length > 0 ? (
        <button
          type="button"
          className="chart-tool-btn chart-tool-icon"
          aria-label="清除画线"
          title={`清除 ${symbol} 的全部 ${symbolDrawings.length} 条画线`}
          onClick={handleClearDrawings}
        >
          <Trash2 size={11.5} strokeWidth={1.7} aria-hidden="true" />
          <span className="chart-tool-lbl">清除</span>
        </button>
      ) : null}
    </>
  );

  return (
    <div id="chartViewport" className="chart-viewport">
      <div
        className={`chart-pane ${drawMode !== "none" || effectivePlanPickRole ? "is-interactive-pick" : ""}`}
        id="paneMain"
      >
        <ChartHudBar
          tf={primaryTf}
          hud={activePrimaryHud}
          currencySymbol={currencySymbol}
          avwapValue={activeAvwapValue}
          showAvwap={showAvwap}
          showVp={showVp}
          vpPocPrice={liveVpPoc ?? fallbackVpProfile.pocPrice}
          controls={primaryOverlayControls}
        />
        {activeModeBanner ? (
          <div className="chart-mode-hint" role="status" aria-live="polite">
            {activeModeBanner}
          </div>
        ) : null}
        <div ref={primaryContainerRef} className="lwc-mount" data-testid="quant-chart-primary" />
        <canvas
          ref={vpCanvasRef}
          className={`vp-overlay-canvas ${showVp ? "" : "is-hidden"}`}
          aria-hidden="true"
        />

        {isLoading && primaryDataset.candles.length === 0 ? (
          <div className="chart-empty-overlay" aria-busy="true">
            <div className="chart-empty-card">
              <div className="hero-skeleton" style={{ width: 160, height: 14, margin: "0 auto 10px" }} />
              <div className="hero-skeleton" style={{ width: 240, height: 11, margin: "0 auto" }} />
            </div>
          </div>
        ) : null}

        {primaryEmpty ? (
          <div className="chart-empty-overlay">
            <div className="chart-empty-card">
              <div className="chart-empty-title">
                {replayCutoffUtc
                  ? `${symbol} 在当前回放截点前无已收盘 ${primaryTf} 数据`
                  : `${symbol} 暂无本地 ${primaryTf} 已收盘 K 线`}
              </div>
              <p className="chart-empty-sub">
                {replayCutoffUtc
                  ? "请向右拖动回放游标，或退出防前视回放以查看完整收盘序列。"
                  : unavailableReason === "LOCAL_BARS_NOT_SYNCED"
                    ? "本地 Parquet 分区尚未拉取该周期行情，绝不以模拟曲线或未收盘数据占位。"
                    : "可在本地任务与数据中心一键补齐对应市场与周期分区。"}
              </p>
              {onRequestBackfill && !replayCutoffUtc ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onRequestBackfill(primaryTf)}
                >
                  补齐 {symbol} ({primaryTf}) 本地行情
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {splitMode ? (
        <div className="chart-pane chart-pane-sub" id="paneSub">
          <ChartHudBar
            tf={secondaryTf}
            hud={activeSecondaryHud}
            currencySymbol={currencySymbol}
          />
          <div ref={secondaryContainerRef} className="lwc-mount" data-testid="quant-chart-secondary" />

          {secondaryEmpty ? (
            <div className="chart-empty-overlay">
              <div className="chart-empty-card">
                <div className="chart-empty-title">
                  {symbol} 暂无本地 {secondaryTf} 分区数据
                </div>
                <p className="chart-empty-sub">
                  主图 {primaryTf} 仍可正常分析；如需双周期同步，请补齐 {secondaryTf} 分区。
                </p>
                {onRequestBackfill ? (
                  <button
                    type="button"
                    className="btn btn-subtle"
                    onClick={() => onRequestBackfill(secondaryTf)}
                  >
                    补齐 {secondaryTf} 本地分区
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

export default QuantChartEngine;
