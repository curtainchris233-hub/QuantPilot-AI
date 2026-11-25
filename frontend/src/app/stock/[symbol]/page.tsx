"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, BookOpenText, ClipboardCheck, RefreshCw, TrendingUp } from "lucide-react";
import {
  ApiError,
  fetchBars,
  fetchQuote,
  fetchScore,
  generateTradePlan,
  type Bar,
  type Quote,
  type ScoreProvenance,
  type ScoreResult,
  type TradePlan,
} from "@/lib/api";
import { rememberSymbol } from "@/components/Navbar";
import TradePlanModal from "@/components/TradePlanModal";
import { CandlestickChart } from "@/components/CandlestickChart";
import { ScoreBreakdownChart } from "@/components/ScoreBreakdownChart";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import {
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  QualityBadge,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const CARD_HEAD = "!px-3 !pb-2 !pt-2.5";

const PERIODS = [
  { value: "1mo", label: "1 月" },
  { value: "3mo", label: "3 月" },
  { value: "6mo", label: "6 月" },
  { value: "1y", label: "1 年" },
  { value: "2y", label: "2 年" },
];

const INTERVALS = [
  { value: "1d", label: "日线" },
  { value: "1wk", label: "周线" },
  { value: "1mo", label: "月线" },
];

const TABS = [
  { id: "evidence", label: "三维评分与因子" },
  { id: "news", label: "最新动态与影响分析" },
  { id: "plan", label: "交易计划" },
] as const;

const PLAN_STATUS_LABEL: Record<string, string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

export default function StockPage() {
  const params = useParams<{ symbol: string }>();
  const symbol = decodeURIComponent(params?.symbol || "").toUpperCase();

  const [quote, setQuote] = useState<LoadState<Quote>>({ state: "loading" });
  const [score, setScore] = useState<LoadState<ScoreResult>>({ state: "loading" });
  const [bars, setBars] = useState<LoadState<Bar[]>>({ state: "loading" });
  const [period, setPeriod] = useState("6mo");
  const [interval, setInterval] = useState("1d");
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("evidence");
  const [plan, setPlan] = useState<TradePlan | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planLoading, setPlanLoading] = useState(false);
  const [planOpen, setPlanOpen] = useState(false);

  useEffect(() => {
    if (symbol) rememberSymbol(symbol);
  }, [symbol]);

  const loadQuote = useCallback(async () => {
    if (!symbol) return;
    setQuote({ state: "loading" });
    try {
      setQuote({ state: "ready", data: await fetchQuote(symbol) });
    } catch (e) {
      const err = e as ApiError;
      setQuote({ state: "error", error: err.message, code: err.code });
    }
  }, [symbol]);

  const loadScore = useCallback(async () => {
    if (!symbol) return;
    setScore({ state: "loading" });
    try {
      setScore({ state: "ready", data: await fetchScore(symbol) });
    } catch (e) {
      const err = e as ApiError;
      setScore({ state: "error", error: err.message, code: err.code });
    }
  }, [symbol]);

  const loadBars = useCallback(
    async (p: string, iv: string) => {
      if (!symbol) return;
      setBars({ state: "loading" });
      try {
        setBars({ state: "ready", data: await fetchBars(symbol, p, iv) });
      } catch (e) {
        const err = e as ApiError;
        setBars({ state: "error", error: err.message, code: err.code });
      }
    },
    [symbol],
  );

  useEffect(() => {
    loadQuote();
    loadScore();
  }, [loadQuote, loadScore]);

  useEffect(() => {
    loadBars(period, interval);
  }, [loadBars, period, interval]);

  const makePlan = async () => {
    setPlanLoading(true);
    setPlanError(null);
    try {
      const p = await generateTradePlan(symbol);
      setPlan(p);
      setTab("plan");
      if (p.status === "PENDING") {
        setPlanOpen(true);
      }
    } catch (e) {
      const err = e as ApiError;
      setPlanError(`${err.message}${err.code ? `（${err.code}）` : ""}`);
    } finally {
      setPlanLoading(false);
    }
  };

  const q = quote.state === "ready" ? quote.data : null;
  const s = score.state === "ready" ? score.data : null;
  const ccy = q?.currency || "USD";

  // 行情不可用 = 请求失败，或后端明确标记报价质量 UNAVAILABLE。
  // 这两种情况下本页不得出现任何价格数字或价格图表。
  const quoteUnavailable = quote.state === "error" || q?.quality_status === "UNAVAILABLE";
  const quoteData = quoteUnavailable ? null : q;
  const scoreUnavailable = s?.data_quality?.score_status === "UNAVAILABLE";

  useEffect(() => {
    if (quoteUnavailable && planOpen) setPlanOpen(false);
  }, [quoteUnavailable, planOpen]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link
          href="/"
          className="inline-flex items-center gap-1 text-micro text-muted hover:text-ink"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden />
          返回工作台
        </Link>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            variant="secondary"
            size="sm"
            href={`/trend?symbol=${encodeURIComponent(symbol)}`}
          >
            <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
            缠论趋势与回放
          </Button>
          <Button
            variant="secondary"
            size="sm"
            href={`/research?symbol=${encodeURIComponent(symbol)}`}
          >
            <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
            AI 证据链研报
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              loadQuote();
              loadScore();
              loadBars(period, interval);
            }}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            刷新
          </Button>
          <Button variant="primary" size="sm" onClick={makePlan} loading={planLoading}>
            <ClipboardCheck className="h-3.5 w-3.5" aria-hidden />
            生成交易计划
          </Button>
        </div>
      </div>

      <PageHead
        title={symbol || "个股研究"}
        subtitle={
          <span className="text-label text-muted">
            {q?.name || (quote.state === "loading" ? "读取中…" : "标的名称不可用")}
            {q?.currency ? ` · ${q.currency}` : ""}
          </span>
        }
        meta={
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-micro text-muted">
            {quoteData ? (
              <>
                <span className="num text-h3 font-semibold leading-none tracking-tight text-ink">
                  {fmtMoney(quoteData.price, 2, ccy)}
                </span>
                <DeltaText value={quoteData.change_percent} />
                {quoteData.quality_status ? (
                  <QualityBadge quality={quoteData.quality_status} asOf={quoteData.updated_at} />
                ) : null}
                {quoteData.source ? <span className="text-nano">来源 {quoteData.source}</span> : null}
                <span className="num text-nano">{formatDateTime(quoteData.updated_at) || "时间不可用"}</span>
              </>
            ) : quoteUnavailable ? (
              <>
                <Pill tone="negative">行情不可用</Pill>
                <span className="text-nano">未取得有效报价，本页不展示任何价格、涨跌或市值数字。</span>
              </>
            ) : (
              <span className="text-nano">正在读取报价…</span>
            )}
          </span>
        }
      />

      {quote.state === "error" ? (
        <Card>
          <ErrorBlock
            title="行情不可用"
            message={`${quote.error}${quote.code ? `（${quote.code}）` : ""}。没有有效价格时不生成任何仓位或计划数字。`}
            onRetry={loadQuote}
          />
        </Card>
      ) : null}

      {q?.quality_status === "UNAVAILABLE" ? (
        <Notice tone="danger" title="行情质量标记为不可用">
          后端已把该标的的报价标记为 UNAVAILABLE，本页因此不展示价格、涨跌与市值。请稍后刷新，或换一个数据源再判断。
        </Notice>
      ) : null}

      {planError ? (
        <Notice tone="warn" title="无法生成交易计划">
          {planError}
        </Notice>
      ) : null}

      {plan && plan.status !== "PENDING" ? (
        <Notice tone="warn" title="交易计划未生成">
          {plan.reason || "该标的当前不满足生成条件。"}
          {plan.missing_fields?.length ? ` 缺少字段：${plan.missing_fields.join("、")}。` : ""}
        </Notice>
      ) : null}

      {(() => {
        const mi = (s?.provenance?.investment?.measured_inputs || {}) as Record<string, unknown>;
        const numOf = (v: unknown): number | null =>
          typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;
        const mktCap = numOf(quoteData?.market_cap) ?? numOf(mi.market_cap);
        const peVal = numOf(quoteData?.pe_ratio) ?? numOf(mi.pe_ttm) ?? numOf(mi.forward_pe);
        const pbVal = numOf(quoteData?.pb_ratio) ?? numOf(mi.pb);
        return (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <MiniStat
              label="市值"
              value={quoteData ? (mktCap !== null ? fmtCompact(mktCap, ccy) : "—") : quoteUnavailable ? "不可用" : "—"}
            />
            <MiniStat
              label="PE（TTM）"
              value={quoteData ? (peVal !== null ? fmtNumber(peVal, 2) : "—") : quoteUnavailable ? "不可用" : "—"}
            />
            <MiniStat
              label="PB"
              value={quoteData ? (pbVal !== null ? fmtNumber(pbVal, 2) : "—") : quoteUnavailable ? "不可用" : "—"}
            />
            <MiniStat
              label="成交量"
              value={
                quoteData && quoteData.volume
                  ? quoteData.volume >= 1e6
                    ? `${(quoteData.volume / 1e6).toFixed(2)}M`
                    : quoteData.volume.toLocaleString("en-US")
                  : quoteUnavailable
                    ? "不可用"
                    : "—"
              }
            />
          </div>
        );
      })()}

      {/* Prominent Interactive Candlestick K-line Chart (TradingView Lightweight Charts) */}
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title="专业交互 K 线图（OHLC + 成交量 + MA5/20/60）"
          description="来自统一多源行情网关的真实历史 K 线，支持缩放、拖拽与十字光标查价。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="flex gap-0.5 rounded-control border border-line p-0.5">
                {INTERVALS.map((iv) => (
                  <button
                    key={iv.value}
                    type="button"
                    onClick={() => setInterval(iv.value)}
                    aria-pressed={interval === iv.value}
                    className={
                      "rounded-control px-1.5 py-0.5 text-nano transition-colors " +
                      (interval === iv.value
                        ? "bg-accent font-medium text-white"
                        : "text-muted hover:text-ink")
                    }
                  >
                    {iv.label}
                  </button>
                ))}
              </div>
              <div className="flex gap-0.5 rounded-control border border-line p-0.5">
                {PERIODS.map((p) => (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => setPeriod(p.value)}
                    aria-pressed={period === p.value}
                    className={
                      "rounded-control px-1.5 py-0.5 text-nano transition-colors " +
                      (period === p.value
                        ? "bg-accentSoft font-medium text-accent"
                        : "text-muted hover:text-ink")
                    }
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
          }
        />
        {quoteUnavailable ? (
          <div className="border-t border-line px-3 py-2.5">
            <Notice tone="danger" title="行情不可用，不绘制价格图">
              报价不可用时整页不展示任何价格数字，因此这里也不画 K 线。行情恢复后会自动重绘真实走势。
            </Notice>
          </div>
        ) : (
          <div className="border-t border-line px-3 py-3">
            {bars.state === "loading" ? <LoadingBlock label="拉取历史 K 线…" rows={4} /> : null}
            {bars.state === "error" ? (
              <ErrorBlock
                title="历史行情不可用"
                message={bars.error}
                onRetry={() => loadBars(period, interval)}
              />
            ) : null}
            {bars.state === "ready" ? (
              <CandlestickChart bars={bars.data} currency={ccy} height={360} />
            ) : null}
          </div>
        )}
      </Card>

      {/* Detail Tabs */}
      <div
        role="tablist"
        aria-label="个股分析视图"
        className="inline-flex flex-wrap items-center gap-0.5 rounded-control border border-line bg-panel p-0.5 shadow-card"
      >
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            id={`stock-tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={tab === t.id ? `stock-panel-${t.id}` : undefined}
            onClick={() => setTab(t.id)}
            className={
              "rounded-control px-2.5 py-1 text-micro font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus " +
              (tab === t.id
                ? "bg-accentSoft text-accent"
                : "text-muted hover:bg-canvas hover:text-inkSoft")
            }
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`stock-panel-${tab}`} aria-labelledby={`stock-tab-${tab}`} className="space-y-2.5">
        {tab === "evidence" ? (
          <>
            {score.state === "loading" ? (
              <Card>
                <LoadingBlock label={`正在计算 ${symbol} 的三维实测评分…`} rows={4} />
              </Card>
            ) : null}

            {score.state === "error" ? (
              <Card>
                <ErrorBlock title="评分不可用" message={score.error} onRetry={loadScore} />
              </Card>
            ) : null}

            {s ? (
              <>
                {scoreUnavailable ? (
                  <Notice tone="danger" title="评分不可用">
                    缺少有效价格数据，所有评分均已停算。下方不显示任何分数，以免被误读为真实结论。
                  </Notice>
                ) : null}

                <div className="grid grid-cols-3 gap-2">
                  <ScoreCard label="投资价值" value={s.investment_score} hint="越高越好" disabled={scoreUnavailable} />
                  <ScoreCard label="交易时机" value={s.timing_score} hint="越高越好" disabled={scoreUnavailable} />
                  <ScoreCard
                    label="风险"
                    value={s.risk_score}
                    hint="越高越危险"
                    disabled={scoreUnavailable}
                    invert
                  />
                </div>

                {!scoreUnavailable ? (
                  <Card>
                    <CardHeader
                      className={CARD_HEAD}
                      title="三维因子可视化拆解"
                      description="基于 measured_v2 真实财报、技术指标与风险因子的子项分布。"
                    />
                    <div className="border-t border-line px-3 py-3">
                      <ScoreBreakdownChart score={s} />
                    </div>
                  </Card>
                ) : null}

                <Card>
                  <CardHeader
                    className={CARD_HEAD}
                    title="评分口径与数据溯源"
                    description="严格披露每项实测输入、缺失项与模型限制。"
                    aside={
                      <Pill tone={statusTone(s.data_quality?.score_status)}>
                        {statusLabel(s.data_quality?.score_status)}
                      </Pill>
                    }
                  />
                  <div className="grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
                    <StatCell
                      label="综合评分"
                      value={scoreUnavailable ? "不可用" : fmtNumber(s.composite_score, 1)}
                      sub="投资与时机加权后按风险扣减"
                    />
                    <StatCell
                      label="价格时间"
                      value={formatDateTime(s.price_as_of) || "—"}
                      sub={`行情质量 ${s.data_quality?.quote_quality || "未知"}`}
                    />
                    <StatCell
                      label="历史K线"
                      value={
                        s.data_quality?.bars_count == null
                          ? "不可用"
                          : `${s.data_quality.bars_count} 根`
                      }
                      sub="用于时机与波动率计算"
                    />
                    <StatCell
                      label="VIX"
                      value={s.data_quality?.vix_level == null ? "—" : fmtNumber(s.data_quality.vix_level, 1)}
                      sub={s.data_quality?.vix_available ? "真实指数读数" : "未取到，使用中性假设"}
                    />
                  </div>

                  <div className="space-y-2 px-3 py-3">
                    <ProvenanceBlock title="投资价值评分" provenance={s.provenance?.investment} />
                    <ProvenanceBlock title="交易时机评分" provenance={s.provenance?.timing} />
                    <ProvenanceBlock title="风险评分" provenance={s.provenance?.risk} />
                  </div>
                </Card>

                <Card>
                  <CardHeader title="分项数值明细" description="按实际评分方法（measured_v2 / heuristic）标注口径。" />
                  {scoreUnavailable ? (
                    <div className="border-t border-line px-3 py-2.5 text-micro text-muted">
                      评分整体不可用，因此不展示任何分项数值。
                    </div>
                  ) : (
                    <div className="grid gap-3 border-t border-line px-3 py-3 sm:grid-cols-3">
                      <Breakdown
                        title="投资价值"
                        data={s.breakdown?.investment}
                        method={s.provenance?.investment?.method}
                      />
                      <Breakdown
                        title="交易时机"
                        data={s.breakdown?.timing}
                        method={s.provenance?.timing?.method}
                      />
                      <Breakdown
                        title="风险"
                        data={s.breakdown?.risk}
                        method={s.provenance?.risk?.method}
                      />
                    </div>
                  )}
                </Card>
              </>
            ) : null}
          </>
        ) : null}

        {tab === "news" ? (
          <NewsFeedPanel
            symbol={symbol}
            title={`${symbol} 最新市场动态与事件影响分析`}
            limit={12}
          />
        ) : null}

        {tab === "plan" ? (
          <Card>
            <CardHeader
              className={CARD_HEAD}
              title="交易计划"
              description="由固定规则生成，非 AI 研报结论。生成后用真实账户权益计算仓位与止损。"
              aside={
                <Button variant="primary" size="sm" onClick={makePlan} loading={planLoading}>
                  重新生成
                </Button>
              }
            />
            {!plan ? (
              <EmptyBlock
                title="尚未生成交易计划"
                description="点击「生成交易计划」。若缺少有效价格，系统会直接说明原因而不会填入假价格。"
                action={
                  <Button variant="secondary" size="sm" onClick={makePlan} loading={planLoading}>
                    立即生成
                  </Button>
                }
              />
            ) : quoteUnavailable ? (
              <div className="border-t border-line px-3 py-2.5">
                <Notice tone="danger" title="行情不可用，不展示计划价位">
                  当前报价不可用，页面不再显示入场价、止损价与股数等数字，以免被当成仍然有效的价位。请恢复行情后重新生成计划。
                </Notice>
              </div>
            ) : (
              <div className="space-y-2 border-t border-line px-3 py-3">
                <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
                  <Pill tone={plan.status === "PENDING" ? "accent" : "negative"}>
                    {PLAN_STATUS_LABEL[plan.status] || plan.status}
                  </Pill>
                  <span className="num text-nano text-mutedSoft">{plan.status}</span>
                  <Pill tone="neutral">{plan.horizon}</Pill>
                  <span className="num text-nano text-mutedSoft">{plan.method || "rule_v1"}</span>
                  {plan.price_quality ? (
                    <QualityBadge quality={plan.price_quality} asOf={plan.price_as_of} />
                  ) : null}
                </div>
                {plan.reason ? <Notice tone="warn">{plan.reason}</Notice> : null}
                {plan.status === "PENDING" ? (
                  <>
                    <dl className="grid gap-x-5 gap-y-1 text-label sm:grid-cols-2 lg:grid-cols-3">
                      <PlanRow label="入场参考价" value={fmtMoney(plan.entry_price, 2, ccy)} />
                      <PlanRow label="止损价" value={fmtMoney(plan.stop_loss, 2, ccy)} />
                      <PlanRow label="第一目标价" value={fmtMoney(plan.target_1, 2, ccy)} />
                      <PlanRow label="第二目标价" value={fmtMoney(plan.target_2, 2, ccy)} />
                      <PlanRow
                        label="风险收益比"
                        value={plan.risk_reward_ratio == null ? "—" : `${fmtNumber(plan.risk_reward_ratio, 2)} : 1`}
                      />
                      <PlanRow
                        label="建议股数"
                        value={plan.suggested_shares == null ? "—" : `${plan.suggested_shares} 股`}
                      />
                      <PlanRow label="预计占用资金" value={fmtMoney(plan.estimated_allocation)} />
                      <PlanRow label="单笔风险预算" value={fmtMoney(plan.max_risk_dollars)} />
                      <PlanRow label="账户权益" value={fmtMoney(plan.account_equity)} />
                      <PlanRow label="可用现金" value={fmtMoney(plan.cash_available)} />
                      <PlanRow label="计划有效期" value={plan.expiry_date || "—"} />
                    </dl>
                    {plan.thesis ? (
                      <Notice tone="info" title="计划说明（规则生成）">
                        {plan.thesis}
                      </Notice>
                    ) : null}
                    {plan.invalidation_condition ? (
                      <Notice tone="warn" title="失效条件">
                        {plan.invalidation_condition}
                      </Notice>
                    ) : null}
                    <div>
                      <Button variant="primary" size="sm" onClick={() => setPlanOpen(true)}>
                        复核并模拟下单
                      </Button>
                    </div>
                  </>
                ) : (
                  <p className="text-micro text-muted">
                    计划状态为 {plan.status}，没有可执行的股数与价位，因此不提供下单入口。
                  </p>
                )}
              </div>
            )}
          </Card>
        ) : null}
      </div>

      {plan && planOpen && !quoteUnavailable ? (
        <TradePlanModal
          plan={plan}
          open={planOpen}
          onClose={() => setPlanOpen(false)}
          onExecuted={() => {
            loadQuote();
            loadScore();
          }}
        />
      ) : null}
    </div>
  );
}

function StatCell({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="bg-panel px-2.5 py-1.5">
      <div className="text-nano text-muted">{label}</div>
      <div className="num mt-0.5 text-lead font-semibold leading-tight tabular-nums text-ink">{value}</div>
      {sub ? <div className="mt-0.5 text-nano text-muted">{sub}</div> : null}
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="glass-card px-3.5 py-2.5">
      <div className="text-micro text-muted">{label}</div>
      <div className="num mt-0.5 text-lead font-semibold tabular-nums text-ink">{value}</div>
    </div>
  );
}

function ScoreCard({
  label,
  value,
  hint,
  disabled,
  invert,
}: {
  label: string;
  value: number;
  hint: string;
  disabled?: boolean;
  invert?: boolean;
}) {
  const r = 34;
  const c = 2 * Math.PI * r;
  const usable = !disabled && Number.isFinite(value);
  const pct = usable ? Math.max(0, Math.min(100, value)) : 0;
  const danger = invert && pct >= 65;
  const stroke = disabled ? "#C9DAEC" : danger ? "#D74459" : invert && pct >= 45 ? "#B86A15" : "#2486EC";
  return (
    <div className="glass-card px-3 py-3 text-center">
      <div className="text-micro font-medium text-muted">{label}</div>
      <div className="relative mx-auto mt-1.5 h-[80px] w-[80px]">
        <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90" aria-hidden>
          <circle cx="50" cy="50" r={r} fill="none" stroke="rgba(98,132,169,0.16)" strokeWidth="9" />
          {usable ? (
            <circle
              cx="50"
              cy="50"
              r={r}
              fill="none"
              stroke={stroke}
              strokeWidth="9"
              strokeLinecap="round"
              strokeDasharray={c}
              strokeDashoffset={c - (pct / 100) * c}
            />
          ) : null}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="num text-h3 font-bold leading-none text-ink">
            {disabled || !Number.isFinite(value) ? "—" : fmtNumber(value, 0)}
          </span>
          <span className="text-nano text-muted">{disabled ? "不可用" : "/ 100"}</span>
        </div>
      </div>
      <div className="mt-1 text-nano text-muted">{hint}</div>
    </div>
  );
}

function ProvenanceBlock({ title, provenance }: { title: string; provenance?: ScoreProvenance | null }) {
  if (!provenance) {
    return (
      <div className="rounded-control border border-line bg-panelAlt px-2.5 py-1.5 text-micro text-muted">
        {title}：后端未返回该模块的来源说明。
      </div>
    );
  }
  const measured = provenance.measured_inputs || {};
  const heuristic = provenance.heuristic_components || [];
  const unavailable = provenance.unavailable_inputs || [];
  const assumptions = provenance.assumptions || [];
  return (
    <div className="rounded-control border border-line bg-panelAlt px-2.5 py-2 text-micro">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-ink">{title}</span>
        <span className="num text-nano text-muted">方法 {provenance.method || "未标明"}</span>
      </div>
      {provenance.limitations ? <p className="mt-1 text-inkSoft">{provenance.limitations}</p> : null}
      <div className="mt-1.5 space-y-1">
        {Object.keys(measured).length > 0 ? (
          <div>
            <span className="text-muted">实测输入：</span>
            <span className="num text-inkSoft">
              {Object.entries(measured)
                .map(([k, v]) => `${k}=${v == null ? "—" : v}`)
                .join(" · ")}
            </span>
          </div>
        ) : null}
        {heuristic.length > 0 ? (
          <div>
            <span className="text-muted">经验代理项：</span>
            <span className="text-caution">{heuristic.join("、")}</span>
          </div>
        ) : null}
        {unavailable.length > 0 ? (
          <div>
            <span className="text-muted">缺失项：</span>
            <span className="text-muted">{unavailable.join("、")}</span>
          </div>
        ) : null}
        {assumptions.length > 0 ? (
          <div>
            <span className="text-muted">假设：</span>
            <span className="text-muted">{assumptions.join("；")}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Breakdown({
  title,
  data,
  method,
}: {
  title: string;
  data?: Record<string, number>;
  method?: string;
}) {
  const entries = Object.entries(data || {});
  const labels = method === "measured_v2" ? COMPONENT_LABEL_MEASURED_V2 : COMPONENT_LABEL;
  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 border-b border-line pb-1">
        <span className="text-label font-semibold text-ink">{title}</span>
        {method ? <span className="num text-nano text-muted">{method}</span> : null}
      </div>
      {entries.length === 0 ? (
        <p className="text-micro text-muted">无明细</p>
      ) : (
        <ul className="space-y-0.5">
          {entries.map(([k, v]) => (
            <li key={k} className="flex items-baseline justify-between gap-2 text-micro">
              <span className="truncate text-muted">{labels[k] || COMPONENT_LABEL[k] || k}</span>
              <span className="num shrink-0 text-right text-ink">{fmtNumber(v, 1)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const COMPONENT_LABEL: Record<string, string> = {
  quality: "基本面质量（代理）",
  profitability: "盈利能力（代理）",
  growth: "成长性（代理）",
  health: "财务健康（代理）",
  valuation: "估值合理性",
  cash_flow: "现金流质量（无数据）",
  trend: "趋势",
  ma_alignment: "均线排列",
  rsi_macd: "RSI / MACD",
  volume_surge: "成交量变化",
  breakout: "突破与回踩",
  momentum: "动量与相对强弱",
  rsi: "RSI",
  macd: "MACD",
  volume: "成交量",
  volatility: "波动率风险",
  max_drawdown: "最大回撤风险",
  valuation_risk: "估值风险",
  event_risk: "事件风险",
  systemic_risk: "大盘系统性风险",
  relative_strength: "相对强弱",
};

const COMPONENT_LABEL_MEASURED_V2: Record<string, string> = {
  ...COMPONENT_LABEL,
  quality: "基本面质量（毛利/营业利润率）",
  profitability: "盈利能力（ROE）",
  growth: "成长性（营收/利润同比）",
  health: "财务健康（负债/流动比）",
  valuation: "估值合理性（PE/PEG）",
  cash_flow: "现金流质量（FCF/营收）",
  event_risk: "事件风险（财报临近）",
};

function PlanRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-0.5">
      <dt className="text-muted">{label}</dt>
      <dd className="num shrink-0 text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

function statusLabel(status?: string) {
  if (status === "OK") return "数据完整";
  if (status === "PARTIAL") return "数据部分缺失";
  if (status === "STALE_INPUT") return "使用缓存行情";
  if (status === "UNAVAILABLE") return "无法计算";
  return "状态未知";
}

function statusTone(status?: string): "positive" | "caution" | "negative" | "neutral" {
  if (status === "OK") return "positive";
  if (status === "PARTIAL" || status === "STALE_INPUT") return "caution";
  if (status === "UNAVAILABLE") return "negative";
  return "neutral";
}
