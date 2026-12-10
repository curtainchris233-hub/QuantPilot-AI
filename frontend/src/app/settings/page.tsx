"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Database,
  Download,
  Lock,
  Plug,
  RefreshCw,
  ShieldCheck,
  Wifi,
} from "lucide-react";
import {
  ApiError,
  exportDiagnosticsBundle,
  fetchAdaptersStatus,
  fetchConfig,
  fetchDataStatus,
  fetchHealth,
  fetchReachability,
  fetchShadowAutopilotStatus,
  getDesktopBridge,
  type AdapterStatus,
  type AppConfig,
  type EngineAutopilotStatusResponse,
  type ReachabilityProbe,
  type SubsystemV2Key,
} from "@/lib/api";
import { DatasetImportExportCard } from "@/components/DatasetImportExportCard";
import { DataSourceCatalogCard } from "@/components/DataSourceCatalogCard";
import { SystemReliabilityCard } from "@/components/SystemReliabilityCard";
import {
  SettingsCategoryNav,
  settingsPanelId,
  settingsTabId,
  type SettingsCategoryKey,
} from "@/features/settings/SettingsCategoryNav";
import {
  SettingsAppearanceZone,
  type SettingsAppearanceValues,
} from "@/features/settings/SettingsAppearanceZone";
import { SettingsStatusRail } from "@/features/settings/SettingsStatusRail";
import { CloudConnectionsPanel } from "@/features/settings/CloudConnectionsPanel";
import { CloudCronPipelinesCard } from "@/features/settings/CloudCronPipelinesCard";
import { BuildVersionCard } from "@/features/settings/BuildVersionCard";
import { NotificationPolicyPanel } from "@/features/settings/NotificationPolicyPanel";
import { ScoringWeightsCard } from "@/features/settings/ScoringWeightsCard";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  formatDateTime,
} from "@/components/ui";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import {
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import { liveRestrictionLabelZh } from "@/lib/accessCapabilities";
import {
  classifyHealthStatus,
  isHealthyProbeStatus,
  normalizeProbeStatus,
} from "@/lib/healthPresentation";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";

const DENSE_TABLE = "[&_th]:py-1";

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

type Health = Awaited<ReturnType<typeof fetchHealth>>;
type DataSource = {
  source: string;
  status: string;
  latency_ms: number | null;
  error_count: number;
  error_count_is_cumulative?: boolean | null;
  cumulative_error_count_note_zh?: string | null;
  last_sync: string | null;
  last_success: string | null;
  last_failure: string | null;
  last_success_age_seconds?: number | null;
  last_failure_age_seconds?: number | null;
  current_state?: string | null;
  is_current_failure?: boolean | null;
  fault_class?: string | null;
  fault_label_zh?: string | null;
  retryable?: boolean | null;
  cooldown_remaining_s?: number | null;
  message_zh?: string | null;
  details?: string | null;
};

function faultCellText(d: DataSource): string {
  if (d.is_current_failure !== true) return "无";
  const label = d.fault_label_zh || "未知故障";
  if (d.retryable === true) return `${label} · 可重试`;
  if (d.retryable === false) return `${label} · 需处理`;
  return label;
}

function ageText(seconds?: number | null): string | null {
  if (seconds == null || !Number.isFinite(seconds)) return null;
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} 秒前`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} 小时前`;
  return `${Math.round(seconds / 86400)} 天前`;
}

const SUBSYSTEM_V2_LIST: { key: SubsystemV2Key; label: string; desc: string }[] = [
  { key: "auth", label: "访问模式与权限", desc: "区分公开研究、本地研究与管理员模式" },
  { key: "local_engine", label: "量化计算引擎", desc: "历史回测、走势分析与后台任务运行" },
  { key: "data_feeds", label: "多市场行情源", desc: "美股、港股、A 股与加密行情接入状态" },
  { key: "cloud_api", label: "云端同步服务", desc: "自选清单、界面偏好与策略草稿同步" },
  { key: "background_scan", label: "后台巡检任务", desc: "跨市场定时扫描与缓存更新" },
  { key: "daily_report_scheduler", label: "每日早报定时", desc: "按已保存的发送时间自动生成投研行动早报" },
  { key: "notification_channels", label: "消息提醒通道", desc: "交易机会邮件与外部通知推送" },
  { key: "broker_execution", label: "券商实盘安全锁", desc: "实盘通道默认关闭，仅授权后启用" },
  { key: "database", label: "数据存储服务", desc: "策略账本、持仓与历史记录持久化" },
];

const RAIL_SERVICE_ROWS: { key: SubsystemV2Key; label: string }[] = [
  { key: "data_feeds", label: "实时行情服务" },
  { key: "database", label: "基础数据服务" },
  { key: "local_engine", label: "策略计算服务" },
  { key: "notification_channels", label: "信号推送服务" },
];

function shortSubsystemStatus(raw?: string | null): {
  statusText: string;
  tone: "positive" | "caution" | "negative" | "neutral";
} {
  const presentation = classifyHealthStatus(raw);
  return {
    statusText: presentation.labelZh,
    tone:
      presentation.tone === "accent" || presentation.tone === "neutral"
        ? "neutral"
        : presentation.tone,
  };
}

function normalizeSettingsTab(raw: string | null): SettingsCategoryKey {
  switch ((raw || "").trim().toLowerCase()) {
    case "integrations":
      return "integrations";
    case "data":
      return "data";
    case "notifications":
      return "notifications";
    case "account":
    case "security":
    case "system":
      return "account";
    case "appearance":
    case "trading_risk":
      return "appearance";
    default:
      return "integrations";
  }
}

