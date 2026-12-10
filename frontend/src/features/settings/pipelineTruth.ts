/**
 * 设置页「数据与任务」真实性纯函数：
 * 计划时间必须来自真实配置，最近运行必须来自任务记录；缺失就是「未提供 / 尚无记录」。
 */

export type ScheduleDetailsLike = {
  details?: unknown;
  [key: string]: unknown;
};

function detailsOf(item: ScheduleDetailsLike | null | undefined): Record<string, unknown> | null {
  return item?.details && typeof item.details === "object"
    ? (item.details as Record<string, unknown>)
    : null;
}

/** 后端 details.interval_seconds → 秒；缺失返回 null（不猜 30 分钟）。 */
export function readIntervalSeconds(item: ScheduleDetailsLike | null | undefined): number | null {
  const raw = detailsOf(item)?.interval_seconds;
  const value = typeof raw === "number" ? raw : Number(raw);
  return Number.isFinite(value) && value > 0 ? value : null;
}

export function intervalLabel(seconds: number | null): string {
  if (seconds === null) return "周期未提供";
  if (seconds % 3600 === 0) return `每 ${seconds / 3600} 小时`;
  if (seconds % 60 === 0) return `每 ${seconds / 60} 分钟`;
  return `每 ${seconds} 秒`;
}

/** 日报设置：只认后端返回的 send_time/timezone，缺一项就用默认并如实标注未知。 */
export function readDailySchedule(item: ScheduleDetailsLike | null | undefined): {
  sendTime: string | null;
  timezone: string | null;
} {
  const details = detailsOf(item);
  const sendTime =
    details && typeof details.send_time === "string" && details.send_time.trim()
      ? details.send_time.trim()
      : null;
  const timezone =
    details && typeof details.timezone === "string" && details.timezone.trim()
      ? details.timezone.trim()
      : null;
  return { sendTime, timezone };
}

/** 最近一次成功执行的任务记录时间；没有就返回 null，调用方显示「尚无成功执行记录」。 */
export function lastSuccessAt(item: ScheduleDetailsLike | null | undefined): string | null {
  const value = item?.last_success_at;
  return typeof value === "string" && value.trim() ? value : null;
}

/** 后台巡检是否在配置里启用；后端没给时不推断为「已启用」。 */
export function readScanEnabled(item: ScheduleDetailsLike | null | undefined): boolean | null {
  const value = detailsOf(item)?.monitor_enabled;
  return typeof value === "boolean" ? value : null;
}
