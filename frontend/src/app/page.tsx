"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  ClipboardCheck,
  FileText,
  RefreshCw,
  Wallet,
} from "lucide-react";
import {
  ApiError,
  fetchActiveSignals,
  fetchBatchQuotes,
  fetchDailyBrief,
  fetchMarketOverview,
  fetchPortfolio,
  type ActiveSignals,
  type DailyBrief,
  type Portfolio,
  type Quote,
  type SignalItem,
} from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";
import { BriefPreview } from "@/components/BriefMarkdown";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  PageHead,
  QualityBadge,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPct,
  formatDateTime,
} from "@/components/ui";

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const DEFAULT_WATCHLIST = "NVDA,AAPL,MSFT,GOOGL,META,TSLA";

export default function WorkspacePage() {
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [quotes, setQuotes] = useState<LoadState<Quote[]>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [overview, setOverview] = useState<{ regime?: string; vix?: number } | null>(null);
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadSignals = useCallback(async () => {
    setSignals({ state: "loading" });
    try {
      const data = await fetchActiveSignals();
      setSignals({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setSignals({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  const loadQuotes = useCallback(async () => {
    setQuotes({ state: "loading" });
    try {
      const data = await fetchBatchQuotes(DEFAULT_WATCHLIST);
      setQuotes({ state: "ready", data: data.filter((q) => q && q.symbol) });
    } catch (e) {
      const err = e as ApiError;
      setQuotes({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  const loadBrief = useCallback(async () => {
    setBrief({ state: "loading" });
    try {
      const data = await fetchDailyBrief(false);
      setBrief({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setBrief({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  const loadPortfolio = useCallback(async () => {
    setPortfolio({ state: "loading" });
    try {
      const data = await fetchPortfolio();
      setPortfolio({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setPortfolio({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    loadSignals();
    loadQuotes();
    loadBrief();
    loadPortfolio();
    fetchMarketOverview()
      .then((d: any) =>
        setOverview({ regime: d?.market_regime, vix: d?.vix_level })
      )
      .catch(() => setOverview(null));
  }, [loadSignals, loadQuotes, loadBrief, loadPortfolio]);

  const refreshAll = async () => {
    setRefreshing(true);
    await Promise.all([loadSignals(), loadQuotes(), loadBrief(), loadPortfolio()]);
    setRefreshing(false);
  };

  const reviewItems = useMemo(() => {
    if (signals.state !== "ready") return [];
    const l1 = signals.data.l1_risk_exits || [];
    const l2 = signals.data.l2_trade_opportunities || [];
    return [...l1, ...l2];
  }, [signals]);

  const lastUpdated =
    signals.state === "ready" ? formatDateTime(signals.data.as_of) : null;

  return (
    <div className="space-y-5">
      <PageHead
        title="今日工作台"
        subtitle="先看需要你决策的事项，再看行情与账户。"
        meta={
          signals.state === "ready" ? (
            <span className="text-label text-muted">
              规则评估 {signals.data.evaluated_count}/{signals.data.total_count} 只
              {lastUpdated ? ` · ${lastUpdated}` : ""}
              {overview?.regime ? ` · 市场状态 ${regimeLabel(overview.regime)}` : ""}
            </span>
          ) : null
        }
        action={
          <Button variant="secondary" size="sm" onClick={refreshAll} loading={refreshing}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            刷新全部
          </Button>
        }
      />

      {/* 1. 待复核事项 */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              <ClipboardCheck className="h-4 w-4 text-accent" aria-hidden />
              待复核事项
            </span>
          }
          description="L1 风险提醒需优先处理；L2 仅代表规则触发，需人工复核后才能模拟下单。"
          aside={
            signals.state === "ready" ? (
              <div className="flex gap-1.5">
                <Badge tone={signals.data.l1_risk_exits.length ? "negative" : "neutral"}>
                  L1 风险 {signals.data.l1_risk_exits.length}
                </Badge>
                <Badge tone={signals.data.l2_trade_opportunities.length ? "accent" : "neutral"}>
                  L2 待复核 {signals.data.l2_trade_opportunities.length}
                </Badge>
              </div>
            ) : null
          }
        />

        {signals.state === "loading" ? <LoadingBlock label="正在按规则评估核心股票池…" rows={3} /> : null}

        {signals.state === "error" ? (
          <ErrorBlock
            title="无法获取今日提醒"
            message={`${signals.error}${signals.code ? `（${signals.code}）` : ""}。此时不能认为「今日无风险提醒」。`}
            onRetry={loadSignals}
          />
        ) : null}

        {signals.state === "ready" ? (
          <>
            {signals.data.failed_count > 0 ? (
              <div className="px-5 pb-3">
                <Notice tone="warn" title={`${signals.data.failed_count} 只标的数据缺失，评估未完整覆盖`}>
                  {signals.data.errors.map((e) => e.symbol).join("、")} 未参与本次规则评估，因此下方结论不覆盖这些标的。
                </Notice>
              </div>
            ) : null}

            {reviewItems.length === 0 ? (
              <EmptyBlock
                title="本次检查未发现符合规则的风险提醒或待复核计划"
                description={
                  signals.data.failed_count > 0
                    ? `注意：有 ${signals.data.failed_count} 只标的数据缺失未参与评估，上述结论不代表它们无风险。`
                    : `已完整评估 ${signals.data.evaluated_count} 只标的。规则阈值可在「数据与设置」中查看。`
                }
                action={
                  <Button href="/screener" size="sm" variant="secondary">
                    去筛选股票
                  </Button>
                }
              />
            ) : (
              <ul className="divide-y divide-line border-t border-line">
                {reviewItems.map((item) => (
                  <ReviewRow
                    key={`${item.decision.level}-${item.symbol}`}
                    item={item}
                    onOpenPlan={() => setActivePlan(item)}
                  />
                ))}
              </ul>
            )}
          </>
        ) : null}
      </Card>

      <div className="grid gap-5 lg:grid-cols-5">
        {/* 2. 自选股 */}
        <Card className="lg:col-span-3">
          <CardHeader
            title="自选股"
            description="默认观察列表。价格为最近一次抓取价格，是否实时以状态标签为准。"
            aside={
              <Link href="/screener" className="text-label font-medium text-accent hover:underline">
                全部筛选
              </Link>
            }
          />
          {quotes.state === "loading" ? <LoadingBlock label="正在获取行情…" rows={4} /> : null}
          {quotes.state === "error" ? (
            <ErrorBlock title="行情加载失败" message={quotes.error} onRetry={loadQuotes} />
          ) : null}
          {quotes.state === "ready" ? (
            quotes.data.length === 0 ? (
              <EmptyBlock title="暂无可显示的行情" description="数据源未返回任何标的。" />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th align="right">最近价格</Th>
                    <Th align="right">涨跌</Th>
                    <Th align="right">PE</Th>
                    <Th align="right">数据状态</Th>
                  </tr>
                </thead>
                <tbody>
                  {quotes.data.map((q) => (
                    <tr key={q.symbol} className="hover:bg-panelAlt">
                      <Td>
                        <Link href={`/stock/${q.symbol}`} className="group inline-flex items-baseline gap-2">
                          <span className="num font-semibold text-ink group-hover:text-accent">{q.symbol}</span>
                          <span className="truncate text-label text-muted">{q.name}</span>
                        </Link>
                      </Td>
                      <Td align="right" className="num font-medium text-ink">
                        {q.price ? fmtMoney(q.price) : "—"}
                      </Td>
                      <Td align="right">
                        <DeltaText value={q.price ? q.change_percent : null} />
                      </Td>
                      <Td align="right" className="num">
                        {q.pe_ratio ? fmtNumber(q.pe_ratio, 1) : "—"}
                      </Td>
                      <Td align="right">
                        <QualityBadge quality={q.quality_status} asOf={q.updated_at} />
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )
          ) : null}
        </Card>

        {/* 4. 模拟账户 */}
        <Card className="lg:col-span-2">
          <CardHeader
            title={
              <span className="flex items-center gap-2">
                <Wallet className="h-4 w-4 text-accent" aria-hidden />
                模拟账户
              </span>
            }
            description="资金来自模拟账户台账，非估算值。"
            aside={
              <Link href="/signals" className="text-label font-medium text-accent hover:underline">
                明细
              </Link>
            }
          />
          {portfolio.state === "loading" ? <LoadingBlock label="读取账户…" rows={3} /> : null}
          {portfolio.state === "error" ? (
            <ErrorBlock title="账户读取失败" message={portfolio.error} onRetry={loadPortfolio} />
          ) : null}
          {portfolio.state === "ready" ? (
            !portfolio.data.account_available ? (
              <EmptyBlock
                title="模拟账户尚未初始化"
                description={portfolio.data.message || "后端未返回账户记录，因此不显示任何资金数字。"}
                action={
                  <Button size="sm" variant="secondary" onClick={loadPortfolio}>
                    重新读取
                  </Button>
                }
              />
            ) : (
              <>
                <div className="grid grid-cols-2 divide-x divide-line border-y border-line">
                  <Metric label="总净值" value={fmtMoney(portfolio.data.total_nav)} sub="现金 + 持仓市值" />
                  <Metric
                    label="未实现盈亏"
                    value={fmtMoney(portfolio.data.total_unrealized_pnl)}
                    tone={
                      (portfolio.data.total_unrealized_pnl ?? 0) > 0
                        ? "positive"
                        : (portfolio.data.total_unrealized_pnl ?? 0) < 0
                          ? "negative"
                          : "neutral"
                    }
                    sub={`起始资金 ${fmtMoney(portfolio.data.starting_cash)}`}
                  />
                </div>
                <dl className="space-y-1.5 px-5 py-3 text-label">
                  <div className="flex justify-between">
                    <dt className="text-muted">可用现金</dt>
                    <dd className="num font-medium text-ink">{fmtMoney(portfolio.data.cash)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-muted">持仓市值</dt>
                    <dd className="num text-ink">{fmtMoney(portfolio.data.holdings_value)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-muted">账户收益率</dt>
                    <dd>
                      <DeltaText value={portfolio.data.realized_return_pct ?? null} />
                    </dd>
                  </div>
                </dl>
                {portfolio.data.holdings.length > 0 ? (
                  <ul className="divide-y divide-line border-t border-line">
                    {portfolio.data.holdings.map((h) => (
                      <li key={h.symbol} className="flex items-center justify-between px-5 py-2 text-label">
                        <Link href={`/stock/${h.symbol}`} className="num font-medium text-ink hover:text-accent">
                          {h.symbol}
                          <span className="ml-2 font-normal text-muted">{h.shares} 股</span>
                        </Link>
                        <span className="flex items-center gap-2">
                          <span className="num text-inkSoft">{fmtMoney(h.market_value)}</span>
                          <DeltaText value={h.pnl_percent} />
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="border-t border-line px-5 py-3 text-label text-muted">
                    当前无持仓。可从「待复核事项」生成交易计划并模拟买入。
                  </div>
                )}
                {portfolio.data.price_errors.length > 0 ? (
                  <div className="px-5 pb-3">
                    <Notice tone="warn" title="部分持仓缺少最新报价">
                      {portfolio.data.price_errors.map((e) => e.symbol).join("、")} 按成本价估值。
                    </Notice>
                  </div>
                ) : null}
              </>
            )
          ) : null}
        </Card>
      </div>

      {/* 3. 研究摘要 */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-accent" aria-hidden />
              研究摘要
            </span>
          }
          description="每个交易日的投研日报。仅展示已生成内容，缺失时明确说明。"
          aside={
            <Button size="sm" variant="secondary" href="/signals?tab=brief">
              完整日报
            </Button>
          }
        />
        {brief.state === "loading" ? <LoadingBlock label="读取投研日报…" rows={3} /> : null}
        {brief.state === "error" ? (
          <ErrorBlock title="日报读取失败" message={brief.error} onRetry={loadBrief} />
        ) : null}
        {brief.state === "ready" ? (
          brief.data.markdown ? (
            <div className="px-5 pb-5">
              <div className="mb-2 flex flex-wrap items-center gap-2 text-label text-muted">
                <Badge tone="neutral">{brief.data.date || "日期未知"}</Badge>
                {brief.data.status === "CACHED" ? <span>历史生成内容</span> : null}
                {typeof brief.data.failed_count === "number" && brief.data.failed_count > 0 ? (
                  <Badge tone="caution">{brief.data.failed_count} 只标的数据缺失</Badge>
                ) : null}
              </div>
              <BriefPreview markdown={brief.data.markdown} />
              <div className="mt-3 text-label">
                <Link href="/signals?tab=brief" className="font-medium text-accent hover:underline">
                  查看完整日报 <ArrowRight className="inline h-3.5 w-3.5" aria-hidden />
                </Link>
              </div>
            </div>
          ) : (
            <EmptyBlock
              title="今日日报尚未生成"
              description={brief.data.message || "可在提醒中心生成。"}
              action={<Button href="/signals?tab=brief" size="sm" variant="secondary">前往生成</Button>}
            />
          )
        ) : null}
      </Card>

      {activePlan?.trade_plan ? (
        <TradePlanModal
          plan={activePlan.trade_plan}
          open={!!activePlan}
          onClose={() => setActivePlan(null)}
          onExecuted={() => {
            loadPortfolio();
            loadSignals();
          }}
        />
      ) : null}
    </div>
  );
}

function ReviewRow({ item, onOpenPlan }: { item: SignalItem; onOpenPlan: () => void }) {
  const isL1 = item.decision.level === "L1";
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={isL1 ? "negative" : "accent"}>{isL1 ? "L1 风险提醒" : "L2 待复核"}</Badge>
            <Link href={`/stock/${item.symbol}`} className="num text-lead font-semibold text-ink hover:text-accent">
              {item.symbol}
            </Link>
            <span className="num text-label text-muted">{fmtMoney(item.price)}</span>
            <DeltaText value={item.change_percent} />
            {item.data_quality?.quote_quality ? (
              <QualityBadge quality={item.data_quality.quote_quality} asOf={item.price_as_of} />
            ) : null}
          </div>
          <p className="mt-1.5 max-w-2xl text-label text-inkSoft">{item.decision.rationale}</p>
          <div className="mt-1.5 flex flex-wrap gap-3 text-micro text-muted">
            <span>投资 {item.scores.investment}</span>
            <span>时机 {item.scores.timing}</span>
            <span>风险 {item.scores.risk}</span>
            <span>综合 {item.scores.composite}</span>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button size="sm" variant="secondary" href={`/stock/${item.symbol}`}>
            查看研究
          </Button>
          {!isL1 && item.trade_plan ? (
            <Button size="sm" variant="primary" onClick={onOpenPlan}>
              复核计划
            </Button>
          ) : null}
          {isL1 ? (
            <Button size="sm" variant="secondary" href="/signals?tab=risk">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
              风险明细
            </Button>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function regimeLabel(regime: string) {
  const map: Record<string, string> = {
    NORMAL: "常态",
    HIGH_VOLATILITY: "高波动",
    COMPLACENT: "低波动",
  };
  return map[regime] || regime;
}
