"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { ArrowRight, BookOpenText, CalendarClock, ChevronRight, Flame, Lock, Sparkles } from "lucide-react";
import { GlacierCardWatermark } from "@/components/GlacierArtwork";
import { Button, Card, CardHeader, DeltaText, LoadingBlock, Pill } from "@/components/ui";
import { TrustPanel } from "./TrustPanel";
import type { WorkbenchState } from "./useWorkbenchState";

const NewsFeedPanel = dynamic(
  () => import("@/components/NewsFeedPanel").then((m) => m.NewsFeedPanel),
  {
    loading: () => (
      <div className="glass-card min-h-[320px] p-4">
        <div className="glacier-skeleton h-5 w-36 rounded-control" />
        <div className="glacier-skeleton mt-3 h-56 w-full rounded-subcard" />
      </div>
    ),
  },
);

export function WorkbenchBottomRow({ wb }: { wb: WorkbenchState }) {
  const {
    canAccessPrivate,
    isVisitor,
    pulse,
    signals,
    brief,
    refreshTick,
    generatingBrief,
    allWatchItems,
    l1Items,
    l2Items,
    dailyTakeaways,
    setActivePlan,
    loadBrief,
  } = wb;

  const pendingCount = signals.state === "ready" ? signals.data.cache?.pending_count ?? 0 : 0;
  const evaluatedCount = signals.state === "ready" ? signals.data.evaluated_count ?? 0 : 0;

  return (
    <>
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 md:items-start xl:grid-cols-12 xl:items-start">
        {/* Col 1-4: Deduplicated Actionable Signals + Movers + Earnings Radar */}
        <Card className="flex flex-col xl:col-span-4">
          <CardHeader
            title="信号计划与异动雷达"
            aside={
              <Link
                href="/signals"
                className="group inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
              >
                信号中心 <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
              </Link>
            }
          />
          <div className="flex flex-col justify-between gap-3 px-4 pb-4">
            {pendingCount > 0 ? (
              <div className="rounded-subcard border border-line bg-panelAlt/70 px-3 py-2 text-micro text-inkSoft">
                行情预热中：{pendingCount} 个标的尚未评估，先展示已就绪的 {evaluatedCount} 个；
                这不代表没有风险或没有机会。
              </div>
            ) : null}
            {isVisitor ? (
              <div className="rounded-subcard border border-line bg-panelAlt/70 px-3 py-2.5 text-micro text-muted">
                个人持仓风控止损与待复核交易计划需管理员登录查看；下方展示公开核心池显著异动与近期财报窗口。
              </div>
            ) : signals.state === "loading" ? (
              <LoadingBlock label="正在核对风险提醒与交易计划…" rows={2} />
            ) : signals.state === "error" ? (
              <div className="rounded-subcard border border-caution/30 bg-cautionSoft/65 px-3 py-2.5 text-micro text-caution">
                信号服务暂不可确认（{signals.error}），未将未知状态记为 0。
              </div>
            ) : l1Items.length > 0 || l2Items.length > 0 ? (
              <ul className="space-y-2">
                {l1Items.slice(0, 2).map((item) => (
                  <li
                    key={`l1-${item.symbol}`}
                    className="flex items-center justify-between gap-2 rounded-subcard border border-negative/20 bg-negativeSoft/65 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num text-label font-bold text-ink hover:text-negative"
                        >
                          {item.symbol}
                        </Link>
                        <Pill tone="negative">优先风控退出</Pill>
                      </div>
                      <p className="mt-0.5 truncate text-nano text-inkSoft">
                        {item.decision.title || "高风险或止损条件触发"}
                      </p>
                    </div>
                    <Button size="sm" variant="secondary" href={`/stock/${encodeURIComponent(item.symbol)}`}>
                      复核
                    </Button>
                  </li>
                ))}
                {l2Items.slice(0, 3).map((item) => (
                  <li
                    key={`l2-${item.symbol}`}
                    className="glass-subcard flex items-center justify-between gap-2 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num text-label font-bold text-ink hover:text-accentStrong"
                        >
                          {item.symbol}
                        </Link>
                        <Pill tone="caution">待复核计划</Pill>
                      </div>
                      <p className="mt-0.5 truncate text-nano text-muted">
                        价值 {item.scores?.investment ?? "—"} · 时机 {item.scores?.timing ?? "—"} · 风险{" "}
                        {item.scores?.risk ?? "—"}
                      </p>
                      {item.research_roles?.summary_zh ? (
                        <p
                          className="mt-0.5 truncate text-nano text-inkSoft"
                          title={item.research_roles.summary_zh}
                        >
                          研究角色：
                          {item.research_roles.summary_zh.replace(/^六维角色：/, "")}
                        </p>
                      ) : null}
                    </div>
                    {item.trade_plan ? (
                      <Button size="sm" variant="primary" onClick={() => setActivePlan(item)}>
                        查看计划
                      </Button>
                    ) : (
                      <Button size="sm" variant="secondary" href={`/stock/${encodeURIComponent(item.symbol)}`}>
                        深挖
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="rounded-subcard border border-line bg-panelAlt/70 px-3 py-2.5 text-micro text-muted">
                当前无紧急风控退出或待复核交易计划，保持纪律等待高置信度共振信号。
              </div>
            )}

            <div className="space-y-2 border-t border-line pt-2.5">
              <div className="flex items-center gap-1.5 text-micro font-semibold text-inkSoft">
                <Flame className="h-3.5 w-3.5 text-caution" aria-hidden />
                <span>{isVisitor ? "核心池显著异动（日涨跌 ≥ 3%）" : "自选显著异动（日涨跌 ≥ 3%）"}</span>
              </div>
              {pulse.state === "ready" && (pulse.data.movers?.length ?? 0) > 0 ? (
                <ul className="space-y-1">
                  {(pulse.data.movers || []).slice(0, 4).map((m) => (
                    <li
                      key={m.symbol}
                      className="flex items-center justify-between gap-2 rounded-[10px] bg-panelAlt/75 px-2.5 py-1.5 text-micro"
                    >
                      <Link
                        href={`/stock/${encodeURIComponent(m.symbol)}`}
                        className="num font-semibold text-ink hover:text-accentStrong"
                      >
                        {m.symbol}
                      </Link>
                      <span className="truncate text-nano text-muted">{m.reason}</span>
                      <DeltaText value={m.change_percent} />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-nano text-muted">当前观察池暂无 ≥ 3% 显著异动。</p>
              )}

              {pulse.state === "ready" && (pulse.data.earnings_radar?.upcoming?.length ?? 0) > 0 ? (
                <div className="pt-1">
                  <div className="mb-1 flex items-center gap-1 text-nano font-semibold text-muted">
                    <CalendarClock className="h-3 w-3 text-accent" aria-hidden />
                    近期财报窗口
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(pulse.data.earnings_radar?.upcoming || []).slice(0, 4).map((e) => (
                      <Link
                        key={e.symbol}
                        href={`/predictions?view=report&symbol=${encodeURIComponent(e.symbol)}`}
                        className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid/85 px-2 py-0.5 text-nano font-medium text-ink hover:border-accent/40"
                      >
                        <span className="num font-semibold">{e.symbol}</span>
                        <span className="text-caution">
                          {e.next_earnings_days === 0 ? "今日" : `${e.next_earnings_days}天`}
                        </span>
                      </Link>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </Card>

        {/* Col 5-8: Live Market News & Event Impact Analysis */}
        <div className="xl:col-span-4">
          <NewsFeedPanel refreshSignal={refreshTick} compact />
        </div>

        {/* Col 9-12: AI Daily Highlights with Subtle Glacier Watermark */}
        <Card className="relative flex flex-col justify-between overflow-hidden md:col-span-2 xl:col-span-4">
          <GlacierCardWatermark />

          <div className="relative z-10">
            <CardHeader
              icon={<Sparkles className="h-4 w-4 text-accent" aria-hidden />}
              title="今日决策要点"
              aside={
                <Link
                  href="/predictions?view=report"
                  className="group inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
                >
                  深度研报 <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
                </Link>
              }
            />

            <ul className="space-y-3 px-4 pb-3">
              {dailyTakeaways.map((row) => (
                <li key={row.key} className="flex items-start gap-2.5 text-body leading-relaxed text-inkSoft">
                  <span
                    className="mt-2 h-2 w-2 shrink-0 rounded-full bg-gradient-to-br from-[#45B9F5] to-[#2474E9] shadow-[0_0_0_3px_rgba(36,134,236,0.14)]"
                    aria-hidden
                  />
                  <p className="min-w-0">
                    <strong className="font-semibold text-ink">{row.key}：</strong>
                    {row.text}
                  </p>
                </li>
              ))}
            </ul>
          </div>

          <div className="relative z-10 mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/70 px-4 py-2.5 text-micro">
            <div className="flex items-center gap-1.5 text-muted">
              <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
              {canAccessPrivate && brief.state === "ready" && brief.data.date ? (
                <span>
                  站内晨报基线 <span className="num font-medium text-inkSoft">{brief.data.date}</span>
                </span>
              ) : (
                <span>实时规则化汇总（非主观预测）</span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {canAccessPrivate ? (
                <Button
                  size="sm"
                  variant="ghost"
                  loading={generatingBrief}
                  onClick={() => void loadBrief(true)}
                  title="仅在站内重新生成今日晨报快照，不会向外部邮箱发送邮件"
                  className="h-7 px-2 text-micro text-accentStrong"
                >
                  刷新站内晨报
                </Button>
              ) : (
                <Link
                  href="/login?next=%2F"
                  className="inline-flex items-center gap-1 text-nano font-medium text-muted hover:text-accentStrong"
                >
                  <Lock className="h-3 w-3" aria-hidden />
                  登录后生成晨报
                </Link>
              )}
              <Link
                href="/signals?tab=brief"
                className="group inline-flex items-center gap-0.5 text-micro font-medium text-inkSoft hover:text-accentStrong"
              >
                晨报中心 <ArrowRight className="qp-icon-nudge-r h-3 w-3" aria-hidden />
              </Link>
            </div>
          </div>
        </Card>
      </div>

      {/* Compact Glacier Glass Data Trust & Quality Provenance Strip */}
      <TrustPanel
        watchItems={allWatchItems}
        pulseCards={
          pulse.state === "ready"
            ? [
                ...pulse.data.markets.us,
                ...pulse.data.markets.hk,
                ...pulse.data.markets.cn,
                ...(pulse.data.crypto_pulse || []),
                ...pulse.data.markets.macro,
              ]
            : []
        }
      />
    </>
  );
}
