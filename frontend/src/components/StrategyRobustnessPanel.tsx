"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, CheckCircle2, Flame, Grid3X3, Play, Shuffle } from "lucide-react";
import {
  ApiError,
  runMonteCarloStress,
  runParamHeatmap,
  type BacktestTrade,
  type MonteCarloStressResponse,
  type ParamHeatmapCell,
  type ParamHeatmapResponse,
} from "@/lib/api";
import { inferCurrencyFromSymbol, normalizeSymbolInput } from "@/lib/format";
import { InfoTip } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  Pill,
  type PillTone,
  fmtMoney,
  fmtPct,
} from "@/components/ui";
import type { BacktestTaskState } from "@/features/strategy/StrategyBacktestPanels";

const INPUT =
  "num w-full min-w-[130px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function cellBgStyle(cell: ParamHeatmapCell): string {
  if (!cell.valid || cell.classification === "INVALID_PAIR") {
    return "bg-line/35 text-muted border-line/60";
  }
  if (cell.classification === "ROBUST_PLATEAU") {
    return "bg-positiveSoft/95 text-positive border-positive/40 ring-1 ring-positive/30";
  }
  if (cell.classification === "ISOLATED_SPIKE") {
    return "bg-cautionSoft/95 text-caution border-caution/45 ring-1 ring-caution/30";
  }
  if (cell.classification === "ACCEPTABLE") {
    return "bg-accentSoft/80 text-accentStrong border-accent/30";
  }
  return "bg-negativeSoft/75 text-negative border-negative/25";
}

function classLabelZh(cls: string): { label: string; tone: PillTone } {
  if (cls === "ROBUST_PLATEAU") return { label: "稳健参数高原", tone: "positive" };
  if (cls === "ISOLATED_SPIKE") return { label: "孤立尖峰（疑似过拟合）", tone: "caution" };
  if (cls === "ACCEPTABLE") return { label: "局部可用", tone: "accent" };
  if (cls === "INVALID_PAIR") return { label: "无效参数对", tone: "neutral" };
  return { label: "负期望区", tone: "negative" };
}

function mcVerdictTone(v: string): PillTone {
  if (v === "RESILIENT") return "positive";
  if (v === "MODERATE_TAIL_RISK") return "caution";
  if (v === "FRAGILE") return "negative";
  return "neutral";
}

