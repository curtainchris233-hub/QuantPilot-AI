"use client";

/**
 * 06 模拟交易 — 底部两张卡：模拟持仓 / 模拟成交 / 策略排行 / 组合风险 + 最近模拟成交。
 * 持仓、成交、排行、风险全部来自真实影子账本与竞技场接口；缺失显示「不可用」。
 */

import { useMemo, useState } from "react";
import clsx from "clsx";
import { ArrowUpRight, ChevronRight, Info, ShieldCheck } from "lucide-react";
import { EmptyBlock, Pill, TableWrap, Td, Th } from "@/components/ui";
import type { EngineShadowArenaResponse } from "@/lib/api";
import {
  money,
  pct,
  priceNative,
  qty,
  signedMoney,
  strategyInstanceLabel,
  type FleetAggregate,
  type HoldingRow,
} from "./paperTradingHelpers";

export type PaperTab = "holdings" | "trades" | "rank" | "risk";

const TABS: { id: PaperTab; label: string }[] = [
  { id: "holdings", label: "模拟持仓" },
  { id: "trades", label: "模拟成交" },
  { id: "rank", label: "策略排行" },
  { id: "risk", label: "组合风险" },
];

const DEFAULT_HOLDING_ROWS = 6;

export function HoldingsAndTabsCard({
  aggregate,
  arena,
  loading,
  activeTab,
  onTabChange,
  onOpenManagement,
}: {
  aggregate: FleetAggregate | null;
  arena: EngineShadowArenaResponse | null;
  loading: boolean;
  activeTab: PaperTab;
  onTabChange: (tab: PaperTab) => void;
  onOpenManagement: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const holdings = aggregate?.holdings ?? [];
  const trades = aggregate?.trades ?? [];
  const currency = aggregate?.displayCurrency ?? "CNY";
  const visibleHoldings = expanded ? holdings : holdings.slice(0, DEFAULT_HOLDING_ROWS);

  return (
    <section
      data-design-region="模拟持仓"
      aria-label="模拟持仓与成交"
      className="glass-card flex min-w-0 flex-col px-3.5 pb-3 pt-1"
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-3" role="tablist" aria-label="模拟交易明细">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => onTabChange(tab.id)}
              className={clsx(
                "pressable relative shrink-0 border-b-2 pb-1.5 pt-1.5 text-lead transition-colors duration-fast",
                activeTab === tab.id
                  ? "border-accent font-semibold text-ink"
                  : "border-transparent font-medium text-inkSoft hover:text-ink",
              )}
            >
              {tab.label}
            </button>
          ))}
          <Pill tone="accent" className="mb-1.5 hidden sm:inline-flex">
            虚拟资金
          </Pill>
        </div>
        <div className="hidden min-w-0 items-center gap-1 text-nano text-muted xl:flex">
          <Info className="h-3 w-3 shrink-0" aria-hidden />
          <span className="truncate">
            以下为影子策略虚拟账本数据，仅用于模拟验证，不代表真实账户持仓与收益。
          </span>
        </div>
      </div>

      <div className="min-w-0 pt-1">
        {activeTab === "holdings" ? (
          <HoldingsPanel
            holdings={visibleHoldings}
            totalCount={holdings.length}
            currency={currency}
            loading={loading}
            expanded={expanded}
            onToggleExpand={() => setExpanded((prev) => !prev)}
          />
        ) : null}
        {activeTab === "trades" ? (
          <TradesPanel trades={trades} currency={currency} totalFilled={aggregate?.totalFilledTrades ?? null} loading={loading} />
        ) : null}
        {activeTab === "rank" ? <RankPanel arena={arena} loading={loading} /> : null}
        {activeTab === "risk" ? (
          <PortfolioRiskPanel aggregate={aggregate} loading={loading} onOpenManagement={onOpenManagement} />
        ) : null}
      </div>
    </section>
  );
}

/* ------------------------------ 模拟持仓 ------------------------------ */

