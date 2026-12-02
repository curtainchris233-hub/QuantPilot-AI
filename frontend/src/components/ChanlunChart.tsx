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
  type ISeriesApi,
  type LineData,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import clsx from "clsx";
import { ExternalLink, Link2, Lock, Maximize2, Minimize2 } from "lucide-react";
import {
  getDesktopBridge,
  type ChanlunBar,
  type ChanlunFractal,
  type ChanlunPendingSignal,
  type ChanlunSegment,
  type ChanlunSignal,
  type ChanlunStroke,
  type ChanlunZhongshu,
  type EngineFormalSignalItem,
  type EngineIndicatorPreviewResponse,
  type GhostBar,
  type StructuralPlan,
} from "@/lib/api";
import {
  LEFT_PAN_TRIGGER_THRESHOLD,
  classifyBarSeriesDiff,
  computeNextExpandedWindowSize,
  sliceActiveChartWindow,
} from "@/lib/chartWindow";
import { Badge, EmptyBlock, Pill, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";
import { usePreferences } from "@/lib/preferences";

const ACTIVE_VIEWPORT_WINDOW = 2000;
const MAX_PAN_HISTORY_WINDOW = 10000;

export type ChanlunLayerToggles = {
  fractals: boolean;
  strokes: boolean;
  segments: boolean;
  zhongshu: boolean;
  signals: boolean;
  planZones: boolean;
  pending: boolean;
};

export type ChartIndicatorOverlay = Pick<
  EngineIndicatorPreviewResponse,
  "symbol" | "name_zh" | "code_hash" | "bar_dates" | "plots" | "signals"
>;

type HoverBarInfo = {
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  dif: number;
  dea: number;
  macd_hist: number;
  changePct: number | null;
};

function toChartTime(t: string | number): Time {
  return t as Time;
}

function compareChartTime(a: Time, b: Time): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
}

