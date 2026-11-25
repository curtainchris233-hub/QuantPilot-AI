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

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

export function BacktestEquityChart({ result }: { result: BacktestResult }) {
  const points = result.equity_curve || [];
  const ccy = inferCurrencyFromSymbol(result.request?.symbol);
  // 基准不可用或降级为 BUY_AND_HOLD_SELF 时，一个对比点都不画。
  const benchDegraded = result.benchmark.source === "BUY_AND_HOLD_SELF";
  const benchUsable =
    result.benchmark.available &&
    result.benchmark.source !== "NONE" &&
    !benchDegraded;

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
            {benchDegraded
              ? "降级基准不绘制：不是真实指数，画出来会被误读为大盘对比"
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
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(98,132,169,0.18)" />
            <XAxis
              dataKey="date"
              tick={{ fontSize: 10.5, fill: "#536C8A" }}
              tickLine={false}
              axisLine={{ stroke: "rgba(98,132,169,0.18)" }}
              minTickGap={36}
            />
            <YAxis
              orientation="right"
              domain={["auto", "auto"]}
              tickFormatter={compactMoney}
              tick={{ fontSize: 10.5, fill: "#536C8A" }}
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
              contentStyle={{
                fontSize: 12,
                borderRadius: 12,
                borderColor: "rgba(255,255,255,0.9)",
                background: "rgba(255,255,255,0.92)",
                boxShadow: "0 8px 24px rgba(50,96,150,0.12)",
              }}
            />
            {benchUsable ? (
              <Line
                type="monotone"
                dataKey="benchmark"
                stroke="#8AA3BE"
                strokeWidth={1.6}
                dot={false}
                connectNulls={false}
                isAnimationActive={false}
              />
            ) : null}
            <Line
              type="monotone"
              dataKey="equity"
              stroke="#2486EC"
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