function HoldingsPanel({
  holdings,
  totalCount,
  currency,
  loading,
  expanded,
  onToggleExpand,
}: {
  holdings: HoldingRow[];
  totalCount: number;
  currency: "CNY" | "USD";
  loading: boolean;
  expanded: boolean;
  onToggleExpand: () => void;
}) {
  if (holdings.length === 0) {
    return (
      <EmptyBlock
        title={loading ? "正在汇总影子账本持仓…" : "暂无模拟持仓"}
        description={
          loading
            ? "逐套账本持仓读取完成后自动合并；不使用演示持仓。"
            : "当前模拟账本没有持仓（可能全部为现金或尚未成交），不显示虚构持仓。"
        }
      />
    );
  }
  return (
    <div className="min-w-0">
      <TableWrap minWidth="min-w-[860px]" tableClassName="[&_th]:!px-2 [&_th]:!py-1.5 [&_td]:!px-2 [&_td]:!py-[4px]">
        <thead>
          <tr>
            <Th>市场</Th>
            <Th>代码</Th>
            <Th align="right">持仓数量</Th>
            <Th align="right">平均成本</Th>
            <Th align="right">最新价</Th>
            <Th align="right">市值（{currency}）</Th>
            <Th align="right">盈亏（{currency}）</Th>
            <Th align="right">盈亏比例</Th>
            <Th align="right">权重</Th>
            <Th>所属策略</Th>
          </tr>
        </thead>
        <tbody>
          {holdings.map((row) => (
            <tr key={row.key}>
              <Td>
                <span className="whitespace-nowrap text-[12px] text-inkSoft">{row.marketLabel}</span>
              </Td>
              <Td>
                <span className="num whitespace-nowrap text-[12px] font-semibold text-ink">{row.symbol}</span>
              </Td>
              <Td align="right">
                <span className="num whitespace-nowrap text-[12px]">{qty(row.quantity)}</span>
              </Td>
              <Td align="right">
                <span className="num whitespace-nowrap text-[12px]">{priceNative(row.avgEntryPrice, row.currency, 2)}</span>
              </Td>
              <Td align="right">
                <span className="num whitespace-nowrap text-[12px]">{priceNative(row.lastPrice, row.currency, 2)}</span>
              </Td>
              <Td align="right">
                <span className="num whitespace-nowrap text-[12px] font-medium text-ink">{money(row.marketValueDisplay, currency)}</span>
              </Td>
              <Td align="right">
                <span
                  className={clsx(
                    "num whitespace-nowrap text-[12px] font-semibold",
                    row.unrealizedPnlDisplay > 0
                      ? "text-up"
                      : row.unrealizedPnlDisplay < 0
                        ? "text-down"
                        : "text-inkSoft",
                  )}
                >
                  {signedMoney(row.unrealizedPnlDisplay, currency)}
                </span>
              </Td>
              <Td align="right">
                <span
                  className={clsx(
                    "num whitespace-nowrap text-[12px] font-medium",
                    row.unrealizedPct === null
                      ? "text-muted"
                      : row.unrealizedPct > 0
                        ? "text-up"
                        : row.unrealizedPct < 0
                          ? "text-down"
                          : "text-inkSoft",
                  )}
                >
                  {pct(row.unrealizedPct)}
                </span>
              </Td>
              <Td align="right">
                <span className="num whitespace-nowrap text-[12px] text-inkSoft">{row.weightPct.toFixed(2)}%</span>
              </Td>
              <Td>
                <span className="block max-w-[160px] truncate text-[12px] leading-[16px] text-inkSoft" title={row.strategyName}>
                  {row.strategyName}
                </span>
              </Td>
            </tr>
          ))}
        </tbody>
      </TableWrap>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5 text-nano text-muted">
        <span>
          共 {totalCount} 项持仓 · 市值/盈亏按后端真实汇率折算为 {currency}，价格保留原币口径
        </span>
        {totalCount > DEFAULT_HOLDING_ROWS ? (
          <button
            type="button"
            onClick={onToggleExpand}
            className="pressable font-semibold text-accentStrong hover:underline"
          >
            {expanded ? "收起" : `展开全部 ${totalCount} 项`}
          </button>
        ) : null}
      </div>
    </div>
  );
}

/* ------------------------------ 模拟成交 ------------------------------ */

function tradeSideMeta(side: string): { label: string; className: string } {
  if (side === "BUY") return { label: "买入", className: "bg-accentSoft text-accentStrong" };
  if (side === "SELL") return { label: "卖出", className: "bg-[#E7F0FA] text-inkSoft dark:bg-[#172C48]" };
  return { label: side, className: "bg-panelAlt text-muted" };
}

