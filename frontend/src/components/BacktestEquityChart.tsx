"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { type BacktestResult } from "@/lib/api";
import { EmptyBlock, fmtMoney, inferCurrencyFromSymbol } from "@/components/ui";
import { usePreferences } from "@/lib/preferences";

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

export function BacktestEquityChart({ result }: { result: BacktestResult }) {
  const { isDark } = usePreferences();
  const points = result.equity_curve || [];
  const ccy = inferCurrencyFromSymbol(result.request?.symbol);
  const benchSelf =
    result.benchmark.source === "SELF_BUY_AND_HOLD" ||
    result.benchmark.source === "BUY_AND_HOLD_SELF";
  const benchUsable =
    result.benchmark.available &&
    result.benchmark.source !== "NONE" &&
    result.benchmark.source !== "BUY_AND_HOLD_SELF";

  if (!points.length) {
    return (
      <EmptyBlock
        title="没有可绘制的资金曲线"
        description="回测未返回净值序列。"
      />
    );
  }

  let benchRuns = 0;
  let pen = false;
  if (benchUsable) {
    for (const p of points) {
      if (p.benchmark == null) {
        pen = false;
      } else {
        if (!pen) benchRuns += 1;
        pen = true;
      }
    }
  }

  const chartData = points.map((p) => ({
    date: p.date,
    equity: Number(p.equity.toFixed(2)),
    benchmark: benchUsable && p.benchmark != null ? Number(p.benchmark.toFixed(2)) : null,
  }));

  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-3 px-1 text-micro text-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 bg-accent" aria-hidden />
          策略净值
        </span>
        {benchUsable ? (
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4 bg-mutedSoft" aria-hidden />
            基准（{result.benchmark.label}）
            {benchRuns > 1 ? (
              <span className="text-caution">· {benchRuns} 段，缺失日期已断开</span>
            ) : null}
          </span>
        ) : (
          <span className="text-caution">
            {benchSelf
              ? "当前标的即为基准自身，已对照买入持有收益"
              : "基准不可用，仅绘制策略净值"}
          </span>
        )}
        <span className="num ml-auto">
          初始资金 {fmtMoney(result.metrics.initial_capital, 2, ccy)}
        </span>
      </div>

      <div className="h-[280px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />
            <XAxis
              dataKey="date"
              tick={{ fontSize: 11, fill: tickColor }}
              tickLine={false}
              axisLine={{ stroke: gridColor }}
              minTickGap={36}
            />
            <YAxis
              orientation="right"
              domain={["auto", "auto"]}
              tickFormatter={compactMoney}
              tick={{ fontSize: 11, fill: tickColor }}
              tickLine={false}
              axisLine={false}
              width={56}
            />
            <Tooltip
              formatter={(value: unknown, name: unknown) => [
                typeof value === "number" ? fmtMoney(value, 2, ccy) : "—",
                name === "equity" ? "策略净值" : `基准 (${result.benchmark.label})`,
              ]}
              labelFormatter={(label) => `日期 ${label}`}
              labelStyle={{ color: isDark ? "#EAF2FB" : "#112440", fontWeight: 600 }}
              itemStyle={{ color: isDark ? "#B8CEE5" : "#2C4566" }}
              contentStyle={{
                fontSize: 12,
                borderRadius: 12,
                borderColor: isDark ? "rgba(112,160,214,0.28)" : "rgba(196,216,238,0.9)",
                background: isDark ? "rgba(13,24,41,0.96)" : "rgba(255,255,255,0.96)",
                color: isDark ? "#EAF2FB" : "#112440",
                boxShadow: isDark
                  ? "0 10px 28px rgba(0,0,0,0.48)"
                  : "0 8px 24px rgba(50,96,150,0.12)",
              }}
            />
            {benchUsable ? (
              <Line
                type="monotone"
                dataKey="benchmark"
                stroke={isDark ? "#92AECC" : "#7A96B5"}
                strokeWidth={1.6}
                dot={false}
                connectNulls={false}
                isAnimationActive={false}
              />
            ) : null}
            <Line
              type="monotone"
              dataKey="equity"
              stroke={isDark ? "#389BFF" : "#2486EC"}
              strokeWidth={2.4}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
