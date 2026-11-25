"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  BookOpenCheck,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  fetchTradeJournal,
  generateTradeJournalReview,
  type BrokerAccountItem,
  type TradeJournalResponse,
  type TradeJournalReviewResponse,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

const INPUT =
  "rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function attributionTone(attr: string): PillTone {
  switch (attr) {
    case "HIT_T1":
    case "HIT_T2":
      return "positive";
    case "STOP_LOSS":
    case "KILL_SWITCH":
      return "negative";
    case "SIGNAL_EXIT":
      return "accent";
    default:
      return "neutral";
  }
}

export default function TradeJournalPanel({ accounts }: { accounts: BrokerAccountItem[] }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [journal, setJournal] = useState<TradeJournalResponse | null>(null);

  const [accountFilter, setAccountFilter] = useState<string>("");
  const [symbolFilter, setSymbolFilter] = useState<string>("");
  const [ledgerTab, setLedgerTab] = useState<"roundtrips" | "executions">("roundtrips");
  const [expandedKey, setExpandedKey] = useState<string | null>(null);

  const [generatingReview, setGeneratingReview] = useState(false);
  const [review, setReview] = useState<TradeJournalReviewResponse | null>(null);
  const [reviewErr, setReviewErr] = useState<string | null>(null);

  const loadJournal = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchTradeJournal({
        account_id: accountFilter ? Number(accountFilter) : undefined,
        symbol: symbolFilter.trim() || undefined,
        limit: 120,
      });
      setJournal(res);
    } catch (err) {
      setError((err as ApiError).message || "加载交易复盘日志失败");
    } finally {
      setLoading(false);
    }
  }, [accountFilter, symbolFilter]);

  useEffect(() => {
    loadJournal();
  }, [loadJournal]);

  const handleGenerateReview = async () => {
    setGeneratingReview(true);
    setReviewErr(null);
    try {
      const res = await generateTradeJournalReview({
        account_id: accountFilter ? Number(accountFilter) : undefined,
      });
      setReview(res);
    } catch (err) {
      setReviewErr((err as ApiError).message || "生成周期复盘报告失败");
    } finally {
      setGeneratingReview(false);
    }
  };

  if (loading && !journal) {
    return (
      <Card>
        <LoadingBlock label="正在聚合 FIFO 交易回合、滑点与归因日志…" rows={5} />
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <ErrorBlock title="加载交易复盘日志失败" message={error} onRetry={loadJournal} />
      </Card>
    );
  }

  const s = journal?.summary;
  const pnlCurve = journal?.pnl_curve ?? [];

  return (
    <div className="space-y-3">
      {/* Filter & Actions Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-white px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={accountFilter}
            onChange={(e) => setAccountFilter(e.target.value)}
            className={INPUT}
            aria-label="按账户筛选"
          >
            <option value="">全部交易账户</option>
            {accounts.map((a) => (
              <option key={a.id} value={String(a.id)}>
                {a.name} ({a.environment})
              </option>
            ))}
          </select>
          <input
            value={symbolFilter}
            onChange={(e) => setSymbolFilter(e.target.value)}
            placeholder="按代码筛选（如 NVDA / BTC-USDT）"
            className={clsx(INPUT, "w-56")}
          />
          <Button size="sm" variant="secondary" onClick={loadJournal} loading={loading}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            刷新日志
          </Button>
        </div>

        <Button size="sm" variant="primary" onClick={handleGenerateReview} loading={generatingReview}>
          <Sparkles className="h-3.5 w-3.5" aria-hidden />
          生成周期量化复盘报告
        </Button>
      </div>

      {/* KPI Row */}
      {s ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">累计已实现净盈亏</span>
              <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
            </div>
            <div
              className={clsx(
                "num mt-1 text-h2 font-semibold",
                s.total_realized_pnl > 0
                  ? "text-positive"
                  : s.total_realized_pnl < 0
                    ? "text-negative"
                    : "text-ink",
              )}
            >
              {s.total_realized_pnl >= 0 ? "+" : ""}
              {fmtNumber(s.total_realized_pnl, 2)}
            </div>
            <div className="num mt-1 text-nano text-muted">
              已平仓 {s.closed_roundtrips} 回合 · 持仓中批次 {s.open_lots_count} · 累计手续费 {fmtNumber(s.total_fees, 2)}
            </div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">实盘/模拟胜率与盈亏比</span>
              <BookOpenCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
            </div>
            <div className="num mt-1 text-h2 font-semibold text-ink">
              {s.win_rate_pct !== null ? `${s.win_rate_pct.toFixed(1)}%` : "—"}
              <span className="mx-1.5 text-body font-normal text-muted">/</span>
              {s.profit_factor !== null ? s.profit_factor.toFixed(2) : "—"}
            </div>
            <div className="num mt-1 text-nano text-muted">
              盈利 {s.winning_trades} 笔 · 亏损 {s.losing_trades} 笔 · 单笔期望{" "}
              {s.expectancy_pnl !== null ? `${s.expectancy_pnl >= 0 ? "+" : ""}${s.expectancy_pnl.toFixed(2)}` : "—"}
            </div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">平均实测成交滑点</span>
              <Badge tone="neutral">bps</Badge>
            </div>
            <div
              className={clsx(
                "num mt-1 text-h2 font-semibold",
                s.avg_slippage_bps !== null && s.avg_slippage_bps > 15
                  ? "text-negative"
                  : s.avg_slippage_bps !== null && s.avg_slippage_bps <= 0
                    ? "text-positive"
                    : "text-ink",
              )}
            >
              {s.avg_slippage_bps !== null ? `${s.avg_slippage_bps > 0 ? "+" : ""}${s.avg_slippage_bps.toFixed(1)} bps` : "—"}
            </div>
            <div className="mt-1 text-nano text-muted">正值代表不利滑点，负值代表成交价优于参考价</div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">双防线拦截统计</span>
              <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
            </div>
            <div className="num mt-1 text-h2 font-semibold text-ink">
              {s.veto_blocked_count + s.risk_rejected_count}
            </div>
            <div className="num mt-1 text-nano text-muted">
              AI 黑天鹅拦截 {s.veto_blocked_count} · 硬风控拒单 {s.risk_rejected_count}
            </div>
          </Card>
        </div>
      ) : null}

      {/* Periodic Coaching Review Card */}
      {reviewErr ? <Notice tone="danger">{reviewErr}</Notice> : null}
      {review ? (
        <Card className="border-accent/40">
          <CardHeader
            title="周期量化复盘与行为纠偏报告"
            description={`生成于 ${formatDateTime(review.generated_at)} · 严格基于真实 FIFO 成交与归因统计（确定性指标 + 可选 LLM 教练分离展示）`}
          />
          <div className="grid gap-3 p-3 lg:grid-cols-2">
            <div className="space-y-2 rounded-control bg-panelAlt p-3">
              <div className="text-micro font-semibold text-ink">确定性核心诊断（事实统计）</div>
              <ul className="list-disc space-y-1 pl-4 text-micro text-inkSoft">
                {review.findings.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </div>
            <div className="space-y-2 rounded-control bg-accentSoft/35 p-3">
              <div className="text-micro font-semibold text-accent">下阶段量化纠偏建议</div>
              <ul className="list-disc space-y-1 pl-4 text-micro text-inkSoft">
                {review.recommendations.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          </div>

          {review.ai_coach ? (
            <div className="mx-3 mb-3 rounded-control border border-accent/30 bg-white p-3">
              <div className="mb-1 flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-accent">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden />
                  AI 复盘教练深度解读（{review.ai_coach.provider} / {review.ai_coach.model}）
                </span>
                <Badge tone="accent">可选 AI 解读</Badge>
              </div>
              <p className="whitespace-pre-wrap text-micro leading-relaxed text-inkSoft">{review.ai_coach.content}</p>
            </div>
          ) : (
            <div className="mx-3 mb-3 text-nano text-muted">
              {review.llm_status === "not_configured"
                ? "未配置 LLM Key，当前展示 100% 免费确定性统计复盘（可在 /settings 配置任意 OpenAI 兼容模型解锁 AI 深度复盘教练）。"
                : review.llm_error
                  ? `AI 深度教练暂不可用（${review.llm_error}），已自动降级为确定性复盘。`
                  : null}
            </div>
          )}
        </Card>
      ) : null}

      {/* Cumulative PnL Curve + Attribution Breakdown */}
      <div className="grid gap-3 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="累计已实现盈亏曲线"
            description="按已平仓买卖回合时间顺序累加，剔除手续费后的真实净盈亏轨迹。"
          />
          {pnlCurve.length < 2 ? (
            <EmptyBlock
              title="需至少 2 笔已平仓买卖回合才绘制净盈亏曲线"
              description="当前已平仓回合不足 2 笔；随着机器人或人工完成买卖闭环，曲线将自动绘制。"
            />
          ) : (
            <div className="h-56 w-full px-3 pb-3">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={pnlCurve} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="journalPnlFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3DA8F5" stopOpacity={0.30} />
                      <stop offset="95%" stopColor="#2486EC" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(98,132,169,0.18)" />
                  <XAxis
                    dataKey="symbol"
                    tick={{ fontSize: 11, fill: "#536C8A" }}
                    tickLine={false}
                  />
                  <YAxis tick={{ fontSize: 11, fill: "#536C8A" }} tickLine={false} width={58} />
                  <Tooltip
                    formatter={(val) => [Number(val).toFixed(2), "累计净盈亏"]}
                    labelFormatter={(lbl, payload) => {
                      const pt = payload?.[0]?.payload as { symbol?: string; strategy_id?: string } | undefined;
                      return pt ? `${pt.symbol} (${pt.strategy_id})` : String(lbl);
                    }}
                    contentStyle={{
                      fontSize: 12,
                      borderRadius: 12,
                      borderColor: "rgba(255,255,255,0.9)",
                      background: "rgba(255,255,255,0.94)",
                      boxShadow: "0 8px 24px rgba(50,96,150,0.12)",
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="cumulative_pnl"
                    stroke="#2486EC"
                    strokeWidth={2.4}
                    fill="url(#journalPnlFill)"
                    connectNulls={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="平仓归因分布" description="统计盈利来自止盈目标还是被动止损。" />
          {!journal || journal.by_attribution.length === 0 ? (
            <EmptyBlock title="暂无平仓归因统计" description="产生平仓成交后自动汇总。" />
          ) : (
            <div className="space-y-2 p-3">
              {journal.by_attribution.map((row) => (
                <div
                  key={row.attribution}
                  className="flex items-center justify-between rounded-control border border-line bg-panelAlt/60 px-2.5 py-2"
                >
                  <div className="flex items-center gap-1.5">
                    <Pill tone={attributionTone(row.attribution)}>{row.label}</Pill>
                    <span className="num text-nano text-muted">{row.count} 笔</span>
                  </div>
                  <span
                    className={clsx(
                      "num text-label font-semibold",
                      row.total_pnl > 0 ? "text-positive" : row.total_pnl < 0 ? "text-negative" : "text-ink",
                    )}
                  >
                    {row.total_pnl >= 0 ? "+" : ""}
                    {row.total_pnl.toFixed(2)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Strategy Breakdown Table */}
      {journal && journal.by_strategy.length > 0 ? (
        <Card>
          <CardHeader
            title="分策略绩效贡献榜 & 实时 Scorecard 动态配权"
            description="基于实盘收益率序列计算 t-stat 并按样本量向 1.00x 先验收缩，输出建议资金乘数（0.25x ~ 1.25x，样本不足 5 笔维持基准）。"
          />
          <TableWrap>
            <thead>
              <tr>
                <Th>策略 ID</Th>
                <Th align="right">回合数</Th>
                <Th align="right">胜 / 负</Th>
                <Th align="right">胜率</Th>
                <Th align="right">盈亏比</Th>
                <Th align="right">平均滑点</Th>
                <Th align="right">实盘 t-stat</Th>
                <Th align="right">建议资金乘数</Th>
                <Th align="right">净盈亏</Th>
              </tr>
            </thead>
            <tbody>
              {journal.by_strategy.map((row) => {
                const mult = row.allocation_multiplier ?? 1.0;
                const multTone: PillTone =
                  mult >= 1.1 ? "positive" : mult <= 0.75 ? "negative" : "neutral";
                return (
                  <tr key={row.strategy_id} className="hover:bg-panelAlt">
                    <Td className="font-medium text-ink">{row.strategy_id}</Td>
                    <Td align="right" className="num">{row.trades}</Td>
                    <Td align="right" className="num">{row.wins} / {row.losses}</Td>
                    <Td align="right" className="num">
                      {row.win_rate_pct !== null ? `${row.win_rate_pct.toFixed(1)}%` : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {row.profit_factor !== null ? row.profit_factor.toFixed(2) : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {row.avg_slippage_bps !== null ? `${row.avg_slippage_bps > 0 ? "+" : ""}${row.avg_slippage_bps.toFixed(1)} bps` : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {row.t_stat !== null && row.t_stat !== undefined
                        ? `${row.t_stat >= 0 ? "+" : ""}${row.t_stat.toFixed(2)}`
                        : "—"}
                    </Td>
                    <Td align="right" title={row.allocation_note || ""}>
                      <Pill tone={multTone}>{mult.toFixed(2)}x</Pill>
                    </Td>
                    <Td
                      align="right"
                      className={clsx(
                        "num font-semibold",
                        row.total_pnl > 0 ? "text-positive" : row.total_pnl < 0 ? "text-negative" : "text-ink",
                      )}
                    >
                      {row.total_pnl >= 0 ? "+" : ""}
                      {row.total_pnl.toFixed(2)}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        </Card>
      ) : null}

      {/* Ledger Tables: Closed Roundtrips vs All Executions & Veto Blocks */}
      <Card>
        <CardHeader
          title="交易复盘明细台账"
          description="点击「快照」可展开入场当刻的缠论结构、三周期共振与 AI 黑天鹅 Veto 审查证据。"
          aside={
            <div className="inline-flex rounded-control border border-lineStrong bg-white p-0.5">
              <button
                type="button"
                onClick={() => setLedgerTab("roundtrips")}
                className={clsx(
                  "rounded px-2.5 py-1 text-micro font-medium transition-colors",
                  ledgerTab === "roundtrips" ? "bg-accent text-white" : "text-inkSoft hover:text-ink",
                )}
              >
                闭环回合 ({journal?.roundtrips.length ?? 0})
              </button>
              <button
                type="button"
                onClick={() => setLedgerTab("executions")}
                className={clsx(
                  "rounded px-2.5 py-1 text-micro font-medium transition-colors",
                  ledgerTab === "executions" ? "bg-accent text-white" : "text-inkSoft hover:text-ink",
                )}
              >
                全量成交与拦截 ({journal?.recent_executions.length ?? 0})
              </button>
            </div>
          }
        />

        {ledgerTab === "roundtrips" ? (
          !journal || journal.roundtrips.length === 0 ? (
            <EmptyBlock
              title="暂无已平仓交易回合"
              description="完成一笔买入并卖出平仓后，系统将自动配对计算实测滑点、持仓时长与归因。"
            />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>标的 / 策略</Th>
                  <Th align="right">数量</Th>
                  <Th align="right">入场 → 离场价</Th>
                  <Th align="right">净盈亏 / 收益率</Th>
                  <Th align="right">平均滑点</Th>
                  <Th>平仓归因</Th>
                  <Th align="right">快照</Th>
                </tr>
              </thead>
              <tbody>
                {journal.roundtrips.map((rt) => {
                  const rowKey = `rt-${rt.entry_order_id}-${rt.exit_order_id}`;
                  const open = expandedKey === rowKey;
                  return (
                    <Fragment key={rowKey}>
                      <tr className="hover:bg-panelAlt">
                        <Td>
                          <Link
                            href={`/trend?symbol=${encodeURIComponent(rt.symbol)}`}
                            className="num font-semibold text-accent hover:underline"
                          >
                            {rt.symbol}
                          </Link>
                          <div className="text-nano text-muted">
                            {rt.strategy_id} · {rt.account_name}
                          </div>
                        </Td>
                        <Td align="right" className="num">{fmtNumber(rt.quantity, 4)}</Td>
                        <Td align="right" className="num text-micro">
                          {fmtMoney(rt.entry_price, 2, rt.currency)} → {fmtMoney(rt.exit_price, 2, rt.currency)}
                          <div className="text-nano text-muted">持仓 {rt.hold_hours.toFixed(1)}h</div>
                        </Td>
                        <Td align="right">
                          <div
                            className={clsx(
                              "num font-semibold",
                              rt.realized_pnl >= 0 ? "text-positive" : "text-negative",
                            )}
                          >
                            {rt.realized_pnl >= 0 ? "+" : ""}
                            {fmtMoney(rt.realized_pnl, 2, rt.currency)}
                          </div>
                          <DeltaText value={rt.pnl_pct} />
                        </Td>
                        <Td align="right" className="num text-micro">
                          {rt.avg_slippage_bps !== null ? `${rt.avg_slippage_bps > 0 ? "+" : ""}${rt.avg_slippage_bps.toFixed(1)} bps` : "—"}
                        </Td>
                        <Td>
                          <Pill tone={attributionTone(rt.attribution)}>{rt.attribution_label}</Pill>
                        </Td>
                        <Td align="right">
                          <button
                            type="button"
                            onClick={() => setExpandedKey(open ? null : rowKey)}
                            className="inline-flex items-center gap-0.5 text-micro font-medium text-accent hover:underline"
                          >
                            快照
                            {open ? <ChevronUp className="h-3.5 w-3.5" aria-hidden /> : <ChevronDown className="h-3.5 w-3.5" aria-hidden />}
                          </button>
                        </Td>
                      </tr>
                      {open ? (
                        <tr>
                          <td colSpan={7} className="border-b border-line bg-panelAlt px-3 py-2.5 text-nano">
                            <div className="grid gap-2 md:grid-cols-2">
                              <div>
                                <div className="font-semibold text-ink">入场当刻结构快照</div>
                                {rt.entry_snapshot ? (
                                  <pre className="mt-1 overflow-x-auto rounded border border-line bg-white p-2 text-nano text-inkSoft">
                                    {JSON.stringify(rt.entry_snapshot, null, 2)}
                                  </pre>
                                ) : (
                                  <div className="mt-1 text-muted">无结构快照记录（人工直接下单）。</div>
                                )}
                              </div>
                              <div>
                                <div className="font-semibold text-ink">AI 黑天鹅 Veto 审计</div>
                                {rt.veto ? (
                                  <div className="mt-1 rounded border border-line bg-white p-2 text-inkSoft">
                                    <div>
                                      决策：<span className="font-semibold">{rt.veto.decision}</span>（风险分 {rt.veto.risk_score}）
                                    </div>
                                    <div className="mt-0.5">{rt.veto.reason}</div>
                                  </div>
                                ) : (
                                  <div className="mt-1 text-muted">该笔未经过 AI Veto 过滤。</div>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </TableWrap>
          )
        ) : !journal || journal.recent_executions.length === 0 ? (
          <EmptyBlock title="暂无成交或风控拦截记录" description="机器人与人工委托审计记录将汇集于此。" />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <Th>时间</Th>
                <Th>标的 / 方向</Th>
                <Th>来源 / 策略</Th>
                <Th align="right">参考价 / 成交价</Th>
                <Th align="right">滑点 (bps)</Th>
                <Th>状态 / 拦截说明</Th>
              </tr>
            </thead>
            <tbody>
              {journal.recent_executions.map((ex) => (
                <tr key={ex.order_id} className="hover:bg-panelAlt">
                  <Td className="num text-nano">{formatDateTime(ex.created_at)}</Td>
                  <Td>
                    <span className="num font-semibold text-ink">{ex.symbol}</span>
                    <Badge tone={ex.side === "BUY" ? "positive" : "negative"} className="ml-1.5">
                      {ex.side}
                    </Badge>
                  </Td>
                  <Td className="text-nano text-inkSoft">
                    {ex.source} · {ex.strategy_id}
                  </Td>
                  <Td align="right" className="num text-micro">
                    {fmtMoney(ex.reference_price, 2, ex.currency)}
                    {ex.filled_avg_price !== null ? ` / ${fmtMoney(ex.filled_avg_price, 2, ex.currency)}` : ""}
                  </Td>
                  <Td align="right" className="num text-micro">
                    {ex.slippage_bps !== null ? `${ex.slippage_bps > 0 ? "+" : ""}${ex.slippage_bps.toFixed(1)}` : "—"}
                  </Td>
                  <Td>
                    <Pill
                      tone={
                        ex.status === "FILLED"
                          ? "positive"
                          : ex.status === "VETO_BLOCKED" || ex.status === "RISK_REJECTED"
                            ? "negative"
                            : "neutral"
                      }
                    >
                      {ex.status}
                    </Pill>
                    {ex.reject_reason ? (
                      <div className="mt-0.5 max-w-[260px] truncate text-nano text-negative" title={ex.reject_reason}>
                        {ex.reject_reason}
                      </div>
                    ) : null}
                  </Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>
    </div>
  );
}