export function StrategyRobustnessPanel({
  symbol,
  strategyId,
  period,
  initialCapital,
  commission,
  slippagePct,
  stopLossPct,
  takeProfitPct,
  cooldownBars,
  preloadedTrades,
  onTaskStateChange,
}: {
  symbol: string;
  strategyId: string;
  period: string;
  initialCapital: number;
  commission: number;
  slippagePct: number;
  stopLossPct: number | null;
  takeProfitPct: number | null;
  cooldownBars: number;
  preloadedTrades?: BacktestTrade[];
  onTaskStateChange?: (state: BacktestTaskState) => void;
}) {
  const [hmState, setHmState] = useState<
    | { status: "idle" }
    | { status: "loading" }
    | { status: "ready"; data: ParamHeatmapResponse }
    | { status: "error"; message: string }
  >({ status: "idle" });
  const [selectedCell, setSelectedCell] = useState<ParamHeatmapCell | null>(null);

  const [nSims, setNSims] = useState("800");
  const [slipShockBps, setSlipShockBps] = useState("12");
  const [skipProbPct, setSkipProbPct] = useState("5");
  const [ddThreshold, setDdThreshold] = useState("20");
  const [mcState, setMcState] = useState<
    | { status: "idle" }
    | { status: "loading" }
    | { status: "ready"; data: MonteCarloStressResponse }
    | { status: "error"; message: string }
  >({ status: "idle" });

  const ccy = inferCurrencyFromSymbol(symbol);
  const autoRanRef = useRef(false);

  const handleRunHeatmap = useCallback(async () => {
    setHmState({ status: "loading" });
    try {
      const cleanSym = normalizeSymbolInput(symbol) || "NVDA";
      const data = await runParamHeatmap({
        symbol: cleanSym,
        strategy_id: strategyId,
        period,
        initial_capital: initialCapital,
        commission,
        slippage_pct: slippagePct,
        stop_loss_pct: stopLossPct,
        take_profit_pct: takeProfitPct,
        cooldown_bars: cooldownBars,
      });
      setHmState({ status: "ready", data });
      setSelectedCell(data.recommended_cell || data.cells.find((c) => c.valid) || null);
    } catch (err) {
      const e = err as ApiError;
      setHmState({ status: "error", message: e.message || "2D 参数高原扫描失败" });
    }
  }, [symbol, strategyId, period, initialCapital, commission, slippagePct, stopLossPct, takeProfitPct, cooldownBars]);

  const handleRunMonteCarlo = useCallback(async () => {
    setMcState({ status: "loading" });
    try {
      const cleanSym = normalizeSymbolInput(symbol) || "NVDA";
      const hasClosed =
        Array.isArray(preloadedTrades) &&
        preloadedTrades.filter((t) => t.pnl_pct !== null && t.pnl_pct !== undefined).length >= 3;
      const data = await runMonteCarloStress({
        trades: hasClosed ? preloadedTrades : undefined,
        symbol: cleanSym,
        strategy_id: strategyId,
        period,
        initial_capital: initialCapital,
        n_sims: Number(nSims) || 800,
        slippage_shock_bps: Number(slipShockBps) || 0,
        skip_prob: Math.max(0, Math.min(0.35, (Number(skipProbPct) || 0) / 100)),
        dd_threshold_pct: Number(ddThreshold) || 20,
      });
      setMcState({ status: "ready", data });
    } catch (err) {
      const e = err as ApiError;
      setMcState({ status: "error", message: e.message || "蒙特卡洛压力测试失败" });
    }
  }, [symbol, strategyId, period, initialCapital, preloadedTrades, nSims, slipShockBps, skipProbPct, ddThreshold]);

  // Eliminate blank "未运行" shell: auto-run both Monte Carlo stress test and 2D parameter plateau scan on mount
  useEffect(() => {
    if (autoRanRef.current) return;
    autoRanRef.current = true;
    void handleRunMonteCarlo();
    void handleRunHeatmap();
  }, [handleRunMonteCarlo, handleRunHeatmap]);

  useEffect(() => {
    if (!onTaskStateChange) return;
    if (mcState.status === "loading" || hmState.status === "loading") {
      onTaskStateChange("running");
    } else if (mcState.status === "ready" || hmState.status === "ready") {
      onTaskStateChange("done");
    } else if (mcState.status === "error" && hmState.status === "error") {
      onTaskStateChange("failed");
    } else {
      onTaskStateChange("idle");
    }
  }, [mcState.status, hmState.status, onTaskStateChange]);

  const gridMatrix = useMemo(() => {
    if (hmState.status !== "ready") return [];
    const rows = hmState.data.y_values.length;
    const cols = hmState.data.x_values.length;
    const mat: ParamHeatmapCell[][] = Array.from({ length: rows }, () => []);
    for (const c of hmState.data.cells) {
      if (mat[c.row]) mat[c.row][c.col] = c;
    }
    return mat.filter((r) => r.length === cols);
  }, [hmState]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/45 px-3 py-2 text-nano text-muted">
        <span>
          压测标的：<strong className="num text-ink">{normalizeSymbolInput(symbol) || "NVDA"}</strong> · 区间{" "}
          <strong className="num text-ink">{period}</strong> · 基础成本：手续费{" "}
          <strong className="num text-ink">{fmtMoney(commission, 2, ccy)}</strong>/笔，滑点{" "}
          <strong className="num text-ink">{(slippagePct * 100).toFixed(2)}%</strong> + 额外冲击{" "}
          <strong className="num text-ink">{slipShockBps} bps</strong>
        </span>
        {Array.isArray(preloadedTrades) && preloadedTrades.length > 0 ? (
          <Pill tone="accent">已复用最近回测 {preloadedTrades.length} 笔交易序列</Pill>
        ) : null}
      </div>

      {/* SECTION 1: 2D Parameter Robustness Plateau Heatmap */}
      <Card className="overflow-hidden">
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Grid3X3 className="h-4 w-4 text-accent" aria-hidden />
              <span>2D 参数稳健性高原热力图（防过拟合尖峰检验）</span>
              <InfoTip text="基于 3×3 Moore 邻域均值、离散度与 30% 样本外收益保留率联合评分：优先推荐平坦宽阔的「稳健参数高原」，主动识别周围迅速亏损的「孤立过拟合尖峰」。" />
            </span>
          }
          description="检验策略在相邻参数微扰下是否依然稳健盈利，拒绝挑点式曲线拟合。"
          aside={
            <Button
              size="sm"
              variant="primary"
              loading={hmState.status === "loading"}
              onClick={handleRunHeatmap}
              icon={<Play className="h-3.5 w-3.5" aria-hidden />}
            >
              扫描 2D 参数高原
            </Button>
          }
        />

        {hmState.status === "idle" ? (
          <EmptyBlock
            title="尚未扫描二维参数平面"
            description="点击右上角「扫描 2D 参数高原」，系统将自动对当前策略的核心双参数网格执行全样本 + 样本外邻域平滑度体检。"
            action={
              <Button variant="primary" size="sm" onClick={handleRunHeatmap}>
                立即扫描参数高原
              </Button>
            }
          />
        ) : hmState.status === "loading" ? (
          <LoadingBlock label="正在扫描二维参数矩阵并评估 3×3 邻域平滑度与样本外衰减…" rows={5} />
        ) : hmState.status === "error" ? (
          <ErrorBlock title="参数高原扫描失败" message={hmState.message} onRetry={handleRunHeatmap} />
        ) : (
          <div className="border-t border-line px-4 py-3.5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/65 px-3 py-2 text-label">
              <div className="flex flex-wrap items-center gap-2">
                {hmState.data.verdict === "ROBUST_SURFACE" ? (
                  <CheckCircle2 className="h-4 w-4 text-positive shrink-0" aria-hidden />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-caution shrink-0" aria-hidden />
                )}
                <span className="font-medium text-ink">{hmState.data.verdict_label_zh}</span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-micro">
                <Pill tone="positive">稳健高原 {hmState.data.counts.ROBUST_PLATEAU ?? 0}</Pill>
                <Pill tone="caution">孤立尖峰 {hmState.data.counts.ISOLATED_SPIKE ?? 0}</Pill>
                <Pill tone="accent">局部可用 {hmState.data.counts.ACCEPTABLE ?? 0}</Pill>
              </div>
            </div>

            <div className="grid gap-3 lg:grid-cols-12">
              <div className="lg:col-span-8 overflow-x-auto">
                <div className="mb-1.5 flex items-center justify-between text-micro text-muted">
                  <span>纵轴 Y：{hmState.data.y_label}</span>
                  <span>横轴 X：{hmState.data.x_label}</span>
                </div>
                <table className="w-full border-separate border-spacing-1.5 text-center">
                  <thead>
                    <tr>
                      <th className="px-2 py-1 text-left text-nano font-semibold text-muted">
                        Y \ X
                      </th>
                      {hmState.data.x_values.map((xv) => (
                        <th key={xv} className="num px-2 py-1 text-micro font-semibold text-inkSoft">
                          {xv}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {gridMatrix.map((rowCells, rIdx) => (
                      <tr key={hmState.data.y_values[rIdx]}>
                        <td className="num whitespace-nowrap px-2 py-1 text-left text-micro font-semibold text-inkSoft">
                          {hmState.data.y_values[rIdx]}
                        </td>
                        {rowCells.map((cell) => {
                          const isSelected =
                            selectedCell?.row === cell.row && selectedCell?.col === cell.col;
                          const isRec =
                            hmState.data.recommended_cell?.row === cell.row &&
                            hmState.data.recommended_cell?.col === cell.col;
                          return (
                            <td key={`${cell.row}-${cell.col}`} className="p-0">
                              <button
                                type="button"
                                onClick={() => setSelectedCell(cell)}
                                className={clsx(
                                  "pressable relative flex w-full flex-col items-center justify-center rounded-control border px-2 py-2 transition-colors duration-fast",
                                  cellBgStyle(cell),
                                  isSelected && "ring-2 ring-accent shadow-subcard",
                                )}
                              >
                                {isRec ? (
                                  <span className="absolute right-1 top-0.5 text-nano font-bold text-positive">
                                    ★推荐
                                  </span>
                                ) : null}
                                <span className="num text-label font-bold">
                                  {cell.valid && cell.sharpe_ratio !== null
                                    ? cell.sharpe_ratio.toFixed(2)
                                    : "—"}
                                </span>
                                <span className="num text-nano opacity-85">
                                  {cell.valid && cell.total_return_pct !== null
                                    ? fmtPct(cell.total_return_pct, 1)
                                    : "无效"}
                                </span>
                              </button>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="lg:col-span-4 rounded-subcard border border-line bg-panelAlt/60 p-3 space-y-2">
                <div className="text-label font-semibold text-ink">选中参数格诊断</div>
                {selectedCell ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="num text-body font-bold text-ink">
                        {hmState.data.x_param}={selectedCell.x_value} · {hmState.data.y_param}=
                        {selectedCell.y_value}
                      </span>
                      <Pill tone={classLabelZh(selectedCell.classification).tone}>
                        {classLabelZh(selectedCell.classification).label}
                      </Pill>
                    </div>
                    <dl className="space-y-1.5 pt-1 text-micro">
                      <div className="flex justify-between border-b border-line/60 pb-1">
                        <dt className="text-muted">全样本夏普 / 总收益</dt>
                        <dd className="num font-semibold text-ink">
                          {selectedCell.sharpe_ratio?.toFixed(2) ?? "—"} /{" "}
                          {fmtPct(selectedCell.total_return_pct)}
                        </dd>
                      </div>
                      <div className="flex justify-between border-b border-line/60 pb-1">
                        <dt className="text-muted">3×3 邻域均值 / 离散度</dt>
                        <dd className="num font-medium text-inkSoft">
                          {selectedCell.neighbor_mean_sharpe?.toFixed(2) ?? "—"} / σ=
                          {selectedCell.neighbor_std_sharpe?.toFixed(2) ?? "—"}
                        </dd>
                      </div>
                      <div className="flex justify-between border-b border-line/60 pb-1">
                        <dt className="text-muted">样本外 (30% OOS) 收益</dt>
                        <dd
                          className={clsx(
                            "num font-semibold",
                            selectedCell.oos_return_pct !== null && selectedCell.oos_return_pct >= 0
                              ? "text-positive"
                              : "text-negative",
                          )}
                        >
                          {selectedCell.oos_return_pct !== null
                            ? fmtPct(selectedCell.oos_return_pct)
                            : "样本较短免切分"}
                        </dd>
                      </div>
                      <div className="flex justify-between border-b border-line/60 pb-1">
                        <dt className="text-muted">高原综合得分 / 成交数</dt>
                        <dd className="num font-semibold text-ink">
                          {selectedCell.plateau_score?.toFixed(3) ?? "—"}（{selectedCell.trade_count} 笔）
                        </dd>
                      </div>
                    </dl>
                  </>
                ) : (
                  <p className="text-micro text-muted">点击左侧热力图任意单元格查看邻域抗过拟合指标。</p>
                )}
              </div>
            </div>
          </div>
        )}
      </Card>

      {/* SECTION 2: Vectorized Monte Carlo Tail-Risk Stress Suite */}
      <Card className="overflow-hidden">
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Shuffle className="h-4 w-4 text-accent" aria-hidden />
              <span>蒙特卡洛路径置换、滑点冲击与漏单压力测试</span>
              <InfoTip text="对历史闭环成交施加 Stationary Block 自助重排（检验连亏聚集）、单笔半正态额外不利滑点冲击与随机错失大牛股漏单压测，量化真实实盘尾部风险。" />
            </span>
          }
          description="回答「如果实盘运气变差、连亏先来、滑点扩大且漏掉几笔大赚单，账户最大会回撤多少？」"
          aside={
            <Button
              size="sm"
              variant="primary"
              loading={mcState.status === "loading"}
              onClick={handleRunMonteCarlo}
              icon={<Flame className="h-3.5 w-3.5" aria-hidden />}
            >
              运行蒙特卡洛压测
            </Button>
          }
        />

        <div className="grid gap-2.5 border-t border-line px-3.5 py-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="text-label font-medium text-inkSoft">模拟路径条数 (50–2000)</span>
            <select className={`${INPUT} mt-0.5`} value={nSims} onChange={(e) => setNSims(e.target.value)}>
              <option value="500">500 条路径</option>
              <option value="800">800 条路径（推荐）</option>
              <option value="1500">1500 条路径（高精度）</option>
            </select>
          </label>
          <label className="block">
            <span className="text-label font-medium text-inkSoft">额外不利滑点冲击 (bps)</span>
            <input
              className={`${INPUT} mt-0.5`}
              inputMode="decimal"
              value={slipShockBps}
              onChange={(e) => setSlipShockBps(e.target.value)}
            />
          </label>
          <label className="block">
            <span className="text-label font-medium text-inkSoft">随机漏单概率 (%)</span>
            <input
              className={`${INPUT} mt-0.5`}
              inputMode="decimal"
              value={skipProbPct}
              onChange={(e) => setSkipProbPct(e.target.value)}
            />
          </label>
          <label className="block">
            <span className="text-label font-medium text-inkSoft">回撤警戒红线 (%)</span>
            <input
              className={`${INPUT} mt-0.5`}
              inputMode="decimal"
              value={ddThreshold}
              onChange={(e) => setDdThreshold(e.target.value)}
            />
          </label>
        </div>

        {mcState.status === "idle" ? (
          <EmptyBlock
            title="蒙特卡洛压测就绪"
            description="点击右上角「运行蒙特卡洛压测」，系统将生成数百条扰动路径并绘制 p5–p95 净值扇形与极端回撤分布。"
            action={
              <Button variant="primary" size="sm" onClick={handleRunMonteCarlo}>
                立即执行压力测试
              </Button>
            }
          />
        ) : mcState.status === "loading" ? (
          <LoadingBlock label="正在执行 NumPy 向量化蒙特卡洛路径抽样与滑点冲击…" rows={4} />
        ) : mcState.status === "error" ? (
          <ErrorBlock title="蒙特卡洛压测失败" message={mcState.message} onRetry={handleRunMonteCarlo} />
        ) : !mcState.data.success || !mcState.data.summary ? (
          <EmptyBlock title="闭环交易样本不足" description={mcState.data.verdict_label_zh} />
        ) : (
          <div className="border-t border-line space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 bg-panelAlt/60 px-4 py-2 text-label">
              <span className="font-medium text-ink">{mcState.data.verdict_label_zh}</span>
              <Pill tone={mcVerdictTone(mcState.data.verdict)}>
                {mcState.data.n_sims} 条路径 · 样本 {mcState.data.trade_count} 笔闭环交易
              </Pill>
            </div>

            {mcState.data.trade_count < 10 ? (
              <div className="px-4">
                <Notice tone="warn" title="样本量提示：统计置信度有限">
                  <span className="text-micro">
                    当前仅有 <strong className="num">{mcState.data.trade_count}</strong> 笔闭环交易（少于 10 笔），蒙特卡洛分位区间波动较大，建议结合更长周期或多股对比验证。
                  </span>
                </Notice>
              </div>
            ) : null}

            <div className="grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
              <Metric
                label="中位数 (p50) 期末收益"
                value={fmtPct(mcState.data.summary.p50_return_pct)}
                tone={mcState.data.summary.p50_return_pct >= 0 ? "positive" : "negative"}
                sub={`期末净值 ${fmtMoney(mcState.data.summary.p50_terminal_equity, 0, ccy)}`}
              />
              <Metric
                label="悲观 5% 分位 (p5) 收益"
                value={fmtPct(mcState.data.summary.p5_return_pct)}
                tone={mcState.data.summary.p5_return_pct >= 0 ? "positive" : "negative"}
                sub={`亏损路径占比 ${mcState.data.summary.prob_loss_pct.toFixed(1)}%`}
              />
              <Metric
                label="95% 分位极端回撤"
                value={`-${mcState.data.summary.p95_max_dd_pct.toFixed(2)}%`}
                tone={mcState.data.summary.p95_max_dd_pct <= 20 ? "neutral" : "negative"}
                sub={`99% 极值 -${mcState.data.summary.p99_max_dd_pct.toFixed(2)}%`}
              />
              <Metric
                label={`越界概率 (回撤 ≥ ${ddThreshold}%)`}
                value={`${mcState.data.summary.prob_dd_exceeds_threshold_pct.toFixed(1)}%`}
                tone={
                  mcState.data.summary.prob_dd_exceeds_threshold_pct <= 15
                    ? "positive"
                    : "negative"
                }
                sub={`中位最大回撤 -${mcState.data.summary.p50_max_dd_pct.toFixed(2)}%`}
              />
            </div>

            <div className="grid gap-3 px-4 pb-4 lg:grid-cols-12">
              <div className="lg:col-span-7">
                <div className="mb-1 text-micro font-semibold text-inkSoft">
                  净值路径分位扇形（p5 / p25 / p50 / p75 / p95）
                </div>
                <div className="h-[235px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={mcState.data.fan_curve} margin={{ top: 6, right: 10, left: 2, bottom: 2 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(98,132,169,0.16)" />
                      <XAxis dataKey="trade_step" tick={{ fontSize: 11, fill: "#536C8A" }} />
                      <YAxis
                        tick={{ fontSize: 11, fill: "#536C8A" }}
                        width={62}
                        tickFormatter={(v: number) => `${(v / 1000).toFixed(0)}k`}
                      />
                      <Tooltip
                        contentStyle={{
                          borderRadius: 12,
                          border: "1px solid rgba(98,132,169,0.25)",
                          backgroundColor: "var(--glacier-surface-dense)",
                          color: "var(--ink)",
                          fontSize: 12,
                        }}
                        formatter={(val: number, name: string) => [fmtMoney(val, 0, ccy), name]}
                      />
                      <Area type="monotone" dataKey="p95" name="p95 乐观上沿" stroke="#18A99F" fill="#18A99F" fillOpacity={0.1} />
                      <Area type="monotone" dataKey="p75" name="p75 四分位" stroke="#2486EC" fill="#2486EC" fillOpacity={0.14} />
                      <Area type="monotone" dataKey="p50" name="p50 中位净值" stroke="#1969C9" strokeWidth={2.2} fill="none" />
                      <Area type="monotone" dataKey="p25" name="p25 四分位" stroke="#A15B0E" fill="none" strokeDasharray="3 3" />
                      <Area type="monotone" dataKey="p5" name="p5 悲观底线" stroke="#C73249" fill="none" strokeWidth={1.6} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="lg:col-span-5">
                <div className="mb-1 text-micro font-semibold text-inkSoft">
                  路径最大回撤概率分布直方图
                </div>
                <div className="h-[235px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={mcState.data.dd_histogram} margin={{ top: 6, right: 8, left: 0, bottom: 2 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(98,132,169,0.16)" />
                      <XAxis dataKey="bin_label" tick={{ fontSize: 10, fill: "#536C8A" }} interval={1} />
                      <YAxis tick={{ fontSize: 11, fill: "#536C8A" }} width={40} unit="%" />
                      <Tooltip
                        contentStyle={{
                          borderRadius: 12,
                          border: "1px solid rgba(98,132,169,0.25)",
                          backgroundColor: "var(--glacier-surface-dense)",
                          color: "var(--ink)",
                          fontSize: 12,
                        }}
                        formatter={(val: number) => [`${val}%`, "路径占比"]}
                      />
                      <Bar dataKey="freq_pct" name="路径占比" fill="#2486EC" radius={[5, 5, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
