"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  FlaskConical,
  Layers,
  LineChart,
  Play,
  Rocket,
  Scale,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  createShadowSession,
  fetchStrategies,
  runBacktest,
  runBatchStrategyScan,
  runWalkForwardValidation,
  type BacktestResult,
  type BatchValidateResponse,
  type Strategy,
  type WalkForwardResponse,
} from "@/lib/api";
import { BacktestEquityChart } from "@/components/BacktestEquityChart";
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
  Pill,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";

const DENSE_TABLE = "[&_th]:py-1";
const METRIC_GRID =
  "grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel";

type LabTab = "single" | "walk_forward" | "batch";

type LoadState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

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
  cooldown_bars: string;
  trailing_stop_pct: string;
  partial_tp_pct: string;
  closed_bars_only: boolean;
};

const DEFAULT_FORM: Form = {
  symbol: "AAPL",
  strategy_id: "chanlun_structure",
  period: "2y",
  initial_capital: "100000",
  commission: "1",
  slippage_pct: "0.05",
  stop_loss_pct: "7",
  take_profit_pct: "20",
  cooldown_bars: "3",
  trailing_stop_pct: "6",
  partial_tp_pct: "10",
  closed_bars_only: true,
};

function verdictTone(verdict: string): PillTone {
  if (verdict === "EXPECTANCY_PASS") return "positive";
  if (verdict === "OVERFIT_WARN") return "caution";
  if (verdict === "NEGATIVE_EXPECTANCY") return "negative";
  return "neutral";
}

