"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  FileText,
  Mail,
  RefreshCw,
  Send,
  Smartphone,
  Sparkles,
  AlertTriangle,
} from "lucide-react";
import {
  ApiError,
  fetchDailyReportDetail,
  fetchDailyReportHistory,
  generateDailyReportNow,
  sendDailyReportEmail,
  testSendDailyReportEmail,
  type DailyReportDeliveryItem,
  type DailyReportDetailResponse,
  type DailyReportHistoryItem,
} from "@/lib/api";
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
  formatDateTime,
} from "@/components/ui";
import { useToast } from "@/components/motion";

const CARD_HEAD = "border-b border-line";

function deliveryTone(status: string): "positive" | "negative" | "caution" | "neutral" {
  switch (status) {
    case "SENT":
      return "positive";
    case "FAILED":
      return "negative";
    case "NOT_CONFIGURED":
    case "PENDING":
      return "caution";
    default:
      return "neutral";
  }
}

function deliveryLabel(status: string): string {
  switch (status) {
    case "SENT":
      return "邮件已送达";
    case "FAILED":
      return "发送失败";
    case "PENDING":
      return "发送中";
    case "NOT_CONFIGURED":
      return "未配置通道";
    case "NOT_SENT":
      return "未发送";
    default:
      return status;
  }
}

function kindLabel(kind: string): string {
  if (kind === "SCHEDULED") return "定时 08:00";
  if (kind === "TEST") return "测试邮件";
  return "手动/补发";
}

