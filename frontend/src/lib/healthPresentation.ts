/**
 * One presentation vocabulary for health, permission and readiness enums.
 *
 * Only OK / HEALTHY are confirmed operational. READY, ACTIVE and role/access
 * enums are descriptive states, never evidence that a subsystem is healthy.
 */

export type HealthPresentationTone = "positive" | "caution" | "negative" | "neutral" | "accent";

export type HealthPresentation = {
  kind:
    | "ok"
    | "ready"
    | "active"
    | "degraded"
    | "stale"
    | "waiting"
    | "not_configured"
    | "disabled"
    | "offline"
    | "error"
    | "restricted"
    | "role"
    | "unknown";
  labelZh: string;
  tone: HealthPresentationTone;
};

const ROLE_LABELS: Record<string, string> = {
  ADMIN: "管理员",
  LOCAL_OWNER: "本地研究所有者",
  PUBLIC_READ_ONLY: "公开只读",
  LOCAL_RESEARCH: "本地研究",
  LOCAL_DEV: "本地开发",
};

export function classifyHealthStatus(raw?: string | null): HealthPresentation {
  const status = (raw || "").trim().toUpperCase();
  if (!status) return { kind: "unknown", labelZh: "未知", tone: "neutral" };

  if (["OK", "HEALTHY", "CONNECTED", "REACHABLE"].includes(status)) {
    return { kind: "ok", labelZh: "正常", tone: "positive" };
  }
  if (["READY"].includes(status)) {
    return { kind: "ready", labelZh: "就绪", tone: "neutral" };
  }
  if (["ACTIVE", "RUNNING", "ONLINE"].includes(status)) {
    return { kind: "active", labelZh: "运行中", tone: "neutral" };
  }
  if (["DEGRADED", "WARN", "WARNING", "COOLDOWN", "PARTIAL", "PARTIAL_STALE"].includes(status)) {
    return { kind: "degraded", labelZh: "降级", tone: "caution" };
  }
  if (["STALE", "DELAYED", "EOD"].includes(status)) {
    return { kind: "stale", labelZh: "数据过期", tone: "caution" };
  }
  if (["STANDBY", "IDLE", "PENDING", "SCHEDULED"].includes(status)) {
    return {
      kind: "waiting",
      labelZh: status === "IDLE" ? "待调度" : "待命",
      tone: "neutral",
    };
  }
  if (["UNCONFIGURED", "NOT_CONFIGURED", "OPTIONAL_UNCONFIGURED"].includes(status)) {
    return { kind: "not_configured", labelZh: "未配置", tone: "neutral" };
  }
  if (["SNAPSHOT_ONLY", "PUBLIC_SNAPSHOT", "NOT_CONNECTED"].includes(status)) {
    return { kind: "ready", labelZh: "快照只读", tone: "neutral" };
  }
  if (["LOCKED"].includes(status)) {
    return { kind: "disabled", labelZh: "安全锁定", tone: "neutral" };
  }
  if (["DISABLED", "DISABLED_LOCAL", "SKIPPED", "PAUSED"].includes(status)) {
    return { kind: "disabled", labelZh: "未启用", tone: "neutral" };
  }
  if (["OFFLINE", "DOWN"].includes(status)) {
    return { kind: "offline", labelZh: "离线", tone: "negative" };
  }
  if (["ERROR", "FAILED", "UNAVAILABLE", "UNREACHABLE", "TIMEOUT"].includes(status)) {
    return { kind: "error", labelZh: "异常", tone: "negative" };
  }
  if (["RESTRICTED", "FORBIDDEN", "UNAUTHORIZED"].includes(status)) {
    return { kind: "restricted", labelZh: "权限受限", tone: "caution" };
  }
  if (ROLE_LABELS[status]) {
    return { kind: "role", labelZh: ROLE_LABELS[status], tone: "neutral" };
  }
  if (status === "UNKNOWN") {
    return { kind: "unknown", labelZh: "未知", tone: "neutral" };
  }
  return { kind: "unknown", labelZh: "未知", tone: "neutral" };
}

export function isConfirmedHealthyStatus(raw?: string | null): boolean {
  const status = (raw || "").trim().toUpperCase();
  return status === "OK" || status === "HEALTHY";
}

export function normalizeProbeStatus(raw?: unknown): string {
  return typeof raw === "string" ? raw.trim().toUpperCase() : "";
}

export function isHealthyProbeStatus(raw?: unknown): boolean {
  const status = normalizeProbeStatus(raw);
  return status === "REACHABLE" || status === "OK";
}

export function subsystemStatusText(row: { status?: string | null; desc?: string | null }): string {
  const presentation = classifyHealthStatus(row.status);
  if (presentation.kind === "ok") return presentation.labelZh;
  if (presentation.kind === "unknown") return "未知";
  return presentation.labelZh;
}
