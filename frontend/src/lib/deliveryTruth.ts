export type DeliveryTruthKind =
  | "DELIVERED"
  | "PROVIDER_ACCEPTED"
  | "PENDING"
  | "FAILED"
  | "NOT_CONFIGURED"
  | "GENERATED_ONLY"
  | "DEDUPED"
  | "SKIPPED"
  | "UNVERIFIED";

export type DeliveryTruthTone = "positive" | "negative" | "caution" | "accent" | "neutral";

export type DeliveryTruth = {
  kind: DeliveryTruthKind;
  label: string;
  detail: string;
  tone: DeliveryTruthTone;
  configured: boolean;
  delivered: boolean;
  accepted: boolean;
  failed: boolean;
  status: string;
  providerMessageId: string | null;
};

type DeliveryTruthInput = {
  statuses?: readonly (string | null | undefined)[];
  providerMessageId?: string | null;
  errorDetail?: string | null;
  deduped?: boolean | null;
};

const FAILURE_STATUSES = new Set([
  "FAILED",
  "BOUNCED",
  "REJECTED",
  "TIMEOUT",
  "UNDELIVERABLE",
  "SUPPRESSED",
  "COMPLAINED",
  "ERROR",
  "CANCELLED",
  "CANCELED",
]);

const PROVIDER_ACCEPTED_STATUSES = new Set([
  "ACCEPTED",
  "PROVIDER_ACCEPTED",
]);

const PENDING_STATUSES = new Set(["PENDING", "QUEUED", "WAIT_SEND", "IN_FLIGHT"]);
const UNVERIFIED_STATUSES = new Set([
  "LEGACY_SENT",
  "SENT",
  "LEGACY_SENT_UNVERIFIED",
  "UNVERIFIED",
  "UNKNOWN",
]);

function normalizeStatus(value: string | null | undefined): string {
  return String(value || "").trim().toUpperCase();
}

function result(
  kind: DeliveryTruthKind,
  label: string,
  detail: string,
  tone: DeliveryTruthTone,
  configured: boolean,
  status: string,
  providerMessageId: string | null,
): DeliveryTruth {
  return {
    kind,
    label,
    detail,
    tone,
    configured,
    delivered: kind === "DELIVERED",
    accepted: kind === "PROVIDER_ACCEPTED" || kind === "DELIVERED",
    failed: kind === "FAILED",
    status,
    providerMessageId,
  };
}

/**
 * Resolve delivery copy without promoting provider acceptance to delivery.
 *
 * Failure is checked across every supplied status before any receipt id is
 * considered, so a persisted provider message id can never hide a later
 * FAILED/BOUNCED/TIMEOUT update. Only an explicit DELIVERED status confirms
 * inbox delivery. A missing status remains UNVERIFIED rather than being
 * inferred from a boolean `ok` flag.
 */
export function resolveDeliveryTruth({
  statuses = [],
  providerMessageId,
  errorDetail,
  deduped,
}: DeliveryTruthInput): DeliveryTruth {
  const normalized = statuses.map(normalizeStatus).filter(Boolean);
  const primaryStatus = normalized.find((item) => item !== "IN_FLIGHT") ?? normalized[0] ?? "";
  const messageId = String(providerMessageId || "").trim() || null;
  const error = String(errorDetail || "").trim();

  if (normalized.some((item) => FAILURE_STATUSES.has(item))) {
    const status = normalized.find((item) => FAILURE_STATUSES.has(item)) ?? primaryStatus;
    const detail =
      error ||
      (status === "BOUNCED"
        ? "收件方退信或被拒绝接收。"
        : status === "TIMEOUT"
          ? "服务商连接超时，未取得最终送达回执。"
          : "服务商返回失败，未取得最终送达回执。");
    return result("FAILED", "发送失败", detail, "negative", true, status, messageId);
  }

  if (normalized.includes("DELIVERED")) {
    return result(
      "DELIVERED",
      "已送达",
      "服务商已返回明确送达回执。",
      "positive",
      true,
      "DELIVERED",
      messageId,
    );
  }

  if (deduped === true || normalized.includes("DEDUPED")) {
    return result(
      "DEDUPED",
      "已去重",
      "本次请求命中了幂等去重记录，没有重复外发。",
      "neutral",
      true,
      "DEDUPED",
      messageId,
    );
  }

  if (normalized.some((item) => UNVERIFIED_STATUSES.has(item))) {
    return result(
      "UNVERIFIED",
      "投递状态未返回/未验证",
      "后端返回的是历史或未核验状态，不能确认已受理或已送达。",
      "neutral",
      false,
      normalized.find((item) => UNVERIFIED_STATUSES.has(item)) ?? primaryStatus,
      messageId,
    );
  }

  const pendingStatus = normalized.find((item) => PENDING_STATUSES.has(item));
  if (pendingStatus) {
    return result(
      "PENDING",
      "等待发送",
      "消息已进入投递队列，尚未取得服务商受理或送达结果。",
      "caution",
      true,
      pendingStatus,
      messageId,
    );
  }

  const acceptedStatus = normalized.find((item) => PROVIDER_ACCEPTED_STATUSES.has(item));
  if (acceptedStatus) {
    return result(
      "PROVIDER_ACCEPTED",
      "服务商已受理",
      messageId
        ? "仅确认服务商受理并返回受理号，尚未收到最终送达回执。"
        : "仅确认服务商受理，尚未收到最终送达回执。",
      "accent",
      true,
      acceptedStatus,
      messageId,
    );
  }

  if (normalized.some((item) => ["NOT_CONFIGURED", "UNCONFIGURED"].includes(item))) {
    return result(
      "NOT_CONFIGURED",
      "未配置外发",
      "后端未返回可用的外发通道配置。",
      "caution",
      false,
      "NOT_CONFIGURED",
      messageId,
    );
  }

  if (normalized.some((item) => ["NOT_SENT", "GENERATED", "GENERATED_ONLY"].includes(item))) {
    return result(
      "GENERATED_ONLY",
      "仅站内生成",
      "内容已保存在站内，没有提交外部通道。",
      "neutral",
      false,
      "GENERATED_ONLY",
      messageId,
    );
  }

  if (normalized.includes("SKIPPED")) {
    return result(
      "SKIPPED",
      "已跳过外发",
      "发送流程明确跳过了该通道。",
      "neutral",
      true,
      "SKIPPED",
      messageId,
    );
  }

  return result(
    "UNVERIFIED",
    "投递状态未返回/未验证",
    error ||
      (messageId
        ? "仅返回服务商受理号，缺少明确投递状态；受理号不能证明已受理或已送达。"
        : "后端没有返回明确投递状态，不能确认已发送或已送达。"),
    "neutral",
    Boolean(messageId),
    primaryStatus,
    messageId,
  );
}
