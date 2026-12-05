import { describe, expect, it } from "vitest";
import {
  describeNotificationTest,
  describeWebhookTest,
} from "@/features/settings/notificationTestCopy";

const base = {
  delivered_count: 0,
  provider_accepted_count: 0,
  failed_count: 0,
  unconfigured_count: 0,
};

describe("notification test copy distinguishes acceptance from delivery", () => {
  it("does not call provider acceptance delivered", () => {
    const notice = describeNotificationTest({
      ...base,
      provider_accepted_count: 2,
    });
    expect(notice.tone).toBe("warn");
    expect(notice.title).toContain("尚未确认送达");
    expect(notice.title).not.toContain("已送达");
    expect(notice.description).toContain("受理不等于送达");
  });

  it("reports success only from an explicit delivered count", () => {
    const notice = describeNotificationTest({
      ...base,
      delivered_count: 1,
      provider_accepted_count: 1,
    });
    expect(notice.tone).toBe("success");
    expect(notice.title).toContain("确认送达");
    expect(notice.description).toContain("尚未收到最终送达回执");
  });

  it("never shows unconfigured or failed channels as success", () => {
    expect(
      describeNotificationTest({ ...base, unconfigured_count: 1 }).tone,
    ).toBe("warn");
    expect(
      describeNotificationTest({ ...base, failed_count: 1 }).tone,
    ).toBe("danger");
  });
});

describe("webhook test copy distinguishes accepted from delivered", () => {
  it("treats ok=true as provider acceptance, not delivery", () => {
    const notice = describeWebhookTest({
      ok: true,
      message: "HTTP 200",
      provider_message_id: "wh_123",
    });
    expect(notice.tone).toBe("warn");
    expect(notice.title).toContain("服务商已受理");
    expect(notice.title).toContain("尚未确认送达");
    expect(notice.title).not.toContain("已送达");
  });

  it("only uses success copy for an explicit delivery receipt", () => {
    const notice = describeWebhookTest({
      ok: true,
      delivered: true,
      delivery_stage: "DELIVERED",
      provider_message_id: "wh_delivered",
    });
    expect(notice.tone).toBe("success");
    expect(notice.title).toContain("已送达");
  });

  it("lets an explicit failure override stale ok and provider message id", () => {
    const notice = describeWebhookTest({
      ok: true,
      delivery_stage: "FAILED",
      provider_message_id: "wh_stale",
      message: "provider rejected request",
    });
    expect(notice.tone).toBe("danger");
    expect(notice.title).toContain("失败");
    expect(notice.description).toContain("provider rejected request");
  });

  it("does not infer delivery from a missing stage and message id", () => {
    const notice = describeWebhookTest({
      ok: false,
      provider_message_id: "wh_unknown",
    });
    expect(notice.tone).toBe("danger");
    expect(notice.title).toContain("失败");
    expect(notice.title).not.toContain("已受理");
    expect(notice.title).not.toContain("已送达");
  });

  it("does not let ok override an explicit pending stage", () => {
    const notice = describeWebhookTest({
      ok: true,
      delivery_stage: "PENDING",
      provider_message_id: "wh_queued",
    });
    expect(notice.tone).toBe("warn");
    expect(notice.title).toContain("尚未确认送达");
    expect(notice.title).not.toContain("已受理");
  });

  it("trusts an explicit not-configured stage over the coarse ok flag", () => {
    const notice = describeWebhookTest({
      ok: false,
      delivery_stage: "NOT_CONFIGURED",
    });
    expect(notice.tone).toBe("warn");
    expect(notice.title).toContain("未配置");
  });
});
