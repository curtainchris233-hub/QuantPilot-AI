"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type CandlestickData,
  type HistogramData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineData,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import clsx from "clsx";
import { ExternalLink, Lock, Maximize2, Minimize2 } from "lucide-react";
import { getDesktopBridge, type Bar } from "@/lib/api";
import {
  LEFT_PAN_TRIGGER_THRESHOLD,
  classifyBarSeriesDiff,
  computeNextExpandedWindowSize,
  sliceActiveChartWindow,
} from "@/lib/chartWindow";
import {
  atrSeries,
  bollingerSeries,
  emaSeries,
  kdjSeries,
  macdSeries,
  rsiSeries,
  smaSeries,
  toFiniteNumber,
} from "@/lib/indicators";
import { usePreferences } from "@/lib/preferences";
import { Badge, EmptyBlock, Pill, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";
import type { ChartSrLine } from "@/lib/po3Levels";

const ACTIVE_VIEWPORT_WINDOW = 2000;
const MAX_PAN_HISTORY_WINDOW = 10000;

type HoverReadout = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  changePct: number | null;
};

export type ChartSignalMarker = {
  bar_date: string;
  direction: "BUY" | "EXIT_RISK" | string;
  label: string;
  price?: number;
};

function toChartTime(dateStr: string, isIntraday: boolean): Time {
  if (!isIntraday) {
    return dateStr.slice(0, 10) as Time;
  }
  const normalized = dateStr.includes("T") ? dateStr : dateStr.replace(" ", "T");
  const withTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized) ? normalized : `${normalized}Z`;
  const ms = Date.parse(withTz);
  if (Number.isFinite(ms)) {
    return Math.floor(ms / 1000) as UTCTimestamp;
  }
  return dateStr.slice(0, 10) as Time;
}

function formatHoverDate(raw: string, isIntraday: boolean): string {
  if (!isIntraday) return raw.slice(0, 10);
  return raw.replace("T", " ").replace(/Z$/, "").slice(0, 16);
}

/**
 * K 线叠加指标统一走 @/lib/indicators（与 backend/quant_core/indicators.py 同口径），
 * 本文件只负责把数值序列映射成 lightweight-charts 的 LineData。
 * 口径变更记录：RSI/ATR 改为 Wilder（此前是简单均值，横盘会被算成 RSI=100 超买）；
 * MACD 柱改为 dif-dea（此前 ×2），与后端 hist 字段一致。
 */
function toCloseSeries(bars: Bar[]): (number | null)[] {
  return bars.map((bar) => toFiniteNumber(bar.close));
}

function computeSma(bars: Bar[], windowSize: number, isIntraday: boolean): LineData<Time>[] {
  const out: LineData<Time>[] = [];
  const values = smaSeries(toCloseSeries(bars), windowSize);
  for (let i = windowSize - 1; i < bars.length; i += 1) {
    const value = toFiniteNumber(values[i]);
    if (value === null) continue;
    out.push({ time: toChartTime(bars[i].date, isIntraday), value: Number(value.toFixed(4)) });
  }
  return out;
}

function computeEma(bars: Bar[], period: number, isIntraday: boolean): LineData<Time>[] {
  const out: LineData<Time>[] = [];
  const values = emaSeries(toCloseSeries(bars), period);
  for (let i = period - 1; i < bars.length; i += 1) {
    const value = toFiniteNumber(values[i]);
    if (value === null) continue;
    out.push({ time: toChartTime(bars[i].date, isIntraday), value: Number(value.toFixed(4)) });
  }
  return out;
}

function computeBollinger(
  bars: Bar[],
  windowSize: number,
  mult: number,
  isIntraday: boolean,
): { upper: LineData<Time>[]; lower: LineData<Time>[] } {
  const upper: LineData<Time>[] = [];
  const lower: LineData<Time>[] = [];
  const bands = bollingerSeries(toCloseSeries(bars), windowSize, mult);
  for (let i = windowSize - 1; i < bars.length; i += 1) {
    const up = toFiniteNumber(bands.upper[i]);
    const lo = toFiniteNumber(bands.lower[i]);
    if (up === null || lo === null) continue;
    const time = toChartTime(bars[i].date, isIntraday);
    upper.push({ time, value: Number(up.toFixed(4)) });
    lower.push({ time, value: Number(Math.max(0.0001, lo).toFixed(4)) });
  }
  return { upper, lower };
}

