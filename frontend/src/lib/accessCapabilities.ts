/**
 * Shared access-capability semantics for the BFF session endpoint and the UI.
 *
 * A role answers "who is this viewer". It is not proof that a live broker
 * channel exists, is unlocked, or may receive real orders. Live permission is
 * therefore accepted only when the backend explicitly reports every required
 * capability as true.
 */

export type AccessRole = "admin" | "local_owner" | "public";
export type AccessTier =
  | "CHECKING"
  | "LOCAL_RESEARCH"
  | "LOCAL_DEV"
  | "ADMIN"
  | "PUBLIC_READ_ONLY";

export type AccessCapabilityRecord = Record<string, unknown>;

export type NormalizedAccessCapabilities = {
  canManageCloud: boolean;
  canManagePaperAccount: boolean;
  liveChannelEnabled: boolean;
  canExecuteLive: boolean;
  canSubmitLiveOrder: boolean;
  requiresSecondConfirmation: boolean;
  liveRestrictionReason: string;
};

export type AccessCapabilityOptions = {
  role?: string | null;
  authenticated?: boolean;
  runtimeMode?: string | null;
};

export const LIVE_RESTRICTION_LABELS_ZH: Record<string, string> = {
  CLOUD_PUBLIC_READONLY: "公开只读模式，实盘通道固定关闭",
  NOT_AUTHENTICATED: "未登录，不具备实盘能力",
  LIVE_CHANNEL_NOT_CONFIGURED: "未配置实盘通道",
  LOCAL_RESEARCH_LIVE_ISOLATED: "本地研究模式与实盘通道隔离",
  BROKER_LIVE_ACCOUNT_NOT_CONFIGURED: "未配置实盘券商账户",
  BROKER_LIVE_ACCOUNT_READ_ONLY: "实盘券商账户仅允许只读",
  KILL_SWITCH_ACTIVE: "全局急停锁定中",
  LIVE_EXECUTION_NOT_UNLOCKED: "实盘执行尚未解锁",
  LIVE_STATE_UNVERIFIED: "实盘状态无法核验",
  LIVE_CAPABILITY_UNVERIFIED: "后端未明确返回实盘能力，按关闭处理",
  CAPABILITIES_MISSING: "后端未返回权限能力字段，按关闭处理",
  BACKEND_CAPABILITIES_UNVERIFIED: "后端权限能力探针失败，按关闭处理",
};

function asRecord(raw: unknown): AccessCapabilityRecord {
  return raw && typeof raw === "object" && !Array.isArray(raw)
    ? (raw as AccessCapabilityRecord)
    : {};
}

function bool(raw: AccessCapabilityRecord, key: string): boolean | undefined {
  return typeof raw[key] === "boolean" ? (raw[key] as boolean) : undefined;
}

function stringValue(raw: AccessCapabilityRecord, key: string): string | undefined {
  const value = raw[key];
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

/** Accept a bare capability object or `{ capabilities: {...} }`. */
export function unwrapCapabilityRecord(raw: unknown): AccessCapabilityRecord {
  const direct = asRecord(raw);
  const nested = asRecord(direct.capabilities);
  return Object.keys(nested).length > 0 ? nested : direct;
}

export function liveRestrictionLabelZh(reason?: string | null): string {
  if (!reason) return LIVE_RESTRICTION_LABELS_ZH.LIVE_CAPABILITY_UNVERIFIED;
  return LIVE_RESTRICTION_LABELS_ZH[reason] || reason;
}

/**
 * Resolve one conservative snapshot. `can_manage_paper_account` may fall back
 * to an authenticated viewer because it is a management permission, not a live
 * trading permission. Nothing here can turn an admin role into live access.
 */
export function resolveAccessCapabilities(
  raw: unknown,
  options: AccessCapabilityOptions = {},
): NormalizedAccessCapabilities {
  const capabilities = unwrapCapabilityRecord(raw);
  const canManageCloud = bool(capabilities, "can_manage_cloud") === true;
  const canManagePaperAccount = bool(capabilities, "can_manage_paper_account") === true;

  const liveChannelEnabled = bool(capabilities, "live_channel_enabled") === true;
  const canSubmitLiveOrder = bool(capabilities, "can_submit_live_order") === true;
  const executeReported = bool(capabilities, "can_execute_live") === true;
  const canExecuteLive = liveChannelEnabled && canSubmitLiveOrder && executeReported;

  const requiresSecondConfirmation =
    bool(capabilities, "requires_second_confirmation") !== false;
  const reason = stringValue(capabilities, "live_restriction_reason");

  return {
    canManageCloud,
    canManagePaperAccount,
    liveChannelEnabled,
    canExecuteLive,
    canSubmitLiveOrder,
    requiresSecondConfirmation,
    liveRestrictionReason:
      reason || (canExecuteLive ? "" : "LIVE_CAPABILITY_UNVERIFIED"),
  };
}

/** Explicitly closed snapshot used when the session/probe is unavailable. */
export function closedAccessCapabilities(reason = "LIVE_CAPABILITY_UNVERIFIED"): NormalizedAccessCapabilities {
  return {
    canManageCloud: false,
    canManagePaperAccount: false,
    liveChannelEnabled: false,
    canExecuteLive: false,
    canSubmitLiveOrder: false,
    requiresSecondConfirmation: true,
    liveRestrictionReason: reason,
  };
}
