"use client";

import { useCallback, useEffect, useState } from "react";
import { Database, Layers, Plug, RefreshCw, Save, Settings2, ShieldCheck } from "lucide-react";
import {
  ApiError,
  fetchAdaptersStatus,
  fetchConfig,
  fetchDataStatus,
  fetchHealth,
  fetchProviderCatalog,
  updateConfig,
  type AdapterStatus,
  type AppConfig,
  type ProviderCatalogResponse,
} from "@/lib/api";
import { DailyReportSettingsCard } from "@/components/DailyReportSettingsCard";
import { LlmSettingsCard } from "@/components/LlmSettingsCard";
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
  TableWrap,
  Td,
  Th,
  formatDateTime,
} from "@/components/ui";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import { labelHealthStatus } from "@/lib/format";

/* 共享 Td/Th 默认已是 px-3 py-1.5（组件负责行高），这里只把表头 py 再压到 1。
   不需要 !important。 */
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
  last_sync: string | null;
};

const WEIGHT_LABEL: Record<string, string> = {
  investment_weight: "投资价值权重",
  timing_weight: "交易时机权重",
  risk_penalty: "风险扣减系数",
};

const THRESHOLD_LABEL: Record<string, string> = {
  l2_min_investment: "L2 最低投资评分",
  l2_min_timing: "L2 最低时机评分",
  l2_max_risk: "L2 最高风险评分",
  l1_max_risk_trigger: "L1 风险触发阈值",
};

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-label text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

