"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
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
const BrierCalibrationCard = dynamic(() => import("@/components/BrierCalibrationCard").then((m) => m.BrierCalibrationCard), { ssr: false, loading: () => <LoadingBlock label="正在加载胜率校准看板…" rows={4} /> });
const DailyReportCenter = dynamic(() => import("@/components/DailyReportCenter").then((m) => m.DailyReportCenter), { ssr: false, loading: () => <LoadingBlock label="正在加载今日实战早晚报…" rows={4} /> });
const FormalSignalsAndVirtualAccountPanel = dynamic(
  () => import("@/components/FormalSignalsAndVirtualAccountPanel").then((m) => m.FormalSignalsAndVirtualAccountPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略信号账本与虚拟净值…" rows={5} /> },
);
const PineWebhookBridgeCard = dynamic(
  () => import("@/components/PineWebhookBridgeCard").then((m) => m.PineWebhookBridgeCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载外部策略提醒接入配置…" rows={4} /> },
);
import { PriceAlertModal } from "@/components/PriceAlertModal";
const RealtimeMonitorPanel = dynamic(() => import("@/components/RealtimeMonitorPanel").then((m) => m.RealtimeMonitorPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载盘中异动与推送监控…" rows={4} /> });
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";
const UnifiedSignalHubPanel = dynamic(() => import("@/components/UnifiedSignalHubPanel").then((m) => m.UnifiedSignalHubPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载统一信号聚合视图…" rows={4} /> });
const WeeklyDigestCard = dynamic(() => import("@/components/WeeklyDigestCard").then((m) => m.WeeklyDigestCard), { ssr: false, loading: () => <LoadingBlock label="正在加载组合周度归因报告…" rows={4} /> });
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  PageHead,
  Pill,
  SegmentedTabs,
  fmtMoney,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import {
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  MotionPanel,
  useToast,
} from "@/components/motion";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";

type PrimarySignalTab = "opportunities" | "brief" | "monitor" | "ledger";

function resolveInitialTab(raw: string | null, reportParam: string | null): PrimarySignalTab {
  const clean = (raw || "").trim().toLowerCase();
  if (clean === "brief" || clean === "weekly" || reportParam === "weekly") {
    return "brief";
  }
  if (clean === "monitor" || clean === "alerts" || clean === "hub" || clean === "risk") {
    return "monitor";
  }
  if (clean === "ledger" || clean === "calibration") {
    return "ledger";
  }
  return "opportunities";
}

function SignalCenterContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { toast } = useToast();
  const { ready, canAccessPrivate } = useViewer();

  const urlTabRaw = searchParams.get("tab");
  const urlReportRaw = searchParams.get("report");
  const urlSubRaw = searchParams.get("sub");
  const isRiskDeepLink = (urlTabRaw || "").trim().toLowerCase() === "risk";

  const [tab, setTab] = useState<PrimarySignalTab>(() =>
    resolveInitialTab(urlTabRaw, urlReportRaw),
  );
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

  useEffect(() => {
    setTab(resolveInitialTab(urlTabRaw, urlReportRaw));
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
  }, [urlTabRaw, urlReportRaw, urlSubRaw, canAccessPrivate]);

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

  const switchTab = (next: PrimarySignalTab) => {
    setTab(next);
    router.replace(`/signals?tab=${next}`, { scroll: false });
  };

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

  return (
    <div className="space-y-4">
      <PageHead
        stage="策略与执行 · 机会与提醒"
        title="信号中心"
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <span>
              模拟交易（影子盘）全天候跟踪买卖与止损机会，支持邮件直发提醒；每日早晚报与盘中异动免登录直接查看。
            </span>
            <Pill tone="positive">模拟交易运行中 · 零真金风险</Pill>
          </span>
        }
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button href="/trading" variant="primary" size="sm">
              前往自动影子盘 →
            </Button>
            <Button href="/strategy?tab=copilot" variant="secondary" size="sm">
              AI 一句话写策略
            </Button>
          </div>
        }
      />

      {!ready ? <LoadingBlock label="正在核对工作台会话…" rows={3} /> : null}

      {/* Unified 4-Tab Plain-Chinese Navigation */}
      <SegmentedTabs<PrimarySignalTab>
        ariaLabel="信号中心分类"
        variant="underline"
        value={tab}
        onChange={switchTab}
        items={[
          {
            id: "opportunities",
            label: "今日买卖机会",
            icon: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "brief",
            label: "实战早晚报",
            icon: <FileText className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "monitor",
            label: "盘中异动与扫描",
            icon: <Radar className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "ledger",
            label: "历史胜率账本",
            icon: <BarChart3 className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      <MotionPanel panelKey={tab}>
        {tab === "opportunities" ? (
          <div className="space-y-4">
            <Card className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-micro">
              <div className="flex flex-wrap items-center gap-2 text-inkSoft">
                <Pill tone="positive">模拟交易（影子盘）运行中</Pill>
                <span>本页聚焦今日多策略共识机会与正式信号账本；查看完整策略净值、持仓与资金分配请前往模拟盘总览。</span>
              </div>
              <Button href="/trading" variant="secondary" size="sm">
                查看完整模拟盘总览 →
              </Button>
            </Card>
            <ShadowAlphaArenaPanel compactConsensusOnly refreshKey={ledgerRefreshKey} />
            <FormalSignalsAndVirtualAccountPanel key={ledgerRefreshKey} />
          </div>
        ) : null}

        {tab === "brief" ? (
          <div className="space-y-3">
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
          <div className="space-y-3">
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
                              <Badge tone={al.triggered ? "caution" : al.active ? "positive" : "neutral"}>
                                {al.triggered ? "已触发" : al.active ? "监控中" : "已暂停"}
                              </Badge>
                            </div>
                            <div className="num text-nano text-muted">
                              最新参考：{al.current_price != null ? fmtMoney(al.current_price, 2, ccy) : "—"} · 创建于{" "}
                              {formatDateTime(al.created_at)}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={al.active ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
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
          <div className="space-y-4">
            <FormalSignalsAndVirtualAccountPanel key={`ledger-${ledgerRefreshKey}`} />

            {/* Academic Brier Calibration & TradingView Webhook tucked neatly in Collapsible */}
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <div className="flex items-center gap-2">
                  <Scale className="h-4 w-4 text-accent" aria-hidden />
                  <div>
                    <div className="text-label font-semibold text-ink">
                      进阶统计审计：Brier 概率校准与 TradingView 三闸联审桥接
                    </div>
                    <div className="text-nano text-muted">
                      零未来函数收盘后验结算 · 默认折叠保持界面清爽，点击右侧展开
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setShowAdvancedAudit((v) => !v)}
                  aria-expanded={showAdvancedAudit}
                  className="pressable inline-flex items-center gap-1 rounded-pill border border-lineStrong bg-panelAlt px-3 py-1 text-micro font-medium text-ink hover:border-accent/50"
                >
                  <span>{showAdvancedAudit ? "收起进阶校准面板" : "展开进阶校准面板"}</span>
                  <ChevronToggle open={showAdvancedAudit} />
                </button>
              </div>
              <Collapsible open={showAdvancedAudit}>
                <div className="space-y-4 border-t border-line p-4">
                  {calLoading ? (
                    <LoadingBlock label="正在读取历史 Brier 概率校准记分卡…" rows={3} />
                  ) : calibration ? (
                    <BrierCalibrationCard calibration={calibration} />
                  ) : (
                    <EmptyBlock
                      title="暂无历史概率校准样本"
                      description="待自动影子盘信号完成结算周期后将自动展示分桶校准曲线。"
                    />
                  )}
                  <PineWebhookBridgeCard />
                </div>
              </Collapsible>
            </Card>
          </div>
        ) : null}
      </MotionPanel>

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
        <div className="space-y-4">
          <PageHead
            stage="策略与执行 · 机会与提醒"
            title="信号中心"
            subtitle="模拟交易（影子盘）全天候跟踪买卖与止损机会，支持每日早晚报与盘中异动免登录查看。"
          />
          <LoadingBlock label="正在加载信号与交易机会中心…" rows={4} />
        </div>
      }
    >
      <SignalCenterContent />
    </Suspense>
  );
}
