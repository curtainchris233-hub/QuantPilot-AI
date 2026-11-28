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
  type LineData,
  type Time,
} from "lightweight-charts";
import clsx from "clsx";
import { Maximize2, Minimize2 } from "lucide-react";
import { type Bar } from "@/lib/api";
import { usePreferences } from "@/lib/preferences";
import { Badge, EmptyBlock, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";

type HoverReadout = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  changePct: number | null;
};

function computeSma(
  bars: Bar[],
  windowSize: number,
): LineData<Time>[] {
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

function fmtVol(v: number): string {
  if (!Number.isFinite(v) || v <= 0) return "—";
  if (v >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return String(Math.round(v));
}

export function CandlestickChart({
  bars,
  currency = "USD",
  intervalLabel = "日线",
  height = 380,
}: {
  bars: Bar[];
  currency?: string | null;
  intervalLabel?: string;
  height?: number;
}) {
  const { isDark } = usePreferences();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [showMa5, setShowMa5] = useState(true);
  const [showMa20, setShowMa20] = useState(true);
  const [showMa60, setShowMa60] = useState(true);
  const [hover, setHover] = useState<HoverReadout | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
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
    for (const b of bars || []) {
      if (
        !b ||
        typeof b.date !== "string" ||
        !/^\d{4}-\d{2}-\d{2}$/.test(b.date) ||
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

  const latestReadout = useMemo<HoverReadout | null>(() => {
    if (!cleanBars.length) return null;
    const last = cleanBars[cleanBars.length - 1];
    const prev = cleanBars.length >= 2 ? cleanBars[cleanBars.length - 2] : null;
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
  }, [cleanBars]);

  const chartRef = useRef<IChartApi | null>(null);
  const ma5Ref = useRef<ReturnType<IChartApi["addLineSeries"]> | null>(null);
  const ma20Ref = useRef<ReturnType<IChartApi["addLineSeries"]> | null>(null);
  const ma60Ref = useRef<ReturnType<IChartApi["addLineSeries"]> | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || cleanBars.length < 2) return;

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
      upColor: "#13834F",
      downColor: "#D74459",
      borderUpColor: "#13834F",
      borderDownColor: "#D74459",
      wickUpColor: "#13834F",
      wickDownColor: "#D74459",
    });

    const candleData: CandlestickData<Time>[] = cleanBars.map((b) => ({
      time: b.date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }));
    candleSeries.setData(candleData);

    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    const volData: HistogramData<Time>[] = cleanBars.map((b) => ({
      time: b.date as Time,
      value: Number.isFinite(b.volume) && b.volume > 0 ? b.volume : 0,
      color: b.close >= b.open ? "rgba(19, 131, 79, 0.26)" : "rgba(215, 68, 89, 0.26)",
    }));
    volSeries.setData(volData);

    if (cleanBars.length >= 5) {
      const ma5 = chart.addLineSeries({
        color: "#2486EC",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        visible: showMa5,
      });
      ma5.setData(computeSma(cleanBars, 5));
      ma5Ref.current = ma5;
    } else {
      ma5Ref.current = null;
    }

    if (cleanBars.length >= 20) {
      const ma20 = chart.addLineSeries({
        color: "#d97706",
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: false,
        visible: showMa20,
      });
      ma20.setData(computeSma(cleanBars, 20));
      ma20Ref.current = ma20;
    } else {
      ma20Ref.current = null;
    }

    if (cleanBars.length >= 60) {
      const ma60 = chart.addLineSeries({
        color: "#64748b",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        priceLineVisible: false,
        lastValueVisible: false,
        visible: showMa60,
      });
      ma60.setData(computeSma(cleanBars, 60));
      ma60Ref.current = ma60;
    } else {
      ma60Ref.current = null;
    }

    chart.timeScale().fitContent();

    const barMap = new Map<string, { bar: Bar; prev: Bar | null }>();
    cleanBars.forEach((b, i) => {
      barMap.set(b.date, { bar: b, prev: i > 0 ? cleanBars[i - 1] : null });
    });

    chart.subscribeCrosshairMove((param) => {
      if (!param.time || typeof param.time !== "string") {
        setHover(null);
        return;
      }
      const entry = barMap.get(param.time);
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
      ma5Ref.current = null;
      ma20Ref.current = null;
      ma60Ref.current = null;
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cleanBars, effectiveHeight]);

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
  }, [isDark]);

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

  return (
    <div
      className={clsx(
        fullscreen &&
          "fixed inset-3 z-50 flex flex-col justify-between rounded-card border border-lineStrong bg-panelSolid p-4 shadow-2xl",
      )}
      onMouseLeave={() => setHover(null)}
    >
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
              高 <strong className="num text-positive">{fmtMoney(active.high, 2, currency)}</strong>
            </span>
            <span className="text-muted">
              低 <strong className="num text-negative">{fmtMoney(active.low, 2, currency)}</strong>
            </span>
            <span className="text-muted">
              收 <strong className="num text-ink">{fmtMoney(active.close, 2, currency)}</strong>
            </span>
            {active.changePct !== null ? (
              <span
                className={clsx(
                  "num font-medium",
                  active.changePct >= 0 ? "text-positive" : "text-negative",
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
        <span>支持滚轮缩放与拖拽浏览 · 绿涨红跌 · 移出图表自动回到最新 K 线</span>
        <span className="num">共 {fmtNumber(cleanBars.length, 0)} 根真实 K 线</span>
      </div>
    </div>
  );
}
