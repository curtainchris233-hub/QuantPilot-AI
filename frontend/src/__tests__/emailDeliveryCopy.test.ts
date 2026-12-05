import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { sendMock } = vi.hoisted(() => ({ sendMock: vi.fn() }));

vi.mock("resend", () => ({
  Resend: class {
    emails = { send: sendMock };
  },
}));

import { sendAlertEmail } from "@/lib/email";

describe("sendAlertEmail delivery copy", () => {
  beforeEach(() => {
    sendMock.mockReset();
    process.env.RESEND_API_KEY = "re_test_key";
    process.env.ALERT_EMAIL_TO = "owner@example.com";
    process.env.ALERT_EMAIL_FROM = "QuantPilot <alerts@example.com>";
  });

  afterEach(() => {
    delete process.env.RESEND_API_KEY;
    delete process.env.ALERT_EMAIL_TO;
    delete process.env.ALERT_EMAIL_FROM;
  });

  it("requires a real Resend id before reporting provider acceptance", async () => {
    sendMock.mockResolvedValue({ data: {}, error: null });
    const missingId = await sendAlertEmail({ subject: "QP009", html: "<p>test</p>" });
    expect(missingId.ok).toBe(false);
    expect(missingId.id).toBeNull();
    expect(missingId.message).toContain("缺少真实 message id");
  });

  it("calls a real provider id accepted, never delivered", async () => {
    sendMock.mockResolvedValue({ data: { id: "re_real_qp009" }, error: null });
    const accepted = await sendAlertEmail({ subject: "QP009", html: "<p>test</p>" });
    expect(accepted.ok).toBe(true);
    expect(accepted.id).toBe("re_real_qp009");
    expect(accepted.message).toContain("服务商已受理");
    expect(accepted.message).not.toContain("已送达");
  });
});
