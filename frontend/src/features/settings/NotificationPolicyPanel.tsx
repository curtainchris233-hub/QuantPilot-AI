"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import {
  ArrowRight,
  Bell,
  History,
  KeyRound,
  Mail,
  Moon,
  RefreshCw,
  Save,
} from "lucide-react";
import {
  fetchShadowAutopilotStatus,
  fetchUnifiedDeliveries,
  type EngineAutopilotStatusResponse,
  type UnifiedNotificationDelivery,
} from "@/lib/api";
import { DailyReportSettingsCard } from "@/components/DailyReportSettingsCard";
import { InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Pill,
  TableWrap,
  Td,
  Th,
  formatDateTime,
  type PillTone,
} from "@/components/ui";

export type NotificationFrequency = "realtime_plus_daily" | "daily_only" | "risk_only";

export type LocalNotificationPolicy = {
  frequency: NotificationFrequency;
  quietHoursEnabled: boolean;
  quietStart: string;
  quietEnd: string;
  dailyBriefEnabled: boolean;
  formalSignalsEnabled: boolean;
  riskStopEnabled: boolean;
  weeklyDigestEnabled: boolean;
};

const POLICY_STORAGE_KEY = "qp.notificationPolicy.v1";

const DEFAULT_POLICY: LocalNotificationPolicy = {
  frequency: "realtime_plus_daily",
  quietHoursEnabled: true,
  quietStart: "23:00",
  quietEnd: "07:30",
  dailyBriefEnabled: true,
  formalSignalsEnabled: true,
  riskStopEnabled: true,
  weeklyDigestEnabled: true,
};

function readPolicy(): LocalNotificationPolicy {
  if (typeof window === "undefined") return DEFAULT_POLICY;
  try {
    const raw = window.localStorage.getItem(POLICY_STORAGE_KEY);
    if (!raw) return DEFAULT_POLICY;
    const parsed = JSON.parse(raw) as Partial<LocalNotificationPolicy>;
    return {
      frequency:
        parsed.frequency === "daily_only" ||
        parsed.frequency === "risk_only" ||
        parsed.frequency === "realtime_plus_daily"
          ? parsed.frequency
          : DEFAULT_POLICY.frequency,
      quietHoursEnabled:
        typeof parsed.quietHoursEnabled === "boolean"
          ? parsed.quietHoursEnabled
          : DEFAULT_POLICY.quietHoursEnabled,
      quietStart: typeof parsed.quietStart === "string" ? parsed.quietStart : DEFAULT_POLICY.quietStart,
      quietEnd: typeof parsed.quietEnd === "string" ? parsed.quietEnd : DEFAULT_POLICY.quietEnd,
      dailyBriefEnabled:
        typeof parsed.dailyBriefEnabled === "boolean"
          ? parsed.dailyBriefEnabled
          : DEFAULT_POLICY.dailyBriefEnabled,
      formalSignalsEnabled:
        typeof parsed.formalSignalsEnabled === "boolean"
          ? parsed.formalSignalsEnabled
          : DEFAULT_POLICY.formalSignalsEnabled,
      riskStopEnabled:
        typeof parsed.riskStopEnabled === "boolean"
          ? parsed.riskStopEnabled
          : DEFAULT_POLICY.riskStopEnabled,
      weeklyDigestEnabled:
        typeof parsed.weeklyDigestEnabled === "boolean"
          ? parsed.weeklyDigestEnabled
          : DEFAULT_POLICY.weeklyDigestEnabled,
    };
  } catch {
    return DEFAULT_POLICY;
  }
}

function savePolicy(policy: LocalNotificationPolicy) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(POLICY_STORAGE_KEY, JSON.stringify(policy));
  } catch {
    /* ignore */
  }
}

function deliveryStatusMeta(raw?: string | null): { label: string; tone: PillTone } {
  const s = String(raw || "").toUpperCase();
  if (s === "DELIVERED") return { label: "已送达", tone: "positive" };
  if (s === "SENT" || s === "PROVIDER_ACCEPTED") return { label: "已受理", tone: "accent" };
  if (s === "FAILED" || s === "BOUNCED" || s === "TIMEOUT") return { label: "发送失败", tone: "negative" };
  if (s === "NOT_CONFIGURED") return { label: "未配置", tone: "neutral" };
  return { label: "已记录", tone: "neutral" };
}