export default function SettingsPage() {
  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [adapters, setAdapters] = useState<LoadState<Record<string, AdapterStatus>>>({
    state: "loading",
  });
  const [dataStatus, setDataStatus] = useState<LoadState<DataSource[]>>({ state: "loading" });
  const [catalog, setCatalog] = useState<LoadState<ProviderCatalogResponse>>({ state: "loading" });
  const [config, setConfig] = useState<LoadState<AppConfig>>({ state: "loading" });
  // 后端 GET /api/settings/config 明确返回 persisted:false。这里照实读取而不是写死，
  // 以免将来后端真的落盘时页面还在说「不会持久化」。
  const [persisted, setPersisted] = useState<boolean | null>(null);
  const [draft, setDraft] = useState<{
    weights: Record<string, string>;
    thresholds: Record<string, string>;
  }>({
    weights: {},
    thresholds: {},
  });
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<{ tone: "success" | "warn" | "danger"; text: string } | null>(
    null,
  );

  const { toast } = useToast();
  const [refreshing, setRefreshing] = useState(false);
  const [showDevDiag, setShowDevDiag] = useState(false);
  const [savedTick, setSavedTick] = useState(false);

  const loadAll = useCallback(async (silent = false) => {
    if (silent) {
      setRefreshing(true);
    } else {
      setHealth({ state: "loading" });
      setAdapters({ state: "loading" });
      setDataStatus({ state: "loading" });
      setCatalog({ state: "loading" });
      setConfig({ state: "loading" });
    }

    const [hRes, aRes, dRes, cRes, catRes] = await Promise.allSettled([
      fetchHealth(),
      fetchAdaptersStatus(),
      fetchDataStatus(),
      fetchConfig(),
      fetchProviderCatalog(),
    ]);

    if (hRes.status === "fulfilled") {
      setHealth({ state: "ready", data: hRes.value });
    } else {
      const err = hRes.reason as ApiError;
      setHealth({ state: "error", error: err?.message || "健康检查失败", code: err?.code });
    }

    if (aRes.status === "fulfilled") {
      setAdapters({ state: "ready", data: aRes.value.adapters || {} });
    } else {
      const err = aRes.reason as ApiError;
      setAdapters({ state: "error", error: err?.message || "读取集成失败", code: err?.code });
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
      setCatalog({ state: "error", error: err?.message || "读取机构数据源目录失败", code: err?.code });
    }

    if (cRes.status === "fulfilled") {
      setConfig({ state: "ready", data: cRes.value.config });
      setPersisted(cRes.value.persisted);
      setDraft({
        weights: mapToStrings(cRes.value.config.scoring_weights),
        thresholds: mapToStrings(cRes.value.config.decision_thresholds),
      });
    } else {
      const err = cRes.reason as ApiError;
      setConfig({ state: "error", error: err?.message || "读取配置失败", code: err?.code });
    }

    if (silent) {
      setRefreshing(false);
      toast({ tone: "success", title: "系统状态与数据源已刷新", durationMs: 2400 });
    }
  }, [toast]);

  useEffect(() => {
    loadAll(false);
  }, [loadAll]);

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
    setSaveMsg(null);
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
      setDraft({
        weights: mapToStrings(res.config.scoring_weights),
        thresholds: mapToStrings(res.config.decision_thresholds),
      });
      // rejected_keys 在 NO_CHANGE 与 UPDATED 两种响应里都可能出现，一律照实展示，绝不吞掉。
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
        toast({ tone: "success", title: "权重与阈值已生效", description: text });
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

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="系统配置"
        subtitle={
          persisted === true
            ? "管理 AI 大模型、异动推送、数据源健康及持久化评分权重。"
            : "查看各数据源与集成状态。当前权重修改仅作用于本次进程，重启后恢复默认。"
        }
        action={
          <Button
            variant="secondary"
            size="sm"
            loading={refreshing}
            icon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={() => loadAll(true)}
          >
            重新检查
          </Button>
        }
      />

      <DailyReportSettingsCard />

      <SystemReliabilityCard />

      <LlmSettingsCard />

      <WebhookSettingsCard />

      <div className="grid gap-3 lg:grid-cols-3">
        <Card className="min-w-0 overflow-hidden">
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <Database className="h-3.5 w-3.5 text-accent" aria-hidden />
                系统状态
              </span>
            }
          />
          {health.state === "loading" ? <LoadingBlock rows={3} /> : null}
          {health.state === "error" ? (
            <ErrorBlock
              title="健康检查失败"
              message={`${health.error}${health.code ? `（${health.code}）` : ""}。此时无法判断服务与数据库是否正常。`}
              retrying={refreshing}
              onRetry={() => loadAll(true)}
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
                detail={health.data.database_connected ? undefined : health.data.database_error || "未知错误"}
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
                数据源健康
              </span>
            }
            description={
              <span className="text-micro text-muted">
                由后端记录的实际请求结果。没有记录代表尚未成功调用过。
              </span>
            }
          />
          {dataStatus.state === "loading" ? <LoadingBlock rows={3} /> : null}
          {dataStatus.state === "error" ? (
            <ErrorBlock
              title="数据源状态读取失败"
              message={`${dataStatus.error}${dataStatus.code ? `（${dataStatus.code}）` : ""}。此时不能认为数据源正常。`}
              retrying={refreshing}
              onRetry={() => loadAll(true)}
            />
          ) : null}
          {dataStatus.state === "ready" ? (
            dataStatus.data.length === 0 ? (
              <EmptyBlock
                title="暂无数据源调用记录"
                description="后端还没有成功拉取过行情，因此没有健康记录。这并不代表数据源可用。"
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
                    <tr key={d.source} className="transition-colors duration-fast hover:bg-accent/[0.04]">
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
                          title={`原始状态：${d.status}`}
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
            onRetry={() => loadAll(true)}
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
                      <span className="num text-[10.5px] text-muted">{Math.round(p.latency_ms)} ms</span>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Settings2 className="h-3.5 w-3.5 text-accent" aria-hidden />
              评分权重与决策阈值
              {isDirty ? <Pill tone="caution">有未保存修改</Pill> : null}
            </span>
          }
          description={
            <span className="text-micro text-muted">
              {persisted === true
                ? "已开启数据库持久化，保存后立即影响三维评分融合与 L1/L2/L3 判定。"
                : "修改只对当前进程生效，「保存」不会写入磁盘。"}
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
                {persisted === true ? "保存配置" : "保存到本次运行"}
              </Button>
            </div>
          }
        />

        {persisted !== true ? (
          <div className="px-4 pt-1">
            <Notice tone="warn" title="配置不会持久化">
              <span className="text-micro">
                服务重启后所有修改恢复为默认值。
                {persisted === null ? "（后端未返回 persisted 字段，按不持久化处理。）" : ""}
              </span>
            </Notice>
          </div>
        ) : null}

        {saveMsg ? (
          <div className="px-4 pt-2">
            <Notice
              tone={
                saveMsg.tone === "success" ? "success" : saveMsg.tone === "warn" ? "warn" : "danger"
              }
            >
              <span className="text-micro">{saveMsg.text}</span>
            </Notice>
          </div>
        ) : null}

        {config.state === "loading" ? <LoadingBlock rows={4} /> : null}
        {config.state === "error" ? (
          <ErrorBlock
            title="配置读取失败"
            message={`${config.error}${config.code ? `（${config.code}）` : ""}。此时下方不会显示任何权重或阈值，也不能保存。`}
            retrying={refreshing}
            onRetry={() => loadAll(true)}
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
              : " 尚未修改"}
          </div>
        ) : null}
      </Card>

      {/* Progressive Disclosure: Local Adapter Paths tucked into Developer Diagnostics */}
      <Card>
        <div className="flex items-center justify-between gap-3 px-4 py-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="glacier-accent-bar" aria-hidden />
              <h2 className="text-body font-semibold text-ink">开发者诊断 · 本地模块集成</h2>
              {adapters.state === "ready" ? (
                <Pill tone="neutral">{adapterEntries.length} 项</Pill>
              ) : null}
            </div>
            <p className="mt-0.5 text-micro text-muted">
              检测本地后端扩展包挂载与内置降级状态，日常使用无需调整。
            </p>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setShowDevDiag((v) => !v)}
          >
            <ChevronToggle open={showDevDiag} />
            {showDevDiag ? "收起诊断" : "展开诊断"}
          </Button>
        </div>
        <Collapsible open={showDevDiag}>
          <div className="border-t border-line">
            {adapters.state === "loading" ? <LoadingBlock rows={2} /> : null}
            {adapters.state === "error" ? (
              <ErrorBlock
                title="集成状态读取失败"
                message={`${adapters.error}${adapters.code ? `（${adapters.code}）` : ""}`}
                onRetry={() => loadAll(true)}
              />
            ) : null}
            {adapters.state === "ready" ? (
              adapterEntries.length === 0 ? (
                <EmptyBlock title="未检测到任何本地扩展集成" />
              ) : (
                <ul className="divide-y divide-line">
                  {adapterEntries.map(([name, info]) => (
                    <li
                      key={name}
                      className="flex flex-wrap items-center justify-between gap-2 px-4 py-2"
                    >
                      <div className="min-w-0">
                        <div className="num text-label font-medium text-ink">{name}</div>
                        <div className="truncate text-nano text-muted">{info.path}</div>
                        {info.features?.length ? (
                          <div className="text-micro text-muted">能力：{info.features.join("、")}</div>
                        ) : null}
                      </div>
                      <Pill
                        tone={info.status === "MOUNTED" ? "positive" : "caution"}
                        title={`原始状态：${info.status}`}
                      >
                        {info.status === "MOUNTED" ? "已挂载" : "内置降级"}
                      </Pill>
                    </li>
                  ))}
                </ul>
              )
            ) : null}
          </div>
        </Collapsible>
      </Card>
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
