"use client";

import clsx from "clsx";
import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  DownloadCloud,
  Play,
  ShieldCheck,
  Sparkles,
  TrendingDown,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  EngineEvolutionRunResponse,
  EnginePortfolioBacktestResponse,
  LocalJobRecord,
} from "@/lib/api";
import { Button, EmptyBlock, Pill, Sparkline, fmtNumber, type PillTone } from "@/components/ui";
import { usePreferences } from "@/lib/preferences";
import {
  factorAvailabilityLabel,
  factorAvailabilityTone,
  factorAvailabilityWindow,
  summarizeFactorAvailability,
} from "./factorAvailability";

/* =========================== 任务四态（未运行/执行中/已完成/失败） =========================== */

export type BacktestTaskState = "idle" | "running" | "done" | "failed";

export const TASK_STATE_META: Record<
  BacktestTaskState,
  { label: string; tone: PillTone; hint: string }
> = {
  idle: { label: "未运行", tone: "neutral", hint: "尚未运行回测，结果区显示不可用" },
  running: { label: "执行中", tone: "accent", hint: "正在后台拉取行情并撮合，可离开页面" },
  done: { label: "已完成", tone: "positive", hint: "回测已完成，以下为真实历史模拟结果" },
  failed: { label: "失败", tone: "negative", hint: "回测失败，原因见下方提示" },
};

export function resolveBacktestTaskState(args: {
  btResult: EnginePortfolioBacktestResponse | null;
  running: boolean;
  errorMsg: string | null;
}): BacktestTaskState {
  if (args.running) return "running";
  if (args.errorMsg) return "failed";
  if (args.btResult) return "done";
  return "idle";
}

export function TaskStatePill({
  state,
  progress,
  className,
}: {
  state: BacktestTaskState;
  progress?: string;
  className?: string;
}) {
  const meta = TASK_STATE_META[state];
  const Icon =
    state === "running" ? Clock3 : state === "done" ? CheckCircle2 : state === "failed" ? AlertTriangle : ShieldCheck;
  return (
    <Pill tone={meta.tone} className={clsx("gap-1", className)} title={meta.hint}>
      <Icon className="h-3 w-3" aria-hidden />
      {meta.label}
      {progress ? <span className="num opacity-90">· {progress}</span> : null}
    </Pill>
  );
}

function jobProgressText(job: LocalJobRecord | null): string | undefined {
  if (!job) return undefined;
  const total = Math.max(1, job.progress_total || 1);
  return `${Math.min(100, Math.round(((job.progress_done || 0) / total) * 100))}%`;
}

/* =============================== 净值曲线（含基准） =============================== */

function normalizeCurve(
  points: { date: string; equity: number; benchmark: number; drawdown_pct: number }[],
  base: number,
) {
  const safeBase = base > 0 ? base : 1;
  return points.map((p) => ({
    date: p.date,
    nav: p.equity / safeBase,
    bench: typeof p.benchmark === "number" && p.benchmark > 0 ? p.benchmark / safeBase : null,
    drawdown: -Math.abs(p.drawdown_pct ?? 0),
  }));
}

/** 绘图区在容器内的垂直占比：上边距 24px、下边距 26px（与 LineChart margin 一致）。 */
const PLOT_TOP = 24;
const PLOT_BOTTOM = 26;
const CHART_HEIGHT = 142;

function endLabelTop(value: number | null, min: number, max: number): number {
  if (value === null || !Number.isFinite(value) || max <= min) return 40;
  const ratio = (max - value) / (max - min);
  const px = PLOT_TOP + ratio * (CHART_HEIGHT - PLOT_TOP - PLOT_BOTTOM);
  return Math.max(PLOT_TOP - 4, Math.min(CHART_HEIGHT - PLOT_BOTTOM - 4, px));
}

/**
 * 净值坐标轴刻度：按绘图区高度决定刻度密度（约 38px 一档），
 * 既不挤成一团，也不会只剩两三条无法读数的网格线。
 */
function navTicks(min: number, max: number): number[] {
  const span = Math.max(0.02, max - min);
  const candidates = [0.05, 0.1, 0.2, 0.25, 0.4, 0.5, 0.6, 0.8, 1, 1.5, 2, 2.5, 5];
  // 取「最多 5 条网格线」里最细的一档，避免挤成一团也避免只剩两条
  const step = candidates.find((c) => Math.floor(span / c + 1e-9) <= 4) ?? 5;
  const start = Math.ceil(min / step) * step;
  const ticks: number[] = [];
  for (let v = start; v <= max + step / 4; v += step) ticks.push(Math.round(v * 100) / 100);
  return ticks.length >= 2 ? ticks : [min, max];
}

