import type { SystemHealth } from "@/lib/api";

export type UnifiedHealthState =
  | "checking"
  | "ok"
  | "degraded"
  | "stale"
  | "restricted"
  | "offline"
  | "unknown";

const CRITICAL_SUBSYSTEM_KEYS: (keyof NonNullable<SystemHealth["subsystems_v2"]>)[] = [
  "auth",
  "local_engine",
  "data_feeds",
  "database",
];

const ALL_SUBSYSTEM_KEYS: (keyof NonNullable<SystemHealth["subsystems_v2"]>)[] = [
  "auth",
  "local_engine",
  "data_feeds",
  "cloud_api",
  "background_scan",
  "daily_report_scheduler",
  "notification_channels",
  "broker_execution",
  "database",
];

function isExplicitHealthy(raw?: string | null): boolean {
  const status = String(raw || "").trim().toUpperCase();
  return status === "OK" || status === "HEALTHY";
}

export function deriveHealthStatus(
  health: SystemHealth | null,
  consecutiveFailures: number,
  restrictedError: boolean,
  lastOkMs: number | null,
  navigatorOffline: boolean,
): { state: UnifiedHealthState; label: string; impact: string } {
  if (navigatorOffline) {
    return {
      state: "offline",
      label: "离线快照模式",
      impact: "当前网络已断开，已切换为本地缓存快照只读/研究视图，实时行情更新与云端同步暂不可用。",
    };
  }
  if (restrictedError) {
    return {
      state: "restricted",
      label: "公开只读 · 诊断受限",
      impact:
        "本次系统诊断因权限受限未完成；公开研究入口可能仍可用，但不能据此认为后端、行情或数据库全部正常。",
    };
  }
  if (!health) {
    if (consecutiveFailures > 0) {
      return {
        state: "offline",
        label: "后端服务不可达",
        impact: "实时行情、研报与回测请求暂时无法连接量化引擎，请点击排查或稍后重试。",
      };
    }
    return {
      state: "checking",
      label: "正在检测服务状态…",
      impact: "正在核对数据库、行情源与后台任务连接。",
    };
  }

  if (consecutiveFailures >= 2) {
    return {
      state: "offline",
      label: "后端连接中断",
      impact: "连续多次探针失败，当前保留上次快照，实时操作暂不可用。",
    };
  }

  if (consecutiveFailures === 1 || (lastOkMs !== null && Date.now() - lastOkMs > 180_000)) {
    return {
      state: "stale",
      label: "状态快照待刷新",
      impact: "最近一次探针超时或快照已超过 3 分钟，已保留上次有效健康记录以防误报抖动。",
    };
  }

  const overallStatus = String(health.status || "").trim().toUpperCase();
  if (!overallStatus) {
    return {
      state: "unknown",
      label: "服务状态未知",
      impact: "后端未返回总体健康状态，不能据此判断系统正常。请重新检测或查看各子系统明细。",
    };
  }
  if (overallStatus === "STALE") {
    return {
      state: "stale",
      label: "健康快照已过期",
      impact: "后端明确标记健康快照过期，当前数据可能不是最新状态。",
    };
  }
  if (overallStatus === "OFFLINE" || overallStatus === "DOWN") {
    return {
      state: "offline",
      label: "后端报告离线",
      impact: "后端明确报告服务离线；实时行情、私有数据与写操作均不可依赖。",
    };
  }

  if (typeof health.database_connected !== "boolean") {
    return {
      state: "unknown",
      label: "数据库状态未返回",
      impact: "后端没有明确返回数据库连接结果，因此不能把系统判定为正常。",
    };
  }
  if (!health.database_connected) {
    const envName = String(health.environment || "").trim().toLowerCase();
    const dbSubStatus = String(health.subsystems_v2?.database?.status || "")
      .trim()
      .toUpperCase();
    if (envName === "cloud_public_showcase" && dbSubStatus === "NOT_CONNECTED") {
      const staleNotice = (health as unknown as { stale_notice_zh?: string }).stale_notice_zh;
      return {
        state: "restricted",
        label: "公开快照模式",
        impact:
          staleNotice ||
          "当前为公开只读快照模式，不直连私有数据库；可正常体验行情选股、走势分析与策略回测。",
      };
    }
    return {
      state: "degraded",
      label: "数据库连接异常",
      impact: health.database_error
        ? `数据库连接失败：${health.database_error}`
        : "数据库未连接，历史缓存、私有记录和持久化操作受影响。",
    };
  }
  if (!isExplicitHealthy(overallStatus)) {
    const normalized = overallStatus.replace(/[\s-]+/g, "_");
    if (["DEGRADED", "PARTIAL", "ERROR", "FAILED", "UNHEALTHY", "COOLDOWN"].includes(normalized)) {
      return {
        state: "degraded",
        label: "系统明确报告降级",
        impact: "后端总体状态不是 HEALTHY/OK，部分能力可能不可用；请查看子系统明细。",
      };
    }
    return {
      state: "unknown",
      label: `状态无法识别（${overallStatus.slice(0, 32)}）`,
      impact: "后端返回了未识别的总体状态，界面不会把它当作正常。",
    };
  }

  const subV2 = health.subsystems_v2;
  const mktStatus = String(
    subV2?.data_feeds?.status || health.subsystems?.market_data?.status || "",
  ).toUpperCase();
  const schedStatus = String(
    subV2?.background_scan?.status || health.subsystems?.scheduler_worker?.status || "",
  ).toUpperCase();
  if (!subV2 || typeof subV2 !== "object") {
    return {
      state: "unknown",
      label: "子系统状态缺失",
      impact: "后端未返回子系统状态明细，无法确认行情、权限、引擎与数据库是否全部正常。",
    };
  }
  const missingCritical = CRITICAL_SUBSYSTEM_KEYS.filter((key) => !subV2[key]);
  if (missingCritical.length > 0) {
    return {
      state: "unknown",
      label: `关键状态缺失（${missingCritical.length} 项）`,
      impact: "至少一个关键子系统没有返回状态，不能判定系统正常。",
    };
  }

  const unhealthyCritical = CRITICAL_SUBSYSTEM_KEYS.filter(
    (key) => !isExplicitHealthy(subV2[key]?.status),
  );
  if (unhealthyCritical.length > 0) {
    return {
      state: "degraded",
      label: `关键子系统未确认（${unhealthyCritical.length} 项）`,
      impact:
        mktStatus === "DEGRADED"
          ? "行情源处于降级或备用路径，实时性与完整性需要谨慎判断。"
          : "权限、引擎、行情或数据库至少一项不是明确的 OK/HEALTHY，界面不显示为正常。",
    };
  }

  const missingRows = ALL_SUBSYSTEM_KEYS.filter((key) => !subV2[key]);
  const nonHealthyRows = ALL_SUBSYSTEM_KEYS.filter((key) => {
    const status = String(subV2[key]?.status || "").trim().toUpperCase();
    return status !== "" && !isExplicitHealthy(status);
  });
  const unknownRows = ALL_SUBSYSTEM_KEYS.filter((key) => {
    const status = String(subV2[key]?.status || "").trim().toUpperCase();
    return !status || status === "UNKNOWN";
  });
  if (missingRows.length > 0 || unknownRows.length > 0) {
    return {
      state: "unknown",
      label: `部分状态未知（${new Set([...missingRows, ...unknownRows]).size} 项）`,
      impact: "部分子系统没有明确状态，界面只确认核心服务，不会把整页显示为全部正常。",
    };
  }
  if (nonHealthyRows.length > 0) {
    const names = nonHealthyRows
      .map((key) => subV2[key]?.label_zh || subV2[key]?.status || "未知")
      .slice(0, 3)
      .join("、");
    return {
      state: "degraded",
      label: "核心服务正常，部分功能受限",
      impact: `${names}${nonHealthyRows.length > 3 ? " 等" : ""}不是明确的健康状态；相关功能可能未启用、待命或降级。`,
    };
  }
  if (schedStatus && !isExplicitHealthy(schedStatus)) {
    return {
      state: "degraded",
      label: "后台调度未确认",
      impact: "后台扫描或调度心跳不是明确的健康状态，定时任务可能延迟。",
    };
  }

  return {
    state: "ok",
    label: "核心服务均已明确确认",
    impact: "后端总体状态为 HEALTHY/OK，数据库已连接，关键与可选子系统均返回明确健康状态。",
  };
}
