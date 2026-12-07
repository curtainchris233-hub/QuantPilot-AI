"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  CheckCircle2,
  Database,
  Download,
  Layers,
  Lock,
  Plug,
  RefreshCw,
  Save,
  Settings2,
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
  fetchProviderCatalog,
  fetchReachability,
  getDesktopBridge,
  updateConfig,
  type AdapterStatus,
  type AppConfig,
  type ProviderCatalogResponse,
  type ReachabilityProbe,
  type SubsystemV2Key,
} from "@/lib/api";
import { DailyReportSettingsCard } from "@/components/DailyReportSettingsCard";
import { ByokLocalVaultCard } from "@/components/ByokLocalVaultCard";
import { DatasetImportExportCard } from "@/components/DatasetImportExportCard";
import { DataSourceCatalogCard } from "@/components/DataSourceCatalogCard";
import { LlmSettingsCard } from "@/components/LlmSettingsCard";
import { ShadowAutopilotCockpit } from "@/components/ShadowAutopilotCockpit";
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
import { SystemReliabilityCard } from "@/components/SystemReliabilityCard";
import { WebhookSettingsCard } from "@/components/WebhookSettingsCard";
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

const WEIGHT_LABEL: Record<string, string> = {
  investment_weight: "投资价值权重",
  timing_weight: "交易时机权重",
  risk_penalty: "风险扣减系数",
};

const THRESHOLD_LABEL: Record<string, string> = {
  l2_min_investment: "交易计划最低投资分",
  l2_min_timing: "交易计划最低时机分",
  l2_max_risk: "交易计划最高风险分",
  l1_max_risk_trigger: "风控退出触发红线",
};

const SUBSYSTEM_V2_LIST: { key: SubsystemV2Key; label: string; desc: string }[] = [
  { key: "auth", label: "访问模式与权限", desc: "区分公开研究、本地研究与管理员模式" },
  { key: "local_engine", label: "本地量化引擎", desc: "历史回测、走势分析与后台任务运行" },
  { key: "data_feeds", label: "多市场行情源", desc: "美股、港股、A 股与加密行情接入状态" },
  { key: "cloud_api", label: "云端同步服务", desc: "自选清单、界面偏好与策略草稿同步" },
  { key: "background_scan", label: "后台巡检任务", desc: "跨市场定时扫描与缓存更新" },
  { key: "daily_report_scheduler", label: "每日早报定时", desc: "每天 08:00 自动生成投研行动早报" },
  { key: "notification_channels", label: "消息提醒通道", desc: "交易机会邮件与外部通知推送" },
  { key: "broker_execution", label: "券商实盘安全锁", desc: "实盘通道默认关闭，仅授权后启用" },
  { key: "database", label: "数据存储服务", desc: "策略账本、持仓与历史记录持久化" },
];

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-label text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

