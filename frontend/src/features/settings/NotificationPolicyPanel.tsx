"use client";

/**
 * 07 系统设置 · 通知与提醒
 *
 * 诚实边界（2026-12 审计修复）：
 * 后端目前**没有**“按用户设置推送频率 / 免打扰时段 / 频道开关”的写入接口
 * （backend/api/monitor.py 只有 status / events / deliveries / notify-test）。
 * 这些开关此前只写浏览器 localStorage，却在保存时提示“已更新”，属于撒谎式设置项，
 * 现已整体移除：本页只展示服务端真实生效的通道状态与投递回执，不再提供任何无效开关。
 */

import { useCallback, useEffect, useState } from "react";
import { ArrowRight, History, KeyRound, Mail, RefreshCw, ShieldCheck } from "lucide-react";
import {
  fetchShadowAutopilotStatus,
  fetchUnifiedDeliveries,
  type EngineAutopilotStatusResponse,
  type UnifiedNotificationDelivery,
} from "@/lib/api";
import { DailyReportSettingsCard } from "@/components/DailyReportSettingsCard";
import { InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  formatDateTime,
  type PillTone,
} from "@/components/ui";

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
  const [autopilot, setAutopilot] = useState<EngineAutopilotStatusResponse | null>(null);
  const [deliveries, setDeliveries] = useState<UnifiedNotificationDelivery[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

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

  const email = autopilot?.email_status;
  const emailReady = Boolean(email?.ready_to_send);
  const emailConfigured = Boolean(email?.configured);
  const emailRecipients = email?.recipients_masked?.length ?? 0;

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
            <InfoTip text="所有发信 API Key 与外部 Webhook 密钥统一在「服务接入」页签加密保管；本页只展示服务端真实生效的通道状态与投递回执，不再提供不会生效的开关。" />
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

      {/* 推送节奏：服务端未接入用户偏好，因此只陈述真实行为，不放无效开关 */}
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2 text-body">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              <span>推送节奏与防打扰（服务端当前为固定策略）</span>
            </span>
          }
          description="只陈述服务端真实生效的行为；本页不提供任何“看起来生效、其实不生效”的开关。"
          aside={<Badge tone="caution">暂不支持按用户配置</Badge>}
        />
        <div className="space-y-3 border-t border-line p-4 text-micro">
          <Notice tone="warn" title="这里没有可保存的推送偏好">
            后端尚未提供“推送频率 / 免打扰时段 / 频道开关”的写入接口，站内与邮件通知由后台固定策略触发。
            此前这一区域的开关只写浏览器本地、不会改变实际发送，为避免“以为关掉了其实还在发”，已全部移除（宁缺勿假）。
            固定事件提醒不可在此调整频率；每日日报的启用状态、发送时间、覆盖市场和收件人由下方独立配置控制。
            要中止全部邮件外发，请在「服务接入」关闭邮件通道或清空收件人。
          </Notice>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div className="rounded-subcard border border-line bg-panelSolid px-3.5 py-2.5">
              <div className="font-semibold text-ink">站内提醒</div>
              <div className="mt-0.5 text-nano text-muted">
                每日早报与风险流由后台定时生成，站内始终可见，不受本页影响。
              </div>
            </div>
            <div className="rounded-subcard border border-line bg-panelSolid px-3.5 py-2.5">
              <div className="font-semibold text-ink">邮件外发</div>
              <div className="mt-0.5 text-nano text-muted">
                {emailReady
                  ? "通道已就绪：后台命中策略时会按固定规则外发。"
                  : emailConfigured
                    ? emailRecipients > 0
                      ? "已配置密钥与收件人，但通道未就绪，暂不会外发。"
                      : "已配置密钥但未填收件人，不会外发。"
                    : "未配置 Resend 密钥，不会外发任何邮件。"}
              </div>
            </div>
            <div className="rounded-subcard border border-line bg-panelSolid px-3.5 py-2.5">
              <div className="font-semibold text-ink">极端风控</div>
              <div className="mt-0.5 text-nano text-muted">
                止损/回撤红线由后台硬风控独立判定，不经由本页任何设置。
              </div>
            </div>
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
              description="当每日早报或高优先级风控预警触发外发后，真实投递回执将归档在此。"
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
