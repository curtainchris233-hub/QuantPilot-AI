"use client";

import clsx from "clsx";
import { FlaskConical, Rocket, Scale, ShieldCheck } from "lucide-react";
import type { BacktestResult, BatchValidateResponse, WalkForwardResponse } from "@/lib/api";
import { fmtRate } from "@/lib/format";
import { BacktestView } from "./BacktestView";
import { InfoTip, MotionBar } from "@/components/motion";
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
  Pill,
  TableWrap,
  Td,
  Th,
  fmtNumber,
  fmtPct,
} from "@/components/ui";
import { METRIC_GRID, verdictTone, type LabTab, type LoadState } from "./strategyHelpers";
import {
  factorAvailabilityLabel,
  factorAvailabilityTone,
  factorAvailabilityWindow,
  summarizeFactorAvailability,
} from "./factorAvailability";

interface StrategyDiagnosticsTabsProps {
  tab: "single" | "walk_forward" | "batch";
  symbol: string;
  result: LoadState<BacktestResult>;
  filledDefaults: string[];
  wfState: LoadState<WalkForwardResponse>;
  batchState: LoadState<BatchValidateResponse>;
  canAccessPrivate: boolean;
  backtestPermitsSandbox: boolean;
  walkForwardPermitsSandbox: boolean;
  deployingShadow: boolean;
  runSingle: () => void;
  runWalkForward: () => void;
  runBatch: () => void;
  deployToShadow: (symbol?: string) => void;
  onSwitchTab: (next: LabTab) => void;
}

