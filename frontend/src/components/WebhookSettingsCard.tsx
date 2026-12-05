"use client";

import { useCallback, useEffect, useState } from "react";
import { BellRing, Save, Send, Trash2 } from "lucide-react";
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
  Pill,
  formatDateTime,
} from "@/components/ui";
import { labelProvider } from "@/lib/format";
import { describeWebhookTest } from "@/features/settings/notificationTestCopy";
import { Collapsible, ConfirmDialog, useToast } from "@/components/motion";

const WEBHOOK_LABELS: Record<string, string> = {
  feishu: "飞书群机器人（Feishu）",
  dingtalk: "钉钉群机器人（DingTalk）",
  bark: "Bark（iOS 推送）",
  telegram: "Telegram Bot",
  generic_json: "通用 Webhook JSON",
};

const WEBHOOK_PLACEHOLDERS: Record<string, string> = {
  feishu: "https://open.feishu.cn/open-apis/bot/v2/hook/...",
  dingtalk: "https://oapi.dingtalk.com/robot/send?access_token=...",
  bark: "https://api.day.app/<你的设备Key>/",
  telegram: "https://api.telegram.org/bot<TOKEN>/sendMessage",
  generic_json: "https://your-webhook.example.com/quantpilot",
};

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function WebhookSettingsCard() {
  const { toast } = useToast();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cfg, setCfg] = useState<WebhookSettingsPublic | null>(null);

  const [enabled, setEnabled] = useState(true);
  const [provider, setProvider] = useState("feishu");
  const [url, setUrl] = useState("");
  const [chatId, setChatId] = useState("");

  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(false);
  const [testing, setTesting] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);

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
    try {
      const res = await updateWebhookSettings({
        enabled,
        provider,
        telegram_chat_id: chatId.trim(),
        ...(url.trim() ? { url: url.trim() } : {}),
      });
      setCfg(res.webhook);
      setUrl("");
      setSavedTick(true);
      window.setTimeout(() => setSavedTick(false), 1400);
      toast({
        tone: res.webhook.enabled ? "success" : "warn",
        title: res.webhook.enabled ? "推送配置已生效" : "推送配置已保存（未启用）",
        description: res.message,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "保存推送配置失败",
        description: (e as ApiError).message || "请检查地址格式后重试。",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    setSaving(true);
    try {
      const res = await updateWebhookSettings({ clear_url: true, enabled: false });
      setCfg(res.webhook);
      setUrl("");
      setConfirmClear(false);
      toast({
        tone: "warn",
        title: "已清除 Webhook 推送地址",
        description: "后续异动将仅在站内铃铛提醒，不再向外发送消息。",
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "清除失败",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    try {
      const res = await testWebhookPush({
        provider,
        telegram_chat_id: chatId.trim(),
        ...(url.trim() ? { url: url.trim() } : {}),
      });
      const notice = describeWebhookTest(res);
      toast({
        tone: notice.tone,
        title: notice.title,
        description: notice.description,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "测试推送异常",
        description: (e as ApiError).message || "请检查 Webhook 地址或网络连通性。",
      });
    } finally {
      setTesting(false);
    }
  };

  const canTest = Boolean(cfg?.configured || url.trim());

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <BellRing className="h-4 w-4 text-accent" aria-hidden />
            自选趋势异动推送（新变化才提醒）
            {cfg ? (
              cfg.enabled ? (
                <Pill tone="positive">已开启外部推送 · {labelProvider(cfg.provider)}</Pill>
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
            <Button
              size="sm"
              variant="secondary"
              onClick={handleTest}
              loading={testing}
              disabled={!canTest}
              icon={<Send className="h-3.5 w-3.5" />}
              title={canTest ? "向目标通道发送一条测试通知" : "请先填写或保存 Webhook 地址后再测试"}
            >
              发送测试推送
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={handleSave}
              loading={saving}
              success={savedTick}
              icon={<Save className="h-3.5 w-3.5" />}
            >
              保存推送配置
            </Button>
          </div>
        }
      />

      {loading ? <LoadingBlock rows={2} /> : null}
      {error ? <ErrorBlock title="读取推送配置失败" message={error} onRetry={load} /> : null}

      {!loading && cfg ? (
        <div className="space-y-3 border-t border-line px-4 py-3.5">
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
                <span>Webhook 地址（留空保持不变）</span>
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
                placeholder={WEBHOOK_PLACEHOLDERS[provider] || WEBHOOK_PLACEHOLDERS.generic_json}
                className={`${INPUT} font-mono`}
              />
            </label>
          </div>

          <Collapsible open={provider === "telegram"}>
            <label className="block max-w-md space-y-1 pt-0.5">
              <span className="text-micro font-medium text-inkSoft">Telegram Chat ID</span>
              <input
                value={chatId}
                onChange={(e) => setChatId(e.target.value)}
                placeholder="例如 123456789 或 -100..."
                className={`${INPUT} font-mono`}
              />
            </label>
          </Collapsible>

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
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setConfirmClear(true)}
                disabled={saving}
              >
                <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                <span className="text-negative">清除 Webhook</span>
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={confirmClear}
        tone="danger"
        title="清除已保存的 Webhook 推送地址？"
        description="清除后将关闭外部群机器人/Bark 推送，仅保留站内铃铛提醒。"
        confirmLabel="确认清除"
        loading={saving}
        onCancel={() => setConfirmClear(false)}
        onConfirm={handleClear}
      />
    </Card>
  );
}
