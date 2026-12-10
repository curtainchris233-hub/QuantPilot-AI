"use client";

import { CalendarClock, Clock, Database, Radar, Sun } from "lucide-react";
import { Badge, Card, CardHeader, Pill, formatDateTime, type PillTone } from "@/components/ui";
import { InfoTip } from "@/components/motion";
import { classifyHealthStatus } from "@/lib/healthPresentation";
import type { EngineAutopilotStatusResponse, fetchHealth } from "@/lib/api";

type HealthSnapshot = Awaited<ReturnType<typeof fetchHealth>>;

type PipelineRow = {
  id: string;
  name: string;
  schedule: string;
  scope: string;
  statusLabel: string;
  statusTone: PillTone;
  lastRunText: string;
  icon: React.ReactNode;
};

function readDailySchedule(
  item?: { details?: unknown; [key: string]: unknown } | null,
): { sendTime: string; timezone: string } {
  const details =
    item?.details && typeof item.details === "object"
      ? (item.details as Record<string, unknown>)
      : null;
  const sendTime =
    details && typeof details.send_time === "string" && details.send_time.trim()
      ? details.send_time.trim()
      : "08:00";
  const timezone =
    details && typeof details.timezone === "string" && details.timezone.trim()
      ? details.timezone.trim()
      : "Asia/Shanghai";
  return { sendTime, timezone };
}

function timezoneLabel(timezone: string): string {
  if (timezone === "Asia/Shanghai") return "北京时间";
  if (timezone === "America/New_York") return "美东时间";
  if (timezone === "UTC") return "UTC";
  return timezone;
}

function resolvePipelineStatus(
  rawStatus?: string | null,
  fallbackText = "云端托管就绪",
): { label: string; tone: PillTone } {
  if (!rawStatus) {
    return { label: fallbackText, tone: "neutral" };
  }
  const p = classifyHealthStatus(rawStatus);
  const tone: PillTone = p.tone === "accent" ? "neutral" : p.tone;
  if (p.kind === "disabled") {
    return { label: "按需/待开启", tone: "neutral" };
  }
  return { label: p.labelZh, tone };
}

export function CloudCronPipelinesCard({
  health,
  autopilot,
}: {
  health: HealthSnapshot | null;
  autopilot: EngineAutopilotStatusResponse | null;
}) {
  const sub = health?.subsystems_v2;
  const dailyMeta = resolvePipelineStatus(sub?.daily_report_scheduler?.status, "每日定时调度");
  const scanMeta = resolvePipelineStatus(sub?.background_scan?.status, "盘中自动巡检");
  const feedsMeta = resolvePipelineStatus(sub?.data_feeds?.status, "收盘快照同步");
  const dailySchedule = readDailySchedule(sub?.daily_report_scheduler);

  const evalTime = autopilot?.last_evaluated_at
    ? formatDateTime(autopilot.last_evaluated_at)
    : health?.checked_at
      ? formatDateTime(health.checked_at)
      : null;

  const watermarkText = autopilot?.latest_watermark_date
    ? `账本已对齐至 ${autopilot.latest_watermark_date}`
    : null;

  const pipelines: PipelineRow[] = [
    {
      id: "daily-brief",
      name: `${dailySchedule.sendTime} 每日早报流水线`,
      schedule: `每日 ${dailySchedule.sendTime}（${timezoneLabel(dailySchedule.timezone)}）`,
      scope: "汇总跨市场模拟组合、多策略共识焦点与弱势风控提示，自动生成站内早报并按设置外发邮件。",
      statusLabel: dailyMeta.label,
      statusTone: dailyMeta.tone,
      lastRunText:
        sub?.daily_report_scheduler?.detail ||
        (evalTime ? `最近状态同步 ${evalTime}` : "等待下一调度窗口"),
      icon: <Sun className="h-4 w-4 text-accent" aria-hidden />,
    },
    {
      id: "intraday-scan",
      name: "盘中策略巡检流水线",
      schedule: "交易时段每 30 分钟",
      scope: "巡检美股/港股/A 股/加密盘中异动、价格与均线预警规则以及回撤守护红线。",
      statusLabel: scanMeta.label,
      statusTone: scanMeta.tone,
      lastRunText:
        sub?.background_scan?.detail ||
        (evalTime ? `最近巡检 ${evalTime}` : "交易时段自动运行"),
      icon: <Radar className="h-4 w-4 text-accent" aria-hidden />,
    },
    {
      id: "eod-snapshot",
      name: "收盘快照与对账流水线",
      schedule: "各市场收盘后自动触发",
      scope: "同步闭合日线行情、执行次日开盘模拟成交对账、更新公开脱敏快照与净值曲线。",
      statusLabel: feedsMeta.label,
      statusTone: feedsMeta.tone,
      lastRunText: watermarkText || (evalTime ? `最近快照 ${evalTime}` : "随收盘行情更新"),
      icon: <Database className="h-4 w-4 text-accent" aria-hidden />,
    },
  ];

  return (
    <Card data-testid="cloud-cron-pipelines-card">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <CalendarClock className="h-4 w-4 text-accent" aria-hidden />
            <span>全云端定时任务流水线</span>
            <Badge tone="accent">3 条自动流水线</Badge>
            <InfoTip text="所有后台巡检、早报汇总与收盘对账均在云端按计划自动执行，无需本机电脑常驻开机；触发后如配置了邮件密钥将按推送策略自动通知。" />
          </span>
        }
        description="集中查看每日早报、盘中巡检与收盘快照对账的计划与最近运行状态。"
      />

      <div className="grid grid-cols-1 gap-3 border-t border-line p-4 lg:grid-cols-3">
        {pipelines.map((job) => (
          <div
            key={job.id}
            className="flex flex-col justify-between gap-2.5 rounded-subcard border border-line bg-panelSolid p-3.5"
          >
            <div className="space-y-1.5">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control bg-accentSoft/70">
                    {job.icon}
                  </span>
                  <div className="min-w-0">
                    <div className="text-label font-semibold text-ink">{job.name}</div>
                    <div className="flex items-center gap-1 text-nano text-muted">
                      <Clock className="h-3 w-3 shrink-0" aria-hidden />
                      <span>{job.schedule}</span>
                    </div>
                  </div>
                </div>
                <Pill tone={job.statusTone}>{job.statusLabel}</Pill>
              </div>
              <p className="text-micro leading-relaxed text-inkSoft">{job.scope}</p>
            </div>

            <div className="num border-t border-line/60 pt-2 text-nano text-muted">
              {job.lastRunText}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
