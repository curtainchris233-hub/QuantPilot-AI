import { resolveDeliveryTruth } from "@/lib/deliveryTruth";

export type NotificationTestSummary = {
  delivered_count: number;
  provider_accepted_count: number;
  failed_count: number;
  unconfigured_count: number;
};

export function describeNotificationTest(
  result: NotificationTestSummary,
): { tone: "success" | "warn" | "danger"; title: string; description: string } {
  if (result.delivered_count > 0) {
    return {
      tone: "success",
      title: `服务商确认送达 ${result.delivered_count} 路`,
      description:
        result.provider_accepted_count > 0
          ? `另有 ${result.provider_accepted_count} 路仅获服务商受理，尚未收到最终送达回执。`
          : result.failed_count > 0
            ? `另有 ${result.failed_count} 路推送失败，请查看推送台账。`
            : "已写入统一推送台账并记录端到端延迟。",
    };
  }
  if (result.provider_accepted_count > 0) {
    return {
      tone: "warn",
      title: `服务商已受理 ${result.provider_accepted_count} 路，尚未确认送达`,
      description:
        result.failed_count > 0
          ? `另有 ${result.failed_count} 路推送失败；受理不等于送达，请等待回执或查看台账。`
          : "受理不等于送达，系统不会在缺少最终回执时标记成功。",
    };
  }
  if (result.unconfigured_count > 0 && result.failed_count === 0) {
    return {
      tone: "warn",
      title: "目标通知通道尚未配置",
      description: "系统已如实记录 NOT_CONFIGURED，请在服务端 .env 配置对应凭据。",
    };
  }
  return {
    tone: "danger",
    title: "统一通道测试未送达",
    description: `失败 ${result.failed_count} 路 · 未配置 ${result.unconfigured_count} 路，请排查服务端凭据或网络。`,
  };
}

export type WebhookTestSummary = {
  ok: boolean;
  message?: string | null;
  delivery_stage?: string | null;
  delivered?: boolean | null;
  provider_message_id?: string | null;
};

export function describeWebhookTest(
  result: WebhookTestSummary,
): { tone: "success" | "warn" | "danger"; title: string; description: string } {
  const explicitStage = String(result.delivery_stage || "").trim();
  const truth = resolveDeliveryTruth({
    statuses: [
      result.delivered ? "DELIVERED" : null,
      explicitStage || null,
      explicitStage ? null : result.ok ? "PROVIDER_ACCEPTED" : "FAILED",
    ],
    providerMessageId: result.provider_message_id,
  });
  if (truth.delivered) {
    return {
      tone: "success",
      title: "测试推送已送达",
      description: result.message || truth.detail,
    };
  }
  if (truth.failed) {
    return {
      tone: "danger",
      title: "测试推送失败",
      description: result.message || truth.detail,
    };
  }
  if (truth.accepted) {
    return {
      tone: "warn",
      title: "服务商已受理测试推送（尚未确认送达）",
      description: result.message || truth.detail,
    };
  }
  if (truth.kind === "PENDING") {
    return {
      tone: "warn",
      title: "测试推送等待发送（尚未确认送达）",
      description: result.message || truth.detail,
    };
  }
  if (truth.kind === "UNVERIFIED") {
    return {
      tone: "warn",
      title: "测试推送状态未返回/未验证",
      description: result.message || truth.detail,
    };
  }
  if (truth.kind === "NOT_CONFIGURED") {
    return {
      tone: "warn",
      title: "测试推送通道未配置",
      description: result.message || truth.detail,
    };
  }
  return {
    tone: "danger",
    title: "测试推送状态未确认",
    description: result.message || truth.detail,
  };
}
