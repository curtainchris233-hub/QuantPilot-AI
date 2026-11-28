/**
 * Pure helpers for HTTP 409 SYNC_VERSION_CONFLICT side-by-side Local vs Cloud draft
 * diffing and replay-mode live-order safety locks (F15, F17).
 */

export type SyncConflictState = {
  code: "SYNC_VERSION_CONFLICT";
  object_type: string;
  object_id: string;
  local_draft: Record<string, unknown>;
  cloud_draft: Record<string, unknown> | null;
  cloud_version: number;
  base_version: number;
};

export type SyncDiffRow = {
  field: string;
  localValue: unknown;
  cloudValue: unknown;
  status: "same" | "changed" | "local_only" | "cloud_only";
};

export function computeDraftFieldDiff(
  localDraft: Record<string, unknown> | null | undefined,
  cloudDraft: Record<string, unknown> | null | undefined,
): SyncDiffRow[] {
  const localObj = localDraft && typeof localDraft === "object" ? localDraft : {};
  const cloudObj = cloudDraft && typeof cloudDraft === "object" ? cloudDraft : {};
  const keys = Array.from(new Set([...Object.keys(localObj), ...Object.keys(cloudObj)])).sort();

  return keys.map((field) => {
    const hasLocal = Object.prototype.hasOwnProperty.call(localObj, field);
    const hasCloud = Object.prototype.hasOwnProperty.call(cloudObj, field);
    const localValue = hasLocal ? localObj[field] : undefined;
    const cloudValue = hasCloud ? cloudObj[field] : undefined;

    if (hasLocal && !hasCloud) {
      return { field, localValue, cloudValue, status: "local_only" };
    }
    if (!hasLocal && hasCloud) {
      return { field, localValue, cloudValue, status: "cloud_only" };
    }
    const same = JSON.stringify(localValue) === JSON.stringify(cloudValue);
    return {
      field,
      localValue,
      cloudValue,
      status: same ? "same" : "changed",
    };
  });
}

export function buildResolvedDraftPayload(
  conflict: SyncConflictState,
  strategy: "keep_local" | "accept_cloud" | "merge_local_over_cloud",
): { base_version: number; payload: Record<string, unknown> } {
  const cloudObj = conflict.cloud_draft || {};
  const localObj = conflict.local_draft || {};
  if (strategy === "accept_cloud") {
    return {
      base_version: conflict.cloud_version,
      payload: { ...cloudObj },
    };
  }
  if (strategy === "merge_local_over_cloud") {
    return {
      base_version: conflict.cloud_version,
      payload: { ...cloudObj, ...localObj },
    };
  }
  return {
    base_version: conflict.cloud_version,
    payload: { ...localObj },
  };
}

export function extractSyncConflictFromError(err: {
  status?: number;
  code?: string;
  details?: unknown;
}): SyncConflictState | null {
  if (!err) return null;
  const det =
    err.details && typeof err.details === "object"
      ? (err.details as Record<string, unknown>)
      : null;
  const isConflict =
    err.status === 409 ||
    err.code === "SYNC_VERSION_CONFLICT" ||
    det?.code === "SYNC_VERSION_CONFLICT";
  if (!isConflict || !det) return null;

  return {
    code: "SYNC_VERSION_CONFLICT",
    object_type: String(det.object_type || "research_draft"),
    object_id: String(det.object_id || "unknown"),
    local_draft:
      det.local_draft && typeof det.local_draft === "object"
        ? (det.local_draft as Record<string, unknown>)
        : {},
    cloud_draft:
      det.cloud_draft && typeof det.cloud_draft === "object"
        ? (det.cloud_draft as Record<string, unknown>)
        : null,
    cloud_version: Number(det.cloud_version ?? 1),
    base_version: Number(det.base_version ?? 0),
  };
}

/**
 * Pure Replay Order Lock evaluator: guarantees order intents are hard-blocked
 * whenever historical replay mode is active OR runtime disables live execution.
 */
export function evaluateReplayOrderLock(opts: {
  isReplayActive: boolean;
  cutoffIndex: number | null;
  canExecuteLive?: boolean;
  runtimeMode?: string | null;
  accountEnvironment?: string | null;
}): { locked: boolean; reason: string | null } {
  if (opts.isReplayActive || opts.cutoffIndex !== null) {
    return {
      locked: true,
      reason: "历史回放模式已锁定所有下单操作，请先退出回放返回最新实时 K 线。",
    };
  }
  if (
    opts.accountEnvironment === "LIVE" &&
    (opts.canExecuteLive === false || opts.runtimeMode === "local_research")
  ) {
    return {
      locked: true,
      reason: "本地研究模式（local_research）严禁执行实盘委托，请切换云端授权环境。",
    };
  }
  return { locked: false, reason: null };
}
