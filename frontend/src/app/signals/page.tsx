"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  BarChart3,
  BellPlus,
  BellRing,
  Compass,
  FileText,
  Radar,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { useViewer } from "@/lib/viewer";
import {
  Button,
  LoadingBlock,
  Pill,
  SegmentedTabs,
  formatDateTime,
} from "@/components/ui";
import { MotionPanel } from "@/components/motion";
import {
  SIGNAL_TABS,
  clampPage,
  matchesSignalScope,
  resolvePrimarySignalTab,
  resolveSignalScope,
  signalScopeToParam,
  type PrimarySignalTab,
  type SignalDetailInterval,
  type SignalDirectionFilter,
  type SignalMarketFilter,
  type SignalScope,
  type SignalStatusFilter,
} from "@/features/signals/signalTabs";
import { SignalStatsCards } from "@/features/signals/SignalStatsCards";
import { SignalLedgerList } from "@/features/signals/SignalLedgerList";
import { SignalDetailPanel } from "@/features/signals/SignalDetailPanel";
import {
  SIGNAL_LEDGER_LIMIT,
  deriveOverviewStats,
  deriveStrategyOptions,
  filterSignalsByDirection,
  resolveNotificationChannelState,
  useAutopilotStatus,
  useSignalBars,
  useSignalHealth,
  useSignalLedger,
  useSignalOverview,
  useSignalQuote,
} from "@/features/signals/useSignalCenterData";
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";

