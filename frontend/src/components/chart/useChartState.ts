import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { LineData, UTCTimestamp } from "lightweight-charts";
import type { V2ResearchBar } from "@/lib/apiV2";
import type {
  PlanPickRole,
  ChartDrawMode,
  ChartDrawingItem,
  ChartHudSnapshot,
  QuantChartEngineProps,
} from "./chartTypes";
import { resolveChartPalette, resolveRuntimeChartBg } from "./chartPalette";
import { isFiniteNum, prepareChartDataset } from "./chartDataset";
import { computeAnchoredVwapSeries, computeBarVolumeProfile } from "./volumeStudies";
import { loadSymbolDrawings } from "./drawings";
import type { ChartPaneHandles } from "./chartPane";

export function useChartState({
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
}: QuantChartEngineProps) {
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

  return {
    panes: {
      splitMode,
      palette,
      setDrawMode,
      setPendingTrendPoint,
      setSymbolDrawings,
      primaryContainerRef,
      secondaryContainerRef,
      primaryPaneRef,
      secondaryPaneRef,
      primaryDatasetRef,
      secondaryDatasetRef,
      onCrosshairRef,
      showVpRef,
      isReplayRef,
      effectivePlanPickRoleRef,
      onPickPlanLevelRef,
      drawModeRef,
      pendingTrendPointRef,
      symbolRef,
      lastEmittedCrosshairRef,
      vpRafRef,
      scheduleVpOverlayRef,
      syncingCrosshairRef,
      syncingRangeRef,
      setHoverPrimaryHud,
      setHoverSecondaryHud,
      primaryIsIntraday,
      secondaryIsIntraday,
      primaryIsIntradayRef,
    },
    updates: {
      symbol,
      primaryTf,
      splitMode,
      theme,
      marketColors,
      replayCutoffUtc,
      priceLevels,
      externalCrosshairTsUtc,
      isReplay,
      palette,
      primaryDataset,
      secondaryDataset,
      showAvwap,
      showVp,
      symbolDrawings,
      avwapComputed,
      primaryPaneRef,
      secondaryPaneRef,
      lastEmittedCrosshairRef,
      scheduleVpOverlay,
      syncingCrosshairRef,
      lastFittedKeyRef,
      setHoverPrimaryHud,
      setHoverSecondaryHud,
      primaryIsIntraday,
      secondaryIsIntraday,
    },
    view: {
      symbol,
      currencySymbol,
      primaryTf,
      splitMode,
      secondaryTf,
      replayCutoffUtc,
      isLoading,
      unavailableReason,
      onRequestBackfill,
      effectivePlanPickRole,
      primaryDataset,
      secondaryDataset,
      showAvwap,
      setShowAvwap,
      showVp,
      setShowVp,
      drawMode,
      setDrawMode,
      pendingTrendPoint,
      setPendingTrendPoint,
      symbolDrawings,
      setSymbolDrawings,
      avwapComputed,
      fallbackVpProfile,
      liveVpPoc,
      primaryContainerRef,
      vpCanvasRef,
      secondaryContainerRef,
      hoverPrimaryHud,
      hoverSecondaryHud,
    },
  };
}

export type ChartState = ReturnType<typeof useChartState>;
