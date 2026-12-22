import { LineSeries, LineStyle, type UTCTimestamp } from "lightweight-charts";
import type {
  ChartPriceLevels,
  ChartHorizontalDrawing,
  ChartTrendlineDrawing,
  ChartDrawingItem,
  ChartPalette,
} from "./chartTypes";
import { isFiniteNum } from "./chartDataset";
import type { ChartPaneHandles } from "./chartPane";

export function syncPriceLines(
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

export function syncChartDrawings(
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