const DailyReportCenter = dynamic(
  () => import("@/components/DailyReportCenter").then((m) => m.DailyReportCenter),
  { ssr: false, loading: () => <LoadingBlock label="正在加载今日实战早晚报…" rows={4} /> },
);
const WeeklyDigestCard = dynamic(
  () => import("@/components/WeeklyDigestCard").then((m) => m.WeeklyDigestCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载每周复盘归因周报…" rows={4} /> },
);
const RealtimeMonitorPanel = dynamic(
  () => import("@/components/RealtimeMonitorPanel").then((m) => m.RealtimeMonitorPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载盘中异动与风控流…" rows={4} /> },
);
const UnifiedSignalHubPanel = dynamic(
  () => import("@/components/UnifiedSignalHubPanel").then((m) => m.UnifiedSignalHubPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载主题分组信号扫描…" rows={4} /> },
);
const PriceAlertRulesPanel = dynamic(
  () => import("@/features/signals/PriceAlertRulesPanel").then((m) => m.PriceAlertRulesPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载价格与均线预警规则…" rows={4} /> },
);
const SignalValidationBoard = dynamic(
  () => import("@/features/signals/SignalValidationBoard").then((m) => m.SignalValidationBoard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载历史验证与校准看板…" rows={5} /> },
);

const TAB_ICONS: Record<PrimarySignalTab, React.ReactNode> = {
  opportunities: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
  brief: <FileText className="h-3.5 w-3.5" aria-hidden />,
  monitor: <Radar className="h-3.5 w-3.5" aria-hidden />,
  ledger: <BarChart3 className="h-3.5 w-3.5" aria-hidden />,
};

function replaceSignalsUrl(params: URLSearchParams) {
  if (typeof window === "undefined") return;
  const qs = params.toString();
  const nextUrl = qs ? `/signals?${qs}` : "/signals";
  window.history.replaceState(window.history.state, "", nextUrl);
}

function SignalCenterContent() {
  const searchParams = useSearchParams();
  const { ready, canAccessPrivate } = useViewer();

  const urlTabRaw = searchParams.get("tab");
  const urlReportRaw = searchParams.get("report");
  const urlScopeRaw = searchParams.get("scope");
  const urlSubRaw = searchParams.get("sub");
  const isRiskDeepLink = (urlTabRaw || "").trim().toLowerCase() === "risk";

  const [tab, setTab] = useState<PrimarySignalTab>(() =>
    resolvePrimarySignalTab(urlTabRaw, urlReportRaw),
  );
  const [scope, setScope] = useState<SignalScope>(() => resolveSignalScope(urlTabRaw, urlScopeRaw));
  const [reportMode, setReportMode] = useState<"daily" | "weekly">(
    urlTabRaw === "weekly" || urlReportRaw === "weekly" ? "weekly" : "daily",
  );
  const [monitorMode, setMonitorMode] = useState<"feed" | "hub" | "rules">(
    urlTabRaw === "hub" ? "hub" : urlSubRaw === "rules" ? "rules" : "feed",
  );
  const [ledgerRefreshKey, setLedgerRefreshKey] = useState(0);

  // 列表筛选（市场/方向/状态/来源策略），全部落在后端真实字段上
  const [marketFilter, setMarketFilter] = useState<SignalMarketFilter>("ALL");
  const [directionFilter, setDirectionFilter] = useState<SignalDirectionFilter>("ALL");
  const [statusFilter, setStatusFilter] = useState<SignalStatusFilter>("ACTIVE_OR_NEW");
  const [deploymentFilter, setDeploymentFilter] = useState<number | null>(null);
  const [pageSize, setPageSize] = useState<number>(10);
  const [pageState, setPageState] = useState<number>(1);
  const [selectedUid, setSelectedUid] = useState<string | null>(null);
  const [detailInterval, setDetailInterval] = useState<SignalDetailInterval>("1d");

  /* ------------------------------ 数据层 ------------------------------ */

  const overview = useSignalOverview();
  const ledger = useSignalLedger({
    scope,
    market: marketFilter,
    status: statusFilter,
    deploymentId: deploymentFilter,
  });
  const autopilot = useAutopilotStatus();
  const health = useSignalHealth();
  const notification = useMemo(
    () =>
      resolveNotificationChannelState(
        health.data?.subsystems_v2?.notification_channels,
        health.errorMessage,
      ),
    [health.data, health.errorMessage],
  );

  const stats = useMemo(() => deriveOverviewStats(overview.data), [overview.data]);
  const strategyOptions = useMemo(
    () => deriveStrategyOptions(overview.data?.items),
    [overview.data],
  );

  const rawItems = useMemo(
    () => (Array.isArray(ledger.data?.items) ? ledger.data!.items : []),
    [ledger.data],
  );

  // 口径二次校验：风险提醒必须落在后端真实 action=RISK_STOP 上，正式/研究观察不得被前端改写。
  const scopedItems = useMemo(
    () =>
      rawItems.filter((item) =>
        matchesSignalScope(item.classification, item.action, scope),
      ),
    [rawItems, scope],
  );

  const filteredItems = useMemo(
    () => filterSignalsByDirection(scopedItems, directionFilter),
    [scopedItems, directionFilter],
  );

  const total = filteredItems.length;
  const page = clampPage(pageState, pageSize, total);
  const pagedItems = useMemo(
    () => filteredItems.slice((page - 1) * pageSize, page * pageSize),
    [filteredItems, page, pageSize],
  );

  const selected = useMemo(() => {
    if (pagedItems.length === 0) return filteredItems[0] || null;
    const hit = pagedItems.find((item) => item.signal_uid === selectedUid);
    return hit || pagedItems[0] || null;
  }, [filteredItems, pagedItems, selectedUid]);

  const quote = useSignalQuote(selected?.symbol ?? null);
  const bars = useSignalBars(selected?.symbol ?? null, detailInterval);

  const truncated = rawItems.length >= SIGNAL_LEDGER_LIMIT;

  /* ------------------------------ URL 同步 ---------------------------- */

  const syncUrl = useCallback(
    (
      nextTab: PrimarySignalTab,
      nextScope: SignalScope,
      opts?: { report?: "daily" | "weekly"; sub?: "feed" | "hub" | "rules" },
    ) => {
      const params = new URLSearchParams();
      params.set("tab", nextTab);
      const scopeParam = signalScopeToParam(nextScope);
      if (nextTab === "opportunities" && scopeParam) {
        params.set("scope", scopeParam);
      }
      if (nextTab === "brief" && opts?.report === "weekly") {
        params.set("report", "weekly");
      }
      if (nextTab === "monitor" && opts?.sub && opts.sub !== "feed") {
        params.set("sub", opts.sub);
      }
      replaceSignalsUrl(params);
    },
    [],
  );

  const switchTab = useCallback(
    (next: PrimarySignalTab) => {
      setTab(next);
      syncUrl(next, scope, {
        report: next === "brief" ? reportMode : undefined,
        sub: next === "monitor" ? monitorMode : undefined,
      });
    },
    [monitorMode, reportMode, scope, syncUrl],
  );

  const changeScope = useCallback(
    (next: SignalScope) => {
      const nextTab: PrimarySignalTab = "opportunities";
      setScope(next);
      setTab(nextTab);
      setPageState(1);
      syncUrl(nextTab, next);
    },
    [syncUrl],
  );

  const handleReportModeChange = useCallback(
    (next: "daily" | "weekly") => {
      setReportMode(next);
      syncUrl("brief", scope, { report: next });
    },
    [scope, syncUrl],
  );

  const handleMonitorModeChange = useCallback(
    (next: "feed" | "hub" | "rules") => {
      setMonitorMode(next);
      syncUrl("monitor", scope, { sub: next });
    },
    [scope, syncUrl],
  );

  useEffect(() => {
    setTab(resolvePrimarySignalTab(urlTabRaw, urlReportRaw));
    setScope(resolveSignalScope(urlTabRaw, urlScopeRaw));
    if (urlTabRaw === "weekly" || urlReportRaw === "weekly") {
      setReportMode("weekly");
    } else if (urlTabRaw === "brief") {
      setReportMode("daily");
    }
    if (urlTabRaw === "hub" || urlSubRaw === "hub") {
      setMonitorMode("hub");
    } else if (urlSubRaw === "rules") {
      setMonitorMode("rules");
    } else if (urlTabRaw === "monitor" || urlTabRaw === "alerts" || urlTabRaw === "risk") {
      setMonitorMode("feed");
    }
  }, [urlTabRaw, urlReportRaw, urlScopeRaw, urlSubRaw]);

  useEffect(() => {
    setPageState(1);
  }, [scope, marketFilter, directionFilter, statusFilter, deploymentFilter, pageSize]);

  const refreshAll = useCallback(async () => {
    setLedgerRefreshKey((k) => k + 1);
    await Promise.all([ledger.refetch(), overview.refetch(), autopilot.refetch()]);
  }, [autopilot, ledger, overview]);

  /* ------------------------------ 顶部状态 ---------------------------- */

  const watermark = autopilot.data?.latest_watermark_date || null;
  const dataStatus = autopilot.errorMessage
    ? { label: "影子盘状态不可用", tone: "caution" as const }
    : ledger.loading && !ledger.data
      ? { label: "正在读取信号账本", tone: "neutral" as const }
      : ledger.errorMessage
        ? { label: "信号账本读取失败", tone: "negative" as const }
        : watermark
          ? { label: `账本已评估至 ${watermark}`, tone: "positive" as const }
          : { label: "实时信号账本已连接", tone: "neutral" as const };

  const refreshedAt = autopilot.data?.last_evaluated_at
    ? formatDateTime(autopilot.data.last_evaluated_at)
    : null;

  const refreshing = ledger.refreshing || autopilot.refreshing;

  return (
    <div className="space-y-3.5">
      {/* 标题行：标题 + 真实数据状态 + 更新时间 + 刷新 */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">信号与提醒</h1>
          <Pill tone={dataStatus.tone}>{dataStatus.label}</Pill>
          <span className="text-nano text-muted">
            正式信号与研究观察分账登记 · 邮件状态按真实回执显示
          </span>
        </div>
        <div className="flex items-center gap-2">
          <span className="num text-nano text-muted">
            {refreshedAt ? `影子盘评估 ${refreshedAt}` : "影子盘评估时间未知"}
          </span>
          <Button href="/trading" variant="ghost" size="sm">
            前往模拟盘 ›
          </Button>
          <button
            type="button"
            onClick={() => void refreshAll()}
            disabled={refreshing}
            aria-label="刷新信号账本与影子盘状态"
            title="重新拉取真实信号账本、统计与邮件通道状态"
            className={clsx(
              "pressable flex h-8 w-8 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong",
              refreshing && "opacity-60",
            )}
          >
            <RefreshCw className={clsx("h-4 w-4", refreshing && "qp-spinner")} aria-hidden />
          </button>
        </div>
      </div>

      {/* 顶部四类真实计数 */}
      <SignalStatsCards
        formalActive={stats?.formalActive ?? null}
        researchActive={stats?.researchActive ?? null}
        formalNew={stats?.formalNew ?? null}
        researchNew={stats?.researchNew ?? null}
        riskActive={stats?.riskActive ?? null}
        guardianBlocked={stats?.guardianBlocked ?? null}
        virtualTrades={autopilot.data?.total_virtual_trades ?? null}
        rejectedOrders={autopilot.data?.rejected_orders_count ?? null}
        latestWatermarkDate={watermark}
        truncated={stats?.truncated ?? false}
        loading={overview.loading && !overview.data}
        ledgerError={overview.errorMessage}
        autopilotError={autopilot.errorMessage}
        notification={notification}
        scope={scope}
        onSelectScope={changeScope}
      />

      {/* 列表视图：中左 60% 列表 / 右 40% 详情；其余页签全宽 */}
      <div
        className={clsx(
          "grid min-w-0 grid-cols-1 gap-3.5 xl:items-start",
          tab === "opportunities"
            ? "xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]"
            : "xl:grid-cols-1",
        )}
      >
        <section
          data-design-region="信号列表"
          aria-label="信号列表"
          className="glass-card flex min-w-0 flex-col overflow-hidden p-0"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/80 px-3.5 pt-1">
            <SegmentedTabs<PrimarySignalTab>
              ariaLabel="信号中心分类"
              variant="underline"
              value={tab}
              onChange={switchTab}
              items={SIGNAL_TABS.map((item) => ({
                id: item.id,
                label: item.label,
                icon: TAB_ICONS[item.id],
              }))}
            />
            {tab === "opportunities" ? (
              <span className="pb-1 text-nano text-muted">点列表任一行看右侧详情</span>
            ) : null}
          </div>

          <MotionPanel panelKey={tab} className="flex min-h-0 flex-1 flex-col">
            {tab === "opportunities" ? (
              <SignalLedgerList
                items={pagedItems}
                total={total}
                loading={ledger.loading && !ledger.data}
                refreshing={ledger.refreshing}
                error={ledger.errorMessage}
                onRetry={() => void refreshAll()}
                scope={scope}
                onScopeChange={changeScope}
                market={marketFilter}
                onMarketChange={(next) => {
                  setMarketFilter(next);
                  setPageState(1);
                }}
                direction={directionFilter}
                onDirectionChange={(next) => {
                  setDirectionFilter(next);
                  setPageState(1);
                }}
                status={statusFilter}
                onStatusChange={(next) => {
                  setStatusFilter(next);
                  setPageState(1);
                }}
                deploymentId={deploymentFilter}
                onDeploymentChange={(next) => {
                  setDeploymentFilter(next);
                  setPageState(1);
                }}
                strategyOptions={strategyOptions}
                page={page}
                pageSize={pageSize}
                onPageChange={setPageState}
                onPageSizeChange={setPageSize}
                selectedUid={selected?.signal_uid ?? null}
                onSelect={(signal) => setSelectedUid(signal.signal_uid)}
                truncated={truncated}
                updatedAt={watermark}
              />
            ) : null}

            {tab === "brief" ? (
              <div className="space-y-3 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <SegmentedTabs<"daily" | "weekly">
                    ariaLabel="切换今日早晚报与每周复盘周报"
                    size="sm"
                    value={reportMode}
                    onChange={handleReportModeChange}
                    items={[
                      { id: "daily", label: "每日实战早晚报" },
                      { id: "weekly", label: "每周复盘归因周报" },
                    ]}
                  />
                  <span className="text-nano text-muted">
                    弱势市况明确提示「管住手」· 站内每日自动生成
                  </span>
                </div>
                {reportMode === "weekly" ? <WeeklyDigestCard /> : <DailyReportCenter />}
              </div>
            ) : null}

            {tab === "monitor" ? (
              <div className="space-y-3 p-3.5">
                {isRiskDeepLink ? (
                  <div
                    data-testid="signals-risk-focus-banner"
                    role="status"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-caution/45 bg-cautionSoft/40 px-3.5 py-2.5 text-micro text-ink"
                  >
                    <span>
                      <strong>已定位至风控提醒与盘中异动监控</strong> · 优先展示止损、回撤红线及极端波动风险事件。
                    </span>
                    <Button size="sm" variant="secondary" href="/trading?tab=portfolio_risk">
                      查看组合风控压测 →
                    </Button>
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <SegmentedTabs<"feed" | "hub" | "rules">
                    ariaLabel="切换盘中实时异动流、主题分组扫描与价格均线预警规则"
                    size="sm"
                    value={monitorMode}
                    onChange={handleMonitorModeChange}
                    items={[
                      {
                        id: "feed",
                        label: "盘中实时异动与风控流",
                        icon: <BellRing className="h-3.5 w-3.5" aria-hidden />,
                      },
                      {
                        id: "hub",
                        label: "主题分组实战信号扫描",
                        icon: <Compass className="h-3.5 w-3.5" aria-hidden />,
                      },
                      {
                        id: "rules",
                        label: "价格与均线预警规则",
                        icon: <BellPlus className="h-3.5 w-3.5" aria-hidden />,
                      },
                    ]}
                  />
                </div>

                {monitorMode === "hub" ? (
                  <UnifiedSignalHubPanel />
                ) : monitorMode === "rules" ? (
                  <PriceAlertRulesPanel canAccessPrivate={canAccessPrivate} ready={ready} />
                ) : (
                  <RealtimeMonitorPanel />
                )}
              </div>
            ) : null}

            {tab === "ledger" ? (
              <div className="space-y-3 p-3.5">
                <SignalValidationBoard refreshKey={ledgerRefreshKey} />
              </div>
            ) : null}
          </MotionPanel>
        </section>

        {tab === "opportunities" ? (
          <section
            data-design-region="信号详情"
            aria-label="信号详情"
            className="glass-card flex min-w-0 flex-col overflow-hidden p-0"
          >
            <SignalDetailPanel
              signal={selected}
              quote={quote}
              bars={bars}
              interval={detailInterval}
              onIntervalChange={setDetailInterval}
              emailStatus={autopilot.data?.email_status ?? null}
              canAccessPrivate={canAccessPrivate}
            />
          </section>
        ) : null}
      </div>

      {/* 第二屏：保留既有「多策略共识焦点」能力，不占用设计稿首屏 */}
      {tab === "opportunities" ? (
        <ShadowAlphaArenaPanel compactConsensusOnly refreshKey={ledgerRefreshKey} />
      ) : null}
    </div>
  );
}

export default function SignalCenterPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">信号与提醒</h1>
          </div>
          <LoadingBlock label="正在加载信号与交易机会中心…" rows={4} />
        </div>
      }
    >
      <SignalCenterContent />
    </Suspense>
  );
}
