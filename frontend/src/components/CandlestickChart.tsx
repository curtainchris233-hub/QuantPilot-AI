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
import { type Bar } from "@/lib/api";
import { EmptyBlock, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";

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
  height = 380,
}: {
  bars: Bar[];
  currency?: string | null;
  height?: number;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [showMa5, setShowMa5] = useState(true);
  const [showMa20, setShowMa20] = useState(true);
  const [showMa60, setShowMa60] = useState(true);
  const [hover, setHover] = useState<HoverReadout | null>(null);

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

  useEffect(() => {
    const el = containerRef.current;
    if (!el || cleanBars.length < 2) return;

    const chart: IChartApi = createChart(el, {
      width: el.clientWidth || 640,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#ffffff" },
        textColor: "#64748b",
        fontFamily: "ui-monospace, SFMono-Regular, Consolas, Menlo, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#f1f5f9" },
        horzLines: { color: "#eef2f6" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#0e7490", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#0e7490" },
        horzLine: { color: "#0e7490", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#0e7490" },
      },
      rightPriceScale: {
        borderColor: "#e3e8ef",
        scaleMargins: { top: 0.08, bottom: 0.24 },
      },
      timeScale: {
        borderColor: "#e3e8ef",
        timeVisible: false,
        rightOffset: 4,
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#047857",
      downColor: "#b91c1c",
      borderUpColor: "#047857",
      borderDownColor: "#b91c1c",
      wickUpColor: "#047857",
      wickDownColor: "#b91c1c",
    });

    const candleData: CandlestickData<Time>[] = cleanBars.map((b) => ({
      time: b.date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }));
    candleSeries.setData(candleData);

    // Volume histogram at bottom 20%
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
      color: b.close >= b.open ? "rgba(4, 120, 87, 0.28)" : "rgba(185, 28, 28, 0.28)",
    }));
    volSeries.setData(volData);

    if (showMa5 && cleanBars.length >= 5) {
      const ma5 = chart.addLineSeries({
        color: "#0e7490",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      ma5.setData(computeSma(cleanBars, 5));
    }

    if (showMa20 && cleanBars.length >= 20) {
      const ma20 = chart.addLineSeries({
        color: "#d97706",
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      ma20.setData(computeSma(cleanBars, 20));
    }

    if (showMa60 && cleanBars.length >= 60) {
      const ma60 = chart.addLineSeries({
        color: "#475569",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      ma60.setData(computeSma(cleanBars, 60));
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

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          chart.applyOptions({ width: Math.floor(entry.contentRect.width) });
        }
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [cleanBars, height, showMa5, showMa20, showMa60]);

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
    <div>
      {/* Interactive OHLCV Readout & MA Toggles */}
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-line/70 pb-2 text-micro">
        {active ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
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

        <div className="flex items-center gap-1.5">
          {[
            { label: "MA5", active: showMa5, toggle: () => setShowMa5((v) => !v), color: "bg-[#0e7490]" },
            { label: "MA20", active: showMa20, toggle: () => setShowMa20((v) => !v), color: "bg-[#d97706]" },
            { label: "MA60", active: showMa60, toggle: () => setShowMa60((v) => !v), color: "bg-[#475569]" },
          ].map((m) => (
            <button
              key={m.label}
              type="button"
              onClick={m.toggle}
              className={clsx(
                "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-nano font-medium transition-colors",
                m.active
                  ? "border-lineStrong bg-white text-ink"
                  : "border-transparent bg-canvas text-mutedSoft",
              )}
            >
              <span className={clsx("h-1.5 w-1.5 rounded-full", m.color)} aria-hidden />
              {m.label}
            </button>
          ))}
        </div>
      </div>

      <div
        ref={containerRef}
        className="w-full overflow-hidden rounded-control"
        style={{ height }}
        aria-label="交互式 K 线与成交量图"
      />

      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
        <span>支持滚轮缩放与拖拽浏览 · 绿涨红跌 · 缺失交易日不插值</span>
        <span className="num">共 {fmtNumber(cleanBars.length, 0)} 根真实 K 线</span>
      </div>
    </div>
  );
}
