"use client";

import {
  AnimatedNumber,
  InfoTip,
  MotionPanel,
} from "@/components/motion";
import {
  convertViaUsdRates,
  inferCurrencyFromSymbol,
  labelOrderSide,
  labelOrderStatus,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";

import { useEffect, useMemo, useState } from "react";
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
import { usePreferences } from "@/lib/preferences";
import { MIN_WIN_RATE_SAMPLES } from "@/features/signals/signalTabs";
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
  fmtPrivateMoney,
  formatDateTime,
  maskMoney,
} from "@/components/ui";

type PerfTab = "nav" | "holdings" | "orders";
type RangeKey = "5" | "10" | "ALL";

const EXPOSURE_BAR_COLORS: Record<string, string> = {
  CNY: "bg-[#2486EC]",
  USD: "bg-[#26C9BF]",
  HKD: "bg-[#5B8DEF]",
  USDT: "bg-[#13834F]",
};

export function PortfolioPerformanceCard({
  portfolioState,
  journal,
  onRetry,
  baseCurrency: controlledCurrency,
  onBaseCurrencyChange,
}: {
  portfolioState:
    | { state: "loading" }
    | { state: "ready"; data: Portfolio }
    | { state: "error"; error: string };
  journal: TradeJournalResponse | null;
  onRetry: () => void;
  baseCurrency?: DisplayCurrency;
  onBaseCurrencyChange?: (ccy: DisplayCurrency) => void;
}) {
  const { isDark, privacyMasked } = usePreferences();
  const [tab, setTab] = useState<PerfTab>("nav");
  const [range, setRange] = useState<RangeKey>("ALL");
  const [internalCcy, setInternalCcy] = useState<DisplayCurrency>("CNY");

  useEffect(() => {
    if (!controlledCurrency) {
      setInternalCcy(readSavedBaseCurrency("CNY"));
    }
  }, [controlledCurrency]);

  const activeCcy: DisplayCurrency = controlledCurrency ?? internalCcy;

  const handleCurrencySwitch = (next: DisplayCurrency) => {
    saveBaseCurrency(next);
    if (!controlledCurrency) setInternalCcy(next);
    onBaseCurrencyChange?.(next);
  };

  const fxRatesPerUsd =
    portfolioState.state === "ready" ? portfolioState.data.fx_rates_per_usd : undefined;
  const fxView =
    portfolioState.state === "ready"
      ? portfolioState.data.multi_fx_views?.[activeCcy]
      : undefined;

  const activeNav =
    portfolioState.state === "ready"
      ? fxView?.total_nav ?? portfolioState.data.total_nav
      : null;
  const activeCash =
    portfolioState.state === "ready"
      ? fxView?.cash ?? portfolioState.data.cash
      : null;
  const startingCash =
    portfolioState.state === "ready"
      ? fxView?.starting_cash ??
        convertViaUsdRates(
          portfolioState.data.starting_cash ?? 100000,
          portfolioState.data.display_currency || portfolioState.data.account_base_currency || "USD",
          activeCcy,
          fxRatesPerUsd,
        ) ??
        100000
      : 722000;
  const activeReturnPct =
    portfolioState.state === "ready"
      ? fxView?.realized_return_pct ?? portfolioState.data.realized_return_pct
      : null;
  const assetAlphaPnl =
    portfolioState.state === "ready"
      ? fxView?.asset_alpha_pnl ?? portfolioState.data.asset_alpha_pnl ?? 0
      : 0;
  const fxTranslationPnl =
    portfolioState.state === "ready"
      ? fxView?.fx_translation_pnl ?? portfolioState.data.fx_translation_pnl ?? 0
      : 0;
  const currencyExposure =
    portfolioState.state === "ready"
      ? fxView?.currency_exposure ?? portfolioState.data.currency_exposure ?? []
      : [];
  const fxQuality =
    portfolioState.state === "ready" ? portfolioState.data.fx_quality : undefined;

  const navSeries = useMemo(() => {
    if (!journal?.pnl_curve || journal.pnl_curve.length === 0) return [];
    const journalCcy = journal.display_currency || journal.summary?.display_currency || "USD";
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
        const convertedPnl =
          convertViaUsdRates(pt.cumulative_pnl, journalCcy, activeCcy, fxRatesPerUsd) ??
          pt.cumulative_pnl;
        const nav = Math.round((startingCash + convertedPnl) * 100) / 100;
        const unitNav = startingCash > 0 ? Math.round((nav / startingCash) * 10000) / 10000 : 1.0;
        const ts = pt.timestamp ? formatDateTime(pt.timestamp).slice(0, 5) : `#${idx + 1}`;
        return {
          label: ts,
          date: pt.timestamp ? formatDateTime(pt.timestamp) : `第 ${idx + 1} 笔`,
          nav,
          unitNav,
          pnl: Math.round(convertedPnl * 100) / 100,
          symbol: pt.symbol,
        };
      }),
    ];
    if (range === "5") return basePoints.slice(-6);
    if (range === "10") return basePoints.slice(-11);
    return basePoints;
  }, [journal, range, startingCash, activeCcy, fxRatesPerUsd]);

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
            <Pill
              tone="accent"
              title={`基于本地 LocalPaper 台账与多币种汇率折算（当前本位币 ${activeCcy}${fxQuality === "STATIC_FALLBACK" ? " · 离线参考汇率" : ""}），非实盘资金`}
            >
              模拟盘 · {activeCcy}
            </Pill>
            <Link
              href="/trading?tab=portfolio_risk"
              className="inline-flex items-center gap-0.5 text-nano font-medium text-accentStrong hover:underline"
              title="查看跨标的相关性矩阵、极端情景冲击与 skfolio 调仓建议"
            >
              相关性压测
              <ArrowUpRight className="h-3 w-3" aria-hidden />
            </Link>
          </span>
        }
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedTabs
              ariaLabel="组合结算本位币"
              value={activeCcy}
              onChange={(v) => handleCurrencySwitch(v as DisplayCurrency)}
              size="xs"
              items={[
                { id: "CNY", label: "¥ CNY" },
                { id: "USD", label: "$ USD" },
                { id: "HKD", label: "HK$" },
              ]}
            />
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
          </div>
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
          <div className="border-b border-line pb-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <div className="text-[28px] font-bold leading-tight tracking-tight text-ink sm:text-[31px]">
                  {privacyMasked ? (
                    <span className="num">{maskMoney(activeCcy)}</span>
                  ) : (
                    <AnimatedNumber
                      value={activeNav}
                      format={(n) => fmtMoney(n, 2, activeCcy)}
                      duration={480}
                    />
                  )}
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-2 text-label">
                  <DeltaText value={activeReturnPct} />
                  <span className="text-muted">累计收益</span>
                  <span className="text-mutedSoft">·</span>
                  <span className="num text-micro text-muted">
                    现金 {fmtPrivateMoney(activeCash, 0, activeCcy, privacyMasked)}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div className="glass-subcard px-2.5 py-1.5 text-right">
                  <div className="text-body font-semibold text-positive">
                    {(journal?.summary?.closed_roundtrips ?? 0) < MIN_WIN_RATE_SAMPLES ? (
                      <span className="text-micro text-muted">样本不足</span>
                    ) : (
                      <AnimatedNumber
                        value={journal?.summary?.win_rate_pct}
                        format={(n) => `${n.toFixed(1)}%`}
                        duration={420}
                      />
                    )}
                  </div>
                  <div className="text-nano text-muted">实测胜率</div>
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
                  <div className="text-nano text-muted">已实现回撤</div>
                </div>
                <div className="glass-subcard px-2.5 py-1.5 text-right">
                  <div className="text-body font-semibold text-ink">
                    <AnimatedNumber
                      value={journal?.summary?.profit_factor}
                      format={(n) => fmtNumber(n, 2)}
                      duration={420}
                    />
                  </div>
                  <div className="inline-flex items-center justify-end gap-0.5 text-nano text-muted">
                    <span>总盈亏比</span>
                    <InfoTip text="盈利总额除以亏损总额（Profit Factor），大于 1.5 通常代表策略具备正期望优势。" />
                  </div>
                </div>
              </div>
            </div>

            {/* FX P&L Attribution Strip + Multi-Currency Exposure Bar */}
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-nano">
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill
                  tone={assetAlphaPnl > 0 ? "positive" : assetAlphaPnl < 0 ? "negative" : "neutral"}
                >
                  <span>资产 Alpha</span>
                  <span className="num font-semibold">
                    {fmtPrivateMoney(assetAlphaPnl, 2, activeCcy, privacyMasked, true)}
                  </span>
                </Pill>
                <Pill
                  tone={fxTranslationPnl > 0 ? "positive" : fxTranslationPnl < 0 ? "negative" : "neutral"}
                >
                  <span>汇率损益</span>
                  <span className="num font-semibold">
                    {fmtPrivateMoney(fxTranslationPnl, 2, activeCcy, privacyMasked, true)}
                  </span>
                </Pill>
                <InfoTip text="多币种零残差归因：总浮动盈亏 = 原币资产涨跌 Alpha（按现汇折算）+ 建仓至今汇率折算损益。历史旧仓若无建仓汇率锚点显式记为 SPOT_ASSUMED（汇兑损益=0）。" />
              </div>

              {currencyExposure.length > 0 ? (
                <div className="flex items-center gap-2">
                  <div
                    className="flex h-1.5 w-20 overflow-hidden rounded-full bg-line/70"
                    title={currencyExposure
                      .map((e) => `${e.currency} ${e.weight_pct.toFixed(1)}%`)
                      .join(" · ")}
                  >
                    {currencyExposure.map((exp) => (
                      <span
                        key={exp.currency}
                        style={{ width: `${Math.max(2, exp.weight_pct)}%` }}
                        className={EXPOSURE_BAR_COLORS[exp.currency] || "bg-accent"}
                      />
                    ))}
                  </div>
                  <span className="num text-muted">
                    {currencyExposure
                      .slice(0, 3)
                      .map((e) => `${e.currency} ${Math.round(e.weight_pct)}%`)
                      .join(" · ")}
                  </span>
                </div>
              ) : null}
            </div>
          </div>

          {/* Tab 1: Real NAV / Realized Equity Curve */}
          {tab === "nav" ? (
            <MotionPanel panelKey="nav" className="mt-3 flex flex-1 flex-col justify-between">
              {navSeries.length >= 2 ? (
                <>
                  <div className="relative h-[220px] w-full">
                    {latestPoint ? (
                      <div className="pointer-events-none absolute right-2 top-1 z-10 rounded-[10px] bg-gradient-to-r from-[#1B6FD8] to-[#1454B0] px-2.5 py-1 text-right text-white shadow-cta">
                        <div className="num text-micro font-bold leading-tight">
                          {latestPoint.unitNav.toFixed(4)}
                        </div>
                        <div className="num text-nano opacity-90">
                          ({fmtPct((latestPoint.unitNav - 1) * 100)})
                        </div>
                      </div>
                    ) : null}
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={navSeries} margin={{ top: 18, right: 8, left: -12, bottom: 2 }}>
                        <defs>
                          <linearGradient id="glacier-nav-fill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#3DA8F5" stopOpacity={isDark ? 0.38 : 0.32} />
                            <stop offset="85%" stopColor="#2486EC" stopOpacity={isDark ? 0.08 : 0.04} />
                            <stop offset="100%" stopColor="#2486EC" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid
                          strokeDasharray="3 4"
                          vertical={false}
                          stroke={isDark ? "rgba(68, 108, 152, 0.24)" : "rgba(98, 132, 169, 0.18)"}
                        />
                        <XAxis
                          dataKey="label"
                          tick={{ fill: isDark ? "#8BA7C7" : "#536C8A", fontSize: 11 }}
                          axisLine={false}
                          tickLine={false}
                        />
                        <YAxis
                          domain={["auto", "auto"]}
                          tickFormatter={(v: number) => v.toFixed(2)}
                          tick={{ fill: isDark ? "#8BA7C7" : "#536C8A", fontSize: 11 }}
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
                                  权益估计：{fmtPrivateMoney(d.nav, 2, activeCcy, privacyMasked)}
                                </div>
                                <div className="num text-muted">
                                  已实现累计：{fmtPrivateMoney(d.pnl, 2, activeCcy, privacyMasked, true)}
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
                      <th className="py-1.5 text-right font-semibold">市值 ({activeCcy})</th>
                      <th className="py-1.5 text-right font-semibold">盈亏</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line/70">
                    {portfolioState.data.holdings.map((h) => {
                      const hCcy = inferCurrencyFromSymbol(h.symbol, h.currency);
                      const mktValBase =
                        h.display_currency === activeCcy
                          ? h.market_value
                          : convertViaUsdRates(
                              h.native_market_value ?? h.market_value,
                              h.native_market_value !== undefined
                                ? hCcy
                                : h.display_currency || hCcy,
                              activeCcy,
                              fxRatesPerUsd,
                            ) ?? h.market_value;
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
                          <td className="num py-2 text-right text-inkSoft">
                            {privacyMasked ? "••••" : fmtNumber(h.shares, 0)}
                          </td>
                          <td className="num py-2 text-right text-inkSoft">
                            {fmtMoney(h.current_price, 2, hCcy)}
                          </td>
                          <td className="num py-2 text-right font-medium text-ink">
                            {fmtPrivateMoney(mktValBase, 0, activeCcy, privacyMasked)}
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
                          <td className="num py-1.5 text-right text-inkSoft">
                            {privacyMasked ? "••••" : fmtNumber(ex.quantity, 2)}
                          </td>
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
