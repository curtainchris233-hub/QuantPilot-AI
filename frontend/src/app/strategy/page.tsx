"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { LineChart, Play } from "lucide-react";
import {
  ApiError,
  fetchStrategies,
  runBacktest,
  type BacktestResult,
  type Strategy,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  PageHead,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";

type LoadState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-body text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

const PERIODS = [
  { value: "6mo", label: "6 个月" },
  { value: "1y", label: "1 年" },
  { value: "2y", label: "2 年" },
  { value: "3y", label: "3 年" },
];

type Form = {
  symbol: string;
  strategy_id: string;
  period: string;
  initial_capital: string;
  commission: string;
  slippage_pct: string;
  stop_loss_pct: string;
  take_profit_pct: string;
};

const DEFAULT_FORM: Form = {
  symbol: "AAPL",
  strategy_id: "ma_trend_cross",
  period: "1y",
  initial_capital: "100000",
  commission: "1",
  slippage_pct: "0.05",
  stop_loss_pct: "8",
  take_profit_pct: "20",
};

export default function StrategyPage() {
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [form, setForm] = useState<Form>(DEFAULT_FORM);
  const [result, setResult] = useState<LoadState<BacktestResult>>({ state: "idle" });

  const loadStrategies = useCallback(async () => {
    setStrategies({ state: "loading" });
    try {
      const data = await fetchStrategies();
      setStrategies({ state: "ready", data });
      if (data.length && !data.some((s) => s.id === DEFAULT_FORM.strategy_id)) {
        setForm((prev) => ({ ...prev, strategy_id: data[0].id }));
      }
    } catch (e) {
      const err = e as ApiError;
      setStrategies({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    loadStrategies();
  }, [loadStrategies]);

  const patch = (next: Partial<Form>) => setForm((prev) => ({ ...prev, ...next }));

  const run = async () => {
    setResult({ state: "loading" });
    const sl = num(form.stop_loss_pct);
    const tp = num(form.take_profit_pct);
    try {
      const data = await runBacktest({
        symbol: form.symbol.trim().toUpperCase(),
        strategy_id: form.strategy_id,
        params: {},
        initial_capital: num(form.initial_capital) ?? 100000,
        period: form.period,
        commission: num(form.commission) ?? 1,
        slippage_pct: (num(form.slippage_pct) ?? 0) / 100,
        stop_loss_pct: sl != null ? sl / 100 : null,
        take_profit_pct: tp != null ? tp / 100 : null,
      });
      setResult({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setResult({ state: "error", error: err.message, code: err.code });
    }
  };

  const selectedStrategy =
    strategies.state === "ready"
      ? strategies.data.find((s) => s.id === form.strategy_id)
      : undefined;

  return (
    <div className="space-y-5">
      <PageHead
        title="策略回测"
        subtitle="用历史日线数据验证规则，结果不代表未来收益。基准为真实指数行情，缺失时会明确降级。"
      />

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              <LineChart className="h-4 w-4 text-accent" aria-hidden />
              回测参数
            </span>
          }
          description="手续费按每笔订单收取，滑点按成交额百分比计算；两者都会计入最终收益。"
          aside={
            <Button variant="primary" size="sm" onClick={run} loading={result.state === "loading"}>
              <Play className="h-3.5 w-3.5" aria-hidden />
              运行回测
            </Button>
          }
        />

        {strategies.state === "error" ? (
          <ErrorBlock
            title="策略列表加载失败"
            message={strategies.error}
            onRetry={loadStrategies}
          />
        ) : null}

        <div className="grid gap-4 border-t border-line px-5 py-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="标的代码">
            <input
              className={`${INPUT} uppercase`}
              value={form.symbol}
              onChange={(e) => patch({ symbol: e.target.value })}
              placeholder="例如 AAPL"
            />
          </Field>
          <Field label="策略">
            <select
              className={INPUT}
              value={form.strategy_id}
              onChange={(e) => patch({ strategy_id: e.target.value })}
              disabled={strategies.state !== "ready"}
            >
              {strategies.state === "ready"
                ? strategies.data.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))
                : null}
            </select>
          </Field>
          <Field label="回测区间">
            <select
              className={INPUT}
              value={form.period}
              onChange={(e) => patch({ period: e.target.value })}
            >
              {PERIODS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="初始资金（USD）">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.initial_capital}
              onChange={(e) => patch({ initial_capital: e.target.value })}
            />
          </Field>
          <Field label="手续费（每笔）">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.commission}
              onChange={(e) => patch({ commission: e.target.value })}
            />
          </Field>
          <Field label="滑点（%）">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.slippage_pct}
              onChange={(e) => patch({ slippage_pct: e.target.value })}
            />
          </Field>
          <Field label="止损（%）" hint="留空不启用">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.stop_loss_pct}
              onChange={(e) => patch({ stop_loss_pct: e.target.value })}
            />
          </Field>
          <Field label="止盈（%）" hint="留空不启用">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.take_profit_pct}
              onChange={(e) => patch({ take_profit_pct: e.target.value })}
            />
          </Field>
        </div>

        {selectedStrategy ? (
          <div className="border-t border-line px-5 py-3 text-label text-muted">
            {selectedStrategy.description}
          </div>
        ) : null}
      </Card>

      {result.state === "idle" ? (
        <Card>
          <EmptyBlock
            title="尚未运行回测"
            description="设置参数后点击「运行回测」。首次拉取历史行情可能需要十余秒。"
          />
        </Card>
      ) : null}

      {result.state === "loading" ? (
        <Card>
          <LoadingBlock label="正在拉取历史行情并逐根回放…" rows={5} />
        </Card>
      ) : null}

      {result.state === "error" ? (
        <Card>
          <ErrorBlock title="回测未通过" message={result.error} onRetry={run} />
        </Card>
      ) : null}

      {result.state === "ready" ? <BacktestView result={result.data} /> : null}
    </div>
  );
}

