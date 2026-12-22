import { useEffect } from "react";
import type { LogicalRange, MouseEventParams, Time, UTCTimestamp } from "lightweight-charts";
import type { ChartHorizontalDrawing, ChartTrendlineDrawing } from "./chartTypes";
import { findNearestBarByTime, toNumericTime } from "./chartDataset";
import { saveSymbolDrawings } from "./drawings";
import { mountChartPane } from "./chartPane";
import type { ChartState } from "./useChartState";

export function useChartPanes({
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
}: ChartState["panes"]) {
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
}