export default function StrategyPage() {
  const [tab, setTab] = useState<LabTab>("single");
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [form, setForm] = useState<Form>(DEFAULT_FORM);

  const [result, setResult] = useState<LoadState<BacktestResult>>({ state: "idle" });
  const [filledDefaults, setFilledDefaults] = useState<string[]>([]);

  // Walk-Forward OOS state
  const [wfSplits, setWfSplits] = useState("3");
  const [wfState, setWfState] = useState<LoadState<WalkForwardResponse>>({ state: "idle" });

  // Multi-Symbol Batch Scan + Ledoit-Wolf Risk Parity state
  const [batchSymbols, setBatchSymbols] = useState("NVDA, AAPL, MSFT, 0700.HK, BTC-USDT");
  const [batchState, setBatchState] = useState<LoadState<BatchValidateResponse>>({ state: "idle" });

  // One-click Deploy to Shadow Trading state
  const [deployingShadow, setDeployingShadow] = useState(false);
  const [shadowToast, setShadowToast] = useState<{
    tone: "success" | "danger";
    text: string;
  } | null>(null);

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

  const commonExecPayload = () => {
    const sl = num(form.stop_loss_pct);
    const tp = num(form.take_profit_pct);
    const trail = num(form.trailing_stop_pct);
    const partial = num(form.partial_tp_pct);
    const cap = num(form.initial_capital);
    const comm = num(form.commission);
    const cd = num(form.cooldown_bars);
    return {
      initial_capital: cap ?? 100000,
      commission: comm ?? 1,
      slippage_pct: (num(form.slippage_pct) ?? 0) / 100,
      stop_loss_pct: sl != null ? sl / 100 : null,
      take_profit_pct: tp != null ? tp / 100 : null,
      cooldown_bars: cd != null ? Math.max(0, Math.round(cd)) : 0,
      trailing_stop_pct: trail != null ? trail / 100 : null,
      partial_tp_pct: partial != null ? partial / 100 : null,
      closed_bars_only: form.closed_bars_only,
    };
  };

  const runSingle = async () => {
    setResult({ state: "loading" });
    setShadowToast(null);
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
        period: form.period,
        ...commonExecPayload(),
      });
      setResult({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setResult({ state: "error", error: err.message, code: err.code });
    }
  };

  const runWalkForward = async () => {
    setWfState({ state: "loading" });
    setShadowToast(null);
    try {
      const data = await runWalkForwardValidation({
        symbol: form.symbol.trim().toUpperCase(),
        strategy_id: form.strategy_id,
        period: form.period,
        n_splits: Number(wfSplits) || 3,
        ...commonExecPayload(),
      });
      setWfState({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setWfState({ state: "error", error: err.message, code: err.code });
    }
  };

  const runBatch = async () => {
    setBatchState({ state: "loading" });
    try {
      const data = await runBatchStrategyScan({
        symbols: batchSymbols,
        strategy_id: form.strategy_id,
        period: form.period,
        ...commonExecPayload(),
      });
      setBatchState({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setBatchState({ state: "error", error: err.message, code: err.code });
    }
  };

  const deployToShadow = async (targetSymbol?: string) => {
    const sym = (targetSymbol || form.symbol).trim().toUpperCase();
    if (!sym) return;
    setDeployingShadow(true);
    setShadowToast(null);
    const exec = commonExecPayload();
    try {
      const res = await createShadowSession({
        symbol: sym,
        strategy_id: form.strategy_id,
        interval: "1d",
        initial_capital: exec.initial_capital,
        stop_loss_pct: exec.stop_loss_pct ?? 0.06,
        take_profit_pct: exec.take_profit_pct ?? 0.15,
        trailing_stop_pct: exec.trailing_stop_pct,
        partial_tp_pct: exec.partial_tp_pct,
        cooldown_bars: exec.cooldown_bars,
        closed_bars_only: exec.closed_bars_only,
        max_allowed_dd_pct: 12.0,
      });
      setShadowToast({
        tone: "success",
        text: `已部署零资金影子盘「${res.session.name}」（淘汰最大回撤红线 12%），系统将按最新闭合 K 线持续实测前向胜率。`,
      });
    } catch (e) {
      setShadowToast({ tone: "danger", text: (e as ApiError).message || "部署影子盘失败" });
    } finally {
      setDeployingShadow(false);
    }
  };

  const selectedStrategy =
    strategies.state === "ready"
      ? strategies.data.find((s) => s.id === form.strategy_id)
      : undefined;

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="策略实验室与样本外验证"
        subtitle="支持缠论零未来函数策略、RSI+EMA 共振计分卡、冷静期/追踪止损/T1分批止盈、Walk-Forward 样本外检验与 Ledoit-Wolf 风险平价配仓。"
        action={
          <Button variant="secondary" size="sm" href="/trading?tab=shadow">
            <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
            查看运行中的影子盘
          </Button>
        }
      />

      {/* Mode Switch Tabs */}
      <div
        className="inline-flex flex-wrap rounded-control border border-lineStrong bg-white p-0.5"
        role="tablist"
        aria-label="策略实验室模式"
      >
        {(
          [
            { id: "single", label: "单标深度回测", icon: LineChart },
            { id: "walk_forward", label: "Walk-Forward 样本外检验", icon: FlaskConical },
            { id: "batch", label: "多标的扫描 & 风险平价配仓", icon: Scale },
          ] as const
        ).map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.id)}
              className={clsx(
                "inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-label font-medium transition-colors",
                active ? "bg-accent text-white shadow-sm" : "text-inkSoft hover:bg-canvas hover:text-ink",
              )}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden />
              {t.label}
            </button>
          );
        })}
      </div>

      {/* Shared Strategy & Practical Execution Rules Form */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
              策略与实战执行规则
            </span>
          }
          description={
            <span className="text-micro text-muted">
              内置冷静期（防止损后立刻接飞刀）、追踪止损、T1 分批锁利+保本移动止损与闭合 K 线防闪烁；美/港/A 股按 252 日、加密货币（如 BTC-USDT）按 365 日年化。
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              {tab === "single" ? (
                <Button variant="primary" size="sm" onClick={runSingle} loading={result.state === "loading"}>
                  <Play className="h-3.5 w-3.5" aria-hidden />
                  运行单标回测
                </Button>
              ) : tab === "walk_forward" ? (
                <Button variant="primary" size="sm" onClick={runWalkForward} loading={wfState.state === "loading"}>
                  <FlaskConical className="h-3.5 w-3.5" aria-hidden />
                  运行样本外检验
                </Button>
              ) : (
                <Button variant="primary" size="sm" onClick={runBatch} loading={batchState.state === "loading"}>
                  <Scale className="h-3.5 w-3.5" aria-hidden />
                  扫描并计算风险平价
                </Button>
              )}
            </div>
          }
        />

        {strategies.state === "error" ? (
          <ErrorBlock
            title="策略列表加载失败"
            message={`${strategies.error}${strategies.code ? `（${strategies.code}）` : ""}`}
            onRetry={loadStrategies}
          />
        ) : null}

        <div className="grid gap-2 border-t border-line px-3 py-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <GroupLabel>标的、策略与区间</GroupLabel>
          {tab === "batch" ? (
            <div className="sm:col-span-2">
              <Field label="批量标的池（逗号分隔，留空自动用自选池）">
                <input
                  className={`${INPUT} uppercase`}
                  value={batchSymbols}
                  onChange={(e) => setBatchSymbols(e.target.value)}
                  placeholder="NVDA, AAPL, MSFT, 0700.HK, BTC-USDT"
                />
              </Field>
            </div>
          ) : (
            <Field label="标的代码" hint="支持股/币">
              <input
                className={`${INPUT} uppercase`}
                value={form.symbol}
                onChange={(e) => patch({ symbol: e.target.value })}
                placeholder="AAPL / NVDA / 0700.HK / BTC-USDT"
              />
            </Field>
          )}

          <Field label="策略引擎">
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

          {tab === "walk_forward" ? (
            <Field label="样本外折数（Folds）" hint="2 ~ 4 折">
              <select
                className={INPUT}
                value={wfSplits}
                onChange={(e) => setWfSplits(e.target.value)}
              >
                <option value="2">2 折滚动检验</option>
                <option value="3">3 折滚动检验（推荐）</option>
                <option value="4">4 折滚动检验</option>
              </select>
            </Field>
          ) : tab === "single" ? (
            <Field label="初始资金" hint="本币">
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.initial_capital}
                onChange={(e) => patch({ initial_capital: e.target.value })}
              />
            </Field>
          ) : null}

          <GroupLabel>成本与实战风控规则（Cooldown · Trailing Stop · T1 Partial TP）</GroupLabel>
          <Field label="手续费 / 滑点%" hint="每笔 / %">
            <div className="grid grid-cols-2 gap-1">
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.commission}
                onChange={(e) => patch({ commission: e.target.value })}
                title="每笔手续费"
              />
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.slippage_pct}
                onChange={(e) => patch({ slippage_pct: e.target.value })}
                title="滑点百分比 %"
              />
            </div>
          </Field>
          <Field label="硬止损 / T2 止盈%" hint="留空关闭">
            <div className="grid grid-cols-2 gap-1">
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.stop_loss_pct}
                onChange={(e) => patch({ stop_loss_pct: e.target.value })}
                placeholder="止损%"
              />
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.take_profit_pct}
                onChange={(e) => patch({ take_profit_pct: e.target.value })}
                placeholder="止盈%"
              />
            </div>
          </Field>
          <Field label="追踪止损% / T1分批%" hint="先平50%保本">
            <div className="grid grid-cols-2 gap-1">
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.trailing_stop_pct}
                onChange={(e) => patch({ trailing_stop_pct: e.target.value })}
                placeholder="追踪%"
              />
              <input
                className={INPUT}
                inputMode="decimal"
                value={form.partial_tp_pct}
                onChange={(e) => patch({ partial_tp_pct: e.target.value })}
                placeholder="T1%"
              />
            </div>
          </Field>
          <Field label="卖出冷静期（根）" hint="防接飞刀">
            <div className="grid grid-cols-[minmax(52px,1fr)_auto] items-center gap-1.5">
              <input
                className={INPUT}
                type="number"
                min="0"
                max="30"
                value={form.cooldown_bars}
                onChange={(e) => patch({ cooldown_bars: e.target.value })}
              />
              <label className="inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-control border border-line bg-white/80 px-2 py-1.5 text-nano font-medium text-inkSoft hover:border-accent/40">
                <input
                  type="checkbox"
                  checked={form.closed_bars_only}
                  onChange={(e) => patch({ closed_bars_only: e.target.checked })}
                  className="accent-accent"
                />
                闭合K线
              </label>
            </div>
          </Field>
        </div>

        {selectedStrategy ? (
          <div className="border-t border-line px-3 py-1.5 text-micro text-muted">
            {selectedStrategy.description}
          </div>
        ) : null}
      </Card>

      {shadowToast ? (
        <Notice tone={shadowToast.tone === "success" ? "success" : "danger"}>
          {shadowToast.text}{" "}
          {shadowToast.tone === "success" ? (
            <Link href="/trading" className="font-semibold text-accent underline">
              前往自动交易中心 → 影子盘看板查看 →
            </Link>
          ) : null}
        </Notice>
      ) : null}

      {/* ================================================= TAB 1: SINGLE BACKTEST */}
      {tab === "single" ? (
        <>
          {result.state === "idle" ? (
            <Card>
              <EmptyBlock
                title="尚未运行单标回测"
                description="推荐选择「缠论 1B/2B/3B 与中枢突破」或「RSI + EMA 共振计分卡」，点击「运行单标回测」查看含 95% VaR / CVaR 与回撤修复期的完整体检。"
              />
            </Card>
          ) : null}
          {result.state === "loading" ? (
            <Card>
              <LoadingBlock label="正在拉取历史行情并严格零未来函数逐根回放…" rows={5} />
            </Card>
          ) : null}
          {result.state === "error" ? (
            <Card>
              <ErrorBlock
                title="回测未通过"
                message={`${result.error}${result.code ? `（${result.code}）` : ""}。没有产生任何指标，不要据此判断策略优劣。`}
                onRetry={runSingle}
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
                </Notice>
              ) : null}
              <BacktestView
                result={result.data}
                onDeployShadow={() => deployToShadow(result.data.request.symbol)}
                deployingShadow={deployingShadow}
              />
            </>
          ) : null}
        </>
      ) : null}

      {/* ================================================= TAB 2: WALK-FORWARD OOS */}
      {tab === "walk_forward" ? (
        <>
          {wfState.state === "idle" ? (
            <Card>
              <EmptyBlock
                title="Walk-Forward 滚动样本外检验"
                description="把历史数据切分为多段「样本内（IS）→ 样本外（OOS）」前向窗口，严防参数过拟合，验证策略在未知行情中是否仍保持正期望。"
              />
            </Card>
          ) : null}
          {wfState.state === "loading" ? (
            <Card>
              <LoadingBlock label="正在切分多折样本外窗口并滚动验证…" rows={5} />
            </Card>
          ) : null}
          {wfState.state === "error" ? (
            <Card>
              <ErrorBlock title="样本外检验失败" message={wfState.error} onRetry={runWalkForward} />
            </Card>
          ) : null}
          {wfState.state === "ready" ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>
                      Walk-Forward 检验结论 · <span className="num">{wfState.data.symbol}</span>
                    </span>
                    <Pill tone={verdictTone(wfState.data.verdict)}>
                      {wfState.data.verdict_label}
                    </Pill>
                  </span>
                }
                aside={
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => deployToShadow(wfState.data.symbol)}
                    loading={deployingShadow}
                  >
                    <Rocket className="h-3.5 w-3.5" aria-hidden />
                    部署至零资金影子盘
                  </Button>
                }
              />

              {wfState.data.summary ? (
                <div className={METRIC_GRID}>
                  <Metric
                    label="样本内平均收益 (IS)"
                    value={fmtPct(wfState.data.summary.avg_is_return_pct)}
                  />
                  <Metric
                    label="样本外平均收益 (OOS)"
                    value={fmtPct(wfState.data.summary.avg_oos_return_pct)}
                    tone={wfState.data.summary.avg_oos_return_pct > 0 ? "positive" : "negative"}
                    sub={`盈利折数 ${wfState.data.summary.positive_oos_folds}/${wfState.data.summary.folds_count}`}
                  />
                  <Metric
                    label="样本外均值夏普"
                    value={
                      wfState.data.summary.avg_oos_sharpe == null
                        ? "—"
                        : fmtNumber(wfState.data.summary.avg_oos_sharpe, 2)
                    }
                    sub={
                      wfState.data.summary.oos_retention_ratio != null
                        ? `收益留存率 ${(wfState.data.summary.oos_retention_ratio * 100).toFixed(0)}%`
                        : "样本外成交 " + wfState.data.summary.total_oos_trades + " 笔"
                    }
                  />
                  <Metric
                    label="样本外最差回撤"
                    value={fmtPct(-wfState.data.summary.worst_oos_drawdown_pct)}
                    tone={wfState.data.summary.worst_oos_drawdown_pct > 20 ? "negative" : "neutral"}
                  />
                </div>
              ) : null}

              {wfState.data.folds.length > 0 ? (
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>折次</Th>
                      <Th>样本内区间 (IS)</Th>
                      <Th>样本外区间 (OOS)</Th>
                      <Th align="right">IS 收益</Th>
                      <Th align="right">OOS 收益</Th>
                      <Th align="right">OOS 夏普</Th>
                      <Th align="right">OOS 最大回撤</Th>
                      <Th align="right">OOS 胜率 / 笔数</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {wfState.data.folds.map((f) => (
                      <tr key={f.fold} className="hover:bg-panelAlt">
                        <Td className="num font-semibold">Fold #{f.fold}</Td>
                        <Td className="num text-nano text-muted">{f.is_range}</Td>
                        <Td className="num text-nano text-ink">{f.oos_range}</Td>
                        <Td align="right" className="num">{fmtPct(f.is_return_pct)}</Td>
                        <Td
                          align="right"
                          className={clsx(
                            "num font-semibold",
                            f.oos_return_pct > 0 ? "text-positive" : "text-negative",
                          )}
                        >
                          {fmtPct(f.oos_return_pct)}
                        </Td>
                        <Td align="right" className="num">
                          {f.oos_sharpe == null ? "—" : fmtNumber(f.oos_sharpe, 2)}
                        </Td>
                        <Td align="right" className="num text-negative">
                          {fmtPct(-f.oos_max_dd_pct)}
                        </Td>
                        <Td align="right" className="num text-nano">
                          {f.oos_win_rate_pct == null ? "—" : fmtPct(f.oos_win_rate_pct)} · {f.oos_trades} 笔
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              ) : null}
            </Card>
          ) : null}
        </>
      ) : null}

      {/* ================================================= TAB 3: BATCH & RISK PARITY */}
      {tab === "batch" ? (
        <>
          {batchState.state === "idle" ? (
            <Card>
              <EmptyBlock
                title="多标的批量扫描 & Ledoit-Wolf 风险平价配仓"
                description="横向比较同一策略在多个股票/加密货币上的夏普、VaR 与盈亏比，并基于 Ledoit-Wolf 收缩协方差矩阵计算等风险贡献（Risk Parity）与最小方差仓位配比。"
              />
            </Card>
          ) : null}
          {batchState.state === "loading" ? (
            <Card>
              <LoadingBlock label="正在批量回测多标的并求解 Ledoit-Wolf 风险平价权重…" rows={6} />
            </Card>
          ) : null}
          {batchState.state === "error" ? (
            <Card>
              <ErrorBlock title="批量扫描失败" message={batchState.error} onRetry={runBatch} />
            </Card>
          ) : null}
          {batchState.state === "ready" ? (
            <div className="space-y-3">
              {/* Leaderboard */}
              <Card>
                <CardHeader
                  title={`多标的策略表现排行榜（成功 ${batchState.data.succeeded_count}/${batchState.data.count}）`}
                  description="按夏普比率与累计收益降序排列，支持将表现优异的标的直接部署至影子盘前向验证。"
                />
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>标的</Th>
                      <Th align="right">累计收益</Th>
                      <Th align="right">最大回撤</Th>
                      <Th align="right">夏普</Th>
                      <Th align="right">95% VaR / CVaR</Th>
                      <Th align="right">胜率 / 盈亏比</Th>
                      <Th align="right">交易数</Th>
                      <Th align="right">操作</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {batchState.data.leaderboard.map((row) => (
                      <tr key={row.symbol} className="hover:bg-panelAlt">
                        <Td className="num font-semibold text-ink">{row.symbol}</Td>
                        {!row.success ? (
                          <Td colSpan={7} className="text-micro text-negative">
                            {row.error || "回测失败"}
                          </Td>
                        ) : (
                          <>
                            <Td
                              align="right"
                              className={clsx(
                                "num font-semibold",
                                (row.total_return_pct || 0) >= 0 ? "text-positive" : "text-negative",
                              )}
                            >
                              {fmtPct(row.total_return_pct)}
                            </Td>
                            <Td align="right" className="num text-negative">
                              {fmtPct(-(row.max_drawdown_pct || 0))}
                            </Td>
                            <Td align="right" className="num">
                              {row.sharpe_ratio == null ? "—" : fmtNumber(row.sharpe_ratio, 2)}
                            </Td>
                            <Td align="right" className="num text-nano">
                              {row.var_95_1d_pct == null ? "—" : `-${row.var_95_1d_pct}%`} /{" "}
                              {row.cvar_95_1d_pct == null ? "—" : `-${row.cvar_95_1d_pct}%`}
                            </Td>
                            <Td align="right" className="num text-nano">
                              {row.win_rate_pct == null ? "—" : fmtPct(row.win_rate_pct)} /{" "}
                              {row.profit_factor == null ? "—" : fmtNumber(row.profit_factor, 2)}
                            </Td>
                            <Td align="right" className="num">{row.trade_count}</Td>
                            <Td align="right">
                              <button
                                type="button"
                                onClick={() => deployToShadow(row.symbol)}
                                disabled={deployingShadow}
                                className="text-micro font-medium text-accent hover:underline"
                              >
                                部署影子盘 →
                              </button>
                            </Td>
                          </>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              </Card>

              {/* Ledoit-Wolf Risk Parity vs Min Variance Card */}
              {batchState.data.portfolio_allocation ? (
                <Card>
                  <CardHeader
                    title={
                      <span className="flex items-center gap-1.5">
                        <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                        Ledoit-Wolf 收缩协方差 · 风险平价（Risk Parity）配仓建议
                      </span>
                    }
                    description={batchState.data.portfolio_allocation.note}
                    aside={
                      <div className="flex items-center gap-1.5 text-nano">
                        <Badge tone="accent">
                          对齐样本 {batchState.data.portfolio_allocation.aligned_observations} 日
                        </Badge>
                        <Badge tone="neutral">
                          收缩系数 λ={batchState.data.portfolio_allocation.ledoit_wolf_shrinkage}
                        </Badge>
                      </div>
                    }
                  />
                  <div className="grid gap-3 p-3 md:grid-cols-2">
                    {(
                      [
                        {
                          title: "风险平价权重（Risk Parity · 推荐稳健型）",
                          data: batchState.data.portfolio_allocation.risk_parity,
                        },
                        {
                          title: "最小方差权重（Minimum Variance · 防守型）",
                          data: batchState.data.portfolio_allocation.min_variance,
                        },
                      ] as const
                    ).map((box) => (
                      <div key={box.title} className="rounded-control border border-line bg-panelAlt p-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-label font-semibold text-ink">{box.title}</span>
                          <span className="num text-nano text-muted">
                            组合年化波动 {box.data.annualized_volatility_pct}%
                          </span>
                        </div>
                        <div className="mt-2.5 space-y-2">
                          {Object.entries(box.data.weights).map(([sym, wPct]) => {
                            const rcPct = box.data.risk_shares[sym] ?? 0;
                            return (
                              <div key={sym}>
                                <div className="flex items-center justify-between text-micro">
                                  <span className="num font-semibold text-ink">{sym}</span>
                                  <span className="num text-inkSoft">
                                    资金权重 <strong>{wPct.toFixed(1)}%</strong> · 风险贡献{" "}
                                    {rcPct.toFixed(1)}%
                                  </span>
                                </div>
                                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-line">
                                  <div
                                    className="h-full rounded-full bg-accent"
                                    style={{ width: `${Math.min(100, Math.max(2, wPct))}%` }}
                                  />
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </div>
                </Card>
              ) : null}
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function BacktestView({
  result,
  onDeployShadow,
  deployingShadow,
}: {
  result: BacktestResult;
  onDeployShadow: () => void;
  deployingShadow: boolean;
}) {
  const { metrics, benchmark, request } = result;
  const degraded = benchmark.source === "BUY_AND_HOLD_SELF";
  const noBenchmark = benchmark.source === "NONE" || !benchmark.available;
  const dd = metrics.drawdown_detail;

  return (
    <>
      <Card>
        <CardHeader
          title="回测结论与尾部风险体检"
          description={
            <span className="text-micro text-muted">
              <span className="num">{request.symbol}</span> · {result.strategy.name} ·{" "}
              <span className="num">{result.period.start ?? "—"}</span> 至{" "}
              <span className="num">{result.period.end ?? "—"}</span>（
              <span className="num">{result.period.bars}</span> 根 · 按{" "}
              <span className="num">{metrics.periods_per_year ?? 252}</span> 日年化）
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone="neutral">历史回测 · 非预测</Pill>
              <Button size="sm" variant="primary" onClick={onDeployShadow} loading={deployingShadow}>
                <Rocket className="h-3.5 w-3.5" aria-hidden />
                部署到零资金影子盘
              </Button>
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
            sub={
              dd
                ? dd.recovered
                  ? `已于 ${dd.recovered_date || "当期"} 修复`
                  : `谷底 ${dd.trough_date || "—"} · 尚未修复`
                : `年化波动 ${fmtPct(metrics.annualized_volatility_pct)}`
            }
          />
          <Metric
            label="1日 95% VaR / CVaR"
            value={
              metrics.var_95_1d_pct == null
                ? "—"
                : `-${metrics.var_95_1d_pct}% / -${metrics.cvar_95_1d_pct ?? metrics.var_95_1d_pct}%`
            }
            sub={
              metrics.var_95_1d_pct == null
                ? "样本 < 60 根不硬算尾部风险"
                : "正常日 95% 置信亏损 / 尾部均值亏损"
            }
          />
        </div>

        <div className={METRIC_GRID}>
          <Metric
            label="夏普 / Sortino"
            value={`${metrics.sharpe_ratio == null ? "—" : fmtNumber(metrics.sharpe_ratio, 2)} / ${
              metrics.sortino_ratio == null ? "—" : fmtNumber(metrics.sortino_ratio, 2)
            }`}
            sub={`Calmar ${metrics.calmar_ratio == null ? "—" : fmtNumber(metrics.calmar_ratio, 2)}`}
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
          <Metric
            label="单笔数学期望 (Expectancy)"
            value={
              metrics.expectancy_r == null
                ? metrics.expectancy_amount == null
                  ? "—"
                  : fmtMoney(metrics.expectancy_amount)
                : `${metrics.expectancy_r > 0 ? "+" : ""}${metrics.expectancy_r} R`
            }
            tone={
              (metrics.expectancy_amount || 0) > 0
                ? "positive"
                : (metrics.expectancy_amount || 0) < 0
                  ? "negative"
                  : "neutral"
            }
            sub={
              metrics.expectancy_amount != null
                ? `单笔均盈亏 ${fmtMoney(metrics.expectancy_amount)}`
                : "需产生已平仓交易"
            }
          />
        </div>

        <dl className="grid gap-x-5 gap-y-0 px-3 py-2 text-label sm:grid-cols-2 lg:grid-cols-3">
          <Row
            label="已平仓次数"
            value={`${metrics.trade_count}`}
            sub={metrics.total_orders == null ? undefined : `共 ${metrics.total_orders} 笔成交`}
          />
          <Row
            label="平均持仓"
            value={metrics.avg_holding_days == null ? "—" : `${fmtNumber(metrics.avg_holding_days, 1)} 天`}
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
                  ? "未取到指数基准行情，当前只展示标的自购持有曲线，不能据此判断跑赢大盘。"
                  : "本次没有可用的基准数据，因此不比较基准收益与 Alpha。"}
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill
                tone={benchmark.source === "INDEX_BARS" ? "positive" : degraded ? "caution" : "negative"}
              >
                {benchmark.source === "INDEX_BARS" ? "真实指数" : degraded ? "降级基准" : "无基准"}
              </Pill>
              <span className="text-micro text-muted">{benchmark.label}</span>
            </div>
          }
        />

        <div className={METRIC_GRID}>
          <Metric
            label="策略收益"
            value={fmtPct(metrics.total_return_pct)}
            tone={metrics.total_return_pct > 0 ? "positive" : metrics.total_return_pct < 0 ? "negative" : "neutral"}
          />
          <Metric
            label="基准收益"
            value={metrics.benchmark_return_pct == null ? "—" : fmtPct(metrics.benchmark_return_pct)}
            sub={noBenchmark ? "基准不可用" : degraded ? "降级基准，非指数" : benchmark.label}
          />
          <Metric
            label="超额收益（Alpha）"
            value={metrics.alpha_pct == null ? "—" : fmtPct(metrics.alpha_pct)}
            tone={metrics.alpha_pct == null ? "neutral" : metrics.alpha_pct > 0 ? "positive" : "negative"}
          />
          <Metric
            label="基准对齐"
            value={benchmark.total_dates > 0 ? `${benchmark.aligned_dates}/${benchmark.total_dates}` : "—"}
          />
        </div>

        {degraded || noBenchmark || result.benchmark_error ? (
          <div className="px-3 pb-2.5">
            <Notice tone="warn" title={degraded ? "基准已降级，不是真实指数" : "基准数据说明"}>
              <span className="text-micro">
                {degraded
                  ? "指数基准拉取失败或日期对齐不足，已降级为「买持本标的自身」。"
                  : "基准行情缺失，资金曲线只画策略净值。"}
              </span>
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
              共 <span className="num">{result.trades.length}</span> 条记录（含 T1 分批止盈、追踪止损与信号平仓原因）。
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
                <Th>动作 / 原因</Th>
                <Th align="right">价格</Th>
                <Th align="right">数量</Th>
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
                    <div className="flex items-center gap-1.5">
                      <Pill
                        tone={
                          t.action === "BUY"
                            ? "accent"
                            : t.action === "SELL_PARTIAL"
                              ? "positive"
                              : "neutral"
                        }
                      >
                        {t.action === "BUY"
                          ? "买入"
                          : t.action === "SELL_PARTIAL"
                            ? "T1 分批止盈"
                            : "平仓卖出"}
                      </Pill>
                      {t.exit_reason ? (
                        <span className="text-nano text-muted">{t.exit_reason}</span>
                      ) : null}
                    </div>
                  </Td>
                  <Td align="right" className="num text-inkSoft">{fmtMoney(t.price)}</Td>
                  <Td align="right" className="num text-inkSoft">{t.shares}</Td>
                  <Td align="right" className="num text-inkSoft">{fmtMoney(t.amount ?? t.price * t.shares)}</Td>
                  <Td align="right" className="num text-muted">{fmtMoney(t.commission)}</Td>
                  <Td align="right" className="num text-muted">{fmtMoney(t.slippage)}</Td>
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
      <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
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