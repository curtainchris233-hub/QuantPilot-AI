import { useEffect } from "react";
import type { UTCTimestamp } from "lightweight-charts";
import { findNearestBarByTime } from "./chartDataset";
import { applyPaletteToPane } from "./chartPane";
import { syncPriceLines, syncChartDrawings } from "./chartOverlays";
import type { ChartState } from "./useChartState";

export function useChartUpdates({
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
}: ChartState["updates"]) {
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
}
