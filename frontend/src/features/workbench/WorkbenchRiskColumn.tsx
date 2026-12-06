"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import clsx from "clsx";
import { InfoTip } from "@/components/motion";
import { Card, CardHeader, Pill, RiskGauge, fmtNumber } from "@/components/ui";
import type { WorkbenchState } from "./useWorkbenchState";

const MarketThermometerCard = dynamic(
  () => import("@/components/MarketThermometerCard").then((m) => m.MarketThermometerCard),
  {
    loading: () => (
      <div className="glass-card min-h-[305px] p-4">
        <div className="glacier-skeleton h-5 w-40 rounded-control" />
        <div className="glacier-skeleton mt-3 h-52 w-full rounded-subcard" />
      </div>
    ),
  },
);

const SectorHeatmapCard = dynamic(
  () => import("@/components/SectorHeatmapCard").then((m) => m.SectorHeatmapCard),
  {
    loading: () => (
      <div className="glass-card min-h-[260px] p-4">
        <div className="glacier-skeleton h-5 w-32 rounded-control" />
        <div className="glacier-skeleton mt-3 h-44 w-full rounded-subcard" />
      </div>
    ),
  },
);

export function WorkbenchRiskColumn({ wb }: { wb: WorkbenchState }) {
  const {
    viewerReady,
    canAccessPrivate,
    isVisitor,
    signals,
    policy,
    refreshTick,
    marketRegime,
    vixLevel,
    l1Items,
    aggregateScores,
    top3ConcentrationPct,
    riskBadge,
  } = wb;

  return (
    <div className="flex flex-col gap-3.5 xl:col-span-3">
      {/* Risk Monitoring Card */}
      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-1">
              <span>风险监控</span>
              <InfoTip text="风险指数越高代表波动、回撤或事件风险越大（≥70 属高风险警戒）；L1 风险标的需优先复核防守止损。" />
            </span>
          }
          aside={<Pill tone={riskBadge.tone}>{riskBadge.text}</Pill>}
        />
        <div className="px-4 pb-3.5">
          <div className="flex items-center gap-2.5">
            <RiskGauge
              riskScore={
                aggregateScores?.risk ??
                (vixLevel !== null ? Math.min(95, Math.max(15, Math.round(vixLevel * 2.4))) : null)
              }
              label={aggregateScores?.risk != null ? "风险指数" : "VIX 折算风险"}
              size={98}
            />
            <div className="min-w-0 flex-1 space-y-1.5 text-micro">
              <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                <span className="flex items-center gap-1.5 text-muted">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden />
                  市场 VIX
                </span>
                <span
                  className={clsx(
                    "num font-semibold",
                    marketRegime?.vix_regime?.hard_brake || (vixLevel !== null && vixLevel >= 25)
                      ? "text-negative"
                      : marketRegime?.vix_regime?.bottom_window_active
                        ? "text-positive"
                        : "text-ink",
                  )}
                >
                  {vixLevel !== null
                    ? fmtNumber(vixLevel, 2)
                    : marketRegime?.vix_regime?.vix_spot != null
                      ? fmtNumber(marketRegime.vix_regime.vix_spot, 2)
                      : "—"}
                  {marketRegime?.vix_regime?.vix_term_ratio != null
                    ? ` · ${marketRegime.vix_regime.vix_term_ratio.toFixed(2)}`
                    : ""}
                </span>
              </div>
              <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                <span className="flex items-center gap-1.5 text-muted">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-negative" aria-hidden />
                  L1 风险
                </span>
                <span
                  className={clsx(
                    "num font-semibold",
                    !canAccessPrivate || signals.state !== "ready"
                      ? "text-muted"
                      : l1Items.length > 0
                        ? "text-negative"
                        : "text-positive",
                  )}
                >
                  {!viewerReady
                    ? "检测中"
                    : !canAccessPrivate
                      ? "需授权"
                      : signals.state === "loading"
                        ? "加载中"
                        : signals.state === "error"
                          ? "暂不可确认"
                          : `${l1Items.length} 项`}
                </span>
              </div>
              <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                <span className="flex items-center gap-1.5 text-muted">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-caution" aria-hidden />
                  半仓/熔断
                </span>
                <span className="num font-semibold text-ink">
                  -{policy?.halve_drawdown_pct ?? 5}%/-{policy?.max_total_drawdown_pct ?? 10}%
                </span>
              </div>
              <div className="flex items-center justify-between gap-1.5 whitespace-nowrap">
                <span className="flex items-center gap-1.5 text-muted">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accentCyan" aria-hidden />
                  前3集中度
                </span>
                <span className="num font-semibold text-ink">
                  {top3ConcentrationPct !== null ? `${top3ConcentrationPct.toFixed(1)}%` : isVisitor ? "需授权" : "—"}
                </span>
              </div>
            </div>
          </div>

          {marketRegime && (marketRegime.vix_regime?.available || marketRegime.cross_market_liquidity?.available) ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-line/60 pt-2 text-nano">
              {marketRegime.vix_regime?.available ? (
                <span className="inline-flex items-center gap-1">
                  <Pill
                    tone={
                      marketRegime.vix_regime.tone === "negative"
                        ? "negative"
                        : marketRegime.vix_regime.tone === "positive"
                          ? "positive"
                          : marketRegime.vix_regime.tone === "caution"
                            ? "caution"
                            : "neutral"
                    }
                  >
                    {marketRegime.vix_regime.badge_zh}
                  </Pill>
                  <InfoTip text={marketRegime.vix_regime.summary_zh} />
                </span>
              ) : null}
              {marketRegime.cross_market_liquidity?.available ? (
                <span className="inline-flex items-center gap-1">
                  <Pill
                    tone={
                      marketRegime.cross_market_liquidity.stress_level === "danger"
                        ? "negative"
                        : marketRegime.cross_market_liquidity.stress_level === "warn"
                          ? "caution"
                          : "positive"
                    }
                  >
                    {marketRegime.cross_market_liquidity.badge_zh}
                  </Pill>
                  <InfoTip
                    text={`${marketRegime.cross_market_liquidity.summary_zh}（HYG/IEF 5日 ${marketRegime.cross_market_liquidity.hyg_ief_5d_pct != null ? `${marketRegime.cross_market_liquidity.hyg_ief_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.hyg_ief_5d_pct}%` : "—"} · DXY 5日 ${marketRegime.cross_market_liquidity.dxy_5d_pct != null ? `${marketRegime.cross_market_liquidity.dxy_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.dxy_5d_pct}%` : "—"} · USD/JPY 5日 ${marketRegime.cross_market_liquidity.usdjpy_5d_pct != null ? `${marketRegime.cross_market_liquidity.usdjpy_5d_pct >= 0 ? "+" : ""}${marketRegime.cross_market_liquidity.usdjpy_5d_pct}%` : "—"}）`}
                  />
                </span>
              ) : null}
            </div>
          ) : null}

          {marketRegime?.macro_calendar?.blackout_active || marketRegime?.macro_calendar?.upcoming_warning ? (
            <div
              className={clsx(
                "mt-2 rounded-subcard border px-2.5 py-1.5 text-nano font-medium",
                marketRegime.macro_calendar.blackout_active
                  ? "border-negative/30 bg-negativeSoft/85 text-negative"
                  : "border-caution/30 bg-cautionSoft/85 text-caution",
              )}
            >
              {marketRegime.macro_calendar.banner_zh}
            </div>
          ) : marketRegime?.defensive_flight?.is_alert ? (
            <div className="mt-2 rounded-subcard border border-negative/25 bg-negativeSoft/85 px-2.5 py-1.5 text-nano font-medium text-negative">
              {marketRegime.defensive_flight.summary_zh}
            </div>
          ) : null}

          {l1Items.length > 0 ? (
            <div className="mt-2.5 flex items-center justify-between rounded-subcard border border-negative/25 bg-negativeSoft/85 px-2.5 py-1.5 text-micro text-negative">
              <span className="truncate font-medium">
                优先核查：{l1Items.map((x) => x.symbol).slice(0, 3).join("、")}
              </span>
              <Link href="/signals?tab=risk" className="shrink-0 font-semibold underline">
                查看
              </Link>
            </div>
          ) : null}
        </div>
      </Card>

      <MarketThermometerCard refreshSignal={refreshTick} />
      <div className="flex flex-1 flex-col [&>*]:flex-1">
        <SectorHeatmapCard refreshSignal={refreshTick} />
      </div>
    </div>
  );
}
