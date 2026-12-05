import { classifyHealthStatus } from "@/lib/healthPresentation";

export type RailServiceTone = "positive" | "caution" | "negative" | "neutral";

export type RailServiceRow = {
  key: string;
  label: string;
  statusText: string;
  tone: RailServiceTone;
  detail?: string;
};

export type RailBadge = {
  tone: RailServiceTone;
  text: string;
};

/**
 * The compact rail is a summary, so it must also honor the backend's overall
 * health field. A stale background heartbeat can make the overall snapshot
 * degraded even when the four visible service rows are healthy.
 */
export function deriveRailBadge(
  servicesState: "loading" | "ready" | "error",
  overallStatus: string | null | undefined,
  services: RailServiceRow[],
): RailBadge {
  if (servicesState === "loading") {
    return { tone: "neutral", text: "检测中" };
  }
  if (servicesState === "error") {
    return { tone: "neutral", text: "状态未知" };
  }
  if (services.some((item) => item.tone === "negative")) {
    return { tone: "negative", text: "服务异常" };
  }

  const overall = classifyHealthStatus(overallStatus);
  if (overall.kind === "offline" || overall.kind === "error") {
    return { tone: "negative", text: overall.kind === "offline" ? "服务离线" : "服务异常" };
  }
  if (overall.kind === "degraded") {
    return { tone: "caution", text: "部分降级" };
  }
  if (overall.kind === "stale") {
    return { tone: "caution", text: "快照过期" };
  }
  if (overall.kind !== "ok") {
    return {
      tone: "neutral",
      text: overall.kind === "unknown" ? "总状态未知" : `总状态${overall.labelZh}`,
    };
  }

  if (services.some((item) => item.tone === "caution")) {
    return { tone: "caution", text: "部分降级" };
  }
  if (services.length > 0 && services.every((item) => item.tone === "positive")) {
    return { tone: "positive", text: "全部正常" };
  }
  return { tone: "neutral", text: "部分状态未知" };
}
