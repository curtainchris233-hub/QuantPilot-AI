"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  BarChart3,
  BellPlus,
  BellRing,
  Compass,
  FileText,
  Pause,
  Play,
  Radar,
  RefreshCw,
  Scale,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  checkPriceAlerts,
  deletePriceAlert,
  fetchPriceAlerts,
  fetchSignalCalibration,
  updatePriceAlert,
  type PriceAlertItem,
  type PriceAlertsListResponse,
  type SignalCalibrationReportResponse,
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
  Pill,
  SegmentedTabs,
  formatDateTime,
  fmtMoney,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import {
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  MotionPanel,
  useToast,
} from "@/components/motion";
import {
  SIGNAL_TABS,
  clampPage,
  matchesSignalScope,
  resolvePrimarySignalTab,
  resolveSignalScope,
  signalScopeToParam,
  type PrimarySignalTab,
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
  useAutopilotStatus,
  useSignalLedger,
  useSignalOverview,
  useSignalBars,
  useSignalQuote,
} from "@/features/signals/useSignalCenterData";
import type { SignalDetailInterval } from "@/features/signals/signalTabs";

const BrierCalibrationCard = dynamic(
  () => import("@/components/BrierCalibrationCard").then((m) => m.BrierCalibrationCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载胜率校准看板…" rows={4} /> },
);
const DailyReportCenter = dynamic(
  () => import("@/components/DailyReportCenter").then((m) => m.DailyReportCenter),
  { ssr: false, loading: () => <LoadingBlock label="正在加载今日实战早晚报…" rows={4} /> },
);
const FormalSignalsAndVirtualAccountPanel = dynamic(
  () =>
    import("@/components/FormalSignalsAndVirtualAccountPanel").then(
      (m) => m.FormalSignalsAndVirtualAccountPanel,
    ),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略信号账本与虚拟净值…" rows={5} /> },
);
const PineWebhookBridgeCard = dynamic(
  () => import("@/components/PineWebhookBridgeCard").then((m) => m.PineWebhookBridgeCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载外部策略提醒接入配置…" rows={4} /> },
);
import { PriceAlertModal } from "@/components/PriceAlertModal";
const RealtimeMonitorPanel = dynamic(
  () => import("@/components/RealtimeMonitorPanel").then((m) => m.RealtimeMonitorPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载盘中异动与推送监控…" rows={4} /> },
);
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";
const UnifiedSignalHubPanel = dynamic(
  () => import("@/components/UnifiedSignalHubPanel").then((m) => m.UnifiedSignalHubPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载统一信号聚合视图…" rows={4} /> },
);
const WeeklyDigestCard = dynamic(
  () => import("@/components/WeeklyDigestCard").then((m) => m.WeeklyDigestCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载组合周度归因报告…" rows={4} /> },
);

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";

const TAB_ICONS: Record<PrimarySignalTab, React.ReactNode> = {
  opportunities: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
  brief: <FileText className="h-3.5 w-3.5" aria-hidden />,
  monitor: <Radar className="h-3.5 w-3.5" aria-hidden />,
  ledger: <BarChart3 className="h-3.5 w-3.5" aria-hidden />,
};

function SignalCenterContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { toast } = useToast();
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
  const [showAdvancedAudit, setShowAdvancedAudit] = useState<boolean>(
    urlTabRaw === "calibration",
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

  // Public Brier calibration report (loaded lazily or on ledger tab)
  const [calibration, setCalibration] = useState<SignalCalibrationReportResponse | null>(null);
  const [calLoading, setCalLoading] = useState(false);

  // Optional local-research / admin custom price alerts
  const [alertsData, setAlertsData] = useState<PriceAlertsListResponse | null>(null);
  const [alertsError, setAlertsError] = useState<string | null>(null);
  const [alertModalOpen, setAlertModalOpen] = useState(false);
  const [checkingAlerts, setCheckingAlerts] = useState(false);
  const [deletingAlert, setDeletingAlert] = useState<PriceAlertItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  /* ------------------------------ 数据层 ------------------------------ */

  const overview = useSignalOverview();
  const ledger = useSignalLedger({
    scope,
    market: marketFilter,
    status: statusFilter,
    deploymentId: deploymentFilter,
  });
  const autopilot = useAutopilotStatus();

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

  const pushUrl = useCallback(
    (nextTab: PrimarySignalTab, nextScope: SignalScope) => {
      const params = new URLSearchParams();
      params.set("tab", nextTab);
      const scopeParam = signalScopeToParam(nextScope);
      if (scopeParam) params.set("scope", scopeParam);
      if (typeof window !== "undefined") {
        window.history.replaceState(window.history.state, "", `/signals?${params.toString()}`);
      } else {
        router.replace(`/signals?${params.toString()}`, { scroll: false });
      }
    },
    [router],
  );

  const switchTab = useCallback(
    (next: PrimarySignalTab) => {
      setTab(next);
      pushUrl(next, scope);
    },
    [pushUrl, scope],
  );

  const changeScope = useCallback(
    (next: SignalScope) => {
      // 口径只有「今日买卖机会」里有列表，从其它页签点统计卡时直接切回列表页签，避免点了看不出变化。
      const nextTab: PrimarySignalTab = tab === "opportunities" ? tab : "opportunities";
      setScope(next);
      setTab(nextTab);
      setPageState(1);
      pushUrl(nextTab, next);
    },
    [pushUrl, tab],
  );

  useEffect(() => {
    setTab(resolvePrimarySignalTab(urlTabRaw, urlReportRaw));
    setScope(resolveSignalScope(urlTabRaw, urlScopeRaw));
    if (urlTabRaw === "weekly" || urlReportRaw === "weekly") {
      setReportMode("weekly");
    } else if (urlTabRaw === "brief") {
      setReportMode("daily");
    }
    if (urlTabRaw === "hub") {
      setMonitorMode("hub");
    } else if (urlSubRaw === "rules" && canAccessPrivate) {
      setMonitorMode("rules");
    } else if (urlTabRaw === "monitor" || urlTabRaw === "alerts" || urlTabRaw === "risk") {
      setMonitorMode("feed");
    }
    if (urlTabRaw === "calibration") {
      setShowAdvancedAudit(true);
    }
  }, [urlTabRaw, urlReportRaw, urlScopeRaw, urlSubRaw, canAccessPrivate]);

  useEffect(() => {
    setPageState(1);
  }, [scope, marketFilter, directionFilter, statusFilter, deploymentFilter, pageSize]);

  useEffect(() => {
    if (tab !== "ledger" && !showAdvancedAudit) return;
    let active = true;
    setCalLoading(true);
    fetchSignalCalibration({ days: 90 })
      .then((res) => {
        if (active) setCalibration(res);
      })
      .catch(() => {
        /* optional calibration */
      })
      .finally(() => {
        if (active) setCalLoading(false);
      });
    return () => {
      active = false;
    };
  }, [tab, showAdvancedAudit]);

  const loadAlerts = useCallback(async () => {
    if (!canAccessPrivate) return;
    setAlertsError(null);
    try {
      const res = await fetchPriceAlerts();
      setAlertsData(res);
    } catch (e) {
      setAlertsError((e as ApiError).message || "加载价格预警失败");
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    if (!ready || !canAccessPrivate) return;
    void loadAlerts();
  }, [ready, canAccessPrivate, loadAlerts]);

  const refreshAll = useCallback(async () => {
    setLedgerRefreshKey((k) => k + 1);
    await Promise.all([ledger.refetch(), overview.refetch(), autopilot.refetch()]);
  }, [autopilot, ledger, overview]);

  const handleCheckAlerts = async () => {
    setCheckingAlerts(true);
    try {
      const res = await checkPriceAlerts({ refresh: true });
      await loadAlerts();
      toast({
        tone: res.triggered_count > 0 ? "warn" : "success",
        title:
          res.triggered_count > 0
            ? `检测完成：触发 ${res.triggered_count} 条价格/均线预警`
            : `检测完成（已核查 ${res.checked} 条规则）`,
      });
    } catch (e) {
      toast({ tone: "danger", title: "检测预警失败", description: (e as ApiError).message });
    } finally {
      setCheckingAlerts(false);
    }
  };

  const handleToggleAlert = async (alert: PriceAlertItem) => {
    try {
      await updatePriceAlert(
        alert.id,
        alert.triggered ? { reset_trigger: true } : { active: !alert.active },
      );
      await loadAlerts();
    } catch (e) {
      toast({ tone: "danger", title: "更新预警状态失败", description: (e as ApiError).message });
    }
  };

  const confirmDeleteAlert = async () => {
    if (!deletingAlert) return;
    setDeleteBusy(true);
    try {
      await deletePriceAlert(deletingAlert.id);
      toast({ tone: "info", title: `已删除预警：${deletingAlert.summary_zh}` });
      setDeletingAlert(null);
      await loadAlerts();
    } catch (e) {
      toast({ tone: "danger", title: "删除预警失败", description: (e as ApiError).message });
    } finally {
      setDeleteBusy(false);
    }
  };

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
      {/* 标题行：标题 + 真实数据状态 + 更新时间 + 刷新（不造演示数据徽标） */}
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
            {refreshedAt ? `账本更新 ${refreshedAt}` : "账本更新时间未知"}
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
        scope={scope}
        onSelectScope={changeScope}
      />

      {/* 列表视图：中左 60% 列表 / 右 40% 详情；早晚报 / 异动 / 账本页签沿用全宽既有布局 */}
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
            <span className="pb-1 text-nano text-muted">点列表任一行看右侧详情</span>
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
              <div className="space-y-3 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <SegmentedTabs<"daily" | "weekly">
                    ariaLabel="切换今日早晚报与每周复盘周报"
                    size="sm"
                    value={reportMode}
                    onChange={setReportMode}
                    items={[
                      { id: "daily", label: "每日 08:00 实战早晚报" },
                      { id: "weekly", label: "每周复盘归因周报" },
                    ]}
                  />
                  <span className="text-nano text-muted">
                    弱势市况明确提示「管住手」· 站内每日自动生成（管理员可配置邮件外发）
                  </span>
                </div>
                {reportMode === "weekly" ? <WeeklyDigestCard /> : <DailyReportCenter />}
              </div>
            ) : null}

            {tab === "monitor" ? (
              <div className="space-y-3 p-3">
                {isRiskDeepLink ? (
                  <div
                    data-testid="signals-risk-focus-banner"
                    role="status"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-caution/45 bg-cautionSoft/40 px-3.5 py-2.5 text-micro text-ink"
                  >
                    <span>
                      <strong>已定位至风控提醒与盘中异动监控</strong> · 优先展示止损、回撤红线及极端波动风险事件。
                    </span>
                    <Button size="sm" variant="secondary" href="/trading?tab=risk">
                      查看组合风控闸门 →
                    </Button>
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <SegmentedTabs<"feed" | "hub" | "rules">
                    ariaLabel="切换盘中实时异动流与主题分组信号扫描"
                    size="sm"
                    value={!canAccessPrivate && monitorMode === "rules" ? "feed" : monitorMode}
                    onChange={setMonitorMode}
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
                      ...(canAccessPrivate
                        ? [
                            {
                              id: "rules" as const,
                              label: "价格与均线预警规则",
                            },
                          ]
                        : []),
                    ]}
                  />
                  {canAccessPrivate && monitorMode === "rules" ? (
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={checkingAlerts}
                        icon={<RefreshCw className="h-3.5 w-3.5" />}
                        onClick={() => void handleCheckAlerts()}
                      >
                        立即核查规则
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        icon={<BellPlus className="h-3.5 w-3.5" />}
                        onClick={() => setAlertModalOpen(true)}
                      >
                        新建预警
                      </Button>
                    </div>
                  ) : null}
                </div>

                {monitorMode === "hub" ? (
                  <UnifiedSignalHubPanel />
                ) : canAccessPrivate && monitorMode === "rules" ? (
                  <Card>
                    <CardHeader
                      className={CARD_HEAD}
                      title="价格阈值与均线穿越预警规则"
                      description="监控指定标的向上/向下穿越目标价或 MA20/50/200。"
                    />
                    {alertsError ? (
                      <ErrorBlock message={alertsError} onRetry={() => void loadAlerts()} />
                    ) : !alertsData || alertsData.items.length === 0 ? (
                      <EmptyBlock
                        title="尚未创建自定义价格或均线预警"
                        description="点击右上角「新建预警」即可添加价格或均线穿越提醒。"
                      />
                    ) : (
                      <ul className="divide-y divide-line border-t border-line">
                        {alertsData.items.map((al) => {
                          const ccy = inferCurrencyFromSymbol(al.symbol);
                          return (
                            <li
                              key={al.id}
                              className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-micro"
                            >
                              <div className="space-y-0.5">
                                <div className="flex items-center gap-2">
                                  <span className="num font-bold text-ink">{al.symbol}</span>
                                  <span className="text-inkSoft">{al.summary_zh}</span>
                                  <Badge
                                    tone={al.triggered ? "caution" : al.active ? "positive" : "neutral"}
                                  >
                                    {al.triggered ? "已触发" : al.active ? "监控中" : "已暂停"}
                                  </Badge>
                                </div>
                                <div className="num text-nano text-muted">
                                  最新参考：
                                  {al.current_price != null ? fmtMoney(al.current_price, 2, ccy) : "不可用"} ·
                                  创建于 {formatDateTime(al.created_at)}
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5">
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  icon={
                                    al.active ? (
                                      <Pause className="h-3.5 w-3.5" />
                                    ) : (
                                      <Play className="h-3.5 w-3.5" />
                                    )
                                  }
                                  onClick={() => void handleToggleAlert(al)}
                                >
                                  {al.triggered ? "重置" : al.active ? "暂停" : "恢复"}
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  icon={<Trash2 className="h-3.5 w-3.5 text-negative" />}
                                  onClick={() => setDeletingAlert(al)}
                                >
                                  删除
                                </Button>
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </Card>
                ) : (
                  <RealtimeMonitorPanel />
                )}
              </div>
            ) : null}

            {tab === "ledger" ? (
              <div className="space-y-3 p-3">
                <FormalSignalsAndVirtualAccountPanel key={`ledger-${ledgerRefreshKey}`} />

                <Card>
                  <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Scale className="h-4 w-4 text-accent" aria-hidden />
                      <div>
                        <div className="text-label font-semibold text-ink">
                          历史概率校准评估与外部信号接入
                        </div>
                        <div className="text-nano text-muted">
                          按收盘后验结果检验信号命中率（样本不足 10 笔时仅展示样本量，不给百分比）
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowAdvancedAudit((v) => !v)}
                      aria-expanded={showAdvancedAudit}
                      className="pressable inline-flex items-center gap-1 rounded-pill border border-lineStrong bg-panelAlt px-3 py-1 text-micro font-medium text-ink hover:border-accent/50"
                    >
                      <span>{showAdvancedAudit ? "收起历史校准" : "展开历史校准"}</span>
                      <ChevronToggle open={showAdvancedAudit} />
                    </button>
                  </div>
                  <Collapsible open={showAdvancedAudit}>
                    <div className="space-y-4 border-t border-line p-4">
                      {calLoading ? (
                        <LoadingBlock label="正在读取历史信号校准统计…" rows={3} />
                      ) : calibration ? (
                        <BrierCalibrationCard calibration={calibration} />
                      ) : (
                        <EmptyBlock
                          title="暂无历史概率校准样本"
                          description="待模拟策略信号完成结算周期后将自动展示命中率校准统计。"
                        />
                      )}
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/45 px-3.5 py-2.5 text-micro">
                        <span className="text-inkSoft">
                          TradingView 外部告警 Webhook 与 Resend 邮件通知已统一收敛至「系统设置 · 服务接入」。
                        </span>
                        <Button size="sm" variant="secondary" href="/settings?tab=integrations">
                          前往服务接入配置 →
                        </Button>
                      </div>
                    </div>
                  </Collapsible>
                </Card>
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

      {canAccessPrivate ? (
        <>
          <PriceAlertModal
            open={alertModalOpen}
            onClose={() => setAlertModalOpen(false)}
            onCreated={() => {
              void loadAlerts();
            }}
          />
          <ConfirmDialog
            open={Boolean(deletingAlert)}
            tone="danger"
            title="确认删除该预警规则？"
            description={
              deletingAlert ? `删除后系统将不再监控「${deletingAlert.summary_zh}」。` : ""
            }
            confirmLabel="确认删除"
            loading={deleteBusy}
            onConfirm={confirmDeleteAlert}
            onCancel={() => setDeletingAlert(null)}
          />
        </>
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
