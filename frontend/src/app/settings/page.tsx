"use client";

import { useCallback, useEffect, useState } from "react";
import { Database, Plug, RefreshCw, Save, Settings2 } from "lucide-react";
import {
  ApiError,
  fetchAdaptersStatus,
  fetchConfig,
  fetchDataStatus,
  fetchHealth,
  updateConfig,
  type AdapterStatus,
  type AppConfig,
} from "@/lib/api";
import { LlmSettingsCard } from "@/components/LlmSettingsCard";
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

  const loadAll = useCallback(async () => {
    setHealth({ state: "loading" });
    setAdapters({ state: "loading" });
    setDataStatus({ state: "loading" });
    setConfig({ state: "loading" });

    try {
      setHealth({ state: "ready", data: await fetchHealth() });
    } catch (e) {
      const err = e as ApiError;
      setHealth({ state: "error", error: err.message, code: err.code });
    }
    try {
      const a = await fetchAdaptersStatus();
      setAdapters({ state: "ready", data: a.adapters || {} });
    } catch (e) {
      const err = e as ApiError;
      setAdapters({ state: "error", error: err.message, code: err.code });
    }
    try {
      setDataStatus({ state: "ready", data: (await fetchDataStatus()) as DataSource[] });
    } catch (e) {
      const err = e as ApiError;
      setDataStatus({ state: "error", error: err.message, code: err.code });
    }
    try {
      const c = await fetchConfig();
      setConfig({ state: "ready", data: c.config });
      setPersisted(c.persisted);
      setDraft({
        weights: mapToStrings(c.config.scoring_weights),
        thresholds: mapToStrings(c.config.decision_thresholds),
      });
    } catch (e) {
      const err = e as ApiError;
      setConfig({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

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
      // rejected_keys 在 NO_CHANGE 与 UPDATED 两种响应里都可能出现，一律照实展示，绝不吞掉。
      const rejected = res.rejected_keys
        ? Object.entries(res.rejected_keys)
            .filter(([, keys]) => keys.length > 0)
            .map(([group, keys]) => `${group}: ${keys.join("、")}`)
            .join("；")
        : "";
      const text = `${res.message}${rejected ? ` 未识别的配置项未写入：${rejected}` : ""}`;
      if (res.status === "NO_CHANGE" || rejected) {
        setSaveMsg({ tone: "warn", text });
      } else {
        setSaveMsg({ tone: "success", text });
      }
    } catch (e) {
      const err = e as ApiError;
      setSaveMsg({
        tone: "danger",
        text: `${err.message}${err.code ? `（${err.code}）` : ""}`,
      });
    } finally {
      setSaving(false);
    }
  };

  const adapterEntries = adapters.state === "ready" ? Object.entries(adapters.data) : [];

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="数据与设置"
        subtitle={
          persisted === true
            ? "查看各数据源与集成的真实状态，并调整持久化生效的评分权重与决策阈值。"
            : "查看各数据源与集成的真实状态。此处的权重设置只影响本次运行，重启后恢复默认。"
        }
        action={
          <Button variant="secondary" size="sm" onClick={loadAll}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            重新检查
          </Button>
        }
      />

      <LlmSettingsCard />

      <WebhookSettingsCard />

      <div className="grid gap-3 lg:grid-cols-3">
        <Card>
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
              onRetry={loadAll}
            />
          ) : null}
          {health.state === "ready" ? (
            <dl className="px-3 pb-2.5 text-label">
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

        <Card className="lg:col-span-2">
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
              onRetry={loadAll}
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
                    <tr key={d.source} className="hover:bg-panelAlt">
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
                          title={`后端返回的原始状态：${d.status}`}
                        >
                          {d.status}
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

      <Card>
        <CardHeader
          title="本地集成"
          description={
            <span className="text-micro text-muted">
              检测规则：目录是否存在且可导入。MOUNTED 表示已挂载，STANDALONE_FALLBACK
              表示使用内置降级实现。
            </span>
          }
        />
        {adapters.state === "loading" ? <LoadingBlock rows={3} /> : null}
        {adapters.state === "error" ? (
          <ErrorBlock
            title="集成状态读取失败"
            message={`${adapters.error}${adapters.code ? `（${adapters.code}）` : ""}。此时无法确认集成是否可用。`}
            onRetry={loadAll}
          />
        ) : null}
        {adapters.state === "ready" ? (
          adapterEntries.length === 0 ? (
            <EmptyBlock
              title="未检测到任何集成"
              description="后端没有返回集成列表，不代表这些集成可用。"
            />
          ) : (
            <ul className="divide-y divide-line border-t border-line">
              {adapterEntries.map(([name, info]) => (
                <li
                  key={name}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5"
                >
                  <div className="min-w-0">
                    <div className="num text-label font-medium text-ink">{name}</div>
                    <div className="truncate text-micro text-muted">{info.path}</div>
                    {info.features?.length ? (
                      <div className="text-micro text-muted">能力：{info.features.join("、")}</div>
                    ) : null}
                  </div>
                  <Pill
                    tone={info.status === "MOUNTED" ? "positive" : "caution"}
                    title={`后端返回的原始状态：${info.status}`}
                  >
                    {info.status === "MOUNTED" ? "已挂载" : "内置降级"}
                  </Pill>
                </li>
              ))}
            </ul>
          )
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Settings2 className="h-3.5 w-3.5 text-accent" aria-hidden />
              评分权重与决策阈值
            </span>
          }
          description={
            <span className="text-micro text-muted">
              {persisted === true
                ? "修改将持久化写入数据库，并立即在评分融合与信号分级中生效。"
                : "修改只对当前进程生效，「保存」不会写入磁盘。"}
            </span>
          }
          aside={
            <Button
              variant="primary"
              size="sm"
              onClick={save}
              loading={saving}
              disabled={config.state !== "ready"}
            >
              <Save className="h-3.5 w-3.5" aria-hidden />
              {persisted === true ? "保存配置" : "保存到本次运行"}
            </Button>
          }
        />

        <div className="space-y-2 px-3 pt-2.5">
          <Notice
            tone={persisted === true ? "info" : "warn"}
            title={persisted === true ? "配置已持久化" : "配置不会持久化"}
          >
            <span className="text-micro">
              {persisted === true
                ? "后端已将配置持久化到数据库，重启服务后保留，且修改后立即影响三维评分与 L1/L2/L3 判定。"
                : `服务重启后所有修改恢复为默认值。此处也不提供「已永久保存」状态，以免误判。${
                    persisted === null ? "（后端未返回 persisted 字段，按不持久化处理。）" : ""
                  }`}
            </span>
          </Notice>

          {saveMsg ? (
            <Notice
              tone={
                saveMsg.tone === "success" ? "success" : saveMsg.tone === "warn" ? "warn" : "danger"
              }
            >
              <span className="text-micro">{saveMsg.text}</span>
            </Notice>
          ) : null}
        </div>

        {config.state === "loading" ? <LoadingBlock rows={4} /> : null}
        {config.state === "error" ? (
          <ErrorBlock
            title="配置读取失败"
            message={`${config.error}${config.code ? `（${config.code}）` : ""}。此时下方不会显示任何权重或阈值，也不能保存。`}
            onRetry={loadAll}
          />
        ) : null}

        {config.state === "ready" ? (
          <div className="grid gap-3 px-3 py-2.5 lg:grid-cols-2">
            <div>
              <div className="mb-1 text-label font-medium text-inkSoft">评分权重</div>
              <div className="space-y-1">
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
              <div className="mb-1 text-label font-medium text-inkSoft">决策阈值</div>
              <div className="space-y-1">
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
          <div className="border-t border-line px-3 py-1.5 text-micro text-muted">
            默认股票池 <span className="num text-inkSoft">{config.data.default_universe.length}</span>{" "}
            只 · 基准 <span className="num text-inkSoft">{config.data.benchmark}</span> ·
            {config.data.updated_at
              ? ` 最后修改 ${formatDateTime(config.data.updated_at)}`
              : " 当前使用默认配置"}
          </div>
        ) : null}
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
