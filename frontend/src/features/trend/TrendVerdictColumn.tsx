"use client";

import Link from "next/link";
import clsx from "clsx";
import { Activity, ArrowUpRight, FileText, Gauge, ShieldAlert, Target } from "lucide-react";
import { Badge, Pill, QualityBadge, RiskGauge, fmtMoney, fmtNumber } from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import {
  UNAVAILABLE,
  describeMaAlignment,
  fmtSigned,
  kdjMeta,
  macdMeta,
  momentumMeta,
  planActionTone,
  stanceShort,
  stanceTone,
  type KeyLevelItem,
} from "./trendHelpers";

function RiskLevelMeta(score: number | null): { label: string; tone: "positive" | "caution" | "negative" | "neutral" } {
  if (score === null) return { label: UNAVAILABLE, tone: "neutral" };
  if (score >= 70) return { label: "高风险", tone: "negative" };
  if (score >= 45) return { label: "中等风险", tone: "caution" };
  return { label: "低风险", tone: "positive" };
}

/** 右栏「趋势与动量」：趋势结构 / 动量指标 / 关键价位 / 风险提示 / 研报与资讯。 */
export function TrendVerdictColumn({
  tw,
  inDrawer = false,
}: {
  tw: TrendWorkbenchState;
  inDrawer?: boolean;
}) {
  const {
    matchedAnalysis,
    loading,
    ccy,
    keyLevels,
    momentum,
    riskScore,
    scoreQuery,
    news,
    newsQuery,
    symbol,
    selectedSendAccount,
    setPlanDrawerOpen,
    planDrawerOpen,
  } = tw;

  if (!matchedAnalysis) {
    return (
      <aside
        {...(!inDrawer ? { "data-design-region": "趋势与动量" } : {})}
        className={clsx(
          "flex min-h-0 min-w-0 flex-col gap-2",
          !inDrawer && "hidden xl:flex",
        )}
      >
        {[0, 1, 2].map((i) => (
          <section key={i} className="glass-card p-3">
            <div className="glacier-skeleton h-4 w-24 rounded-control" />
            <div className="glacier-skeleton mt-2 h-3 w-full rounded-control" />
            <div className="glacier-skeleton mt-1.5 h-3 w-3/4 rounded-control" />
          </section>
        ))}
        <p className="px-1 text-nano text-muted">
          {loading ? "正在同步趋势与动量分析…" : `${symbol} 暂无结构分析数据`}
        </p>
      </aside>
    );
  }

  // 后端/夹具可能缺字段：缺失一律显示「不可用」，绝不填 0 或猜测
  const resonance = matchedAnalysis.resonance ?? null;
  const stage = matchedAnalysis.primary_stage ?? null;
  const plan = matchedAnalysis.plan ?? null;
  const maAlign = describeMaAlignment(momentum.ma.latest);
  const verdictLabel = resonance?.verdict_label || UNAVAILABLE;
  const stanceValue = resonance?.stance ?? null;
  const rsiMeta = momentumMeta(momentum.rsi.value);
  const macdMetaInfo = macdMeta(momentum.macd.hist, momentum.macd.dif, momentum.macd.dea);
  const kMeta = kdjMeta(momentum.kdj.k);
  const riskMeta = RiskLevelMeta(riskScore);

  const price =
    typeof matchedAnalysis.replay.cutoff_close === "number"
      ? matchedAnalysis.replay.cutoff_close
      : null;
  const resistance = keyLevels.find((lv: KeyLevelItem) => lv.key === "resistance") ?? null;
  const support = keyLevels.find((lv: KeyLevelItem) => lv.key === "support") ?? null;

  const distancePct = (target: number | null | undefined) =>
    typeof target === "number" && price && price > 0
      ? ((target - price) / price) * 100
      : null;
  const stopDistance = distancePct(plan?.stop_loss);

  const riskBullets: string[] = [];
  if (resistance && typeof resistance.price === "number") {
    const d = distancePct(resistance.price);
    riskBullets.push(
      `距压力位 ${fmtMoney(resistance.price, 2, ccy)} 还有 ${d === null ? "不可用" : `${fmtSigned(d)}%`}，关注突破有效性`,
    );
  }
  if (support && typeof support.price === "number") {
    riskBullets.push(`若跌破 ${fmtMoney(support.price, 2, ccy)}（MA20），短线结构转弱`);
  }
  if (typeof plan?.stop_loss === "number") {
    riskBullets.push(
      `结构止损 ${fmtMoney(plan.stop_loss, 2, ccy)}${stopDistance !== null ? `（距现价 ${fmtSigned(stopDistance)}%）` : ""}，触发即计划证伪`,
    );
  } else if (plan?.invalidation_condition) {
    riskBullets.push(plan.invalidation_condition);
  }

  const newsItems = news?.items?.slice(0, 3) || [];
  const reportHref = `/predictions?view=report&symbol=${encodeURIComponent(
    matchedAnalysis.canonical_symbol,
  )}`;

  return (
    <aside
      {...(!inDrawer ? { "data-design-region": "趋势与动量" } : {})}
      className={clsx(
        "min-h-0 min-w-0 flex-col gap-2",
        inDrawer ? "flex" : "hidden xl:flex",
      )}
    >
      {/* 趋势结构 */}
      <section className="glass-card px-3 pb-2 pt-2">
        <div className="flex items-center justify-between gap-1">
          <h2 className="flex items-center gap-1 text-label font-semibold text-ink">
            <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
            趋势结构
          </h2>
          <QualityBadge quality={matchedAnalysis.data_quality.quality_status} asOf={matchedAnalysis.data_quality.fetched_at} />
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-1">
          <span
            className={clsx(
              "rounded-control px-2 py-0.5 text-label font-semibold",
              stanceTone(stanceValue) === "positive"
                ? "bg-positiveSoft text-positive"
                : stanceTone(stanceValue) === "negative"
                  ? "bg-negativeSoft text-negative"
                  : "bg-cautionSoft text-caution",
            )}
          >
            {verdictLabel}
          </span>
          <Pill tone={stanceTone(stanceValue)}>{stanceShort(stanceValue)}</Pill>
          <span className="num text-nano text-muted" title="多周期结构共振规则评分（非胜率）">
            共振{" "}
            <span className="font-semibold text-inkSoft">
              {typeof resonance?.confidence === "number" ? resonance.confidence : UNAVAILABLE}
            </span>{" "}
            分
          </span>
        </div>
        <dl className="mt-1 space-y-0.5 text-nano">
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-muted">趋势形态</dt>
            <dd className="min-w-0 text-right font-medium text-ink" title={stage?.summary || undefined}>
              {stage?.stage_label || UNAVAILABLE}
              {stage ? (
                <span className="text-muted">
                  {" "}
                  · {stage.interval_label}
                  {stage.active_stroke_dir === "UP" ? " ↑" : stage.active_stroke_dir === "DOWN" ? " ↓" : ""}
                </span>
              ) : null}
            </dd>
          </div>
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-muted">均线结构</dt>
            <dd
              className={clsx(
                "min-w-0 text-right font-medium",
                maAlign.tone === "positive"
                  ? "text-positive"
                  : maAlign.tone === "negative"
                    ? "text-negative"
                    : "text-inkSoft",
              )}
            >
              {maAlign.label}
            </dd>
          </div>
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-muted">结构判断</dt>
            <dd className="line-clamp-1 min-w-0 text-right text-inkSoft" title={stage?.summary || undefined}>
              {stage?.summary || UNAVAILABLE}
            </dd>
          </div>
        </dl>
      </section>

      {/* 动量指标 */}
      <section className="glass-card px-3 pb-1.5 pt-2">
        <div className="flex items-center justify-between gap-1">
          <h2 className="flex items-center gap-1 text-label font-semibold text-ink">
            <Gauge className="h-3.5 w-3.5 text-accent" aria-hidden />
            动量指标
          </h2>
          <span className="text-nano text-muted">{matchedAnalysis.interval_label}</span>
        </div>
        <ul className="mt-1 space-y-0.5 text-nano">
          <li className="flex items-center justify-between gap-1">
            <span className="text-muted">RSI (14)</span>
            <span className="flex items-center gap-1.5">
              <span className="num font-semibold text-ink">
                {momentum.rsi.value !== null ? fmtNumber(momentum.rsi.value, 1) : UNAVAILABLE}
              </span>
              <span
                className={clsx(
                  "num",
                  momentum.rsi.delta === null
                    ? "text-muted"
                    : momentum.rsi.delta >= 0
                      ? "text-up"
                      : "text-down",
                )}
              >
                {momentum.rsi.delta !== null ? `${momentum.rsi.delta >= 0 ? "▲" : "▼"} ${fmtSigned(momentum.rsi.delta, 1)}` : ""}
              </span>
              <Pill tone={rsiMeta.tone}>{rsiMeta.label}</Pill>
            </span>
          </li>
          <li className="flex items-center justify-between gap-1">
            <span className="text-muted">MACD</span>
            <span className="flex items-center gap-1.5">
              <span className="num font-semibold text-ink">
                {momentum.macd.hist !== null ? fmtSigned(momentum.macd.hist, 2) : UNAVAILABLE}
              </span>
              <span
                className={clsx(
                  "num",
                  momentum.macd.delta === null
                    ? "text-muted"
                    : momentum.macd.delta >= 0
                      ? "text-up"
                      : "text-down",
                )}
              >
                {momentum.macd.delta !== null ? `${momentum.macd.delta >= 0 ? "▲" : "▼"} ${fmtSigned(momentum.macd.delta, 2)}` : ""}
              </span>
              <Pill tone={macdMetaInfo.tone}>{macdMetaInfo.label}</Pill>
            </span>
          </li>
          <li className="flex items-center justify-between gap-1">
            <span className="text-muted">KDJ (9,3,3)</span>
            <span className="flex items-center gap-1.5">
              <span
                className="num font-semibold text-ink"
                title={`K ${fmtNumber(momentum.kdj.k, 1)} / D ${fmtNumber(momentum.kdj.d, 1)} / J ${fmtNumber(momentum.kdj.j, 1)}`}
              >
                {momentum.kdj.k !== null ? fmtNumber(momentum.kdj.k, 1) : UNAVAILABLE}
              </span>
              <span
                className={clsx(
                  "num",
                  momentum.kdj.delta === null
                    ? "text-muted"
                    : momentum.kdj.delta >= 0
                      ? "text-up"
                      : "text-down",
                )}
              >
                {momentum.kdj.delta !== null ? `${momentum.kdj.delta >= 0 ? "▲" : "▼"} ${fmtSigned(momentum.kdj.delta, 1)}` : ""}
              </span>
              <Pill tone={kMeta.tone}>{kMeta.label}</Pill>
            </span>
          </li>
        </ul>
        <p className="mt-0.5 text-nano text-muted">
          按{matchedAnalysis.interval_label}收盘价本地计算 · 与主图同一份 K 线
        </p>
      </section>

      {/* 关键价位 */}
      <section className="glass-card px-3 pb-1.5 pt-2">
        <div className="flex items-center justify-between gap-1">
          <h2 className="flex items-center gap-1 text-label font-semibold text-ink">
            <Target className="h-3.5 w-3.5 text-accent" aria-hidden />
            关键价位
          </h2>
          <span className="text-nano text-muted">{matchedAnalysis.interval_label}</span>
        </div>
        <dl className="mt-1 space-y-0.5 text-nano">
          {keyLevels.map((lv) => (
            <div key={lv.key} className="flex items-baseline justify-between gap-2">
              <dt className="shrink-0 text-muted">{lv.label}</dt>
              <dd className="flex min-w-0 items-baseline gap-2">
                <span
                  className={clsx(
                    "num font-semibold",
                    typeof lv.price !== "number"
                      ? "text-muted"
                      : lv.tone === "negative"
                        ? "text-negative"
                        : "text-positive",
                  )}
                >
                  {typeof lv.price === "number" ? fmtMoney(lv.price, 2, ccy) : UNAVAILABLE}
                </span>
                <span className="truncate text-muted" title={lv.hint}>
                  {lv.hint}
                </span>
              </dd>
            </div>
          ))}
        </dl>
        <button
          type="button"
          onClick={() => setPlanDrawerOpen(true)}
          aria-expanded={planDrawerOpen}
          className="pressable mt-1 flex w-full items-center justify-between gap-1.5 rounded-control border border-line bg-panelAlt/60 px-1.5 py-1 text-nano hover:border-accent/40"
          title={`${plan?.action_label || "不可用"} · 盈亏比 ${plan?.risk_reward_ratio ?? "不可用"}`}
        >
          <span className="flex min-w-0 items-center gap-1">
            <span className="shrink-0 text-muted">交易计划</span>
            <span className="min-w-0 truncate font-medium text-inkSoft">
              {plan?.action_label || UNAVAILABLE}
            </span>
          </span>
          <span className="num flex shrink-0 items-center gap-0.5 text-inkSoft">
            盈亏比{" "}
            {typeof plan?.risk_reward_ratio === "number"
              ? fmtNumber(plan.risk_reward_ratio, 2)
              : UNAVAILABLE}
            <ArrowUpRight className="h-3 w-3" aria-hidden />
          </span>
        </button>
      </section>

      {/* 风险提示 */}
      <section className="glass-card px-3 pb-2 pt-2">
        <div className="flex items-center justify-between gap-1">
          <h2 className="flex items-center gap-1 text-label font-semibold text-ink">
            <ShieldAlert className="h-3.5 w-3.5 text-accent" aria-hidden />
            风险提示
          </h2>
          <span className="text-nano text-muted" title="风险评分来自后端评分引擎（波动率/最大回撤/估值/事件/大盘五因子，分值越高风险越大）">
            评分引擎
          </span>
        </div>
        <div className="mt-0.5 flex items-start gap-2">
          <div className="flex shrink-0 flex-col items-center">
            {riskScore !== null ? (
              <>
                <RiskGauge riskScore={riskScore} label="风险评分" size={86} />
                <Pill tone={riskMeta.tone} className="-mt-2">
                  {riskMeta.label}
                </Pill>
              </>
            ) : (
              <div className="flex h-[72px] w-[86px] flex-col items-center justify-center rounded-subcard border border-line bg-panelAlt/50 text-nano text-muted">
                {scoreQuery.isLoading ? "评分计算中…" : "风险评分不可用"}
              </div>
            )}
          </div>
          <ul className="min-w-0 flex-1 space-y-0.5 text-nano text-inkSoft">
            {riskBullets.slice(0, 3).map((text) => (
              <li key={text} className="flex items-start gap-1" title={text}>
                <span className="mt-[5px] h-1 w-1 shrink-0 rounded-full bg-muted" aria-hidden />
                <span className="line-clamp-2">{text}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* 研报与资讯 */}
      <section className="glass-card flex min-h-0 flex-1 flex-col px-3 pb-1.5 pt-2">
        <div className="flex items-center justify-between gap-1">
          <h2 className="flex items-center gap-1 text-label font-semibold text-ink">
            <FileText className="h-3.5 w-3.5 text-accent" aria-hidden />
            研报与资讯
          </h2>
          <Link
            href={reportHref}
            className="pressable inline-flex items-center gap-0.5 text-nano font-medium text-accent hover:underline"
          >
            更多 <ArrowUpRight className="h-3 w-3" aria-hidden />
          </Link>
        </div>
        {newsQuery.isLoading ? (
          <div className="mt-1 space-y-1.5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="glacier-skeleton h-4 w-full rounded-control" />
            ))}
          </div>
        ) : newsItems.length === 0 ? (
          <p className="mt-1 text-nano text-muted">
            该标的暂无可核实资讯（来源：{news?.sources_used?.join("、") || "无"}）；可前往投研分析查看研报。
          </p>
        ) : (
          <ul className="mt-0.5 max-h-[104px] min-h-0 flex-1 space-y-0.5 overflow-y-auto">
            {newsItems.map((item) => {
              const date = item.published_at ? item.published_at.slice(5, 10) : "";
              const content = (
                <>
                  <span className="line-clamp-1 min-w-0 flex-1 text-nano text-inkSoft" title={item.title}>
                    {item.title}
                  </span>
                  <span className="num shrink-0 text-nano text-muted">{date}</span>
                </>
              );
              return (
                <li key={item.news_id}>
                  {item.url ? (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="pressable flex min-h-[24px] items-center gap-1.5 rounded-control px-0.5 py-0.5 hover:bg-panelAlt/70"
                      title={`${item.title}｜来源 ${item.source}`}
                    >
                      {content}
                    </a>
                  ) : (
                    <div className="flex min-h-[24px] items-center gap-1.5 px-0.5 py-0.5" title={item.title}>
                      {content}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <div className="mt-0.5 flex items-center justify-between border-t border-line/60 pt-1 text-nano text-muted">
          <span title={news?.as_of ? `数据时间 ${news.as_of}` : undefined}>
            {news ? `${news.sources_used?.join("、") || "资讯源"} · 延迟 ${news.quality_status === "DELAYED" ? "有" : "无"}` : "—"}
          </span>
          <Link href={reportHref} className="pressable font-medium text-accent hover:underline">
            AI 研报 →
          </Link>
        </div>
        {selectedSendAccount ? (
          <span className="sr-only">当前发单账户 {selectedSendAccount.name}</span>
        ) : null}
      </section>
    </aside>
  );
}

export function VerdictBadge({ tone, children }: { tone: string; children: React.ReactNode }) {
  return (
    <Badge tone={tone === "positive" ? "positive" : tone === "negative" ? "negative" : "caution"}>
      {children}
    </Badge>
  );
}
