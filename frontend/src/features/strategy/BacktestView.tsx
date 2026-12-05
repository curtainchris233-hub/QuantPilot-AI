"use client";

import { useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import clsx from "clsx";
import { Grid3X3, Lock, Rocket, ShieldCheck } from "lucide-react";
import type { BacktestResult } from "@/lib/api";
import { fmtRate, inferCurrencyFromSymbol } from "@/lib/format";
import { DynamicBacktestEquityChart as BacktestEquityChart } from "@/components/charts/dynamicCharts";
import { InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  Metric,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";
import {
  factorAvailabilityLabel,
  factorAvailabilityTone,
  factorAvailabilityWindow,
  summarizeFactorAvailability,
} from "./factorAvailability";

const DENSE_TABLE = "[&_th]:py-1";
const METRIC_GRID =
  "grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel";

export function BacktestView({
  result,
  canAccessPrivate,
  onDeployShadow,
  onOpenRobustness,
  onOpenGovernance,
  deployingShadow,
  canSendToSandbox,
}: {
  result: BacktestResult;
  canAccessPrivate: boolean;
  canSendToSandbox: boolean;
  onDeployShadow: () => void;
  onOpenRobustness?: () => void;
  onOpenGovernance?: () => void;
  deployingShadow: boolean;
}) {
  const { metrics, benchmark, request, research_verdict: rv } = result;
  const ccy = inferCurrencyFromSymbol(request.symbol);
  const selfBuyHoldIntentional = benchmark.source === "SELF_BUY_AND_HOLD";
  const degraded = benchmark.source === "BUY_AND_HOLD_SELF";
  const noBenchmark = benchmark.source === "NONE" || !benchmark.available;
  const dd = metrics.drawdown_detail;
  const availability = summarizeFactorAvailability(result.factor_availability);

  const tradesScrollRef = useRef<HTMLDivElement | null>(null);
  const tradesVirtualizer = useVirtualizer({
    count: result.trades.length,
    getScrollElement: () => tradesScrollRef.current,
    estimateSize: () => 40,
    overscan: 8,
  });
  const virtualTrades = tradesVirtualizer.getVirtualItems();
  const tradePadTop = virtualTrades.length > 0 ? virtualTrades[0].start : 0;
  const tradePadBottom =
    virtualTrades.length > 0
      ? Math.max(0, tradesVirtualizer.getTotalSize() - virtualTrades[virtualTrades.length - 1].end)
      : 0;

  const rvNoticeTone =
    rv?.tone === "positive"
      ? "success"
      : rv?.tone === "danger"
        ? "danger"
        : rv?.tone === "warning"
          ? "warn"
          : "info";

  return (
    <>
      {/* P1-01 / T10: First-Screen 4-State Research Verdict Banner */}
      {rv ? (
        <Notice
          tone={rvNoticeTone}
          title={`首屏研究裁决：${rv.label_zh}（单次回测非实盘准入许可）`}
        >
          <div className="space-y-2 text-micro">
            <p className="text-inkSoft">{rv.summary_zh}</p>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-ink">下一步建议：{rv.next_step_zh}</span>
              <div className="flex flex-wrap items-center gap-1.5">
                {onOpenGovernance ? (
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={onOpenGovernance}
                    icon={<ShieldCheck className="h-3.5 w-3.5" aria-hidden />}
                  >
                    前往六阶/12阶正式验真
                  </Button>
                ) : null}
                {canSendToSandbox ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={onDeployShadow}
                    loading={deployingShadow}
                    icon={
                      !canAccessPrivate ? (
                        <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                      ) : (
                        <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
                      )
                    }
                  >
                    {canAccessPrivate ? "送入研究探索沙盒（不计入准入）" : "登录送入探索沙盒"}
                  </Button>
                ) : null}
              </div>
            </div>
          </div>
        </Notice>
      ) : null}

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
              {result.result_id ? (
                <span title={result.result_id}>
                  <Badge tone="neutral">
                    结果 <span className="num">{result.result_id.slice(0, 13)}</span>
                  </Badge>
                </span>
              ) : null}
              <Badge tone={result.data_as_of ? "neutral" : "caution"}>
                数据截至 <span className="num">{result.data_as_of || "未提供"}</span>
              </Badge>
              <Pill tone="neutral">历史回测 · 非预测</Pill>
              {onOpenRobustness ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={onOpenRobustness}
                  icon={<Grid3X3 className="h-3.5 w-3.5 text-accent" aria-hidden />}
                >
                  参数高原 & 蒙特卡洛压测
                </Button>
              ) : null}
              {canSendToSandbox ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={onDeployShadow}
                  loading={deployingShadow}
                  icon={
                    !canAccessPrivate ? (
                      <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                    ) : (
                      <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
                    )
                  }
                >
                  {canAccessPrivate ? "送入研究探索沙盒" : "登录送入探索沙盒"}
                </Button>
              ) : null}
            </div>
          }
        />

        <div className={METRIC_GRID}>
          <Metric
            label="累计收益"
            value={fmtPct(metrics.total_return_pct)}
            sub={`期末净值 ${fmtMoney(metrics.final_equity, 2, ccy)}`}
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
            value={metrics.max_drawdown_pct == null ? "不可用" : fmtPct(-metrics.max_drawdown_pct)}
            sub={
              dd
                ? dd.recovered
                  ? `已于 ${dd.recovered_date || "当期"} 修复`
                  : `谷底 ${dd.trough_date || "—"} · 尚未修复`
                : `年化波动 ${fmtRate(metrics.annualized_volatility_pct, 2)}`
            }
          />
          <Metric
            label={
              <span className="inline-flex items-center gap-1">
                <span>1日 95% VaR / CVaR</span>
                <InfoTip text="VaR 表示 95% 置信水平下单日可能出现的最大跌幅；CVaR（期望亏空）是跌破 VaR 后的极端尾部平均亏损。" />
              </span>
            }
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
            label={
              <span className="inline-flex items-center gap-1">
                <span>夏普 / Sortino</span>
                <InfoTip text="夏普衡量每单位总波动换取的超额收益（>1 较优）；Sortino 仅惩罚下行波动；Calmar = 年化收益 / 最大回撤。" />
              </span>
            }
            value={`${metrics.sharpe_ratio == null ? "—" : fmtNumber(metrics.sharpe_ratio, 2)} / ${
              metrics.sortino_ratio == null ? "—" : fmtNumber(metrics.sortino_ratio, 2)
            }`}
            sub={`Calmar ${metrics.calmar_ratio == null ? "—" : fmtNumber(metrics.calmar_ratio, 2)}`}
          />
          <Metric
            label="胜率"
            value={metrics.win_rate_pct == null ? "—" : fmtRate(metrics.win_rate_pct)}
            sub={
              <span className="num">
                {metrics.winning_trades} 胜 / {metrics.losing_trades} 负
              </span>
            }
          />
          <Metric
            label={
              <span className="inline-flex items-center gap-1">
                <span>总盈亏比</span>
                <InfoTip text="总盈亏比（Profit Factor）= 总盈利金额 ÷ 总亏损金额，>1.5 通常具备正向优势；下方「单笔均盈/均亏」为平均每笔盈利与亏损之比。" />
              </span>
            }
            value={metrics.profit_factor == null ? "—" : fmtNumber(metrics.profit_factor, 2)}
            sub={
              metrics.payoff_ratio == null
                ? undefined
                : `单笔均盈/均亏 ${fmtNumber(metrics.payoff_ratio, 2)}`
            }
          />
          <Metric
            label="单笔数学期望"
            value={
              metrics.expectancy_r == null
                ? metrics.expectancy_amount == null
                  ? "—"
                  : fmtMoney(metrics.expectancy_amount, 2, ccy)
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
                ? `单笔均盈亏 ${fmtMoney(metrics.expectancy_amount, 2, ccy)}`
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
            value={fmtMoney(metrics.total_fees_paid, 2, ccy)}
            sub={`占初始资金 ${fmtPct(-metrics.cost_drag_pct)}`}
          />
          <Row
            label="概率夏普比 (PSR)"
            value={
              metrics.probabilistic_sharpe_pct == null
                ? "—"
                : `${metrics.probabilistic_sharpe_pct.toFixed(1)}%`
            }
            sub={
              metrics.return_t_stat != null
                ? `t-stat ${metrics.return_t_stat >= 0 ? "+" : ""}${metrics.return_t_stat.toFixed(2)}（≥1.96 显著）`
                : undefined
            }
          />
          <Row
            label="Omega / Tail 比率"
            value={`${metrics.omega_ratio == null ? "—" : fmtNumber(metrics.omega_ratio, 2)} / ${
              metrics.tail_ratio == null ? "—" : fmtNumber(metrics.tail_ratio, 2)
            }`}
          />
          <Row
            label="Beta / 信息比率 (IR)"
            value={`${metrics.beta == null ? "—" : fmtNumber(metrics.beta, 2)} / ${
              metrics.information_ratio == null ? "—" : fmtNumber(metrics.information_ratio, 2)
            }`}
            sub={
              metrics.alpha_annualized_pct != null
                ? `年化 Alpha ${fmtPct(metrics.alpha_annualized_pct)}`
                : "需真实指数基准"
            }
          />
        </dl>

        <div className="border-t border-line px-3 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="text-micro font-medium text-ink">因子可得性</span>
            <span className="text-nano text-muted">
              {availability.total > 0
                ? `${availability.used}/${availability.total} 个输入已实际参与；不可得 ${availability.unavailable} 个；样本不足 ${availability.insufficient} 个`
                : "后端未返回因子可得性，不能据此确认任何因子已验证"}
            </span>
          </div>
          {result.factor_availability?.length ? (
            <div className="mt-1.5 grid gap-1.5 sm:grid-cols-2">
              {result.factor_availability.map((item) => (
                <div
                  key={item.factor_id}
                  className="rounded-md border border-line bg-surface/40 px-2 py-1.5 text-micro"
                  title={item.reason_zh}
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Pill tone={factorAvailabilityTone(item)}>{factorAvailabilityLabel(item)}</Pill>
                    <span className="font-medium text-ink">{item.name_zh}</span>
                    <span className="font-mono text-nano text-muted">{item.factor_id}</span>
                  </div>
                  <div className="mt-1 text-nano text-muted">
                    {factorAvailabilityWindow(item)}
                    {item.coverage_pct != null ? ` · 覆盖 ${item.coverage_pct}%` : ""}
                  </div>
                  {!item.available ? (
                    <div className="mt-1 text-nano text-caution">{item.reason_zh}</div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </Card>

      <Card>
        <CardHeader
          title="基准对比与 Alpha / Beta 剥离"
          description={
            <span className="text-micro text-muted">
              {benchmark.source === "INDEX_BARS"
                ? `基准为 ${benchmark.label} 的真实日线，由 QuantStats 剥离指数 Beta 与主动信息比率（IR）。`
                : selfBuyHoldIntentional
                  ? `该标的自身即为核心宽基或加密基准锚（${benchmark.label}），直接对比策略择时净值与买入持有本标的的长期表现。`
                  : degraded
                    ? "未取到指数基准行情，当前只展示标的自购持有曲线，不能据此判断跑赢大盘。"
                    : "本次没有可用的基准数据，因此不比较基准收益与 Alpha。"}
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill
                tone={
                  benchmark.source === "INDEX_BARS" || selfBuyHoldIntentional
                    ? "positive"
                    : degraded
                      ? "caution"
                      : "negative"
                }
              >
                {benchmark.source === "INDEX_BARS"
                  ? "真实指数"
                  : selfBuyHoldIntentional
                    ? "买入持有自身"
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
            sub={
              metrics.information_ratio != null
                ? `信息比率 IR ${metrics.information_ratio.toFixed(2)}`
                : undefined
            }
          />
          <Metric
            label="指数 Beta / 对齐"
            value={
              metrics.beta != null
                ? `β ${metrics.beta.toFixed(2)}`
                : benchmark.total_dates > 0
                  ? `${benchmark.aligned_dates}/${benchmark.total_dates}`
                  : "—"
            }
            sub={benchmark.total_dates > 0 ? `对齐 ${benchmark.aligned_dates}/${benchmark.total_dates} 日` : undefined}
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

      {/* QuantStats Year x Month Return Heatmap Matrix */}
      {metrics.monthly_returns_matrix && metrics.monthly_returns_matrix.length > 0 ? (
        <Card>
          <CardHeader
            title="月度收益热力矩阵（Year × Month）"
            description="基于真实策略逐日净值复利聚合，直观检验收益来自持续分布还是单月偶发幸存。"
          />
          <TableWrap>
            <thead>
              <tr>
                <Th>年份</Th>
                {Array.from({ length: 12 }, (_, idx) => (
                  <Th key={idx + 1} align="right">
                    {idx + 1}月
                  </Th>
                ))}
                <Th align="right">全年累计</Th>
              </tr>
            </thead>
            <tbody>
              {metrics.monthly_returns_matrix.map((yrRow) => (
                <tr key={yrRow.year}>
                  <Td className="num font-semibold text-ink">{yrRow.year}</Td>
                  {Array.from({ length: 12 }, (_, idx) => {
                    const mVal = yrRow.months[String(idx + 1)] ?? null;
                    return (
                      <Td
                        key={idx + 1}
                        align="right"
                        className={clsx(
                          "num text-nano",
                          mVal === null
                            ? "text-mutedSoft"
                            : mVal > 3
                              ? "bg-positiveSoft/75 font-semibold text-positive"
                              : mVal > 0
                                ? "bg-positiveSoft/35 text-positive"
                                : mVal < -3
                                  ? "bg-negativeSoft/75 font-semibold text-negative"
                                  : mVal < 0
                                    ? "bg-negativeSoft/35 text-negative"
                                    : "text-inkSoft",
                        )}
                      >
                        {mVal === null ? "—" : `${mVal >= 0 ? "+" : ""}${mVal.toFixed(1)}%`}
                      </Td>
                    );
                  })}
                  <Td
                    align="right"
                    className={clsx(
                      "num font-bold",
                      yrRow.ytd_pct >= 0 ? "text-positive" : "text-negative",
                    )}
                  >
                    {fmtPct(yrRow.ytd_pct)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        </Card>
      ) : null}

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
          <div
            ref={tradesScrollRef}
            className="max-h-[480px] w-full max-w-full overflow-auto"
            data-virtualized-trades={result.trades.length}
          >
            <table className="w-full min-w-[640px] border-collapse text-body">
              <thead className="sticky top-0 z-10">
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
                {virtualTrades.length > 0 ? (
                  <>
                    {tradePadTop > 0 ? (
                      <tr aria-hidden>
                        <td colSpan={8} style={{ height: `${tradePadTop}px`, padding: 0, border: 0 }} />
                      </tr>
                    ) : null}
                    {virtualTrades.map((vRow) => {
                      const t = result.trades[vRow.index];
                      if (!t) return null;
                      return (
                        <tr key={`${t.date}-${t.action}-${vRow.index}`} className="hover:bg-panelAlt">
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
                          <Td align="right" className="num text-inkSoft">{fmtMoney(t.price, 2, ccy)}</Td>
                          <Td align="right" className="num text-inkSoft">{t.shares}</Td>
                          <Td align="right" className="num text-inkSoft">{fmtMoney(t.amount ?? t.price * t.shares, 2, ccy)}</Td>
                          <Td align="right" className="num text-muted">{fmtMoney(t.commission, 2, ccy)}</Td>
                          <Td align="right" className="num text-muted">{fmtMoney(t.slippage, 2, ccy)}</Td>
                          <Td align="right" className="num">
                            {t.pnl == null ? (
                              <span className="text-muted">—</span>
                            ) : (
                              <span className={t.pnl >= 0 ? "text-up" : "text-down"}>
                                {fmtMoney(t.pnl, 2, ccy)}
                                {t.pnl_pct != null ? `（${fmtPct(t.pnl_pct)}）` : ""}
                              </span>
                            )}
                          </Td>
                        </tr>
                      );
                    })}
                    {tradePadBottom > 0 ? (
                      <tr aria-hidden>
                        <td colSpan={8} style={{ height: `${tradePadBottom}px`, padding: 0, border: 0 }} />
                      </tr>
                    ) : null}
                  </>
                ) : (
                  result.trades.slice(0, 40).map((t, i) => (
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
                      <Td align="right" className="num text-inkSoft">{fmtMoney(t.price, 2, ccy)}</Td>
                      <Td align="right" className="num text-inkSoft">{t.shares}</Td>
                      <Td align="right" className="num text-inkSoft">{fmtMoney(t.amount ?? t.price * t.shares, 2, ccy)}</Td>
                      <Td align="right" className="num text-muted">{fmtMoney(t.commission, 2, ccy)}</Td>
                      <Td align="right" className="num text-muted">{fmtMoney(t.slippage, 2, ccy)}</Td>
                      <Td align="right" className="num">
                        {t.pnl == null ? (
                          <span className="text-muted">—</span>
                        ) : (
                          <span className={t.pnl >= 0 ? "text-up" : "text-down"}>
                            {fmtMoney(t.pnl, 2, ccy)}
                            {t.pnl_pct != null ? `（${fmtPct(t.pnl_pct)}）` : ""}
                          </span>
                        )}
                      </Td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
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

