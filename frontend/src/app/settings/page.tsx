"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  BellRing,
  CheckCircle2,
  Database,
  Download,
  Eye,
  EyeOff,
  Layers,
  Lock,
  Moon,
  Palette,
  Plug,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Sparkles,
  Sun,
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
import { DatasetImportExportCard } from "@/components/DatasetImportExportCard";
import { DataSourceCatalogCard } from "@/components/DataSourceCatalogCard";
import { LlmSettingsCard } from "@/components/LlmSettingsCard";
import { ShadowAutopilotCockpit } from "@/components/ShadowAutopilotCockpit";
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
  PageHead,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  formatDateTime,
} from "@/components/ui";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import {
  labelHealthStatus,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";

const DENSE_TABLE = "[&_th]:py-1";

type SettingsZone = "all" | "preferences" | "notifications" | "trading_risk" | "advanced_health";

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
  last_sync: string | null;
};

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

export default function SettingsPage() {
  const { toast } = useToast();
  const { ready, canAccessPrivate, canMutateLocalResearch, runtimeMode, refreshHealth } = useViewer();
  const {
    theme,
    setTheme,
    crispMode,
    setClarity,
    privacyMasked,
    togglePrivacy,
    marketColorScheme,
    setMarketColorScheme,
  } = usePreferences();

  const [zone, setZone] = useState<SettingsZone>("all");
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
          const isHealthyProbe = probe.status === "REACHABLE" || probe.status === "OK";
          toast({
            tone: isHealthyProbe ? "success" : "warn",
            title: isHealthyProbe
              ? `三段式连通诊断通过（总耗时 ${Math.round(probe.total_latency_ms)} ms）`
              : `连通诊断发现部分子阶段降级（${probe.status}）`,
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

      if (hRes.status === "fulfilled") {
        setHealth({ state: "ready", data: hRes.value });
      } else {
        const err = hRes.reason as ApiError;
        setHealth({ state: "error", error: err?.message || "健康检查失败", code: err?.code });
      }

      if (rRes.status === "fulfilled") {
        setReachability({ state: "ready", data: rRes.value });
      } else {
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
        const err = dRes.reason as ApiError;
        setDataStatus({ state: "error", error: err?.message || "读取数据源失败", code: err?.code });
      }

      if (catRes.status === "fulfilled") {
        setCatalog({ state: "ready", data: catRes.value });
      } else {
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
          const err = cRes.reason as ApiError;
          setConfig({ state: "error", error: err?.message || "读取配置失败", code: err?.code });
        }
      }

      if (silent) {
        setRefreshing(false);
        void refreshHealth();
        toast({ tone: "success", title: "系统健康与配置状态已刷新", durationMs: 2400 });
      }
    },
    [refreshHealth, toast],
  );

  useEffect(() => {
    if (!ready) return;
    void loadAll(false, canAccessPrivate);
  }, [ready, canAccessPrivate, loadAll]);

  const handleBaseCurrencyChange = (ccy: DisplayCurrency) => {
    setBaseCurrency(ccy);
    saveBaseCurrency(ccy);
    toast({
      tone: "info",
      title: `默认估值货币已切换为 ${ccy}`,
      description: "组合压测、复盘日志与周报将默认以此币种折算。",
      durationMs: 2200,
    });
  };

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
  const showPreferences = zone === "all" || zone === "preferences";
  const showNotifications = zone === "all" || zone === "notifications";
  const showTradingRisk = zone === "all" || zone === "trading_risk";
  const showAdvancedHealth = zone === "all" || zone === "advanced_health";

  return (
    <div className={`space-y-4 ${DENSE_TABLE}`}>
      <PageHead
        stage="系统 · 偏好与诊断"
        title="系统设置"
        subtitle="管理外观偏好、交易机会邮件提醒、数据源状态与系统体检；常用功能免登录即可直接使用。"
        action={
          <div className="flex flex-wrap items-center gap-2">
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
            <Button
              variant="secondary"
              size="sm"
              loading={refreshing}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
              onClick={() => void loadAll(true, canAccessPrivate)}
            >
              重新检查
            </Button>
          </div>
        }
      />

      <SegmentedTabs<SettingsZone>
        ariaLabel="系统设置分区切换"
        variant="underline"
        value={zone}
        onChange={setZone}
        items={[
          { id: "all", label: "全部设置" },
          {
            id: "preferences",
            label: "外观与显示",
            icon: <Palette className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "notifications",
            label: "邮件与提醒",
            icon: <BellRing className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "trading_risk",
            label: "评分与风控",
            icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "advanced_health",
            label: "数据源与系统体检",
            icon: <Activity className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      {/* ================================================= ZONE 1: 个人偏好 */}
      {showPreferences ? (
        <section aria-labelledby="zone-preferences-heading" className="space-y-2.5">
          <div className="flex items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 id="zone-preferences-heading" className="text-body font-semibold text-ink">
              1. 个人偏好（当前浏览器实时生效）
            </h2>
            <Pill tone="accent">无需登录 · 即改即存</Pill>
          </div>
          <Card>
            <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-5">
              <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center justify-between text-micro font-semibold text-ink">
                  <span>外观主题</span>
                  {theme === "dark" ? (
                    <Moon className="h-3.5 w-3.5 text-accent" aria-hidden />
                  ) : (
                    <Sun className="h-3.5 w-3.5 text-accent" aria-hidden />
                  )}
                </div>
                <p className="text-nano text-muted">切换冰川日间浅色或深海夜间护眼配色。</p>
                <SegmentedTabs<"light" | "dark">
                  ariaLabel="切换浅色与深色主题"
                  size="xs"
                  value={theme}
                  onChange={setTheme}
                  items={[
                    { id: "light", label: "浅色 Light" },
                    { id: "dark", label: "深色 Dark" },
                  ]}
                />
              </div>

              <div
                className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3"
                data-testid="market-color-scheme-card"
              >
                <div className="flex items-center justify-between text-micro font-semibold text-ink">
                  <span>涨跌配色习惯</span>
                  <span className="inline-flex items-center gap-1 text-nano font-semibold">
                    <span className="text-up">涨</span>
                    <span className="text-muted">/</span>
                    <span className="text-down">跌</span>
                  </span>
                </div>
                <p className="text-nano text-muted">
                  默认红涨绿跌；仅作用于行情与 K 线，系统状态灯保持绿正常/红异常。
                </p>
                <SegmentedTabs<"cn" | "us">
                  ariaLabel="切换行情涨跌配色"
                  size="xs"
                  value={marketColorScheme}
                  onChange={setMarketColorScheme}
                  items={[
                    { id: "cn", label: "红涨绿跌" },
                    { id: "us", label: "绿涨红跌" },
                  ]}
                />
              </div>

              <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center justify-between text-micro font-semibold text-ink">
                  <span>材质清晰度</span>
                  <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                </div>
                <p className="text-nano text-muted">
                  「实心高对比」关闭半透明毛玻璃，适合长时间盯盘阅读密集表格。
                </p>
                <SegmentedTabs<"glass" | "crisp">
                  ariaLabel="切换毛玻璃与高对比实心模式"
                  size="xs"
                  value={crispMode ? "crisp" : "glass"}
                  onChange={(v) => setClarity(v)}
                  items={[
                    { id: "glass", label: "冰川毛玻璃" },
                    { id: "crisp", label: "实心高对比" },
                  ]}
                />
              </div>

              <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center justify-between text-micro font-semibold text-ink">
                  <span>默认折算币种</span>
                  <Pill tone="neutral">{baseCurrency}</Pill>
                </div>
                <p className="text-nano text-muted">用于影子盘净值、组合压测与周报汇总，默认人民币。</p>
                <SegmentedTabs<DisplayCurrency>
                  ariaLabel="默认折算币种"
                  size="xs"
                  value={baseCurrency}
                  onChange={handleBaseCurrencyChange}
                  items={[
                    { id: "CNY", label: "¥ CNY" },
                    { id: "USD", label: "$ USD" },
                    { id: "HKD", label: "HK$" },
                  ]}
                />
              </div>

              <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center justify-between text-micro font-semibold text-ink">
                  <span>金额隐私遮罩</span>
                  {privacyMasked ? (
                    <EyeOff className="h-3.5 w-3.5 text-caution" aria-hidden />
                  ) : (
                    <Eye className="h-3.5 w-3.5 text-positive" aria-hidden />
                  )}
                </div>
                <p className="text-nano text-muted">
                  快捷键 <code>⌘/Ctrl + Shift + H</code>，截图或演示时隐藏账户绝对金额。
                </p>
                <Button
                  size="sm"
                  variant={privacyMasked ? "primary" : "secondary"}
                  onClick={togglePrivacy}
                  className="w-full"
                >
                  {privacyMasked ? "已隐藏金额（点击显示）" : "显示真实金额（点击遮罩）"}
                </Button>
              </div>
            </div>
          </Card>
        </section>
      ) : null}

      {/* ================================================= ZONE 2: 消息通知 */}
      {showNotifications ? (
        <section aria-labelledby="zone-notifications-heading" className="space-y-2.5">
          <div className="flex items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 id="zone-notifications-heading" className="text-body font-semibold text-ink">
              2. 消息通知（交易机会邮件提醒 · 每日早报 · 外部推送）
            </h2>
            <Pill tone="positive">邮件提醒免登录可用</Pill>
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

      {/* ================================================= ZONE 3: 交易与风控 */}
      {showTradingRisk ? (
        <section aria-labelledby="zone-trading-risk-heading" className="space-y-2.5">
          <div className="flex items-center justify-between gap-2 px-0.5">
            <div className="flex items-center gap-2">
              <span className="glacier-accent-bar" aria-hidden />
              <h2 id="zone-trading-risk-heading" className="text-body font-semibold text-ink">
                3. 评分与风控（三维综合评分权重 · 提醒触发红线）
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

      {/* ================================================= ZONE 4: 高级配置与系统健康 */}
      {showAdvancedHealth ? (
        <section aria-labelledby="zone-advanced-heading" className="space-y-3">
          <div className="flex items-center gap-2 px-0.5">
            <span className="glacier-accent-bar" aria-hidden />
            <h2 id="zone-advanced-heading" className="text-body font-semibold text-ink">
              4. 高级配置与系统健康（连通性探针 · 数据网关 · AI 大模型）
            </h2>
          </div>

          {/* Interactive 3-Stage Reachability Diagnostic Card (P0-03 / T16) */}
          <Card>
            <CardHeader
              title={
                <span className="flex flex-wrap items-center gap-2 text-body">
                  <Wifi className="h-4 w-4 text-accent" aria-hidden />
                  <span>三段式服务连通性自检（BFF → API 引擎 → 数据库 → 缓存）</span>
                  {reachability.state === "ready" ? (
                    <Pill
                      tone={
                        reachability.data.status === "OK" || reachability.data.status === "REACHABLE"
                          ? "positive"
                          : "caution"
                      }
                    >
                      {reachability.data.status === "OK" || reachability.data.status === "REACHABLE"
                        ? "全链路通畅"
                        : "部分子阶段降级"}
                    </Pill>
                  ) : reachability.state === "error" ? (
                    <Pill tone="negative">连接异常</Pill>
                  ) : null}
                </span>
              }
              description="无需管理员密钥即可区分「前端网关不可达」「后端量化引擎离线」或「数据库/缓存响应延迟」。"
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
              <LoadingBlock label="正在探测三段式服务连通性…" rows={2} />
            ) : reachability.state === "error" ? (
              <ErrorBlock
                title="后端量化引擎探针未响应"
                message={`${reachability.error}${reachability.code ? `（${reachability.code}）` : ""}。前端 Next.js BFF 正常渲染，但无法连接后端 FastAPI 服务。`}
                retrying={probingReachability}
                onRetry={() => void runReachabilityProbe(true)}
              />
            ) : (
              <div className="grid grid-cols-1 gap-2.5 border-t border-line p-4 sm:grid-cols-3">
                <div className="rounded-subcard border border-line bg-panelSolid p-3">
                  <div className="flex items-center justify-between text-micro">
                    <span className="font-semibold text-ink">阶段 1 · API 量化进程</span>
                    <Pill tone={reachability.data.stages?.api_process?.ok !== false ? "positive" : "negative"}>
                      {reachability.data.stages?.api_process?.ok !== false ? "在线" : "离线"}
                    </Pill>
                  </div>
                  <div className="num mt-1 text-nano text-muted">
                    版本 v{reachability.data.version} · 角色{" "}
                    {reachability.data.viewer_role === "admin"
                      ? "管理员"
                      : reachability.data.viewer_role === "local_owner"
                        ? "本地研究所有者"
                        : "公开只读"}
                  </div>
                </div>

                <div className="rounded-subcard border border-line bg-panelSolid p-3">
                  <div className="flex items-center justify-between text-micro">
                    <span className="font-semibold text-ink">阶段 2 · 数据库存储层</span>
                    <Pill tone={reachability.data.stages?.database?.ok ? "positive" : "negative"}>
                      {reachability.data.stages?.database?.ok ? "读写正常" : "连接异常"}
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
                    <Pill tone={reachability.data.stages?.cache?.ok !== false ? "positive" : "caution"}>
                      {reachability.data.stages?.cache?.ok !== false ? "缓存就绪" : "降级直连"}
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
                  <Pill tone={runtimeMode === "local_research" ? "accent" : "positive"}>
                    {runtimeMode === "local_research" ? "本地研究模式" : "云端托管模式"}
                  </Pill>
                </span>
              }
              description="一眼看清登录权限、本地计算、免费行情、云端连接、后台扫描、晨报提醒、通知推送、模拟交易和数据库是否正常运行。"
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
                  const rawStatus = (sub?.status || (meta.key === "database" ? (health.data.database_connected ? "OK" : "OFFLINE") : "UNKNOWN")).toUpperCase();
                  const tone =
                    rawStatus === "OK" || rawStatus === "HEALTHY" || rawStatus === "REACHABLE"
                      ? "positive"
                      : rawStatus === "DEGRADED" || rawStatus === "WARN" || rawStatus === "COOLDOWN"
                        ? "caution"
                        : rawStatus === "DISABLED" || rawStatus === "STANDBY" || rawStatus === "UNKNOWN"
                          ? "neutral"
                          : "negative";
                  const labelText = sub?.label_zh || labelHealthStatus(rawStatus);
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

          {/* v4.6 Plain-Chinese Data Source Transparency (Free vs Unlicensed Paid) */}
          <DataSourceCatalogCard />

          {/* Local CSV / Parquet Dataset Import & Export (USER_IMPORTED) */}
          <DatasetImportExportCard canMutate={canMutateLocalResearch} />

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
                      health.data.database_connected
                        ? { tone: "positive", text: "已连接" }
                        : { tone: "negative", text: "未连接" }
                    }
                    detail={
                      health.data.database_connected
                        ? undefined
                        : health.data.database_error || "连接异常"
                    }
                  />
                  <Row label="缓存" value={health.data.cache_type} />
                  {health.data.subsystems?.market_data ? (
                    <Row
                      label="行情网关"
                      pill={{
                        tone:
                          health.data.subsystems.market_data.status === "OK"
                            ? "positive"
                            : "caution",
                        text:
                          health.data.subsystems.market_data.label_zh ||
                          labelHealthStatus(health.data.subsystems.market_data.status),
                      }}
                    />
                  ) : null}
                  {health.data.subsystems?.scheduler_worker ? (
                    <Row
                      label="调度心跳"
                      pill={{
                        tone:
                          health.data.subsystems.scheduler_worker.status === "OK"
                            ? "positive"
                            : "neutral",
                        text:
                          health.data.subsystems.scheduler_worker.label_zh ||
                          labelHealthStatus(health.data.subsystems.scheduler_worker.status),
                      }}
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
                    由后端记录的真实行情请求延迟与错误统计；无记录代表本进程启动后尚未触发该源。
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
                        <Th align="right">错误次数</Th>
                        <Th align="right">最近同步</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {dataStatus.data.map((d) => (
                        <tr
                          key={d.source}
                          className="transition-colors duration-fast hover:bg-accent/[0.04]"
                        >
                          <Td className="num font-medium text-ink">{d.source}</Td>
                          <Td>
                            <Pill
                              tone={
                                d.status === "OK" || d.status === "HEALTHY"
                                  ? "positive"
                                  : d.status === "DEGRADED"
                                    ? "caution"
                                    : "neutral"
                              }
                              title={`状态：${d.status}`}
                            >
                              {labelHealthStatus(d.status)}
                            </Pill>
                          </Td>
                          <Td align="right" className="num text-inkSoft">
                            {d.latency_ms == null ? "—" : `${d.latency_ms} ms`}
                          </Td>
                          <Td align="right" className="num text-inkSoft">
                            {d.error_count}
                          </Td>
                          <Td align="right" className="num text-muted">
                            {formatDateTime(d.last_sync) || "—"}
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
                        ? "accent"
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
                            : "可选未配置";
                  return (
                    <div
                      key={p.id}
                      className="glass-subcard flex flex-col justify-between gap-2 p-3"
                    >
                      <div className="space-y-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-label font-semibold text-ink">{p.name}</div>
                            <div className="flex flex-wrap items-center gap-1 pt-0.5 text-[10.5px] text-muted">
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
                              className="rounded-pill bg-accentSoft/60 px-2 py-0.5 text-[10px] font-medium text-accentStrong"
                            >
                              {cap}
                            </span>
                          ))}
                        </div>
                        {p.latency_ms != null ? (
                          <span className="num text-[10.5px] text-muted">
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
  pill?: { tone: "positive" | "negative" | "caution" | "neutral"; text: string };
  detail?: string;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-1 last:border-0">
      <dt className="text-micro text-muted">{label}</dt>
      <dd className="flex min-w-0 items-baseline gap-1.5 text-right">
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

