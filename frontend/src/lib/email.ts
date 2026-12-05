import { Resend } from "resend";

export function isEmailConfigured(): boolean {
  const key = process.env.RESEND_API_KEY?.trim();
  return Boolean(key && !key.includes("your_") && !key.includes("<"));
}

export type SendAlertEmailInput = {
  to?: string;
  subject: string;
  html: string;
  text?: string;
};

export type SendAlertEmailResult = {
  ok: boolean;
  configured: boolean;
  dryRun: boolean;
  id?: string | null;
  message: string;
};

export async function sendAlertEmail(input: SendAlertEmailInput): Promise<SendAlertEmailResult> {
  if (!isEmailConfigured()) {
    return {
      ok: false,
      configured: false,
      dryRun: true,
      id: null,
      message: "RESEND_API_KEY 未配置，邮件通知已按 dry-run 跳过。",
    };
  }

  const from = process.env.ALERT_EMAIL_FROM?.trim() || "QuantPilot <onboarding@resend.dev>";
  const to = input.to?.trim() || process.env.ALERT_EMAIL_TO?.trim();
  if (!to) {
    return {
      ok: false,
      configured: true,
      dryRun: true,
      id: null,
      message: "ALERT_EMAIL_TO 未配置，无法发送告警邮件。",
    };
  }

  const resend = new Resend(process.env.RESEND_API_KEY!.trim());
  const { data, error } = await resend.emails.send({
    from,
    to,
    subject: input.subject,
    html: input.html,
    text: input.text,
  });

  if (error) {
    return {
      ok: false,
      configured: true,
      dryRun: false,
      id: null,
      message: error.message || "Resend API 发送失败",
    };
  }

  const id = data?.id?.trim();
  if (!id) {
    return {
      ok: false,
      configured: true,
      dryRun: false,
      id: null,
      message: "Resend 响应缺少真实 message id，无法确认已受理。",
    };
  }

  return {
    ok: true,
    configured: true,
    dryRun: false,
    id,
    message: "服务商已受理，尚未确认送达。",
  };
}
