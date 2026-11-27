"use client";

import { useCallback, useEffect, useState } from "react";
import { Activity, BellRing, CheckCircle2, Clock, RefreshCw, Send, ShieldCheck } from "lucide-react";
import {
  ApiError,
  fetchSystemReliabilityStatus,
  testUnifiedNotification,
  type SystemReliabilityStatus,
} from "@/lib/api";
import {
  Button,
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  formatDateTime,
} from "@/components/ui";
import { useToast } from "@/components/motion";

const JOB_LABEL: Record<string, { name: string; desc: string }> = {
  monitor_cycle: { name: "多市场实时监控 (monitor)", desc: "独立守护进程，按交易时段轮询异动与策略信号" },
  daily_report: { name: "每日投研日报 (08:00 BJT)", desc: "自动生成跨市场中文投研晨报并推送至配置邮箱" },
  market_sync: { name: "行情与因子同步", desc: "后台定时同步核心池与自选股历史行情" },
  weekly_digest: { name: "每周复盘归因周报", desc: "每周六自动汇总实盘战绩与校准归因" },
  train_ml: { name: "量化因子/模型重训", desc: "定时滚动更新预测因子特征集" },
};

const CHANNEL_META: Record<string, { label: string; envHint: string }> = {
  email: { label: "真实邮件 (Resend / SMTP)", envHint: "RESEND_API_KEY 或 SMTP_*" },
  pushplus: { label: "PushPlus (微信推送)", envHint: "PUSHPLUS_TOKEN" },
  telegram: { label: "Telegram Bot", envHint: "TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID" },
  bark: { label: "Bark (iOS 强提醒)", envHint: "BARK_DEVICE_KEY" },
  discord: { label: "Discord Webhook", envHint: "DISCORD_WEBHOOK_URL" },
  webhook: { label: "自定义 Webhook (飞书/钉钉)", envHint: "下方 Webhook 卡片配置" },
};

function jobTone(status: string): "positive" | "caution" | "negative" | "neutral" {
  switch (status) {
    case "OK":
      return "positive";
    case "DEGRADED":
    case "RUNNING":
      return "caution";
    case "FAILED":
      return "negative";
    default:
      return "neutral";
  }
}

function jobStatusText(status: string): string {
  switch (status) {
    case "OK":
      return "运行正常";
    case "DEGRADED":
      return "部分降级";
    case "FAILED":
      return "执行异常";
    case "RUNNING":
      return "运行中";
    case "NEVER_RUN":
      return "尚未运行";
    default:
      return status;
  }
}