export function EquityCurveCard({
  result,
  evolution,
  running,
}: {
  result: EnginePortfolioBacktestResponse | null;
  evolution: EngineEvolutionRunResponse | null;
  running: boolean;
}) {
  const { isDark } = usePreferences();
  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  const curve = useMemo(() => {
    if (!result) return [];
    return normalizeCurve(result.equity_curve, result.metrics.initial_capital);
  }, [result]);

  const domain = useMemo(() => {
    if (curve.length === 0) return [0.98, 1.02];
    const values = curve.flatMap((p) => (p.bench !== null ? [p.nav, p.bench] : [p.nav]));
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    const pad = Math.max(0.02, (hi - lo) * 0.08);
    return [Math.max(0, Math.floor((lo - pad) * 20) / 20), Math.ceil((hi + pad) * 20) / 20];
  }, [curve]);

  const last = curve[curve.length - 1];
  const benchNav = last?.bench ?? null;
  const benchPct = useMemo(() => {
    if (!result) return null;
    const first = result.equity_curve.find((p) => typeof p.benchmark === "number" && p.benchmark > 0);
    if (!first) return null;
    const lastPoint = [...result.equity_curve].reverse().find((p) => typeof p.benchmark === "number" && p.benchmark > 0);
    if (!lastPoint) return null;
    return (lastPoint.benchmark / first.benchmark - 1) * 100;
  }, [result]);

  // 两条线末端接近时把标签错开，避免互相遮挡（数值本身仍是真实末端净值）
  const labelShift = useMemo(() => {
    const a = endLabelTop(last?.nav ?? null, domain[0], domain[1]);
    const b = endLabelTop(benchNav, domain[0], domain[1]);
    return Math.abs(a - b) < 22 ? { up: 13, down: 13 } : { up: 0, down: 0 };
  }, [last, benchNav, domain]);

  const split = evolution?.windows?.out_of_sample?.start;
  const splitDate = useMemo(() => {
    if (!split || curve.length === 0) return null;
    const target = split.slice(0, 10);
    return curve.some((p) => p.date >= target) ? target : null;
  }, [split, curve]);

  return (
    <section data-design-region="净值曲线" aria-label="净值曲线" className="glass-card min-w-0 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-lead font-semibold text-ink">
          净值曲线对比
          <Pill tone="neutral">历史回测</Pill>
        </h2>
        {result ? (
          <div className="flex flex-wrap items-center gap-3 text-nano text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-full bg-accent" aria-hidden />
              策略净值
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-full bg-[#7C3AED]" aria-hidden />
              基准（{result.metrics.benchmark_symbol || "未设"}）
            </span>
          </div>
        ) : null}
      </div>

      {result && curve.length > 1 ? (
        <div className="relative mt-1">
          {splitDate && evolution ? (
            <div className="pointer-events-none absolute inset-x-0 top-1 z-10 flex items-center justify-between px-2 text-nano">
              <span className="mx-auto rounded-pill bg-accentSoft/85 px-2 py-0.5 font-medium text-accentStrong">
                样本内（{evolution.windows.in_sample.start} 至 {evolution.windows.out_of_sample.start}）
              </span>
              <span className="mx-auto rounded-pill bg-positiveSoft/85 px-2 py-0.5 font-medium text-positive">
                样本外（{evolution.windows.out_of_sample.start} 至 {evolution.windows.out_of_sample.end}）
              </span>
            </div>
          ) : null}

          <div
            className="absolute right-1 z-20 -translate-y-1/2"
            style={{ top: endLabelTop(last?.nav ?? null, domain[0], domain[1]) - labelShift.up }}
          >
            <span className="num rounded-pill bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-onAccent shadow-subcard">
              {(last?.nav ?? 0).toFixed(4)}（{result.metrics.total_return_pct >= 0 ? "+" : ""}
              {result.metrics.total_return_pct}%）
            </span>
          </div>
          {benchNav !== null ? (
            <div
              className="absolute right-1 z-10 -translate-y-1/2"
              style={{ top: endLabelTop(benchNav, domain[0], domain[1]) + labelShift.down }}
            >
              <span className="num rounded-pill bg-[#7C3AED] px-1.5 py-0.5 text-[10px] font-semibold text-white shadow-subcard">
                {benchNav.toFixed(4)}（{benchPct !== null && benchPct >= 0 ? "+" : ""}
                {benchPct !== null ? benchPct.toFixed(2) : "不可用"}%）
              </span>
            </div>
          ) : null}

          <div className="w-full" style={{ height: CHART_HEIGHT }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={curve} margin={{ top: PLOT_TOP, right: 104, left: 0, bottom: PLOT_BOTTOM }}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10.5, fill: tickColor }}
                  tickFormatter={(v: string) => String(v).slice(0, 7)}
                  tickLine={false}
                  axisLine={{ stroke: gridColor }}
                  minTickGap={42}
                />
                <YAxis
                  domain={domain}
                  ticks={navTicks(domain[0], domain[1])}
                  interval={0}
                  tick={{ fontSize: 10.5, fill: tickColor }}
                  tickFormatter={(v: number) => v.toFixed(1)}
                  tickLine={false}
                  axisLine={false}
                  width={34}
                />
                <Tooltip
                  formatter={(value: unknown, name: unknown) => [
                    typeof value === "number" ? value.toFixed(4) : "不可用",
                    name === "nav" ? "策略净值" : `基准（${result.metrics.benchmark_symbol}）`,
                  ]}
                  labelFormatter={(label) => `日期 ${label}`}
                  contentStyle={{
                    backgroundColor: isDark ? "#0D1A2B" : "#FFFFFF",
                    borderColor: gridColor,
                    borderRadius: "10px",
                    fontSize: 12,
                  }}
                />
                {splitDate ? (
                  <ReferenceLine x={splitDate} stroke={tickColor} strokeDasharray="4 4" strokeOpacity={0.7} />
                ) : null}
                <Line type="monotone" dataKey="nav" stroke="#2563EB" strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line
                  type="monotone"
                  dataKey="bench"
                  stroke="#7C3AED"
                  strokeWidth={1.8}
                  dot={false}
                  connectNulls
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      ) : (
        <div className="mt-2">
          <EmptyBlock
            title={running ? "回测执行中，净值曲线待生成" : "净值曲线不可用"}
            description={
              running
                ? "后台任务完成后自动绘制；离开页面不会中断任务。"
                : result
                  ? "后端本次未返回净值序列，不绘制替代曲线。"
                  : "先在左侧配置参数并运行回测，这里才会出现真实历史净值与基准对比。"
            }
          />
        </div>
      )}
    </section>
  );
}

