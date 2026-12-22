import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
} from "lightweight-charts";
import type { ChartPalette, PreparedChartDataset } from "./chartTypes";

export interface ChartPaneHandles {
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

export function mountChartPane(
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

export function applyPaletteToPane(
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
