"use client";

import Link from "next/link";
import clsx from "clsx";
import { BellRing, CheckCheck, Lock, Radar, Settings2 } from "lucide-react";
import type { WatchlistTrendRadarItem } from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  inferCurrencyFromSymbol,
  labelTrendChange,
  relativeTimeZh,
} from "@/lib/format";
import { MotionPanel } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  SegmentedTabs,
  fmtMoney,
} from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { severityTone, stanceTone, type LeftTab } from "./trendHelpers";

export function TrendWatchlistColumn({ tw }: { tw: TrendWorkbenchState }) {
  const {
    canAccessPrivate,
    symbol,
    matchedAnalysis,
    leftTab,
    setLeftTab,
    radar,
    radarLoading,
    radarErr,
    scanning,
    alertsData,
    alertsLoading,
    unreadCount,
    nextLoginUrl,
    selectSymbol,
    loadRadarAndAlerts,
    handleScanWatchlist,
    handleMarkAllRead,
    handleAlertClick,
  } = tw;

  return (
    <aside className="order-3 min-w-0 space-y-3 xl:order-1 xl:sticky xl:top-[76px]">
      {!canAccessPrivate ? (
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <Radar className="h-4 w-4 text-accent" aria-hidden />
                公开代表标的快捷切换
              </span>
            }
            description="访客模式可自由切换跨市场标的检验缠论画线与历史回放；登录后解锁私有自选池与结构异动提醒。"
          />
          <ul className="divide-y divide-line border-t border-line">
            {POPULAR_SYMBOLS.slice(0, 10).map((item) => {
              const active = item.symbol === (matchedAnalysis?.canonical_symbol || symbol);
              return (
                <li key={item.symbol}>
                  <button
                    type="button"
                    onClick={() => selectSymbol(item.symbol)}
                    className={clsx(
                      "pressable flex w-full items-center justify-between px-3 py-2 text-left transition-colors duration-fast",
                      active ? "border-l-2 border-accent bg-accentSoft/35" : "hover:bg-panelAlt",
                    )}
                  >
                    <div>
                      <div className="num text-label font-semibold text-ink">{item.symbol}</div>
                      <div className="text-nano text-muted">{item.name}</div>
                    </div>
                    <Badge tone="neutral">{item.market}</Badge>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="border-t border-line bg-panelAlt/60 p-3">
            <Button size="sm" variant="secondary" href={nextLoginUrl} className="w-full">
              <Lock className="h-3.5 w-3.5" aria-hidden />
              登录解锁个人自选雷达
            </Button>
          </div>
        </Card>
      ) : (
        <Card>
          <div className="border-b border-line p-2">
            <SegmentedTabs
              ariaLabel="自选趋势监测与提醒"
              size="xs"
              variant="frosted"
              className="w-full"
              value={leftTab}
              onChange={setLeftTab}
              items={[
                {
                  id: "radar" as LeftTab,
                  label: "自选雷达",
                  icon: <Radar className="h-3.5 w-3.5" aria-hidden />,
                  badge: radar ? radar.count : undefined,
                },
                {
                  id: "alerts" as LeftTab,
                  label: "新变化",
                  icon: <BellRing className="h-3.5 w-3.5" aria-hidden />,
                  badge: unreadCount > 0 ? unreadCount : undefined,
                  badgeTone: unreadCount > 0 ? "danger" : "neutral",
                },
              ]}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-line bg-panelAlt px-2.5 py-1.5 text-nano text-muted">
            <span>仅结构新变化才提醒</span>
            <div className="flex items-center gap-1">
              {leftTab === "alerts" && unreadCount > 0 ? (
                <button
                  type="button"
                  onClick={handleMarkAllRead}
                  className="pressable inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-nano font-medium text-inkSoft hover:bg-panelSolid hover:text-ink"
                >
                  <CheckCheck className="h-3 w-3" aria-hidden />
                  全已读
                </button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={handleScanWatchlist}
                loading={scanning}
                className="!px-2 !py-0.5 !text-nano"
              >
                扫描新变化
              </Button>
            </div>
          </div>

          <MotionPanel panelKey={leftTab}>
            {leftTab === "radar" ? (
              radarLoading ? (
                <LoadingBlock label="正在扫描自选多周期结构…" rows={5} />
              ) : radarErr ? (
                <ErrorBlock
                  title="自选雷达加载失败"
                  message={radarErr}
                  onRetry={() => loadRadarAndAlerts(true)}
                />
              ) : !radar || radar.items.length === 0 ? (
                <EmptyBlock
                  title="自选池为空"
                  description="在顶部搜索代码并点击「自选监测」，系统将持续比对结构指纹。"
                />
              ) : (
                <ul className="max-h-[560px] divide-y divide-line overflow-y-auto">
                  {radar.items.map((item: WatchlistTrendRadarItem) => {
                    const active = item.symbol === (matchedAnalysis?.canonical_symbol || symbol);
                    const sig = item.latest_signal;
                    return (
                      <li key={item.symbol}>
                        <button
                          type="button"
                          onClick={() => selectSymbol(item.symbol)}
                          className={clsx(
                            "pressable w-full px-3 py-2.5 text-left transition-colors duration-fast",
                            active ? "border-l-2 border-accent bg-accentSoft/35" : "hover:bg-panelAlt",
                          )}
                        >
                          <div className="flex items-center justify-between gap-1.5">
                            <div className="flex min-w-0 items-center gap-1.5">
                              <span className="num text-label font-semibold text-ink">{item.symbol}</span>
                              <span className="truncate text-nano text-muted">{item.name}</span>
                            </div>
                            <Pill tone={stanceTone(item.stance)}>{item.verdict_label}</Pill>
                          </div>

                          <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano">
                            <span className="truncate text-muted">
                              {item.levels_summary || item.daily_stage_label || "—"}
                            </span>
                            <div className="flex items-center gap-1">
                              {item.pending_near && item.pending_near.length > 0 ? (
                                <Badge
                                  tone="caution"
                                  title={`距 ${item.pending_near[0].name} 临界价仅 ${item.pending_near[0].abs_distance_pct.toFixed(2)}%`}
                                >
                                  临近 {item.pending_near[0].code}
                                </Badge>
                              ) : null}
                              {sig ? (
                                <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>{sig.code}</Badge>
                              ) : null}
                            </div>
                          </div>

                          <div className="mt-1 flex items-center justify-between text-nano text-muted">
                            <span>{item.plan_action_label || "观察结构"}</span>
                            <span className="num font-medium text-inkSoft">
                              {item.last_close !== null && item.last_close !== undefined
                                ? fmtMoney(item.last_close, 2, inferCurrencyFromSymbol(item.symbol, item.currency))
                                : "—"}
                            </span>
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )
            ) : alertsLoading ? (
              <LoadingBlock label="读取结构异动时间线…" rows={4} />
            ) : !alertsData || alertsData.items.length === 0 ? (
              <EmptyBlock
                title="暂无结构新变化"
                description="首次建立基准指纹后，只有出现新 1/2/3 类买卖点、中枢突破/跌破或多空共振反转时才会产生提醒。"
                action={
                  <Link
                    href="/settings"
                    className="inline-flex items-center gap-1 text-micro font-medium text-accent hover:underline"
                  >
                    <Settings2 className="h-3.5 w-3.5" aria-hidden />
                    配置飞书/钉钉/Telegram 推送
                  </Link>
                }
              />
            ) : (
              <div>
                <ul className="max-h-[520px] divide-y divide-line overflow-y-auto">
                  {alertsData.items.map((al) => (
                    <li key={al.id}>
                      <button
                        type="button"
                        onClick={() => handleAlertClick(al)}
                        className={clsx(
                          "pressable w-full px-3 py-2.5 text-left transition-colors duration-fast hover:bg-panelAlt",
                          !al.is_read && "bg-accentSoft/25",
                        )}
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <div className="flex items-center gap-1.5">
                            {!al.is_read ? (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-accent" aria-label="未读" />
                            ) : null}
                            <span className="num text-label font-semibold text-ink">{al.symbol}</span>
                            <Pill tone={severityTone(al.severity)}>{labelTrendChange(al.change_type)}</Pill>
                          </div>
                          <span className="num text-nano text-muted">{relativeTimeZh(al.created_at)}</span>
                        </div>
                        <div className="mt-1 text-label font-medium text-ink">{al.title}</div>
                        <p className="mt-0.5 line-clamp-2 text-nano text-muted">{al.summary}</p>
                        {al.prev_state_label ? (
                          <div className="mt-1 text-nano text-inkSoft">
                            {al.prev_state_label} → <span className="font-medium">{al.new_state_label}</span>
                          </div>
                        ) : null}
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="border-t border-line px-3 py-2 text-right">
                  <Link
                    href="/settings"
                    className="inline-flex items-center gap-1 text-nano font-medium text-accent hover:underline"
                  >
                    <Settings2 className="h-3 w-3" aria-hidden />
                    Webhook 外部推送设置
                  </Link>
                </div>
              </div>
            )}
          </MotionPanel>
        </Card>
      )}
    </aside>
  );
}
