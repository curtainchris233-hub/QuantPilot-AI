"use client";

import { useCallback, useEffect, useState } from "react";
import { MailCheck, Save, Send } from "lucide-react";
import {
  ApiError,
  fetchReportSettings,
  testSendDailyReportEmail,
  updateReportSettings,
  type ReportSettingsPublic,
} from "@/lib/api";
import {
  Button,
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  formatDateTime,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { resolveDeliveryTruth } from "@/lib/deliveryTruth";

const MARKET_OPTIONS: { id: string; label: string }[] = [
  { id: "CN", label: "A股 (CN)" },
  { id: "HK", label: "港股 (HK)" },
  { id: "US", label: "美股 (US)" },
  { id: "CRYPTO", label: "加密资产 (7×24)" },
];

const CHANNEL_OPTIONS: { id: string; label: string }[] = [
  { id: "email", label: "真实邮件 (Resend / SMTP)" },
  { id: "pushplus", label: "PushPlus (微信)" },
  { id: "discord", label: "Discord" },
];

const INPUT =
  "w-full rounded-control border border-lineStrong bg-surface px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function DailyReportSettingsCard() {
  const { toast } = useToast();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cfg, setCfg] = useState<ReportSettingsPublic | null>(null);

  const [enabled, setEnabled] = useState(true);
  const [sendTime, setSendTime] = useState("08:00");
  const [timezone, setTimezone] = useState("Asia/Shanghai");
  const [markets, setMarkets] = useState<string[]>(["CN", "HK", "US", "CRYPTO"]);
  const [recipientsText, setRecipientsText] = useState("");
  const [channels, setChannels] = useState<string[]>(["email"]);

  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(false);
  const [testing, setTesting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchReportSettings();
      setCfg(data);
      setEnabled(Boolean(data.enabled));
      setSendTime(data.send_time || "08:00");
      setTimezone(data.timezone || "Asia/Shanghai");
      setMarkets(data.markets?.length ? data.markets : ["CN", "HK", "US", "CRYPTO"]);
      setRecipientsText((data.recipients || []).join(", "));
      setChannels(data.channels?.length ? data.channels : ["email"]);
    } catch (e) {
      setError((e as ApiError).message || "读取每日日报投递配置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleItem = (list: string[], val: string, setter: (next: string[]) => void) => {
    if (list.includes(val)) {
      if (list.length <= 1) return; // keep at least one selected
      setter(list.filter((x) => x !== val));
    } else {
      setter([...list, val]);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const recips = recipientsText
        .split(/[,;，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await updateReportSettings({
        enabled,
        send_time: sendTime.trim(),
        timezone: timezone.trim(),
        markets,
        recipients: recips,
        channels,
      });
      setCfg(res.report);
      setSavedTick(true);
      window.setTimeout(() => setSavedTick(false), 1400);
      toast({
        tone: "success",
        title: "每日投研日报配置已保存",
        description: `定时投递 ${res.report.enabled ? "已开启" : "已暂停"} · ${res.report.send_time} (${res.report.timezone})`,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "保存失败",
        description: (e as ApiError).message || "请检查时间格式或收件人邮箱。",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTestSend = async () => {
    setTesting(true);
    try {
      const recips = recipientsText
        .split(/[,;，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await testSendDailyReportEmail({
        to: recips.length ? recips : undefined,
        channels: ["email"],
      });
      const first = res.results[0];
      const delivery = resolveDeliveryTruth({
        statuses: [first?.delivery?.delivery_stage, first?.delivery?.status, first?.status],
        providerMessageId: first?.delivery?.provider_message_id,
        errorDetail: first?.delivery?.error_detail,
        deduped: first?.deduped,
      });
      if (delivery.failed) {
        toast({
          tone: "danger",
          title: `测试邮件未成功（${delivery.label}）`,
          description: delivery.detail,
        });
      } else if (res.sent_count > 0) {
        toast({
          tone: delivery.delivered ? "success" : "warn",
          title: delivery.delivered
            ? "测试日报邮件已确认送达"
            : "测试日报邮件已提交（服务商已受理，尚未确认送达）",
          description: first?.delivery?.provider_message_id
            ? `服务商受理号（非送达凭证）: ${first.delivery.provider_message_id}。请等待明确送达回执。`
            : "服务商已受理，尚未返回明确送达回执。",
        });
      } else if (delivery.kind === "DEDUPED" || res.deduped_count > 0) {
        toast({
          tone: "info",
          title: "测试日报外发已去重",
          description: "本次请求命中幂等去重记录，没有重复外发。",
        });
      } else if (res.unconfigured_count > 0) {
        toast({
          tone: "warn",
          title: "邮件服务尚未配置",
          description: first?.delivery?.error_detail || "请在服务端 .env 配置 Resend 或 SMTP 凭据。",
        });
      } else {
        toast({
          tone: "danger",
          title: "测试邮件发送失败",
          description: first?.delivery?.error_detail || "请检查发件人域名与收件箱设置。",
        });
      }
    } catch (e) {
      toast({
        tone: "danger",
        title: "测试发送失败",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setTesting(false);
    }
  };

  const providerMeta = cfg?.email_provider;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <MailCheck className="h-4 w-4 text-accent" aria-hidden />
            每日投研日报自动邮件投递
            {providerMeta ? (
              providerMeta.configured ? (
                <Pill tone="positive">
                  已配置 · {(providerMeta.provider || "").toUpperCase()}
                </Pill>
              ) : (
                <Pill tone="caution">服务端未配置邮件凭据</Pill>
              )
            ) : null}
          </span>
        }
        description={
          <span className="text-micro text-muted">
            后台常驻进程（VPS）与 GitHub Actions 共享去重台账，默认每日北京时间 08:00 推送中文多市场投研邮件；API Key / SMTP 授权码仅存于服务端 .env，绝不暴露至前端。
          </span>
        }
        aside={
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={handleTestSend}
              loading={testing}
              disabled={!providerMeta?.configured}
              icon={<Send className="h-3.5 w-3.5" />}
            >
              发送测试邮件
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={handleSave}
              loading={saving}
              success={savedTick}
              icon={<Save className="h-3.5 w-3.5" />}
            >
              保存日报设置
            </Button>
          </div>
        }
      />

      {loading ? <LoadingBlock rows={3} /> : null}
      {error ? <ErrorBlock title="读取日报投递设置失败" message={error} onRetry={load} /> : null}

      {!loading && cfg ? (
        <div className="space-y-3 border-t border-line px-4 py-3.5">
          {!providerMeta?.configured ? (
            <Notice tone="warn">
              当前服务端尚未配置真实邮件通道。请在服务端 <code>backend/.env</code> 中配置{" "}
              <code>RESEND_API_KEY + ALERT_EMAIL_FROM</code> 或{" "}
              <code>SMTP_HOST / SMTP_USER / SMTP_PASSWORD</code>；未配置时系统会如实标记为「未配置」，绝不伪装成功。
            </Notice>
          ) : providerMeta.sandbox_note_zh ? (
            <Notice tone="info">{providerMeta.sandbox_note_zh}</Notice>
          ) : null}

          <div className="grid gap-3 md:grid-cols-3">
            <label className="flex items-center gap-2 rounded-control border border-line bg-surface/60 px-3 py-2 text-label text-ink">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 accent-accent"
              />
              <span>开启每日自动定时发送</span>
            </label>

            <label className="block space-y-1">
              <span className="text-micro font-medium text-inkSoft">每日发送时间（24h）</span>
              <input
                type="time"
                value={sendTime}
                onChange={(e) => setSendTime(e.target.value)}
                className={INPUT}
              />
            </label>

            <label className="block space-y-1">
              <span className="text-micro font-medium text-inkSoft">调度时区</span>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className={INPUT}
              >
                <option value="Asia/Shanghai">北京时间 (Asia/Shanghai)</option>
                <option value="America/New_York">美东时间 (America/New_York)</option>
                <option value="UTC">协调世界时 (UTC)</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1">
            <span className="flex items-center justify-between text-micro font-medium text-inkSoft">
              <span>收件人邮箱（多个邮箱用英文逗号分隔）</span>
              {providerMeta?.sender_masked ? (
                <span className="text-nano text-muted">发件人：{providerMeta.sender_masked}</span>
              ) : null}
            </span>
            <input
              type="text"
              value={recipientsText}
              onChange={(e) => setRecipientsText(e.target.value)}
              placeholder="例如：owner@qq.com"
              className={INPUT}
            />
          </label>

          <div className="grid gap-3 md:grid-cols-2">
            <div className="space-y-1.5">
              <span className="text-micro font-medium text-inkSoft">覆盖市场（休市自动跳过旧行情）</span>
              <div className="flex flex-wrap gap-2">
                {MARKET_OPTIONS.map((m) => {
                  const checked = markets.includes(m.id);
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => toggleItem(markets, m.id, setMarkets)}
                      className={`rounded-control border px-2.5 py-1 text-micro font-medium transition-colors ${
                        checked
                          ? "border-accent bg-accent/15 text-accent"
                          : "border-line bg-surface text-muted hover:text-ink"
                      }`}
                    >
                      {m.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="text-micro font-medium text-inkSoft">投递渠道</span>
              <div className="flex flex-wrap gap-2">
                {CHANNEL_OPTIONS.map((c) => {
                  const checked = channels.includes(c.id);
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => toggleItem(channels, c.id, setChannels)}
                      className={`rounded-control border px-2.5 py-1 text-micro font-medium transition-colors ${
                        checked
                          ? "border-accent bg-accent/15 text-accent"
                          : "border-line bg-surface text-muted hover:text-ink"
                      }`}
                    >
                      {c.label}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-nano text-muted">
            <span>
              服务端通道状态：Resend {providerMeta?.resend_configured ? "已配置" : "未配置"} · SMTP{" "}
              {providerMeta?.smtp_configured ? "已配置" : "未配置"} · PushPlus{" "}
              {cfg.other_channels.pushplus_configured ? "已配置" : "未配置"}
            </span>
            {cfg.updated_at ? <span>最近更新：{formatDateTime(cfg.updated_at)}</span> : null}
          </div>
        </div>
      ) : null}
    </Card>
  );
}
