"use client";

import Link from "next/link";
import clsx from "clsx";
import { FlaskConical, Rocket, Scale, ShieldCheck } from "lucide-react";
import type {
  BacktestRequest,
  BacktestResult,
  BatchValidateResponse,
  ShadowSessionItem,
  WalkForwardResponse,
} from "@/lib/api";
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
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";
import { METRIC_GRID, verdictTone, type LabTab, type LoadState } from "./strategyHelpers";

interface StrategyDiagnosticsTabsProps {
  tab: "single" | "walk_forward" | "batch";
  symbol: string;
  period?: string;
  costSummary?: string;
  result: LoadState<BacktestResult>;
  singleRequest?: BacktestRequest | null;
  shadowSession?: ShadowSessionItem | null;
  filledDefaults: string[];
  wfState: LoadState<WalkForwardResponse>;
  batchState: LoadState<BatchValidateResponse>;
  canAccessPrivate: boolean;
  deployingShadow: boolean;
  runSingle: () => void;
  runWalkForward: () => void;
  runBatch: () => void;
  deployToShadow: (source?: BacktestRequest | string) => void;
  onSwitchTab: (next: LabTab) => void;
}

function shadowStatusLabel(status: string): string {
  if (status === "RUNNING") return "运行中";
  if (status === "PAUSED") return "已暂停";
  if (status === "GRADUATED") return "已晋级";
  if (status === "KILLED_BY_MORTALITY") return "已淘汰";
  if (status === "ARCHIVED") return "已归档";
  return status || "状态未知";
}

