"use client";

import React, { useState } from "react";

interface Bar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

interface StockChartProps {
  bars: Bar[];
  symbol: string;
  onPeriodChange?: (period: string) => void;
  activePeriod?: string;
}

export default function StockChart({ bars, symbol, onPeriodChange, activePeriod = "1y" }: StockChartProps) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  if (!bars || bars.length === 0) {
    return (
      <div className="w-full h-80 bg-surface/50 border border-borderDark rounded-xl flex items-center justify-center text-slate-400">
        正在拉取 {symbol} 真实行情数据...
      </div>
    );
  }

  // Display max 80 bars for clean spacing
  const displayBars = bars.slice(-80);
  const minPrice = Math.min(...displayBars.map((b) => b.low)) * 0.98;
  const maxPrice = Math.max(...displayBars.map((b) => b.high)) * 1.02;
  const priceRange = maxPrice - minPrice || 1;

  const maxVolume = Math.max(...displayBars.map((b) => b.volume)) || 1;

  const width = 800;
  const height = 360;
  const chartHeight = 260;
  const volHeight = 80;
  const volTop = 270;
  const barWidth = Math.max(3, (width / displayBars.length) * 0.7);

  // Compute MA20
  const ma20Points = displayBars.map((b, i) => {
    if (i < 19) return null;
    const slice = displayBars.slice(i - 19, i + 1);
    const avg = slice.reduce((acc, curr) => acc + curr.close, 0) / 20;
    const x = (i / (displayBars.length - 1)) * (width - 40) + 20;
    const y = chartHeight - ((avg - minPrice) / priceRange) * chartHeight;
    return `${x},${y}`;
  }).filter(Boolean);

  const hoveredBar = hoverIndex !== null && hoverIndex >= 0 && hoverIndex < displayBars.length ? displayBars[hoverIndex] : displayBars[displayBars.length - 1];

  const periods = [
    { label: "1月", value: "1mo" },
    { label: "3月", value: "3mo" },
    { label: "半年", value: "6mo" },
    { label: "1年", value: "1y" },
    { label: "2年", value: "2y" },
  ];

  return (
    <div className="bg-surface/90 border border-borderDark rounded-xl p-4 shadow-xl">
      {/* Chart Top Header */}
      <div className="flex flex-wrap items-center justify-between border-b border-borderDark/60 pb-3 mb-3 gap-2">
        <div className="flex items-center space-x-3">
          <span className="font-bold text-lg text-white font-mono">{symbol}</span>
          <span className="text-xs text-slate-400 font-mono">日线 K线图表</span>
          <div className="hidden sm:flex items-center space-x-4 text-xs font-mono">
            <span className="flex items-center space-x-1">
              <span className="w-2.5 h-0.5 bg-amber-400 inline-block"></span>
              <span className="text-amber-400">MA20</span>
            </span>
          </div>
        </div>

        {/* Period Selector */}
        <div className="flex items-center space-x-1 bg-background/80 p-0.5 rounded-lg border border-borderDark/60">
          {periods.map((p) => (
            <button
              key={p.value}
              onClick={() => onPeriodChange && onPeriodChange(p.value)}
              className={`px-2.5 py-1 text-xs font-mono rounded transition-all ${
                activePeriod === p.value
                  ? "bg-accent/20 text-accent font-bold"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Hover Info Ribbon */}
      {hoveredBar && (
        <div className="flex items-center space-x-4 text-xs font-mono text-slate-300 py-1 mb-2 bg-surfaceLight/40 px-3 rounded">
          <span className="text-slate-400">{hoveredBar.date}</span>
          <span>开: <strong className="text-white">${hoveredBar.open.toFixed(2)}</strong></span>
          <span>高: <strong className="text-white">${hoveredBar.high.toFixed(2)}</strong></span>
          <span>低: <strong className="text-white">${hoveredBar.low.toFixed(2)}</strong></span>
          <span>收: <strong className={hoveredBar.close >= hoveredBar.open ? "text-bullish" : "text-bearish"}>${hoveredBar.close.toFixed(2)}</strong></span>
          <span>量: <strong className="text-white">{(hoveredBar.volume / 1e6).toFixed(2)}M</strong></span>
        </div>
      )}

      {/* SVG Candlestick Canvas */}
      <div className="relative w-full overflow-hidden">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full h-auto select-none"
          onMouseLeave={() => setHoverIndex(null)}
        >
          {/* Horizontal Grid lines */}
          {[0, 0.25, 0.5, 0.75, 1].map((ratio, idx) => {
            const y = chartHeight * (1 - ratio);
            const priceVal = minPrice + priceRange * ratio;
            return (
              <g key={idx}>
                <line x1="0" y1={y} x2={width} y2={y} stroke="#1e293b" strokeDasharray="3 3" />
                <text x={width - 50} y={y - 4} fill="#64748b" fontSize="10" fontFamily="monospace">
                  ${priceVal.toFixed(1)}
                </text>
              </g>
            );
          })}

          {/* Volume divider */}
          <line x1="0" y1={volTop - 5} x2={width} y2={volTop - 5} stroke="#334155" />

          {/* Candlesticks & Volumes */}
          {displayBars.map((bar, i) => {
            const x = (i / (displayBars.length - 1)) * (width - 40) + 20;
            const isUp = bar.close >= bar.open;
            const color = isUp ? "#10b981" : "#f43f5e";

            // Price coordinates
            const yHigh = chartHeight - ((bar.high - minPrice) / priceRange) * chartHeight;
            const yLow = chartHeight - ((bar.low - minPrice) / priceRange) * chartHeight;
            const yOpen = chartHeight - ((bar.open - minPrice) / priceRange) * chartHeight;
            const yClose = chartHeight - ((bar.close - minPrice) / priceRange) * chartHeight;

            const rectY = Math.min(yOpen, yClose);
            const rectHeight = Math.max(2, Math.abs(yClose - yOpen));

            // Volume coordinates
            const volBarHeight = (bar.volume / maxVolume) * volHeight;
            const volY = height - volBarHeight;

            return (
              <g
                key={i}
                onMouseEnter={() => setHoverIndex(i)}
                className="cursor-crosshair"
              >
                {/* Wick */}
                <line x1={x} y1={yHigh} x2={x} y2={yLow} stroke={color} strokeWidth="1" />
                {/* Candle Body */}
                <rect
                  x={x - barWidth / 2}
                  y={rectY}
                  width={barWidth}
                  height={rectHeight}
                  fill={color}
                  rx="1"
                />
                {/* Volume bar */}
                <rect
                  x={x - barWidth / 2}
                  y={volY}
                  width={barWidth}
                  height={volBarHeight}
                  fill={color}
                  opacity="0.5"
                />
              </g>
            );
          })}

          {/* MA20 Curve */}
          {ma20Points.length > 1 && (
            <polyline
              points={ma20Points.join(" ")}
              fill="none"
              stroke="#fbbf24"
              strokeWidth="1.5"
              strokeLinecap="round"
              opacity="0.8"
            />
          )}
        </svg>
      </div>
    </div>
  );
}
