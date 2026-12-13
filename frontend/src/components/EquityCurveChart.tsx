import React, { useEffect, useMemo, useRef, useState } from "react";
import { TrendingUp } from "lucide-react";
import {
  AreaSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineData,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import "@/pages/hero2.css";

export interface EquitySeriesPoint {
  readonly date: string;
  readonly value: number;
}

export interface EquityCurveChartProps {
  readonly primarySeries: ReadonlyArray<EquitySeriesPoint>;
  readonly primaryLabel: string;
  readonly secondary1dSeries?: ReadonlyArray<EquitySeriesPoint>;
  readonly secondary1dLabel?: string;
  readonly secondary4hSeries?: ReadonlyArray<EquitySeriesPoint>;
  readonly secondary4hLabel?: string;
  readonly baselineValue?: number;
  readonly height?: number;
  readonly theme?: "light" | "dark";
  readonly marketColors?: "us" | "cn";
  readonly emptyMessage?: string;
}

export interface PreparedMultiSeriesData {
  readonly useTimestamps: boolean;
  readonly primary: LineData<Time>[];
  readonly secondary1d: LineData<Time>[];
  readonly secondary4h: LineData<Time>[];
}

const DATE_ONLY_RE = /^\d{4}-\d{2}-\d{2}$/;

function parseDateToEpochSeconds(raw: string): number | null {
  const s = String(raw || "").trim();
  if (!s) return null;
  if (DATE_ONLY_RE.test(s)) {
    const ms = Date.parse(`${s}T00:00:00Z`);
    return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
  }
  const normalized = s.includes(" ") && !s.includes("T") ? s.replace(" ", "T") : s;
  const withZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized) ? normalized : `${normalized}Z`;
  const ms = Date.parse(withZone);
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

function hasIntradayGranularity(seriesList: ReadonlyArray<ReadonlyArray<EquitySeriesPoint>>): boolean {
  for (const series of seriesList) {
    const seenDates = new Set<string>();
    for (const pt of series) {
      const raw = String(pt.date || "").trim();
      if (!raw) continue;
      if (!DATE_ONLY_RE.test(raw) && raw.length > 10) {
        const day = raw.slice(0, 10);
        if (seenDates.has(day)) return true;
        seenDates.add(day);
      }
    }
  }
  return false;
}

/**
 * Normalizes, deduplicates, and strictly ascending-sorts points for lightweight-charts v5.
 */
export function normalizeEquitySeriesPoints(
  points: ReadonlyArray<EquitySeriesPoint>,
  useTimestamps = false,
): LineData<Time>[] {
  const byKey = new Map<string | number, { sortKey: number; time: Time; value: number }>();

  for (const pt of points) {
    if (!pt || typeof pt.value !== "number" || !Number.isFinite(pt.value)) continue;
    const raw = String(pt.date || "").trim();
    if (!raw) continue;

    if (useTimestamps) {
      const sec = parseDateToEpochSeconds(raw);
      if (sec === null) continue;
      byKey.set(sec, { sortKey: sec, time: sec as UTCTimestamp, value: pt.value });
    } else {
      const day = raw.slice(0, 10);
      if (!DATE_ONLY_RE.test(day)) {
        const sec = parseDateToEpochSeconds(raw);
        if (sec === null) continue;
        const isoDay = new Date(sec * 1000).toISOString().slice(0, 10);
        byKey.set(isoDay, { sortKey: sec, time: isoDay as Time, value: pt.value });
      } else {
        const sec = parseDateToEpochSeconds(day) ?? 0;
        byKey.set(day, { sortKey: sec, time: day as Time, value: pt.value });
      }
    }
  }

  return Array.from(byKey.values())
    .sort((a, b) => a.sortKey - b.sortKey)
    .map(({ time, value }) => ({ time, value }));
}

export function prepareMultiSeriesChartData(
  primary: ReadonlyArray<EquitySeriesPoint>,
  secondary1d: ReadonlyArray<EquitySeriesPoint> = [],
  secondary4h: ReadonlyArray<EquitySeriesPoint> = [],
): PreparedMultiSeriesData {
  const useTimestamps = hasIntradayGranularity([primary, secondary1d, secondary4h]);
  return {
    useTimestamps,
    primary: normalizeEquitySeriesPoints(primary, useTimestamps),
    secondary1d: normalizeEquitySeriesPoints(secondary1d, useTimestamps),
    secondary4h: normalizeEquitySeriesPoints(secondary4h, useTimestamps),
  };
}

interface ResolvedChartPalette {
  bg: string;
  grid: string;
  axis: string;
  crosshair: string;
  accent: string;
  areaTop: string;
  areaBottom: string;
  benchmark1d: string;
  benchmark4h: string;
  baseline: string;
}

function resolvePalette(theme: "light" | "dark", marketColors: "us" | "cn"): ResolvedChartPalette {
  const isDark = theme === "dark";
  const pos = isDark ? "#22C55E" : "#15803D";
  const neg = isDark ? "#FB7185" : "#DC2626";
  const up = marketColors === "cn" ? neg : pos;
  return {
    bg: isDark ? "#0B0F17" : "#FFFFFF",
    grid: isDark ? "rgba(255, 255, 255, 0.05)" : "rgba(0, 0, 0, 0.04)",
    axis: isDark ? "#7C879B" : "#71717A",
    crosshair: isDark ? "rgba(244, 246, 250, 0.30)" : "rgba(17, 19, 24, 0.28)",
    accent: isDark ? "#0A84FF" : "#0071E3",
    areaTop: isDark ? "rgba(10, 132, 255, 0.24)" : "rgba(0, 113, 227, 0.16)",
    areaBottom: isDark ? "rgba(10, 132, 255, 0.0)" : "rgba(0, 113, 227, 0.0)",
    benchmark1d: up,
    benchmark4h: isDark ? "#64748B" : "#9CA3AF",
    baseline: isDark ? "rgba(160, 171, 190, 0.38)" : "rgba(113, 113, 122, 0.36)",
  };
}

function formatHoverTime(t: Time): string {
  if (typeof t === "string") return t;
  if (typeof t === "number") {
    return new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ");
  }
  const mm = String(t.month).padStart(2, "0");
  const dd = String(t.day).padStart(2, "0");
  return `${t.year}-${mm}-${dd}`;
}

export const EquityCurveChart: React.FC<EquityCurveChartProps> = ({
  primarySeries,
  primaryLabel,
  secondary1dSeries = [],
  secondary1dLabel = "1d 基准",
  secondary4hSeries = [],
  secondary4hLabel = "4h 周期",
  baselineValue = 100.0,
  height = 244,
  theme = "light",
  marketColors = "us",
  emptyMessage = "运行因果回测后将在此绘制多周期资金曲线（起点归一化 100.0）",
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const primaryApiRef = useRef<ISeriesApi<"Area", Time> | null>(null);
  const line1dApiRef = useRef<ISeriesApi<"Line", Time> | null>(null);
  const line4hApiRef = useRef<ISeriesApi<"Line", Time> | null>(null);
  const baselineRef = useRef<IPriceLine | null>(null);

  const [hoverInfo, setHoverInfo] = useState<{
    timeLabel: string;
    primary?: number;
    sec1d?: number;
    sec4h?: number;
  } | null>(null);

  const prepared = useMemo(
    () => prepareMultiSeriesChartData(primarySeries, secondary1dSeries, secondary4hSeries),
    [primarySeries, secondary1dSeries, secondary4hSeries],
  );

  const hasData = prepared.primary.length >= 2;
  const has1d = prepared.secondary1d.length >= 2;
  const has4h = prepared.secondary4h.length >= 2;

  // Mount chart once when data becomes available
  useEffect(() => {
    const container = hostRef.current;
    if (!container || !hasData) return;

    const palette = resolvePalette(theme, marketColors);
    const chart = createChart(container, {
      width: Math.max(240, container.clientWidth || 560),
      height,
      layout: {
        background: { type: ColorType.Solid, color: palette.bg },
        textColor: palette.axis,
        fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif',
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid },
      },
      rightPriceScale: {
        borderVisible: false,
        scaleMargins: { top: 0.12, bottom: 0.1 },
      },
      timeScale: {
        borderVisible: false,
        timeVisible: prepared.useTimestamps,
        secondsVisible: false,
        rightOffset: 3,
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: palette.crosshair,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: palette.axis,
        },
        horzLine: {
          color: palette.crosshair,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: palette.axis,
        },
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true },
    });

    const primaryApi = chart.addSeries(AreaSeries, {
      lineColor: palette.accent,
      topColor: palette.areaTop,
      bottomColor: palette.areaBottom,
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
      crosshairMarkerVisible: true,
      crosshairMarkerRadius: 3.5,
    });

    const line1dApi = chart.addSeries(LineSeries, {
      color: palette.benchmark1d,
      lineWidth: 1,
      lineStyle: LineStyle.Solid,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: true,
      crosshairMarkerRadius: 3,
    });

    const line4hApi = chart.addSeries(LineSeries, {
      color: palette.benchmark4h,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: true,
      crosshairMarkerRadius: 2.5,
    });

    const baseLine = primaryApi.createPriceLine({
      price: baselineValue,
      color: palette.baseline,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: false,
      title: `基准 ${baselineValue.toFixed(1)}`,
    });

    chartRef.current = chart;
    primaryApiRef.current = primaryApi;
    line1dApiRef.current = line1dApi;
    line4hApiRef.current = line4hApi;
    baselineRef.current = baseLine;

    const handleCrosshair = (param: Parameters<Parameters<IChartApi["subscribeCrosshairMove"]>[0]>[0]) => {
      if (!param.time || !param.seriesData) {
        setHoverInfo(null);
        return;
      }
      const pPoint = param.seriesData.get(primaryApi) as { value?: number } | undefined;
      const b1Point = param.seriesData.get(line1dApi) as { value?: number } | undefined;
      const b4Point = param.seriesData.get(line4hApi) as { value?: number } | undefined;
      setHoverInfo({
        timeLabel: formatHoverTime(param.time),
        primary: typeof pPoint?.value === "number" ? pPoint.value : undefined,
        sec1d: typeof b1Point?.value === "number" ? b1Point.value : undefined,
        sec4h: typeof b4Point?.value === "number" ? b4Point.value : undefined,
      });
    };
    chart.subscribeCrosshairMove(handleCrosshair);

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver((entries) => {
        const entry = entries[0];
        if (!entry) return;
        const w = Math.floor(entry.contentRect.width);
        if (w >= 120) {
          chart.applyOptions({ width: w, height });
        }
      });
      ro.observe(container);
    }

    return () => {
      ro?.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshair);
      chart.remove();
      chartRef.current = null;
      primaryApiRef.current = null;
      line1dApiRef.current = null;
      line4hApiRef.current = null;
      baselineRef.current = null;
    };
  }, [hasData, height, baselineValue]);

  // Smooth theme & market color updates via applyOptions (never rebuilds chart!)
  useEffect(() => {
    const chart = chartRef.current;
    const primaryApi = primaryApiRef.current;
    const line1dApi = line1dApiRef.current;
    const line4hApi = line4hApiRef.current;
    const baseLine = baselineRef.current;
    if (!chart || !primaryApi || !line1dApi || !line4hApi) return;

    const palette = resolvePalette(theme, marketColors);
    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: palette.bg },
        textColor: palette.axis,
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid },
      },
      crosshair: {
        vertLine: { color: palette.crosshair, labelBackgroundColor: palette.axis },
        horzLine: { color: palette.crosshair, labelBackgroundColor: palette.axis },
      },
    });
    primaryApi.applyOptions({
      lineColor: palette.accent,
      topColor: palette.areaTop,
      bottomColor: palette.areaBottom,
    });
    line1dApi.applyOptions({ color: palette.benchmark1d });
    line4hApi.applyOptions({ color: palette.benchmark4h });
    baseLine?.applyOptions({ color: palette.baseline });
  }, [theme, marketColors, hasData]);

  // Feed normalized series data into chart instances
  useEffect(() => {
    const chart = chartRef.current;
    const primaryApi = primaryApiRef.current;
    const line1dApi = line1dApiRef.current;
    const line4hApi = line4hApiRef.current;
    if (!chart || !primaryApi || !line1dApi || !line4hApi) return;

    chart.applyOptions({
      timeScale: {
        timeVisible: prepared.useTimestamps,
      },
    });
    primaryApi.setData(prepared.primary);
    line1dApi.setData(prepared.secondary1d);
    line4hApi.setData(prepared.secondary4h);
    chart.timeScale().fitContent();
    const visibleRange = chart.timeScale().getVisibleLogicalRange();
    if (visibleRange) {
      const span = Math.max(10, visibleRange.to - visibleRange.from);
      chart.timeScale().setVisibleLogicalRange({
        from: visibleRange.from,
        to: visibleRange.to + Math.max(2, Math.round(span * 0.04)),
      });
    }
  }, [prepared, hasData]);

  const latestPrimary = prepared.primary[prepared.primary.length - 1]?.value;
  const latest1d = prepared.secondary1d[prepared.secondary1d.length - 1]?.value;
  const latest4h = prepared.secondary4h[prepared.secondary4h.length - 1]?.value;

  return (
    <div className="eq-chart-shell">
      <div className="eq-chart-topbar">
        <div className="equity-legend" aria-label="资金曲线图例">
          <span className="eq-leg-item">
            <i className="eq-swatch" aria-hidden="true" />
            <span>{primaryLabel}</span>
            {typeof (hoverInfo?.primary ?? latestPrimary) === "number" ? (
              <strong className="tabular">{(hoverInfo?.primary ?? latestPrimary)!.toFixed(2)}</strong>
            ) : null}
          </span>
          {has1d ? (
            <span className="eq-leg-item">
              <i className="eq-swatch eq-swatch-up" aria-hidden="true" />
              <span>{secondary1dLabel}</span>
              {typeof (hoverInfo?.sec1d ?? latest1d) === "number" ? (
                <strong className="tabular">{(hoverInfo?.sec1d ?? latest1d)!.toFixed(2)}</strong>
              ) : null}
            </span>
          ) : null}
          {has4h ? (
            <span className="eq-leg-item">
              <i className="eq-swatch eq-swatch-muted" aria-hidden="true" />
              <span>{secondary4hLabel}</span>
              {typeof (hoverInfo?.sec4h ?? latest4h) === "number" ? (
                <strong className="tabular">{(hoverInfo?.sec4h ?? latest4h)!.toFixed(2)}</strong>
              ) : null}
            </span>
          ) : null}
          <span className="eq-leg-item">
            <span className="txt-muted tabular">基准 {baselineValue.toFixed(1)}</span>
          </span>
        </div>

        {hoverInfo ? (
          <div className="eq-chart-readout">
            <span>{hoverInfo.timeLabel}</span>
          </div>
        ) : null}
      </div>

      {hasData ? (
        <div
          ref={hostRef}
          className="eq-chart-host"
          style={{ height }}
          role="img"
          aria-label={`${primaryLabel} 资金曲线图`}
        />
      ) : (
        <div className="eq-chart-empty" style={{ height }}>
          <span className="eq-chart-empty-icon" aria-hidden="true">
            <TrendingUp size={18} strokeWidth={1.6} />
          </span>
          <div className="eq-chart-empty-msg">{emptyMessage}</div>
        </div>
      )}
    </div>
  );
};

export default EquityCurveChart;