export function StrategyDiagnosticsTabs({
  tab,
  symbol,
  period,
  costSummary,
  result,
  singleRequest,
  shadowSession,
  filledDefaults,
  wfState,
  batchState,
  canAccessPrivate,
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
            {shadowSession ? (
              <Notice
                tone={
                  shadowSession.status === "KILLED_BY_MORTALITY"
                    ? "danger"
                    : shadowSession.status === "PAUSED"
                      ? "warn"
                      : "success"
                }
                title={`模拟交易状态：${shadowStatusLabel(shadowSession.status)}`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                  <span>
                    「{shadowSession.name}」已持久化在云端的零资金研究沙盒中，不连接券商，也不会触发真实下单。
                  </span>
                  <Link
                    href={`/trading?tab=shadow&session=${shadowSession.id}`}
                    className="font-medium text-accent hover:underline"
                  >
                    打开该会话 →
                  </Link>
                </div>
              </Notice>
            ) : null}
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
              onDeployShadow={() => deployToShadow(singleRequest || result.data.request)}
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
    const wfFolds = wfState.state === "ready" && Array.isArray(wfState.data?.folds) ? wfState.data.folds : [];
    const wfSummary = wfState.state === "ready" ? wfState.data?.summary ?? null : null;
    const wfSymbol = wfState.state === "ready" ? wfState.data?.symbol || symbol : symbol;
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
                    样本外滚动检验结论 · <span className="num">{wfSymbol}</span>
                  </span>
                  <InfoTip text="Walk-Forward（WFO）将历史切分为连续的训练段（IS）与未知验证段（OOS），避免只挑历史最高分参数导致的过拟合。" />
                  <Pill tone={verdictTone(wfState.data?.verdict || "")}>
                    {wfState.data?.verdict_label || "待评估"}
                  </Pill>
                </span>
              }
              description={
                <span className="text-micro text-muted">
                  数据区间：
                  <span className="num text-inkSoft">
                    {wfFolds[0]?.is_range?.split("~")[0]?.trim() || period || "默认区间"}
                  </span>{" "}
                  ~{" "}
                  <span className="num text-inkSoft">
                    {wfFolds[wfFolds.length - 1]?.oos_range?.split("~")[1]?.trim() || "最新"}
                  </span>
                  {costSummary ? (
                    <>
                      {" "}
                      · 成本假设：<span className="num text-inkSoft">{costSummary}</span>
                    </>
                  ) : null}
                  {wfSummary ? (
                    <>
                      {" "}
                      · 样本外总交易 <span className="num text-inkSoft">{wfSummary.total_oos_trades}</span> 笔
                    </>
                  ) : null}
                </span>
              }
              aside={
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => deployToShadow(wfSymbol)}
                  loading={deployingShadow}
                  icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
                >
                  部署至零资金影子盘
                </Button>
              }
            />

            {wfSummary && wfSummary.total_oos_trades < 10 ? (
              <div className="border-t border-line px-3.5 py-2">
                <Notice tone="warn" title="样本量提示：统计置信度有限">
                  <span className="text-micro">
                    样本外累计成交 <strong className="num">{wfSummary.total_oos_trades}</strong> 笔（少于 10 笔），胜率与收益留存指标的统计显著性有限，建议拉长回测区间或结合多股对比验证。
                  </span>
                </Notice>
              </div>
            ) : null}

            {wfSummary ? (
              <div className={METRIC_GRID}>
                <Metric label="样本内平均收益 (IS)" value={fmtPct(wfSummary.avg_is_return_pct)} />
                <Metric
                  label="样本外平均收益 (OOS)"
                  value={fmtPct(wfSummary.avg_oos_return_pct)}
                  tone={wfSummary.avg_oos_return_pct > 0 ? "positive" : "negative"}
                  sub={`盈利折数 ${wfSummary.positive_oos_folds}/${wfSummary.folds_count}`}
                />
                <Metric
                  label="样本外均值夏普"
                  value={
                    wfSummary.avg_oos_sharpe == null
                      ? "—"
                      : fmtNumber(wfSummary.avg_oos_sharpe, 2)
                  }
                  sub={
                    wfSummary.oos_retention_ratio != null
                      ? `收益留存率 ${(wfSummary.oos_retention_ratio * 100).toFixed(0)}%`
                      : "样本外成交 " + wfSummary.total_oos_trades + " 笔"
                  }
                />
                <Metric
                  label="样本外最差回撤"
                  value={fmtPct(-wfSummary.worst_oos_drawdown_pct)}
                  tone={wfSummary.worst_oos_drawdown_pct > 20 ? "negative" : "neutral"}
                />
              </div>
            ) : null}

            {wfFolds.length > 0 ? (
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
                  {wfFolds.map((f) => (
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
                        {formatWinRateText(f.oos_win_rate_pct, f.oos_trades) ??
                          `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}{" "}
                        · {f.oos_trades} 笔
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

  const batchLeaderboard =
    batchState.state === "ready" && Array.isArray(batchState.data?.leaderboard)
      ? batchState.data.leaderboard
      : [];
  const batchAllocation =
    batchState.state === "ready" ? batchState.data?.portfolio_allocation ?? null : null;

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
              title={`多标的策略表现排行榜（成功 ${batchState.data?.succeeded_count ?? 0}/${batchState.data?.count ?? batchLeaderboard.length}）`}
              description={
                <span className="text-micro text-muted">
                  区间 <span className="num text-inkSoft">{period || "2y"}</span>
                  {costSummary ? (
                    <>
                      {" "}
                      · 成本假设 <span className="num text-inkSoft">{costSummary}</span>
                    </>
                  ) : null}
                  {" "}
                  · 按夏普比与累计收益降序排列；交易不足 10 笔的标的标注样本量提示。
                </span>
              }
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
                {batchLeaderboard.map((row) => (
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
                          {(row.trade_count ?? 0) < 10 ? (
                            <span className="text-caution" title="已平仓样本不足 10 笔，统计置信度有限">
                              样本不足
                            </span>
                          ) : (
                            <>
                              {row.win_rate_pct == null ? "—" : fmtRate(row.win_rate_pct)} /{" "}
                              {row.profit_factor == null ? "—" : fmtNumber(row.profit_factor, 2)}
                            </>
                          )}
                        </Td>
                        <Td align="right" className="num">
                          <span>{row.trade_count}</span>
                          {(row.trade_count ?? 0) < 10 ? (
                            <span className="ml-1 text-nano text-caution">(&lt;10)</span>
                          ) : null}
                        </Td>
                        <Td align="right">
                          <button
                            type="button"
                            onClick={() => deployToShadow(row.symbol)}
                            disabled={deployingShadow}
                            className="pressable text-micro font-medium text-accent hover:underline"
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

          {batchAllocation ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5">
                    <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                    组合仓位优化方案（均衡分散 · 低波动 · 防大跌）
                    <InfoTip text="结合历史收益率相关性自动计算多种组合配仓方案：均衡风控（各标的承担同等波动风险）、按相关性分层分散（避免扎堆同涨同跌）、低波动防守以及防极端大跌配仓。" />
                  </span>
                }
                description={batchAllocation.note}
                aside={
                  <div className="flex flex-wrap items-center gap-1.5 text-nano">
                    <Badge tone="accent">
                      对齐交易日 {batchAllocation.aligned_observations} 天
                    </Badge>
                    <Badge tone="neutral">
                      稳健平滑系数 {batchAllocation.ledoit_wolf_shrinkage}
                    </Badge>
                  </div>
                }
              />
              <div className="grid gap-3 p-3 md:grid-cols-2">
                {[
                  {
                    title: "等风险配仓（让每只标的承担相近波动）",
                    data: batchAllocation.risk_parity,
                  },
                  ...(batchAllocation.hrp
                    ? [
                        {
                          title: "分层分散配仓（按相关性拆解拥挤板块）",
                          data: batchAllocation.hrp,
                        },
                      ]
                    : []),
                  {
                    title: "低波动稳健配仓（追求净值平稳）",
                    data: batchAllocation.min_variance,
                  },
                  ...(batchAllocation.min_cvar
                    ? [
                        {
                          title: "防大跌控回撤配仓（压缩极端单日亏损）",
                          data: batchAllocation.min_cvar,
                        },
                      ]
                    : []),
                ]
                  .filter((box) => box.data && box.data.weights && typeof box.data.weights === "object")
                  .map((box) => (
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
                        const rcPct = box.data.risk_shares?.[sym] ?? 0;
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
