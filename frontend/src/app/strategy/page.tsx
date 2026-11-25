"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { LineChart, Play } from "lucide-react";
import {
  ApiError,
  fetchStrategies,
  runBacktest,
  type BacktestResult,
  type Strategy,
} from "@/lib/api";
import { BacktestEquityChart } from "@/components/BacktestEquityChart";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  PageHead,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";

/* 共享组件（CardHeader / Metric / Td / Th）已由 primitives 收到终端密度
   （px-3 · py-2.5 · text-h2），页面不再需要用 !important 或字号 hack 去压。
   Td/Th 默认 py 已是 1.5，这里只把表头压到 1。 */
const DENSE_TABLE = "[&_th]:py-1";
/* 指标网格：用 gap-px + 线色底画 1px 分隔。divide-y 在多列网格里会错位出悬空横线。 */
const METRIC_GRID =
  "grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel";

type LoadState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-label text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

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

  // 初始资金/手续费留空时，请求会静默兜底成 100000 / 1。兜底值不改变请求构造，
  // 但必须让用户在结果里看见「本次用的是兜底值」，否则等于把前提偷偷换掉。
  const [filledDefaults, setFilledDefaults] = useState<string[]>([]);

  const run = async () => {
    setResult({ state: "loading" });
    const sl = num(form.stop_loss_pct);
    const tp = num(form.take_profit_pct);
    const cap = num(form.initial_capital);
    const comm = num(form.commission);
    setFilledDefaults([
      ...(cap == null ? ["初始资金留空，本次按 $100,000.00 运行"] : []),
      ...(comm == null ? ["手续费留空，本次按每笔 $1.00 计算"] : []),
    ]);
    try {
      const data = await runBacktest({
        symbol: form.symbol.trim().toUpperCase(),
        strategy_id: form.strategy_id,
        params: {},
        initial_capital: cap ?? 100000,
        period: form.period,
        commission: comm ?? 1,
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
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="策略回测"
        subtitle="用历史日线数据验证规则，结果不代表未来收益。基准为真实指数行情，缺失时会明确降级。"
      />

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <LineChart className="h-3.5 w-3.5 text-accent" aria-hidden />
              回测参数
            </span>
          }
          description={
            <span className="text-micro text-muted">
              手续费按每笔订单收取，滑点按成交额百分比计算；两者都会计入最终收益。
            </span>
          }
          aside={
            <div className="flex items-center gap-1.5">
              <Pill tone="neutral" title="全部输出均为历史区间的规则回放结果">
                历史回测
              </Pill>
              <Button variant="primary" size="sm" onClick={run} loading={result.state === "loading"}>
                <Play className="h-3.5 w-3.5" aria-hidden />
                运行回测
              </Button>
            </div>
          }
        />

        {strategies.state === "error" ? (
          <ErrorBlock
            title="策略列表加载失败"
            message={`${strategies.error}${strategies.code ? `（${strategies.code}）` : ""}。此时无法选择策略，回测不可运行。`}
            onRetry={loadStrategies}
          />
        ) : null}

        <div className="grid gap-2 border-t border-line px-3 py-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <GroupLabel>标的与区间</GroupLabel>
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
          <Field label="初始资金" hint="USD">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.initial_capital}
              onChange={(e) => patch({ initial_capital: e.target.value })}
            />
          </Field>

          <GroupLabel>成本与风控</GroupLabel>
          <Field label="手续费" hint="每笔">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.commission}
              onChange={(e) => patch({ commission: e.target.value })}
            />
          </Field>
          <Field label="滑点" hint="成交额 %">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.slippage_pct}
              onChange={(e) => patch({ slippage_pct: e.target.value })}
            />
          </Field>
          <Field label="止损" hint="留空不启用">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.stop_loss_pct}
              onChange={(e) => patch({ stop_loss_pct: e.target.value })}
            />
          </Field>
          <Field label="止盈" hint="留空不启用">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.take_profit_pct}
              onChange={(e) => patch({ take_profit_pct: e.target.value })}
            />
          </Field>
        </div>

        {selectedStrategy ? (
          <div className="border-t border-line px-3 py-1.5 text-micro text-muted">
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
          <ErrorBlock
            title="回测未通过"
            message={`${result.error}${result.code ? `（${result.code}）` : ""}。没有产生任何指标，不要据此判断策略优劣。`}
            onRetry={run}
          />
        </Card>
      ) : null}

      {result.state === "ready" ? (
        <>
          {filledDefaults.length > 0 ? (
            <Notice tone="warn" title="本次使用了兜底参数">
              <ul className="list-disc pl-4 text-micro">
                {filledDefaults.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
              <div className="mt-1 text-micro text-muted">
                留空的输入框不会报错，但会用上面的默认值参与计算；下面的收益与净值都以这组值为前提。
              </div>
            </Notice>
          ) : null}
          <BacktestView result={result.data} />
        </>
      ) : null}
    </div>
  );
}