function computeTailSmaPoint(bars: Bar[], windowSize: number, isIntraday: boolean): LineData<Time> | null {
  if (bars.length < windowSize) return null;
  const values = smaSeries(toCloseSeries(bars), windowSize);
  const value = toFiniteNumber(values[bars.length - 1]);
  if (value === null) return null;
  return {
    time: toChartTime(bars[bars.length - 1].date, isIntraday),
    value: Number(value.toFixed(4)),
  };
}

/**
 * 指标读数快照：全部来自 @/lib/indicators（后端同口径），取"最后一根 K 线"的值。
 * 预热不足时返回 null（界面显示「—」），绝不用 0 / 50 / 简单均值凑一个数字。
 */
function computeOscillatorSnapshot(bars: Bar[]) {
  const n = bars.length;
  if (n < 15) return null;
  const closes = toCloseSeries(bars);
  const rsi = rsiSeries(closes, 14);
  const atr = atrSeries(bars, 14);
  const macd = macdSeries(closes, 12, 26, 9);
  const kdj = kdjSeries(bars, 9, 3, 3);
  const atLast = (series: (number | null)[]) => toFiniteNumber(series[n - 1]);
  return {
    rsi14: atLast(rsi),
    atr14: atLast(atr),
    macd: atLast(macd.dif),
    signal: atLast(macd.dea),
    hist: atLast(macd.hist),
    kVal: atLast(kdj.k),
    dVal: atLast(kdj.d),
    jVal: atLast(kdj.j),
  };
}

function computeSafeBottomMargin(minLow: number, maxHigh: number, topMargin = 0.08, defaultBottom = 0.22): number {
  if (!Number.isFinite(minLow) || !Number.isFinite(maxHigh) || minLow < 0 || maxHigh <= minLow) {
    return defaultBottom;
  }
  // Ensure price at bottom edge of chart stays >= 0:
  // axisBottom = minLow - (bottom / (1 - top - bottom)) * (maxHigh - minLow) >= 0
  // <=> bottom <= (minLow / maxHigh) * (1 - top)
  const maxSafeBottom = (minLow / maxHigh) * (1 - topMargin) * 0.88;
  return Math.max(0.02, Math.min(defaultBottom, Number(maxSafeBottom.toFixed(4))));
}

function clampNonNegativeAutoscale(
  original: () => { priceRange?: { minValue: number; maxValue: number }; margins?: { above: number; below: number } } | null,
) {
  const res = original();
  if (!res?.priceRange) return res;
  const rawMin = res.priceRange.minValue;
  const rawMax = res.priceRange.maxValue;
  if (!Number.isFinite(rawMin) || !Number.isFinite(rawMax)) return res;
  const safeMin = Math.max(0, rawMin);
  const safeMax = Math.max(safeMin + 0.01, safeMin * 1.005, rawMax);
  return {
    ...res,
    priceRange: { minValue: safeMin, maxValue: safeMax },
  };
}