export function StrategyDiagnosticsTabs({
  tab,
  symbol,
  result,
  filledDefaults,
  wfState,
  batchState,
  canAccessPrivate,
  backtestPermitsSandbox,
  walkForwardPermitsSandbox,
  deployingShadow,
  runSingle,
  runWalkForward,
  runBatch,
  deployToShadow,
  onSwitchTab,
}: StrategyDiagnosticsTabsProps) {
  if (tab === "single") {
    return (
      <>
        {result.state === "idle" ? (
          <Card>
            <EmptyBlock
              title="准备运行单股深度回测"
              description="推荐选择「缠论 1B/2B/3B 与中枢突破」或「RSI + EMA 共振计分卡」，查看首屏研究裁决与含 95% VaR / CVaR 的完整体检。"
              action={
                <Button variant="primary" size="sm" onClick={() => runSingle()}>
                  立即运行回测
                </Button>
              }
            />
          </Card>
        ) : null}
        {result.state === "loading" ? (
          <Card>
            <LoadingBlock label={`正在拉取 ${symbol} 历史行情并严格零未来函数逐根回放…`} rows={5} />
          </Card>
        ) : null}
        {result.state === "error" ? (
          <Card>
            <ErrorBlock
              title="回测未通过适用性或数据门禁"
              message={`${result.error}${result.code ? `（${result.code}）` : ""}。没有产生任何指标，不要据此判断策略优劣。`}
              onRetry={() => runSingle()}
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
              canAccessPrivate={canAccessPrivate}
              canSendToSandbox={backtestPermitsSandbox}
              onDeployShadow={() => deployToShadow(result.data.request.symbol)}
              onOpenRobustness={() => onSwitchTab("robustness")}
              onOpenGovernance={() => onSwitchTab("governance")}
              deployingShadow={deployingShadow}
            />
          </>
        ) : null}
      </>
    );
  }

  if (tab === "walk_forward") {
    const walkForwardAvailability = summarizeFactorAvailability(
      wfState.state === "ready" ? wfState.data.factor_availability : undefined,
    );
    return (
      <>
        {wfState.state === "idle" ? (
          <Card>
            <EmptyBlock
              title="Walk-Forward 滚动样本外检验"
              description="把历史数据切分为多段「样本内（IS）→ 样本外（OOS）」前向窗口，严防参数过拟合，验证策略在未知行情中是否仍保持正期望。"
              action={
                <Button
                  variant="primary"
                  size="sm"
                  onClick={runWalkForward}
                  icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                >
                  立即运行样本外检验
                </Button>
              }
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
                    样本外滚动检验结论 · <span className="num">{wfState.data.symbol}</span>
                  </span>
                  <InfoTip text="Walk-Forward（WFO）将历史切分为连续的训练段（IS）与未知验证段（OOS），避免只挑历史最高分参数导致的过拟合。" />
                  <Pill tone={verdictTone(wfState.data.verdict)}>{wfState.data.verdict_label}</Pill>
                </span>
              }
              aside={
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => deployToShadow(wfState.data.symbol)}
                  disabled={!walkForwardPermitsSandbox}
                  loading={deployingShadow}
                  icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
                  title={
                    walkForwardPermitsSandbox
                      ? "样本外验证已通过，可创建零资金影子盘"
                      : "样本外验证未通过，不能进入模拟交易"
                  }
                >
                  {walkForwardPermitsSandbox ? "部署至零资金影子盘" : "样本外未通过，禁止部署"}
                </Button>
              }
            />

            {wfState.data.summary ? (
              <div className={METRIC_GRID}>
                <Metric label="样本内平均收益 (IS)" value={fmtPct(wfState.data.summary.avg_is_return_pct)} />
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

            <div className="border-t border-line px-3 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="text-micro font-medium text-ink">因子可得性</span>
                <span
                  className={clsx(
                    "text-nano",
                    walkForwardAvailability.total > 0 ? "text-muted" : "text-caution",
                  )}
                >
                  {walkForwardAvailability.total > 0
                    ? `${walkForwardAvailability.used}/${walkForwardAvailability.total} 个输入已实际参与；不可得 ${walkForwardAvailability.unavailable} 个；样本不足 ${walkForwardAvailability.insufficient} 个`
                    : "后端未返回本次样本外验证的因子可得性，不能据此确认任何因子已验证"}
                </span>
              </div>
              {wfState.data.factor_availability?.length ? (
                <div className="mt-1.5 grid gap-1.5 sm:grid-cols-2">
                  {wfState.data.factor_availability.map((item) => (
                    <div
                      key={item.factor_id}
                      className="rounded-md border border-line bg-surface/40 px-2 py-1.5 text-micro"
                      title={item.reason_zh}
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Pill tone={factorAvailabilityTone(item)}>
                          {factorAvailabilityLabel(item)}
                        </Pill>
                        <span className="font-medium text-ink">{item.name_zh}</span>
                        <span className="font-mono text-nano text-muted">{item.factor_id}</span>
                      </div>
                      <div className="mt-1 text-nano text-muted">
                        {factorAvailabilityWindow(item)}
                        {item.coverage_pct != null ? ` · 覆盖 ${item.coverage_pct}%` : ""}
                      </div>
                      {!item.available || !item.used_in_result ? (
                        <div className="mt-1 text-nano text-caution">{item.reason_zh}</div>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>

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
                      <Td className="num font-semibold">第 {f.fold} 折</Td>
                      <Td className="num text-nano text-muted">{f.is_range}</Td>
                      <Td className="num text-nano text-ink">{f.oos_range}</Td>
                      <Td align="right" className="num">
                        {fmtPct(f.is_return_pct)}
                      </Td>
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
                        {f.oos_win_rate_pct == null ? "—" : fmtRate(f.oos_win_rate_pct)} · {f.oos_trades} 笔
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            ) : null}
          </Card>
        ) : null}
      </>
    );
  }

  return (
    <>
      {batchState.state === "idle" ? (
        <Card>
          <EmptyBlock
            title="多标的批量扫描与风险分散配仓"
            description="横向比较同一策略在多个股票/加密标的上的风险收益比、极端亏损幅度与总盈亏比，并自动测算风险均衡与低波动配仓方案。"
            action={
              <Button
                variant="primary"
                size="sm"
                onClick={runBatch}
                icon={<Scale className="h-3.5 w-3.5" aria-hidden />}
              >
                开始扫描并计算配仓
              </Button>
            }
          />
        </Card>
      ) : null}
      {batchState.state === "loading" ? (
        <Card>
          <LoadingBlock label="正在批量回测多标的并测算风险均衡配仓比例…" rows={6} />
        </Card>
      ) : null}
      {batchState.state === "error" ? (
        <Card>
          <ErrorBlock title="批量扫描失败" message={batchState.error} onRetry={runBatch} />
        </Card>
      ) : null}
      {batchState.state === "ready" ? (
        <div className="space-y-3">
          <Card>
            <CardHeader
              title={`多标的策略表现排行榜（成功 ${batchState.data.succeeded_count}/${batchState.data.count}）`}
              description="按风险收益比与累计收益降序排列，支持将表现突出的标的直接部署到自动影子盘跟踪。"
            />
            <TableWrap>
              <thead>
                <tr>
                  <Th>标的</Th>
                  <Th align="right">累计收益</Th>
                  <Th align="right">最大回撤</Th>
                  <Th align="right">夏普比</Th>
                  <Th align="right">单日风险估算</Th>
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
                            (row.total_return_pct || 0) >= 0 ? "text-up" : "text-down",
                          )}
                        >
                          {fmtPct(row.total_return_pct)}
                        </Td>
                        <Td align="right" className="num text-down">
                          {row.max_drawdown_pct == null ? "—" : fmtPct(-row.max_drawdown_pct)}
                        </Td>
                        <Td align="right" className="num">
                          {row.sharpe_ratio == null ? "—" : fmtNumber(row.sharpe_ratio, 2)}
                        </Td>
                        <Td align="right" className="num text-nano">
                          {row.var_95_1d_pct == null ? "—" : `-${row.var_95_1d_pct}%`} /{" "}
                          {row.cvar_95_1d_pct == null ? "—" : `-${row.cvar_95_1d_pct}%`}
                        </Td>
                        <Td align="right" className="num text-nano">
                          {row.win_rate_pct == null ? "—" : fmtRate(row.win_rate_pct)} /{" "}
                          {row.profit_factor == null ? "—" : fmtNumber(row.profit_factor, 2)}
                        </Td>
                        <Td align="right" className="num">
                          {row.trade_count}
                        </Td>
                        <Td align="right">
                          <button
                            type="button"
                            onClick={() => deployToShadow(row.symbol)}
                            disabled={
                              deployingShadow ||
                              !backtestPermitsSandbox ||
                              result.state !== "ready" ||
                              result.data.request.symbol !== row.symbol
                            }
                            title={
                              backtestPermitsSandbox &&
                              result.state === "ready" &&
                              result.data.request.symbol === row.symbol
                                ? "当前标的已有允许进入探索沙盒的回测裁决"
                                : "批量扫描不含本次研究裁决；请先对同一标的运行单股回测"
                            }
                            className="pressable text-micro font-medium text-accent hover:underline disabled:cursor-not-allowed disabled:text-muted"
                          >
                            {backtestPermitsSandbox &&
                            result.state === "ready" &&
                            result.data.request.symbol === row.symbol
                              ? "部署影子盘 →"
                              : "需单股裁决"}
                          </button>
                        </Td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          </Card>

          {batchState.data.portfolio_allocation ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5">
                    <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                    组合仓位优化方案（均衡分散 · 低波动 · 防大跌）
                    <InfoTip text="结合历史收益率相关性自动计算多种组合配仓方案：均衡风控（各标的承担同等波动风险）、按相关性分层分散（避免扎堆同涨同跌）、低波动防守以及防极端大跌配仓。" />
                  </span>
                }
                description={batchState.data.portfolio_allocation.note}
                aside={
                  <div className="flex flex-wrap items-center gap-1.5 text-nano">
                    <Badge tone="accent">
                      对齐交易日 {batchState.data.portfolio_allocation.aligned_observations} 天
                    </Badge>
                    <Badge tone="neutral">
                      稳健平滑系数 {batchState.data.portfolio_allocation.ledoit_wolf_shrinkage}
                    </Badge>
                  </div>
                }
              />
              <div className="grid gap-3 p-3 md:grid-cols-2">
                {[
                  {
                    title: "等风险配仓（让每只标的承担相近波动）",
                    data: batchState.data.portfolio_allocation.risk_parity,
                  },
                  ...(batchState.data.portfolio_allocation.hrp
                    ? [
                        {
                          title: "分层分散配仓（按相关性拆解拥挤板块）",
                          data: batchState.data.portfolio_allocation.hrp,
                        },
                      ]
                    : []),
                  {
                    title: "低波动稳健配仓（追求净值平稳）",
                    data: batchState.data.portfolio_allocation.min_variance,
                  },
                  ...(batchState.data.portfolio_allocation.min_cvar
                    ? [
                        {
                          title: "防大跌控回撤配仓（压缩极端单日亏损）",
                          data: batchState.data.portfolio_allocation.min_cvar,
                        },
                      ]
                    : []),
                ].map((box) => (
                  <div key={box.title} className="rounded-control border border-line bg-panelAlt p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-label font-semibold text-ink">{box.title}</span>
                      <span className="num text-nano text-muted">
                        年化波动 {fmtRate(box.data.annualized_volatility_pct, 2)}
                        {box.data.cvar_95_1d_pct != null
                          ? ` · 极端单日估损 -${box.data.cvar_95_1d_pct.toFixed(2)}%`
                          : ""}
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
                                资金权重 <strong>{wPct.toFixed(1)}%</strong> · 风险贡献 {rcPct.toFixed(1)}%
                              </span>
                            </div>
                            <MotionBar
                              percent={Math.max(2, wPct)}
                              trackClassName="mt-1 h-1.5 bg-line"
                              barClassName="bg-gradient-to-r from-[#26C9BF] to-[#2486EC]"
                            />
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
  );
}
