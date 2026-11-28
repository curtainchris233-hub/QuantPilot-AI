"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { type ScoreResult } from "@/lib/api";
import { usePrefersReducedMotion } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";

const FACTOR_LABELS: Record<string, string> = {
  quality: "基本面质量",
  profitability: "盈利能力",
  growth: "成长性",
  health: "财务健康",
  valuation: "估值合理",
  cash_flow: "现金流",
  trend: "多周期趋势",
  ma_alignment: "均线排列",
  rsi_macd: "RSI/MACD",
  volume_surge: "量能配合",
  breakout: "突破结构",
  momentum: "相对强弱",
  volatility: "波动风险",
  max_drawdown: "回撤风险",
  valuation_risk: "估值风险",
  event_risk: "财报事件",
  systemic_risk: "大盘系统",
};

function barColor(value: number, invertRisk: boolean, isDark: boolean): string {
  if (invertRisk) {
    if (value >= 70) return isDark ? "#F46678" : "#C73249";
    if (value >= 50) return isDark ? "#F7B644" : "#96540C";
    return isDark ? "#2CD488" : "#13834F";
  }
  if (value >= 75) return isDark ? "#2CD488" : "#13834F";
  if (value >= 55) return isDark ? "#389BFF" : "#2486EC";
  if (value >= 40) return isDark ? "#F7B644" : "#96540C";
  return isDark ? "#F46678" : "#C73249";
}

export function ScoreBreakdownChart({ score }: { score: ScoreResult }) {
  const reduced = usePrefersReducedMotion();
  const { isDark } = usePreferences();
  const invData = Object.entries(score.breakdown?.investment || {}).map(([k, v]) => ({
    key: k,
    label: FACTOR_LABELS[k] || k,
    score: Number(v.toFixed(1)),
  }));
  const timData = Object.entries(score.breakdown?.timing || {}).map(([k, v]) => ({
    key: k,
    label: FACTOR_LABELS[k] || k,
    score: Number(v.toFixed(1)),
  }));
  const riskData = Object.entries(score.breakdown?.risk || {}).map(([k, v]) => ({
    key: k,
    label: FACTOR_LABELS[k] || k,
    score: Number(v.toFixed(1)),
  }));

  const panels = [
    { title: "投资价值因子（高=优）", data: invData, invert: false },
    { title: "交易时机因子（高=优）", data: timData, invert: false },
    { title: "风险因子（高=风险大）", data: riskData, invert: true },
  ];

  const axisTickColor = isDark ? "#B8CEE5" : "#2C4566";
  const xTickColor = isDark ? "#92AECC" : "#445E7D";
  const gridStroke = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  return (
    <div className="grid gap-3 md:grid-cols-3">
      {panels.map((p) => (
        <div
          key={p.title}
          className="rounded-subcard border border-line bg-panelAlt/90 p-2.5"
        >
          <div className="mb-2 text-micro font-semibold text-inkSoft">{p.title}</div>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={p.data}
                layout="vertical"
                margin={{ top: 2, right: 14, left: 4, bottom: 2 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} horizontal={false} />
                <XAxis
                  type="number"
                  domain={[0, 100]}
                  tick={{ fontSize: 10.5, fill: xTickColor }}
                  axisLine={{ stroke: gridStroke }}
                  tickLine={false}
                />
                <YAxis
                  type="category"
                  dataKey="label"
                  width={70}
                  tick={{ fontSize: 11.5, fill: axisTickColor }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  formatter={(val: unknown) => [`${val} / 100`, "分项得分"]}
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
                <Bar
                  dataKey="score"
                  radius={[0, 4, 4, 0]}
                  barSize={14}
                  isAnimationActive={!reduced}
                  animationDuration={360}
                  animationEasing="ease-out"
                >
                  {p.data.map((entry) => (
                    <Cell key={entry.key} fill={barColor(entry.score, p.invert, isDark)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      ))}
    </div>
  );
}