function BacktestView({ result }: { result: BacktestResult }) {
  const { metrics, benchmark, request } = result;
  const degraded = benchmark.source === "BUY_AND_HOLD_SELF";
  const noBenchmark = benchmark.source === "NONE" || !benchmark.available;

  return (
    <>
      <Card>
        <CardHeader
          title="回测结论"
          description={
            <span className="text-micro text-muted">
              <span className="num">{request.symbol}</span> · {result.strategy.name} ·{" "}
              <span className="num">{result.period.start ?? "—"}</span> 至{" "}
              <span className="num">{result.period.end ?? "—"}</span>（
              <span className="num">{result.period.bars}</span> 根日线）· 初始资金{" "}
              <span className="num">{fmtMoney(metrics.initial_capital)}</span>
              <span className="ml-1 text-muted">（后端返回的本次前提）</span>
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone="neutral" title="历史回测结果，不代表未来收益">
                历史回测 · 非预测
              </Pill>
              <Pill tone="neutral" title="每笔订单手续费">
                手续费 <span className="num">{fmtNumber(request.commission, 2)}</span>/笔
              </Pill>
              <Pill tone="neutral" title="按成交额计算的滑点">
                滑点 <span className="num">{(request.slippage_pct * 100).toFixed(3)}%</span>
              </Pill>
            </div>
          }
        />

        <div className={METRIC_GRID}>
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

        <div className={METRIC_GRID}>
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
            sub={
              <span className="num">
                {metrics.winning_trades} 胜 / {metrics.losing_trades} 负
              </span>
            }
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

        <dl className="grid gap-x-5 gap-y-0 px-3 py-2 text-label sm:grid-cols-2 lg:grid-cols-3">
          <Row
            label="交易次数"
            value={`${metrics.trade_count}`}
            sub={
              metrics.total_orders == null ? "订单数不可用" : `共 ${metrics.total_orders} 笔订单`
            }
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
            <span className="text-micro text-muted">
              {benchmark.source === "INDEX_BARS"
                ? `基准为 ${benchmark.label} 的真实日线，按同一区间买入持有计算。`
                : degraded
                  ? "未取到指数基准行情，当前只展示标的自购持有曲线，不能据此判断跑赢大盘（Alpha 不具参考意义）。"
                  : "本次没有可用的基准数据，因此不比较基准收益与 Alpha。"}
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill
                tone={benchmark.source === "INDEX_BARS" ? "positive" : degraded ? "caution" : "negative"}
                title={
                  benchmark.source === "INDEX_BARS"
                    ? `真实指数行情：${benchmark.label}`
                    : degraded
                      ? "降级基准：买持本标的自身，不是指数"
                      : "基准不可用"
                }
              >
                {benchmark.source === "INDEX_BARS"
                  ? "真实指数"
                  : degraded
                    ? "降级基准"
                    : "无基准"}
              </Pill>
              <span className="text-micro text-muted">{benchmark.label}</span>
            </div>
          }
        />

        <div className={METRIC_GRID}>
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
            label="基准收益"
            value={metrics.benchmark_return_pct == null ? "—" : fmtPct(metrics.benchmark_return_pct)}
            sub={
              noBenchmark
                ? "基准不可用"
                : degraded
                  ? "降级基准（标的自购持有），非指数"
                  : benchmark.label
            }
          />
          <Metric
            label="超额收益（Alpha）"
            value={metrics.alpha_pct == null ? "—" : fmtPct(metrics.alpha_pct)}
            tone={
              metrics.alpha_pct == null ? "neutral" : metrics.alpha_pct > 0 ? "positive" : "negative"
            }
            sub={
              metrics.alpha_pct == null
                ? noBenchmark
                  ? "缺少基准，无法计算"
                  : "缺少可对齐的基准点，无法计算"
                : degraded
                  ? "对降级基准计算，仅供参考"
                  : undefined
            }
          />
          <Metric
            label="基准对齐"
            value={
              benchmark.total_dates > 0
                ? `${benchmark.aligned_dates}/${benchmark.total_dates}`
                : "—"
            }
            sub={
              benchmark.total_dates > 0 ? "可用于对齐的交易日数" : "没有可对齐的交易日"
            }
          />
        </div>

        {degraded || noBenchmark || result.benchmark_error ? (
          <div className="px-3 pb-2.5">
            <Notice
              tone="warn"
              title={degraded ? "基准已降级，不是真实指数" : "基准数据说明"}
            >
              <span className="text-micro">
                {degraded
                  ? "指数基准拉取失败或日期对齐不足，已降级为「买持本标的自身」。这条曲线不是 SPY/指数，Alpha 与超额收益都不具参考意义。"
                  : "基准行情缺失，本次不做基准对比，资金曲线只画策略净值。"}
              </span>
              {/* 后端给的原因照实贴出来，不概括、不吞掉。 */}
              {result.benchmark_error ? (
                <div className="mt-1 text-micro text-caution">
                  后端原文：<span className="num">{result.benchmark_error}</span>
                </div>
              ) : null}
            </Notice>
          </div>
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title="资金曲线"
          description={
            <span className="text-micro text-muted">
              策略净值与基准净值按初始资金归一化；缺失的基准点不插值，直接断开。
            </span>
          }
        />
        <div className="px-2 pb-2.5 pt-2">
          <BacktestEquityChart result={result} />
        </div>
      </Card>

      <Card>
        <CardHeader
          title="交易明细"
          description={
            <span className="text-micro text-muted">
              共 <span className="num">{result.trades.length}</span> 条记录，按时间顺序排列。
            </span>
          }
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
                  <Td className="num text-muted">{t.date}</Td>
                  <Td>
                    <Pill
                      tone={t.action === "BUY" ? "accent" : "neutral"}
                      title={t.action === "BUY" ? "历史回放中的买入成交" : "历史回放中的卖出成交"}
                    >
                      {t.action === "BUY" ? "买入" : "卖出"}
                    </Pill>
                  </Td>
                  <Td align="right" className="num text-inkSoft">
                    {fmtMoney(t.price)}
                  </Td>
                  <Td align="right" className="num text-inkSoft">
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

function Row({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-1 last:border-0">
      <dt className="text-micro text-muted">{label}</dt>
      <dd className="num text-label font-medium text-ink">
        {value}
        {sub ? <span className="ml-1.5 font-normal text-micro text-muted">{sub}</span> : null}
      </dd>
    </div>
  );
}

function GroupLabel({ children }: { children: ReactNode }) {
  return (
    <div className="col-span-full mt-1 flex items-center gap-2 text-label font-medium text-inkSoft first:mt-0">
      {children}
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
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="flex items-baseline justify-between gap-1">
        <span className="text-label font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-micro text-muted">{hint}</span> : null}
      </span>
      <div className="mt-0.5">{children}</div>
    </label>
  );
}

function num(raw: string): number | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
}