/* ================================ 回撤走势 ================================ */

export function DrawdownCard({ result, running }: { result: EnginePortfolioBacktestResponse | null; running: boolean }) {
  const { isDark } = usePreferences();
  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  const series = useMemo(() => {
    if (!result) return [];
    return result.equity_curve.map((p) => ({ date: p.date, dd: -Math.abs(p.drawdown_pct ?? 0) }));
  }, [result]);

  const worst = useMemo(() => {
    if (series.length === 0) return null;
    let minIdx = 0;
    series.forEach((p, i) => {
      if (p.dd < series[minIdx].dd) minIdx = i;
    });
    return { index: minIdx, value: series[minIdx].dd, ratioX: series.length > 1 ? minIdx / (series.length - 1) : 0.5 };
  }, [series]);

  const worstTop = useMemo(() => {
    if (!series.length) return 60;
    const min = Math.min(...series.map((p) => p.dd));
    const lo = Math.min(-5, Math.floor(min / 5) * 5);
    const plotH = 118 - 12;
    return Math.min(118 - 26, 6 + (min / lo) * plotH);
  }, [series]);

  const yMin = useMemo(() => {
    if (series.length === 0) return -20;
    return Math.min(-5, Math.floor(Math.min(...series.map((p) => p.dd)) / 5) * 5);
  }, [series]);

  const yTicks = useMemo(() => {
    const span = Math.abs(yMin);
    const candidates = [2, 2.5, 5, 10, 20, 25, 50];
    const step = candidates.find((c) => Math.floor(span / c + 1e-9) <= 4) ?? 50;
    const ticks: number[] = [];
    for (let v = 0; v >= yMin - 1e-9; v -= step) ticks.push(Math.round(v));
    return ticks;
  }, [yMin]);

  return (
    <section data-design-region="回撤走势" aria-label="回撤走势" className="glass-card flex min-w-0 flex-col p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-lead font-semibold text-ink">
          回撤走势
          <Pill tone="neutral">历史回测</Pill>
        </h2>
        {result ? (
          <span className="num text-nano text-muted">
            最深回撤 {result.metrics.max_drawdown_pct == null ? "不可用" : `-${result.metrics.max_drawdown_pct}%`}
          </span>
        ) : null}
      </div>

      {result && series.length > 1 ? (
        <div className="relative mt-1.5 min-w-0">
          {worst ? (
            <div
              className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full"
              style={{ left: `${Math.min(86, Math.max(14, worst.ratioX * 100))}%`, top: worstTop }}
            >
              <span className="num inline-flex items-center gap-1 rounded-pill border border-negative/30 bg-negativeSoft px-1.5 py-0.5 text-[10px] font-semibold text-negative shadow-subcard">
                <TrendingDown className="h-2.5 w-2.5" aria-hidden />
                最大回撤: {worst.value.toFixed(2)}%
              </span>
            </div>
          ) : null}
          <div className="h-[118px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: tickColor }}
                  tickFormatter={(v: string) => String(v).slice(0, 7)}
                  tickLine={false}
                  axisLine={{ stroke: gridColor }}
                  minTickGap={40}
                />
                <YAxis
                  domain={[yMin, 0]}
                  tick={{ fontSize: 10, fill: tickColor }}
                  tickFormatter={(v: number) => `${v}%`}
                  tickLine={false}
                  axisLine={false}
                  width={40}
                  ticks={yTicks}
                  interval={0}
                />
                <Tooltip
                  formatter={(value: unknown) => [
                    typeof value === "number" ? `${value.toFixed(2)}%` : "不可用",
                    "动态回撤",
                  ]}
                  labelFormatter={(label) => `日期 ${label}`}
                  contentStyle={{
                    backgroundColor: isDark ? "#0D1A2B" : "#FFFFFF",
                    borderColor: gridColor,
                    borderRadius: "10px",
                    fontSize: 12,
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="dd"
                  stroke="#EF4444"
                  fill="rgba(239,68,68,0.16)"
                  strokeWidth={1.4}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      ) : (
        <div className="mt-2 flex-1">
          <EmptyBlock
            title={running ? "回测执行中，回撤曲线待生成" : "回撤走势不可用"}
            description={
              running ? "任务完成后自动绘制真实历史回撤。" : "运行回测后可查看逐日回撤与最深回撤位置。"
            }
          />
        </div>
      )}
    </section>
  );
}

/* ============================ 成交记录 / 样本外 / 成本检验 ============================ */

type DetailTab = "trades" | "oos" | "cost";

const DETAIL_TABS: { id: DetailTab; label: string }[] = [
  { id: "trades", label: "成交记录" },
  { id: "oos", label: "样本外表现" },
  { id: "cost", label: "成本压力测试" },
];

function directionPill(side: string) {
  const isBuy = side === "BUY";
  return <Pill tone={isBuy ? "positive" : "negative"}>{isBuy ? "买入" : "卖出"}</Pill>;
}

function OosSection({
  evolution,
  runningEvolution,
  onRunEvolution,
}: {
  evolution: EngineEvolutionRunResponse | null;
  runningEvolution: boolean;
  onRunEvolution: () => void;
}) {
  if (!evolution) {
    return (
      <div className="p-3">
        <EmptyBlock
          title={runningEvolution ? "样本外验证执行中" : "尚未执行样本外验证"}
          description={
            runningEvolution
              ? "样本内寻优 → 滚动样本外验真 → 盲测保留区终审，完成后这里显示三段检验结果。"
              : "样本外验证用「训练区间之外」的行情复检策略，避免只靠运气好看的假高收益。"
          }
        />
        {!runningEvolution ? (
          <div className="mt-2 flex justify-center">
            <Button
              variant="secondary"
              size="sm"
              icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
              onClick={onRunEvolution}
            >
              运行样本外验证（参数进化）
            </Button>
          </div>
        ) : null}
      </div>
    );
  }

  const rows: { label: string; range: string; metrics: EnginePortfolioBacktestResponse["metrics"] }[] = [
    { label: "样本内", range: `${evolution.windows.in_sample.start} ~ ${evolution.windows.in_sample.end}`, metrics: evolution.champion.is_metrics },
    { label: "滚动样本外", range: `${evolution.windows.out_of_sample.start} ~ ${evolution.windows.out_of_sample.end}`, metrics: evolution.champion.oos_metrics },
    { label: "盲测保留区", range: `${evolution.windows.holdout_blind.start} ~ ${evolution.windows.holdout_blind.end}`, metrics: evolution.champion.holdout_metrics },
  ];

  return (
    <div className="p-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5">
        <span className="text-micro text-muted">
          冠军参数三段检验 · 稳健分 <span className="num text-ink">{evolution.champion.robustness_score.toFixed(2)}</span>
        </span>
        <Pill tone={evolution.verdict === "PASS" ? "positive" : evolution.verdict === "WARN" ? "caution" : "negative"}>
          {evolution.verdict === "PASS" ? "通过盲测" : evolution.verdict === "WARN" ? "谨慎观察" : "不建议启用"}
        </Pill>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[420px] text-micro">
          <thead>
            <tr className="border-b border-line text-nano text-muted">
              <th className="py-1 text-left font-medium">区间</th>
              <th className="py-1 text-right font-medium">收益</th>
              <th className="py-1 text-right font-medium">最大回撤</th>
              <th className="py-1 text-right font-medium">夏普</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-line/60 last:border-0">
                <td className="py-1.5">
                  <span className="font-medium text-ink">{row.label}</span>
                  <span className="num block text-[10px] text-muted">{row.range}</span>
                </td>
                <td
                  className={clsx(
                    "num py-1.5 text-right font-semibold",
                    row.metrics.total_return_pct >= 0 ? "text-up" : "text-down",
                  )}
                >
                  {row.metrics.total_return_pct >= 0 ? "+" : ""}
                  {row.metrics.total_return_pct}%
                </td>
                <td className="num py-1.5 text-right text-negative">
                  {row.metrics.max_drawdown_pct == null ? "—" : `-${row.metrics.max_drawdown_pct}%`}
                </td>
                <td className="num py-1.5 text-right text-ink">{fmtNumber(row.metrics.sharpe_ratio, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1.5 text-[10px] leading-relaxed text-muted">{evolution.verdict_summary_zh}</p>
    </div>
  );
}

function CostSection({ result }: { result: EnginePortfolioBacktestResponse | null }) {
  const stress = result?.cost_stress_2x;
  if (!result) {
    return (
      <div className="p-3">
        <EmptyBlock title="成本压力测试不可用" description="运行回测后可查看 1 倍与 2 倍摩擦成本下的净收益对比。" />
      </div>
    );
  }
  if (!stress) {
    return (
      <div className="p-3">
        <EmptyBlock
          title="本次未返回双倍成本检验"
          description="后端本次回测未附带 2 倍摩擦成本对照，这里不展示推测数字。可改用「防过拟合参数进化」获取成本压力结论。"
        />
      </div>
    );
  }
  const items = [
    { label: "1 倍摩擦净收益", value: `${stress.net_return_1x_pct >= 0 ? "+" : ""}${stress.net_return_1x_pct}%` },
    { label: "2 倍摩擦净收益", value: `${stress.net_return_2x_pct >= 0 ? "+" : ""}${stress.net_return_2x_pct}%` },
    { label: "收益侵蚀", value: `-${stress.return_erosion_pct}%` },
    { label: "夏普 1x → 2x", value: `${stress.sharpe_1x.toFixed(2)} → ${stress.sharpe_2x.toFixed(2)}` },
    { label: "成本拖累 1x → 2x", value: `-${stress.cost_drag_1x_pct}% → -${stress.cost_drag_2x_pct}%` },
  ];
  return (
    <div className="p-2.5">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className="text-micro text-muted">把手续费与滑点翻倍后是否还能赚钱</span>
        <Pill tone={stress.survives_2x_cost ? "positive" : "caution"}>
          {stress.survives_2x_cost ? "能扛住 2 倍成本" : "2 倍成本下转弱"}
        </Pill>
      </div>
      <dl className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
        {items.map((item) => (
          <div key={item.label} className="rounded-subcard border border-line bg-panelAlt/60 px-2 py-1.5">
            <dt className="text-[10px] text-muted">{item.label}</dt>
            <dd className="num text-micro font-semibold text-ink">{item.value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-1.5 text-[10px] leading-relaxed text-muted">{stress.summary_plain_zh}</p>
    </div>
  );
}

/** 极简受控 Tab（本地状态，默认「成交记录」）。 */
function useTabState(): [DetailTab, (next: DetailTab) => void] {
  const [tab, setTab] = useState<DetailTab>("trades");
  return [tab, setTab];
}

export function TradesAndValidationCard({
  result,
  evolution,
  running,
  runningEvolution,
  onRunEvolution,
  onOpenAllTrades,
}: {
  result: EnginePortfolioBacktestResponse | null;
  evolution: EngineEvolutionRunResponse | null;
  running: boolean;
  runningEvolution: boolean;
  onRunEvolution: () => void;
  onOpenAllTrades?: () => void;
}) {
  const [tab, setTab] = useTabState();
  const trades = result?.trades ?? [];

  return (
    <section data-design-region="成交记录" aria-label="成交记录" className="glass-card flex min-w-0 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 pt-2">
        <div role="tablist" aria-label="回测结果明细" className="flex min-w-0 items-center gap-1 overflow-x-auto">
          {DETAIL_TABS.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setTab(item.id)}
                className={clsx(
                  "pressable relative shrink-0 whitespace-nowrap px-2.5 py-1.5 text-micro font-medium transition-colors duration-fast",
                  active
                    ? "text-accentStrong after:absolute after:inset-x-1.5 after:-bottom-px after:h-[2px] after:rounded-full after:bg-accent"
                    : "text-muted hover:text-ink",
                )}
              >
                {item.label}
              </button>
            );
          })}
        </div>
        {result && tab === "trades" && onOpenAllTrades ? (
          <button
            type="button"
            onClick={onOpenAllTrades}
            className="pressable inline-flex shrink-0 items-center gap-1 rounded-control px-1.5 py-1 text-nano text-muted hover:bg-panelAlt hover:text-ink"
          >
            <DownloadCloud className="h-3.5 w-3.5" aria-hidden />
            查看全部 {trades.length} 笔
          </button>
        ) : null}
      </div>

      {tab === "trades" ? (
        result && trades.length > 0 ? (
          <div className="min-w-0 overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-micro">
              <thead>
                <tr className="border-b border-line text-nano text-muted">
                  <th className="px-2 py-1 text-left font-medium">成交日期</th>
                  <th className="px-2 py-1 text-left font-medium">代码</th>
                  <th className="px-2 py-1 text-left font-medium">方向</th>
                  <th className="px-2 py-1 text-right font-medium">成交数量</th>
                  <th className="px-2 py-1 text-right font-medium">成交价格</th>
                  <th className="px-2 py-1 text-right font-medium">成交金额</th>
                  <th className="px-2 py-1 text-right font-medium">费用</th>
                </tr>
              </thead>
              <tbody>
                {[...trades]
                  .slice(-5)
                  .reverse()
                  .map((trade, index) => (
                    <tr key={`${trade.date}-${trade.symbol}-${index}`} className="border-b border-line/50 last:border-0">
                      <td className="num px-2 py-1 text-inkSoft">{trade.date}</td>
                      <td className="px-2 py-1 font-semibold text-ink">{trade.symbol}</td>
                      <td className="px-2 py-1">{directionPill(trade.side)}</td>
                      <td className="num px-2 py-1 text-right text-inkSoft">{fmtNumber(trade.qty, 0)}</td>
                      <td className="num px-2 py-1 text-right text-inkSoft">{fmtNumber(trade.price, 2)}</td>
                      <td className="num px-2 py-1 text-right text-inkSoft">
                        {fmtNumber(trade.notional ?? trade.qty * trade.price, 0)}
                      </td>
                      <td className="num px-2 py-1 text-right text-muted">{fmtNumber(trade.fee, 2)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
            <p className="px-2 py-1 text-[10px] text-muted">
              显示最近 {Math.min(5, trades.length)} 笔 · 共 {trades.length} 笔模拟成交（历史回测，非实盘）
            </p>
          </div>
        ) : (
          <div className="flex-1 p-3">
            <EmptyBlock
              title={running ? "回测执行中，成交记录待生成" : "成交记录不可用"}
              description={
                running ? "任务完成后展示本次回测的真实模拟成交明细。" : "运行回测后会逐笔列出买卖成交。"
              }
            />
          </div>
        )
      ) : null}

      {tab === "oos" ? (
        <OosSection evolution={evolution} runningEvolution={runningEvolution} onRunEvolution={onRunEvolution} />
      ) : null}

      {tab === "cost" ? <CostSection result={result} /> : null}
    </section>
  );
}

/* ============================== 前排关键指标（含不可用） ============================== */

const UNAVAILABLE = "不可用";

function metricText(value: number | null | undefined, formatter: (v: number) => string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return UNAVAILABLE;
  return formatter(value);
}

export function BacktestResultHeader({
  state,
  result,
  errorMsg,
  job,
  runningEvolution,
}: {
  state: BacktestTaskState;
  result: EnginePortfolioBacktestResponse | null;
  errorMsg: string | null;
  job: LocalJobRecord | null;
  runningEvolution: boolean;
}) {
  const progress = state === "running" ? jobProgressText(job) : undefined;
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <h2 className="text-lead font-semibold text-ink">回测结果</h2>
        <TaskStatePill state={state} progress={progress} />
        <Pill tone="caution" title="以下数字来自历史行情模拟，不代表真实或模拟盘业绩">
          历史模拟 · 非实盘业绩
        </Pill>
        {runningEvolution ? <Pill tone="accent">样本外验证执行中</Pill> : null}
      </div>
      <div className="text-right text-nano text-muted">
        {result ? (
          <>
            回测区间：<span className="num text-inkSoft">{result.start_date}</span> 至{" "}
            <span className="num text-inkSoft">{result.end_date}</span>
            <span className="ml-1">（{result.trading_days} 个交易日）</span>
          </>
        ) : (
          <>回测区间：{state === "running" ? "计算中" : "未运行"}</>
        )}
        {errorMsg ? (
          <span className="mt-0.5 block text-negative">
            失败原因：{errorMsg}
            {result ? "（下表与曲线仍是上一次成功运行的结果）" : ""}
          </span>
        ) : null}
      </div>
    </div>
  );
}

function KpiTile({
  label,
  value,
  sub,
  tone,
  series,
  seriesTone,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "up" | "down" | "ink";
  series?: (number | null)[];
  seriesTone?: "positive" | "negative";
}) {
  return (
    <div className="flex min-w-0 items-center justify-between gap-1 rounded-subcard border border-line bg-panelSolid px-2.5 py-1">
      <div className="min-w-0">
        <div className="truncate text-micro text-muted">{label}</div>
        <div
          className={clsx(
            "num mt-px truncate text-[21px] font-bold leading-[27px] tracking-tight",
            tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-ink",
            value === UNAVAILABLE && "text-muted",
          )}
        >
          {value}
        </div>
        {sub ? <div className="num truncate text-[10px] leading-[14px] text-muted">{sub}</div> : null}
      </div>
      {series && series.length > 1 ? (
        <Sparkline
          data={series}
          tone={seriesTone ?? "positive"}
          width={46}
          height={24}
          className="hidden shrink-0 sm:block"
        />
      ) : null}
    </div>
  );
}

export function KeyMetricsStrip({ result }: { result: EnginePortfolioBacktestResponse | null }) {
  const metrics = result?.metrics;
  const navSeries = useMemo(
    () => (result ? result.equity_curve.map((p) => p.equity / (result.metrics.initial_capital || 1)) : []),
    [result],
  );
  const ddSeries = useMemo(
    () => (result ? result.equity_curve.map((p) => -Math.abs(p.drawdown_pct ?? 0)) : []),
    [result],
  );

  const closed = metrics?.closed_trade_count ?? 0;
  const enoughSample = closed >= 10;

  return (
    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-5">
      <KpiTile
        label="累计收益率"
        value={
          metrics ? `${metrics.total_return_pct >= 0 ? "+" : ""}${metrics.total_return_pct.toFixed(2)}%` : UNAVAILABLE
        }
        sub={
          metrics
            ? `毛收益 ${metrics.gross_return_pct >= 0 ? "+" : ""}${metrics.gross_return_pct}% · 成本 -${metrics.cost_drag_pct}%`
            : "运行回测后显示"
        }
        tone={metrics ? (metrics.total_return_pct >= 0 ? "up" : "down") : "ink"}
        series={navSeries}
        seriesTone={metrics && metrics.total_return_pct < 0 ? "negative" : "positive"}
      />
      <KpiTile
        label="最大回撤"
        value={metricText(metrics?.max_drawdown_pct, (v) => `-${v.toFixed(2)}%`)}
        sub={metrics ? `最长水下 ${metrics.max_drawdown_duration_days} 个交易日` : "运行回测后显示"}
        tone={metrics ? "down" : "ink"}
        series={ddSeries}
        seriesTone="negative"
      />
      <KpiTile
        label="胜率"
        value={
          metrics
            ? enoughSample
              ? `${metrics.win_rate_pct.toFixed(2)}%`
              : "样本不足"
            : UNAVAILABLE
        }
        sub={metrics ? (enoughSample ? `已平仓 ${closed} 笔` : `已平仓 ${closed} 笔，不足 10 笔不显示胜率`) : "样本 < 10 笔不显示胜率"}
        tone="ink"
      />
      <KpiTile
        label="盈亏比"
        value={metrics && enoughSample ? metrics.profit_factor.toFixed(2) : metrics ? "样本不足" : UNAVAILABLE}
        sub={metrics ? `已平仓 ${closed} 笔 · 总成交 ${metrics.trade_count} 笔` : "运行回测后显示"}
        tone="ink"
      />
      <KpiTile
        label="交易次数"
        value={metrics ? fmtNumber(metrics.trade_count, 0) : UNAVAILABLE}
        sub={metrics ? `年化换手 ${metrics.annual_turnover_pct}% · 调仓 ${metrics.rebalance_count} 次` : "运行回测后显示"}
        tone="ink"
      />
    </div>
  );
}

export function SecondaryMetricsStrip({ result }: { result: EnginePortfolioBacktestResponse | null }) {
  const m = result?.metrics;
  if (!m) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-subcard border border-line bg-panelAlt/45 px-3 py-1.5 text-nano text-muted">
      <span>
        跑赢基准
        <span className={clsx("num ml-1 font-semibold", m.excess_return_pct >= 0 ? "text-up" : "text-down")}>
          {m.excess_return_pct >= 0 ? "+" : ""}
          {m.excess_return_pct}%
        </span>
        <span className="num ml-1">（基准 {m.benchmark_return_pct >= 0 ? "+" : ""}{m.benchmark_return_pct}%）</span>
      </span>
      <span>
        夏普<span className="num ml-1 text-inkSoft">{fmtNumber(m.sharpe_ratio, 2)}</span>
      </span>
      <span>
        卡玛<span className="num ml-1 text-inkSoft">{fmtNumber(m.calmar_ratio, 2)}</span>
      </span>
      <span>
        年化波动<span className="num ml-1 text-inkSoft">{m.annual_volatility_pct}%</span>
      </span>
      <span>
        平均持股<span className="num ml-1 text-inkSoft">{m.avg_holdings.toFixed(1)} 只</span>
      </span>
      <span>
        总费用<span className="num ml-1 text-inkSoft">{fmtNumber(m.total_fees, 2)}</span>
      </span>
      <span>
        滑点<span className="num ml-1 text-inkSoft">{fmtNumber(m.total_slippage, 2)}</span>
      </span>
    </div>
  );
}

export function FactorAvailabilityStrip({
  result,
}: {
  result: EnginePortfolioBacktestResponse | EngineEvolutionRunResponse | null;
}) {
  if (!result) return null;
  const summary = summarizeFactorAvailability(result.factor_availability);
  if (summary.total === 0) {
    return (
      <div className="rounded-subcard border border-caution/30 bg-caution/5 px-3 py-1.5 text-nano text-caution">
        后端未返回本次组合回测的因子可得性，不能据此确认任何因子已验证。
      </div>
    );
  }
  return (
    <div className="rounded-subcard border border-line bg-panelAlt/45 px-3 py-1.5 text-nano">
      <div className="flex flex-wrap items-center gap-1.5 text-muted">
        <span className="font-medium text-ink">因子可得性</span>
        <span>
          已实际参与 {summary.used}/{summary.total} · 不可得 {summary.unavailable} · 样本不足{" "}
          {summary.insufficient}
        </span>
        {summary.dataAsOf ? <span>数据截至 {summary.dataAsOf}</span> : null}
      </div>
      <div className="mt-1 flex flex-wrap gap-1.5">
        {result.factor_availability?.map((item) => (
          <span
            key={item.factor_id}
            className="inline-flex flex-wrap items-center gap-1 rounded border border-line bg-panel px-1.5 py-0.5"
            title={`${item.reason_zh}\n${factorAvailabilityWindow(item)}`}
          >
            <Pill tone={factorAvailabilityTone(item)}>{factorAvailabilityLabel(item)}</Pill>
            <span className="text-inkSoft">{item.name_zh}</span>
            <span className="font-mono text-muted">{item.factor_id}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export function ReplayBanner({ onReplay }: { onReplay?: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/45 px-3 py-1.5 text-nano text-muted">
      <span className="inline-flex items-center gap-1">
        <Play className="h-3 w-3 text-accent" aria-hidden />
        想看不同参数下的表现？直接改左侧参数再运行一次，不会覆盖已固化版本。
      </span>
      {onReplay ? (
        <button type="button" onClick={onReplay} className="pressable font-medium text-accent hover:underline">
          回到配置
        </button>
      ) : null}
    </div>
  );
}