function TradesPanel({
  trades,
  currency,
  totalFilled,
  loading,
}: {
  trades: FleetAggregate["trades"];
  currency: "CNY" | "USD";
  totalFilled: number | null;
  loading: boolean;
}) {
  if (trades.length === 0) {
    return (
      <EmptyBlock
        title={loading ? "正在读取模拟成交流水…" : "暂无模拟成交"}
        description={
          loading
            ? "影子账本成交记录加载完成后自动展示。"
            : "后端未返回可用的模拟成交记录，不显示虚构成交。"
        }
      />
    );
  }
  return (
    <div className="min-w-0">
      <TableWrap minWidth="min-w-[700px]" tableClassName="[&_th]:!px-2 [&_th]:!py-1.5 [&_td]:!px-2 [&_td]:!py-[4px]">
        <thead>
          <tr>
            <Th>成交日</Th>
            <Th>代码</Th>
            <Th align="center">方向</Th>
            <Th align="right">成交数量</Th>
            <Th align="right">成交均价（原币）</Th>
            <Th align="right">成交额（{currency}，折算）</Th>
            <Th>所属策略</Th>
          </tr>
        </thead>
        <tbody>
          {trades.slice(0, 20).map((row) => {
            const side = tradeSideMeta(row.side);
            return (
              <tr key={row.id}>
                <Td>
                  <span className="num text-nano text-muted">{row.timeLabel}</span>
                </Td>
                <Td>
                  <span className="num text-micro font-semibold text-ink">{row.symbol}</span>
                </Td>
                <Td align="center">
                  <span className={clsx("inline-block rounded-pill px-1.5 py-0.5 text-nano font-medium", side.className)}>
                    {side.label}
                  </span>
                </Td>
                <Td align="right">
                  <span className="num text-micro">{qty(row.quantity)}</span>
                </Td>
                <Td align="right">
                  <span className="num text-micro">{priceNative(row.priceNative, row.currency, 2)}</span>
                </Td>
                <Td align="right">
                  <span className="num text-micro font-medium text-ink">{money(row.notionalDisplay, currency)}</span>
                </Td>
                <Td>
                  <span className="block max-w-[210px] truncate text-nano text-inkSoft" title={row.strategyName}>
                    {row.strategyName}
                  </span>
                </Td>
              </tr>
            );
          })}
        </tbody>
      </TableWrap>
      <div className="mt-1.5 text-nano text-muted">
        当前展示后端最近 {Math.min(trades.length, 20)} 笔模拟成交
        {totalFilled !== null ? ` · 累计成交 ${totalFilled} 笔` : ""} · 模拟撮合按次日开盘价 + 真实佣金滑点
      </div>
    </div>
  );
}

/* ------------------------------ 策略排行 ------------------------------ */

const TIER_TONE: Record<string, "positive" | "accent" | "caution" | "negative" | "neutral"> = {
  CHAMPION_CANDIDATE: "positive",
  PROVING_GROUND: "accent",
  WATCH_WARNING: "caution",
  ELIMINATION_CANDIDATE: "negative",
};