export default function SettingsPage() {
  const { toast } = useToast();
  const {
    ready,
    role,
    accessTier,
    runtimeMode,
    gatewayAuthEnabled,
    canAccessPrivate,
    canManageCloud,
    canManagePaperAccount,
    liveChannelEnabled,
    canExecuteLive,
    canPlaceRealOrders,
    requiresSecondConfirmation,
    liveRestrictionReason,
    canMutateLocalResearch,
    sessionError,
    refreshHealth,
  } = useViewer();
  const {
    theme,
    setTheme,
    clarity,
    setClarity,
    privacyMasked,
    setPrivacyMasked,
    marketColorScheme,
    setMarketColorScheme,
  } = usePreferences();

  const [category, setCategory] = useState<SettingsCategoryKey>("integrations");

  useEffect(() => {
    try {
      const tab = new URLSearchParams(window.location.search).get("tab");
      if (tab) {
        setCategory(normalizeSettingsTab(tab));
      }
    } catch {
      /* ignore */
    }
  }, []);

  const handleCategoryChange = useCallback((next: SettingsCategoryKey) => {
    const normalized = normalizeSettingsTab(next);
    setCategory(normalized);
    if (typeof window !== "undefined") {
      const nextUrl =
        normalized === "integrations"
          ? "/settings"
          : `/settings?tab=${encodeURIComponent(normalized)}`;
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, []);

  const [baseCurrency, setBaseCurrency] = useState<DisplayCurrency>("CNY");
  useEffect(() => {
    setBaseCurrency(readSavedBaseCurrency("CNY"));
  }, []);

  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [reachability, setReachability] = useState<LoadState<ReachabilityProbe>>({
    state: "loading",
  });
  const [probingReachability, setProbingReachability] = useState(false);

  const [adapters, setAdapters] = useState<LoadState<Record<string, AdapterStatus>>>({
    state: "loading",
  });
  const [dataStatus, setDataStatus] = useState<LoadState<DataSource[]>>({ state: "loading" });
  const [autopilot, setAutopilot] = useState<EngineAutopilotStatusResponse | null>(null);
  const [config, setConfig] = useState<LoadState<AppConfig>>({ state: "loading" });

  const [persisted, setPersisted] = useState<boolean | null>(null);
  const [persistenceHealthy, setPersistenceHealthy] = useState<boolean | null>(null);

  const [refreshing, setRefreshing] = useState(false);
  const [showDevDiag, setShowDevDiag] = useState(false);
  const [exportingDiag, setExportingDiag] = useState(false);

  const handleExportDiagnostics = useCallback(async () => {
    setExportingDiag(true);
    try {
      const bundle = await exportDiagnosticsBundle();
      const desktopBridge = getDesktopBridge();
      if (desktopBridge?.exportDiagnosticsFile) {
        await desktopBridge.exportDiagnosticsFile(bundle);
      } else {
        const blob = new Blob([JSON.stringify(bundle, null, 2)], {
          type: "application/json;charset=utf-8",
        });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `quantpilot-diagnostics-redacted-${new Date().toISOString().slice(0, 10)}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }
      toast({
        tone: "success",
        title: "已导出脱敏诊断包（零密钥泄露）",
        description: "诊断包仅包含版本、子系统健康快照与脱敏遥测，不含 API Key、Cookie 或 Token。",
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "导出诊断包失败",
        description: err?.message || "请检查后端诊断服务状态后重试。",
      });
    } finally {
      setExportingDiag(false);
    }
  }, [toast]);

  const runReachabilityProbe = useCallback(
    async (notify = false) => {
      setProbingReachability(true);
      try {
        const probe = await fetchReachability();
        setReachability({ state: "ready", data: probe });
        if (notify) {
          const probeStatus = normalizeProbeStatus(probe.status);
          const isHealthyProbe = isHealthyProbeStatus(probe.status);
          const isPublicSnap =
            !canAccessPrivate ||
            accessTier === "PUBLIC_READ_ONLY" ||
            probe.viewer_role === "public";
          toast({
            tone: isHealthyProbe || (isPublicSnap && probe.stages?.cache?.ok) ? "success" : "warn",
            title: isHealthyProbe
              ? `三段式连通诊断通过（总耗时 ${Math.round(probe.total_latency_ms)} ms）`
              : isPublicSnap && probe.stages?.cache?.ok
                ? `公开快照模式连通正常（总耗时 ${Math.round(probe.total_latency_ms)} ms）`
                : probeStatus
                  ? `连通诊断未完全通过（${probeStatus}）`
                  : "连通诊断返回状态未知",
          });
        }
      } catch (e) {
        const err = e as ApiError;
        setReachability({
          state: "error",
          error: err?.message || "无法连接后端连通探针",
          code: err?.code,
        });
        if (notify) {
          toast({
            tone: "danger",
            title: "网络连通探针失败",
            description: err?.message || "请确认 API 服务已启动。",
          });
        }
      } finally {
        setProbingReachability(false);
      }
    },
    [accessTier, canAccessPrivate, toast],
  );

  const loadAll = useCallback(
    async (silent = false, allowAdmin = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setHealth({ state: "loading" });
        setReachability({ state: "loading" });
        setDataStatus({ state: "loading" });
        if (allowAdmin) {
          setAdapters({ state: "loading" });
          setConfig({ state: "loading" });
        }
      }

      const [hRes, rRes, dRes, apRes] = await Promise.allSettled([
        fetchHealth(),
        fetchReachability(),
        fetchDataStatus(),
        fetchShadowAutopilotStatus(),
      ]);
      const failedLabels: string[] = [];

      if (hRes.status === "fulfilled") {
        setHealth({ state: "ready", data: hRes.value });
      } else {
        failedLabels.push("系统健康");
        const err = hRes.reason as ApiError;
        setHealth({ state: "error", error: err?.message || "健康检查失败", code: err?.code });
      }

      if (rRes.status === "fulfilled") {
        setReachability({ state: "ready", data: rRes.value });
      } else {
        failedLabels.push("连通探针");
        const err = rRes.reason as ApiError;
        setReachability({
          state: "error",
          error: err?.message || "连通探针失败",
          code: err?.code,
        });
      }

      if (dRes.status === "fulfilled") {
        setDataStatus({ state: "ready", data: dRes.value as DataSource[] });
      } else {
        failedLabels.push("数据源状态");
        const err = dRes.reason as ApiError;
        setDataStatus({ state: "error", error: err?.message || "读取数据源失败", code: err?.code });
      }

      if (apRes.status === "fulfilled") {
        setAutopilot(apRes.value);
      }

      if (allowAdmin) {
        const [aRes, cRes] = await Promise.allSettled([fetchAdaptersStatus(), fetchConfig()]);
        if (aRes.status === "fulfilled") {
          setAdapters({ state: "ready", data: aRes.value.adapters || {} });
        } else {
          failedLabels.push("扩展模块状态");
          const err = aRes.reason as ApiError;
          setAdapters({ state: "error", error: err?.message || "读取集成失败", code: err?.code });
        }

        if (cRes.status === "fulfilled") {
          setConfig({ state: "ready", data: cRes.value.config });
          setPersisted(cRes.value.persisted);
          setPersistenceHealthy(
            cRes.value.persistence_healthy !== undefined
              ? Boolean(cRes.value.persistence_healthy)
              : cRes.value.persisted !== false,
          );
        } else {
          failedLabels.push("系统配置");
          const err = cRes.reason as ApiError;
          setConfig({ state: "error", error: err?.message || "读取配置失败", code: err?.code });
        }
      }

      if (silent) {
        setRefreshing(false);
        void refreshHealth();
        if (failedLabels.length > 0) {
          toast({
            tone: "warn",
            title: "刷新完成，但部分状态读取失败",
            description: `${failedLabels.join("、")}未更新，不能把未返回的项目当作正常。`,
            durationMs: 4200,
          });
        } else {
          toast({ tone: "success", title: "系统健康与配置状态已刷新", durationMs: 2400 });
        }
      }
    },
    [refreshHealth, toast],
  );

  useEffect(() => {
    if (!ready) return;
    void loadAll(false, canAccessPrivate);
  }, [ready, canAccessPrivate, loadAll]);

  const roleTone: "accent" | "neutral" =
    role === "admin" || role === "local_owner" ? "accent" : "neutral";

  const applyAppearance = useCallback(
    (next: SettingsAppearanceValues) => {
      if (next.theme !== theme) setTheme(next.theme);
      if (next.marketColorScheme !== marketColorScheme) {
        setMarketColorScheme(next.marketColorScheme);
      }
      if (next.clarity !== clarity) setClarity(next.clarity);
      if (next.baseCurrency !== baseCurrency) {
        setBaseCurrency(next.baseCurrency);
        saveBaseCurrency(next.baseCurrency);
      }
      if (next.privacyMasked !== privacyMasked) setPrivacyMasked(next.privacyMasked);
      toast({
        tone: "success",
        title: "外观偏好已保存",
        description: "已写入本机偏好，立即生效，刷新或重开页面后保持。",
        durationMs: 2800,
      });
    },
    [
      baseCurrency,
      clarity,
      marketColorScheme,
      privacyMasked,
      setClarity,
      setMarketColorScheme,
      setPrivacyMasked,
      setTheme,
      theme,
      toast,
    ],
  );

  const adapterEntries = adapters.state === "ready" ? Object.entries(adapters.data) : [];
  const runtimeLabel =
    runtimeMode === "local_research"
      ? "本地研究模式"
      : runtimeMode === "cloud"
        ? "云端托管模式"
        : "开发模式";
  const roleLabel = !ready
    ? "身份检测中"
    : role === "admin"
      ? "管理员"
      : role === "local_owner"
        ? "本地研究所有者"
        : "访客浏览";
  const accessTierLabel =
    accessTier === "ADMIN"
      ? "管理员"
      : accessTier === "LOCAL_RESEARCH"
        ? "本地研究"
        : accessTier === "LOCAL_DEV"
          ? "本地开发"
          : accessTier === "PUBLIC_READ_ONLY"
            ? "公开只读"
            : "检测中";

  const dbStageDetail =
    reachability.state === "ready"
      ? (reachability.data.stages?.database as { detail?: string } | undefined)?.detail
      : undefined;

  const isPublicSnapshotMode =
    !canAccessPrivate ||
    accessTier === "PUBLIC_READ_ONLY" ||
    (reachability.state === "ready" &&
      (reachability.data.viewer_role === "public" ||
        String(dbStageDetail || "").includes("不直连私有")));

  const railServices = RAIL_SERVICE_ROWS.map((meta) => {
    const item = health.state === "ready" ? health.data.subsystems_v2?.[meta.key] : undefined;
    if (
      meta.key === "database" &&
      isPublicSnapshotMode &&
      (!item?.status ||
        ["OFFLINE", "SNAPSHOT_ONLY", "PUBLIC_SNAPSHOT", "NOT_CONNECTED"].includes(
          item.status.toUpperCase(),
        ))
    ) {
      return {
        key: meta.key,
        label: meta.label,
        statusText: "快照隔离",
        tone: "neutral" as const,
        detail: "公开只读模式不直连私有库，仅读取脱敏公开快照",
      };
    }
    const short = shortSubsystemStatus(item?.status);
    return {
      key: meta.key,
      label: meta.label,
      statusText: short.statusText,
      tone: short.tone,
      detail: [item?.label_zh, item?.message, item?.detail].filter(Boolean).join(" · ") || undefined,
    };
  });

  const servicesState: "loading" | "ready" | "error" =
    health.state === "loading" ? "loading" : health.state === "error" ? "error" : "ready";
  const reachabilityStatus =
    reachability.state === "ready"
      ? normalizeProbeStatus(reachability.data.status)
      : "";
  const reachabilityHealthy =
    reachability.state === "ready" && isHealthyProbeStatus(reachability.data.status);
  const reachabilityDegraded = reachabilityStatus.startsWith("DEGRADED");
  const reachabilityOffline = reachabilityStatus === "OFFLINE" || reachabilityStatus === "DOWN";

  const dbStageOk = reachability.state === "ready" ? reachability.data.stages?.database?.ok : undefined;
  const dbStageIsolated = dbStageOk === false && isPublicSnapshotMode;

  return (
    <div className={`min-w-0 space-y-3 ${DENSE_TABLE}`}>
      {/* 标题行 */}
      <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
        <div>
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">系统设置</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-micro text-muted">
            <span>云端运行 · 无需本机常驻</span>
            <Pill tone="neutral" title="运行模式与当前身份来自后端会话">
              {runtimeLabel} · {roleLabel}
            </Pill>
          </div>
        </div>
      </div>

      {/* 顶部 5 个横向页签（服务接入 | 数据与任务 | 邮件与提醒 | 账户与安全 | 外观偏好） */}
      <SettingsCategoryNav value={category} onChange={handleCategoryChange} />

      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(290px,344px)]">
        {/* 主内容区 */}
        <div className="min-w-0 space-y-3">
          {/* ================================================= 1. 服务接入（默认） */}
          {category === "integrations" ? (
            <section
              role="tabpanel"
              id={settingsPanelId("integrations")}
              aria-labelledby={settingsTabId("integrations")}
              aria-label="服务接入"
              tabIndex={-1}
              className="space-y-3"
            >
              <CloudConnectionsPanel canAccessPrivate={canAccessPrivate} />
            </section>
          ) : null}

          {/* ================================================= 2. 数据与任务 */}
          {category === "data" ? (
            <section
              role="tabpanel"
              id={settingsPanelId("data")}
              aria-labelledby={settingsTabId("data")}
              aria-label="数据与任务"
              tabIndex={-1}
              className="space-y-3"
            >
              <CloudCronPipelinesCard
                health={health.state === "ready" ? health.data : null}
                autopilot={autopilot}
              />
              <DataSourceCatalogCard />
              <DatasetImportExportCard canMutate={canMutateLocalResearch} />
            </section>
          ) : null}

          {/* ================================================= 3. 邮件与提醒 */}
          {category === "notifications" ? (
            <section
              role="tabpanel"
              id={settingsPanelId("notifications")}
              aria-labelledby={settingsTabId("notifications")}
              aria-label="邮件与提醒"
              tabIndex={-1}
              className="space-y-3"
            >
              <NotificationPolicyPanel
                canAccessPrivate={canAccessPrivate}
                onGoToIntegrations={() => handleCategoryChange("integrations")}
              />
            </section>
          ) : null}

          {/* ================================================= 4. 账户与安全 */}
          {category === "account" || category === "system" ? (
            <section
              role="tabpanel"
              id={settingsPanelId("account")}
              aria-labelledby={settingsTabId("account")}
              aria-label="账户与安全"
              tabIndex={-1}
              className="space-y-3"
            >
              {sessionError ? (
                <Notice tone="danger" title="会话与权限未能确认">
                  <span className="text-micro">
                    {sessionError}。权限已按最低级别处理，角色、模拟管理和实盘能力均不能视为已授权。
                  </span>
                </Notice>
              ) : null}

              <BuildVersionCard health={health.state === "ready" ? health.data : null} />

              {/* 账户身份与执行安全锁 */}
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2 text-body">
                      <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                      <span>当前身份与安全锁边界</span>
                      <Pill tone={canAccessPrivate ? "positive" : "neutral"}>
                        {role === "admin"
                          ? "管理员角色 · 配置权限"
                          : role === "local_owner"
                            ? "本地研究身份"
                            : "访客浏览 · 只读公开数据"}
                      </Pill>
                    </span>
                  }
                  description="以下状态来自后端会话与能力探测，不提供越权开关；实盘通道在网页端始终锁定关闭。"
                  aside={
                    <div className="flex flex-wrap items-center gap-1.5">
                      {canAccessPrivate ? (
                        <Button
                          variant="secondary"
                          size="sm"
                          loading={exportingDiag}
                          icon={<Download className="h-3.5 w-3.5" aria-hidden />}
                          onClick={() => void handleExportDiagnostics()}
                        >
                          导出脱敏诊断包
                        </Button>
                      ) : null}
                      {role === "public" ? (
                        <Button
                          variant="primary"
                          size="sm"
                          href="/login?next=%2Fsettings%3Ftab%3Daccount"
                          icon={<Lock className="h-3.5 w-3.5" aria-hidden />}
                        >
                          管理员登录
                        </Button>
                      ) : null}
                    </div>
                  }
                />
                <dl className="grid gap-x-6 border-t border-line px-4 py-2 sm:grid-cols-2">
                  <Row label="当前角色" pill={{ tone: roleTone, text: roleLabel }} />
                  <Row label="访问级别" value={accessTierLabel} />
                  <Row label="运行模式" value={runtimeLabel} />
                  <Row
                    label="云端管理"
                    pill={{
                      tone: canManageCloud ? "positive" : "neutral",
                      text: canManageCloud ? "允许" : "未授权",
                    }}
                  />
                  <Row
                    label="模拟盘管理"
                    pill={{
                      tone: canManagePaperAccount ? "positive" : "neutral",
                      text: canManagePaperAccount ? "允许" : "只读浏览",
                    }}
                  />
                  <Row
                    label="实盘通道"
                    pill={{
                      tone: liveChannelEnabled ? "caution" : "neutral",
                      text: liveChannelEnabled ? "后端报告可用 · 前端锁定" : "固定关闭",
                    }}
                    detail={liveRestrictionLabelZh(liveRestrictionReason)}
                  />
                  <Row
                    label="真实下单许可"
                    pill={{
                      tone: "neutral",
                      text: canPlaceRealOrders ? "已授权" : "不提供 · 前端硬锁",
                    }}
                    detail={
                      canExecuteLive
                        ? "当前网页端不暴露任何真实下单入口"
                        : "管理员角色本身不授予实盘许可"
                    }
                  />
                  <Row
                    label="本地研究配置"
                    pill={{
                      tone: canMutateLocalResearch ? "positive" : "neutral",
                      text: canMutateLocalResearch ? "允许" : "未授权",
                    }}
                  />
                  <Row
                    label="登录网关"
                    pill={{
                      tone: gatewayAuthEnabled ? "positive" : "neutral",
                      text: gatewayAuthEnabled ? "已开启" : "本地免登录",
                    }}
                  />
                  <Row
                    label="二次确认要求"
                    pill={{
                      tone: requiresSecondConfirmation ? "positive" : "caution",
                      text: requiresSecondConfirmation ? "必须确认" : "未要求",
                    }}
                  />
                </dl>
                <ul className="space-y-1 border-t border-line bg-panelAlt/35 px-4 py-3 text-nano leading-relaxed text-inkSoft">
                  <li>· 访客可浏览全部公开行情、选股、回测、模拟盘与链上风控，并在本机浏览器保存外观、自选与预警规则。</li>
                  <li>· 密钥安全：服务端仅返回「已配置 / 掩码」，明文 API Key 永不回显，亦不写入前端日志与诊断包。</li>
                  <li>· 实盘安全锁：无论角色为何，网页端不提供任何一键实盘下单入口。</li>
                </ul>
              </Card>

              {/* 服务连通性自检（关键修复：公开快照模式下阶段 2 显示中性「快照隔离（不直连私有库）」） */}
              <Card data-testid="reachability-diagnostic-card">
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2 text-body">
                      <Wifi className="h-4 w-4 text-accent" aria-hidden />
                      <span>服务连通性自检</span>
                      {reachability.state === "ready" ? (
                        <Pill
                          tone={
                            reachabilityHealthy
                              ? "positive"
                              : reachabilityDegraded
                                ? "neutral"
                                : reachabilityOffline
                                  ? "negative"
                                  : "neutral"
                          }
                        >
                          {reachabilityHealthy
                            ? "全链路通畅"
                            : reachabilityDegraded
                              ? "公开快照模式"
                              : reachabilityOffline
                                ? "连接离线"
                                : "连通状态未知"}
                        </Pill>
                      ) : reachability.state === "error" ? (
                        <Pill tone="negative">检测失败</Pill>
                      ) : null}
                    </span>
                  }
                  description="核验边缘网关、计算引擎、数据存储隔离状态与缓存响应耗时。"
                  aside={
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={probingReachability}
                      onClick={() => void runReachabilityProbe(true)}
                      icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                    >
                      立即运行连通诊断
                    </Button>
                  }
                />
                {reachability.state === "loading" ? (
                  <LoadingBlock label="正在探测服务连通性…" rows={2} />
                ) : reachability.state === "error" ? (
                  <ErrorBlock
                    title="后台计算服务探针未响应"
                    message={`${reachability.error}${reachability.code ? `（${reachability.code}）` : ""}。网页端正常加载，但暂时无法连接后台计算服务。`}
                    retrying={probingReachability}
                    onRetry={() => void runReachabilityProbe(true)}
                  />
                ) : (
                  <div className="grid grid-cols-1 gap-2.5 border-t border-line p-4 sm:grid-cols-3">
                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center justify-between gap-2 text-micro">
                        <span className="font-semibold text-ink">阶段 1 · API 量化进程</span>
                        <Pill
                          tone={
                            reachability.data.stages?.api_process?.ok === true
                              ? "positive"
                              : reachability.data.stages?.api_process?.ok === false
                                ? "negative"
                                : "neutral"
                          }
                        >
                          {reachability.data.stages?.api_process?.ok === true
                            ? "在线"
                            : reachability.data.stages?.api_process?.ok === false
                              ? "离线"
                              : "状态未知"}
                        </Pill>
                      </div>
                      <div className="num mt-1 text-nano text-muted">
                        版本 v{reachability.data.version || "未知"} · 角色{" "}
                        {reachability.data.viewer_role === "admin"
                          ? "管理员"
                          : reachability.data.viewer_role === "local_owner"
                            ? "本地研究所有者"
                            : reachability.data.viewer_role === "public"
                              ? "公开只读"
                              : "角色未知"}
                      </div>
                    </div>

                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center justify-between gap-2 text-micro">
                        <span className="font-semibold text-ink">阶段 2 · 数据库存储层</span>
                        <Pill
                          tone={
                            dbStageOk === true
                              ? "positive"
                              : dbStageIsolated
                                ? "neutral"
                                : dbStageOk === false
                                  ? "negative"
                                  : "neutral"
                          }
                        >
                          {dbStageOk === true
                            ? "读写正常"
                            : dbStageIsolated
                              ? "快照隔离（不直连私有库）"
                              : dbStageOk === false
                                ? "连接异常"
                                : "状态未知"}
                        </Pill>
                      </div>
                      <div className="num mt-1 text-nano text-muted">
                        {dbStageIsolated
                          ? "公开只读模式仅读取脱敏快照，隔离私有数据库"
                          : `探针耗时 ${
                              reachability.data.stages?.database?.latency_ms != null
                                ? `${reachability.data.stages.database.latency_ms.toFixed(1)} ms`
                                : "—"
                            }`}
                      </div>
                    </div>

                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center justify-between gap-2 text-micro">
                        <span className="font-semibold text-ink">阶段 3 · 行情缓存与总往返</span>
                        <Pill
                          tone={
                            reachability.data.stages?.cache?.ok === true
                              ? "positive"
                              : reachability.data.stages?.cache?.ok === false
                                ? "caution"
                                : "neutral"
                          }
                        >
                          {reachability.data.stages?.cache?.ok === true
                            ? "缓存就绪"
                            : reachability.data.stages?.cache?.ok === false
                              ? "降级直连"
                              : "状态未知"}
                        </Pill>
                      </div>
                      <div className="num mt-1 text-nano text-muted">
                        总往返{" "}
                        {typeof reachability.data.total_latency_ms === "number"
                          ? `${reachability.data.total_latency_ms.toFixed(1)} ms`
                          : "—"}{" "}
                        · {formatDateTime(reachability.data.checked_at) || "—"}
                      </div>
                    </div>
                  </div>
                )}
              </Card>

              {/* 子系统健康状态 + 诊断导出 */}
              <Card className="min-w-0 overflow-hidden">
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2 text-body">
                      <Activity className="h-4 w-4 text-accent" aria-hidden />
                      <span>系统各项功能运行状态</span>
                      <Pill tone="accent">{runtimeLabel}</Pill>
                    </span>
                  }
                  description="逐项核验鉴权、计算引擎、行情源、定时巡检、通知通道、实盘安全锁与存储状态。"
                  aside={
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={exportingDiag}
                      onClick={() => void handleExportDiagnostics()}
                      icon={<Download className="h-3.5 w-3.5" aria-hidden />}
                    >
                      导出脱敏诊断包
                    </Button>
                  }
                />
                {health.state === "loading" ? (
                  <LoadingBlock label="正在检查各项功能运行状态…" rows={3} />
                ) : health.state === "error" ? (
                  <ErrorBlock
                    title="功能状态读取失败"
                    message={health.error}
                    retrying={refreshing}
                    onRetry={() => void loadAll(true, canAccessPrivate)}
                  />
                ) : (
                  <div className="grid grid-cols-1 gap-2 border-t border-line p-4 sm:grid-cols-2 lg:grid-cols-3">
                    {SUBSYSTEM_V2_LIST.map((meta) => {
                      const sub = health.data.subsystems_v2?.[meta.key];
                      const isPublicDbIsolated =
                        meta.key === "database" &&
                        isPublicSnapshotMode &&
                        health.data.database_connected !== true;
                      const rawStatus = (
                        sub?.status ||
                        (meta.key === "database" && typeof health.data.database_connected === "boolean"
                          ? health.data.database_connected
                            ? "OK"
                            : isPublicDbIsolated
                              ? "SNAPSHOT_ONLY"
                              : "OFFLINE"
                          : "UNKNOWN")
                      ).toUpperCase();
                      const presentation = classifyHealthStatus(
                        isPublicDbIsolated && rawStatus === "OFFLINE" ? "SNAPSHOT_ONLY" : rawStatus,
                      );
                      const tone =
                        presentation.tone === "accent" ? "neutral" : presentation.tone;
                      const labelText = isPublicDbIsolated
                        ? "快照隔离"
                        : presentation.kind === "ok" && sub?.label_zh
                          ? sub.label_zh
                          : presentation.labelZh;
                      return (
                        <div
                          key={meta.key}
                          className="rounded-subcard border border-line bg-panelSolid p-2.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-micro font-semibold text-ink">
                              {meta.key === "local_engine"
                                ? runtimeMode === "cloud"
                                  ? "云端量化引擎"
                                  : "本地量化引擎"
                                : meta.label}
                            </span>
                            <Pill tone={tone}>{labelText}</Pill>
                          </div>
                          <div className="mt-1 text-nano text-muted">
                            <span className="line-clamp-2">
                              {isPublicDbIsolated
                                ? "公开只读模式不直连私有库"
                                : sub?.detail || sub?.message || meta.desc}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </Card>

              {canAccessPrivate ? <SystemReliabilityCard /> : null}

              <div className="grid gap-3 lg:grid-cols-3">
                <Card className="min-w-0 overflow-hidden">
                  <CardHeader
                    title={
                      <span className="flex items-center gap-1.5 text-body">
                        <Database className="h-3.5 w-3.5 text-accent" aria-hidden />
                        服务环境概览
                      </span>
                    }
                  />
                  {health.state === "loading" ? <LoadingBlock rows={3} /> : null}
                  {health.state === "error" ? (
                    <ErrorBlock
                      title="健康检查失败"
                      message={`${health.error}${health.code ? `（${health.code}）` : ""}。此时无法判断服务状态。`}
                      retrying={refreshing}
                      onRetry={() => void loadAll(true, canAccessPrivate)}
                    />
                  ) : null}
                  {health.state === "ready" ? (
                    <dl className="px-4 pb-3 text-label">
                      <Row label="服务" value={health.data.app_name} />
                      <Row label="版本" value={health.data.version} num />
                      <Row label="环境" value={runtimeLabel} />
                      <Row
                        label="数据存储"
                        pill={
                          health.data.database_connected === true
                            ? { tone: "positive", text: "已连接" }
                            : isPublicSnapshotMode
                              ? { tone: "neutral", text: "快照隔离（不直连私有库）" }
                              : health.data.database_connected === false
                                ? { tone: "negative", text: "未连接" }
                                : { tone: "neutral", text: "状态未知" }
                        }
                        detail={
                          health.data.database_connected === true || isPublicSnapshotMode
                            ? undefined
                            : health.data.database_connected === false
                              ? health.data.database_error || "连接异常"
                              : "后端未返回数据库连接结果"
                        }
                      />
                      <Row label="缓存" value={health.data.cache_type} />
                      <Row label="检查时间" value={formatDateTime(health.data.checked_at) || "—"} num />
                    </dl>
                  ) : null}
                </Card>

                <Card className="min-w-0 overflow-hidden lg:col-span-2">
                  <CardHeader
                    title={
                      <span className="flex items-center gap-1.5 text-body">
                        <Plug className="h-3.5 w-3.5 text-accent" aria-hidden />
                        数据源调用实测健康
                      </span>
                    }
                    description="记录真实行情请求延迟与最近一次故障状态。"
                  />
                  {dataStatus.state === "loading" ? <LoadingBlock rows={3} /> : null}
                  {dataStatus.state === "error" ? (
                    <ErrorBlock
                      title="数据源状态读取失败"
                      message={`${dataStatus.error}${dataStatus.code ? `（${dataStatus.code}）` : ""}。`}
                      retrying={refreshing}
                      onRetry={() => void loadAll(true, canAccessPrivate)}
                    />
                  ) : null}
                  {dataStatus.state === "ready" ? (
                    dataStatus.data.length === 0 ? (
                      <EmptyBlock
                        title="暂无数据源调用记录"
                        description="访问首页、选股或个股页后将自动生成实测延迟记录。"
                      />
                    ) : (
                      <TableWrap>
                        <thead>
                          <tr>
                            <Th>数据源</Th>
                            <Th>状态</Th>
                            <Th align="right">延迟</Th>
                            <Th>当前故障</Th>
                            <Th align="right">累计错误</Th>
                            <Th align="right">最近成功</Th>
                          </tr>
                        </thead>
                        <tbody>
                          {dataStatus.data.map((d) => (
                            <tr
                              key={d.source}
                              className="transition-colors duration-fast hover:bg-accent/[0.04]"
                            >
                              <Td className="num font-medium text-ink">
                                <div>{d.source}</div>
                                {d.message_zh ? (
                                  <div
                                    className="mt-0.5 max-w-[16rem] truncate text-nano font-normal text-muted"
                                    title={d.message_zh}
                                  >
                                    {d.message_zh}
                                  </div>
                                ) : null}
                              </Td>
                              <Td>
                                <Pill
                                  tone={(() => {
                                    const p = classifyHealthStatus(d.status);
                                    return p.tone === "accent" ? "neutral" : p.tone;
                                  })()}
                                >
                                  {classifyHealthStatus(d.status).labelZh}
                                </Pill>
                              </Td>
                              <Td align="right" className="num text-inkSoft">
                                {d.latency_ms == null ? "—" : `${d.latency_ms} ms`}
                              </Td>
                              <Td className="text-nano text-inkSoft">
                                <span title={d.details || d.message_zh || undefined}>
                                  {faultCellText(d)}
                                </span>
                                {d.cooldown_remaining_s != null ? (
                                  <span className="num ml-1 text-muted">
                                    · 冷却 {Math.max(0, Math.round(d.cooldown_remaining_s))} 秒
                                  </span>
                                ) : null}
                              </Td>
                              <Td align="right" className="num text-inkSoft">
                                {d.error_count}
                              </Td>
                              <Td align="right" className="num text-muted">
                                {formatDateTime(d.last_success) || "—"}
                                {ageText(d.last_success_age_seconds) ? (
                                  <div className="text-nano text-muted">
                                    {ageText(d.last_success_age_seconds)}
                                  </div>
                                ) : null}
                              </Td>
                            </tr>
                          ))}
                        </tbody>
                      </TableWrap>
                    )
                  ) : null}
                </Card>
              </div>

              {/* 管理员专属：可折叠扩展引擎模块诊断 */}
              {canAccessPrivate ? (
                <Card>
                  <div className="flex items-center justify-between gap-3 px-4 py-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="glacier-accent-bar" aria-hidden />
                        <h3 className="text-body font-semibold text-ink">扩展引擎模块诊断</h3>
                        {adapters.state === "ready" ? (
                          <Pill tone="neutral">{adapterEntries.length} 项</Pill>
                        ) : null}
                      </div>
                      <p className="mt-0.5 text-micro text-muted">
                        核验量化子引擎挂载状态与内置独立降级能力（不暴露服务端本地路径）。
                      </p>
                    </div>
                    <Button size="sm" variant="ghost" onClick={() => setShowDevDiag((v) => !v)}>
                      <ChevronToggle open={showDevDiag} />
                      {showDevDiag ? "收起诊断" : "展开诊断"}
                    </Button>
                  </div>
                  <Collapsible open={showDevDiag}>
                    <div className="border-t border-line">
                      {adapters.state === "loading" ? <LoadingBlock rows={2} /> : null}
                      {adapters.state === "error" ? (
                        <ErrorBlock
                          title="模块状态读取失败"
                          message={`${adapters.error}${adapters.code ? `（${adapters.code}）` : ""}`}
                          onRetry={() => void loadAll(true, canAccessPrivate)}
                        />
                      ) : null}
                      {adapters.state === "ready" ? (
                        adapterEntries.length === 0 ? (
                          <EmptyBlock title="当前全部采用内置量化引擎运行" />
                        ) : (
                          <ul className="divide-y divide-line">
                            {adapterEntries.map(([name, info]) => (
                              <li
                                key={name}
                                className="flex flex-wrap items-center justify-between gap-2 px-4 py-2"
                              >
                                <div className="min-w-0">
                                  <div className="num text-label font-medium text-ink">
                                    <CheckCircle2
                                      className="mr-1 inline h-3.5 w-3.5 text-accent"
                                      aria-hidden
                                    />
                                    {name}
                                  </div>
                                  {info.features?.length ? (
                                    <div className="text-micro text-muted">
                                      支持能力：{info.features.join("、")}
                                    </div>
                                  ) : null}
                                </div>
                                <Pill tone={info.status === "MOUNTED" ? "positive" : "accent"}>
                                  {info.status === "MOUNTED" ? "外部扩展已挂载" : "内置引擎独立运行"}
                                </Pill>
                              </li>
                            ))}
                          </ul>
                        )
                      ) : null}
                    </div>
                  </Collapsible>
                </Card>
              ) : null}
            </section>
          ) : null}

          {/* ================================================= 5. 外观偏好（含 3D 综合评分权重偏好） */}
          {category === "appearance" || category === "trading_risk" ? (
            <div className="space-y-3">
              <SettingsAppearanceZone
                values={{ theme, marketColorScheme, clarity, baseCurrency, privacyMasked }}
                onSave={applyAppearance}
              />
              <ScoringWeightsCard
                canAccessPrivate={canAccessPrivate}
                configState={config}
                persisted={persisted}
                persistenceHealthy={persistenceHealthy}
                onConfigUpdated={({ config: updated, persisted: nextPersisted }) => {
                  setConfig({ state: "ready", data: updated });
                  setPersisted(nextPersisted);
                  setPersistenceHealthy(nextPersisted);
                }}
                onRetryLoad={() => void loadAll(true, canAccessPrivate)}
              />
            </div>
          ) : null}
        </div>

        {/* 右：系统状态与账户/管理员入口（全页签保持统一两栏骨架） */}
        <SettingsStatusRail
          services={railServices}
          servicesState={servicesState}
          servicesError={health.state === "error" ? health.error : undefined}
          checkedAt={health.state === "ready" ? health.data.checked_at : null}
          refreshing={refreshing}
          onRefresh={() => void loadAll(true, canAccessPrivate)}
          roleLabel={roleLabel}
          roleTone={roleTone}
          isAdmin={role === "admin"}
          accessTierLabel={accessTierLabel}
          runtimeLabel={runtimeLabel}
        />
      </div>
    </div>
  );
}

function Row({
  label,
  value,
  tone,
  num,
  pill,
  detail,
}: {
  label: string;
  value?: string;
  tone?: "positive" | "negative";
  num?: boolean;
  pill?: { tone: "positive" | "negative" | "caution" | "neutral" | "accent"; text: string };
  detail?: string;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-1 last:border-0">
      <dt className="shrink-0 text-micro text-muted">{label}</dt>
      <dd className="flex min-w-0 flex-wrap items-baseline justify-end gap-1.5 text-right">
        {pill ? (
          <>
            <Pill tone={pill.tone}>{pill.text}</Pill>
            {detail ? (
              <span className="max-w-[11rem] truncate text-micro text-muted" title={detail}>
                {detail}
              </span>
            ) : null}
          </>
        ) : (
          <span
            className={
              (num ? "num " : "") +
              "text-label font-medium " +
              (tone === "positive"
                ? "text-positive"
                : tone === "negative"
                  ? "text-negative"
                  : "text-ink")
            }
          >
            {value ?? "—"}
          </span>
        )}
      </dd>
    </div>
  );
}