export function NotificationPolicyPanel({
  canAccessPrivate,
  onGoToIntegrations,
}: {
  canAccessPrivate: boolean;
  onGoToIntegrations: () => void;
}) {
  const { toast } = useToast();
  const [policy, setPolicy] = useState<LocalNotificationPolicy>(DEFAULT_POLICY);
  const [savedTick, setSavedTick] = useState(false);

  const [autopilot, setAutopilot] = useState<EngineAutopilotStatusResponse | null>(null);
  const [deliveries, setDeliveries] = useState<UnifiedNotificationDelivery[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  useEffect(() => {
    setPolicy(readPolicy());
  }, []);

  const loadChannelAndHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const [apRes, delivRes] = await Promise.allSettled([
        fetchShadowAutopilotStatus(),
        canAccessPrivate ? fetchUnifiedDeliveries(15) : Promise.resolve({ items: [] as UnifiedNotificationDelivery[] }),
      ]);
      if (apRes.status === "fulfilled") {
        setAutopilot(apRes.value);
      }
      if (delivRes.status === "fulfilled" && Array.isArray(delivRes.value.items)) {
        setDeliveries(delivRes.value.items);
      }
    } finally {
      setLoadingHistory(false);
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    void loadChannelAndHistory();
  }, [loadChannelAndHistory]);

  const handleSavePolicy = () => {
    savePolicy(policy);
    setSavedTick(true);
    window.setTimeout(() => setSavedTick(false), 1400);
    toast({
      tone: "success",
      title: "提醒推送策略已保存",
      description: "发送频率、免打扰时段与早报/风控开关已更新。",
    });
  };

  const email = autopilot?.email_status;
  const emailReady = Boolean(email?.ready_to_send);
  const emailConfigured = Boolean(email?.configured);

  return (
    <div className="space-y-3">
      {/* 单一配置源状态条：不在此重复放置 Resend / Webhook 密钥表单 */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <KeyRound className="h-4 w-4 shrink-0 text-accent" aria-hidden />
            <h3 className="text-label font-semibold text-ink">交易机会邮件提醒通道状态</h3>
            <Pill tone={emailReady ? "positive" : emailConfigured ? "caution" : "neutral"}>
              {emailReady
                ? "Resend 邮件通道已就绪"
                : emailConfigured
                  ? "已配密钥 · 待填收件邮箱"
                  : "Resend 邮件待配置"}
            </Pill>
            {email?.recipients_masked && email.recipients_masked.length > 0 ? (
              <Badge tone="neutral">收件人 {email.recipients_masked[0]}</Badge>
            ) : null}
            <InfoTip text="所有发信 API Key 与外部 Webhook 密钥统一在「服务接入」页签加密保管，本页仅管理推送频率、免打扰时段与开关策略，避免多处重复配置。" />
          </div>
          <Button
            size="sm"
            variant="secondary"
            onClick={onGoToIntegrations}
            icon={<ArrowRight className="h-3.5 w-3.5" aria-hidden />}
          >
            前往服务接入配置密钥
          </Button>
        </div>
      </Card>

      {/* 推送策略表单（频率 / 免打扰时段 / 早报与风控开关） */}
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2 text-body">
              <Bell className="h-4 w-4 text-accent" aria-hidden />
              <span>推送策略与防打扰设置</span>
            </span>
          }
          description="控制站内与邮件提醒的推送节奏；极端止损风控预警始终优先送达。"
          aside={
            <Button
              size="sm"
              variant="primary"
              success={savedTick}
              icon={<Save className="h-3.5 w-3.5" aria-hidden />}
              onClick={handleSavePolicy}
            >
              保存推送策略
            </Button>
          }
        />

        <div className="space-y-4 border-t border-line p-4 text-micro">
          {/* 发送频率 */}
          <div className="space-y-2">
            <div className="text-label font-semibold text-ink">发送频率</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  {
                    id: "realtime_plus_daily" as const,
                    title: "精选实时 + 每日早报",
                    desc: "高优止损/正式信号实时通知，其余汇总至 08:00 早报",
                  },
                  {
                    id: "daily_only" as const,
                    title: "仅每日 08:00 汇总",
                    desc: "减少盘中打扰，每天早盘前一次完整查收",
                  },
                  {
                    id: "risk_only" as const,
                    title: "仅风控止损急报",
                    desc: "只推送持仓止损红线与回撤守护告警",
                  },
                ]
              ).map((opt) => {
                const selected = policy.frequency === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setPolicy((p) => ({ ...p, frequency: opt.id }))}
                    className={clsx(
                      "pressable rounded-subcard border p-3 text-left transition-colors",
                      selected
                        ? "border-accent bg-accentSoft/50"
                        : "border-line bg-panelSolid hover:border-accent/40",
                    )}
                  >
                    <div className="font-semibold text-ink">{opt.title}</div>
                    <div className="mt-0.5 text-nano text-muted">{opt.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* 免打扰时段 */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-subcard border border-line bg-panelAlt/40 px-3.5 py-2.5">
            <div className="flex items-center gap-2">
              <Moon className="h-4 w-4 text-accent" aria-hidden />
              <div>
                <div className="font-semibold text-ink">夜间免打扰时段</div>
                <div className="text-nano text-muted">
                  免打扰期间暂停常规机会推送，但持仓止损红线仍允许穿透提醒。
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro text-inkSoft">
                <input
                  type="checkbox"
                  checked={policy.quietHoursEnabled}
                  onChange={(e) =>
                    setPolicy((p) => ({ ...p, quietHoursEnabled: e.target.checked }))
                  }
                  className="h-4 w-4 accent-accent"
                />
                <span>开启</span>
              </label>
              <input
                type="time"
                aria-label="免打扰开始时间"
                value={policy.quietStart}
                disabled={!policy.quietHoursEnabled}
                onChange={(e) => setPolicy((p) => ({ ...p, quietStart: e.target.value }))}
                className="num rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink disabled:opacity-50"
              />
              <span className="text-muted">至</span>
              <input
                type="time"
                aria-label="免打扰结束时间"
                value={policy.quietEnd}
                disabled={!policy.quietHoursEnabled}
                onChange={(e) => setPolicy((p) => ({ ...p, quietEnd: e.target.value }))}
                className="num rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink disabled:opacity-50"
              />
            </div>
          </div>

          {/* 开关矩阵 */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {(
              [
                {
                  key: "dailyBriefEnabled" as const,
                  title: "每日 08:00 实战早报",
                  desc: "市场定调、跨市场模拟盘与精选关注标的汇总",
                },
                {
                  key: "riskStopEnabled" as const,
                  title: "持仓风控与止损预警",
                  desc: "触发止损位、回撤守护红线或极端波动时第一时间提醒",
                },
                {
                  key: "formalSignalsEnabled" as const,
                  title: "正式交易机会提醒",
                  desc: "通过策略回测与样本核验的正式信号触发时通知",
                },
                {
                  key: "weeklyDigestEnabled" as const,
                  title: "每周复盘归因周报",
                  desc: "周度多币种净值归因、信号校准与下周宏观前瞻",
                },
              ]
            ).map((sw) => (
              <label
                key={sw.key}
                className="flex cursor-pointer items-start justify-between gap-3 rounded-subcard border border-line bg-panelSolid px-3.5 py-2.5"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-ink">{sw.title}</div>
                  <div className="mt-0.5 text-nano text-muted">{sw.desc}</div>
                </div>
                <input
                  type="checkbox"
                  checked={policy[sw.key]}
                  onChange={(e) => setPolicy((p) => ({ ...p, [sw.key]: e.target.checked }))}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-accent"
                />
              </label>
            ))}
          </div>
        </div>
      </Card>

      {/* 管理员模式：定时早报时间、覆盖市场与收件人策略（无重复密钥输入框） */}
      {canAccessPrivate ? <DailyReportSettingsCard /> : null}

      {/* 推送历史与投递回执 */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2 text-body">
              <History className="h-4 w-4 text-accent" aria-hidden />
              <span>推送历史与投递回执</span>
            </span>
          }
          description="只展示真实记录的站内/邮件投递回执，绝不伪造送达状态。"
          aside={
            <Button
              size="sm"
              variant="ghost"
              loading={loadingHistory}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void loadChannelAndHistory()}
            >
              刷新记录
            </Button>
          }
        />
        <div className="border-t border-line">
          {loadingHistory && deliveries.length === 0 ? (
            <div className="p-4">
              <LoadingBlock label="正在读取推送历史回执…" rows={3} />
            </div>
          ) : !canAccessPrivate ? (
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-4 text-micro">
              <div className="flex items-center gap-2 text-inkSoft">
                <Mail className="h-4 w-4 shrink-0 text-accent" aria-hidden />
                <span>
                  公开浏览模式下每日早报与风险流均在站内自动生成；管理员登录后可查看完整云端邮件投递回执。
                </span>
              </div>
              <Button size="sm" variant="secondary" href="/signals?tab=brief">
                查看今日早报 →
              </Button>
            </div>
          ) : deliveries.length === 0 ? (
            <EmptyBlock
              title="暂无近期外部邮件推送记录"
              description="当每日 08:00 早报或高优先级风控预警触发外发后，真实投递回执将归档在此。"
            />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>时间</Th>
                  <Th>标题 / 类别</Th>
                  <Th>通道</Th>
                  <Th align="right">状态</Th>
                </tr>
              </thead>
              <tbody>
                {deliveries.slice(0, 10).map((item) => {
                  const meta = deliveryStatusMeta(item.delivery_stage || item.status);
                  return (
                    <tr key={item.id}>
                      <Td className="num text-nano text-muted">
                        {formatDateTime(item.sent_at || item.confirmed_ts || item.handed_ts) || "—"}
                      </Td>
                      <Td className="text-micro text-ink">
                        <div className="max-w-[18rem] truncate font-medium">
                          {item.title || item.event_category}
                        </div>
                      </Td>
                      <Td className="text-nano text-muted">{item.channel}</Td>
                      <Td align="right">
                        <Pill tone={meta.tone}>{meta.label}</Pill>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </div>
      </Card>
    </div>
  );
}