function RankPanel({ arena, loading }: { arena: EngineShadowArenaResponse | null; loading: boolean }) {
  const rows = useMemo(() => {
    const unique = Array.from(
      new Map((arena?.leaderboard ?? []).map((row) => [row.id, row])).values(),
    );
    return unique.sort(
      (a, b) => (a.rank ?? Number.MAX_SAFE_INTEGER) - (b.rank ?? Number.MAX_SAFE_INTEGER),
    );
  }, [arena]);
  if (rows.length === 0) {
    return (
      <EmptyBlock
        title={loading ? "正在读取策略竞技场排名…" : "策略排行不可用"}
        description={
          loading ? "竞技场接口返回后自动展示真实评分与分层。" : "后端未返回竞技场榜单，不显示虚构排名。"
        }
      />
    );
  }
  return (
    <div className="min-w-0">
      <TableWrap minWidth="min-w-[820px]">
        <thead>
          <tr>
            <Th align="center">排名</Th>
            <Th>策略名称</Th>
            <Th align="right">综合评分</Th>
            <Th align="right">模拟收益</Th>
            <Th align="right">最大回撤</Th>
            <Th align="right">回撤预算占用</Th>
            <Th align="center">分层</Th>
            <Th align="right">持仓数</Th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <Td align="center">
                <span className="num text-micro font-semibold text-ink">#{row.rank}</span>
              </Td>
              <Td>
                <span className="block max-w-[300px] truncate text-micro font-medium text-ink" title={row.name_zh}>
                  {row.name_zh}
                </span>
                <span
                  className="num block truncate text-nano text-muted"
                  title={`${strategyInstanceLabel(row)} · 版本标签 ${row.version_tag}`}
                  data-strategy-instance={strategyInstanceLabel(row)}
                >
                  {strategyInstanceLabel(row)}
                </span>
              </Td>
              <Td align="right">
                <span className="num text-micro font-semibold text-accentStrong">
                  {row.fitness_score != null ? row.fitness_score.toFixed(1) : "待样本"}
                </span>
              </Td>
              <Td align="right">
                <span
                  className={clsx(
                    "num text-micro font-medium",
                    row.total_return_pct > 0 ? "text-up" : row.total_return_pct < 0 ? "text-down" : "text-inkSoft",
                  )}
                >
                  {pct(row.total_return_pct)}
                </span>
              </Td>
              <Td align="right">
                <span className="num text-micro text-down">{pct(-Math.abs(row.max_drawdown_pct), 2, false)}</span>
              </Td>
              <Td align="right">
                <span className="num text-micro text-inkSoft">
                  {typeof row.drawdown_budget_used_pct === "number" ? `${row.drawdown_budget_used_pct.toFixed(1)}%` : "不可用"}
                </span>
              </Td>
              <Td align="center">
                <Pill tone={TIER_TONE[row.arena_tier] ?? "neutral"}>{row.arena_tier_label_zh || "未分层"}</Pill>
              </Td>
              <Td align="right">
                <span className="num text-micro text-inkSoft">{row.open_positions_count ?? "不可用"}</span>
              </Td>
            </tr>
          ))}
        </tbody>
      </TableWrap>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5 text-nano text-muted">
        <span>
          共 {arena?.total_strategies ?? rows.length} 套策略 · 展示 {rows.length} 个唯一实例 · 评分与分层来自后端竞技场
          {arena ? ` · 领跑 ${arena.champions_count} · 偏弱预警 ${arena.watch_count}` : ""}
        </span>
        <span>胜率字段样本不足时不展示百分比</span>
      </div>
    </div>
  );
}

/* ------------------------------ 组合风险 ------------------------------ */