export function DailyReportCenter() {
  const { toast } = useToast();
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
    void loadHistory();
  }, [loadHistory]);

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
        title: "每日投研日报已生成",
        description: `已按北京时间 ${res.date} 更新跨市场投研日报与手机端 HTML 邮件模板。`,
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
      if (res.sent_count > 0) {
        toast({
          tone: "success",
          title: forceResend ? "已重新发送日报邮件" : "日报邮件已送达服务商",
          description: msgId
            ? `Provider Message ID: ${msgId}`
            : `已完成 ${res.sent_count} 个通道投递。`,
        });
      } else if (res.deduped_count > 0) {
        toast({
          tone: "info",
          title: "今日日报此前已送达",
          description: "为防止重复刷屏已跳过；如需再次发送请点击「强制重发」。",
        });
      } else if (res.unconfigured_count > 0) {
        toast({
          tone: "warn",
          title: "邮件通道尚未配置",
          description: first?.delivery?.error_detail || "请先在服务端 .env 配置 Resend 或 SMTP 凭据。",
        });
      } else {
        toast({
          tone: "danger",
          title: "日报邮件发送失败",
          description: first?.delivery?.error_detail || "请查看下方投递记录中的失败原因。",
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
      if (res.sent_count > 0) {
        toast({
          tone: "success",
          title: "测试邮件已发出",
          description: first?.delivery?.provider_message_id
            ? `已发送至配置邮箱（ID: ${first.delivery.provider_message_id}），请检查收件箱或垃圾箱。`
            : "测试邮件已提交至邮件服务商，请检查收件箱。",
        });
      } else if (res.unconfigured_count > 0) {
        toast({
          tone: "warn",
          title: "未配置邮件服务",
          description: first?.delivery?.error_detail || "需在服务端 .env 配置 Resend 或 SMTP。",
        });
      } else {
        toast({
          tone: "danger",
          title: "测试邮件发送失败",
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
  const hasFailedDelivery =
    selectedHist?.delivery_status === "FAILED" ||
    deliveries.some((d) => d.kind !== "TEST" && d.status === "FAILED");
  const isAlreadySent = selectedHist?.delivery_status === "SENT";

  return (
    <div className="space-y-3">
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Mail className="h-4 w-4 text-accent" aria-hidden />
              每日投研日报与邮件投递中心
              {selectedHist ? (
                <Pill tone={deliveryTone(selectedHist.delivery_status)}>
                  {deliveryLabel(selectedHist.delivery_status)}
                </Pill>
              ) : null}
            </span>
          }
          description="默认每日北京时间 08:00 自动生成并发送多市场（A股 / 港股 / 美股 / 加密）中文投研邮件，非交易日不重复包装旧行情。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleTestSend}
                loading={testing}
                icon={<Send className="h-3.5 w-3.5" />}
              >
                测试发送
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
                      ? "强制重发"
                      : "发送本期日报"}
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="primary"
                onClick={handleGenerate}
                loading={generating}
                icon={<Sparkles className="h-3.5 w-3.5" />}
              >
                生成今日日报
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
            description="点击「生成今日日报」，系统将按最新跨市场交易日历与实测数据生成十节投研日报及手机端邮件。"
            action={
              <Button size="sm" variant="primary" onClick={handleGenerate} loading={generating}>
                立即生成今日日报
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
                        <Badge tone={deliveryTone(item.delivery_status)}>
                          {deliveryLabel(item.delivery_status)}
                        </Badge>
                      </div>
                      {item.headline ? (
                        <p className="mt-1 line-clamp-2 text-nano text-muted">{item.headline}</p>
                      ) : null}
                      <div className="mt-1.5 flex items-center gap-2 text-nano text-inkSoft num">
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
                      更新于 {formatDateTime(detail.generated_at)}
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
                <div className="mb-2 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                    <CheckCircle2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                    本期邮件投递状态与审计记录（{deliveries.length} 条）
                  </span>
                  {hasFailedDelivery ? (
                    <span className="flex items-center gap-1 text-nano text-negative">
                      <AlertTriangle className="h-3 w-3" aria-hidden />
                      存在失败投递，可点击右上角「补发失败邮件」
                    </span>
                  ) : null}
                </div>
                {deliveries.length === 0 ? (
                  <p className="text-micro text-muted">
                    本期尚未触发邮件投递。每日 08:00 BJT 将由后台任务自动发送，或可点击右上角手动发送/测试发送。
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {deliveries.slice(0, 6).map((d) => (
                      <div
                        key={d.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded border border-line/70 bg-card px-2.5 py-1.5 text-nano"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone={deliveryTone(d.status)}>{deliveryLabel(d.status)}</Badge>
                          <span className="font-medium text-ink">{kindLabel(d.kind)}</span>
                          <span className="text-muted">
                            {d.provider || d.channel}
                            {d.recipients_masked ? ` → ${d.recipients_masked}` : ""}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-muted num">
                          {d.provider_message_id ? (
                            <span title={d.provider_message_id}>
                              ID: {d.provider_message_id.slice(0, 14)}…
                            </span>
                          ) : null}
                          <span>尝试 {d.attempts} 次</span>
                          {d.latency_ms != null ? <span>{Math.round(d.latency_ms)} ms</span> : null}
                          {d.sent_at ? <span>{formatDateTime(d.sent_at)}</span> : null}
                        </div>
                        {d.error_detail ? (
                          <div className="w-full text-nano text-negative">
                            失败原因：{d.error_detail}
                          </div>
                        ) : null}
                      </div>
                    ))}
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
                          下方为发往用户邮箱的真实移动端内联 CSS HTML 邮件预览（安全沙箱隔离，禁止脚本执行）。
                        </span>
                      </Notice>
                      <div className="flex justify-center rounded-control border border-line bg-surface p-3">
                        <iframe
                          title={`QuantPilot 每日投研邮件预览 ${detail.date}`}
                          srcDoc={detail.html}
                          sandbox=""
                          className="h-[680px] w-full max-w-[660px] rounded-lg border border-line bg-white"
                        />
                      </div>
                    </div>
                  ) : (
                    <Notice tone="warn">该历史快照为旧版本生成，暂无 HTML 邮件正文，请重新生成今日日报。</Notice>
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
