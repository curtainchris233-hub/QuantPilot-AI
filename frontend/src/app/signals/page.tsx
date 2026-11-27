"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  BarChart3,
  BellPlus,
  BellRing,
  ClipboardCheck,
  Compass,
  FileText,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  backfillSignalLedger,
  checkPriceAlerts,
  deletePriceAlert,
  fetchActiveSignals,
  fetchDailyBrief,
  fetchPriceAlerts,
  fetchSignalLedger,
  updatePriceAlert,
  type ActiveSignals,
  type DailyBrief,
  type PriceAlertItem,
  type PriceAlertsListResponse,
  type SignalItem,
  type SignalLedgerSummaryResponse,
  type TradePlan,
} from "@/lib/api";
import { BriefMarkdown } from "@/components/BriefMarkdown";
import { BrierCalibrationCard } from "@/components/BrierCalibrationCard";
import { PineWebhookBridgeCard } from "@/components/PineWebhookBridgeCard";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import TradePlanModal from "@/components/TradePlanModal";
import { WeeklyDigestCard } from "@/components/WeeklyDigestCard";
import {
  Badge,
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
  SegmentedTabs,
  fmtMoney,
  fmtNumber,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import {
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  InfoTip,
  MotionPanel,
  useToast,
} from "@/components/motion";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";

type Tab = "risk" | "plans" | "watch" | "alerts" | "ledger" | "brief";
const VALID_TABS = new Set<Tab>(["risk", "plans", "watch", "alerts", "ledger", "brief"]);

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const LEVEL_LABEL: Record<SignalItem["decision"]["level"], string> = {
  L1: "L1 风险退出",
  L2: "L2 待复核",
  L3: "L3 观察",
};

const LEVEL_TONE: Record<SignalItem["decision"]["level"], "negative" | "caution" | "neutral"> = {
  L1: "negative",
  L2: "caution",
  L3: "neutral",
};

const ACTION_LABEL: Record<string, string> = {
  REVIEW_REDUCE_OR_EXIT: "复核减仓或退出",
  REVIEW_EXIT_DEFENSIVE: "复核防御性退出",
  REVIEW_CANDIDATE: "复核候选计划",
  GENERATE_PLAN: "生成待复核计划",
  WATCH: "仅跟踪观察",
  HOLD_OR_OBSERVE: "持有或继续观察",
};

const URGENCY_LABEL: Record<string, string> = {
  IMMEDIATE: "立即核查",
  NEXT_SESSION: "下一交易时段",
  ACTIVE_SETUP: "近期可行动",
  ROUTINE: "常规",
  LOW: "低",
};

function labelClean(map: Record<string, string>, raw?: string) {
  if (!raw) return "";
  return map[raw] || raw;
}

function SignalCenterContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { toast } = useToast();

  const urlTabRaw = searchParams.get("tab") as Tab | null;
  const urlReportRaw = searchParams.get("report");
  const hasExplicitTab = Boolean(urlTabRaw && VALID_TABS.has(urlTabRaw));
  const [tab, setTab] = useState<Tab>(hasExplicitTab && urlTabRaw ? urlTabRaw : "plans");
  const [reportMode, setReportMode] = useState<"daily" | "weekly">(
    urlReportRaw === "weekly" ? "weekly" : "daily",
  );
  const autoSwitchedRef = useRef(hasExplicitTab);

  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [refreshing, setRefreshing] = useState(false);
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);
  const [activeWebhookPlan, setActiveWebhookPlan] = useState<TradePlan | null>(null);
  const [generating, setGenerating] = useState(false);

  // Price & SMA-Crossing Alerts state
  const [alertsState, setAlertsState] = useState<LoadState<PriceAlertsListResponse>>({
    state: "loading",
  });
  const [alertModalOpen, setAlertModalOpen] = useState(false);
  const [checkingAlerts, setCheckingAlerts] = useState(false);
  const [deletingAlert, setDeletingAlert] = useState<PriceAlertItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  // Zero-Lookahead Signal Verification Ledger state
  const [ledgerState, setLedgerState] = useState<LoadState<SignalLedgerSummaryResponse>>({
    state: "loading",
  });
  const [backfillingLedger, setBackfillingLedger] = useState(false);

  const lastPushedTabRef = useRef<Tab | null>(null);

  // React to URL ?tab= changes (ignores stale echoes from our own router.replace; resets cleanly on base URL)
  useEffect(() => {
    if (urlReportRaw === "weekly") {
      setReportMode("weekly");
    }
    if (lastPushedTabRef.current && urlTabRaw === lastPushedTabRef.current) {
      lastPushedTabRef.current = null;
      return;
    }
    if (urlTabRaw && VALID_TABS.has(urlTabRaw)) {
      setTab(urlTabRaw);
      autoSwitchedRef.current = true;
    } else if (!urlTabRaw && lastPushedTabRef.current === null && autoSwitchedRef.current) {
      setTab("plans");
    }
  }, [urlTabRaw, urlReportRaw]);

  const loadSignals = useCallback(async (silent = false) => {
    if (silent) {
      setRefreshing(true);
    } else {
      setSignals((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    }
    try {
      const data = await fetchActiveSignals();
      setSignals({ state: "ready", data });
      // Smart risk-first default: if no explicit ?tab= was requested and L1 risks exist, land straight on L1!
      if (!autoSwitchedRef.current && data.l1_risk_exits.length > 0) {
        autoSwitchedRef.current = true;
        setTab("risk");
      }
      if (silent) {
        toast({
          tone: "success",
          title: "信号评估已更新",
          description: `L1 风险 ${data.l1_risk_exits.length} 项 · L2 待复核 ${data.l2_trade_opportunities.length} 项`,
          durationMs: 2600,
        });
      }
    } catch (e) {
      const err = e as ApiError;
      setSignals((prev) =>
        prev.state === "ready" && silent
          ? prev
          : { state: "error", error: err.message, code: err.code },
      );
      if (silent) {
        toast({ tone: "danger", title: "重新评估失败", description: err.message });
      }
    } finally {
      setRefreshing(false);
    }
  }, [toast]);

  const loadBrief = useCallback(async (force = false) => {
    if (!force) {
      setBrief((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    }
    try {
      const data = await fetchDailyBrief(force);
      setBrief({ state: "ready", data });
      if (force) {
        toast({ tone: "success", title: "投研日报已重新生成", durationMs: 2600 });
      }
    } catch (e) {
      const err = e as ApiError;
      if (force) {
        toast({ tone: "danger", title: "生成日报失败", description: err.message });
      } else {
        setBrief({ state: "error", error: err.message, code: err.code });
      }
    }
  }, [toast]);

  const loadAlerts = useCallback(async () => {
    try {
      const res = await fetchPriceAlerts();
      setAlertsState({ state: "ready", data: res });
    } catch (e) {
      const err = e as ApiError;
      setAlertsState({ state: "error", error: err.message || "加载预警失败", code: err.code });
    }
  }, []);

  const loadLedger = useCallback(async () => {
    try {
      const res = await fetchSignalLedger(30, 50);
      setLedgerState({ state: "ready", data: res });
    } catch (e) {
      const err = e as ApiError;
      setLedgerState({ state: "error", error: err.message || "加载信号记账本失败", code: err.code });
    }
  }, []);

  useEffect(() => {
    loadSignals(false);
    loadBrief(false);
    loadAlerts();
    loadLedger();
  }, [loadSignals, loadBrief, loadAlerts, loadLedger]);

  const handleBackfillLedger = async () => {
    setBackfillingLedger(true);
    try {
      const res = await backfillSignalLedger();
      setLedgerState({ state: "ready", data: res.ledger });
      toast({
        tone: "success",
        title: `战绩回填完成（更新 ${res.backfill.updated} 条 · 已完结 ${res.backfill.completed} 条）`,
        description: `严格按截至 ${res.backfill.max_settled_date} 已收盘日线零未来函数回填。`,
      });
    } catch (e) {
      const err = e as ApiError;
      toast({ tone: "danger", title: "战绩回填失败", description: err.message });
    } finally {
      setBackfillingLedger(false);
    }
  };

  const handleCheckAlerts = async () => {
    setCheckingAlerts(true);
    try {
      const res = await checkPriceAlerts({ refresh: true });
      await Promise.all([loadAlerts(), loadLedger()]);
      toast({
        tone: res.triggered_count > 0 ? "warn" : "success",
        title:
          res.triggered_count > 0
            ? `检测完成：触发 ${res.triggered_count} 条价格/均线预警`
            : `检测完成（已核查 ${res.checked} 条规则）`,
        description:
          res.triggered_count > 0
            ? res.triggered.map((t) => t.summary_zh).slice(0, 2).join("；")
            : "当前暂无新触发的阈值或均线穿越。",
      });
    } catch (e) {
      const err = e as ApiError;
      toast({ tone: "danger", title: "检测预警失败", description: err.message });
    } finally {
      setCheckingAlerts(false);
    }
  };

  const handleToggleAlert = async (alert: PriceAlertItem) => {
    try {
      await updatePriceAlert(alert.id, alert.triggered ? { reset_trigger: true } : { active: !alert.active });
      await loadAlerts();
      toast({
        tone: "success",
        title: alert.triggered
          ? `已重新激活：${alert.summary_zh}`
          : alert.active
            ? `已暂停监控：${alert.summary_zh}`
            : `已恢复监控：${alert.summary_zh}`,
      });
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

  const switchTab = (next: Tab) => {
    lastPushedTabRef.current = next;
    setTab(next);
    autoSwitchedRef.current = true;
    router.replace(`/signals?tab=${next}`, { scroll: false });
  };

  const l1 = signals.state === "ready" ? signals.data.l1_risk_exits : [];
  const l2 = signals.state === "ready" ? signals.data.l2_trade_opportunities : [];
  const l3 = signals.state === "ready" ? signals.data.l3_watchlist : [];

  const counts =
    signals.state === "ready" ? { risk: l1.length, plans: l2.length, watch: l3.length } : null;
  const alertBadgeCount =
    alertsState.state === "ready" ? alertsState.data.active_count + alertsState.data.triggered_count : null;

  const generateBrief = async () => {
    setGenerating(true);
    await loadBrief(true);
    setGenerating(false);
  };

  return (
    <div className="space-y-4">
      <PageHead
        title="信号中心"
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-1">
            <span>按处置紧急度分层展示。L2 只是规则触发的待复核候选，绝非直接买入指令。</span>
            <InfoTip text="L1=风险退出或止损预警（优先处置）；L2=满足严格量化阈值的待复核交易计划（需人工确认）；L3=持续跟踪观察池。" />
          </span>
        }
        meta={
          signals.state === "ready" ? (
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-micro text-muted">
              <span>
                规则评估{" "}
                <span className="num text-inkSoft">
                  {signals.data.evaluated_count}/{signals.data.total_count}
                </span>{" "}
                只
              </span>
              <span className="text-mutedSoft">·</span>
              <span className="num">{formatDateTime(signals.data.as_of) || "—"}</span>
              {signals.data.account_equity != null ? (
                <>
                  <span className="text-mutedSoft">·</span>
                  <span>
                    账户权益{" "}
                    <span className="num text-inkSoft">
                      {fmtMoney(signals.data.account_equity, 2, "USD")}
                    </span>
                  </span>
                </>
              ) : null}
            </span>
          ) : null
        }
        action={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => loadSignals(true)}
            loading={signals.state === "loading" || refreshing}
            icon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            重新评估
          </Button>
        }
      />

      {signals.state === "error" ? (
        <Card>
          <ErrorBlock
            title="无法获取信号提醒"
            message={`${signals.error}${signals.code ? `（${signals.code}）` : ""}。此时不能认为「今日无风险提醒」。`}
            retrying={refreshing}
            onRetry={() => loadSignals(true)}
          />
        </Card>
      ) : null}

      {signals.state === "ready" && signals.data.failed_count > 0 ? (
        <Notice
          tone="warn"
          title={`${signals.data.failed_count} 只标的数据缺失，未参与本次评估`}
        >
          {signals.data.errors.map((e) => e.symbol).join("、")} 缺少有效行情或历史数据，
          下方结论不覆盖这些标的。
        </Notice>
      ) : null}

      <SegmentedTabs
        ariaLabel="信号中心分类"
        variant="underline"
        value={tab}
        onChange={switchTab}
        items={[
          {
            id: "risk",
            label: "风险提醒",
            icon: <ShieldAlert className="h-3.5 w-3.5" aria-hidden />,
            badge: counts ? counts.risk : null,
            badgeTone: counts && counts.risk > 0 ? "danger" : "neutral",
          },
          {
            id: "plans",
            label: "待复核计划",
            icon: <ClipboardCheck className="h-3.5 w-3.5" aria-hidden />,
            badge: counts ? counts.plans : null,
          },
          {
            id: "watch",
            label: "观察池",
            icon: <Compass className="h-3.5 w-3.5" aria-hidden />,
            badge: counts ? counts.watch : null,
          },
          {
            id: "alerts",
            label: "预警与外部接入",
            icon: <BellRing className="h-3.5 w-3.5" aria-hidden />,
            badge: alertBadgeCount,
            badgeTone:
              alertsState.state === "ready" && alertsState.data.triggered_count > 0
                ? "danger"
                : "accent",
          },
          {
            id: "ledger",
            label: "信号战绩",
            icon: <BarChart3 className="h-3.5 w-3.5" aria-hidden />,
            badge:
              ledgerState.state === "ready" && ledgerState.data.total_records > 0
                ? ledgerState.data.total_records
                : null,
          },
          {
            id: "brief",
            label: "晨报与周报",
            icon: <FileText className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      <MotionPanel panelKey={tab}>
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === "risk" ? (
            <Card>
              <CardHeader
                className={CARD_HEAD}
                title="L1 风险提醒"
                description="需要优先核查：止损条件、逻辑失效或持仓风险异常。"
                aside={<Pill tone="negative">优先处置</Pill>}
              />
              {signals.state === "loading" ? <LoadingBlock label="正在评估风险条件…" rows={3} /> : null}
              {signals.state === "ready" ? (
                l1.length === 0 ? (
                  <EmptyBlock
                    title="本次评估没有触发 L1 风险提醒"
                    description={
                      signals.data.failed_count > 0
                        ? `另有 ${signals.data.failed_count} 只标的数据缺失未参与评估，不代表它们无风险。`
                        : "仅反映本次规则评估结果，仍需关注持仓与市场突发变化。"
                    }
                  />
                ) : (
                  <ul className="divide-y divide-line border-t border-line">
                    {l1.map((item) => (
                      <SignalRow key={item.symbol} item={item} />
                    ))}
                  </ul>
                )
              ) : null}
            </Card>
          ) : null}

          {tab === "plans" ? (
            <Card>
              <CardHeader
                className={CARD_HEAD}
                title="L2 待复核交易计划"
                description="规则触发了入场条件。请人工核对价格、仓位与风险预算后再决定是否模拟下单。"
                aside={
                  <div className="flex items-center gap-1.5">
                    <Pill tone="caution">待复核</Pill>
                    <span className="text-micro text-muted">非买入指令</span>
                  </div>
                }
              />
              {signals.state === "loading" ? <LoadingBlock label="正在生成候选交易计划…" rows={3} /> : null}
              {signals.state === "ready" ? (
                l2.length === 0 ? (
                  <EmptyBlock
                    title="本次评估没有标的满足 L2 条件"
                    description="这代表没有触发严格规则阈值，不代表建议买入任何标的。可在「选股雷达」中放宽条件自行研究。"
                    action={
                      <Button href="/screener" size="sm" variant="secondary">
                        前往选股雷达
                      </Button>
                    }
                  />
                ) : (
                  <ul className="divide-y divide-line border-t border-line">
                    {l2.map((item) => (
                      <SignalRow
                        key={item.symbol}
                        item={item}
                        onOpenPlan={item.trade_plan ? () => setActivePlan(item) : undefined}
                      />
                    ))}
                  </ul>
                )
              ) : null}
            </Card>
          ) : null}

          {tab === "watch" ? (
            <Card>
              <CardHeader
                className={CARD_HEAD}
                title="L3 观察池"
                description="尚未满足入场条件，持续跟踪基本面与趋势变化。"
                aside={<Pill tone="neutral">持续跟踪</Pill>}
              />
              {signals.state === "loading" ? <LoadingBlock rows={3} /> : null}
              {signals.state === "ready" ? (
                l3.length === 0 ? (
                  <EmptyBlock title="当前观察池为空" description="可点击「选股雷达」扫描更多候选标的。" />
                ) : (
                  <ul className="divide-y divide-line border-t border-line">
                    {l3.map((item) => (
                      <SignalRow key={item.symbol} item={item} />
                    ))}
                  </ul>
                )
              ) : null}
            </Card>
          ) : null}

          {tab === "alerts" ? (
            <div className="space-y-4">
              <PineWebhookBridgeCard
                onOpenTradePlan={(plan) => setActiveWebhookPlan(plan)}
                onLedgerUpdated={() => {
                  void loadLedger();
                }}
              />
              <Card>
              <CardHeader
                className={CARD_HEAD}
                title={
                  <span className="flex items-center gap-1.5">
                    <span>个性化价格与均线穿越预警</span>
                    <InfoTip text="支持设置目标价阈值（高于/低于）与 MA20/50/100/200 均线真实穿越预警，后台定时巡检并支持 Webhook 实时推送。" />
                  </span>
                }
                description="由后台定时任务与手动检测双轨驱动，均线穿越严格记录初始相对位置，杜绝建单即误报。"
                aside={
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={checkingAlerts}
                      onClick={handleCheckAlerts}
                      icon={<RefreshCw className="h-3.5 w-3.5" />}
                    >
                      立即检测
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => setAlertModalOpen(true)}
                      icon={<BellPlus className="h-3.5 w-3.5" />}
                    >
                      新建预警
                    </Button>
                  </div>
                }
              />
              {alertsState.state === "loading" ? (
                <LoadingBlock label="正在加载价格与均线预警规则…" rows={3} />
              ) : alertsState.state === "error" ? (
                <ErrorBlock
                  title="预警列表加载失败"
                  message={alertsState.error}
                  onRetry={loadAlerts}
                />
              ) : alertsState.data.items.length === 0 ? (
                <EmptyBlock
                  title="尚未创建自定义价格或均线预警"
                  description="可针对任意美股、港股或 A 股标的设置目标价突破或 MA20/50/100/200 均线穿越提醒，触发后自动同步 Webhook。"
                  action={
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => setAlertModalOpen(true)}
                      icon={<BellPlus className="h-3.5 w-3.5" />}
                    >
                      创建首条预警
                    </Button>
                  }
                />
              ) : (
                <ul className="divide-y divide-line border-t border-line">
                  {alertsState.data.items.map((al) => {
                    const ccy = inferCurrencyFromSymbol(al.symbol);
                    return (
                      <li
                        key={al.id}
                        className="flex flex-col gap-2 px-4 py-3 transition-colors duration-fast hover:bg-accent/[0.03] sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <Link
                              href={`/stock/${encodeURIComponent(al.symbol)}`}
                              className="num text-body font-bold text-ink hover:text-accentStrong"
                            >
                              {al.symbol}
                            </Link>
                            <Pill tone={al.target_type === "SMA" ? "accent" : "neutral"}>
                              {al.target_type === "SMA" ? `MA${al.sma_period} 穿越` : "价格阈值"}
                            </Pill>
                            <Pill
                              tone={
                                al.triggered
                                  ? "negative"
                                  : al.active
                                    ? "positive"
                                    : "neutral"
                              }
                            >
                              {al.triggered ? "已触发" : al.active ? "监控中" : "已暂停"}
                            </Pill>
                            {al.notify_webhook ? (
                              <span className="rounded-pill bg-accentSoft/70 px-2 py-0.5 text-[10.5px] font-medium text-accentStrong">
                                Webhook 联动
                              </span>
                            ) : null}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-label text-inkSoft">
                            <span className="font-medium text-ink">{al.summary_zh}</span>
                            {al.current_price != null ? (
                              <span className="num text-micro text-muted">
                                现价 {fmtMoney(al.current_price, 2, ccy)}
                                {al.distance_pct != null
                                  ? `（距目标 ${al.distance_pct >= 0 ? "+" : ""}${al.distance_pct.toFixed(1)}%）`
                                  : ""}
                              </span>
                            ) : null}
                            {al.triggered && al.triggered_price != null ? (
                              <span className="num text-micro text-negative">
                                触发价 {fmtMoney(al.triggered_price, 2, ccy)} ·{" "}
                                {formatDateTime(al.triggered_at) || ""}
                              </span>
                            ) : null}
                          </div>
                          {al.note ? (
                            <p className="text-micro text-muted">备注：{al.note}</p>
                          ) : null}
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => handleToggleAlert(al)}
                            icon={
                              al.triggered ? (
                                <RotateCcw className="h-3.5 w-3.5" />
                              ) : al.active ? (
                                <Pause className="h-3.5 w-3.5" />
                              ) : (
                                <Play className="h-3.5 w-3.5" />
                              )
                            }
                          >
                            {al.triggered ? "重新启用" : al.active ? "暂停" : "恢复"}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label={`删除 ${al.summary_zh}`}
                            onClick={() => setDeletingAlert(al)}
                            icon={<Trash2 className="h-3.5 w-3.5 text-negative" />}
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
            </div>
          ) : null}

          {tab === "ledger" ? (
            <Card>
              <CardHeader
                className={CARD_HEAD}
                title={
                  <span className="inline-flex items-center gap-1.5">
                    <span>实盘预警与信号战绩记账本（近 30 日）</span>
                    <InfoTip text="每条触发的价格/均线/缠论预警自动静默入账；严格按已收盘日线零未来函数回填 EOD / T+3 / T+5 / MAE / MFE，多头胜率与防守拦截有效率独立核算、永不混算。" />
                  </span>
                }
                description="多头信号统计盈利胜率，防守/跌破信号独立统计拦截有效率（后续走弱或最大不利波动 ≤ -1%）。"
                aside={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={handleBackfillLedger}
                    loading={backfillingLedger}
                    icon={<RefreshCw className="h-3.5 w-3.5" />}
                  >
                    立即回填最新战绩
                  </Button>
                }
              />

              {ledgerState.state === "loading" ? (
                <LoadingBlock label="正在读取历史信号记账本…" rows={4} />
              ) : ledgerState.state === "error" ? (
                <ErrorBlock
                  title="信号记账本读取失败"
                  message={ledgerState.error}
                  onRetry={loadLedger}
                />
              ) : (
                <div className="space-y-3 border-t border-line px-4 py-3.5">
                  {/* Strictly separated LONG vs BEAR_DEFENSE KPI summary cards */}
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="rounded-subcard border border-line/70 bg-panelAlt/65 px-3.5 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-micro font-semibold text-ink">
                          多头进攻信号（LONG）
                        </span>
                        <Pill
                          tone={
                            ledgerState.data.long_stats.win_rate_pct == null
                              ? "neutral"
                              : ledgerState.data.long_stats.win_rate_pct >= 50
                                ? "positive"
                                : "caution"
                          }
                        >
                          胜率{" "}
                          {ledgerState.data.long_stats.win_rate_pct != null
                            ? `${ledgerState.data.long_stats.win_rate_pct.toFixed(1)}%`
                            : "待结算"}
                        </Pill>
                      </div>
                      <div className="num mt-2 grid grid-cols-3 gap-2 text-micro">
                        <div>
                          <div className="text-nano text-muted">已结算 / 总计</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.long_stats.settled} / {ledgerState.data.long_stats.total}
                          </div>
                        </div>
                        <div>
                          <div className="text-nano text-muted">均值 T+3</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.long_stats.avg_t3_pct != null ? (
                              <DeltaText value={ledgerState.data.long_stats.avg_t3_pct} />
                            ) : (
                              "—"
                            )}
                          </div>
                        </div>
                        <div>
                          <div className="text-nano text-muted">均值 T+5</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.long_stats.avg_t5_pct != null ? (
                              <DeltaText value={ledgerState.data.long_stats.avg_t5_pct} />
                            ) : (
                              "—"
                            )}
                          </div>
                        </div>
                      </div>
                    </div>

                    <div className="rounded-subcard border border-line/70 bg-panelAlt/65 px-3.5 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-micro font-semibold text-ink">
                          防守拦截信号（BEAR_DEFENSE）
                        </span>
                        <Pill
                          tone={
                            ledgerState.data.defense_stats.effectiveness_pct == null
                              ? "neutral"
                              : ledgerState.data.defense_stats.effectiveness_pct >= 50
                                ? "positive"
                                : "caution"
                          }
                        >
                          有效率{" "}
                          {ledgerState.data.defense_stats.effectiveness_pct != null
                            ? `${ledgerState.data.defense_stats.effectiveness_pct.toFixed(1)}%`
                            : "待结算"}
                        </Pill>
                      </div>
                      <div className="num mt-2 grid grid-cols-3 gap-2 text-micro">
                        <div>
                          <div className="text-nano text-muted">有效 / 已结算</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.defense_stats.effective_hits} /{" "}
                            {ledgerState.data.defense_stats.settled}
                          </div>
                        </div>
                        <div>
                          <div className="text-nano text-muted">均值 EOD</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.defense_stats.avg_eod_pct != null ? (
                              <DeltaText value={ledgerState.data.defense_stats.avg_eod_pct} />
                            ) : (
                              "—"
                            )}
                          </div>
                        </div>
                        <div>
                          <div className="text-nano text-muted">均值 MAE</div>
                          <div className="font-semibold text-ink">
                            {ledgerState.data.defense_stats.avg_mae_pct != null ? (
                              <DeltaText value={ledgerState.data.defense_stats.avg_mae_pct} />
                            ) : (
                              "—"
                            )}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Brier Self-Scoring & T1-before-Stop Calibration Card */}
                  <BrierCalibrationCard calibration={ledgerState.data.calibration} />

                  {ledgerState.data.items.length === 0 ? (
                    <EmptyBlock
                      title="近 30 日暂无已触发的预警或趋势信号记录"
                      description="当价格/均线穿越预警或缠论趋势异动触发时，系统会自动静默入账并按已收盘日线追踪后续收益。"
                    />
                  ) : (
                    <div className="overflow-x-auto rounded-subcard border border-line/70">
                      <table className="w-full min-w-[640px] border-collapse text-left text-micro">
                        <thead>
                          <tr className="border-b border-line bg-surfaceMuted/60 text-nano text-muted">
                            <th className="px-3 py-2 font-medium">标的 / 信号</th>
                            <th className="px-3 py-2 font-medium">方向</th>
                            <th className="px-3 py-2 font-medium">触发价</th>
                            <th className="px-3 py-2 font-medium">EOD</th>
                            <th className="px-3 py-2 font-medium">T+3</th>
                            <th className="px-3 py-2 font-medium">T+5</th>
                            <th className="px-3 py-2 font-medium">MAE / MFE</th>
                            <th className="px-3 py-2 font-medium">状态</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-line/60">
                          {ledgerState.data.items.map((item) => {
                            const ccy = inferCurrencyFromSymbol(item.symbol);
                            return (
                              <tr key={item.id} className="hover:bg-accentSoft/20">
                                <td className="px-3 py-2">
                                  <Link
                                    href={`/stock/${encodeURIComponent(item.symbol)}`}
                                    className="font-semibold text-ink hover:text-accent"
                                  >
                                    {item.symbol}
                                  </Link>
                                  <div className="text-nano text-muted">
                                    {item.signal_label_zh} · {item.trigger_date}
                                  </div>
                                </td>
                                <td className="px-3 py-2">
                                  <Pill
                                    tone={item.direction === "LONG" ? "positive" : "caution"}
                                  >
                                    {item.direction === "LONG" ? "多头" : "防守"}
                                  </Pill>
                                </td>
                                <td className="num px-3 py-2 font-medium text-ink">
                                  {fmtMoney(item.entry_price, 2, ccy)}
                                </td>
                                <td className="num px-3 py-2">
                                  {item.ret_eod_pct != null ? (
                                    <DeltaText value={item.ret_eod_pct} />
                                  ) : (
                                    <span className="text-muted">—</span>
                                  )}
                                </td>
                                <td className="num px-3 py-2">
                                  {item.ret_t3_pct != null ? (
                                    <DeltaText value={item.ret_t3_pct} />
                                  ) : (
                                    <span className="text-muted">—</span>
                                  )}
                                </td>
                                <td className="num px-3 py-2">
                                  {item.ret_t5_pct != null ? (
                                    <DeltaText value={item.ret_t5_pct} />
                                  ) : (
                                    <span className="text-muted">—</span>
                                  )}
                                </td>
                                <td className="num px-3 py-2 text-nano">
                                  <span className="text-negative">
                                    {item.mae_pct != null ? `${item.mae_pct.toFixed(1)}%` : "—"}
                                  </span>
                                  <span className="mx-1 text-muted">/</span>
                                  <span className="text-positive">
                                    {item.mfe_pct != null
                                      ? `${item.mfe_pct >= 0 ? "+" : ""}${item.mfe_pct.toFixed(1)}%`
                                      : "—"}
                                  </span>
                                </td>
                                <td className="px-3 py-2">
                                  {item.settled ? (
                                    <Pill tone={item.outcome_hit ? "positive" : "negative"}>
                                      {item.direction === "LONG"
                                        ? item.outcome_hit
                                          ? "命中"
                                          : "未达"
                                        : item.outcome_hit
                                          ? "有效拦截"
                                          : "误报"}
                                    </Pill>
                                  ) : (
                                    <Pill tone="neutral">待收盘结算</Pill>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </Card>
          ) : null}

          {tab === "brief" ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <SegmentedTabs<"daily" | "weekly">
                  ariaLabel="切换投研晨报与每周复盘归因周报"
                  size="sm"
                  value={reportMode}
                  onChange={setReportMode}
                  items={[
                    { id: "daily", label: "每日投研晨报 (08:00 BJT)" },
                    { id: "weekly", label: "每周复盘归因周报 (周六自动归档)" },
                  ]}
                />
              </div>

              {reportMode === "weekly" ? (
                <WeeklyDigestCard />
              ) : (
                <Card>
                  <CardHeader
                    className={CARD_HEAD}
                    title="结构化投研日报"
                    description="由量化规则根据当前行情与信号汇总，不是主观预测。"
                    aside={
                      <div className="flex items-center gap-2">
                        {brief.state === "ready" && brief.data.date ? (
                          <Badge tone="neutral">{brief.data.date}</Badge>
                        ) : null}
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={generateBrief}
                          loading={generating}
                          icon={<Sparkles className="h-3.5 w-3.5" />}
                        >
                          重新生成
                        </Button>
                      </div>
                    }
                  />
                  {brief.state === "loading" ? (
                    <LoadingBlock label="正在拉取最新投研日报…" rows={5} />
                  ) : null}
                  {brief.state === "error" ? (
                    <ErrorBlock
                      title="日报读取失败"
                      message={`${brief.error}${brief.code ? `（${brief.code}）` : ""}`}
                      retrying={generating}
                      onRetry={() => loadBrief(true)}
                    />
                  ) : null}
                  {brief.state === "ready" ? (
                    !brief.data.markdown ? (
                      <EmptyBlock
                        title="今日尚未生成投研日报"
                        description="点击右上角「重新生成」，系统将按最新跨市场行情与信号组装完整日报。"
                        action={
                          <Button
                            size="sm"
                            variant="primary"
                            onClick={generateBrief}
                            loading={generating}
                          >
                            立即生成今日日报
                          </Button>
                        }
                      />
                    ) : (
                      <>
                        {brief.data.status === "CACHED" ? (
                          <div className="px-4 pt-2">
                            <Notice tone="info">
                              当前展示的是今日已生成快照，如需按最新行情更新，可点击右上角「重新生成」。
                            </Notice>
                          </div>
                        ) : null}
                        <div className="px-4 py-3">
                          <BriefMarkdown markdown={brief.data.markdown} />
                        </div>
                      </>
                    )
                  ) : null}
                </Card>
              )}
            </div>
          ) : null}
        </div>
      </MotionPanel>

      {/* Kept mounted so Apple scale-fade exit transition completes cleanly */}
      <TradePlanModal
        plan={activeWebhookPlan ?? activePlan?.trade_plan ?? null}
        open={Boolean(activeWebhookPlan || activePlan?.trade_plan)}
        onClose={() => {
          setActiveWebhookPlan(null);
          setActivePlan(null);
        }}
        onExecuted={() => {
          setActiveWebhookPlan(null);
          setActivePlan(null);
          loadSignals(true);
        }}
      />

      <PriceAlertModal
        open={alertModalOpen}
        onClose={() => setAlertModalOpen(false)}
        onCreated={() => {
          void loadAlerts();
          if (tab !== "alerts") switchTab("alerts");
        }}
      />

      <ConfirmDialog
        open={Boolean(deletingAlert)}
        tone="danger"
        title="确认删除该预警规则？"
        description={
          deletingAlert
            ? `删除后系统将不再监控「${deletingAlert.summary_zh}」。该操作不可撤销。`
            : ""
        }
        confirmLabel="确认删除"
        loading={deleteBusy}
        onConfirm={confirmDeleteAlert}
        onCancel={() => setDeletingAlert(null)}
      />
    </div>
  );
}

export default function SignalCenterPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在加载信号中心…" rows={4} />}>
      <SignalCenterContent />
    </Suspense>
  );
}

function SignalRow({
  item,
  onOpenPlan,
}: {
  item: SignalItem;
  onOpenPlan?: () => void;
}) {
  const level = item.decision.level;
  const [showDetail, setShowDetail] = useState(false);
  const quoteOk = item.data_quality?.quote_quality !== "UNAVAILABLE";
  const ccy = inferCurrencyFromSymbol(item.symbol);
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5 px-4 py-2.5 transition-colors duration-fast hover:bg-accent/[0.035]">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <Pill tone={LEVEL_TONE[level]}>{LEVEL_LABEL[level]}</Pill>
          <Link
            href={`/stock/${encodeURIComponent(item.symbol)}`}
            className="num text-body font-semibold leading-tight text-ink hover:text-accentStrong"
          >
            {item.symbol}
          </Link>
          <span className="truncate text-micro text-muted">{item.name}</span>
          {item.data_quality?.quote_quality ? (
            <QualityBadge quality={item.data_quality.quote_quality} asOf={item.price_as_of} />
          ) : null}
        </div>
        <div className="mt-1 text-label font-medium text-inkSoft">{item.decision.title}</div>
        <p className="mt-0.5 max-w-3xl text-micro text-muted">{item.decision.rationale}</p>
        {level === "L1" ? (
          <div className="mt-1.5">
            <button
              type="button"
              onClick={() => setShowDetail((prev) => !prev)}
              aria-expanded={showDetail}
              aria-controls={`risk-detail-${item.symbol}`}
              className="pressable inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-nano font-medium text-negative hover:bg-negativeSoft"
            >
              <AlertTriangle className="h-3 w-3" aria-hidden />
              <span>{showDetail ? "收起风险明细" : "查看风险明细"}</span>
              <ChevronToggle open={showDetail} />
            </button>
            <Collapsible open={showDetail}>
              <dl
                id={`risk-detail-${item.symbol}`}
                className="mt-1.5 space-y-1 rounded-subcard border border-negative/20 bg-negativeSoft/45 px-3 py-2 text-micro"
              >
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">处置要求</dt>
                  <dd className="text-inkSoft" title={item.decision.action_required}>
                    {labelClean(ACTION_LABEL, item.decision.action_required) || "后端未返回处置要求"}
                  </dd>
                </div>
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">紧急度</dt>
                  <dd className="text-inkSoft" title={item.decision.urgency}>
                    {labelClean(URGENCY_LABEL, item.decision.urgency) || "未标注"}
                  </dd>
                </div>
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">评估时间</dt>
                  <dd className="num text-inkSoft">{formatDateTime(item.decision.evaluated_at) || "—"}</dd>
                </div>
              </dl>
            </Collapsible>
          </div>
        ) : null}
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-micro text-muted">
          <span>
            投资 <span className="num text-inkSoft">{fmtNumber(item.scores.investment, 0)}</span>
          </span>
          <span>
            时机 <span className="num text-inkSoft">{fmtNumber(item.scores.timing, 0)}</span>
          </span>
          <span>
            风险 <span className="num text-inkSoft">{fmtNumber(item.scores.risk, 0)}</span>
          </span>
          <span>
            综合 <span className="num text-inkSoft">{fmtNumber(item.scores.composite, 0)}</span>
          </span>
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1.5">
        <div className="flex items-baseline justify-end gap-2">
          {quoteOk ? (
            <>
              <span className="num text-body font-semibold text-ink">{fmtMoney(item.price, 2, ccy)}</span>
              <DeltaText value={item.change_percent} />
            </>
          ) : (
            <span className="text-nano text-muted">价格不可用</span>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          <Button href={`/stock/${encodeURIComponent(item.symbol)}`} size="sm" variant="secondary">
            查看研究
          </Button>
          {onOpenPlan && item.trade_plan ? (
            <Button size="sm" variant="primary" onClick={onOpenPlan}>
              复核计划
            </Button>
          ) : null}
        </div>
      </div>
    </li>
  );
}
