"use client";

import { useCallback, useEffect, useState } from "react";
import { BellRing, CheckCircle2, Save, Send, Trash2 } from "lucide-react";
import {
  ApiError,
  fetchWebhookSettings,
  testWebhookPush,
  updateWebhookSettings,
  type WebhookSettingsPublic,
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

const WEBHOOK_LABELS: Record<string, string> = {
  feishu: "飞书群机器人（Feishu）",
  dingtalk: "钉钉群机器人（DingTalk）",
  bark: "Bark（iOS 推送）",
  telegram: "Telegram Bot",
  generic_json: "通用 Webhook JSON",
};

const INPUT =
  "w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function WebhookSettingsCard() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cfg, setCfg] = useState<WebhookSettingsPublic | null>(null);

  const [enabled, setEnabled] = useState(true);
  const [provider, setProvider] = useState("feishu");
  const [url, setUrl] = useState("");
  const [chatId, setChatId] = useState("");

  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [msg, setMsg] = useState<{ tone: "info" | "warn" | "danger"; text: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchWebhookSettings();
      setCfg(data);
      setEnabled(data.enabled || !data.configured);
      setProvider(data.provider || "feishu");
      setChatId(data.telegram_chat_id || "");
      setUrl("");
    } catch (e) {
      setError((e as ApiError).message || "读取 Webhook 配置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleSave = async () => {
    setSaving(true);
    setMsg(null);
    try {
      const res = await updateWebhookSettings({
        enabled,
        provider,
        telegram_chat_id: chatId.trim(),
        ...(url.trim() ? { url: url.trim() } : {}),
      });
      setCfg(res.webhook);
      setUrl("");
      setMsg({ tone: res.webhook.enabled ? "info" : "warn", text: res.message });
    } catch (e) {
      setMsg({ tone: "danger", text: (e as ApiError).message || "保存失败" });
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    setSaving(true);
    setMsg(null);
    try {
      const res = await updateWebhookSettings({ clear_url: true, enabled: false });
      setCfg(res.webhook);
      setUrl("");
      setMsg({ tone: "warn", text: res.message });
    } catch (e) {
      setMsg({ tone: "danger", text: (e as ApiError).message || "清除失败" });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setMsg(null);
    try {
      const res = await testWebhookPush({
        provider,
        telegram_chat_id: chatId.trim(),
        ...(url.trim() ? { url: url.trim() } : {}),
      });
      setMsg({ tone: res.ok ? "info" : "danger", text: res.message });
    } catch (e) {
      setMsg({ tone: "danger", text: (e as ApiError).message || "测试推送失败" });
    } finally {
      setTesting(false);
    }
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <BellRing className="h-4 w-4 text-accent" aria-hidden />
            自选趋势异动推送（新变化才提醒）
            {cfg ? (
              cfg.enabled ? (
                <Pill tone="positive">已开启外部推送 · {cfg.provider}</Pill>
              ) : (
                <Pill tone="neutral">仅站内未读提醒</Pill>
              )
            ) : null}
          </span>
        }
        description={
          <span className="text-micro text-muted">
            基于结构状态指纹对比，仅在自选股出现新买卖点（1B/2B/3B/1S/2S/3S）、中枢突破/跌破或多周期共振切换时推送，绝不重复刷屏；Webhook 地址在服务端脱敏保护。
          </span>
        }
        aside={
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="secondary" onClick={handleTest} loading={testing}>
              <Send className="h-3.5 w-3.5" aria-hidden />
              发送测试推送
            </Button>
            <Button size="sm" variant="primary" onClick={handleSave} loading={saving}>
              <Save className="h-3.5 w-3.5" aria-hidden />
              保存推送配置
            </Button>
          </div>
        }
      />

      {loading ? <LoadingBlock rows={2} /> : null}
      {error ? <ErrorBlock title="读取推送配置失败" message={error} onRetry={load} /> : null}

      {!loading && cfg ? (
        <div className="space-y-3 border-t border-line px-3 py-3">
          {msg ? (
            <Notice tone={msg.tone} title={msg.tone === "info" ? "通知状态" : "提示"}>
              <span className="inline-flex items-center gap-1.5">
                {msg.tone === "info" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-positive" aria-hidden />
                ) : null}
                {msg.text}
              </span>
            </Notice>
          ) : null}

          <div className="grid gap-3 md:grid-cols-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-inkSoft">推送通道类型</span>
              <select
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className={INPUT}
              >
                {(cfg.supported_providers || Object.keys(WEBHOOK_LABELS)).map((p) => (
                  <option key={p} value={p}>
                    {WEBHOOK_LABELS[p] || p}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1">
              <span className="flex items-center justify-between text-micro font-medium text-inkSoft">
                <span>Webhook URL（留空保留已存地址）</span>
                {cfg.url_masked ? (
                  <span className="num text-nano text-positive">已存：{cfg.url_masked}</span>
                ) : (
                  <span className="text-nano text-muted">尚未设置</span>
                )}
              </span>
              <input
                type="password"
                autoComplete="new-password"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                className={`${INPUT} font-mono`}
              />
            </label>

            {provider === "telegram" ? (
              <label className="block space-y-1">
                <span className="text-micro font-medium text-inkSoft">Telegram Chat ID</span>
                <input
                  value={chatId}
                  onChange={(e) => setChatId(e.target.value)}
                  placeholder="例如 123456789 或 -100..."
                  className={`${INPUT} font-mono`}
                />
              </label>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2.5 text-micro text-muted">
            <label className="inline-flex cursor-pointer items-center gap-2 text-inkSoft">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-lineStrong text-accent focus:ring-focus"
              />
              <span>开启新结构异动自动推送</span>
              {cfg.updated_at ? (
                <span className="num text-nano text-muted">· 更新于 {formatDateTime(cfg.updated_at)}</span>
              ) : null}
            </label>
            {cfg.configured ? (
              <Button size="sm" variant="ghost" onClick={handleClear} disabled={saving}>
                <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                <span className="text-negative">清除 Webhook</span>
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </Card>
  );
}