function PortfolioRiskPanel({
  aggregate,
  loading,
  onOpenManagement,
}: {
  aggregate: FleetAggregate | null;
  loading: boolean;
  onOpenManagement: () => void;
}) {
  const currency = aggregate?.displayCurrency ?? "CNY";
  const allocation = aggregate?.allocation ?? [];
  const topHoldings = aggregate?.topHoldings ?? [];
  const maxWeight = allocation.reduce((max, item) => Math.max(max, item.pct), 0);

  if (!aggregate) {
    return (
      <EmptyBlock
        title={loading ? "正在计算组合风险…" : "组合风险不可用"}
        description="组合净值与持仓不可用，无法给出风险读数；不显示虚构风险值。"
      />
    );
  }

  const stats: { label: string; value: string; hint: string }[] = [
    {
      label: "组合最大回撤",
      value: aggregate.maxDrawdownPct === null ? "历史不足" : pct(aggregate.maxDrawdownPct, 2, false),
      hint: aggregate.riskContract.maxDrawdownInitialCapitalIncluded
        ? "合并模拟净值，以各账本初始资金为初始峰"
        : "合并模拟净值；缺少完整初始资金时以首日净值为峰",
    },
    {
      label: "单策略最深回撤",
      value:
        aggregate.worstStrategyDrawdownPct === null
          ? "历史不足"
          : pct(-Math.abs(aggregate.worstStrategyDrawdownPct), 2, false),
      hint: "后端逐策略字段最大值",
    },
    {
      label: "年化波动率",
      value:
        aggregate.annualizedVolPct === null
          ? "历史不足"
          : `${aggregate.annualizedVolPct.toFixed(2)}%`,
      hint: `${aggregate.riskContract.returnSamples} 个日收益样本 × √252`,
    },
    {
      label: "VaR（95%，1日）",
      value: aggregate.var95Pct === null ? "历史不足" : pct(aggregate.var95Pct, 2, false),
      hint:
        aggregate.riskContract.tailRiskStatus === "INSUFFICIENT_SAMPLE"
          ? `${aggregate.riskContract.returnSamples}/${aggregate.riskContract.tailRiskMinimumSamples} 个收益样本，暂不下结论`
          : "历史 5% 分位（单日，正数亏损方向）",
    },
    {
      label: "前 3 大持仓集中度",
      value: aggregate.top3ConcentrationPct === null ? "不可用" : `${aggregate.top3ConcentrationPct.toFixed(2)}%`,
      hint: "占总资产比例",
    },
    {
      label: "守护预警 / 风控拦截",
      value: `${aggregate.guardianAlerts} 套 / ${aggregate.rejectedOrders} 笔`,
      hint: "来自后端部署与信号统计",
    },
  ];

  return (
    <div className="min-w-0 space-y-2.5 pt-1">
      <div className="grid min-w-0 gap-2.5 lg:grid-cols-2">
        <div className="min-w-0 rounded-subcard border border-line bg-panelAlt/60 p-2.5">
          <div className="mb-1.5 text-micro font-semibold text-ink">市场暴露（按持仓市值）</div>
          {allocation.length === 0 ? (
            <div className="text-nano text-muted">持仓市值为空，无法给出市场暴露。</div>
          ) : (
            <ul className="space-y-1.5">
              {allocation.map((item) => (
                <li key={item.key}>
                  <div className="flex items-center justify-between text-nano">
                    <span className="inline-flex items-center gap-1.5 text-inkSoft">
                      <span
                        className="inline-block h-2 w-2 rounded-full"
                        style={{ backgroundColor: item.color }}
                        aria-hidden
                      />
                      {item.label}
                    </span>
                    <span className="num text-inkSoft">
                      {item.pct.toFixed(1)}% · {money(item.valueDisplay, currency)}
                    </span>
                  </div>
                  <div className="mt-0.5 h-1.5 w-full overflow-hidden rounded-full bg-line/40">
                    <span
                      className="block h-full rounded-full"
                      style={{
                        width: `${maxWeight > 0 ? Math.max(1, (item.pct / maxWeight) * 100) : 0}%`,
                        backgroundColor: item.color,
                      }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="min-w-0 rounded-subcard border border-line bg-panelAlt/60 p-2.5">
          <div className="mb-1.5 text-micro font-semibold text-ink">风险读数</div>
          <ul className="grid grid-cols-2 gap-x-3 gap-y-1">
            {stats.map((item) => (
              <li key={item.label} className="min-w-0" title={item.hint}>
                <div className="truncate text-nano text-muted">{item.label}</div>
                <div className="num truncate text-micro font-semibold text-ink">{item.value}</div>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="grid min-w-0 gap-2.5 lg:grid-cols-2">
        <div className="min-w-0 rounded-subcard border border-line bg-panelAlt/60 p-2.5">
          <div className="mb-1.5 text-micro font-semibold text-ink">前 5 大持仓</div>
          {topHoldings.length === 0 ? (
            <div className="text-nano text-muted">没有可统计的持仓。</div>
          ) : (
            <ul className="space-y-1">
              {topHoldings.map((row) => (
                <li key={row.key} className="flex items-center justify-between gap-2 text-nano">
                  <span className="min-w-0 truncate text-inkSoft">
                    <span className="num font-semibold text-ink">{row.symbol}</span>
                    <span className="ml-1 text-muted">{row.marketLabel}</span>
                  </span>
                  <span className="num shrink-0 text-inkSoft">
                    {row.weightPct.toFixed(2)}% · {money(row.marketValueDisplay, currency)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="min-w-0 rounded-subcard border border-line bg-panelAlt/60 p-2.5">
          <div className="mb-1.5 text-micro font-semibold text-ink">账本与隔离</div>
          <ul className="space-y-1 text-nano text-muted">
            <li>
              虚拟账本 <span className="num text-inkSoft">{aggregate.totalCount}</span> 套 · 已有逐日净值{" "}
              <span className="num text-inkSoft">{aggregate.ledgerCount}</span> 套 · 净值水位{" "}
              <span className="num text-inkSoft">{aggregate.watermarkDate || "不可用"}</span>
            </li>
            <li>
              真实资金通道：<span className="font-medium text-positive">默认关闭</span>，本页不提供实盘开启入口；变更入口在「账户与风控管理 → 风控与授权」。
            </li>
            <li className="line-clamp-2" title={aggregate.disclosures[0] || ""}>
              {aggregate.disclosures[0] || "模拟账本与真实券商账户严格隔离，虚拟资金不触碰真钱。"}
            </li>
          </ul>
          <button
            type="button"
            onClick={onOpenManagement}
            className="pressable mt-1.5 inline-flex items-center gap-1 rounded-control border border-line px-2 py-1 text-nano font-medium text-inkSoft hover:border-accent/45 hover:text-accentStrong"
          >
            打开完整组合压测（管理区）
            <ArrowUpRight className="h-3 w-3" aria-hidden />
          </button>
        </div>
      </div>

      <div className="flex items-start gap-1 text-nano leading-relaxed text-muted">
        <ShieldCheck className="mt-[2px] h-3 w-3 shrink-0 text-positive" aria-hidden />
        <span>
          口径：净值/持仓/成交来自影子策略虚拟账本；市场配置按持仓市值，现金单列；未成交或停牌标的不会虚构市值。
        </span>
      </div>
    </div>
  );
}

/* ---------------------------- 最近模拟成交 ---------------------------- */

export function RecentTradesCard({
  aggregate,
  loading,
  onOpenAll,
}: {
  aggregate: FleetAggregate | null;
  loading: boolean;
  onOpenAll: () => void;
}) {
  const currency = aggregate?.displayCurrency ?? "CNY";
  const trades = (aggregate?.trades ?? []).slice(0, 6);

  return (
    <section
      aria-label="最近模拟成交"
      data-design-region="模拟成交"
      className="glass-card flex min-w-0 flex-col self-start p-3.5"
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <h2 className="flex min-w-0 items-center gap-1.5 text-lead font-semibold tracking-tight text-ink">
          最近模拟成交
          <Pill tone="neutral">虚拟撮合</Pill>
        </h2>
        <button
          type="button"
          onClick={onOpenAll}
          className="pressable inline-flex shrink-0 items-center gap-0.5 text-nano font-semibold text-accentStrong hover:underline"
        >
          全部成交
          <ChevronRight className="h-3 w-3" aria-hidden />
        </button>
      </div>

      {trades.length > 0 ? (
        <div className="mt-1 min-w-0">
          <div className="grid grid-cols-[52px_minmax(0,1fr)_48px_minmax(0,0.9fr)_minmax(0,1fr)] items-center gap-x-2 border-b border-line pb-1 text-[12px] text-muted">
            <span className="whitespace-nowrap">成交日</span>
            <span className="whitespace-nowrap">代码</span>
            <span className="whitespace-nowrap text-center">方向</span>
            <span className="whitespace-nowrap text-right">数量</span>
            <span className="whitespace-nowrap text-right">均价</span>
          </div>
          <ul>
            {trades.map((row) => {
              const side = tradeSideMeta(row.side);
              return (
                <li
                  key={row.id}
                  className="grid grid-cols-[52px_minmax(0,1fr)_48px_minmax(0,0.9fr)_minmax(0,1fr)] items-center gap-x-2 border-b border-line/60 py-[6px] last:border-0"
                >
                  <span className="num whitespace-nowrap text-[12px] text-muted">{row.timeLabel}</span>
                  <span className="num truncate text-[12px] font-semibold text-ink" title={row.strategyName}>
                    {row.symbol}
                  </span>
                  <span className="text-center">
                    <span className={clsx("inline-block rounded-pill px-1.5 py-0.5 text-[11px] font-medium", side.className)}>
                      {side.label}
                    </span>
                  </span>
                  <span className="num truncate text-right text-[12px] text-inkSoft">{qty(row.quantity)}</span>
                  <span className="num truncate text-right text-[12px] text-inkSoft">
                    {priceNative(row.priceNative, row.currency, 2)}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
        <div className="mt-2 flex flex-1 items-center justify-center rounded-subcard border border-line bg-panelAlt px-3 py-6 text-center text-nano leading-relaxed text-muted">
          {loading ? "正在读取最近模拟成交…" : "暂无模拟成交记录；不显示虚构成交。"}
        </div>
      )}

      <div className="mt-auto pt-1.5 text-nano leading-relaxed text-muted">
        成交额合计展示为 {currency} 折算口径；实际撮合按原币结算。模拟成交不承诺真实市场同价。
      </div>
    </section>
  );
}