function fmtMs(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function SystemReliabilityCard() {
  const { toast } = useToast();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<SystemReliabilityStatus | null>(null);
  const [testing, setTesting] = useState(false);
  const [testingChannel, setTestingChannel] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchSystemReliabilityStatus();
      setStatus(data);
    } catch (e) {
      setError((e as ApiError).message || "读取系统监控可靠性状态失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleTestNotify = async (channel?: string) => {
    if (channel) {
      setTestingChannel(channel);
    } else {
      setTesting(true);
    }
    try {
      const res = await testUnifiedNotification(channel ? [channel] : undefined);
      await load();
      if (res.sent_count > 0) {
        toast({
          tone: "success",
          title: `统一通道测试成功（已送达 ${res.sent_count} 路）`,
          description:
            res.failed_count > 0
              ? `另有 ${res.failed_count} 路推送失败，请查看推送台账。`
              : "已写入统一推送台账并记录端到端延迟。",
        });
      } else if (res.unconfigured_count > 0 && res.failed_count === 0) {
        toast({
          tone: "warn",
          title: "目标通知通道尚未配置",
          description: "系统已如实记录 NOT_CONFIGURED，请在服务端 .env 配置对应凭据。",
        });
      } else {
        toast({
          tone: "danger",
          title: "统一通道测试未送达",
          description: `失败 ${res.failed_count} 路 · 未配置 ${res.unconfigured_count} 路，请排查服务端凭据或网络。`,
        });
      }
    } catch (e) {
      toast({
        tone: "danger",
        title: "测试推送请求异常",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setTesting(false);
      setTestingChannel(null);
    }
  };

  const configuredCount = status
    ? Object.values(status.channels || {}).filter((c) => c.configured).length
    : 0;

  return (
    <Card>
      <CardHeader
        icon={<ShieldCheck className="h-4 w-4" aria-hidden />}
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <span>后台独立任务可靠性与多渠道即时推送</span>
            {status ? (
              <>
                <Pill tone={status.interval_decoupled_from_cache ? "positive" : "caution"}>
                  巡检 {status.monitor_interval_seconds}s / 缓存 {status.data_cache_ttl_minutes}m 解耦
                </Pill>
                <Pill tone={configuredCount > 0 ? "accent" : "caution"}>
                  已配置 {configuredCount} 路通知通道
                </Pill>
              </>
            ) : null}
          </span>
        }
        description={
          <span className="text-micro text-muted">
            监控周期与行情缓存 TTL 完全分离，独立进程运行（无需保持浏览器开启）；实时记录确认至提交延迟（目标 ≤ 60 秒）与后台任务异常自告警。
          </span>
        }
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void load()}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              刷新心跳
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={testing}
              disabled={!status || configuredCount === 0}
              onClick={() => void handleTestNotify()}
              icon={<Send className="h-3.5 w-3.5" />}
            >
              统一通道测试推送
            </Button>
          </div>
        }
      />

      {loading ? <LoadingBlock label="正在读取后台任务心跳与通知通道状态…" rows={4} /> : null}
      {error ? (
        <ErrorBlock title="系统可靠性状态加载失败" message={error} onRetry={() => void load()} />
      ) : null}

      {!loading && status ? (
        <div className="space-y-4 border-t border-line px-4 py-3.5">
          {/* Top KPI Summary Strip */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
            <div className="glass-subcard p-3">
              <div className="flex items-center justify-between text-micro text-muted">
                <span className="inline-flex items-center gap-1">
                  <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
                  实时监控守护状态
                </span>
                <Pill tone={status.monitor_enabled ? "positive" : "neutral"}>
                  {status.monitor_enabled ? "已启用" : "已关闭"}
                </Pill>
              </div>
              <div className="num mt-1.5 text-body font-bold text-ink">
                轮询 {status.monitor_interval_seconds}s · 缓存 {status.data_cache_ttl_minutes}m
              </div>
              <div className="mt-1 text-nano text-muted">
                活跃信号：L1 {status.active_signal_counts.L1} · L2 {status.active_signal_counts.L2} · L3{" "}
                {status.active_signal_counts.L3}
              </div>
            </div>

            <div className="glass-subcard p-3">
              <div className="flex items-center justify-between text-micro text-muted">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5 text-accent" aria-hidden />
                  确认→通知延迟 SLA (≤60s)
                </span>
                <Pill
                  tone={
                    status.latency_sla.within_60s_pct == null
                      ? "neutral"
                      : status.latency_sla.within_60s_pct >= 95
                        ? "positive"
                        : "caution"
                  }
                >
                  {status.latency_sla.within_60s_pct != null
                    ? `达标 ${status.latency_sla.within_60s_pct.toFixed(1)}%`
                    : "待采集样本"}
                </Pill>
              </div>
              <div className="num mt-1.5 text-body font-bold text-ink">
                P50 {fmtMs(status.latency_sla.handoff_p50_ms)} / P95{" "}
                {fmtMs(status.latency_sla.handoff_p95_ms)}
              </div>
              <div className="num mt-1 text-nano text-muted">
                样本数 {status.latency_sla.sample_count} · 确认→送达 P50{" "}
                {fmtMs(status.latency_sla.sent_p50_ms)}
              </div>
            </div>

            <div className="glass-subcard p-3">
              <div className="flex items-center justify-between text-micro text-muted">
                <span className="inline-flex items-center gap-1">
                  <BellRing className="h-3.5 w-3.5 text-accent" aria-hidden />
                  多渠道即时推送就绪度
                </span>
                <Pill tone={configuredCount > 0 ? "positive" : "caution"}>
                  {configuredCount} / {Object.keys(status.channels || {}).length} 路
                </Pill>
              </div>
              <div className="mt-1.5 text-body font-bold text-ink">
                {configuredCount > 0 ? "服务端已接通即时通知" : "尚未配置即时通知通道"}
              </div>
              <div className="mt-1 text-nano text-muted">
                所有凭据仅存于服务端 .env，绝不暴露至前端。
              </div>
            </div>
          </div>

          {configuredCount === 0 ? (
            <Notice tone="warn">
              当前尚未配置任何即时通知通道。请在服务端 <code>backend/.env</code> 配置{" "}
              <code>RESEND_API_KEY</code>、<code>PUSHPLUS_TOKEN</code>、{" "}
              <code>TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID</code> 或 <code>BARK_DEVICE_KEY</code>。
            </Notice>
          ) : null}

          {/* Unified Channel Matrix */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-label font-semibold text-ink">即时通知通道矩阵</h3>
              <span className="text-nano text-muted">
                支持逐通道验证，未配置通道绝不伪装成功
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
              {Object.entries(status.channels || {}).map(([chKey, chInfo]) => {
                const meta = CHANNEL_META[chKey] || { label: chKey, envHint: "" };
                return (
                  <div
                    key={chKey}
                    className="flex items-center justify-between gap-2 rounded-subcard border border-line/70 bg-surface/65 px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-micro font-semibold text-ink">
                          {meta.label}
                        </span>
                        <Pill tone={chInfo.configured ? "positive" : "neutral"}>
                          {chInfo.configured ? "已配置" : "未配置"}
                        </Pill>
                      </div>
                      <div className="mt-0.5 truncate text-nano text-muted">
                        {chInfo.configured
                          ? chInfo.target_masked || chInfo.provider || "就绪"
                          : `需配置：${meta.envHint}`}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={testingChannel === chKey}
                      disabled={!chInfo.configured}
                      onClick={() => void handleTestNotify(chKey)}
                    >
                      测试
                    </Button>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Background Jobs Heartbeat Table */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-label font-semibold text-ink">后台独立任务心跳</h3>
              <span className="num text-nano text-muted">
                快照时间：{formatDateTime(status.as_of) || "—"}
              </span>
            </div>
            <TableWrap>
              <thead>
                <tr>
                  <Th>后台任务</Th>
                  <Th>最近状态</Th>
                  <Th>最近运行</Th>
                  <Th>最近成功</Th>
                  <Th align="right">耗时</Th>
                  <Th align="right">扫描 / 错误</Th>
                  <Th>异常说明</Th>
                </tr>
              </thead>
              <tbody>
                {status.jobs.map((job) => {
                  const meta = JOB_LABEL[job.job_name] || { name: job.job_name, desc: "" };
                  return (
                    <tr
                      key={job.job_name}
                      className="transition-colors duration-fast hover:bg-accent/[0.04]"
                    >
                      <Td>
                        <div className="text-micro font-semibold text-ink">{meta.name}</div>
                        {meta.desc ? <div className="text-nano text-muted">{meta.desc}</div> : null}
                      </Td>
                      <Td className="whitespace-nowrap">
                        <Pill tone={jobTone(job.latest_status)}>
                          {job.latest_status === "OK" ? (
                            <CheckCircle2 className="mr-0.5 inline h-3 w-3" aria-hidden />
                          ) : null}
                          {jobStatusText(job.latest_status)}
                        </Pill>
                      </Td>
                      <Td className="num whitespace-nowrap text-micro text-muted">
                        {formatDateTime(job.latest_run_at) || "—"}
                      </Td>
                      <Td className="num whitespace-nowrap text-micro text-inkSoft">
                        {formatDateTime(job.last_success_at) || "—"}
                      </Td>
                      <Td align="right" className="num whitespace-nowrap text-micro text-inkSoft">
                        {fmtMs(job.duration_ms)}
                      </Td>
                      <Td align="right" className="num whitespace-nowrap text-micro">
                        <span className="text-inkSoft">{job.scanned_count}</span>
                        <span className="mx-1 text-muted">/</span>
                        <span className={job.errors_count > 0 ? "text-negative font-semibold" : "text-muted"}>
                          {job.errors_count}
                        </span>
                      </Td>
                      <Td className="max-w-[14rem] text-nano text-muted">
                        <span className="line-clamp-2" title={job.error_detail || ""}>
                          {job.error_detail || "—"}
                        </span>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
