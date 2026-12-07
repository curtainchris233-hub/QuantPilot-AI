"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  Clock,
  Radar,
  RefreshCw,
  Send,
  ShieldAlert,
} from "lucide-react";
import {
  ApiError,
  fetchMonitorEvents,
  fetchShadowMonitorFeed,
  fetchSystemReliabilityStatus,
  fetchUnifiedDeliveries,
  triggerAutopilotCronTick,
  triggerMonitorScan,
  type EngineShadowMonitorFeedResponse,
  type MonitorSignalEvent,
  type SystemReliabilityStatus,
  type UnifiedNotificationDelivery,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { useToast } from "@/components/motion";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3 border-b border-line";

const MARKET_LABEL: Record<string, string> = {
  CN: "A股",
  HK: "港股",
  US: "美股",
  CRYPTO: "加密 7×24",
};

const DIRECTION_LABEL: Record<string, { text: string; tone: "positive" | "negative" | "caution" | "neutral" }> = {
  LONG: { text: "做多机会", tone: "positive" },
  SHORT: { text: "做空/对冲", tone: "caution" },
  EXIT: { text: "风控退出", tone: "negative" },
  RISK: { text: "风险警示", tone: "negative" },
};

const STATE_META: Record<string, { text: string; tone: "positive" | "negative" | "caution" | "neutral" | "accent" }> = {
  DETECTED: { text: "已检出", tone: "neutral" },
  CONFIRMED: { text: "已确认", tone: "accent" },
  NOTIFIED: { text: "已推送", tone: "positive" },
  ESCALATED: { text: "已升级替代", tone: "caution" },
  INVALIDATED: { text: "已失效", tone: "caution" },
  EXPIRED: { text: "已过期", tone: "neutral" },
  RESOLVED: { text: "已闭环", tone: "neutral" },
};

const LEVEL_TONE: Record<string, "negative" | "caution" | "neutral"> = {
  L1: "negative",
  L2: "caution",
  L3: "neutral",
};

const CATEGORY_LABEL: Record<string, string> = {
  STRATEGY_SIGNAL: "策略信号",
  TREND_STRUCTURE: "缠论结构",
  PRICE_ALERT: "价格/均线预警",
  VOLUME_VOLATILITY: "量价波动异动",
  HOLDING_RISK: "持仓风控",
  NEWS_CATALYST: "重大事件",
  RISK_SYSTEM: "风控熔断",
  SIGNAL_L1: "L1 风险退出",
  SIGNAL_L2: "L2 交易机会",
  TREND_ALERT: "缠论结构信号",
  INVALIDATED: "信号失效通知",
  KILL_SWITCH: "紧急熔断",
  PENDING_CONFIRM: "待人工确认委托",
  SYSTEM_HEALTH: "监控任务告警",
  TEST: "通道连通测试",
};

const CHANNEL_LABEL: Record<string, string> = {
  email: "邮件",
  pushplus: "PushPlus 微信",
  telegram: "Telegram",
  bark: "Bark (iOS)",
  discord: "Discord",
  webhook: "Webhook",
};

const QUALITY_META: Record<string, { text: string; tone: "positive" | "caution" | "negative" | "neutral" }> = {
  REALTIME: { text: "实时", tone: "positive" },
  DELAYED: { text: "延迟", tone: "caution" },
  EOD: { text: "日线收盘", tone: "neutral" },
  STALE: { text: "陈旧已拦截", tone: "negative" },
  UNAVAILABLE: { text: "缺失", tone: "negative" },
};

function deliveryTone(stageOrStatus: string): "positive" | "negative" | "caution" | "neutral" | "accent" {
  switch (stageOrStatus) {
    case "DELIVERED":
      return "positive";
    case "PROVIDER_ACCEPTED":
    case "SENT":
      return "accent";
    case "BOUNCED":
    case "TIMEOUT":
    case "FAILED":
      return "negative";
    case "NOT_CONFIGURED":
    case "PENDING":
      return "caution";
    default:
      return "neutral";
  }
}

function deliveryLabel(stageOrStatus: string): string {
  switch (stageOrStatus) {
    case "DELIVERED":
      return "收件箱已送达";
    case "PROVIDER_ACCEPTED":
    case "SENT":
      return "服务商已受理";
    case "BOUNCED":
      return "退信/被拒";
    case "TIMEOUT":
      return "连接超时";
    case "FAILED":
      return "发送失败";
    case "NOT_CONFIGURED":
      return "未配置通道";
    case "PENDING":
      return "发送排队中";
    default:
      return stageOrStatus;
  }
}

function fmtLatency(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function fmtDelay(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "未知";
  if (seconds < 60) return `${Math.round(seconds)} 秒`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)} 分钟`;
  return `${(seconds / 3600).toFixed(1)} 小时`;
}

export function RealtimeMonitorPanel() {
  const { toast } = useToast();
  const { ready, canAccessPrivate } = useViewer();
  const [subTab, setSubTab] = useState<"events" | "deliveries">("events");
  const [levelFilter, setLevelFilter] = useState<"ALL" | "L1" | "L2" | "L3">("ALL");

  const [eventsLoading, setEventsLoading] = useState(true);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const [events, setEvents] = useState<MonitorSignalEvent[]>([]);
  const [activeCounts, setActiveCounts] = useState<{ L1: number; L2: number; L3: number } | null>(null);

  const [delivLoading, setDelivLoading] = useState(true);
  const [delivError, setDelivError] = useState<string | null>(null);
  const [deliveries, setDeliveries] = useState<UnifiedNotificationDelivery[]>([]);

  const [sysStatus, setSysStatus] = useState<SystemReliabilityStatus | null>(null);
  const [lastScanCoverage, setLastScanCoverage] = useState<{
    status?: string;
    summary_zh?: string;
  } | null>(null);
  const [scanning, setScanning] = useState(false);

  const loadEvents = useCallback(async (lvl: "ALL" | "L1" | "L2" | "L3") => {
    setEventsLoading(true);
    setEventsError(null);
    try {
      const res = await fetchMonitorEvents({
        level: lvl === "ALL" ? undefined : lvl,
        limit: 60,
      });
      setEvents(res.items || []);
      setActiveCounts(res.active_counts || { L1: 0, L2: 0, L3: 0 });
    } catch (e) {
      setEventsError((e as ApiError).message || "加载实时信号事件流失败");
    } finally {
      setEventsLoading(false);
    }
  }, []);

  const loadDeliveriesAndStatus = useCallback(async () => {
    setDelivLoading(true);
    setDelivError(null);
    try {
      const [delivRes, statusRes] = await Promise.all([
        fetchUnifiedDeliveries(50),
        fetchSystemReliabilityStatus().catch(() => null),
      ]);
      setDeliveries(delivRes.items || []);
      if (statusRes) {
        setSysStatus(statusRes);
      }
    } catch (e) {
      setDelivError((e as ApiError).message || "加载统一推送记录失败");
    } finally {
      setDelivLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!ready || !canAccessPrivate) return;
    void loadEvents(levelFilter);
  }, [ready, canAccessPrivate, levelFilter, loadEvents]);

  useEffect(() => {
    if (!ready || !canAccessPrivate) return;
    void loadDeliveriesAndStatus();
  }, [ready, canAccessPrivate, loadDeliveriesAndStatus]);

  if (!ready) {
    return (
      <Card>
        <LoadingBlock label="正在核验实时监控访问权限…" rows={3} />
      </Card>
    );
  }

  if (!canAccessPrivate || (!eventsLoading && eventsError && events.length === 0)) {
    return <PublicShadowMonitorPanel />;
  }

  const monitorJob =
    sysStatus?.jobs.find((j) => j.job_name === "realtime_monitor" || j.job_name.includes("monitor")) ||
    sysStatus?.jobs[0] ||
    null;
  const coverageStatus =
    lastScanCoverage?.status || monitorJob?.summary?.coverage_status || null;
  const coverageSummaryZh =
    lastScanCoverage?.summary_zh || monitorJob?.summary?.coverage_summary_zh || null;
  const isOutageOrStale =
    coverageStatus === "DATA_OUTAGE" || Boolean(monitorJob?.is_stale);

  const handleScanNow = async () => {
    setScanning(true);
    try {
      const res = await triggerMonitorScan({
        force_all_markets: true,
        dispatch_notifications: true,
      });
      setLastScanCoverage({
        status: res.coverage_status,
        summary_zh: res.coverage_summary_zh,
      });
      await Promise.all([loadEvents(levelFilter), loadDeliveriesAndStatus()]);
      toast({
        tone:
          res.coverage_status === "DATA_OUTAGE"
            ? "danger"
            : res.events_count > 0 || res.invalidated_count > 0
              ? "warn"
              : "success",
        title:
          res.coverage_status === "DATA_OUTAGE"
            ? "巡检行情源全部不可用（DATA_OUTAGE）"
            : `多市场巡检完成（扫描 ${res.scanned_count} 只）`,
        description:
          res.coverage_summary_zh ||
          `新事件/升级 ${res.events_count} 条 · 失效闭环 ${res.invalidated_count} 条 · 发出通知 ${res.notifications_sent} 次${
            res.stale_symbols?.length ? ` · 跳过陈旧行情 ${res.stale_symbols.length} 只` : ""
          }`,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "实时巡检失败",
        description: (e as ApiError).message || "请检查数据网关与后端状态。",
      });
    } finally {
      setScanning(false);
    }
  };

  return (
    <Card>
      <CardHeader
        className={CARD_HEAD}
        icon={<Radar className="h-4 w-4" aria-hidden />}
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span>独立多市场实时监控与统一推送台账</span>
            {activeCounts && !eventsError && coverageStatus !== "DATA_OUTAGE" ? (
              <>
                <Pill tone={activeCounts.L1 > 0 ? "negative" : "neutral"}>
                  L1 活跃 {activeCounts.L1}
                </Pill>
                <Pill tone={activeCounts.L2 > 0 ? "caution" : "neutral"}>
                  L2 活跃 {activeCounts.L2}
                </Pill>
                <Pill tone="neutral">L3 观察 {activeCounts.L3}</Pill>
              </>
            ) : coverageStatus === "DATA_OUTAGE" ? (
              <Pill tone="negative">行情源中断 · 计数未生效</Pill>
            ) : null}
          </span>
        }
        description="监控轮询与行情缓存 TTL 解耦，同一活跃事件自动去重；风险升级、信号失效与同日恢复后重触发独立成轮，目标确认至通知服务 ≤ 60 秒。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                void loadEvents(levelFilter);
                void loadDeliveriesAndStatus();
              }}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              刷新
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={scanning}
              onClick={handleScanNow}
              icon={<Activity className="h-3.5 w-3.5" />}
            >
              立即多市场巡检
            </Button>
          </div>
        }
      />

      {/* Scheduler Heartbeat, Lease & Coverage Strip (P0-11 / T25) */}
      {sysStatus ? (
        <div className="space-y-2 border-b border-line/70 bg-panelAlt/45 px-4 py-2.5 text-nano">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-muted">
              <Pill tone={sysStatus.scheduler_running ? "positive" : "neutral"}>
                {sysStatus.scheduler_running ? "进程内调度在线" : "独立 Worker / 手动触发模式"}
              </Pill>
              {sysStatus.active_leases && sysStatus.active_leases.length > 0 ? (
                <Pill tone="accent">分布式租约 {sysStatus.active_leases.length} 项活跃</Pill>
              ) : null}
              {coverageSummaryZh ? (
                <Pill
                  tone={
                    coverageStatus === "DATA_OUTAGE"
                      ? "negative"
                      : coverageStatus === "PARTIAL_STALE"
                        ? "caution"
                        : "positive"
                  }
                >
                  {coverageSummaryZh}
                </Pill>
              ) : null}
            </div>
            <div className="num flex flex-wrap items-center gap-2.5 text-muted">
              {monitorJob?.last_success_at ? (
                <span>上次成功：{formatDateTime(monitorJob.last_success_at)}</span>
              ) : null}
              {monitorJob?.next_planned_run_at ? (
                <span>下次计划：{formatDateTime(monitorJob.next_planned_run_at)}</span>
              ) : null}
              {sysStatus.latency_sla.within_60s_pct != null ? (
                <span className="text-inkSoft">
                  ≤60s 达标率 {sysStatus.latency_sla.within_60s_pct.toFixed(0)}%
                </span>
              ) : null}
            </div>
          </div>

          {isOutageOrStale ? (
            <Notice
              tone="warn"
              title={
                coverageStatus === "DATA_OUTAGE"
                  ? "行情源全部不可用（DATA_OUTAGE）：当前「0 条活跃信号」不代表市场无风险"
                  : "监控巡检心跳已超时：请勿将历史静态快照视为实时无风险"
              }
            >
              <div className="flex flex-wrap items-center gap-1.5 text-micro">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                <span>
                  {monitorJob?.stale_reason_zh ||
                    coverageSummaryZh ||
                    "可点击右上角「立即多市场巡检」或检查后台 worker 进程与上游行情网关状态。"}
                </span>
              </div>
            </Notice>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-4 py-2.5">
        <SegmentedTabs<"events" | "deliveries">
          ariaLabel="切换实时监控信号流与统一推送台账"
          size="sm"
          value={subTab}
          onChange={setSubTab}
          items={[
            {
              id: "events",
              label: "信号事件流",
              icon: <ShieldAlert className="h-3.5 w-3.5" aria-hidden />,
              badge: events.length || null,
            },
            {
              id: "deliveries",
              label: "统一推送记录",
              icon: <Send className="h-3.5 w-3.5" aria-hidden />,
              badge: deliveries.length || null,
            },
          ]}
        />

        {subTab === "events" ? (
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="按紧急级别筛选">
            {(["ALL", "L1", "L2", "L3"] as const).map((lvl) => {
              const active = levelFilter === lvl;
              return (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setLevelFilter(lvl)}
                  className={`rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast ${
                    active
                      ? "border-accent bg-accent/15 text-accentStrong"
                      : "border-line bg-surface text-muted hover:text-ink"
                  }`}
                >
                  {lvl === "ALL" ? "全部级别" : lvl}
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      {subTab === "events" ? (
        <div>
          {eventsLoading ? (
            <LoadingBlock label="正在读取实时监控信号生命周期…" rows={4} />
          ) : eventsError ? (
            <ErrorBlock
              title="无法加载实时监控事件"
              message={eventsError}
              onRetry={() => void loadEvents(levelFilter)}
            />
          ) : events.length === 0 ? (
            <EmptyBlock
              title="暂无监控信号记录"
              description="可点击右上角「立即多市场巡检」执行一次跨 A股/港股/美股/加密资产实时扫描，或在服务端运行独立 monitor 常驻进程。"
              action={
                <Button
                  size="sm"
                  variant="primary"
                  loading={scanning}
                  onClick={handleScanNow}
                  icon={<Activity className="h-3.5 w-3.5" />}
                >
                  立即多市场巡检
                </Button>
              }
            />
          ) : (
            <ul className="divide-y divide-line">
              {events.map((ev) => {
                const ccy = ev.currency || inferCurrencyFromSymbol(ev.symbol);
                const dirMeta = DIRECTION_LABEL[ev.direction] || {
                  text: ev.direction,
                  tone: "neutral" as const,
                };
                const stMeta = STATE_META[ev.state] || {
                  text: ev.state,
                  tone: "neutral" as const,
                };
                const qualMeta = ev.data_quality ? QUALITY_META[ev.data_quality] : null;
                const detailHref = ev.detail_url || `/stock/${encodeURIComponent(ev.symbol)}`;
                const slaOk =
                  ev.confirm_to_handoff_ms != null ? ev.confirm_to_handoff_ms <= 60_000 : null;

                return (
                  <li
                    key={ev.id}
                    className="space-y-2.5 px-4 py-3.5 transition-colors duration-fast hover:bg-accent/[0.025]"
                  >
                    {/* Top Identity & Lifecycle Row */}
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone={LEVEL_TONE[ev.level] || "neutral"}>{ev.level}</Badge>
                          <Link
                            href={detailHref}
                            className="num text-body font-bold text-ink hover:text-accentStrong"
                          >
                            {ev.symbol}
                          </Link>
                          <Pill tone="neutral">{MARKET_LABEL[ev.market] || ev.market}</Pill>
                          <Pill tone={dirMeta.tone}>{dirMeta.text}</Pill>
                          <Pill tone={stMeta.tone}>{stMeta.text}</Pill>
                          {ev.signal_tier === "FORMAL" ? (
                            <Pill tone="positive">正式已验真策略信号</Pill>
                          ) : ev.signal_tier === "PROTECTIVE_RISK" ? (
                            <Pill tone="negative">风控防守信号</Pill>
                          ) : (
                            <Pill tone="caution">研究候选 · 非自动实盘</Pill>
                          )}
                          <span className="rounded-pill border border-line bg-surface px-2 py-0.5 text-nano font-medium text-muted">
                            第 {ev.episode_id} 轮 · {CATEGORY_LABEL[ev.category] || ev.category}
                          </span>
                        </div>
                        <div className="text-label font-semibold text-ink">{ev.title}</div>
                      </div>

                      <div className="flex shrink-0 flex-col items-end gap-1">
                        <div className="num text-body font-bold text-ink">
                          {ev.trigger_price != null ? fmtMoney(ev.trigger_price, 2, ccy) : "—"}
                        </div>
                        <Link
                          href={detailHref}
                          className="inline-flex items-center gap-0.5 text-micro font-medium text-accentStrong hover:underline"
                        >
                          查看标的详情
                          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                        </Link>
                      </div>
                    </div>

                    {/* Basis & Strategy */}
                    <div className="rounded-subcard border border-line/70 bg-panelAlt/55 px-3 py-2 text-micro text-inkSoft">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-nano text-muted">
                        <span>
                          策略：<strong className="font-medium text-ink">{ev.strategy_name}</strong>
                        </span>
                        <span>·</span>
                        <span className="num">触发确认：{formatDateTime(ev.confirmed_ts) || "—"}</span>
                        {ev.valid_until ? (
                          <>
                            <span>·</span>
                            <span className="num">有效期至：{ev.valid_until}</span>
                          </>
                        ) : null}
                      </div>
                      <p className="mt-1 leading-relaxed text-ink">{ev.trigger_basis}</p>
                    </div>

                    {/* Structured Formal Alert Parameters Grid */}
                    {(ev.entry_low != null ||
                      ev.stop_loss != null ||
                      ev.target_1 != null ||
                      ev.risk_reward_ratio != null ||
                      ev.risk_budget_pct != null) && (
                      <div className="num grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
                        <div className="rounded-control border border-line/60 bg-surface/70 px-2.5 py-1.5">
                          <div className="text-nano text-muted">参考入场区间</div>
                          <div className="text-micro font-semibold text-ink">
                            {ev.entry_low != null && ev.entry_high != null
                              ? `${fmtMoney(ev.entry_low, 2, ccy)} – ${fmtMoney(ev.entry_high, 2, ccy)}`
                              : ev.trigger_price != null
                                ? fmtMoney(ev.trigger_price, 2, ccy)
                                : "—"}
                          </div>
                        </div>
                        <div className="rounded-control border border-line/60 bg-surface/70 px-2.5 py-1.5">
                          <div className="text-nano text-muted">止损参考位</div>
                          <div className="text-micro font-semibold text-negative">
                            {ev.stop_loss != null ? fmtMoney(ev.stop_loss, 2, ccy) : "—"}
                          </div>
                        </div>
                        <div className="rounded-control border border-line/60 bg-surface/70 px-2.5 py-1.5">
                          <div className="text-nano text-muted">止盈目标 T1 / T2</div>
                          <div className="text-micro font-semibold text-positive">
                            {ev.target_1 != null ? fmtMoney(ev.target_1, 2, ccy) : "—"}
                            {ev.target_2 != null ? ` / ${fmtMoney(ev.target_2, 2, ccy)}` : ""}
                          </div>
                        </div>
                        <div className="rounded-control border border-line/60 bg-surface/70 px-2.5 py-1.5">
                          <div className="text-nano text-muted">预计风险收益比</div>
                          <div className="text-micro font-semibold text-ink">
                            {ev.risk_reward_ratio != null ? `${ev.risk_reward_ratio.toFixed(2)} : 1` : "—"}
                          </div>
                        </div>
                        <div className="rounded-control border border-line/60 bg-surface/70 px-2.5 py-1.5">
                          <div className="text-nano text-muted">建议风险预算</div>
                          <div className="text-micro font-semibold text-ink">
                            {ev.risk_budget_pct != null ? `${ev.risk_budget_pct.toFixed(2)}% 净值` : "—"}
                          </div>
                        </div>
                      </div>
                    )}

                    {/* Invalidation Condition, Historical Stats & Risk Note */}
                    <div className="space-y-1 text-micro">
                      {ev.invalidation_condition ? (
                        <div className="text-inkSoft">
                          <span className="font-medium text-ink">失效条件：</span>
                          {ev.invalidation_condition}
                        </div>
                      ) : null}
                      {ev.invalidation_reason ? (
                        <Notice tone="warn">
                          <span className="text-micro">
                            已于 {formatDateTime(ev.invalidated_at) || "—"} 闭环：{ev.invalidation_reason}
                          </span>
                        </Notice>
                      ) : null}
                      {ev.risk_note ? (
                        <div className="text-muted">
                          <span className="font-medium text-inkSoft">风险说明：</span>
                          {ev.risk_note}
                        </div>
                      ) : null}
                    </div>

                    {/* Provenance, Historical Stats & End-to-End Latency Strip */}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/50 pt-2 text-nano text-muted">
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                        <span>来源：{ev.data_source || "gateway"}</span>
                        {qualMeta ? <Pill tone={qualMeta.tone}>{qualMeta.text}</Pill> : null}
                        <span className="num">行情延迟：{fmtDelay(ev.data_delay_seconds)}</span>
                        {ev.historical_stats &&
                        (ev.historical_stats.win_rate_pct != null || ev.historical_stats.brier_score != null) ? (
                          <span className="num text-inkSoft">
                            历史表现：
                            {ev.historical_stats.win_rate_pct != null
                              ? `胜率 ${ev.historical_stats.win_rate_pct.toFixed(1)}%`
                              : "样本累积中"}
                            {ev.historical_stats.settled != null
                              ? ` (${ev.historical_stats.settled}笔)`
                              : ""}
                            {ev.historical_stats.brier_score != null
                              ? ` · 校准误差 ${ev.historical_stats.brier_score.toFixed(3)}`
                              : ""}
                          </span>
                        ) : null}
                      </div>

                      <div className="num flex flex-wrap items-center gap-1.5">
                        <Clock className="h-3 w-3 text-muted" aria-hidden />
                        <span>确认→提交 {fmtLatency(ev.confirm_to_handoff_ms)}</span>
                        {ev.confirm_to_sent_ms != null ? (
                          <span>· 确认→送达 {fmtLatency(ev.confirm_to_sent_ms)}</span>
                        ) : null}
                        {slaOk !== null ? (
                          <Pill tone={slaOk ? "positive" : "caution"}>
                            {slaOk ? "≤60s 及时送达" : "送达偏慢 (>60s)"}
                          </Pill>
                        ) : null}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : (
        <div>
          {delivLoading ? (
            <LoadingBlock label="正在加载消息推送记录…" rows={4} />
          ) : delivError ? (
            <ErrorBlock
              title="无法加载推送记录"
              message={delivError}
              onRetry={() => void loadDeliveriesAndStatus()}
            />
          ) : deliveries.length === 0 ? (
            <EmptyBlock
              title="暂无通知推送记录"
              description="价格/均线提醒、买卖计划、持仓风控与系统异常都会统一记录在此，发送前先落盘留痕。"
            />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>时间</Th>
                  <Th>级别/类别</Th>
                  <Th>标的与标题</Th>
                  <Th>渠道/目标</Th>
                  <Th>投递阶段</Th>
                  <Th align="right">确认→提交</Th>
                  <Th>回执 / 错误详情</Th>
                </tr>
              </thead>
              <tbody>
                {deliveries.map((d) => {
                  const stageKey = d.delivery_stage || d.status;
                  return (
                    <tr key={d.id} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                      <Td className="num whitespace-nowrap text-micro text-muted">
                        {formatDateTime(d.sent_at || d.handed_ts) || "—"}
                      </Td>
                      <Td className="whitespace-nowrap">
                        <div className="flex items-center gap-1">
                          <Badge tone={LEVEL_TONE[d.level] || "neutral"}>{d.level}</Badge>
                          <span className="text-micro text-inkSoft">
                            {CATEGORY_LABEL[d.event_category] || d.event_category}
                          </span>
                        </div>
                      </Td>
                      <Td className="max-w-[16rem]">
                        <div className="num text-micro font-semibold text-ink">{d.symbol}</div>
                        <div className="truncate text-nano text-muted" title={d.title}>
                          {d.title}
                        </div>
                      </Td>
                      <Td className="whitespace-nowrap text-micro">
                        <div className="font-medium text-ink">
                          {CHANNEL_LABEL[d.channel] || d.channel}
                          {d.provider && d.provider !== d.channel ? ` (${d.provider})` : ""}
                        </div>
                        <div className="text-nano text-muted">{d.target_masked || "—"}</div>
                      </Td>
                      <Td className="whitespace-nowrap">
                        <Pill tone={deliveryTone(stageKey)}>
                          {d.delivery_stage_label_zh || deliveryLabel(stageKey)}
                        </Pill>
                      </Td>
                      <Td align="right" className="num whitespace-nowrap text-micro text-inkSoft">
                        {fmtLatency(d.confirm_to_handoff_ms)}
                      </Td>
                      <Td className="max-w-[14rem] text-nano text-muted">
                        {d.status === "SENT" ? (
                          <span className="num text-positive" title={d.provider_message_id || ""}>
                            {d.provider_message_id
                              ? `回执: ${d.provider_message_id.slice(0, 18)}`
                              : `耗时 ${fmtLatency(d.latency_ms)}`}
                          </span>
                        ) : (
                          <span className="line-clamp-2" title={d.error_detail || ""}>
                            {d.error_detail || "—"}
                          </span>
                        )}
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 px-4 py-2 text-nano text-muted">
        <span className="inline-flex items-center gap-1">
          <Bell className="h-3 w-3" aria-hidden />
          支持通道：邮件提醒、微信推送（PushPlus）、Telegram、Bark (iOS)、Discord 及自定义推送。
        </span>
        <Link href="/settings" className="text-accentStrong hover:underline">
          前往系统设置查看通道与巡检状态 →
        </Link>
      </div>
    </Card>
  );
}

function PublicShadowMonitorPanel() {
  const { toast } = useToast();
  const { canMutate } = useViewer();
  const [levelFilter, setLevelFilter] = useState<"ALL" | "L1" | "L2" | "L3">("ALL");
  const [feed, setFeed] = useState<EngineShadowMonitorFeedResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);

  const loadFeed = useCallback(async (lvl: "ALL" | "L1" | "L2" | "L3") => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchShadowMonitorFeed({ level: lvl });
      setFeed(res);
    } catch (e) {
      setError((e as ApiError).message || "读取盘中异动与影子信号流失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadFeed(levelFilter);
  }, [levelFilter, loadFeed]);

  const handleScanAndStep = async () => {
    setScanning(true);
    try {
      if (canMutate) {
        const tick = await triggerAutopilotCronTick({
          mode: "autopilot",
          dispatch_email: true,
        });
        await loadFeed(levelFilter);
        toast({
          tone: tick.ok ? "success" : "warn",
          title: "跨市场影子盘巡检已同步刷新",
          description: tick.summary_plain_zh,
        });
      } else {
        await loadFeed(levelFilter);
        toast({
          tone: "success",
          title: "已同步最新盘中异动与风控流",
        });
      }
    } catch (e) {
      toast({
        tone: "danger",
        title: "巡检刷新失败",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setScanning(false);
    }
  };

  const counts = feed?.active_counts || { L1: 0, L2: 0, L3: 0 };

  return (
    <Card>
      <div data-testid="shadow-monitor-panel">
        <CardHeader
          className={CARD_HEAD}
          icon={<Radar className="h-4 w-4" aria-hidden />}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>跨市场盘中异动与自动影子盘监控</span>
              <Pill tone={counts.L1 > 0 ? "negative" : "neutral"}>风控退出 {counts.L1}</Pill>
              <Pill tone={counts.L2 > 0 ? "caution" : "neutral"}>调仓机会 {counts.L2}</Pill>
              <Pill tone="neutral">盘中观察 {counts.L3}</Pill>
            </span>
          }
          description={
            feed?.headline_plain_zh ||
            "汇总跨市场自动影子盘的最新止损退出、买卖调仓机会与放量跳空异动，免登录即可实时查看。"
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void loadFeed(levelFilter)}
              >
                刷新
              </Button>
              <Button
                size="sm"
                variant="primary"
                loading={scanning}
                icon={<Activity className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleScanAndStep()}
              >
                立即推演并巡检
              </Button>
            </div>
          }
        />

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-4 py-2.5">
          <SegmentedTabs<"ALL" | "L1" | "L2" | "L3">
            ariaLabel="按提醒类型筛选盘中监控流"
            size="sm"
            value={levelFilter}
            onChange={setLevelFilter}
            items={[
              { id: "ALL", label: "全部动态" },
              { id: "L1", label: `风控退出 (${counts.L1})` },
              { id: "L2", label: `调仓机会 (${counts.L2})` },
              { id: "L3", label: `量价观察 (${counts.L3})` },
            ]}
          />
          {feed?.email_channel ? (
            <span className="text-nano text-muted">
              邮件通知：
              {feed.email_channel.configured
                ? `${feed.email_channel.priority_label_zh || "邮件提醒"} 已就绪`
                : "待绑定收件邮箱"}
            </span>
          ) : null}
        </div>

        <div className="p-4">
          {loading && !feed ? (
            <LoadingBlock label="正在加载跨市场影子信号与量价异动流…" rows={4} />
          ) : error && !feed ? (
            <ErrorBlock title="监控流加载失败" message={error} onRetry={() => void loadFeed(levelFilter)} />
          ) : !feed || feed.items.length === 0 ? (
            <EmptyBlock
              title="当前筛选下暂无活跃提醒或异动"
              description="点击右上角「立即推演并巡检」，系统将对跨市场影子组合与核心标的执行最新行情扫描。"
              action={
                <Button size="sm" variant="primary" loading={scanning} onClick={() => void handleScanAndStep()}>
                  立即推演并巡检
                </Button>
              }
            />
          ) : (
            <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
              {feed.items.map((it) => {
                const lvlTone = LEVEL_TONE[it.level] || "neutral";
                const ccy = inferCurrencyFromSymbol(it.symbol);
                return (
                  <div
                    key={it.event_id}
                    className="rounded-subcard border border-line bg-panelSolid p-3 transition-colors hover:border-accent/40"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Pill tone={lvlTone}>{it.level}</Pill>
                        <Link
                          href={`/stock/${encodeURIComponent(it.symbol)}`}
                          className="num inline-flex items-center gap-0.5 text-body font-bold text-ink hover:text-accentStrong hover:underline"
                        >
                          <span>{it.symbol}</span>
                          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                        </Link>
                        <Badge tone="neutral">{MARKET_LABEL[it.market] || it.market}</Badge>
                      </div>
                      <span className="num text-nano text-muted">{it.bar_date || "最新"}</span>
                    </div>

                    <div className="mt-1.5 text-label font-semibold text-ink">{it.title_zh}</div>
                    <p className="mt-1 line-clamp-2 text-micro leading-relaxed text-inkSoft">
                      {it.reason_zh}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-1.5 text-nano text-muted">
                      <span>{it.category_zh}</span>
                      <span className="num">
                        {it.trigger_price != null ? `参考价 ${fmtMoney(it.trigger_price, 2, ccy)}` : ""}
                        {it.stop_loss != null ? ` · 止损 ${fmtMoney(it.stop_loss, 2, ccy)}` : ""}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

