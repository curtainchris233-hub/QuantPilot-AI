"use client";

import {
  AnimatedNumber,
  InfoTip,
  MotionPanel,
} from "@/components/motion";
import {
  inferCurrencyFromSymbol,
  labelOrderSide,
  labelOrderStatus,
} from "@/lib/format";

import { useMemo, useState } from "react";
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
import { ArrowUpRight } from "lucide-react";
import type { Portfolio, TradeJournalResponse } from "@/lib/api";
import {
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  SegmentedTabs,
  fmtMoney,
  fmtNumber,
  fmtPct,
  formatDateTime,
} from "@/components/ui";

type PerfTab = "nav" | "holdings" | "orders";
type RangeKey = "5" | "10" | "ALL";

export function PortfolioPerformanceCard({
  portfolioState,
  journal,
  onRetry,
}: {
  portfolioState:
    | { state: "loading" }
    | { state: "ready"; data: Portfolio }
    | { state: "error"; error: string };
  journal: TradeJournalResponse | null;
  onRetry: () => void;
}) {
  const [tab, setTab] = useState<PerfTab>("nav");
  const [range, setRange] = useState<RangeKey>("ALL");

  const startingCash =
    portfolioState.state === "ready" && portfolioState.data.starting_cash
      ? portfolioState.data.starting_cash
      : 100000;

  const navSeries = useMemo(() => {
    if (!journal?.pnl_curve || journal.pnl_curve.length === 0) return [];
    const basePoints = [
      {
        label: "初始",
        date: "初始资金",
        nav: startingCash,
        unitNav: 1.0,
        pnl: 0,
        symbol: "基准",
      },
      ...journal.pnl_curve.map((pt, idx) => {
        const nav = Math.round((startingCash + pt.cumulative_pnl) * 100) / 100;
        const unitNav = startingCash > 0 ? Math.round((nav / startingCash) * 10000) / 10000 : 1.0;
        const ts = pt.timestamp ? formatDateTime(pt.timestamp).slice(0, 5) : `#${idx + 1}`;
        return {
          label: ts,
          date: pt.timestamp ? formatDateTime(pt.timestamp) : `第 ${idx + 1} 笔`,
          nav,
          unitNav,
          pnl: pt.cumulative_pnl,
          symbol: pt.symbol,
        };
      }),
    ];
    if (range === "5") return basePoints.slice(-6);
    if (range === "10") return basePoints.slice(-11);
    return basePoints;
  }, [journal, range, startingCash]);

  const maxDrawdownPct = useMemo(() => {
    if (navSeries.length < 2) return null;
    let peak = navSeries[0].nav;
    let worst = 0;
    for (const pt of navSeries) {
      if (pt.nav > peak) peak = pt.nav;
      if (peak > 0) {
        const dd = ((pt.nav - peak) / peak) * 100;
        if (dd < worst) worst = dd;
      }
    }
    return Math.round(worst * 100) / 100;
  }, [navSeries]);

  const latestPoint = navSeries.length > 0 ? navSeries[navSeries.length - 1] : null;

  return (
    <Card className="flex h-full flex-col overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span>组合表现</span>
            <Pill tone="accent" title="基于本地 LocalPaper 台账与 FIFO 闭环成交，非实盘资金">
              模拟盘 · USD
            </Pill>
          </span>
        }
        aside={
          <SegmentedTabs
            ariaLabel="组合表现视图"
            value={tab}
            onChange={setTab}
            size="xs"
            items={[
              { id: "nav", label: "组合净值" },
              { id: "holdings", label: "持仓分布" },
              { id: "orders", label: "交易记录" },
            ]}
          />
        }
      />

      {portfolioState.state === "loading" ? (
        <LoadingBlock label="正在读取模拟组合台账与净值…" rows={5} />
      ) : portfolioState.state === "error" ? (
        <ErrorBlock title="模拟账户读取失败" message={portfolioState.error} onRetry={onRetry} />
      ) : !portfolioState.data.account_available ? (
        <EmptyBlock
          title="模拟账户尚未初始化"
          description="请检查后端数据库连接或前往自动交易中心初始化 LocalPaper 模拟账户。"
          action={
            <Link
              href="/trading?tab=accounts"
              className="text-label font-medium text-accentStrong hover:underline"
            >
              打开账户管理 →
            </Link>
          }
        />
      ) : (
        <div className="flex flex-1 flex-col px-4 pb-4">
          {/* Headline NAV + 3 Compact KPIs */}
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-3">
            <div>
              <div className="text-[28px] font-bold leading-tight tracking-tight text-ink sm:text-[31px]">
                <AnimatedNumber
                  value={portfolioState.data.total_nav}
                  format={(n) => fmtMoney(n, 2, "USD")}
                  duration={480}
                />
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-label">
                <DeltaText value={portfolioState.data.realized_return_pct} />
                <span className="text-muted">累计收益</span>
                <span className="text-mutedSoft">·</span>
                <span className="num text-micro text-muted">
                  现金 {fmtMoney(portfolioState.data.cash, 0, "USD")}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div className="glass-subcard px-2.5 py-1.5 text-right">
                <div className="text-body font-semibold text-positive">
                  <AnimatedNumber
                    value={journal?.summary?.win_rate_pct}
                    format={(n) => `${n.toFixed(1)}%`}
                    duration={420}
                  />
                </div>
                <div className="text-[10.5px] text-muted">实测胜率</div>
              </div>
              <div className="glass-subcard px-2.5 py-1.5 text-right">
                <div
                  className={clsx(
                    "text-body font-semibold",
                    maxDrawdownPct !== null && maxDrawdownPct < 0 ? "text-negative" : "text-ink",
                  )}
                >
                  <AnimatedNumber
                    value={maxDrawdownPct}
                    format={(n) => `${n.toFixed(2)}%`}
                    duration={420}
                  />
                </div>
                <div className="text-[10.5px] text-muted">已实现回撤</div>
              </div>
              <div className="glass-subcard px-2.5 py-1.5 text-right">
                <div className="text-body font-semibold text-ink">
                  <AnimatedNumber
                    value={journal?.summary?.profit_factor}
                    format={(n) => fmtNumber(n, 2)}
                    duration={420}
                  />
                </div>
                <div className="inline-flex items-center justify-end gap-0.5 text-[10.5px] text-muted">
                  <span>总盈亏比</span>
                  <InfoTip text="盈利总额除以亏损总额（Profit Factor），大于 1.5 通常代表策略具备正期望优势。" />
                </div>
              </div>
            </div>
          </div>

          {/* Tab 1: Real NAV / Realized Equity Curve */}
          {tab === "nav" ? (
            <MotionPanel panelKey="nav" className="mt-3 flex flex-1 flex-col justify-between">
              {navSeries.length >= 2 ? (
                <>
                  <div className="relative h-[220px] w-full">
                    {latestPoint ? (
                      <div className="pointer-events-none absolute right-2 top-1 z-10 rounded-[10px] bg-gradient-to-r from-[#45B9F5] to-[#2474E9] px-2.5 py-1 text-right text-white shadow-cta">
                        <div className="num text-micro font-bold leading-tight">
                          {latestPoint.unitNav.toFixed(4)}
                        </div>
                        <div className="num text-[10px] opacity-90">
                          ({fmtPct((latestPoint.unitNav - 1) * 100)})
                        </div>
                      </div>
                    ) : null}
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={navSeries} margin={{ top: 18, right: 8, left: -12, bottom: 2 }}>
                        <defs>
                          <linearGradient id="glacier-nav-fill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#3DA8F5" stopOpacity={0.32} />
                            <stop offset="85%" stopColor="#2486EC" stopOpacity={0.04} />
                            <stop offset="100%" stopColor="#2486EC" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid
                          strokeDasharray="3 4"
                          vertical={false}
                          stroke="rgba(98, 132, 169, 0.18)"
                        />
                        <XAxis
                          dataKey="label"
                          tick={{ fill: "#536C8A", fontSize: 11 }}
                          axisLine={false}
                          tickLine={false}
                        />
                        <YAxis
                          domain={["auto", "auto"]}
                          tickFormatter={(v: number) => v.toFixed(2)}
                          tick={{ fill: "#536C8A", fontSize: 11 }}
                          axisLine={false}
                          tickLine={false}
                          width={52}
                        />
                        <Tooltip
                          content={({ active, payload }) => {
                            if (!active || !payload?.length) return null;
                            const d = payload[0].payload as (typeof navSeries)[number];
                            return (
                              <div className="glass-card-dense rounded-[12px] px-3 py-2 text-micro shadow-raised">
                                <div className="font-semibold text-ink">
                                  {d.date} · {d.symbol}
                                </div>
                                <div className="num mt-0.5 text-inkSoft">
                                  单位净值：<strong className="text-accentStrong">{d.unitNav.toFixed(4)}</strong>
                                </div>
                                <div className="num text-inkSoft">
                                  权益估计：{fmtMoney(d.nav, 2, "USD")}
                                </div>
                                <div className="num text-muted">
                                  已实现累计：{d.pnl >= 0 ? "+" : ""}
                                  {fmtMoney(d.pnl, 2, "USD")}
                                </div>
                              </div>
                            );
                          }}
                        />
                        <Area
                          type="monotone"
                          dataKey="unitNav"
                          stroke="#2486EC"
                          strokeWidth={2.4}
                          fill="url(#glacier-nav-fill)"
                          connectNulls={false}
                          isAnimationActive={false}
                          activeDot={{ r: 4.5, fill: "#2486EC", stroke: "#FFFFFF", strokeWidth: 2 }}
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>

                  {/* Range selector (hidden when <= 6 closed points so useless duplicate controls don't appear) */}
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 pt-1">
                    {(journal?.pnl_curve?.length || 0) > 6 ? (
                      <SegmentedTabs
                        ariaLabel="闭环交易区间"
                        size="xs"
                        value={range}
                        onChange={setRange}
                        items={[
                          { id: "5", label: "近5笔" },
                          { id: "10", label: "近10笔" },
                          { id: "ALL", label: "全部闭环" },
                        ]}
                      />
                    ) : (
                      <span className="text-nano text-muted">基于先买先卖闭环实测轨迹</span>
                    )}
                    <Link
                      href="/trading?tab=journal"
                      className="group inline-flex items-center gap-1 text-micro font-medium text-accentStrong hover:underline"
                    >
                      闭环复盘详情
                      <ArrowUpRight className="qp-icon-nudge-ur h-3.5 w-3.5" aria-hidden />
                    </Link>
                  </div>
                </>
              ) : (
                <div className="my-auto py-8">
                  <EmptyBlock
                    title="暂无多笔已平仓净值轨迹"
                    description="当前仅展示真实账户现金与持仓估值，绝不合成虚构历史净值曲线。完成多笔模拟或自动交易闭环后将自动绘制。"
                    action={
                      <Link
                        href="/trading?tab=journal"
                        className="text-label font-medium text-accentStrong hover:underline"
                      >
                        前往自动交易复盘 →
                      </Link>
                    }
                  />
                </div>
              )}
            </MotionPanel>
          ) : null}

          {/* Tab 2: Real Holdings Breakdown */}
          {tab === "holdings" ? (
            <MotionPanel panelKey="holdings" className="mt-3 flex-1 overflow-x-auto">
              {portfolioState.data.holdings.length === 0 ? (
                <EmptyBlock
                  title="当前无模拟持仓"
                  description="可通过信号中心或缠论趋势工作台生成交易计划并人工确认后模拟买入。"
                />
              ) : (
                <table className="w-full border-collapse text-label">
                  <thead>
                    <tr className="border-b border-line text-nano text-muted">
                      <th className="py-1.5 text-left font-semibold">标的</th>
                      <th className="py-1.5 text-right font-semibold">股数</th>
                      <th className="py-1.5 text-right font-semibold">现价</th>
                      <th className="py-1.5 text-right font-semibold">市值</th>
                      <th className="py-1.5 text-right font-semibold">盈亏</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line/70">
                    {portfolioState.data.holdings.map((h) => {
                      const hCcy = inferCurrencyFromSymbol(h.symbol);
                      return (
                        <tr key={h.symbol} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                          <td className="py-2 font-semibold">
                            <Link
                              href={`/stock/${encodeURIComponent(h.symbol)}`}
                              className="num text-ink hover:text-accentStrong"
                            >
                              {h.symbol}
                            </Link>
                          </td>
                          <td className="num py-2 text-right text-inkSoft">{fmtNumber(h.shares, 0)}</td>
                          <td className="num py-2 text-right text-inkSoft">
                            {fmtMoney(h.current_price, 2, hCcy)}
                          </td>
                          <td className="num py-2 text-right font-medium text-ink">
                            {fmtMoney(h.market_value, 0, hCcy)}
                          </td>
                          <td className="py-2 text-right">
                            <DeltaText value={h.pnl_percent} />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </MotionPanel>
          ) : null}

          {/* Tab 3: Recent Orders (unified fallback between execution journal & paper recent_orders) */}
          {tab === "orders" ? (
            <MotionPanel panelKey="orders" className="mt-3 flex-1 overflow-x-auto">
              {(() => {
                const execRows =
                  journal?.recent_executions && journal.recent_executions.length > 0
                    ? journal.recent_executions.slice(0, 7).map((ex) => ({
                        id: String(ex.order_id),
                        symbol: ex.symbol,
                        side: ex.side,
                        quantity: ex.quantity,
                        price: ex.filled_avg_price ?? ex.reference_price,
                        currency: inferCurrencyFromSymbol(ex.symbol, ex.currency),
                        status: ex.status,
                      }))
                    : portfolioState.data.recent_orders.slice(0, 7).map((o) => ({
                        id: String(o.order_id),
                        symbol: o.symbol,
                        side: o.side,
                        quantity: o.shares,
                        price: o.filled_price,
                        currency: inferCurrencyFromSymbol(o.symbol),
                        status: o.status || "FILLED",
                      }));
                if (execRows.length === 0) {
                  return (
                    <EmptyBlock
                      title="暂无成交记录"
                      description="人工确认或机器人触发模拟委托后，将实时记录于此。"
                    />
                  );
                }
                return (
                  <table className="w-full border-collapse text-label">
                    <thead>
                      <tr className="border-b border-line text-nano text-muted">
                        <th className="py-1.5 text-left font-semibold">标的</th>
                        <th className="py-1.5 text-left font-semibold">方向</th>
                        <th className="py-1.5 text-right font-semibold">数量</th>
                        <th className="py-1.5 text-right font-semibold">成交价</th>
                        <th className="py-1.5 text-right font-semibold">状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line/70">
                      {execRows.map((ex) => (
                        <tr key={ex.id} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                          <td className="py-1.5 font-semibold">
                            <Link
                              href={`/stock/${encodeURIComponent(ex.symbol)}`}
                              className="num text-ink hover:text-accentStrong"
                            >
                              {ex.symbol}
                            </Link>
                          </td>
                          <td className="py-1.5">
                            <Pill tone={ex.side.toUpperCase() === "BUY" ? "positive" : "negative"}>
                              {labelOrderSide(ex.side)}
                            </Pill>
                          </td>
                          <td className="num py-1.5 text-right text-inkSoft">{fmtNumber(ex.quantity, 2)}</td>
                          <td className="num py-1.5 text-right text-ink">
                            {fmtMoney(ex.price, 2, ex.currency)}
                          </td>
                          <td className="py-1.5 text-right text-nano text-muted">
                            {labelOrderStatus(ex.status)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                );
              })()}
            </MotionPanel>
          ) : null}
        </div>
      )}
    </Card>
  );
}
