"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, ClipboardCheck, RefreshCw } from "lucide-react";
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

/* 共享 CardHeader 现在的默认值已是 px-3 pt-3 pb-2。这里用 ! 覆盖只因本页密度更紧：
   把 pt-3 再压到 2.5（标题离卡片顶边只留 10px）。px/pb 与默认值一致，! 在这里冗余但无害。 */
const CARD_HEAD = "!px-3 !pb-2 !pt-2.5";

const PERIODS = [
  { value: "3mo", label: "3 月" },
  { value: "6mo", label: "6 月" },
  { value: "1y", label: "1 年" },
  { value: "2y", label: "2 年" },
];

const TABS = [
  { id: "evidence", label: "评分依据" },
  { id: "plan", label: "交易计划" },
  { id: "chart", label: "行情图" },
] as const;

const PLAN_STATUS_LABEL: Record<string, string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

export default function StockPage() {
  const params = useParams<{ symbol: string }>();
  const symbol = (params?.symbol || "").toUpperCase();

  const [quote, setQuote] = useState<LoadState<Quote>>({ state: "loading" });
  const [score, setScore] = useState<LoadState<ScoreResult>>({ state: "loading" });
  const [bars, setBars] = useState<LoadState<Bar[]>>({ state: "loading" });
  const [period, setPeriod] = useState("6mo");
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
    async (p: string) => {
      if (!symbol) return;
      setBars({ state: "loading" });
      try {
        setBars({ state: "ready", data: await fetchBars(symbol, p) });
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
    loadBars(period);
  }, [loadBars, period]);

  const makePlan = async () => {
    setPlanLoading(true);
    setPlanError(null);
    try {
      const p = await generateTradePlan(symbol);
      setPlan(p);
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

  // 行情不可用 = 请求失败，或后端明确标记报价质量 UNAVAILABLE。
  // 这两种情况下本页不得出现任何价格数字。
  const quoteUnavailable = quote.state === "error" || q?.quality_status === "UNAVAILABLE";
  const quoteData = quoteUnavailable ? null : q;
  const scoreUnavailable = s?.data_quality?.score_status === "UNAVAILABLE";

  // 行情失效时弹窗里的价位也不再有意义，主动收起，避免恢复后又自己弹出来。
  useEffect(() => {
    if (quoteUnavailable && planOpen) setPlanOpen(false);
  }, [quoteUnavailable, planOpen]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link
          href="/screener"
          className="inline-flex items-center gap-1 text-micro text-muted hover:text-ink"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden />
          返回筛选
        </Link>
        <div className="flex items-center gap-1.5">
          <Button variant="secondary" size="sm" onClick={() => { loadQuote(); loadScore(); loadBars(period); }}>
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
          <span className="text-label text-muted">{q?.name || (quote.state === "loading" ? "读取中…" : "标的名称不可用")}</span>
        }
        meta={
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-micro text-muted">
            {quoteData ? (
              <>
                <span className="num text-h3 font-semibold leading-none tracking-tight text-ink">
                  {fmtMoney(quoteData.price)}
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

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <MiniStat label="市值" value={quoteData ? fmtCompact(quoteData.market_cap) : quoteUnavailable ? "不可用" : "—"} />
        <MiniStat label="PE（TTM）" value={quoteData ? fmtNumber(quoteData.pe_ratio, 2) : quoteUnavailable ? "不可用" : "—"} />
        <MiniStat label="PB" value={quoteData ? fmtNumber(quoteData.pb_ratio, 2) : quoteUnavailable ? "不可用" : "—"} />
        <MiniStat label="成交量" value={quoteData ? fmtCompact(quoteData.volume) : quoteUnavailable ? "不可用" : "—"} />
      </div>

      <div
        role="tablist"
        aria-label="个股视图"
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
                <LoadingBlock label={`正在计算 ${symbol} 的三维评分…`} rows={4} />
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

                <Card>
                  <CardHeader className={CARD_HEAD}
                    title="评分口径与数据来源"
                    description="评分混合了真实估值数据与经验代理值。请按下面标注解读，不要当作财报结论。"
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
                  <CardHeader title="分项明细" description="点击标题可查看该项的原始计算值。" />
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

        {tab === "plan" ? (
          <Card>
            <CardHeader className={CARD_HEAD}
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
                      <PlanRow label="入场参考价" value={fmtMoney(plan.entry_price)} />
                      <PlanRow label="止损价" value={fmtMoney(plan.stop_loss)} />
                      <PlanRow label="第一目标价" value={fmtMoney(plan.target_1)} />
                      <PlanRow label="第二目标价" value={fmtMoney(plan.target_2)} />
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

        {tab === "chart" ? (
          <Card>
            <CardHeader className={CARD_HEAD}
              title="日线走势"
              description="收盘价与 20 日均线。数据来自真实历史日线，缺失时不绘制。"
              aside={
                <div className="flex gap-0.5 rounded-control border border-line p-0.5">
                  {PERIODS.map((p) => (
                    <button
                      key={p.value}
                      onClick={() => setPeriod(p.value)}
                      aria-pressed={period === p.value}
                      className={
                        "rounded-control px-1.5 py-0.5 text-nano transition-colors " +
                        (period === p.value ? "bg-accentSoft font-medium text-accent" : "text-muted hover:text-ink")
                      }
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              }
            />
            {quoteUnavailable ? (
              <div className="border-t border-line px-3 py-2.5">
                <Notice tone="danger" title="行情不可用，不绘制价格图">
                  报价不可用时整页不展示任何价格数字，因此这里也不画日线。行情恢复后会自动重绘真实收盘价。
                </Notice>
              </div>
            ) : (
              <>
                {bars.state === "loading" ? <LoadingBlock label="拉取历史行情…" rows={4} /> : null}
                {bars.state === "error" ? (
                  <ErrorBlock title="历史行情不可用" message={bars.error} onRetry={() => loadBars(period)} />
                ) : null}
                {bars.state === "ready" ? (
                  bars.data.length === 0 ? (
                    <EmptyBlock title="没有可绘制的行情" description="数据源未返回该区间的日线。" />
                  ) : (
                    <div className="px-2 pb-2 pt-2">
                      <PriceChart bars={bars.data} />
                    </div>
                  )
                ) : null}
              </>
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
    <div className="rounded-card border border-line bg-panel px-2.5 py-1.5 shadow-card">
      <div className="text-nano text-muted">{label}</div>
      <div className="num mt-0.5 text-label font-semibold tabular-nums text-ink">{value}</div>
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
  const r = 32;
  const c = 2 * Math.PI * r;
  const usable = !disabled && Number.isFinite(value);
  const pct = usable ? Math.max(0, Math.min(100, value)) : 0;
  const danger = invert && pct >= 65;
  const stroke = disabled ? "#cbd5e1" : danger ? "#b91c1c" : invert && pct >= 45 ? "#b45309" : "#0e7490";
  return (
    <div className="rounded-card border border-line bg-panel px-2 py-2 text-center shadow-card">
      <div className="text-nano font-medium text-muted">{label}</div>
      <div className="relative mx-auto mt-1 h-[72px] w-[72px]">
        <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90" aria-hidden>
          <circle cx="50" cy="50" r={r} fill="none" stroke="#e3e8ef" strokeWidth="9" />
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
          <span className="num text-lead font-semibold leading-none text-ink">
            {disabled || !Number.isFinite(value) ? "—" : fmtNumber(value, 0)}
          </span>
          <span className="text-nano text-muted">{disabled ? "不可用" : "/ 100"}</span>
        </div>
      </div>
      <div className="mt-0.5 text-nano text-muted">{hint}</div>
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
    <div className="rounded-control border border-line">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-line bg-panelAlt px-2.5 py-1">
        <span className="text-label font-medium text-ink">{title}</span>
        {provenance.method ? <span className="num text-nano text-mutedSoft">口径 {provenance.method}</span> : null}
        {provenance.status ? (
          <Pill tone={provenance.status === "OK" ? "positive" : "caution"} className="ml-auto">
            {provenance.status}
          </Pill>
        ) : null}
      </div>
      <div className="space-y-1 px-2.5 py-2 text-micro leading-relaxed">
        {Object.keys(measured).length > 0 ? (
          <div>
            <span className="text-muted">实测输入：</span>
            <span className="num text-inkSoft">
              {Object.entries(measured)
                .map(([k, v]) => `${k}=${v === null || v === undefined ? "缺失" : String(v)}`)
                .join("、")}
            </span>
          </div>
        ) : null}
        {heuristic.length > 0 ? (
          <div>
            <span className="text-muted">经验代理项：</span>
            <span className="text-caution">{heuristic.join("、")}</span>
            <span className="text-muted">（非财报实测值）</span>
          </div>
        ) : null}
        {unavailable.length > 0 ? (
          <div>
            <span className="text-muted">未接入数据：</span>
            <span className="text-inkSoft">{unavailable.join("、")}</span>
          </div>
        ) : null}
        {assumptions.length > 0 ? (
          <ul className="list-disc space-y-0.5 pl-4 text-muted">
            {assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        ) : null}
        {provenance.limitations ? (
          <div className="rounded border border-caution/20 bg-cautionSoft px-2 py-1.5 text-inkSoft">
            <span className="font-medium">局限：</span>
            {provenance.limitations}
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
        <span className="text-micro font-medium text-inkSoft">{title}</span>
        <span className="text-nano text-muted">{entries.length} 项</span>
      </div>
      {entries.length === 0 ? (
        <div className="text-micro text-muted">无分项数据</div>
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
  quality: "质量（市值代理）",
  profitability: "盈利能力（PE 代理）",
  growth: "成长性（无财报数据）",
  health: "财务健康（无财报数据）",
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
  volatility: "波动率",
  max_drawdown: "最大回撤",
  valuation_risk: "估值风险",
  event_risk: "事件风险（未接入）",
  systemic: "系统性风险",
  systemic_risk: "系统性风险",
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

/* --------------------------------- chart --------------------------------- */

function PriceChart({ bars }: { bars: Bar[] }) {
  const W = 880;
  const H = 300;
  const PAD = { top: 14, right: 58, bottom: 24, left: 8 };
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const geom = useMemo(() => {
    if (!bars.length) return null;
    const closes = bars.map((b) => b.close);
    const min = Math.min(...closes);
    const max = Math.max(...closes);
    const span = max - min || Math.abs(max) || 1;
    const lo = min - span * 0.06;
    const hi = max + span * 0.06;
    const range = hi - lo || 1;

    const x = (i: number) => PAD.left + (i / Math.max(1, bars.length - 1)) * plotW;
    const y = (v: number) => PAD.top + (1 - (v - lo) / range) * plotH;

    const path = bars
      .map((b, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(b.close).toFixed(1)}`)
      .join(" ");

    const ma = bars
      .map((b, i) => {
        if (i < 19) return null;
        const slice = bars.slice(i - 19, i + 1);
        const avg = slice.reduce((acc, c) => acc + c.close, 0) / 20;
        return { x: x(i), y: y(avg) };
      })
      .filter((p): p is { x: number; y: number } => p !== null);

    const maPath = ma.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

    const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => ({ y: PAD.top + r * plotH, value: hi - r * range }));

    const areaPath = `${path} L${x(bars.length - 1).toFixed(1)},${(PAD.top + plotH).toFixed(1)} L${PAD.left},${(PAD.top + plotH).toFixed(1)} Z`;

    return { x, y, path, maPath, ticks, areaPath };
  }, [bars]);

  if (!geom) return null;

  const first = bars[0];
  const last = bars[bars.length - 1];
  const up = last.close >= first.close;

  return (
    <div>
      <div className="mb-1.5 flex flex-wrap items-center gap-3 px-1 text-nano text-muted">
        <span className="flex items-center gap-1">
          <span className="inline-block h-0.5 w-4 bg-accent" aria-hidden />
          收盘价
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block h-0.5 w-4 bg-caution" aria-hidden />
          MA20
        </span>
        <span className="num ml-auto">
          {first.date} → {last.date}
        </span>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full select-none"
        role="img"
        aria-label={`${last.date} 收盘价 ${last.close.toFixed(2)} 美元`}
      >
        <defs>
          <linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={up ? "#0e7490" : "#b91c1c"} stopOpacity="0.14" />
            <stop offset="100%" stopColor={up ? "#0e7490" : "#b91c1c"} stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {geom.ticks.map((t, i) => (
          <g key={i}>
            <line
              x1={PAD.left}
              y1={t.y}
              x2={W - PAD.right}
              y2={t.y}
              stroke="#e3e8ef"
              strokeDasharray="3 3"
            />
            <text
              x={W - PAD.right + 6}
              y={t.y + 3.5}
              fill="#64748b"
              fontSize="10"
              fontFamily="ui-monospace, monospace"
            >
              {t.value.toFixed(0)}
            </text>
          </g>
        ))}

        <path d={geom.areaPath} fill="url(#priceFill)" />
        <path d={geom.path} fill="none" stroke={up ? "#0e7490" : "#b91c1c"} strokeWidth="1.6" />
        {geom.maPath ? <path d={geom.maPath} fill="none" stroke="#b45309" strokeWidth="1.2" opacity="0.85" /> : null}

        <text x={PAD.left} y={H - 6} fill="#64748b" fontSize="10" fontFamily="ui-monospace, monospace">
          {first.date}
        </text>
        <text
          x={W - PAD.right}
          y={H - 6}
          fill="#64748b"
          fontSize="10"
          fontFamily="ui-monospace, monospace"
          textAnchor="end"
        >
          {last.date}
        </text>
      </svg>
    </div>
  );
}