function fmtVol(v: number): string {
  if (!Number.isFinite(v) || v <= 0) return "—";
  if (v >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return String(Math.round(v));
}

export function CandlestickChart({
  bars,
  symbol,
  currency = "USD",
  intervalLabel = "日线",
  height = 380,
  replayMode = false,
  replayCutoffLabel = null,
  linkedCrosshairTime = null,
  srLevels = [],
  signalMarkers = [],
  onCrosshairTimeChange,
  onRequestMoreHistory,
}: {
  bars: Bar[];
  symbol?: string;
  currency?: string | null;
  intervalLabel?: string;
  height?: number;
  replayMode?: boolean;
  replayCutoffLabel?: string | null;
  linkedCrosshairTime?: Time | null;
  /** PO3 结构位（来自真实 K 线）；只画最近的几条，不改变图表布局。 */
  srLevels?: ChartSrLine[];
  signalMarkers?: ChartSignalMarker[];
  onCrosshairTimeChange?: (time: Time | null) => void;
  onRequestMoreHistory?: (requestedWindowBars: number) => void;
}) {
  const { isDark, marketColors, marketColorScheme } = usePreferences();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [showMa5, setShowMa5] = useState(true);
  const [showMa20, setShowMa20] = useState(true);
  const [showMa60, setShowMa60] = useState(true);
  const [showEma, setShowEma] = useState(false);
  const [showBoll, setShowBoll] = useState(false);
  const [showOscillators, setShowOscillators] = useState(true);
  const [hover, setHover] = useState<HoverReadout | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [windowLimit, setWindowLimit] = useState<number>(ACTIVE_VIEWPORT_WINDOW);
  const effectiveHeight = fullscreen ? 580 : height;

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  const cleanBars = useMemo(() => {
    const byDate = new Map<string, Bar>();
    // Guard against degraded API envelopes (e.g. {} instead of []) so a bad bars
    // response can never white-screen a page — an empty chart is rendered instead.
    const safeBars: Bar[] = Array.isArray(bars) ? bars : [];
    for (const b of safeBars) {
      if (
        !b ||
        typeof b.date !== "string" ||
        !/^\d{4}-\d{2}-\d{2}/.test(b.date) ||
        !Number.isFinite(b.open) ||
        !Number.isFinite(b.high) ||
        !Number.isFinite(b.low) ||
        !Number.isFinite(b.close) ||
        b.open <= 0 ||
        b.high <= 0 ||
        b.low <= 0 ||
        b.close <= 0
      ) {
        continue;
      }
      byDate.set(b.date, b);
    }
    return Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
  }, [bars]);

  const windowSlice = useMemo(
    () => sliceActiveChartWindow(cleanBars, windowLimit, MAX_PAN_HISTORY_WINDOW),
    [cleanBars, windowLimit],
  );
  const visibleBars = windowSlice.visibleBars;
  const isIntraday = useMemo(
    () =>
      visibleBars.some((b) => typeof b.date === "string" && (b.date.includes("T") || b.date.includes(" "))),
    [visibleBars],
  );
  const oscillators = useMemo(() => computeOscillatorSnapshot(visibleBars), [visibleBars]);

  // Reset active window size back to 2,000 bars when switching symbol/dataset
  const datasetAnchor = cleanBars[0]?.date || "";
  useEffect(() => {
    setWindowLimit(ACTIVE_VIEWPORT_WINDOW);
  }, [symbol, datasetAnchor]);

  const latestReadout = useMemo<HoverReadout | null>(() => {
    if (!visibleBars.length) return null;
    const last = visibleBars[visibleBars.length - 1];
    const prev = visibleBars.length >= 2 ? visibleBars[visibleBars.length - 2] : null;
    const chg = prev && prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : null;
    return {
      date: last.date,
      open: last.open,
      high: last.high,
      low: last.low,
      close: last.close,
      volume: Number.isFinite(last.volume) ? last.volume : 0,
      changePct: chg,
    };
  }, [visibleBars]);

  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const ma5Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma20Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma60Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ema12Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ema26Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const bollUpRef = useRef<ISeriesApi<"Line"> | null>(null);
  const bollLoRef = useRef<ISeriesApi<"Line"> | null>(null);
  const renderedBarsRef = useRef<Bar[]>([]);
  const srLinesRef = useRef<IPriceLine[]>([]);
  const [chartGeneration, setChartGeneration] = useState(0);
  const barMapRef = useRef<Map<string, { bar: Bar; prev: Bar | null }>>(new Map());
  const isIntradayRef = useRef(isIntraday);
  isIntradayRef.current = isIntraday;
  const windowSliceRef = useRef(windowSlice);
  windowSliceRef.current = windowSlice;
  const onCrosshairRef = useRef(onCrosshairTimeChange);
  onCrosshairRef.current = onCrosshairTimeChange;
  const onMoreHistoryRef = useRef(onRequestMoreHistory);
  onMoreHistoryRef.current = onRequestMoreHistory;
  const isExternalCrosshairRef = useRef(false);

  const renderedSignalMarkers = useMemo<SeriesMarker<Time>[]>(() => {
    const barTimes = new Set(
      visibleBars.map((bar) => String(toChartTime(bar.date, isIntraday))),
    );
    const deduped = new Map<string, SeriesMarker<Time>>();
    for (const marker of signalMarkers) {
      if (!marker || typeof marker.bar_date !== "string") continue;
      const time = toChartTime(marker.bar_date, isIntraday);
      const key = String(time);
      if (!barTimes.has(key) || deduped.has(key)) continue;
      const isRisk = String(marker.direction).toUpperCase() === "EXIT_RISK";
      deduped.set(key, {
        time,
        position: isRisk ? "aboveBar" : "belowBar",
        color: isRisk ? marketColors.down : marketColors.up,
        shape: isRisk ? "arrowDown" : "arrowUp",
        text: String(marker.label || (isRisk ? "风险" : "信号")).slice(0, 24),
        size: 1,
      });
    }
    return Array.from(deduped.values()).sort((a, b) =>
      typeof a.time === "number" && typeof b.time === "number"
        ? a.time - b.time
        : String(a.time).localeCompare(String(b.time)),
    );
  }, [visibleBars, isIntraday, signalMarkers, marketColors]);

  // Mount chart instance once per container/height lifecycle (incremental updates preserve chart instance!)
  const hasEnoughBars = visibleBars.length >= 2;
  useEffect(() => {
    const el = containerRef.current;
    if (!el || !hasEnoughBars) return;

    const chart: IChartApi = createChart(el, {
      width: el.clientWidth || 640,
      height: effectiveHeight,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#0C1829" : "#ffffff" },
        textColor: isDark ? "#8BA7C7" : "#64748b",
        fontFamily: "ui-monospace, SFMono-Regular, Consolas, Menlo, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: isDark ? "rgba(62, 102, 146, 0.16)" : "#f1f5f9" },
        horzLines: { color: isDark ? "rgba(62, 102, 146, 0.16)" : "#eef2f6" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2486EC", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2486EC" },
        horzLine: { color: "#2486EC", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2486EC" },
      },
      rightPriceScale: {
        borderColor: isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8",
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
      timeScale: {
        borderColor: isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8",
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: 4,
      },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: marketColors.up,
      downColor: marketColors.down,
      borderUpColor: marketColors.up,
      borderDownColor: marketColors.down,
      wickUpColor: marketColors.up,
      wickDownColor: marketColors.down,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    candleSeriesRef.current = candleSeries;

    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
      priceLineVisible: false,
      lastValueVisible: false,
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    volSeriesRef.current = volSeries;

    const ma5 = chart.addLineSeries({
      color: "#2486EC",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa5,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    ma5Ref.current = ma5;

    const ma20 = chart.addLineSeries({
      color: "#d97706",
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa20,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    ma20Ref.current = ma20;

    const ma60 = chart.addLineSeries({
      color: "#64748b",
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa60,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    ma60Ref.current = ma60;

    const ema12 = chart.addLineSeries({
      color: "#0ea5e9",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showEma,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    ema12Ref.current = ema12;

    const ema26 = chart.addLineSeries({
      color: "#8b5cf6",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showEma,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    ema26Ref.current = ema26;

    const bollUp = chart.addLineSeries({
      color: "rgba(36, 134, 236, 0.55)",
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showBoll,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    bollUpRef.current = bollUp;

    const bollLo = chart.addLineSeries({
      color: "rgba(36, 134, 236, 0.55)",
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showBoll,
      autoscaleInfoProvider: clampNonNegativeAutoscale,
    });
    bollLoRef.current = bollLo;

    // 10,000-bar historical pan lazy-loading + dynamic non-negative Y-axis margin guard
    let lastBottomMargin = 0.22;
    const syncSafeScaleMargin = (fromIdx: number, toIdx: number) => {
      const seriesBars = renderedBarsRef.current;
      if (seriesBars.length < 2) return;
      const start = Math.max(0, Math.floor(fromIdx));
      const end = Math.min(seriesBars.length - 1, Math.ceil(toIdx));
      if (end < start) return;
      let minLow = Infinity;
      let maxHigh = -Infinity;
      for (let i = start; i <= end; i += 1) {
        const b = seriesBars[i];
        if (b.low < minLow) minLow = b.low;
        if (b.high > maxHigh) maxHigh = b.high;
      }
      if (!Number.isFinite(minLow) || !Number.isFinite(maxHigh) || minLow < 0) return;
      const nextBottom = computeSafeBottomMargin(minLow, maxHigh, 0.08, 0.22);
      if (Math.abs(nextBottom - lastBottomMargin) >= 0.005) {
        lastBottomMargin = nextBottom;
        chart.priceScale("right").applyOptions({
          scaleMargins: { top: 0.08, bottom: nextBottom },
        });
      }
    };

    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (!range) return;
      syncSafeScaleMargin(range.from, range.to);
      const snap = windowSliceRef.current;
      if (range.from < LEFT_PAN_TRIGGER_THRESHOLD && snap.hasOlderHistory) {
        setWindowLimit((prev) => {
          const next = computeNextExpandedWindowSize(
            prev,
            snap.totalAvailable,
            1000,
            MAX_PAN_HISTORY_WINDOW,
          );
          if (next > prev) {
            onMoreHistoryRef.current?.(next);
          }
          return next;
        });
      }
    });

    chart.subscribeCrosshairMove((param) => {
      if (param.time === undefined || param.time === null) {
        setHover(null);
        if (!isExternalCrosshairRef.current) {
          onCrosshairRef.current?.(null);
        }
        return;
      }
      if (!isExternalCrosshairRef.current) {
        onCrosshairRef.current?.(param.time);
      }
      const entry = barMapRef.current.get(String(param.time));
      if (!entry) {
        setHover(null);
        return;
      }
      const { bar, prev } = entry;
      const chg = prev && prev.close > 0 ? ((bar.close - prev.close) / prev.close) * 100 : null;
      setHover({
        date: formatHoverDate(bar.date, isIntradayRef.current),
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
        volume: Number.isFinite(bar.volume) ? bar.volume : 0,
        changePct: chg,
      });
    });

    let resizeRaf = 0;
    const ro = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect?.width;
      if (!width || width <= 0) return;
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      resizeRaf = window.requestAnimationFrame(() => {
        chart.applyOptions({ width: Math.floor(width) });
      });
    });
    ro.observe(el);

    setChartGeneration((value) => value + 1);

    return () => {
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      ro.disconnect();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volSeriesRef.current = null;
      ma5Ref.current = null;
      ma20Ref.current = null;
      ma60Ref.current = null;
      ema12Ref.current = null;
      ema26Ref.current = null;
      bollUpRef.current = null;
      bollLoRef.current = null;
      renderedBarsRef.current = [];
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasEnoughBars, effectiveHeight, isIntraday]);

  // PO3 结构位：画成价格线（canvas 内），不新增 DOM、不改变布局与像素基线。
  // 依赖 chartGeneration：主题/高度切换会重建图表，重建后需要把线补回去。
  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    for (const line of srLinesRef.current) {
      try {
        series.removePriceLine(line);
      } catch {
        // chart 已被重建/销毁，旧句柄失效即可
      }
    }
    srLinesRef.current = [];
    for (const level of srLevels) {
      if (!Number.isFinite(level.price) || level.price <= 0) continue;
      try {
        srLinesRef.current.push(
          series.createPriceLine({
            price: level.price,
            color: level.color,
            lineWidth: level.lineWidth,
            lineStyle: level.lineStyle,
            axisLabelVisible: true,
            title: level.title,
          }),
        );
      } catch {
        // 单条线绘制失败不影响图表
      }
    }
  }, [srLevels, chartGeneration]);

  // Incremental series.update() on live bar tick/append vs full setData() on symbol/window reset
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volSeries = volSeriesRef.current;
    if (!chart || !candleSeries || !volSeries || visibleBars.length < 2) return;

    const nextMap = new Map<string, { bar: Bar; prev: Bar | null }>();
    visibleBars.forEach((b, i) => {
      const tKey = String(toChartTime(b.date, isIntraday));
      nextMap.set(tKey, { bar: b, prev: i > 0 ? visibleBars[i - 1] : null });
    });
    barMapRef.current = nextMap;

    const diff = classifyBarSeriesDiff(renderedBarsRef.current, visibleBars, (b) => b.date);
    if (diff.mode === "noop") return;

    if (diff.mode === "update_tail") {
      const tail = visibleBars[diff.tailIndex];
      const tTail = toChartTime(tail.date, isIntraday);
      candleSeries.update({
        time: tTail,
        open: tail.open,
        high: tail.high,
        low: tail.low,
        close: tail.close,
      });
      volSeries.update({
        time: tTail,
        value: Number.isFinite(tail.volume) && tail.volume > 0 ? tail.volume : 0,
        color: tail.close >= tail.open ? marketColors.upAlpha : marketColors.downAlpha,
      });
      const ma5Pt = computeTailSmaPoint(visibleBars, 5, isIntraday);
      if (ma5Pt && ma5Ref.current) ma5Ref.current.update(ma5Pt);
      const ma20Pt = computeTailSmaPoint(visibleBars, 20, isIntraday);
      if (ma20Pt && ma20Ref.current) ma20Ref.current.update(ma20Pt);
      const ma60Pt = computeTailSmaPoint(visibleBars, 60, isIntraday);
      if (ma60Pt && ma60Ref.current) ma60Ref.current.update(ma60Pt);
      renderedBarsRef.current = visibleBars;
      return;
    }

    const candleData: CandlestickData<Time>[] = visibleBars.map((b) => ({
      time: toChartTime(b.date, isIntraday),
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }));
    candleSeries.setData(candleData);

    const volData: HistogramData<Time>[] = visibleBars.map((b) => ({
      time: toChartTime(b.date, isIntraday),
      value: Number.isFinite(b.volume) && b.volume > 0 ? b.volume : 0,
      color: b.close >= b.open ? marketColors.upAlpha : marketColors.downAlpha,
    }));
    volSeries.setData(volData);

    ma5Ref.current?.setData(computeSma(visibleBars, 5, isIntraday));
    ma20Ref.current?.setData(computeSma(visibleBars, 20, isIntraday));
    ma60Ref.current?.setData(computeSma(visibleBars, 60, isIntraday));
    ema12Ref.current?.setData(computeEma(visibleBars, 12, isIntraday));
    ema26Ref.current?.setData(computeEma(visibleBars, 26, isIntraday));
    const boll = computeBollinger(visibleBars, 20, 2, isIntraday);
    bollUpRef.current?.setData(boll.upper);
    bollLoRef.current?.setData(boll.lower);

    renderedBarsRef.current = visibleBars;
    // Pre-clamp Y-axis bottom margin on full dataset load so extreme drawdowns (e.g. SOXL) never show negative ticks
    let minLow = Infinity;
    let maxHigh = -Infinity;
    for (const b of visibleBars) {
      if (b.low < minLow) minLow = b.low;
      if (b.high > maxHigh) maxHigh = b.high;
    }
    if (Number.isFinite(minLow) && Number.isFinite(maxHigh) && minLow >= 0) {
      const safeBottom = computeSafeBottomMargin(minLow, maxHigh, 0.08, 0.22);
      chart.priceScale("right").applyOptions({
        scaleMargins: { top: 0.08, bottom: safeBottom },
      });
    }
    chart.timeScale().fitContent();
  }, [visibleBars, marketColors, isIntraday]);

  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    if (!candleSeries) return;
    candleSeries.setMarkers(renderedSignalMarkers);
  }, [renderedSignalMarkers, chartGeneration]);

  // Linked MTF external crosshair synchronization
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    if (!chart || !candleSeries) return;
    isExternalCrosshairRef.current = true;
    try {
      if (linkedCrosshairTime === null || linkedCrosshairTime === undefined) {
        chart.clearCrosshairPosition();
      } else {
        const entry = barMapRef.current.get(String(linkedCrosshairTime));
        if (entry) {
          chart.setCrosshairPosition(entry.bar.close, entry.bar.date as Time, candleSeries);
        }
      }
    } catch {
      /* ignore out-of-range crosshair sync */
    } finally {
      isExternalCrosshairRef.current = false;
    }
  }, [linkedCrosshairTime]);

  useEffect(() => {
    chartRef.current?.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#0C1829" : "#ffffff" },
        textColor: isDark ? "#8BA7C7" : "#64748b",
      },
      grid: {
        vertLines: { color: isDark ? "rgba(62, 102, 146, 0.16)" : "#f1f5f9" },
        horzLines: { color: isDark ? "rgba(62, 102, 146, 0.16)" : "#eef2f6" },
      },
      rightPriceScale: {
        borderColor: isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8",
      },
      timeScale: {
        borderColor: isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8",
      },
    });
    candleSeriesRef.current?.applyOptions({
      upColor: marketColors.up,
      downColor: marketColors.down,
      borderUpColor: marketColors.up,
      borderDownColor: marketColors.down,
      wickUpColor: marketColors.up,
      wickDownColor: marketColors.down,
    });
    if (volSeriesRef.current && renderedBarsRef.current.length >= 2) {
      volSeriesRef.current.setData(
        renderedBarsRef.current.map((b) => ({
          time: toChartTime(b.date, isIntradayRef.current),
          value: Number.isFinite(b.volume) && b.volume > 0 ? b.volume : 0,
          color: b.close >= b.open ? marketColors.upAlpha : marketColors.downAlpha,
        })),
      );
    }
  }, [isDark, marketColors]);

  useEffect(() => {
    ma5Ref.current?.applyOptions({ visible: showMa5 });
  }, [showMa5]);
  useEffect(() => {
    ma20Ref.current?.applyOptions({ visible: showMa20 });
  }, [showMa20]);
  useEffect(() => {
    ma60Ref.current?.applyOptions({ visible: showMa60 });
  }, [showMa60]);
  useEffect(() => {
    ema12Ref.current?.applyOptions({ visible: showEma });
    ema26Ref.current?.applyOptions({ visible: showEma });
  }, [showEma]);
  useEffect(() => {
    bollUpRef.current?.applyOptions({ visible: showBoll });
    bollLoRef.current?.applyOptions({ visible: showBoll });
  }, [showBoll]);

  if (cleanBars.length < 2) {
    return (
      <EmptyBlock
        title="历史 K 线样本不足"
        description="需要至少 2 根有效 OHLC 日线才能绘制交互 K 线图，不构造合成行情。"
      />
    );
  }

  const active = hover || latestReadout;
  const desktopBridge = getDesktopBridge();

  return (
    <div
      className={clsx(
        fullscreen &&
          "fixed inset-3 z-50 flex flex-col justify-between rounded-card border border-lineStrong bg-panelSolid p-4 shadow-2xl",
      )}
      onMouseLeave={() => setHover(null)}
    >
      {replayMode ? (
        <div
          role="status"
          className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-control border border-caution/45 bg-cautionSoft/45 px-2.5 py-1.5 text-nano text-ink"
        >
          <span className="inline-flex items-center gap-1.5 font-semibold">
            <Lock className="h-3.5 w-3.5 text-caution" aria-hidden />
            回放态已自动锁定实盘下单操作
            {replayCutoffLabel ? `（截点 ${replayCutoffLabel}）` : ""}
          </span>
          <Pill tone="caution">历史回放模式</Pill>
        </div>
      ) : null}

      {/* Interactive OHLCV Readout & MA Toggles — compact single-line OHLCV never orphans Volume onto line 2 */}
      <div className="mb-2 flex flex-col gap-1.5 border-b border-line/70 pb-2 text-micro">
        {active ? (
          <div className="flex flex-nowrap items-center gap-x-2.5 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <Badge tone="neutral" className="shrink-0">
              {intervalLabel}
            </Badge>
            <span className="num shrink-0 font-semibold text-ink">{active.date}</span>
            <span className="shrink-0 text-muted">
              开 <strong className="num text-inkSoft">{fmtMoney(active.open, 2, currency)}</strong>
            </span>
            <span className="shrink-0 text-muted">
              高 <strong className="num text-up">{fmtMoney(active.high, 2, currency)}</strong>
            </span>
            <span className="shrink-0 text-muted">
              低 <strong className="num text-down">{fmtMoney(active.low, 2, currency)}</strong>
            </span>
            <span className="shrink-0 text-muted">
              收 <strong className="num text-ink">{fmtMoney(active.close, 2, currency)}</strong>
            </span>
            {active.changePct !== null ? (
              <span
                className={clsx(
                  "num shrink-0 font-medium",
                  active.changePct >= 0 ? "text-up" : "text-down",
                )}
              >
                {fmtPct(active.changePct)}
              </span>
            ) : null}
            <span className="shrink-0 text-muted">
              量 <strong className="num text-inkSoft">{fmtVol(active.volume)}</strong>
            </span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-1.5">
          <div className="flex flex-wrap items-center gap-1">
            {[
              { label: "MA5", active: showMa5, toggle: () => setShowMa5((v) => !v), color: "bg-accent" },
              { label: "MA20", active: showMa20, toggle: () => setShowMa20((v) => !v), color: "bg-[#d97706]" },
              { label: "MA60", active: showMa60, toggle: () => setShowMa60((v) => !v), color: "bg-[#64748b]" },
              { label: "EMA", active: showEma, toggle: () => setShowEma((v) => !v), color: "bg-[#0ea5e9]" },
              { label: "BOLL", active: showBoll, toggle: () => setShowBoll((v) => !v), color: "bg-accent/70" },
              { label: "副图指标", active: showOscillators, toggle: () => setShowOscillators((v) => !v), color: "bg-positive" },
            ].map((m) => (
              <button
                key={m.label}
                type="button"
                aria-pressed={m.active}
                onClick={m.toggle}
                className={clsx(
                  "pressable inline-flex items-center gap-1 whitespace-nowrap rounded-pill border px-2 py-0.5 text-nano font-medium",
                  m.active
                    ? "border-lineStrong bg-panelSolid text-ink shadow-sm"
                    : "border-transparent bg-panelAlt text-mutedSoft hover:text-inkSoft",
                )}
              >
                <span className={clsx("h-1.5 w-1.5 rounded-full", m.color)} aria-hidden />
                {m.label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1">
            {symbol && desktopBridge ? (
              <button
                type="button"
                onClick={() => void desktopBridge.openSecondaryChartWindow(symbol, intervalLabel)}
                className="pressable inline-flex items-center gap-1 whitespace-nowrap rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
                title="在桌面端独立副屏图表窗口打开"
              >
                <ExternalLink className="h-3 w-3" aria-hidden />
                副屏窗口
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => chartRef.current?.timeScale().fitContent()}
              className="pressable whitespace-nowrap rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
              title="恢复默认缩放视野"
            >
              重置视野
            </button>
            <button
              type="button"
              onClick={() => setFullscreen((v) => !v)}
              className="pressable inline-flex items-center gap-1 whitespace-nowrap rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
              title={fullscreen ? "退出全屏（Esc）" : "全屏放大 K 线图"}
            >
              {fullscreen ? <Minimize2 className="h-3 w-3" aria-hidden /> : <Maximize2 className="h-3 w-3" aria-hidden />}
              {fullscreen ? "退出全屏" : "全屏"}
            </button>
          </div>
        </div>
      </div>

      <div
        ref={containerRef}
        className="w-full overflow-hidden rounded-control"
        style={{ height: effectiveHeight }}
        aria-label="交互式 K 线与成交量图"
      />

      {showOscillators && oscillators ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-subcard border border-line/70 bg-panelAlt/45 px-3 py-1.5 text-nano">
          <span className="font-medium text-muted">技术指标</span>
          <span className="num text-inkSoft">
            RSI(14){" "}
            <strong
              className={
                oscillators.rsi14 === null
                  ? "text-ink"
                  : oscillators.rsi14 >= 70
                    ? "text-down"
                    : oscillators.rsi14 <= 30
                      ? "text-up"
                      : "text-ink"
              }
            >
              {fmtNumber(oscillators.rsi14, 1)}
            </strong>
          </span>
          {oscillators.macd !== null && oscillators.signal !== null && oscillators.hist !== null ? (
            <span className="num text-inkSoft">
              MACD{" "}
              <strong className={oscillators.hist >= 0 ? "text-up" : "text-down"}>
                {oscillators.macd >= 0 ? "+" : ""}
                {fmtNumber(oscillators.macd, 2)}
              </strong>
              <span className="ml-1 text-muted">
                / DEA {fmtNumber(oscillators.signal, 2)} / 柱 {fmtNumber(oscillators.hist, 2)}
              </span>
            </span>
          ) : null}
          <span className="num text-inkSoft">
            KDJ{" "}
            <strong className="text-ink">
              {fmtNumber(oscillators.kVal, 0)} / {fmtNumber(oscillators.dVal, 0)} / {fmtNumber(oscillators.jVal, 0)}
            </strong>
          </span>
          <span className="num text-inkSoft">
            ATR(14) <strong className="text-ink">{fmtMoney(oscillators.atr14, 2, currency)}</strong>
          </span>
        </div>
      ) : null}

      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
        <span>
          支持拖拽平移与滚轮缩放 · {marketColorScheme === "cn" ? "红涨绿跌" : "绿涨红跌"}
        </span>
        <span className="num">
          共 {fmtNumber(cleanBars.length, 0)} 根 {intervalLabel} K 线
        </span>
      </div>
    </div>
  );
}
