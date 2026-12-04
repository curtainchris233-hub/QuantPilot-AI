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
  type Time,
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
import { usePreferences } from "@/lib/preferences";
import { Badge, EmptyBlock, Pill, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";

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

function computeSma(bars: Bar[], windowSize: number): LineData<Time>[] {
  const out: LineData<Time>[] = [];
  if (bars.length < windowSize) return out;
  let sum = 0;
  for (let i = 0; i < bars.length; i += 1) {
    sum += bars[i].close;
    if (i >= windowSize) {
      sum -= bars[i - windowSize].close;
    }
    if (i >= windowSize - 1) {
      out.push({
        time: bars[i].date as Time,
        value: Number((sum / windowSize).toFixed(4)),
      });
    }
  }
  return out;
}

function computeTailSmaPoint(bars: Bar[], windowSize: number): LineData<Time> | null {
  if (bars.length < windowSize) return null;
  let sum = 0;
  for (let i = bars.length - windowSize; i < bars.length; i += 1) {
    sum += bars[i].close;
  }
  return {
    time: bars[bars.length - 1].date as Time,
    value: Number((sum / windowSize).toFixed(4)),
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
  onCrosshairTimeChange?: (time: Time | null) => void;
  onRequestMoreHistory?: (requestedWindowBars: number) => void;
}) {
  const { isDark, marketColors, marketColorScheme } = usePreferences();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [showMa5, setShowMa5] = useState(true);
  const [showMa20, setShowMa20] = useState(true);
  const [showMa60, setShowMa60] = useState(true);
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
  const renderedBarsRef = useRef<Bar[]>([]);
  const barMapRef = useRef<Map<string, { bar: Bar; prev: Bar | null }>>(new Map());
  const windowSliceRef = useRef(windowSlice);
  windowSliceRef.current = windowSlice;
  const onCrosshairRef = useRef(onCrosshairTimeChange);
  onCrosshairRef.current = onCrosshairTimeChange;
  const onMoreHistoryRef = useRef(onRequestMoreHistory);
  onMoreHistoryRef.current = onRequestMoreHistory;
  const isExternalCrosshairRef = useRef(false);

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
        scaleMargins: { top: 0.08, bottom: 0.24 },
      },
      timeScale: {
        borderColor: isDark ? "rgba(62, 102, 146, 0.28)" : "#DCEAF8",
        timeVisible: false,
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
    });
    candleSeriesRef.current = candleSeries;

    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    volSeriesRef.current = volSeries;

    const ma5 = chart.addLineSeries({
      color: "#2486EC",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa5,
    });
    ma5Ref.current = ma5;

    const ma20 = chart.addLineSeries({
      color: "#d97706",
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa20,
    });
    ma20Ref.current = ma20;

    const ma60 = chart.addLineSeries({
      color: "#64748b",
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      priceLineVisible: false,
      lastValueVisible: false,
      visible: showMa60,
    });
    ma60Ref.current = ma60;

    // 10,000-bar historical pan lazy-loading via visible logical range subscription
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (!range) return;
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
      if (!param.time || typeof param.time !== "string") {
        setHover(null);
        if (!isExternalCrosshairRef.current) {
          onCrosshairRef.current?.(null);
        }
        return;
      }
      if (!isExternalCrosshairRef.current) {
        onCrosshairRef.current?.(param.time);
      }
      const entry = barMapRef.current.get(param.time);
      if (!entry) {
        setHover(null);
        return;
      }
      const { bar, prev } = entry;
      const chg = prev && prev.close > 0 ? ((bar.close - prev.close) / prev.close) * 100 : null;
      setHover({
        date: bar.date,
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

    return () => {
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      ro.disconnect();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volSeriesRef.current = null;
      ma5Ref.current = null;
      ma20Ref.current = null;
      ma60Ref.current = null;
      renderedBarsRef.current = [];
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasEnoughBars, effectiveHeight]);

  // Incremental series.update() on live bar tick/append vs full setData() on symbol/window reset
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volSeries = volSeriesRef.current;
    if (!chart || !candleSeries || !volSeries || visibleBars.length < 2) return;

    const nextMap = new Map<string, { bar: Bar; prev: Bar | null }>();
    visibleBars.forEach((b, i) => {
      nextMap.set(b.date, { bar: b, prev: i > 0 ? visibleBars[i - 1] : null });
    });
    barMapRef.current = nextMap;

    const diff = classifyBarSeriesDiff(renderedBarsRef.current, visibleBars, (b) => b.date);
    if (diff.mode === "noop") return;

    if (diff.mode === "update_tail") {
      const tail = visibleBars[diff.tailIndex];
      candleSeries.update({
        time: tail.date as Time,
        open: tail.open,
        high: tail.high,
        low: tail.low,
        close: tail.close,
      });
      volSeries.update({
        time: tail.date as Time,
        value: Number.isFinite(tail.volume) && tail.volume > 0 ? tail.volume : 0,
        color: tail.close >= tail.open ? marketColors.upAlpha : marketColors.downAlpha,
      });
      const ma5Pt = computeTailSmaPoint(visibleBars, 5);
      if (ma5Pt && ma5Ref.current) ma5Ref.current.update(ma5Pt);
      const ma20Pt = computeTailSmaPoint(visibleBars, 20);
      if (ma20Pt && ma20Ref.current) ma20Ref.current.update(ma20Pt);
      const ma60Pt = computeTailSmaPoint(visibleBars, 60);
      if (ma60Pt && ma60Ref.current) ma60Ref.current.update(ma60Pt);
      renderedBarsRef.current = visibleBars;
      return;
    }

    const candleData: CandlestickData<Time>[] = visibleBars.map((b) => ({
      time: b.date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }));
    candleSeries.setData(candleData);

    const volData: HistogramData<Time>[] = visibleBars.map((b) => ({
      time: b.date as Time,
      value: Number.isFinite(b.volume) && b.volume > 0 ? b.volume : 0,
      color: b.close >= b.open ? marketColors.upAlpha : marketColors.downAlpha,
    }));
    volSeries.setData(volData);

    ma5Ref.current?.setData(computeSma(visibleBars, 5));
    ma20Ref.current?.setData(computeSma(visibleBars, 20));
    ma60Ref.current?.setData(computeSma(visibleBars, 60));

    renderedBarsRef.current = visibleBars;
    chart.timeScale().fitContent();
  }, [visibleBars, marketColors]);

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
          time: b.date as Time,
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

      {/* Interactive OHLCV Readout & MA Toggles */}
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-line/70 pb-2 text-micro">
        {active ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Badge tone="neutral">{intervalLabel}</Badge>
            <span className="num font-semibold text-ink">{active.date}</span>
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
            <span className="text-muted">
              量 <strong className="num text-inkSoft">{fmtVol(active.volume)}</strong>
            </span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { label: "MA5", active: showMa5, toggle: () => setShowMa5((v) => !v), color: "bg-accent" },
            { label: "MA20", active: showMa20, toggle: () => setShowMa20((v) => !v), color: "bg-[#d97706]" },
            { label: "MA60", active: showMa60, toggle: () => setShowMa60((v) => !v), color: "bg-[#64748b]" },
          ].map((m) => (
            <button
              key={m.label}
              type="button"
              aria-pressed={m.active}
              onClick={m.toggle}
              className={clsx(
                "pressable inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-nano font-medium",
                m.active
                  ? "border-lineStrong bg-panelSolid text-ink shadow-sm"
                  : "border-transparent bg-panelAlt text-mutedSoft hover:text-inkSoft",
              )}
            >
              <span className={clsx("h-1.5 w-1.5 rounded-full", m.color)} aria-hidden />
              {m.label}
            </button>
          ))}
          {symbol && desktopBridge ? (
            <button
              type="button"
              onClick={() => void desktopBridge.openSecondaryChartWindow(symbol, intervalLabel)}
              className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
              title="在桌面端独立副屏图表窗口打开"
            >
              <ExternalLink className="h-3 w-3" aria-hidden />
              副屏窗口
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => chartRef.current?.timeScale().fitContent()}
            className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
            title="恢复默认缩放视野"
          >
            重置视野
          </button>
          <button
            type="button"
            onClick={() => setFullscreen((v) => !v)}
            className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
            title={fullscreen ? "退出全屏（Esc）" : "全屏放大 K 线图"}
          >
            {fullscreen ? <Minimize2 className="h-3 w-3" aria-hidden /> : <Maximize2 className="h-3 w-3" aria-hidden />}
            {fullscreen ? "退出全屏" : "全屏"}
          </button>
        </div>
      </div>

      <div
        ref={containerRef}
        className="w-full overflow-hidden rounded-control"
        style={{ height: effectiveHeight }}
        aria-label="交互式 K 线与成交量图"
      />

      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
        <span>
          增量渲染 · 活动窗口 {ACTIVE_VIEWPORT_WINDOW} 根（左拖自动懒加载至 {MAX_PAN_HISTORY_WINDOW} 根）·{" "}
          {marketColorScheme === "cn" ? "红涨绿跌" : "绿涨红跌"}（涨跌均带正负号）
        </span>
        <span className="num">
          当前窗口 {fmtNumber(visibleBars.length, 0)} / 共 {fmtNumber(cleanBars.length, 0)} 根真实 K 线
        </span>
      </div>
    </div>
  );
}
