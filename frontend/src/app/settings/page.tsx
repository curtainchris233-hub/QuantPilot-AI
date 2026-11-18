"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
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
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  PageHead,
  TableWrap,
  Td,
  Th,
  formatDateTime,
} from "@/components/ui";

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

type Health = Awaited<ReturnType<typeof fetchHealth>>;
type DataSource = { source: string; status: string; latency_ms: number | null; error_count: number; last_sync: string | null };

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
  "num w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-body text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

export default function SettingsPage() {
  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [adapters, setAdapters] = useState<LoadState<Record<string, AdapterStatus>>>({ state: "loading" });
  const [dataStatus, setDataStatus] = useState<LoadState<DataSource[]>>({ state: "loading" });
  const [config, setConfig] = useState<LoadState<AppConfig>>({ state: "loading" });
  const [draft, setDraft] = useState<{ weights: Record<string, string>; thresholds: Record<string, string> }>({
    weights: {},
    thresholds: {},
  });
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<{ tone: "success" | "warn" | "danger"; text: string } | null>(null);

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
      if (res.status === "NO_CHANGE") {
        const rejected = res.rejected_keys
          ? Object.entries(res.rejected_keys)
              .map(([group, keys]) => `${group}: ${keys.join("、")}`)
              .join("；")
          : "";
        setSaveMsg({ tone: "warn", text: `${res.message}${rejected ? ` 未识别：${rejected}` : ""}` });
      } else {
        setSaveMsg({ tone: "success", text: res.message });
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
    <div className="space-y-5">
      <PageHead
        title="数据与设置"
        subtitle="查看各数据源与集成的真实状态。此处的权重设置只影响本次运行，重启后恢复默认。"
        action={
          <Button variant="secondary" size="sm" onClick={loadAll}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            重新检查
          </Button>
        }
      />

      <div className="grid gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-2">
                <Database className="h-4 w-4 text-accent" aria-hidden />
                系统状态
              </span>
            }
          />
          {health.state === "loading" ? <LoadingBlock rows={3} /> : null}
          {health.state === "error" ? (
            <ErrorBlock title="健康检查失败" message={health.error} onRetry={loadAll} />
          ) : null}
          {health.state === "ready" ? (
            <dl className="space-y-1.5 px-5 pb-4 text-label">
              <Row label="服务" value={health.data.app_name} />
              <Row label="版本" value={health.data.version} />
              <Row label="环境" value={health.data.environment} />
              <Row
                label="数据库"
                value={health.data.database_connected ? "已连接" : `未连接（${health.data.database_error || "未知错误"}）`}
                tone={health.data.database_connected ? "positive" : "negative"}
              />
              <Row label="缓存" value={health.data.cache_type} />
              <Row label="检查时间" value={formatDateTime(health.data.checked_at) || "—"} />
            </dl>
          ) : null}
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title={
              <span className="flex items-center gap-2">
                <Plug className="h-4 w-4 text-accent" aria-hidden />
                数据源健康
              </span>
            }
            description="由后端记录的实际请求结果。没有记录代表尚未成功调用过。"
          />
          {dataStatus.state === "loading" ? <LoadingBlock rows={3} /> : null}
          {dataStatus.state === "error" ? (
            <ErrorBlock title="数据源状态读取失败" message={dataStatus.error} onRetry={loadAll} />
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
                    <Th>最近同步</Th>
                  </tr>
                </thead>
                <tbody>
                  {dataStatus.data.map((d) => (
                    <tr key={d.source} className="hover:bg-panelAlt">
                      <Td className="num font-medium text-ink">{d.source}</Td>
                      <Td>
                        <Badge
                          tone={
                            d.status === "OK" || d.status === "HEALTHY"
                              ? "positive"
                              : d.status === "DEGRADED"
                                ? "caution"
                                : "neutral"
                          }
                        >
                          {d.status}
                        </Badge>
                      </Td>
                      <Td align="right" className="num text-inkSoft">
                        {d.latency_ms == null ? "—" : `${d.latency_ms} ms`}
                      </Td>
                      <Td align="right" className="num text-inkSoft">
                        {d.error_count}
                      </Td>
                      <Td className="num text-muted">{formatDateTime(d.last_sync) || "—"}</Td>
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
          description="检测规则：目录是否存在且可导入。MOUNTED 表示已挂载，STANDALONE_FALLBACK 表示使用内置降级实现。"
        />
        {adapters.state === "loading" ? <LoadingBlock rows={3} /> : null}
        {adapters.state === "error" ? (
          <ErrorBlock title="集成状态读取失败" message={adapters.error} onRetry={loadAll} />
        ) : null}
        {adapters.state === "ready" ? (
          adapterEntries.length === 0 ? (
            <EmptyBlock title="未检测到任何集成" />
          ) : (
            <ul className="divide-y divide-line border-t border-line">
              {adapterEntries.map(([name, info]) => (
                <li key={name} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
                  <div className="min-w-0">
                    <div className="num text-body font-medium text-ink">{name}</div>
                    <div className="truncate text-label text-muted">{info.path}</div>
                    {info.features?.length ? (
                      <div className="mt-1 text-micro text-muted">能力：{info.features.join("、")}</div>
                    ) : null}
                  </div>
                  <Badge tone={info.status === "MOUNTED" ? "positive" : "caution"}>
                    {info.status === "MOUNTED" ? "已挂载" : "内置降级"}
                  </Badge>
                </li>
              ))}
            </ul>
          )
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              <Settings2 className="h-4 w-4 text-accent" aria-hidden />
              评分权重与决策阈值
            </span>
          }
          description="修改只对当前进程生效，「保存」不会写入磁盘。"
          aside={
            <Button variant="primary" size="sm" onClick={save} loading={saving} disabled={config.state !== "ready"}>
              <Save className="h-3.5 w-3.5" aria-hidden />
              保存到本次运行
            </Button>
          }
        />

        <div className="px-5 pt-3">
          <Notice tone="warn" title="配置不会持久化">
            服务重启后所有修改恢复为默认值。此处也不提供「已永久保存」状态，以免误判。
          </Notice>
        </div>

        {saveMsg ? (
          <div className="px-5 pt-3">
            <Notice tone={saveMsg.tone === "success" ? "success" : saveMsg.tone === "warn" ? "warn" : "danger"}>
              {saveMsg.text}
            </Notice>
          </div>
        ) : null}

        {config.state === "loading" ? <LoadingBlock rows={4} /> : null}
        {config.state === "error" ? (
          <ErrorBlock title="配置读取失败" message={config.error} onRetry={loadAll} />
        ) : null}

        {config.state === "ready" ? (
          <div className="grid gap-6 px-5 py-4 lg:grid-cols-2">
            <div>
              <div className="mb-2 text-label font-medium text-inkSoft">评分权重</div>
              <div className="space-y-2">
                {Object.entries(draft.weights).map(([k, v]) => (
                  <label key={k} className="flex items-center justify-between gap-3">
                    <span className="text-label text-muted">{WEIGHT_LABEL[k] || k}</span>
                    <input
                      className={`${INPUT} max-w-[8rem]`}
                      inputMode="decimal"
                      value={v}
                      onChange={(e) =>
                        setDraft((prev) => ({ ...prev, weights: { ...prev.weights, [k]: e.target.value } }))
                      }
                    />
                  </label>
                ))}
              </div>
            </div>
            <div>
              <div className="mb-2 text-label font-medium text-inkSoft">决策阈值</div>
              <div className="space-y-2">
                {Object.entries(draft.thresholds).map(([k, v]) => (
                  <label key={k} className="flex items-center justify-between gap-3">
                    <span className="text-label text-muted">{THRESHOLD_LABEL[k] || k}</span>
                    <input
                      className={`${INPUT} max-w-[8rem]`}
                      inputMode="decimal"
                      value={v}
                      onChange={(e) =>
                        setDraft((prev) => ({ ...prev, thresholds: { ...prev.thresholds, [k]: e.target.value } }))
                      }
                    />
                  </label>
                ))}
              </div>
            </div>
          </div>
        ) : null}

        {config.state === "ready" ? (
          <div className="border-t border-line px-5 py-3 text-label text-muted">
            默认股票池 {config.data.default_universe.length} 只 · 基准 {config.data.benchmark} ·
            {config.data.updated_at
              ? ` 本次运行最后修改 ${formatDateTime(config.data.updated_at)}`
              : " 本次运行尚未修改"}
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
}: {
  label: string;
  value: string;
  tone?: "positive" | "negative";
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-muted">{label}</dt>
      <dd
        className={
          "text-right font-medium " +
          (tone === "positive" ? "text-positive" : tone === "negative" ? "text-negative" : "text-ink")
        }
      >
        {value}
      </dd>
    </div>
  );
}

function mapToStrings(src: Record<string, number> | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(src || {})) out[k] = String(v);
  return out;
}
