"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  Mail,
  RefreshCw,
  Send,
  Smartphone,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  fetchDailyReportDetail,
  fetchDailyReportHistory,
  fetchShadowDailyBrief,
  generateDailyReportNow,
  generateOrSendShadowDailyBrief,
  sendDailyReportEmail,
  testSendDailyReportEmail,
  type DailyReportDeliveryItem,
  type DailyReportDetailResponse,
  type DailyReportHistoryItem,
  type EngineShadowDailyBriefResponse,
} from "@/lib/api";
import { labelDeliveryStageZh } from "@/lib/copy";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import { BriefMarkdown } from "@/components/BriefMarkdown";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtPrivateMoney,
  formatDateTime,
} from "@/components/ui";
import { useToast } from "@/components/motion";

const CARD_HEAD = "border-b border-line";

/** 只把真实有限数值当数字；缺失/NaN/非数值一律 null（界面显示「—」）。 */
function numOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function deliveryTone(
  stageOrStatus: string,
): "positive" | "negative" | "caution" | "neutral" | "accent" {
  switch (stageOrStatus) {
    case "DELIVERED":
      return "positive";
    case "PROVIDER_ACCEPTED":
    case "SENT":
      return "accent";
    case "BOUNCED":
    case "TIMEOUT":
    case "FAILED":
      return "negative";
    case "NOT_CONFIGURED":
    case "PENDING":
      return "caution";
    case "GENERATED_ONLY":
    case "NOT_SENT":
    default:
      return "neutral";
  }
}

function deliveryLabel(stageOrStatus: string, explicitLabelZh?: string | null): string {
  if (explicitLabelZh && explicitLabelZh.trim()) return explicitLabelZh.trim();
  switch (stageOrStatus) {
    case "DELIVERED":
      return "收件箱已送达";
    case "PROVIDER_ACCEPTED":
    case "SENT":
      return "服务商已受理";
    case "BOUNCED":
      return "退信/收件人被拒";
    case "TIMEOUT":
      return "连接超时";
    case "FAILED":
      return "发送失败";
    case "PENDING":
      return "发送排队中";
    case "NOT_CONFIGURED":
      return "未配置邮件通道";
    case "GENERATED_ONLY":
    case "NOT_SENT":
      return "仅站内生成";
    default:
      return stageOrStatus;
  }
}

function kindLabel(kind: string): string {
  if (kind === "SCHEDULED") return "定时 08:00";
  if (kind === "TEST") return "连通测试邮件";
  return "手动外发/补发";
}

