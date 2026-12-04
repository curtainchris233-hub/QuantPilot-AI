"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Bar } from "@/lib/api";
import type { IndexSpec } from "@/lib/markets";
import { seriesColor } from "@/lib/markets";

interface SeriesPoint {
  x: number;
  y: number;
}

interface Series {
  spec: IndexSpec;
  points: SeriesPoint[];
  totalPct: number | null;
  color: string;
}

const H = 150;
const PAD_L = 42;
const PAD_R = 8;
const PAD_T = 8;
const PAD_B = 22;

function toSeries(spec: IndexSpec, bars: Bar[], index: number): Series {
  const closes = (bars || [])
    .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) && b.close > 0 ? b.close : null))
    .filter((v): v is number => v !== null);
  const trimmed = closes.slice(-20);
  const first = trimmed[0];
  const pts: SeriesPoint[] = trimmed.map((v, i) => ({
    x: i,
    y: first > 0 ? ((v - first) / first) * 100 : 0,
  }));
  return {
    spec,
    points: pts,
    totalPct: pts.length > 1 ? pts[pts.length - 1].y : null,
    color: seriesColor(spec.symbol, index),
  };
}

function fmtAxisPct(v: number): string {
  const rounded = Math.abs(v) < 0.05 ? 0 : v;
  return `${rounded > 0 ? "+" : ""}${rounded.toFixed(1)}%`;
}

/**
 * Cross-market 20-day comparison chart. Each line is normalised to its own
 * first close inside the window, so different index levels stay comparable.
 * Renders honest "no data" states instead of drawing a synthetic curve.
 */
export function MarketComparisonChart({
  specs,
  barsBySymbol,
  loading,
}: {
  specs: readonly IndexSpec[];
  barsBySymbol: Record<string, Bar[]>;
  loading: boolean;
}) {
  // 1:1 pixel mapping keeps SVG text undistorted at any card width.
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [W, setW] = useState(360);
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const apply = () => setW(Math.max(220, Math.round(el.clientWidth)));
    apply();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(apply);
    ro.observe(el);
    return () => ro.disconnect();
  }, [loading, specs.length]);

  const series = useMemo(
    () => specs.map((spec, i) => toSeries(spec, barsBySymbol[spec.symbol] || [], i)),
    [specs, barsBySymbol],
  );
  const withData = series.filter((s) => s.points.length >= 2);

  const yRange = useMemo(() => {
    if (withData.length === 0) return { min: -2, max: 2 };
    let min = 0;
    let max = 0;
    for (const s of withData) {
      for (const p of s.points) {
        if (p.y < min) min = p.y;
        if (p.y > max) max = p.y;
      }
    }
    const pad = Math.max(0.6, (max - min) * 0.12);
    const lo = Math.floor((min - pad) * 2) / 2;
    const hi = Math.ceil((max + pad) * 2) / 2;
    return { min: lo, max: hi };
  }, [withData]);

  const maxLen = Math.max(2, ...series.map((s) => s.points.length));
  const xAt = (i: number) => {
    const innerW = W - PAD_L - PAD_R;
    return PAD_L + (maxLen <= 1 ? 0 : (i / (maxLen - 1)) * innerW);
  };
  const yAt = (v: number) => {
    const innerH = H - PAD_T - PAD_B;
    const span = yRange.max - yRange.min || 1;
    return PAD_T + innerH - ((v - yRange.min) / span) * innerH;
  };

  const ticks = useMemo(() => {
    const span = yRange.max - yRange.min || 1;
    const step = span > 8 ? 2 : span > 4 ? 1 : 0.5;
    const out: number[] = [];
    for (let v = Math.ceil(yRange.min / step) * step; v <= yRange.max + 0.001; v += step) {
      out.push(Math.round(v * 100) / 100);
    }
    return out;
  }, [yRange]);

  const xLabels = useMemo(() => {
    const bars = specs
      .map((sp) => (barsBySymbol[sp.symbol] || []).slice(-20))
      .sort((a, b) => b.length - a.length)[0];
    if (!bars || bars.length === 0) return [] as { i: number; label: string }[];
    const idx = [0, Math.round((bars.length - 1) * 0.25), Math.round((bars.length - 1) * 0.5), Math.round((bars.length - 1) * 0.75), bars.length - 1];
    const seen = new Set<number>();
    return idx
      .filter((i) => {
        if (seen.has(i)) return false;
        seen.add(i);
        return true;
      })
      .map((i) => {
        const date = bars[i]?.date || "";
        return { i, label: date.length >= 10 ? date.slice(5) : date };
      });
  }, [specs, barsBySymbol]);

  if (loading) {
    return (
      <div className="flex h-[150px] items-center justify-center rounded-subcard bg-panelAlt text-nano text-muted">
        正在加载近 20 日跨市场行情…
      </div>
    );
  }

  if (withData.length === 0) {
    return (
      <div className="flex h-[150px] flex-col items-center justify-center gap-1 rounded-subcard border border-line bg-panelAlt px-3 text-center">
        <span className="text-micro font-medium text-inkSoft">近 20 日对比数据暂不可用</span>
        <span className="text-nano text-muted">行情源本次未返回足够的历史收盘价，未绘制任何替代曲线。</span>
      </div>
    );
  }

  return (
    <div ref={wrapRef} className="flex min-w-0 flex-1 items-start gap-3">
      <svg
        width={W}
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        className="min-w-0 shrink"
        role="img"
        aria-label="主要市场近20日累计涨跌幅对比图"
        >
        {ticks.map((t) => (
          <g key={`tick-${t}`}>
            <line
              x1={PAD_L}
              x2={W - PAD_R}
              y1={yAt(t)}
              y2={yAt(t)}
              stroke="rgb(var(--qp-line-rgb) / 0.9)"
              strokeWidth={1}
            />
            <text x={PAD_L - 6} y={yAt(t) + 3.5} textAnchor="end" fill="rgb(var(--qp-muted-rgb))" fontSize={9}>
              {fmtAxisPct(t)}
            </text>
          </g>
        ))}
        {xLabels.map((xl) => (
          <text
            key={`xl-${xl.i}`}
            x={xAt(xl.i)}
            y={H - 6}
            textAnchor="middle"
            fill="rgb(var(--qp-muted-rgb))" fontSize={9}
          >
            {xl.label}
          </text>
        ))}
        {withData.map((s) => (
          <polyline
            key={s.spec.symbol}
            fill="none"
            stroke={s.color}
            strokeWidth={1.8}
            strokeLinejoin="round"
            strokeLinecap="round"
            points={s.points.map((p) => `${xAt(p.x).toFixed(2)},${yAt(p.y).toFixed(2)}`).join(" ")}
          />
        ))}
      </svg>

      <ul className="w-[112px] shrink-0 space-y-2.5 pt-1">
        {series.map((s) => (
          <li key={s.spec.symbol} className="flex items-center gap-1.5">
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: s.color }}
              aria-hidden
            />
            <span className="min-w-0 flex-1 whitespace-nowrap text-nano font-medium text-inkSoft">{s.spec.label}</span>
            <span
              className={`num shrink-0 text-nano font-semibold ${
                s.totalPct === null ? "text-muted" : s.totalPct > 0 ? "text-up" : s.totalPct < 0 ? "text-down" : "text-muted"
              }`}
            >
              {s.totalPct === null ? "不可用" : `${s.totalPct > 0 ? "+" : ""}${s.totalPct.toFixed(2)}%`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