export function ChanlunChart({
  bars,
  symbol,
  ghostFutureBars = [],
  fractals,
  strokes,
  segments,
  zhongshu,
  signals,
  pending = [],
  plan,
  layers,
  currency = "USD",
  intervalLabel = "日线",
  isIntraday = false,
  height = 410,
  replayMode = false,
  replayCutoffLabel = null,
  linkedCrosshairTime = null,
  onCrosshairTimeChange,
  indicatorOverlay = null,
  ledgerSignals = [],
}: {
  bars: ChanlunBar[];
  symbol?: string;
  ghostFutureBars?: GhostBar[];
  fractals: ChanlunFractal[];
  strokes: ChanlunStroke[];
  segments: ChanlunSegment[];
  zhongshu: ChanlunZhongshu[];
  signals: ChanlunSignal[];
  pending?: ChanlunPendingSignal[];
  plan: StructuralPlan;
  layers: ChanlunLayerToggles;
  currency?: string | null;
  intervalLabel?: string;
  isIntraday?: boolean;
  height?: number;
  replayMode?: boolean;
  replayCutoffLabel?: string | null;
  linkedCrosshairTime?: Time | null;
  onCrosshairTimeChange?: (time: Time | null) => void;
  indicatorOverlay?: ChartIndicatorOverlay | null;
  ledgerSignals?: EngineFormalSignalItem[];
}) {
  const { isDark, marketColors } = usePreferences();
  const mainWrapRef = useRef<HTMLDivElement | null>(null);
  const mainContainerRef = useRef<HTMLDivElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const macdContainerRef = useRef<HTMLDivElement | null>(null);
  const mainChartRef = useRef<IChartApi | null>(null);
  const macdChartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const macdHistSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const difSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const deaSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const savedRangeRef = useRef<{ from: number; to: number } | null>(null);
  const prevBarsSigRef = useRef<string>("");
  const renderedBarsRef = useRef<ChanlunBar[]>([]);
  const barMapRef = useRef<Map<string, { bar: ChanlunBar; prev: ChanlunBar | null }>>(new Map());
  const isExternalCrosshairRef = useRef(false);

  const [hover, setHover] = useState<HoverBarInfo | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [windowLimit, setWindowLimit] = useState<number>(ACTIVE_VIEWPORT_WINDOW);
  const [subPaneMode, setSubPaneMode] = useState<"macd" | "indicator">("macd");
  const effectiveHeight = fullscreen ? 540 : height;

  // Hard symbol-identity guard (Manual §14.1): never render a previous asset's indicator or signal overlay
  const normChartSym = (symbol || "").trim().toUpperCase();
  const matchedIndicator = useMemo(() => {
    if (!indicatorOverlay) return null;
    if (normChartSym && indicatorOverlay.symbol.trim().toUpperCase() !== normChartSym) {
      return null;
    }
    return indicatorOverlay;
  }, [indicatorOverlay, normChartSym]);

  const matchedLedgerSignals = useMemo(() => {
    if (!ledgerSignals || ledgerSignals.length === 0) return [];
    return ledgerSignals.filter(
      (s) => !normChartSym || s.symbol.trim().toUpperCase() === normChartSym,
    );
  }, [ledgerSignals, normChartSym]);

  const mainOverlayPlots = useMemo(
    () => (matchedIndicator?.plots || []).filter((p) => p.overlay !== false),
    [matchedIndicator],
  );
  const subPanePlots = useMemo(
    () => (matchedIndicator?.plots || []).filter((p) => p.overlay === false),
    [matchedIndicator],
  );

  useEffect(() => {
    if (subPanePlots.length > 0 && mainOverlayPlots.length === 0) {
      setSubPaneMode("indicator");
    } else if (subPanePlots.length === 0) {
      setSubPaneMode("macd");
    }
  }, [matchedIndicator?.code_hash, subPanePlots.length, mainOverlayPlots.length]);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  const windowSlice = useMemo(
    () => sliceActiveChartWindow(bars, windowLimit, MAX_PAN_HISTORY_WINDOW),
    [bars, windowLimit],
  );
  const visibleBars = windowSlice.visibleBars;
  const windowSliceRef = useRef(windowSlice);
  windowSliceRef.current = windowSlice;

  const onCrosshairRef = useRef(onCrosshairTimeChange);
  onCrosshairRef.current = onCrosshairTimeChange;

  const anchorTime = bars[0]?.time ?? "";
  useEffect(() => {
    setWindowLimit(ACTIVE_VIEWPORT_WINDOW);
  }, [symbol, intervalLabel, anchorTime]);

  const latestReadout = useMemo<HoverBarInfo | null>(() => {
    if (!visibleBars.length) return null;
    const last = visibleBars[visibleBars.length - 1];
    const prev = visibleBars.length >= 2 ? visibleBars[visibleBars.length - 2] : null;
    const chg = prev && prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : null;
    return {
      label: last.label,
      open: last.open,
      high: last.high,
      low: last.low,
      close: last.close,
      dif: last.dif,
      dea: last.dea,
      macd_hist: last.macd_hist,
      changePct: chg,
    };
  }, [visibleBars]);

  // Structural signature excludes tail-only OHLCV tick changes so live bar updates use series.update()
  const overlayStructureSig = useMemo(
    () =>
      JSON.stringify({
        g: ghostFutureBars.length,
        f: fractals.length,
        st: strokes.length,
        sg: segments.length,
        z: zhongshu.length,
        si: signals.length,
        p: pending.length,
        sl: plan.stop_loss,
        t1: plan.target_1,
        t2: plan.target_2,
        ez: plan.entry_zone,
        layers,
        isIntraday,
        isDark,
        effectiveHeight,
        windowStart: windowSlice.windowStartIndex,
        indHash: matchedIndicator?.code_hash ?? null,
        indBars: matchedIndicator?.bar_dates?.length ?? 0,
        indSigCount: matchedIndicator?.signals?.length ?? 0,
        ledgerSigs: matchedLedgerSignals.map((s) => `${s.signal_uid}:${s.opportunity_status}`).join(","),
        subPaneMode,
      }),
    [
      ghostFutureBars.length,
      fractals.length,
      strokes.length,
      segments.length,
      zhongshu.length,
      signals.length,
      pending.length,
      plan.stop_loss,
      plan.target_1,
      plan.target_2,
      plan.entry_zone,
      layers,
      isIntraday,
      isDark,
      effectiveHeight,
      windowSlice.windowStartIndex,
      matchedIndicator,
      matchedLedgerSignals,
      subPaneMode,
    ],
  );
  const prevOverlaySigRef = useRef<string>("");

  useEffect(() => {
    const mainEl = mainContainerRef.current;
    const macdEl = macdContainerRef.current;
    const canvasEl = overlayCanvasRef.current;
    const wrapEl = mainWrapRef.current;
    if (!mainEl || !macdEl || !canvasEl || !wrapEl || visibleBars.length < 5) return;

    // Fast path: if only the latest bar's OHLCV/MACD updated and structural layers are unchanged,
    // use incremental series.update() without tearing down the WebGL/canvas chart instances.
    const diff = classifyBarSeriesDiff(renderedBarsRef.current, visibleBars, (b) => String(b.time));
    if (
      mainChartRef.current &&
      candleSeriesRef.current &&
      volSeriesRef.current &&
      macdHistSeriesRef.current &&
      difSeriesRef.current &&
      deaSeriesRef.current &&
      !matchedIndicator &&
      subPaneMode === "macd" &&
      prevOverlaySigRef.current === overlayStructureSig &&
      ghostFutureBars.length === 0 &&
      diff.mode === "update_tail"
    ) {
      const tail = visibleBars[diff.tailIndex];
      const t = toChartTime(tail.time);
      candleSeriesRef.current.update({
        time: t,
        open: tail.open,
        high: tail.high,
        low: tail.low,
        close: tail.close,
      });
      volSeriesRef.current.update({
        time: t,
        value: tail.volume > 0 ? tail.volume : 0,
        color: tail.close >= tail.open ? "rgba(4, 120, 87, 0.24)" : "rgba(185, 28, 28, 0.24)",
      });
      macdHistSeriesRef.current.update({
        time: t,
        value: tail.macd_hist,
        color:
          tail.macd_hist >= 0
            ? "rgba(19, 131, 79, 0.72)"
            : "rgba(215, 68, 89, 0.72)",
      });
      difSeriesRef.current.update({ time: t, value: tail.dif });
      deaSeriesRef.current.update({ time: t, value: tail.dea });
      const nextMap = new Map<string, { bar: ChanlunBar; prev: ChanlunBar | null }>();
      visibleBars.forEach((b, i) => {
        nextMap.set(String(b.time), { bar: b, prev: i > 0 ? visibleBars[i - 1] : null });
      });
      barMapRef.current = nextMap;
      renderedBarsRef.current = visibleBars;
      return;
    }

    // Tear down any previous instances before full structural rebuild
    if (mainChartRef.current) {
      mainChartRef.current.remove();
      mainChartRef.current = null;
    }
    if (macdChartRef.current) {
      macdChartRef.current.remove();
      macdChartRef.current = null;
    }

    const initialWidth = wrapEl.clientWidth || 720;
    const borderCol = isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8";
    const gridVert = isDark ? "rgba(62, 102, 146, 0.15)" : "#EEF5FC";
    const gridHorz = isDark ? "rgba(62, 102, 146, 0.15)" : "#EAF2FA";

    // 1. Main K-Line Chart
    const mainChart: IChartApi = createChart(mainEl, {
      width: initialWidth,
      height: effectiveHeight,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#0C1829" : "#ffffff" },
        textColor: isDark ? "#8BA7C7" : "#64748b",
        fontFamily: "ui-monospace, SFMono-Regular, Consolas, Menlo, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: gridVert },
        horzLines: { color: gridHorz },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: "#2486EC",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: "#2486EC",
        },
        horzLine: {
          color: "#2486EC",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: "#2486EC",
        },
      },
      rightPriceScale: {
        borderColor: borderCol,
        scaleMargins: { top: 0.09, bottom: 0.2 },
        minimumWidth: 68,
      },
      timeScale: {
        borderColor: borderCol,
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: 6,
      },
    });

    // 2. Synced Lower MACD Chart
    const macdChart: IChartApi = createChart(macdEl, {
      width: initialWidth,
      height: 116,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#091322" : "#F6FAFE" },
        textColor: isDark ? "#8BA7C7" : "#536C8A",
        fontFamily: "Inter, ui-monospace, SFMono-Regular, Consolas, Menlo, monospace",
        fontSize: 10,
      },
      grid: {
        vertLines: { color: gridVert },
        horzLines: { color: gridHorz },
      },
      rightPriceScale: {
        borderColor: borderCol,
        scaleMargins: { top: 0.15, bottom: 0.15 },
        minimumWidth: 68,
      },
      timeScale: {
        borderColor: borderCol,
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: 6,
      },
    });

    // Candlesticks (visible window + optional ghost future candles when reveal_outcome=true)
    const candleSeries: ISeriesApi<"Candlestick"> = mainChart.addCandlestickSeries({
      upColor: marketColors.up,
      downColor: marketColors.down,
      borderUpColor: marketColors.up,
      borderDownColor: marketColors.down,
      wickUpColor: marketColors.up,
      wickDownColor: marketColors.down,
    });

    const candleData: CandlestickData<Time>[] = [
      ...visibleBars.map((b) => ({
        time: toChartTime(b.time),
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      })),
      ...ghostFutureBars.map((fb) => {
        const up = fb.close >= fb.open;
        const c = up ? marketColors.upAlpha : marketColors.downAlpha;
        return {
          time: toChartTime(fb.time),
          open: fb.open,
          high: fb.high,
          low: fb.low,
          close: fb.close,
          color: c,
          borderColor: c,
          wickColor: c,
        };
      }),
    ];
    candleSeries.setData(candleData);

    // Volume histogram at bottom 18% of main chart
    const volSeries = mainChart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.83, bottom: 0 },
    });
    const volData: HistogramData<Time>[] = [
      ...visibleBars.map((b) => ({
        time: toChartTime(b.time),
        value: b.volume > 0 ? b.volume : 0,
        color: b.close >= b.open ? "rgba(4, 120, 87, 0.24)" : "rgba(185, 28, 28, 0.24)",
      })),
      ...ghostFutureBars.map((fb) => ({
        time: toChartTime(fb.time),
        value: fb.volume > 0 ? fb.volume : 0,
        color: "rgba(148, 163, 184, 0.16)",
      })),
    ];
    volSeries.setData(volData);

    const visibleTimeSet = new Set(visibleBars.map((b) => String(b.time)));

    // Chanlun Confirmed Strokes (实线已确认笔) & Unconfirmed Forming Stroke (虚线生长中笔)
    if (layers.strokes && strokes.length > 0) {
      const confirmedStrokes = strokes.filter(
        (s) => s.confirmed && (visibleTimeSet.has(String(s.start_time)) || visibleTimeSet.has(String(s.end_time))),
      );
      if (confirmedStrokes.length > 0) {
        const strokePts = new Map<string, LineData<Time>>();
        confirmedStrokes.forEach((s, i) => {
          if (i === 0 && visibleTimeSet.has(String(s.start_time))) {
            strokePts.set(String(s.start_time), {
              time: toChartTime(s.start_time),
              value: s.start_price,
            });
          }
          if (visibleTimeSet.has(String(s.end_time))) {
            strokePts.set(String(s.end_time), {
              time: toChartTime(s.end_time),
              value: s.end_price,
            });
          }
        });
        const sortedPts = Array.from(strokePts.values()).sort((a, b) =>
          compareChartTime(a.time, b.time),
        );
        if (sortedPts.length >= 2) {
          const biSeries = mainChart.addLineSeries({
            color: "#2486EC",
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
          });
          biSeries.setData(sortedPts);
        }
      }

      const forming = strokes.find((s) => !s.confirmed);
      if (
        forming &&
        String(forming.start_time) !== String(forming.end_time) &&
        visibleTimeSet.has(String(forming.start_time)) &&
        visibleTimeSet.has(String(forming.end_time))
      ) {
        const formingSeries = mainChart.addLineSeries({
          color: "#D97706",
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        const fPts: LineData<Time>[] = [
          { time: toChartTime(forming.start_time), value: forming.start_price },
          { time: toChartTime(forming.end_time), value: forming.end_price },
        ].sort((a, b) => compareChartTime(a.time, b.time));
        formingSeries.setData(fPts);
      }
    }

    // Chanlun Feature-Sequence Segments (特征序列线段)
    if (layers.segments && segments.length > 0) {
      const segMap = new Map<string, LineData<Time>>();
      segments.forEach((seg, idx) => {
        if (idx === 0 && visibleTimeSet.has(String(seg.start_time))) {
          segMap.set(String(seg.start_time), {
            time: toChartTime(seg.start_time),
            value: seg.start_price,
          });
        }
        if (visibleTimeSet.has(String(seg.end_time))) {
          segMap.set(String(seg.end_time), {
            time: toChartTime(seg.end_time),
            value: seg.end_price,
          });
        }
      });
      const segPts = Array.from(segMap.values()).sort((a, b) =>
        compareChartTime(a.time, b.time),
      );
      if (segPts.length >= 2) {
        const segSeries = mainChart.addLineSeries({
          color: "#1B4DB1",
          lineWidth: 3,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        segSeries.setData(segPts);
      }
    }

    // Price Lines for Structural Plan (Stop Loss, Target 1, Target 2)
    if (layers.planZones) {
      if (plan.stop_loss != null) {
        candleSeries.createPriceLine({
          price: plan.stop_loss,
          color: "#D74459",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: "止损",
        });
      }
      if (plan.target_1 != null) {
        candleSeries.createPriceLine({
          price: plan.target_1,
          color: "#13834F",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: "止盈T1",
        });
      }
      if (plan.target_2 != null) {
        candleSeries.createPriceLine({
          price: plan.target_2,
          color: "#2486EC",
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: "止盈T2",
        });
      }
    }

    // Build exact visible bar timestamp lookup maps for Indicator V2 & V5.3 Ledger Signal alignment
    const byExactLabel = new Map<string, ChanlunBar>();
    const byDatePrefix = new Map<string, ChanlunBar>();
    for (const b of visibleBars) {
      byExactLabel.set(String(b.time), b);
      byExactLabel.set(b.label, b);
      byDatePrefix.set(b.label.slice(0, 10), b);
    }
    const resolveVisibleBarTime = (
      rawKey: string | undefined | null,
      fallbackIdx?: number,
    ): Time | null => {
      if (rawKey) {
        const exact = byExactLabel.get(rawKey);
        if (exact) return toChartTime(exact.time);
        const byDay = byDatePrefix.get(rawKey.slice(0, 10));
        if (byDay) return toChartTime(byDay.time);
      }
      if (
        fallbackIdx !== undefined &&
        (!matchedIndicator?.bar_dates || matchedIndicator.bar_dates.length === 0) &&
        bars[fallbackIdx] &&
        visibleTimeSet.has(String(bars[fallbackIdx].time))
      ) {
        return toChartTime(bars[fallbackIdx].time);
      }
      return null;
    };

    // Unified Engine Indicator V2 Main-Chart Overlay Curves (`overlay !== false`)
    if (mainOverlayPlots.length > 0 && matchedIndicator) {
      for (const plot of mainOverlayPlots) {
        const ptsMap = new Map<string, LineData<Time>>();
        const vals = plot.values || [];
        for (let i = 0; i < vals.length; i += 1) {
          const val = vals[i];
          if (val === null || val === undefined || !Number.isFinite(Number(val))) continue;
          const t = resolveVisibleBarTime(matchedIndicator.bar_dates?.[i], i);
          if (t !== null) {
            ptsMap.set(String(t), { time: t, value: Number(val) });
          }
        }
        const pts = Array.from(ptsMap.values()).sort((a, b) => compareChartTime(a.time, b.time));
        if (pts.length >= 2) {
          const indSeries = mainChart.addLineSeries({
            color: plot.color || "#06b6d4",
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            title: plot.name.slice(0, 14),
          });
          indSeries.setData(pts);
        }
      }
    }

    // Series Markers: Fractals + Chanlun Buy/Sell + Indicator V2 Preview Circles + V5.3 Authoritative signal_uid Arrows
    const markers: SeriesMarker<Time>[] = [];
    const sigTimeSet = new Set(signals.map((s) => String(s.time)));
    const strokePivotTimes = new Set<string>();
    for (const st of strokes) {
      strokePivotTimes.add(String(st.start_time));
      strokePivotTimes.add(String(st.end_time));
    }
    const denseView = visibleBars.length > 80 && strokePivotTimes.size > 0;

    if (layers.fractals) {
      for (const f of fractals) {
        const key = String(f.time);
        if (!visibleTimeSet.has(key)) continue;
        if (layers.signals && sigTimeSet.has(key)) continue;
        if (denseView && !strokePivotTimes.has(key)) continue;
        markers.push({
          time: toChartTime(f.time),
          position: f.type === "TOP" ? "aboveBar" : "belowBar",
          color: f.type === "TOP" ? "#7A93B0" : "#536C8A",
          shape: f.type === "TOP" ? "arrowDown" : "arrowUp",
          text: f.type === "TOP" ? "顶" : "底",
          size: 0.6,
        });
      }
    }

    if (layers.signals) {
      for (const sig of signals) {
        if (!visibleTimeSet.has(String(sig.time))) continue;
        const isBuy = sig.side === "BUY";
        const q = sig.quality_score;
        const markerText = q != null && q >= 75 ? `${sig.code} ★${q}` : sig.code;
        markers.push({
          time: toChartTime(sig.time),
          position: isBuy ? "belowBar" : "aboveBar",
          color: isBuy ? "#13834F" : "#D74459",
          shape: isBuy ? "arrowUp" : "arrowDown",
          text: markerText,
          size: 1.4,
        });
      }
    }

    // Indicator V2 Historical Preview Signals (Manual §14.1: distinct circle shape + cyan/amber + [指标预览] tag)
    if (matchedIndicator?.signals && matchedIndicator.signals.length > 0) {
      for (const isig of matchedIndicator.signals) {
        const t = resolveVisibleBarTime(isig.bar_label, isig.bar_index);
        if (t === null) continue;
        const isBuy = String(isig.signal_type).toUpperCase() === "BUY";
        markers.push({
          time: t,
          position: isBuy ? "belowBar" : "aboveBar",
          color: isBuy ? "#0284c7" : "#d97706",
          shape: "circle",
          text: `[指标预览] ${isig.label_zh}`,
          size: 0.9,
        });
      }
    }

    // V5.3 Recorded Strategy Ledger Signals carrying authoritative `signal_uid` (causal replay-safe)
    if (matchedLedgerSignals.length > 0) {
      const maxVisibleDate = visibleBars[visibleBars.length - 1]?.label.slice(0, 10) || "";
      for (const lsig of matchedLedgerSignals) {
        const sigDay = (lsig.bar_date || "").slice(0, 10);
        if (replayMode && maxVisibleDate && sigDay > maxVisibleDate) continue;
        const t = resolveVisibleBarTime(lsig.bar_date);
        if (t === null) continue;
        const isBuy = lsig.action === "ENTRY" || lsig.action === "INCREASE";
        const isFormal = lsig.classification === "FORMAL";
        const shortUid = (lsig.signal_uid || "").replace(/^sig_/, "").slice(0, 6);
        const actZh =
          lsig.action === "ENTRY"
            ? "建仓"
            : lsig.action === "INCREASE"
              ? "加仓"
              : lsig.action === "REDUCE"
                ? "减仓"
                : lsig.action === "RISK_STOP"
                  ? "风控退出"
                  : "平仓";
        const prefix = isFormal ? `正式#${shortUid}` : `虚拟#${shortUid}`;
        markers.push({
          time: t,
          position: isBuy ? "belowBar" : "aboveBar",
          color: isFormal ? (isBuy ? "#059669" : "#e11d48") : isBuy ? "#7c3aed" : "#ea580c",
          shape: isBuy ? "arrowUp" : "arrowDown",
          text: `${prefix} ${actZh}`,
          size: 1.35,
        });
      }
    }

    markers.sort((a, b) => compareChartTime(a.time, b.time));
    candleSeries.setMarkers(markers);

    // Lower Sub-Chart Series: either Indicator V2 Sub-Pane (`overlay === false`) or MACD (12, 26, 9)
    let macdHistSeries: ISeriesApi<"Histogram"> | null = null;
    let difSeries: ISeriesApi<"Line"> | null = null;
    let deaSeries: ISeriesApi<"Line"> | null = null;

    if (subPaneMode === "indicator" && subPanePlots.length > 0 && matchedIndicator) {
      // Invisible full-window anchor keeps logical bar indices 1:1 synced with mainChart during warmup
      const anchorSeries = macdChart.addLineSeries({
        color: "rgba(0, 0, 0, 0)",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      anchorSeries.setData(visibleBars.map((b) => ({ time: toChartTime(b.time), value: 0 })));

      for (const plot of subPanePlots) {
        const vals = plot.values || [];
        if (plot.name.includes("柱")) {
          const histPtsMap = new Map<string, HistogramData<Time>>();
          for (let i = 0; i < vals.length; i += 1) {
            const val = vals[i];
            if (val === null || val === undefined || !Number.isFinite(Number(val))) continue;
            const t = resolveVisibleBarTime(matchedIndicator.bar_dates?.[i], i);
            if (t !== null) {
              const numVal = Number(val);
              histPtsMap.set(String(t), {
                time: t,
                value: numVal,
                color: numVal >= 0 ? "rgba(14, 165, 233, 0.78)" : "rgba(217, 119, 6, 0.78)",
              });
            }
          }
          const histPts = Array.from(histPtsMap.values()).sort((a, b) =>
            compareChartTime(a.time, b.time),
          );
          if (histPts.length >= 2) {
            const hSeries = macdChart.addHistogramSeries({
              priceLineVisible: false,
              lastValueVisible: true,
              title: plot.name.slice(0, 12),
            });
            hSeries.setData(histPts);
          }
        } else {
          const ptsMap = new Map<string, LineData<Time>>();
          for (let i = 0; i < vals.length; i += 1) {
            const val = vals[i];
            if (val === null || val === undefined || !Number.isFinite(Number(val))) continue;
            const t = resolveVisibleBarTime(matchedIndicator.bar_dates?.[i], i);
            if (t !== null) {
              ptsMap.set(String(t), { time: t, value: Number(val) });
            }
          }
          const pts = Array.from(ptsMap.values()).sort((a, b) => compareChartTime(a.time, b.time));
          if (pts.length >= 2) {
            const lSeries = macdChart.addLineSeries({
              color: plot.color || "#8b5cf6",
              lineWidth: 2,
              priceLineVisible: false,
              lastValueVisible: true,
              title: plot.name.slice(0, 12),
            });
            lSeries.setData(pts);
          }
        }
      }
    } else {
      macdHistSeries = macdChart.addHistogramSeries({
        priceLineVisible: false,
        lastValueVisible: false,
      });
      macdHistSeries.setData(
        visibleBars.map((b) => ({
          time: toChartTime(b.time),
          value: b.macd_hist,
          color:
            b.macd_hist >= 0
              ? "rgba(19, 131, 79, 0.72)"
              : "rgba(215, 68, 89, 0.72)",
        })),
      );

      difSeries = macdChart.addLineSeries({
        color: "#2486EC",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      difSeries.setData(visibleBars.map((b) => ({ time: toChartTime(b.time), value: b.dif })));

      deaSeries = macdChart.addLineSeries({
        color: "#D97706",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      deaSeries.setData(visibleBars.map((b) => ({ time: toChartTime(b.time), value: b.dea })));
    }

    mainChartRef.current = mainChart;
    macdChartRef.current = macdChart;
    candleSeriesRef.current = candleSeries;
    volSeriesRef.current = volSeries;
    macdHistSeriesRef.current = macdHistSeries;
    difSeriesRef.current = difSeries;
    deaSeriesRef.current = deaSeries;
    renderedBarsRef.current = visibleBars;
    prevOverlaySigRef.current = overlayStructureSig;

    const barsSig = `${visibleBars.length}:${visibleBars[0]?.time ?? ""}:${visibleBars[visibleBars.length - 1]?.time ?? ""}:${ghostFutureBars?.length ?? 0}`;
    if (barsSig === prevBarsSigRef.current && savedRangeRef.current) {
      mainChart.timeScale().setVisibleLogicalRange(savedRangeRef.current);
      macdChart.timeScale().setVisibleLogicalRange(savedRangeRef.current);
    } else {
      prevBarsSigRef.current = barsSig;
      savedRangeRef.current = null;
      mainChart.timeScale().fitContent();
      macdChart.timeScale().fitContent();
    }

    // Coordinate-Synchronized HiDPI Overlay Canvas for Zhongshu Boxes `[ZD, ZG]`, Entry Band & Replay Cutoff Line
    const drawCanvasOverlay = () => {
      const w = mainEl.clientWidth;
      const h = effectiveHeight;
      const dpr = window.devicePixelRatio || 1;
      if (canvasEl.width !== Math.floor(w * dpr) || canvasEl.height !== Math.floor(h * dpr)) {
        canvasEl.width = Math.floor(w * dpr);
        canvasEl.height = Math.floor(h * dpr);
        canvasEl.style.width = `${w}px`;
        canvasEl.style.height = `${h}px`;
      }
      const ctx = canvasEl.getContext("2d");
      if (!ctx) return;
      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);

      const plotRight = Math.max(0, w - 68);
      ctx.beginPath();
      ctx.rect(0, 0, plotRight, h - 26);
      ctx.clip();

      const drawPillLabel = (text: string, x: number, y: number, fg: string, border: string) => {
        ctx.save();
        ctx.font = "600 10px Inter, ui-monospace, SFMono-Regular, monospace";
        const tw = ctx.measureText(text).width;
        const px = 5;
        const ph = 15;
        const rx = Math.max(4, Math.min(plotRight - tw - px * 2 - 4, x));
        const ry = Math.max(3, y - ph + 3);
        ctx.fillStyle = isDark ? "rgba(13, 25, 43, 0.92)" : "rgba(255, 255, 255, 0.90)";
        ctx.strokeStyle = border;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(rx, ry, tw + px * 2, ph, 5);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = fg;
        ctx.fillText(text, rx + px, ry + 11);
        ctx.restore();
      };

      // A. Draw Entry Zone Shaded Band `[entry_low, entry_high]`
      if (layers.planZones && plan.entry_zone) {
        const yTop = candleSeries.priceToCoordinate(plan.entry_zone[1]);
        const yBot = candleSeries.priceToCoordinate(plan.entry_zone[0]);
        if (yTop !== null && yBot !== null) {
          const topY = Math.min(yTop, yBot);
          const bandH = Math.max(3, Math.abs(yBot - yTop));
          const isShort = plan.direction === "SHORT";
          ctx.fillStyle = isShort
            ? "rgba(215, 68, 89, 0.08)"
            : "rgba(36, 134, 236, 0.09)";
          ctx.fillRect(0, topY, plotRight, bandH);
          ctx.strokeStyle = isShort
            ? "rgba(215, 68, 89, 0.45)"
            : "rgba(36, 134, 236, 0.45)";
          ctx.lineWidth = 1;
          ctx.strokeRect(0.5, topY + 0.5, plotRight - 1, bandH);

          drawPillLabel(
            `入场带 [${plan.entry_zone[0].toFixed(2)} ~ ${plan.entry_zone[1].toFixed(2)}]`,
            8,
            Math.max(16, topY - 4),
            isShort ? "#C73249" : "#1969C9",
            isShort ? "rgba(215,68,89,0.35)" : "rgba(36,134,236,0.35)",
          );
        }
      }

      // B. Draw Chanlun Zhongshu Boxes `[start_time..end_time, ZD..ZG]`
      if (layers.zhongshu && zhongshu.length > 0) {
        for (const zs of zhongshu) {
          const x1Raw = mainChart.timeScale().timeToCoordinate(toChartTime(zs.start_time));
          const x2Raw = mainChart.timeScale().timeToCoordinate(toChartTime(zs.end_time));
          const yZg = candleSeries.priceToCoordinate(zs.zg);
          const yZd = candleSeries.priceToCoordinate(zs.zd);
          if (x1Raw === null || x2Raw === null || yZg === null || yZd === null) continue;

          const left = Math.min(x1Raw, x2Raw);
          const boxW = Math.max(12, Math.abs(x2Raw - x1Raw));
          const top = Math.min(yZg, yZd);
          const boxH = Math.max(4, Math.abs(yZd - yZg));

          const isUp = zs.relation === "UP_TREND";
          const isDown = zs.relation === "DOWN_TREND";
          ctx.fillStyle = isDown
            ? "rgba(215, 68, 89, 0.09)"
            : isUp
              ? "rgba(19, 131, 79, 0.10)"
              : "rgba(36, 134, 236, 0.11)";
          ctx.strokeStyle = isDown
            ? "rgba(215, 68, 89, 0.65)"
            : isUp
              ? "rgba(19, 131, 79, 0.68)"
              : "rgba(36, 134, 236, 0.72)";
          ctx.lineWidth = 1.3;
          ctx.fillRect(left, top, boxW, boxH);
          ctx.strokeRect(left, top, boxW, boxH);

          const yMid = (top + (top + boxH)) / 2;
          ctx.save();
          ctx.setLineDash([3, 3]);
          ctx.strokeStyle = "rgba(36, 134, 236, 0.38)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(left, yMid);
          ctx.lineTo(left + boxW, yMid);
          ctx.stroke();
          ctx.restore();

          const zsBadgeText =
            boxW >= 92 ? `Z${zs.index} [${zs.zd.toFixed(1)}~${zs.zg.toFixed(1)}]` : `Z${zs.index}`;
          drawPillLabel(
            zsBadgeText,
            left + 3,
            Math.max(16, top - 3),
            isDown ? "#C73249" : isUp ? "#13834F" : "#1969C9",
            isDown ? "rgba(215,68,89,0.35)" : isUp ? "rgba(19,131,79,0.35)" : "rgba(36,134,236,0.35)",
          );
        }
      }

      // C. Draw Live Pending Trigger Reference Lines
      if (layers.pending && pending && pending.length > 0) {
        const activePending = pending.filter((p) => p.status !== "TRIGGERED").slice(0, 3);
        const startX = Math.max(16, plotRight * 0.56);
        const drawnYs: number[] = [];
        for (const p of activePending) {
          const py = candleSeries.priceToCoordinate(p.trigger_price);
          if (py === null || py < 14 || py > h - 34) continue;
          const isBuy = p.side === "BUY";
          const strokeCol = p.is_near
            ? "rgba(217, 119, 6, 0.85)"
            : isBuy
              ? "rgba(19, 131, 79, 0.50)"
              : "rgba(215, 68, 89, 0.50)";
          ctx.save();
          ctx.setLineDash(p.is_near ? [5, 3] : [3, 4]);
          ctx.strokeStyle = strokeCol;
          ctx.lineWidth = p.is_near ? 1.4 : 1;
          ctx.beginPath();
          ctx.moveTo(startX, py);
          ctx.lineTo(plotRight, py);
          ctx.stroke();
          ctx.restore();

          let labelY = py - 2;
          for (const usedY of drawnYs) {
            if (Math.abs(labelY - usedY) < 17) {
              labelY = usedY + 17;
            }
          }
          drawnYs.push(labelY);
          const tagText = `${p.code} 预判 ${p.trigger_price.toFixed(2)}${p.is_near ? " · 临近" : ""}`;
          drawPillLabel(
            tagText,
            plotRight - 140,
            Math.min(h - 32, Math.max(18, labelY)),
            p.is_near ? "#B45309" : isBuy ? "#13834F" : "#C73249",
            p.is_near ? "rgba(217,119,6,0.45)" : isBuy ? "rgba(19,131,79,0.35)" : "rgba(215,68,89,0.35)",
          );
        }
      }

      // D. Replay Cutoff Vertical Line when ghost future candles are revealed
      if (ghostFutureBars.length > 0 && visibleBars.length > 0) {
        const cutoffTime = toChartTime(visibleBars[visibleBars.length - 1].time);
        const xCut = mainChart.timeScale().timeToCoordinate(cutoffTime);
        if (xCut !== null) {
          ctx.save();
          ctx.setLineDash([4, 4]);
          ctx.strokeStyle = "#d97706";
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(xCut, 0);
          ctx.lineTo(xCut, h - 26);
          ctx.stroke();
          ctx.fillStyle = "#b45309";
          ctx.font = "600 10px sans-serif";
          ctx.fillText("◀ 当下截断点 ｜ 后续揭晓 ▶", Math.max(6, xCut - 62), 14);
          ctx.restore();
        }
      }

      ctx.restore();
    };

    // Bidirectional Logical Range Lock + 10,000-bar Historical Pan Expansion
    let syncing = false;
    mainChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (syncing || !range) return;
      savedRangeRef.current = { from: range.from, to: range.to };
      syncing = true;
      macdChart.timeScale().setVisibleLogicalRange(range);
      syncing = false;
      drawCanvasOverlay();

      const snap = windowSliceRef.current;
      if (range.from < LEFT_PAN_TRIGGER_THRESHOLD && snap.hasOlderHistory) {
        setWindowLimit((prev) =>
          computeNextExpandedWindowSize(prev, snap.totalAvailable, 1000, MAX_PAN_HISTORY_WINDOW),
        );
      }
    });
    macdChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (syncing || !range) return;
      savedRangeRef.current = { from: range.from, to: range.to };
      syncing = true;
      mainChart.timeScale().setVisibleLogicalRange(range);
      syncing = false;
      drawCanvasOverlay();
    });

    const raf = window.requestAnimationFrame(drawCanvasOverlay);

    const barMap = new Map<string, { bar: ChanlunBar; prev: ChanlunBar | null }>();
    visibleBars.forEach((b, i) => {
      barMap.set(String(b.time), { bar: b, prev: i > 0 ? visibleBars[i - 1] : null });
    });
    barMapRef.current = barMap;

    mainChart.subscribeCrosshairMove((param) => {
      drawCanvasOverlay();
      if (param.time === undefined) {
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
        label: bar.label,
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
        dif: bar.dif,
        dea: bar.dea,
        macd_hist: bar.macd_hist,
        changePct: chg,
      });
    });

    let resizeRaf = 0;
    const ro = new ResizeObserver((entries) => {
      const nextW = Math.floor(entries[0]?.contentRect?.width || 0);
      if (nextW <= 0) return;
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      resizeRaf = window.requestAnimationFrame(() => {
        mainChart.applyOptions({ width: nextW });
        macdChart.applyOptions({ width: nextW });
        drawCanvasOverlay();
      });
    });
    ro.observe(wrapEl);

    return () => {
      window.cancelAnimationFrame(raf);
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      ro.disconnect();
      mainChartRef.current = null;
      macdChartRef.current = null;
      candleSeriesRef.current = null;
      volSeriesRef.current = null;
      macdHistSeriesRef.current = null;
      difSeriesRef.current = null;
      deaSeriesRef.current = null;
      renderedBarsRef.current = [];
      mainChart.remove();
      macdChart.remove();
    };
  }, [
    bars,
    visibleBars,
    ghostFutureBars,
    fractals,
    strokes,
    segments,
    zhongshu,
    signals,
    pending,
    plan,
    layers,
    effectiveHeight,
    isIntraday,
    isDark,
    marketColors,
    replayMode,
    matchedIndicator,
    mainOverlayPlots,
    subPanePlots,
    matchedLedgerSignals,
    subPaneMode,
    overlayStructureSig,
  ]);

  // Causal linked multi-timeframe crosshair synchronization (1d / 4h / 1h)
  useEffect(() => {
    const mainChart = mainChartRef.current;
    const candleSeries = candleSeriesRef.current;
    if (!mainChart || !candleSeries) return;
    isExternalCrosshairRef.current = true;
    try {
      if (linkedCrosshairTime === null || linkedCrosshairTime === undefined) {
        mainChart.clearCrosshairPosition();
      } else {
        const direct = barMapRef.current.get(String(linkedCrosshairTime));
        if (direct) {
          mainChart.setCrosshairPosition(
            direct.bar.close,
            toChartTime(direct.bar.time),
            candleSeries,
          );
        } else {
          // Causal floor alignment: match latest bar whose timestamp/date <= linkedCrosshairTime
          const targetKey = String(linkedCrosshairTime);
          let matchedBar: ChanlunBar | null = null;
          for (const b of visibleBars) {
            if (String(b.time) <= targetKey || b.label.slice(0, 10) <= targetKey.slice(0, 10)) {
              matchedBar = b;
            }
          }
          if (matchedBar) {
            mainChart.setCrosshairPosition(
              matchedBar.close,
              toChartTime(matchedBar.time),
              candleSeries,
            );
          }
        }
      }
    } catch {
      /* ignore out-of-range crosshair sync */
    } finally {
      isExternalCrosshairRef.current = false;
    }
  }, [linkedCrosshairTime, visibleBars]);

  if (bars.length < 5) {
    return (
      <EmptyBlock
        title="有效 K 线不足"
        description="需要至少 5 根有效 K 线才能绘制缠论走势与 MACD 指标。"
      />
    );
  }

  const active = hover || latestReadout;
  const desktopBridge = getDesktopBridge();

  return (
    <div
      ref={mainWrapRef}
      onMouseLeave={() => {
        setHover(null);
        onCrosshairRef.current?.(null);
      }}
      className={clsx(
        "w-full min-w-0 select-none",
        fullscreen &&
          "fixed inset-3 z-50 flex flex-col justify-between overflow-y-auto rounded-card border border-lineStrong bg-panelSolid p-4 shadow-2xl",
      )}
    >
      {replayMode ? (
        <div
          role="status"
          className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-control border border-caution/45 bg-cautionSoft/45 px-2.5 py-1.5 text-nano text-ink"
        >
          <span className="inline-flex items-center gap-1.5 font-semibold">
            <Lock className="h-3.5 w-3.5 text-caution" aria-hidden />
            历史回放进行中 · 所有实盘/模拟下单动作已自动锁定
            {replayCutoffLabel ? `（截点 ${replayCutoffLabel}）` : ""}
          </span>
          <Pill tone="caution">REPLAY ORDER LOCK</Pill>
        </div>
      ) : null}

      {/* Live OHLC + MACD Readout Bar */}
      {active ? (
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-line/70 pb-1.5 text-micro">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Badge tone="neutral">{intervalLabel}</Badge>
            <span className="num font-semibold text-ink">{active.label}</span>
            <span className="text-muted">
              开 <strong className="num text-inkSoft">{fmtMoney(active.open, 2, currency)}</strong>
            </span>
            <span className="text-muted">
              高 <strong className="num text-up">{fmtMoney(active.high, 2, currency)}</strong>
            </span>
            <span className="text-muted">
              低 <strong className="num text-down">{fmtMoney(active.low, 2, currency)}</strong>
            </span>
            <span className="text-muted">
              收 <strong className="num text-ink">{fmtMoney(active.close, 2, currency)}</strong>
            </span>
            {active.changePct !== null ? (
              <span
                className={clsx(
                  "num font-medium",
                  active.changePct >= 0 ? "text-up" : "text-down",
                )}
              >
                {fmtPct(active.changePct)}
              </span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-nano">
            <span className="text-accentStrong">
              DIF <strong className="num">{fmtNumber(active.dif, 3)}</strong>
            </span>
            <span className="text-[#d97706]">
              DEA <strong className="num">{fmtNumber(active.dea, 3)}</strong>
            </span>
            <span className={active.macd_hist >= 0 ? "text-up" : "text-down"}>
              MACD <strong className="num">{fmtNumber(active.macd_hist, 3)}</strong>
            </span>
            {linkedCrosshairTime !== null ? (
              <span className="inline-flex items-center gap-1 text-accentStrong">
                <Link2 className="h-3 w-3" aria-hidden />
                MTF 联动
              </span>
            ) : null}
            {symbol && desktopBridge ? (
              <button
                type="button"
                onClick={() => void desktopBridge.openSecondaryChartWindow(symbol, intervalLabel)}
                className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
                title="打开桌面端副屏独立图表窗口"
              >
                <ExternalLink className="h-3 w-3" aria-hidden />
                副屏
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => {
                savedRangeRef.current = null;
                mainChartRef.current?.timeScale().fitContent();
                macdChartRef.current?.timeScale().fitContent();
              }}
              className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
              title="重置双图缩放视野"
            >
              重置视野
            </button>
            <button
              type="button"
              onClick={() => setFullscreen((v) => !v)}
              className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
              title={fullscreen ? "退出全屏（Esc）" : "全屏放大缠论结构双图"}
            >
              {fullscreen ? <Minimize2 className="h-3 w-3" aria-hidden /> : <Maximize2 className="h-3 w-3" aria-hidden />}
              {fullscreen ? "退出全屏" : "全屏"}
            </button>
          </div>
        </div>
      ) : null}

      {/* Main Candlestick + Coordinate-Synced ChanlunZhongshu/Plan Overlay */}
      <div className="relative w-full overflow-hidden rounded-t-control border border-line">
        <div ref={mainContainerRef} className="w-full" style={{ height: effectiveHeight }} />
        <canvas
          ref={overlayCanvasRef}
          className="pointer-events-none absolute left-0 top-0 z-10"
          aria-hidden
        />
      </div>

      {/* Synced Lower Sub-Chart (MACD 12,26,9 or Indicator V2 Sub-Pane) */}
      <div className="w-full overflow-hidden rounded-b-control border-x border-b border-line bg-panelAlt">
        <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 border-b border-line/60 px-2.5 py-1 text-nano text-muted">
          <div className="flex flex-wrap items-center gap-1.5">
            {subPanePlots.length > 0 && matchedIndicator ? (
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setSubPaneMode("macd")}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 font-medium",
                    subPaneMode === "macd"
                      ? "border-accent/45 bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  MACD (12, 26, 9)
                </button>
                <button
                  type="button"
                  onClick={() => setSubPaneMode("indicator")}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 font-medium",
                    subPaneMode === "indicator"
                      ? "border-accent/45 bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  副图 · {matchedIndicator.name_zh}
                </button>
              </div>
            ) : (
              <span>MACD (12, 26, 9)</span>
            )}
            <span>
              · 窗口 {visibleBars.length}/{bars.length}（上限 {ACTIVE_VIEWPORT_WINDOW}→{MAX_PAN_HISTORY_WINDOW}）
            </span>
            {matchedIndicator
              ? matchedIndicator.plots.map((p) => (
                  <span key={p.name} className="inline-flex items-center gap-1 text-inkSoft">
                    <span
                      className="inline-block h-2 w-2 rounded-full"
                      style={{ backgroundColor: p.color || "#06b6d4" }}
                      aria-hidden
                    />
                    {p.name}
                  </span>
                ))
              : null}
          </div>
          <span className="text-[10.5px]">
            {matchedIndicator || matchedLedgerSignals.length > 0
              ? "圆点[指标预览]=历史指标回溯 · 箭头[正式#/虚拟#]=已入账策略信号 · 实线青=确认笔"
              : "实线青=已确认笔 · 虚线橙=当下生长笔 · 深蓝粗线=线段 · 矩形框=笔中枢 [ZD, ZG]"}
          </span>
        </div>
        <div ref={macdContainerRef} className="w-full" style={{ height: 116 }} />
      </div>
    </div>
  );
}