/**
 * 右侧「数据服务状态」四个服务位 → 后端真实子系统键（/api/settings/health 的 subsystems_v2）。
 * 参考图的四项名称对齐到同语义的真实子系统，不新增假服务。
 */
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
      if (
        tab === "integrations" ||
        tab === "data" ||
        tab === "notifications" ||
        tab === "trading_risk" ||
        tab === "account" ||
        tab === "system" ||
        tab === "appearance"
      ) {
        setCategory(tab);
      }
    } catch {
      /* ignore */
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
  const [catalog, setCatalog] = useState<LoadState<ProviderCatalogResponse>>({ state: "loading" });
  const [config, setConfig] = useState<LoadState<AppConfig>>({ state: "loading" });

  const [persisted, setPersisted] = useState<boolean | null>(null);
  const [persistenceHealthy, setPersistenceHealthy] = useState<boolean | null>(null);
  const [usingDefaults, setUsingDefaults] = useState<boolean>(false);

  const [draft, setDraft] = useState<{
    weights: Record<string, string>;
    thresholds: Record<string, string>;
  }>({
    weights: {},
    thresholds: {},
  });
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [showDevDiag, setShowDevDiag] = useState(false);
  const [savedTick, setSavedTick] = useState(false);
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
        description: "诊断包仅包含版本、9 子系统健康快照与脱敏运行遥测，不含 API Key、Cookie 或 Token。",
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "导出诊断包失败",
        description: err?.message || "请检查后端 /api/settings/diagnostics/export 服务状态。",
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
          toast({
            tone: isHealthyProbe ? "success" : "warn",
            title: isHealthyProbe
              ? `三段式连通诊断通过（总耗时 ${Math.round(probe.total_latency_ms)} ms）`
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
    [toast],
  );

  const loadAll = useCallback(
    async (silent = false, allowAdmin = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setHealth({ state: "loading" });
        setReachability({ state: "loading" });
        setDataStatus({ state: "loading" });
        setCatalog({ state: "loading" });
        if (allowAdmin) {
          setAdapters({ state: "loading" });
          setConfig({ state: "loading" });
        }
      }

      const [hRes, rRes, dRes, catRes] = await Promise.allSettled([
        fetchHealth(),
        fetchReachability(),
        fetchDataStatus(),
        fetchProviderCatalog(),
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

      if (catRes.status === "fulfilled") {
        setCatalog({ state: "ready", data: catRes.value });
      } else {
        failedLabels.push("数据源目录");
        const err = catRes.reason as ApiError;
        setCatalog({
          state: "error",
          error: err?.message || "读取机构数据源目录失败",
          code: err?.code,
        });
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
          setUsingDefaults(Boolean(cRes.value.using_defaults));
          setDraft({
            weights: mapToStrings(cRes.value.config.scoring_weights),
            thresholds: mapToStrings(cRes.value.config.decision_thresholds),
          });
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

  /**
   * 「保存设置」：把外观草稿逐项交给既有的偏好机制落盘
   * （主题/涨跌色/材质 → <html> 数据属性 + localStorage；币种 → qp.baseCurrency；隐私 → qp.privacyMask）。
   * 写入后刷新或重开页面仍然保持；不改后端契约、不新增存储键。
   */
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
        description: "已写入本机偏好（浏览器本地存储），立即生效，刷新或重开页面后保持。",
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

  const isDirty = (() => {
    if (config.state !== "ready") return false;
    const origW = mapToStrings(config.data.scoring_weights);
    const origT = mapToStrings(config.data.decision_thresholds);
    for (const [k, v] of Object.entries(draft.weights)) {
      if (origW[k] !== v) return true;
    }
    for (const [k, v] of Object.entries(draft.thresholds)) {
      if (origT[k] !== v) return true;
    }
    return false;
  })();

  const resetDraft = () => {
    if (config.state !== "ready") return;
    setDraft({
      weights: mapToStrings(config.data.scoring_weights),
      thresholds: mapToStrings(config.data.decision_thresholds),
    });
    toast({ tone: "info", title: "已撤销未保存修改", durationMs: 2000 });
  };

  const save = async () => {
    setSaving(true);
    try {
      const weights: Record<string, number> = {};
      for (const [k, v] of Object.entries(draft.weights)) {
        const n = Number(v);
        if (Number.isFinite(n)) weights[k] = n;
      }
      const thresholds: Record<string, number> = {};
      for (const [k, v] of Object.entries(draft.thresholds)) {
        const n = Number(v);
        if (Number.isFinite(n)) thresholds[k] = n;
      }
      const res = await updateConfig({ scoring_weights: weights, decision_thresholds: thresholds });
      setConfig({ state: "ready", data: res.config });
      setPersisted(res.persisted);
      setPersistenceHealthy(res.persisted);
      setUsingDefaults(false);
      setDraft({
        weights: mapToStrings(res.config.scoring_weights),
        thresholds: mapToStrings(res.config.decision_thresholds),
      });
      const rejected = res.rejected_keys
        ? Object.entries(res.rejected_keys)
            .filter(([, keys]) => keys.length > 0)
            .map(([group, keys]) => `${group}: ${keys.join("、")}`)
            .join("；")
        : "";
      const text = `${res.message}${rejected ? ` 未识别的配置项未写入：${rejected}` : ""}`;
      if (res.status === "NO_CHANGE" || rejected) {
        toast({ tone: "warn", title: "配置提示", description: text });
      } else {
        setSavedTick(true);
        window.setTimeout(() => setSavedTick(false), 1400);
        toast({ tone: "success", title: "权重与阈值已保存生效", description: text });
      }
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "保存失败",
        description: `${err.message}${err.code ? `（${err.code}）` : ""}`,
      });
    } finally {
      setSaving(false);
    }
  };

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

  // 右侧「数据服务状态」四个服务位：全部来自 /api/settings/health 的 subsystems_v2，
  // 状态缺失时显示「未知」，不填任何演示值。
  const railServices = RAIL_SERVICE_ROWS.map((meta) => {
    const item = health.state === "ready" ? health.data.subsystems_v2?.[meta.key] : undefined;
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

  return (
    <div className={`min-w-0 space-y-3 ${DENSE_TABLE}`}>
      {/* 标题行（07-系统设置.png）：系统设置 + 云端运行副标题 */}
      <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
        <div>
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">系统设置</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-micro text-muted">
            <span>云端运行 · 无需本机常驻</span>
            <Pill tone="neutral" title="运行模式与当前身份来自后端会话，不是装饰文案">
              {runtimeLabel} · {roleLabel}
            </Pill>
          </div>
        </div>
      </div>

      {/* 顶部 5 个横向页签（服务接入 | 数据与任务 | 邮件与提醒 | 账户与安全 | 外观偏好） */}
      <SettingsCategoryNav value={category} onChange={setCategory} />

      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(290px,344px)]">
        {/* 主内容区 */}
        <div className="min-w-0 space-y-3">

      {/* ================================================= 服务接入（默认） */}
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

      {/* ================================================= 外观与显示 */}
      {category === "appearance" ? (
        <SettingsAppearanceZone
          values={{ theme, marketColorScheme, clarity, baseCurrency, privacyMasked }}
          onSave={applyAppearance}
        />
      ) : null}

      {/* ================================================= 数据与行情 */}
      {category === "data" ? (
        <section
          role="tabpanel"
          id={settingsPanelId("data")}
          aria-labelledby={settingsTabId("data")}
          aria-label="数据与行情"
          tabIndex={-1}
          className="space-y-3"
        >
          <div className="flex flex-wrap items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 className="text-body font-semibold text-ink">
              数据与行情（数据来源说明 · 本地数据集导入导出）
            </h2>
            <Pill tone="neutral">只读说明 · 本地数据集</Pill>
          </div>
          <ByokLocalVaultCard />
          <DataSourceCatalogCard />
          <DatasetImportExportCard canMutate={canMutateLocalResearch} />
        </section>
      ) : null}

      {/* ================================================= 消息与邮件 */}
      {category === "notifications" ? (
        <section
          role="tabpanel"
          id={settingsPanelId("notifications")}
          aria-labelledby={settingsTabId("notifications")}
          aria-label="消息与邮件"
          tabIndex={-1}
          className="space-y-2.5"
        >
          <div className="flex flex-wrap items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 className="text-body font-semibold text-ink">
              消息与邮件（交易机会邮件提醒 · 每日早报 · 外部推送）
            </h2>
            <Pill tone={canAccessPrivate ? "positive" : "caution"}>
              {canAccessPrivate ? "管理员可配置外发" : "公开只读 · 配置需管理员登录"}
            </Pill>
          </div>
          <div className="space-y-3">
            <ShadowAutopilotCockpit mode="email_only" />
            {canAccessPrivate ? (
              <>
                <DailyReportSettingsCard />
                <WebhookSettingsCard />
              </>
            ) : null}
          </div>
        </section>
      ) : null}

      {/* ================================================= 模拟交易与风控 */}
      {category === "trading_risk" ? (
        <section
          role="tabpanel"
          id={settingsPanelId("trading_risk")}
          aria-labelledby={settingsTabId("trading_risk")}
          aria-label="模拟交易与风控"
          tabIndex={-1}
          className="space-y-2.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <div className="flex items-center gap-2">
              <span className="glacier-accent-bar" aria-hidden />
              <h2 className="text-body font-semibold text-ink">
                模拟交易与风控（三维综合评分权重 · 提醒触发红线）
              </h2>
            </div>
            <Link
              href="/trading?tab=risk"
              className="text-micro font-medium text-accentStrong hover:underline"
            >
              前往三档资金安全模式与单策略实盘授权 →
            </Link>
          </div>

          {!canAccessPrivate ? (
            <Card>
              <EmptyBlock
                title="全局信号决策阈值与交易风控参数仅限管理员修改"
                description="公开访客可在「选股雷达」中自由调整筛选阈值测算，亦可在「自动交易」页体验公开组合相关性压测与链上六维风控模拟器。"
                action={
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <Button size="sm" variant="secondary" href="/trading">
                      体验公开组合与链上风控
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      href="/login?next=%2Fsettings"
                      icon={<Lock className="h-3.5 w-3.5" aria-hidden />}
                    >
                      管理员登录修改全局阈值
                    </Button>
                  </div>
                }
              />
            </Card>
          ) : (
            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-1.5 text-body">
                    <Settings2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                    <span>评分权重与 L1/L2 决策阈值</span>
                    {isDirty ? <Pill tone="caution">有未保存修改</Pill> : null}
                    {config.state === "ready" && persistenceHealthy !== false ? (
                      <Pill tone="positive">
                        {persisted === true ? "已自定义并数据库持久化" : "默认参数 · 保存即持久化"}
                      </Pill>
                    ) : null}
                  </span>
                }
                description={
                  <span className="text-micro text-muted">
                    {config.state !== "ready"
                      ? "正在读取评分融合权重与信号分级阈值…"
                      : persistenceHealthy === false
                        ? "当前数据库不可写，修改仅作用于本次运行内存。"
                        : usingDefaults
                          ? "当前使用系统标准默认权重；点击保存后将自动写入数据库持久生效。"
                          : "已加载数据库持久化参数，保存后立即影响三维评分融合与 L1/L2/L3 判定。"}
                  </span>
                }
                aside={
                  <div className="flex items-center gap-1.5">
                    {isDirty ? (
                      <Button variant="ghost" size="sm" onClick={resetDraft} disabled={saving}>
                        撤销修改
                      </Button>
                    ) : null}
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={save}
                      loading={saving}
                      success={savedTick}
                      icon={<Save className="h-3.5 w-3.5" />}
                      disabled={config.state !== "ready" || !isDirty}
                      title={isDirty ? "保存当前修改" : "当前未作修改"}
                    >
                      保存权重与阈值
                    </Button>
                  </div>
                }
              />

              {config.state === "ready" && persistenceHealthy === false ? (
                <div className="px-4 pt-1">
                  <Notice tone="warn" title="数据库连接异常：当前修改仅对本次进程生效">
                    <span className="text-micro">
                      请先在下方「系统健康」区域排查数据库连接状态，恢复后保存即可永久落盘。
                    </span>
                  </Notice>
                </div>
              ) : null}

              {config.state === "loading" ? <LoadingBlock rows={4} /> : null}
              {config.state === "error" ? (
                <ErrorBlock
                  title="配置读取失败"
                  message={`${config.error}${config.code ? `（${config.code}）` : ""}。此时下方不会显示任何权重或阈值。`}
                  retrying={refreshing}
                  onRetry={() => void loadAll(true, canAccessPrivate)}
                />
              ) : null}

              {config.state === "ready" ? (
                <div className="grid gap-4 px-4 py-3 lg:grid-cols-2">
                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-label font-medium text-inkSoft">
                      <span>评分权重</span>
                      <span className="text-nano text-muted">建议各项权重合计为 1.0</span>
                    </div>
                    <div className="space-y-1.5">
                      {Object.entries(draft.weights).map(([k, v]) => (
                        <label key={k} className="flex items-center justify-between gap-2">
                          <span className="text-micro text-muted">{WEIGHT_LABEL[k] || k}</span>
                          <input
                            className={`${INPUT} max-w-[7rem] text-right`}
                            inputMode="decimal"
                            value={v}
                            onChange={(e) =>
                              setDraft((prev) => ({
                                ...prev,
                                weights: { ...prev.weights, [k]: e.target.value },
                              }))
                            }
                          />
                        </label>
                      ))}
                    </div>
                  </div>
                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-label font-medium text-inkSoft">
                      <span>决策阈值</span>
                      <span className="text-nano text-muted">评分 0–100，高于阈值触发对应级别</span>
                    </div>
                    <div className="space-y-1.5">
                      {Object.entries(draft.thresholds).map(([k, v]) => (
                        <label key={k} className="flex items-center justify-between gap-2">
                          <span className="text-micro text-muted">{THRESHOLD_LABEL[k] || k}</span>
                          <input
                            className={`${INPUT} max-w-[7rem] text-right`}
                            inputMode="decimal"
                            value={v}
                            onChange={(e) =>
                              setDraft((prev) => ({
                                ...prev,
                                thresholds: { ...prev.thresholds, [k]: e.target.value },
                              }))
                            }
                          />
                        </label>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}

              {config.state === "ready" ? (
                <div className="border-t border-line px-4 py-2 text-micro text-muted">
                  默认股票池 <span className="num text-inkSoft">{config.data.default_universe.length}</span>{" "}
                  只 · 基准 <span className="num text-inkSoft">{config.data.benchmark}</span> ·
                  {config.data.updated_at
                    ? ` 最后修改 ${formatDateTime(config.data.updated_at)}`
                    : " 标准默认配置"}
                </div>
              ) : null}
            </Card>
          )}
        </section>
      ) : null}

      {/* ================================================= 账户与权限 */}
      {category === "account" || category === "trading_risk" ? (
        <div className="flex flex-wrap items-center gap-1.5 px-0.5 text-nano">
          {[
            { id: "account" as SettingsCategoryKey, label: "身份权限与系统自检" },
            { id: "trading_risk" as SettingsCategoryKey, label: "评分权重与决策阈值" },
          ].map((sub) => (
            <button
              key={sub.id}
              type="button"
              onClick={() => setCategory(sub.id)}
              className={clsx(
                "pressable rounded-pill border px-3 py-1 font-medium transition-colors duration-fast",
                category === sub.id
                  ? "border-accent bg-accent text-onAccent"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              {sub.label}
            </button>
          ))}
        </div>
      ) : null}

      {category === "account" ? (
        <section
          role="tabpanel"
          id={settingsPanelId("account")}
          aria-labelledby={settingsTabId("account")}
          aria-label="账户与权限"
          tabIndex={-1}
          className="space-y-3"
        >
          <div className="flex flex-wrap items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 className="text-body font-semibold text-ink">账户与权限（当前身份 · 访问级别 · 管理员入口）</h2>
            <Pill tone={canAccessPrivate ? "positive" : "caution"}>
              {role === "admin"
                ? "管理员角色 · 配置权限"
                : role === "local_owner"
                  ? "本地研究身份"
                  : "访客浏览 · 只读公开数据"}
            </Pill>
          </div>

          {sessionError ? (
            <Notice tone="danger" title="会话与权限未能确认">
              <span className="text-micro">
                {sessionError}。权限已按最低级别处理，角色、模拟管理和实盘能力均不能视为已授权。
              </span>
            </Notice>
          ) : null}

          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                  当前身份与访问级别
                </span>
              }
              description="以下状态来自后端会话与健康检查，不是界面开关：页面不提供任何越权或降级入口。"
            />
            <dl className="grid gap-x-6 px-4 pb-1 sm:grid-cols-2">
              <Row label="当前角色" pill={{ tone: roleTone, text: roleLabel }} />
              <Row label="访问级别" value={accessTierLabel} />
              <Row label="运行模式" value={runtimeLabel} />
              <Row
                label="云端管理"
                pill={{
                  tone: canManageCloud ? "positive" : "neutral",
                  text: canManageCloud ? "允许" : "未授权或未确认",
                }}
              />
              <Row
                label="模拟盘管理"
                pill={{
                  tone: canManagePaperAccount ? "positive" : "neutral",
                  text: canManagePaperAccount ? "允许" : "未授权",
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
                    ? "后端能力探测报告可用，但当前前端不暴露任何真实下单入口。"
                    : "即使登录管理员角色，也不会自动获得实盘许可。"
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
                  text: requiresSecondConfirmation ? "必须确认" : "后端未要求",
                }}
              />
            </dl>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2.5">
              <span className="min-w-0 text-micro text-muted">
                评分权重与阈值、邮件与模型密钥、共享模拟盘与风控参数仅管理员可改。
              </span>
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
                {role === "admin" ? (
                  <Pill tone="accent">管理员角色</Pill>
                ) : role === "local_owner" ? (
                  <Pill tone="accent">本地研究身份</Pill>
                ) : (
                  <Button
                    variant="primary"
                    size="sm"
                    href="/login?next=%2Fsettings"
                    icon={<Lock className="h-3.5 w-3.5" aria-hidden />}
                  >
                    管理员登录
                  </Button>
                )}
              </div>
            </div>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                  权限边界与安全说明
                </span>
              }
            />
            <ul className="space-y-1.5 px-4 pb-4 text-micro leading-relaxed text-inkSoft">
              <li>访客：可读公开行情、研报、选股与回测结果；可修改本机外观偏好（仅存本机浏览器）。</li>
              <li>管理员角色：可改评分权重与阈值、邮件与模型密钥、共享模拟盘与风控参数；变更写入审计日志。</li>
              <li>模拟盘管理：与真实下单许可分开判断，管理员角色本身不授予实盘能力。</li>
              <li>实盘通道与真实下单：当前前端固定关闭且不提供任何下单入口；后端能力不足或无法核验时一律按关闭处理。</li>
              <li>密钥安全：接口只返回「是否已配置 / 掩码」，明文密钥不回显、不写入日志与响应。</li>
            </ul>
          </Card>
        </section>
      ) : null}

      {/* ================================================= 系统状态与脱敏诊断（合并入账户与安全） */}
      {category === "account" || category === "system" ? (
        <section
          {...(category === "system"
            ? {
                role: "tabpanel",
                id: settingsPanelId("system"),
                "aria-labelledby": settingsTabId("system"),
                tabIndex: -1,
              }
            : {})}
          aria-label="系统状态"
          className="space-y-3"
        >
          <div className="flex flex-wrap items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 className="text-body font-semibold text-ink">
              系统状态（服务健康 · 连通性自检 · 数据源实测 · 诊断导出）
            </h2>
            <Pill tone="neutral">{runtimeLabel}</Pill>
          </div>

          {/* Interactive 3-Stage Reachability Diagnostic Card (P0-03 / T16) */}
          <Card>
            <CardHeader
              title={
                <span className="flex flex-wrap items-center gap-2 text-body">
                  <Wifi className="h-4 w-4 text-accent" aria-hidden />
                  <span>服务连通性自检（网关 · 计算服务 · 数据存储 · 缓存）</span>
                  {reachability.state === "ready" ? (
                    <Pill
                      tone={
                        reachabilityHealthy
                          ? "positive"
                          : reachabilityDegraded
                            ? "caution"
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
                    <Pill tone="negative">连接异常</Pill>
                  ) : null}
                </span>
              }
              description="快速核验边缘网关、计算引擎、数据存储与缓存响应状态。"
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
                  <div className="flex items-center justify-between text-micro">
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
                  <div className="flex items-center justify-between text-micro">
                    <span className="font-semibold text-ink">阶段 2 · 数据库存储层</span>
                    <Pill
                      tone={
                        reachability.data.stages?.database?.ok === true
                          ? "positive"
                          : reachability.data.stages?.database?.ok === false
                            ? "negative"
                            : "neutral"
                      }
                    >
                      {reachability.data.stages?.database?.ok === true
                        ? "读写正常"
                        : reachability.data.stages?.database?.ok === false
                          ? "连接异常"
                          : "状态未知"}
                    </Pill>
                  </div>
                  <div className="num mt-1 text-nano text-muted">
                    探针耗时{" "}
                    {reachability.data.stages?.database?.latency_ms != null
                      ? `${reachability.data.stages.database.latency_ms.toFixed(1)} ms`
                      : "—"}
                  </div>
                </div>

                <div className="rounded-subcard border border-line bg-panelSolid p-3">
                  <div className="flex items-center justify-between text-micro">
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

          {/* System Feature Health Status (backed by subsystems_v2) + Redacted Diagnostics Export */}
          <Card className="min-w-0 overflow-hidden">
            <CardHeader
              title={
                <span className="flex flex-wrap items-center gap-2 text-body">
                  <Activity className="h-4 w-4 text-accent" aria-hidden />
                  <span>系统各项功能运行状态</span>
                  <Pill tone="accent">
                    {runtimeLabel}
                  </Pill>
                </span>
              }
              description="逐项显示登录权限、本地计算、行情、云端连接、后台扫描、提醒、模拟交易和数据库的明确状态；缺失、过期或异常不会显示为正常。"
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
                  const rawStatus = (
                    sub?.status ||
                    (meta.key === "database" && typeof health.data.database_connected === "boolean"
                      ? health.data.database_connected
                        ? "OK"
                        : "OFFLINE"
                      : "UNKNOWN")
                  ).toUpperCase();
                  const presentation = classifyHealthStatus(rawStatus);
                  const tone =
                    presentation.tone === "accent" ? "neutral" : presentation.tone;
                  const labelText =
                    presentation.kind === "ok" && sub?.label_zh
                      ? sub.label_zh
                      : presentation.labelZh;
                  return (
                    <div
                      key={meta.key}
                      className="rounded-subcard border border-line bg-panelSolid p-2.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-micro font-semibold text-ink">
                          {meta.label}
                        </span>
                        <Pill tone={tone}>{labelText}</Pill>
                      </div>
                      <div className="mt-1 text-nano text-muted">
                        <span className="line-clamp-2">{sub?.detail || sub?.message || meta.desc}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {canAccessPrivate ? (
            <div className="space-y-3">
              <LlmSettingsCard />
              <SystemReliabilityCard />
            </div>
          ) : null}

          <div className="grid gap-3 lg:grid-cols-3">
            <Card className="min-w-0 overflow-hidden">
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <Database className="h-3.5 w-3.5 text-accent" aria-hidden />
                    系统状态与子系统健康
                  </span>
                }
              />
              {health.state === "loading" ? <LoadingBlock rows={3} /> : null}
              {health.state === "error" ? (
                <ErrorBlock
                  title="健康检查失败"
                  message={`${health.error}${health.code ? `（${health.code}）` : ""}。此时无法判断服务与数据库是否正常。`}
                  retrying={refreshing}
                  onRetry={() => void loadAll(true, canAccessPrivate)}
                />
              ) : null}
              {health.state === "ready" ? (
                <dl className="px-4 pb-3 text-label">
                  <Row label="服务" value={health.data.app_name} />
                  <Row label="版本" value={health.data.version} num />
                  <Row label="环境" value={health.data.environment} />
                  <Row
                    label="数据库"
                    pill={
                      typeof health.data.database_connected === "boolean"
                        ? health.data.database_connected
                          ? { tone: "positive", text: "已连接" }
                          : { tone: "negative", text: "未连接" }
                        : { tone: "neutral", text: "状态未知" }
                    }
                    detail={
                      health.data.database_connected === true
                        ? undefined
                        : health.data.database_connected === false
                          ? health.data.database_error || "连接异常"
                          : "后端未返回数据库连接结果"
                    }
                  />
                  <Row label="缓存" value={health.data.cache_type} />
                  {health.data.subsystems?.market_data ? (
                    <Row
                      label="行情网关"
                      pill={(() => {
                        const p = classifyHealthStatus(
                          health.data.subsystems.market_data.status,
                        );
                        return {
                          tone: p.tone === "accent" ? "neutral" : p.tone,
                          text:
                            p.kind === "ok" && health.data.subsystems.market_data.label_zh
                              ? health.data.subsystems.market_data.label_zh
                              : p.labelZh,
                        };
                      })()}
                    />
                  ) : null}
                  {health.data.subsystems?.scheduler_worker ? (
                    <Row
                      label="调度心跳"
                      pill={(() => {
                        const p = classifyHealthStatus(
                          health.data.subsystems.scheduler_worker.status,
                        );
                        return {
                          tone: p.tone === "accent" ? "neutral" : p.tone,
                          text:
                            p.kind === "ok" &&
                            health.data.subsystems.scheduler_worker.label_zh
                              ? health.data.subsystems.scheduler_worker.label_zh
                              : p.labelZh,
                        };
                      })()}
                    />
                  ) : null}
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
                description={
                  <span className="text-micro text-muted">
                    由后端记录的真实行情请求延迟与错误统计；错误次数为累计值，不代表当前错误率。当前故障以最近一次请求结果判定。
                  </span>
                }
              />
              {dataStatus.state === "loading" ? <LoadingBlock rows={3} /> : null}
              {dataStatus.state === "error" ? (
                <ErrorBlock
                  title="数据源状态读取失败"
                  message={`${dataStatus.error}${dataStatus.code ? `（${dataStatus.code}）` : ""}。此时不能认为数据源正常。`}
                  retrying={refreshing}
                  onRetry={() => void loadAll(true, canAccessPrivate)}
                />
              ) : null}
              {dataStatus.state === "ready" ? (
                dataStatus.data.length === 0 ? (
                  <EmptyBlock
                    title="暂无数据源调用记录"
                    description="当前服务进程启动后尚未拉取外部行情，访问首页、选股或个股页后将自动生成实测延迟记录。"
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
                              <div className="mt-0.5 max-w-[16rem] truncate text-nano font-normal text-muted" title={d.message_zh}>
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
                              title={`状态：${d.status}`}
                            >
                              {classifyHealthStatus(d.status).labelZh}
                            </Pill>
                          </Td>
                          <Td align="right" className="num text-inkSoft">
                            {d.latency_ms == null ? "—" : `${d.latency_ms} ms`}
                          </Td>
                          <Td className="text-nano text-inkSoft">
                            <span title={d.details || d.message_zh || undefined}>{faultCellText(d)}</span>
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

          {/* OpenBB Institutional Data Source Catalog & 4-Layer Resilience Engine */}
          <Card className="min-w-0 overflow-hidden">
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
                  OpenBB 机构级数据源目录与 4 层韧性引擎
                </span>
              }
              description={
                <span className="text-micro text-muted">
                  零 API Key 直连 CBOE、Nasdaq、SEC EDGAR XBRL 与美联储 H.15 / NY Fed SOFR，内置并发去重、限流熔断与多 Key 轮换。
                </span>
              }
              aside={
                catalog.state === "ready" ? (
                  <div className="flex flex-wrap items-center gap-1.5 text-micro">
                    <Pill tone="accent">
                      并发合并 {catalog.data.resilience.coalesced_hits} 次
                    </Pill>
                    <Pill tone={catalog.data.resilience.cooldown_skips > 0 ? "caution" : "positive"}>
                      熔断跳过 {catalog.data.resilience.cooldown_skips} 次
                    </Pill>
                    <Pill tone="neutral">
                      <ShieldCheck className="mr-0.5 inline h-3 w-3" aria-hidden />
                      冷却 {catalog.data.resilience.cooldown_seconds}s
                    </Pill>
                  </div>
                ) : null
              }
            />
            {catalog.state === "loading" ? (
              <LoadingBlock label="正在读取机构级数据源目录…" rows={3} />
            ) : catalog.state === "error" ? (
              <ErrorBlock
                title="机构数据源目录读取失败"
                message={catalog.error}
                retrying={refreshing}
                onRetry={() => void loadAll(true, canAccessPrivate)}
              />
            ) : (
              <div className="grid grid-cols-1 gap-2.5 px-4 pb-4 md:grid-cols-2 xl:grid-cols-3">
                {catalog.data.providers.map((p) => {
                  const statusTone =
                    p.runtime_status === "HEALTHY"
                      ? "positive"
                      : p.runtime_status === "READY"
                        ? "neutral"
                        : p.runtime_status === "COOLDOWN" || p.runtime_status === "DEGRADED"
                          ? "caution"
                          : "neutral";
                  const statusText =
                    p.runtime_status === "HEALTHY"
                      ? "运行正常"
                      : p.runtime_status === "READY"
                        ? "零 Key 就绪"
                        : p.runtime_status === "COOLDOWN"
                          ? `冷却中 ${p.cooldown_remaining_s}s`
                          : p.runtime_status === "DEGRADED"
                            ? "降级重试"
                            : ["UNCONFIGURED", "NOT_CONFIGURED", "OPTIONAL_UNCONFIGURED"].includes(
                                  p.runtime_status,
                                )
                              ? "可选未配置"
                              : "状态未知";
                  return (
                    <div
                      key={p.id}
                      className="glass-subcard flex flex-col justify-between gap-2 p-3"
                    >
                      <div className="space-y-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-label font-semibold text-ink">{p.name}</div>
                            <div className="flex flex-wrap items-center gap-1 pt-0.5 text-nano text-muted">
                              <span>{p.origin}</span>
                              <span>·</span>
                              <span>{p.tier === "ZERO_KEY" ? "免费零 Key" : "可选 Key 池"}</span>
                            </div>
                          </div>
                          <Pill tone={statusTone}>{statusText}</Pill>
                        </div>
                        <p className="text-micro leading-relaxed text-inkSoft">{p.description}</p>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-1.5 border-t border-line/60 pt-2">
                        <div className="flex flex-wrap gap-1">
                          {p.capabilities.slice(0, 3).map((cap) => (
                            <span
                              key={cap}
                              className="rounded-pill bg-accentSoft/60 px-2 py-0.5 text-nano font-medium text-accentStrong"
                            >
                              {cap}
                            </span>
                          ))}
                        </div>
                        {p.latency_ms != null ? (
                          <span className="num text-nano text-muted">
                            {Math.round(p.latency_ms)} ms
                          </span>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* Admin-only Sanitized Module Diagnostics (no raw server filesystem paths leaked) */}
          {canAccessPrivate ? (
            <Card>
              <div className="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="glacier-accent-bar" aria-hidden />
                    <h3 className="text-body font-semibold text-ink">开发者诊断 · 扩展引擎模块状态</h3>
                    {adapters.state === "ready" ? (
                      <Pill tone="neutral">{adapterEntries.length} 项</Pill>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-micro text-muted">
                    核验量化子引擎挂载状态与内置独立降级能力（不暴露服务端本地目录结构）。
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
                      <EmptyBlock title="当前全部采用内置洁净室量化引擎运行" />
                    ) : (
                      <ul className="divide-y divide-line">
                        {adapterEntries.map(([name, info]) => (
                          <li
                            key={name}
                            className="flex flex-wrap items-center justify-between gap-2 px-4 py-2"
                          >
                            <div className="min-w-0">
                              <div className="num text-label font-medium text-ink">
                                <CheckCircle2 className="mr-1 inline h-3.5 w-3.5 text-accent" aria-hidden />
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
        </div>

        {/* 右：系统状态与账户/管理员入口（全页签保持统一两栏骨架，避免切换跳动） */}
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

function mapToStrings(src: Record<string, number> | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(src || {})) out[k] = String(v);
  return out;
}