export function DailyReportCenter() {
  const { toast } = useToast();
  const { ready, canAccessPrivate } = useViewer();
  const [history, setHistory] = useState<DailyReportHistoryItem[]>([]);
  const [histLoading, setHistLoading] = useState(true);
  const [histError, setHistError] = useState<string | null>(null);

  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [detail, setDetail] = useState<DailyReportDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [viewMode, setViewMode] = useState<"markdown" | "email">("markdown");
  const [generating, setGenerating] = useState(false);
  const [sending, setSending] = useState(false);
  const [testing, setTesting] = useState(false);

  const loadDetail = useCallback(async (dateStr: string) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const data = await fetchDailyReportDetail(dateStr);
      setDetail(data);
    } catch (e) {
      setDetailError((e as ApiError).message || "读取日报详情失败");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const loadHistory = useCallback(
    async (preferDate?: string | null) => {
      setHistLoading(true);
      setHistError(null);
      try {
        const res = await fetchDailyReportHistory(20, 0);
        setHistory(res.items || []);
        const target =
          preferDate && res.items.some((x) => x.date === preferDate)
            ? preferDate
            : res.items[0]?.date || null;
        setSelectedDate(target);
        if (target) {
          await loadDetail(target);
        } else {
          setDetail(null);
        }
      } catch (e) {
        setHistError((e as ApiError).message || "读取历史日报列表失败");
      } finally {
        setHistLoading(false);
      }
    },
    [loadDetail],
  );

  useEffect(() => {
    if (!ready || !canAccessPrivate) return;
    void loadHistory();
  }, [ready, canAccessPrivate, loadHistory]);

  if (!ready) {
    return (
      <Card>
        <LoadingBlock label="正在核验每日投研日报访问权限…" rows={3} />
      </Card>
    );
  }

  if (!canAccessPrivate || (!histLoading && (histError || history.length === 0))) {
    return <PublicShadowDailyBriefPanel />;
  }

  const handleSelectDate = (dateStr: string) => {
    setSelectedDate(dateStr);
    void loadDetail(dateStr);
  };

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const res = await generateDailyReportNow();
      toast({
        tone: "success",
        title: "站内投研日报已生成（未触发外部邮件发送）",
        description: `已按北京时间 ${res.date} 生成站内 Markdown 与 HTML 预览；如需外发至邮箱请点击「发送至授权邮箱」。`,
      });
      await loadHistory(res.date);
    } catch (e) {
      toast({
        tone: "danger",
        title: "日报生成失败",
        description: (e as ApiError).message || "请检查数据网关状态后重试。",
      });
    } finally {
      setGenerating(false);
    }
  };

  const handleSendOrResend = async (forceResend = false) => {
    if (!selectedDate) return;
    setSending(true);
    try {
      const res = await sendDailyReportEmail(selectedDate, { force_resend: forceResend });
      const first = res.results[0];
      const msgId = first?.delivery?.provider_message_id;
      const stageLabel = deliveryLabel(
        first?.delivery?.delivery_stage || first?.status || "",
        first?.delivery?.delivery_stage_label_zh,
      );
      if (res.sent_count > 0) {
        toast({
          tone: "success",
          title: forceResend ? `已重新提交日报邮件（${stageLabel}）` : `日报邮件已提交（${stageLabel}）`,
          description: msgId
            ? `Provider Message ID: ${msgId}（服务商已受理投递，最终入箱取决于收件端策略）`
            : `已完成 ${res.sent_count} 个通知通道提交。`,
        });
      } else if (res.deduped_count > 0) {
        toast({
          tone: "info",
          title: "今日日报此前已提交外发",
          description: "为防止重复刷屏已幂等跳过；如需再次发送请点击「强制重发」。",
        });
      } else if (res.unconfigured_count > 0) {
        toast({
          tone: "warn",
          title: "邮件通道尚未配置（仅站内保留）",
          description: first?.delivery?.error_detail || "请先在服务端配置 Resend 或 SMTP 凭据。",
        });
      } else {
        toast({
          tone: "danger",
          title: `日报邮件外发未成功（${stageLabel}）`,
          description: first?.delivery?.error_detail || "请查看下方投递记录中的失败或退信原因。",
        });
      }
      await loadHistory(selectedDate);
    } catch (e) {
      toast({
        tone: "danger",
        title: "发送请求异常",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setSending(false);
    }
  };

  const handleTestSend = async () => {
    setTesting(true);
    try {
      const res = await testSendDailyReportEmail({ date: selectedDate || undefined });
      const first = res.results[0];
      const stageLabel = deliveryLabel(
        first?.delivery?.delivery_stage || first?.status || "",
        first?.delivery?.delivery_stage_label_zh,
      );
      if (res.sent_count > 0) {
        toast({
          tone: "success",
          title: `测试邮件已提交（${stageLabel}）`,
          description: first?.delivery?.provider_message_id
            ? `Provider Message ID: ${first.delivery.provider_message_id}，请检查授权收件箱或垃圾箱。`
            : "测试邮件已由邮件服务商受理，请检查收件箱。",
        });
      } else if (res.unconfigured_count > 0) {
        toast({
          tone: "warn",
          title: "未配置外部邮件服务",
          description: first?.delivery?.error_detail || "需在服务端配置 Resend 或 SMTP。",
        });
      } else {
        toast({
          tone: "danger",
          title: `测试邮件未成功（${stageLabel}）`,
          description: first?.delivery?.error_detail || "请查看投递记录排查。",
        });
      }
      if (selectedDate) {
        await loadHistory(selectedDate);
      } else {
        await loadHistory();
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

  const selectedHist = history.find((h) => h.date === selectedDate) || null;
  const deliveries: DailyReportDeliveryItem[] = detail?.deliveries || [];
  const selectedStage = selectedHist?.delivery_stage || selectedHist?.delivery_status || "GENERATED_ONLY";
  const hasFailedDelivery =
    ["FAILED", "BOUNCED", "TIMEOUT"].includes(selectedStage) ||
    selectedHist?.delivery_status === "FAILED" ||
    deliveries.some(
      (d) => d.kind !== "TEST" && (d.status === "FAILED" || ["BOUNCED", "TIMEOUT", "FAILED"].includes(d.delivery_stage || "")),
    );
  const isAlreadySent =
    selectedHist?.delivery_status === "SENT" ||
    ["PROVIDER_ACCEPTED", "DELIVERED"].includes(selectedStage);

  return (
    <div className="space-y-3">
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Mail className="h-4 w-4 text-accent" aria-hidden />
              <span>每日投研日报与邮件投递中心</span>
              {selectedHist ? (
                <Pill tone={deliveryTone(selectedStage)}>
                  {deliveryLabel(selectedStage, selectedHist.delivery_stage_label_zh)}
                </Pill>
              ) : null}
            </span>
          }
          description="严格区分「仅站内生成」与「外部邮件投递（排队中 / 服务商已受理 / 已送达 / 退信 / 超时）」；非交易日或行情中断绝不伪造正常信号。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleGenerate}
                loading={generating}
                icon={<Sparkles className="h-3.5 w-3.5" />}
              >
                仅站内生成（不外发）
              </Button>
              {selectedDate ? (
                <Button
                  size="sm"
                  variant={hasFailedDelivery ? "primary" : "secondary"}
                  onClick={() => handleSendOrResend(isAlreadySent)}
                  loading={sending}
                  icon={<RefreshCw className="h-3.5 w-3.5" />}
                >
                  {hasFailedDelivery
                    ? "补发失败邮件"
                    : isAlreadySent
                      ? "强制重发至邮箱"
                      : "发送至授权邮箱"}
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="ghost"
                onClick={handleTestSend}
                loading={testing}
                icon={<Send className="h-3.5 w-3.5" />}
              >
                发送连通测试
              </Button>
            </div>
          }
        />

        {histLoading ? (
          <LoadingBlock label="正在加载历史投研日报与发送状态…" rows={4} />
        ) : histError ? (
          <ErrorBlock title="日报中心加载失败" message={histError} onRetry={() => loadHistory()} />
        ) : history.length === 0 ? (
          <EmptyBlock
            title="尚未生成任何投研日报"
            description="点击「仅站内生成（不外发）」，系统将按最新跨市场交易日历与实测数据生成十节投研日报及手机端 HTML 预览，不会擅自发送外部邮件。"
            action={
              <Button size="sm" variant="primary" onClick={handleGenerate} loading={generating}>
                立即站内生成今日日报
              </Button>
            }
          />
        ) : (
          <div className="grid gap-4 p-4 lg:grid-cols-[260px_minmax(0,1fr)]">
            {/* History Date Rail */}
            <div className="space-y-2 border-b border-line pb-3 lg:border-b-0 lg:border-r lg:pb-0 lg:pr-4">
              <div className="flex items-center justify-between text-micro font-medium text-inkSoft">
                <span>历史日报归档（{history.length}）</span>
                <Clock className="h-3.5 w-3.5 text-muted" aria-hidden />
              </div>
              <div className="max-h-[540px] space-y-1.5 overflow-y-auto pr-0.5">
                {history.map((item) => {
                  const active = item.date === selectedDate;
                  const itemStage = item.delivery_stage || item.delivery_status;
                  return (
                    <button
                      key={item.date}
                      type="button"
                      onClick={() => handleSelectDate(item.date)}
                      className={`w-full rounded-control border px-2.5 py-2 text-left transition-colors ${
                        active
                          ? "border-accent bg-accent/10"
                          : "border-line bg-surface/50 hover:border-lineStrong"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="num text-label font-semibold text-ink">{item.date}</span>
                        <Badge tone={deliveryTone(itemStage)}>
                          {deliveryLabel(itemStage, item.delivery_stage_label_zh)}
                        </Badge>
                      </div>
                      {item.headline ? (
                        <p className="mt-1 line-clamp-2 text-nano text-muted">{item.headline}</p>
                      ) : null}
                      <div className="num mt-1.5 flex items-center gap-2 text-nano text-inkSoft">
                        <span>L1 {item.l1_count}</span>
                        <span>·</span>
                        <span>重点 {item.focus_picks_count}</span>
                        <span>·</span>
                        <span>L3 {item.l3_count}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Selected Report Content + Delivery Ledger */}
            <div className="min-w-0 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  {detail?.date ? <Badge tone="neutral">{detail.date} BJT</Badge> : null}
                  {detail?.calendar_mode === "weekday_fallback" ? (
                    <Badge tone="caution">日历降级（工作日规则）</Badge>
                  ) : null}
                  {detail?.generated_at ? (
                    <span className="text-nano text-muted">
                      生成于 {formatDateTime(detail.generated_at)}
                    </span>
                  ) : null}
                </div>
                <SegmentedTabs<"markdown" | "email">
                  ariaLabel="切换网页结构化视图与手机邮件 HTML 预览"
                  size="sm"
                  value={viewMode}
                  onChange={setViewMode}
                  items={[
                    { id: "markdown", label: "网页结构化阅读" },
                    { id: "email", label: "手机邮件预览" },
                  ]}
                />
              </div>

              {/* Delivery Audit Strip */}
              <div className="rounded-control border border-line bg-surface/60 p-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                    <CheckCircle2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                    本期邮件投递全链路审计（{deliveries.length} 条记录）
                  </span>
                  {hasFailedDelivery ? (
                    <span className="flex items-center gap-1 text-nano text-negative">
                      <AlertTriangle className="h-3 w-3" aria-hidden />
                      存在退信/超时/失败投递，可点击右上角「补发失败邮件」
                    </span>
                  ) : null}
                </div>
                {deliveries.length === 0 ? (
                  <p className="text-micro text-muted">
                    当前处于「仅站内生成」状态，尚未向外发通道提交。定时任务每日 08:00 BJT 自动投递，或可点击右上角「发送至授权邮箱」。
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {deliveries.slice(0, 6).map((d) => {
                      const st = d.delivery_stage || d.status;
                      return (
                        <div
                          key={d.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-line/70 bg-card px-2.5 py-1.5 text-nano"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge tone={deliveryTone(st)}>
                              {deliveryLabel(st, d.delivery_stage_label_zh)}
                            </Badge>
                            <span className="font-medium text-ink">{kindLabel(d.kind)}</span>
                            <span className="text-muted">
                              {d.provider || d.channel}
                              {d.recipients_masked ? ` → ${d.recipients_masked}` : ""}
                            </span>
                          </div>
                          <div className="num flex flex-wrap items-center gap-2 text-muted">
                            {d.provider_message_id ? (
                              <span title={d.provider_message_id}>
                                回执 ID: {d.provider_message_id.slice(0, 14)}…
                              </span>
                            ) : null}
                            <span>尝试 {d.attempts} 次</span>
                            {d.latency_ms != null ? <span>{Math.round(d.latency_ms)} ms</span> : null}
                            {d.sent_at ? <span>{formatDateTime(d.sent_at)}</span> : null}
                          </div>
                          {d.error_detail ? (
                            <div className="w-full text-nano text-negative">
                              原因详情：{d.error_detail}
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {detailLoading ? (
                <LoadingBlock label="正在加载日报正文…" rows={5} />
              ) : detailError ? (
                <ErrorBlock
                  title="日报详情读取失败"
                  message={detailError}
                  onRetry={() => selectedDate && loadDetail(selectedDate)}
                />
              ) : detail ? (
                viewMode === "email" ? (
                  detail.html ? (
                    <div className="space-y-2">
                      <Notice tone="info">
                        <span className="inline-flex items-center gap-1.5">
                          <Smartphone className="h-3.5 w-3.5" aria-hidden />
                          下方为发往授权邮箱的移动端内联 CSS HTML 邮件沙箱预览（禁止脚本执行）。
                        </span>
                      </Notice>
                      <div className="flex justify-center rounded-control border border-line bg-surface p-3">
                        <iframe
                          title={`QuantPilot 每日投研邮件预览 ${detail.date}`}
                          srcDoc={detail.html}
                          sandbox=""
                          style={{ backgroundColor: "#ffffff" }}
                          className="h-[680px] w-full max-w-[660px] rounded-lg border border-line"
                        />
                      </div>
                    </div>
                  ) : (
                    <Notice tone="warn">该历史快照为旧版本生成，暂无 HTML 邮件正文，请重新站内生成今日日报。</Notice>
                  )
                ) : (
                  <div className="rounded-control border border-line bg-card px-4 py-3">
                    <div className="mb-2 flex items-center gap-1.5 text-micro text-muted">
                      <FileText className="h-3.5 w-3.5" aria-hidden />
                      结构化 Markdown 全文（每条判断均附数据来源、时间、依据、风险与失效条件）
                    </div>
                    <BriefMarkdown markdown={detail.markdown} />
                  </div>
                )
              ) : null}
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

function PublicShadowDailyBriefPanel() {
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;
  const [brief, setBrief] = useState<EngineShadowDailyBriefResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [sendingEmail, setSendingEmail] = useState(false);
  const [viewMode, setViewMode] = useState<"markdown" | "email">("markdown");

  const loadBrief = useCallback(async (force = false) => {
    if (force) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const res = await fetchShadowDailyBrief(force);
      setBrief(res);
      if (force) {
        toast({
          tone: "success",
          title: "今日实战早晚报已刷新",
          description: res.stance_label_zh,
        });
      }
    } catch (e) {
      setError((e as ApiError).message || "读取实战早晚报失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [toast]);

  useEffect(() => {
    void loadBrief(false);
  }, [loadBrief]);

  const handleSendToEmail = async () => {
    if (!canMutate) return;
    setSendingEmail(true);
    try {
      const res = await generateOrSendShadowDailyBrief({
        force_refresh: true,
        send_email: true,
        force_email: true,
      });
      setBrief(res);
      const deliv = res.email_delivery || {};
      const stageMeta = labelDeliveryStageZh(deliv.status || (deliv.ok ? "SENT" : "NOT_CONFIGURED"));
      toast({
        tone: deliv.ok ? "success" : "warn",
        title: deliv.ok ? `早晚报外发状态：${stageMeta.label}` : `早晚报已站内生成（${stageMeta.label}）`,
        description:
          deliv.message_plain_zh ||
          stageMeta.desc,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "发送早晚报邮件失败",
        description: (e as ApiError).message || "请稍后重试。",
      });
    } finally {
      setSendingEmail(false);
    }
  };

  if (loading && !brief) {
    return (
      <Card>
        <LoadingBlock label="正在生成跨市场模拟盘今日实战早晚报…" rows={4} />
      </Card>
    );
  }

  if (error && !brief) {
    return (
      <Card>
        <ErrorBlock title="实战早晚报加载失败" message={error} onRetry={() => void loadBrief(true)} />
      </Card>
    );
  }

  if (!brief) return null;

  const stanceTone =
    brief.stance === "OFFENSIVE"
      ? "positive"
      : brief.stance === "DEFENSIVE"
        ? "caution"
        : "accent";
  // 真实字段优先：后端没给的数字一律显示「—」，绝不用常量冒充资产规模/组合数量。
  const fs = brief.fleet_summary || {};
  const fleetRunning = numOrNull(fs.running_count);
  const fleetTotal = numOrNull(fs.fleet_count);
  const equityCny = numOrNull(fs.total_equity_cny);
  const equityUsd = numOrNull(fs.total_equity_usd);
  const fleetReturnPct = numOrNull(fs.total_return_pct);
  const fleetWorstDd = numOrNull(fs.worst_drawdown_pct);
  const fleetTrades = numOrNull(fs.total_virtual_trades);
  const delivRaw = brief.email_delivery?.status || "NOT_CONFIGURED";
  const delivStage = labelDeliveryStageZh(delivRaw);

  return (
    <div className="space-y-3" data-testid="shadow-daily-brief-panel">
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Mail className="h-4 w-4 text-accent" aria-hidden />
              <span>今日实战早晚报 · 模拟交易（影子盘）与精选机会</span>
              <Pill tone={stanceTone}>{brief.stance_label_zh}</Pill>
              <Pill tone={delivStage.tone}>{delivStage.label}</Pill>
              <Badge tone="neutral">{brief.date_bjt} 北京时间</Badge>
            </span>
          }
          description="每天早上 08:00 站内自动汇总跨市场模拟盘、多策略共识与高分观察标的；弱势市况直说「管住手」。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                loading={refreshing}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void loadBrief(true)}
              >
                刷新早晚报
              </Button>
              {canMutate ? (
                <Button
                  size="sm"
                  variant="primary"
                  loading={sendingEmail}
                  icon={<Send className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void handleSendToEmail()}
                >
                  发送早晚报至邮箱
                </Button>
              ) : (
                <Button size="sm" variant="secondary" href="/login?next=/signals?tab=brief">
                  管理员登录配置外发
                </Button>
              )}
            </div>
          }
        />

        <div className="space-y-4 p-4">
          {delivRaw === "NOT_CONFIGURED" || delivRaw === "UNCONFIGURED" || !brief.email_delivery?.ok ? (
            <Notice tone="info" title={`外发通道状态：${delivStage.label}`}>
              <span className="text-micro">
                当前以「站内生成」模式展示，每日早晚报可直接在页面内阅读；如需开启云端邮件外发，请由管理员在「系统设置 → 服务接入」配置发信密钥，并在「邮件与提醒」设置推送策略。
              </span>
            </Notice>
          ) : null}

          <Notice
            tone={brief.stance === "DEFENSIVE" ? "warn" : "info"}
            title={`今日行动定调：${brief.stance_label_zh}`}
          >
            <span className="text-micro">{brief.action_guide_zh}</span>
          </Notice>

          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">运行中跨市场模拟组合</div>
              <div className="num mt-1 text-title font-bold text-ink">
                {fleetRunning !== null && fleetTotal !== null ? fleetRunning + "/" + fleetTotal + " 套" : "—"}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                {fleetRunning !== null && fleetTotal !== null ? "后端返回的真实组合计数" : "后端未返回组合计数"}
              </div>
            </div>
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">模拟总资产（人民币 / 美元）</div>
              <div className="num mt-1 text-body font-bold text-ink">
                {equityCny !== null ? fmtPrivateMoney(equityCny, 0, "CNY", privacyMasked) : "—"}
              </div>
              <div className="num mt-0.5 text-nano text-muted">
                {equityUsd !== null
                  ? "约 " + fmtPrivateMoney(equityUsd, 0, "USD", privacyMasked)
                  : "美元口径未返回"}
              </div>
            </div>
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">累计模拟收益 / 单策略最深回撤</div>
              <div
                className={clsx(
                  "num mt-1 text-title font-bold",
                  fleetReturnPct === null ? "text-muted" : fleetReturnPct >= 0 ? "text-up" : "text-down",
                )}
              >
                {fleetReturnPct === null
                  ? "—"
                  : (fleetReturnPct >= 0 ? "+" : "") + fleetReturnPct.toFixed(2) + "%"}
              </div>
              <div className="num mt-0.5 text-nano text-muted">
                {fleetWorstDd === null ? "最深回撤未返回" : "单策略最深回撤 -" + Math.abs(fleetWorstDd).toFixed(1) + "%"}
                {" · "}
                {fleetTrades === null ? "成交笔数未返回" : "模拟成交 " + fleetTrades + " 笔"}
              </div>
            </div>
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">今日焦点 / 风控信号</div>
              <div className="num mt-1 text-title font-bold text-ink">
                {brief.consensus_picks.length + brief.top_opportunities.length} 项焦点
              </div>
              <div className="num mt-0.5 text-nano text-muted">
                风控止损/锁利 {brief.risk_exits.length} 条
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <SegmentedTabs<"markdown" | "email">
              ariaLabel="切换实战早晚报展示形式"
              size="sm"
              value={viewMode}
              onChange={setViewMode}
              items={[
                { id: "markdown", label: "站内大白话研读" },
                { id: "email", label: "手机邮件预览" },
              ]}
            />
            <span className="text-nano text-muted">
              生成时间：{formatDateTime(brief.generated_at)}
            </span>
          </div>

          {viewMode === "email" ? (
            <div className="space-y-2">
              <Notice tone="info">
                <span className="inline-flex items-center gap-1.5 text-micro">
                  <Smartphone className="h-3.5 w-3.5" aria-hidden />
                  下方为每天早上 8:00 发往收件箱的手机端邮件预览。
                </span>
              </Notice>
              <div className="flex justify-center rounded-control border border-line bg-surface p-3">
                <iframe
                  title={`QuantPilot 实战早晚报预览 ${brief.date_bjt}`}
                  srcDoc={brief.email_html}
                  sandbox=""
                  style={{ backgroundColor: "#ffffff" }}
                  className="h-[560px] w-full max-w-[660px] rounded-lg border border-line"
                />
              </div>
            </div>
          ) : (
            <div className="rounded-control border border-line bg-card px-4 py-3">
              <BriefMarkdown markdown={brief.markdown} />
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