function BacktestView({ result }: { result: BacktestResult }) {
  const { metrics, benchmark, request } = result;
  const benchmarkDegraded = benchmark.source === "BUY_AND_HOLD_SELF" || !benchmark.available;

  return (
    <>
      <Card>
        <CardHeader
          title="回测结论"
          description={`${request.symbol} · ${result.strategy.name} · ${result.period.start ?? "—"} 至 ${result.period.end ?? "—"}（${result.period.bars} 根日线）`}
          aside={
            <div className="flex flex-wrap gap-1.5">
              <Badge tone="neutral">手续费 {fmtNumber(request.commission, 2)}/笔</Badge>
              <Badge tone="neutral">滑点 {(request.slippage_pct * 100).toFixed(3)}%</Badge>
            </div>
          }
        />

        <div className="grid grid-cols-2 divide-x divide-y divide-line border-y border-line lg:grid-cols-4">
          <Metric
            label="累计收益"
            value={fmtPct(metrics.total_return_pct)}
            sub={`期末净值 ${fmtMoney(metrics.final_equity)}`}
            tone={
              metrics.total_return_pct > 0
                ? "positive"
                : metrics.total_return_pct < 0
                  ? "negative"
                  : "neutral"
            }
          />
          <Metric
            label="年化收益"
            value={fmtPct(metrics.annualized_return_pct)}
            sub={`毛收益（未扣成本） ${fmtPct(metrics.gross_return_pct)}`}
            tone={
              metrics.annualized_return_pct > 0
                ? "positive"
                : metrics.annualized_return_pct < 0
                  ? "negative"
                  : "neutral"
            }
          />
          <Metric
            label="最大回撤"
            value={fmtPct(-metrics.max_drawdown_pct)}
            sub={`年化波动 ${fmtPct(metrics.annualized_volatility_pct)}`}
          />
          <Metric
            label="夏普比率"
            value={metrics.sharpe_ratio == null ? "—" : fmtNumber(metrics.sharpe_ratio, 2)}
            sub={
              metrics.sharpe_ratio == null
                ? metrics.metric_notes?.sharpe_ratio || "样本不足，无法计算"
                : "无风险利率取 0"
            }
          />
        </div>

        <div className="grid grid-cols-2 divide-x divide-y divide-line lg:grid-cols-4">
          <Metric
            label="Sortino"
            value={metrics.sortino_ratio == null ? "—" : fmtNumber(metrics.sortino_ratio, 2)}
            sub={
              metrics.sortino_ratio == null
                ? metrics.metric_notes?.sortino_ratio || "无下跌样本"
                : undefined
            }
          />
          <Metric
            label="Calmar"
            value={metrics.calmar_ratio == null ? "—" : fmtNumber(metrics.calmar_ratio, 2)}
            sub={
              metrics.calmar_ratio == null
                ? metrics.metric_notes?.calmar_ratio || "—"
                : "年化收益 / 最大回撤"
            }
          />
          <Metric
            label="胜率"
            value={metrics.win_rate_pct == null ? "—" : fmtPct(metrics.win_rate_pct)}
            sub={`${metrics.winning_trades} 胜 / ${metrics.losing_trades} 负`}
          />
          <Metric
            label="盈亏比（Profit Factor）"
            value={metrics.profit_factor == null ? "—" : fmtNumber(metrics.profit_factor, 2)}
            sub={
              metrics.payoff_ratio == null
                ? undefined
                : `平均盈亏比 ${fmtNumber(metrics.payoff_ratio, 2)}`
            }
          />
        </div>

        <dl className="grid gap-x-6 gap-y-1.5 px-5 py-3 text-label sm:grid-cols-2 lg:grid-cols-3">
          <Row
            label="交易次数"
            value={`${metrics.trade_count}`}
            sub={`共 ${metrics.total_orders ?? "—"} 笔订单`}
          />
          <Row
            label="平均持仓"
            value={
              metrics.avg_holding_days == null
                ? "—"
                : `${fmtNumber(metrics.avg_holding_days, 1)} 天`
            }
          />
          <Row
            label="交易成本"
            value={fmtMoney(metrics.total_fees_paid)}
            sub={`占初始资金 ${fmtPct(-metrics.cost_drag_pct)}`}
          />
        </dl>
      </Card>

      <Card>
        <CardHeader
          title="基准对比"
          description={
            benchmark.source === "INDEX_BARS"
              ? `基准为 ${benchmark.label} 的真实日线，按同一区间买入持有计算。`
              : benchmark.source === "BUY_AND_HOLD_SELF"
                ? "未取到指数基准行情，当前只展示标的自购持有曲线，不能据此判断跑赢大盘。"
                : "本次没有可用的基准数据。"
          }
          aside={
            <Badge tone={benchmark.source === "INDEX_BARS" ? "positive" : "caution"}>
              {benchmark.label}
            </Badge>
          }
        />
        <div className="grid grid-cols-2 divide-x divide-line border-y border-line lg:grid-cols-4">
          <Metric
            label="策略收益"
            value={fmtPct(metrics.total_return_pct)}
            tone={
              metrics.total_return_pct > 0
                ? "positive"
                : metrics.total_return_pct < 0
                  ? "negative"
                  : "neutral"
            }
          />
          <Metric
            label={`基准收益（${benchmark.label}）`}
            value={metrics.benchmark_return_pct == null ? "—" : fmtPct(metrics.benchmark_return_pct)}
            sub={benchmark.available ? undefined : "基准不可用"}
          />
          <Metric
            label="超额收益（Alpha）"
            value={metrics.alpha_pct == null ? "—" : fmtPct(metrics.alpha_pct)}
            tone={
              metrics.alpha_pct == null ? "neutral" : metrics.alpha_pct > 0 ? "positive" : "negative"
            }
            sub={metrics.alpha_pct == null ? "缺少基准，无法计算" : undefined}
          />
          <Metric
            label="基准对齐"
            value={`${benchmark.aligned_dates}/${benchmark.total_dates}`}
            sub="可用于对齐的交易日数"
          />
        </div>
        {benchmarkDegraded || result.benchmark_error ? (
          <div className="px-5 pb-4">
            <Notice tone="warn" title="基准数据说明">
              {benchmark.source === "BUY_AND_HOLD_SELF"
                ? "指数基准拉取失败或日期对齐不足，已降级为标的自购持有。此时 Alpha 不具参考意义。"
                : result.benchmark_error || "基准行情不完整，部分日期没有基准点。"}
            </Notice>
          </div>
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title="资金曲线"
          description="策略净值与基准净值按初始资金归一化。缺失的基准点不插值，直接断开。"
        />
        <div className="px-3 pb-4 pt-2">
          <EquityChart result={result} />
        </div>
      </Card>

      <Card>
        <CardHeader
          title="交易明细"
          description={`共 ${result.trades.length} 条记录，按时间顺序排列。`}
        />
        {result.trades.length === 0 ? (
          <EmptyBlock title="本次回测没有产生交易" description="策略在该区间内未触发任何买卖条件。" />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <Th>日期</Th>
                <Th>方向</Th>
                <Th align="right">价格</Th>
                <Th align="right">股数</Th>
                <Th align="right">金额</Th>
                <Th align="right">手续费</Th>
                <Th align="right">滑点</Th>
                <Th align="right">已实现盈亏</Th>
              </tr>
            </thead>
            <tbody>
              {result.trades.map((t, i) => (
                <tr key={`${t.date}-${t.action}-${i}`} className="hover:bg-panelAlt">
                  <Td className="num text-inkSoft">{t.date}</Td>
                  <Td>
                    <Badge tone={t.action === "BUY" ? "accent" : "neutral"}>
                      {t.action === "BUY" ? "买入" : "卖出"}
                    </Badge>
                  </Td>
                  <Td align="right" className="num">
                    {fmtMoney(t.price)}
                  </Td>
                  <Td align="right" className="num">
                    {t.shares}
                  </Td>
                  <Td align="right" className="num text-inkSoft">
                    {fmtMoney(t.amount ?? t.price * t.shares)}
                  </Td>
                  <Td align="right" className="num text-muted">
                    {fmtMoney(t.commission)}
                  </Td>
                  <Td align="right" className="num text-muted">
                    {fmtMoney(t.slippage)}
                  </Td>
                  <Td align="right" className="num">
                    {t.pnl == null ? (
                      <span className="text-muted">—</span>
                    ) : (
                      <span className={t.pnl >= 0 ? "text-positive" : "text-negative"}>
                        {fmtMoney(t.pnl)}
                        {t.pnl_pct != null ? `（${fmtPct(t.pnl_pct)}）` : ""}
                      </span>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>
    </>
  );
}

/* ------------------------------ equity chart ------------------------------ */

const W = 880;
const H = 320;
const PAD = { top: 16, right: 64, bottom: 28, left: 8 };
const PLOT_W = W - PAD.left - PAD.right;
const PLOT_H = H - PAD.top - PAD.bottom;

function EquityChart({ result }: { result: BacktestResult }) {
  const points = result.equity_curve;

  const geom = useMemo(() => {
    if (!points.length) return null;
    const values: number[] = [];
    for (const p of points) {
      values.push(p.equity);
      if (p.benchmark != null) values.push(p.benchmark);
    }
    if (!values.length) return null;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || Math.abs(max) || 1;
    const lo = min - span * 0.05;
    const hi = max + span * 0.05;
    const range = hi - lo || 1;

    const x = (i: number) => PAD.left + (i / Math.max(1, points.length - 1)) * PLOT_W;
    const y = (v: number) => PAD.top + (1 - (v - lo) / range) * PLOT_H;

    const equityPath = points
      .map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.equity).toFixed(1)}`)
      .join(" ");

    // Benchmark: break the line wherever benchmark is null — never interpolate.
    let benchPath = "";
    let pen = false;
    points.forEach((p, i) => {
      if (p.benchmark == null) {
        pen = false;
        return;
      }
      benchPath += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(p.benchmark).toFixed(1)} `;
      pen = true;
    });

    const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => ({
      y: PAD.top + r * PLOT_H,
      value: hi - r * range,
    }));

    const dateAt = (i: number) =>
      points[Math.min(points.length - 1, Math.max(0, i))]?.date ?? "";

    const xLabels = [0, Math.floor((points.length - 1) / 2), points.length - 1].filter(
      (v, i, arr) => arr.indexOf(v) === i,
    );

    return { x, equityPath, benchPath, ticks, dateAt, xLabels };
  }, [points]);

  if (!geom) {
    return <EmptyBlock title="没有可绘制的资金曲线" description="回测未返回净值序列。" />;
  }

  const hasBench = points.some((p) => p.benchmark != null);

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-4 px-2 text-label text-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-5 bg-accent" aria-hidden />
          策略净值
        </span>
        {hasBench ? (
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 bg-mutedSoft" aria-hidden />
            基准（{result.benchmark.label}）
          </span>
        ) : null}
        <span className="ml-auto">初始资金 {fmtMoney(result.metrics.initial_capital)}</span>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full select-none"
        role="img"
        aria-label={`策略资金曲线，从 ${fmtMoney(result.metrics.initial_capital)} 到 ${fmtMoney(result.metrics.final_equity)}`}
      >
        {geom.ticks.map((t, i) => (
          <g key={i}>
            <line
              x1={PAD.left}
              y1={t.y}
              x2={W - PAD.right}
              y2={t.y}
              stroke="#e3e8ef"
              strokeDasharray="3 3"
            />
            <text
              x={W - PAD.right + 6}
              y={t.y + 3.5}
              fill="#64748b"
              fontSize="10"
              fontFamily="ui-monospace, monospace"
            >
              {compactMoney(t.value)}
            </text>
          </g>
        ))}

        {geom.benchPath ? (
          <path d={geom.benchPath} fill="none" stroke="#94a3b8" strokeWidth="1.4" />
        ) : null}
        <path d={geom.equityPath} fill="none" stroke="#0e7490" strokeWidth="1.8" />

        {geom.xLabels.map((i) => (
          <text
            key={i}
            x={Math.min(Math.max(geom.x(i), PAD.left + 2), W - PAD.right - 2)}
            y={H - 8}
            fill="#64748b"
            fontSize="10"
            fontFamily="ui-monospace, monospace"
            textAnchor={i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"}
          >
            {geom.dateAt(i)}
          </text>
        ))}
      </svg>
    </div>
  );
}

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

function Row({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-muted">{label}</dt>
      <dd className="num font-medium text-ink">
        {value}
        {sub ? <span className="ml-1.5 font-normal text-micro text-muted">{sub}</span> : null}
      </dd>
    </div>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="text-label font-medium text-inkSoft">{label}</span>
      {hint ? <span className="ml-1 text-micro text-muted">（{hint}）</span> : null}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function num(raw: string): number | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
}
