"use client";

import { CalendarClock, Clock, Database, Radar, Sun } from "lucide-react";
import { Badge, Card, CardHeader, Pill, formatDateTime, type PillTone } from "@/components/ui";
import { InfoTip } from "@/components/motion";
import { classifyHealthStatus } from "@/lib/healthPresentation";
import type { EngineAutopilotStatusResponse, fetchHealth } from "@/lib/api";
import {
  intervalLabel,
  lastSuccessAt,
  readDailySchedule,
  readIntervalSeconds,
  readScanEnabled,
} from "./pipelineTruth";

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

function timezoneLabel(timezone: string | null): string {
  if (timezone === "Asia/Shanghai") return "北京时间";
  if (timezone === "America/New_York") return "美东时间";
  if (timezone === "UTC") return "UTC";
  return timezone || "时区未提供";
}

function resolvePipelineStatus(rawStatus?: string | null): { label: string; tone: PillTone } {
  if (!rawStatus) {
    return { label: "状态未提供", tone: "neutral" };
  }
  const p = classifyHealthStatus(rawStatus);
  const tone: PillTone = p.tone === "accent" ? "neutral" : p.tone;
  if (p.kind === "disabled") {
    return { label: "按需/待开启", tone: "neutral" };
  }
  return { label: p.labelZh, tone };
}

/** 只显示任务记录里的真实成功时间；没有记录就不写「最近运行」。 */
function lastRunTextOf(
  subsystem: { error?: unknown; [key: string]: unknown } | null | undefined,
  fallback = "尚无成功执行记录",
): string {
  const error = subsystem?.error;
  if (typeof error === "string" && error.trim()) {
    return `最近失败：${error.trim()}`;
  }
  const at = lastSuccessAt(subsystem);
  return at ? `最近成功 ${formatDateTime(at)}` : fallback;
}

export function CloudCronPipelinesCard({
  health,
  autopilot,
}: {
  health: HealthSnapshot | null;
  autopilot: EngineAutopilotStatusResponse | null;
}) {
  const sub = health?.subsystems_v2;
  const dailyMeta = resolvePipelineStatus(sub?.daily_report_scheduler?.status);
  const scanMeta = resolvePipelineStatus(sub?.background_scan?.status);
  const feedsMeta = resolvePipelineStatus(sub?.data_feeds?.status);
  const dailySchedule = readDailySchedule(sub?.daily_report_scheduler);
  const scanInterval = readIntervalSeconds(sub?.background_scan);
  const scanEnabled = readScanEnabled(sub?.background_scan);
  const watermarkText = autopilot?.latest_watermark_date
    ? `影子盘账本已对齐至 ${autopilot.latest_watermark_date}`
    : null;

  const pipelines: PipelineRow[] = [
    {
      id: "daily-brief",
      name: dailySchedule.sendTime ? `${dailySchedule.sendTime} 每日早报流水线` : "每日早报流水线",
      schedule: dailySchedule.sendTime
        ? `每日 ${dailySchedule.sendTime}（${timezoneLabel(dailySchedule.timezone)}，来自日报设置）`
        : "计划时间未配置（来自日报设置）",
      scope: "汇总跨市场模拟组合、多策略共识焦点与弱势风控提示，自动生成站内早报并按设置外发邮件。",
      statusLabel: dailyMeta.label,
      statusTone: dailyMeta.tone,
      lastRunText: lastRunTextOf(sub?.daily_report_scheduler),
      icon: <Sun className="h-4 w-4 text-accent" aria-hidden />,
    },
    {
      id: "intraday-scan",
      name: "盘中策略巡检流水线",
      schedule:
        scanEnabled === false
          ? "后台巡检未启用"
          : `交易时段${intervalLabel(scanInterval)}（来自后台巡检配置）`,
      scope: "巡检美股/港股/A 股/加密盘中异动、价格与均线预警规则以及回撤守护红线。",
      statusLabel: scanMeta.label,
      statusTone: scanMeta.tone,
      lastRunText: lastRunTextOf(sub?.background_scan),
      icon: <Radar className="h-4 w-4 text-accent" aria-hidden />,
    },
    {
      id: "eod-snapshot",
      name: "收盘快照与对账流水线",
      schedule: "计划时间未提供：以云端调度配置为准",
      scope: "同步闭合日线行情、执行次日开盘模拟成交对账、更新公开脱敏快照与净值曲线。",
      statusLabel: feedsMeta.label,
      statusTone: feedsMeta.tone,
      lastRunText: watermarkText || lastRunTextOf(sub?.data_feeds),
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
        description="计划时间取自后端实际调度配置，最近运行取自任务记录；没有记录就显示没有，不用健康检查时间代替。"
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
