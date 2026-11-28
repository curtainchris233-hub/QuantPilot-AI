"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Check,
  Copy,
  KeyRound,
  Lock,
  RefreshCw,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Webhook,
} from "lucide-react";
import {
  ApiError,
  fetchWebhookEvents,
  saveWebhookSecret,
  simulateTradingViewWebhook,
  type TradePlan,
  type TradingViewWebhookEventItem,
  type WebhookEventsListResponse,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  fmtMoney,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { Collapsible, InfoTip, useToast } from "@/components/motion";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";

const SIM_PRESETS = [
  {
    id: "nvda_go",
    label: "NASDAQ:NVDA · 多头突破",
    payload: {
      symbol: "NASDAQ:NVDA",
      interval: "4h",
      signal_type: "PINE_ENTRY_BREAKOUT",
      direction: "LONG",
      p_win: 0.64,
      note: "Pine v6 四小时中枢突破模拟",
    },
  },
  {
    id: "hk700_go",
    label: "HKEX:700 · 港股三买",
    payload: {
      symbol: "HKEX:700",
      interval: "1d",
      signal_type: "PINE_ENTRY_BREAKOUT",
      direction: "LONG",
      p_win: 0.63,
      note: "Pine v6 港股日线回踩确认模拟",
    },
  },
  {
    id: "sh600519_go",
    label: "SSE:600519 · A股突破",
    payload: {
      symbol: "SSE:600519",
      interval: "1d",
      signal_type: "PINE_ENTRY_BREAKOUT",
      direction: "LONG",
      p_win: 0.65,
      note: "Pine v6 A股百股整手联审模拟",
    },
  },
  {
    id: "btc_nogo",
    label: "BINANCE:BTCUSDT · 低盈亏比拦截测试",
    payload: {
      symbol: "BINANCE:BTCUSDT",
      interval: "1h",
      signal_type: "PINE_ENTRY_BREAKOUT",
      direction: "LONG",
      price: 90000,
      stop_loss: 84000,
      target_1: 90600,
      p_win: 0.42,
      note: "测试 18 条交易法则负期望 EV 硬拦截",
    },
  },
] as const;

function verdictTone(verdict: string): "positive" | "caution" | "negative" | "neutral" {
  if (verdict === "GO") return "positive";
  if (verdict === "GO_SMALLER") return "caution";
  if (verdict === "NO_GO") return "negative";
  return "neutral";
}

function verdictLabel(verdict: string): string {
  if (verdict === "GO") return "GO · 三闸放行";
  if (verdict === "GO_SMALLER") return "GO SMALLER · 缩仓放行";
  if (verdict === "NO_GO") return "NO-GO · 风控拦截";
  return verdict;
}

export function PineWebhookBridgeCard({
  onOpenTradePlan,
  onLedgerUpdated,
}: {
  onOpenTradePlan?: (plan: TradePlan) => void;
  onLedgerUpdated?: () => void;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate } = useViewer();
  const [data, setData] = useState<WebhookEventsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const [configOpen, setConfigOpen] = useState(false);
  const [customSecret, setCustomSecret] = useState("");
  const [savingSecret, setSavingSecret] = useState(false);
  const [generatedOnce, setGeneratedOnce] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [presetId, setPresetId] = useState<string>(SIM_PRESETS[0].id);
  const [simulating, setSimulating] = useState(false);

  const loadEvents = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setErrMsg(null);
    try {
      const res = await fetchWebhookEvents(20);
      setData(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "加载 TradingView Webhook 审计流失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadEvents(false);
  }, [loadEvents]);

  const webhookUrl = useMemo(() => {
    const path = data?.bridge.endpoint_path || "/api/qp/signals/webhook/tradingview";
    if (typeof window !== "undefined" && window.location?.origin) {
      return `${window.location.origin}${path}`;
    }
    return `https://<您的部署域名>${path}`;
  }, [data]);

  const copyText = async (val: string, key: string) => {
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
    } catch {
      toast({ tone: "danger", title: "复制失败", description: "当前浏览器剪贴板权限受限。" });
    }
  };

  const handleAutoGenerateSecret = async () => {
    if (!canAccessPrivate) {
      router.push("/login?next=%2Fsignals%3Ftab%3Dalerts%26sub%3Drules");
      return;
    }
    setSavingSecret(true);
    try {
      const res = await saveWebhookSecret({ auto_generate: true });
      setGeneratedOnce(res.generated_secret_once || null);
      await loadEvents(true);
      toast({
        tone: "success",
        title: "已生成并加密保存 TradingView Webhook 密钥",
        description: "请立即复制一次性展示的新密钥填入 TradingView 警报 JSON。",
      });
    } catch (err) {
      const e = err as ApiError;
      toast({ tone: "danger", title: "生成密钥失败", description: e.message });
    } finally {
      setSavingSecret(false);
    }
  };

  const handleSaveCustomSecret = async () => {
    if (!canAccessPrivate) {
      router.push("/login?next=%2Fsignals%3Ftab%3Dalerts%26sub%3Drules");
      return;
    }
    if (customSecret.trim().length < 12) {
      toast({ tone: "warn", title: "密钥过短", description: "自定义 Webhook 密钥至少需 12 位字符。" });
      return;
    }
    setSavingSecret(true);
    try {
      await saveWebhookSecret({ webhook_secret: customSecret.trim() });
      setCustomSecret("");
      setGeneratedOnce(null);
      await loadEvents(true);
      toast({ tone: "success", title: "自定义 Webhook 密钥已通过 Fernet 加密保存" });
    } catch (err) {
      const e = err as ApiError;
      toast({ tone: "danger", title: "保存密钥失败", description: e.message });
    } finally {
      setSavingSecret(false);
    }
  };

  const handleSimulate = async () => {
    if (!canAccessPrivate) {
      router.push("/login?next=%2Fsignals%3Ftab%3Dalerts%26sub%3Drules");
      return;
    }
    const preset = SIM_PRESETS.find((p) => p.id === presetId) || SIM_PRESETS[0];
    setSimulating(true);
    try {
      const res = await simulateTradingViewWebhook({ ...preset.payload });
      await loadEvents(true);
      onLedgerUpdated?.();
      const ev = res.event;
      toast({
        tone: ev.verdict === "NO_GO" ? "warn" : "success",
        title: `模拟接收 ${ev.raw_symbol} → ${ev.symbol}（${ev.verdict}）`,
        description:
          ev.verdict === "NO_GO"
            ? ev.blocking_reasons[0] || "已被三闸硬风控拦截，未生成待审批单。"
            : "已通过三闸联审并进入人工待复核队列（未自动成交），可点击「复核计划下单」。",
      });
    } catch (err) {
      const e = err as ApiError;
      toast({ tone: "danger", title: "本地模拟发送失败", description: e.message });
    } finally {
      setSimulating(false);
    }
  };

  return (
    <Card>
      <CardHeader
        className={CARD_HEAD}
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Webhook className="h-4 w-4 text-accent" aria-hidden />
            <span>TradingView Pine v6 双向告警接入与三闸联审</span>
            <InfoTip text="接收 TradingView Pine v6 指标触发的 JSON Webhook，自动归一跨市场代码（NASDAQ / HKEX / SSE / BINANCE），执行 hmac.compare_digest 验签后串联 RiskGuard → AI Veto → 18 条交易法则；100% 强制人工确认，绝不盲目自动打单。" />
          </span>
        }
        description="外部盯盘信号自动归一并执行三道风控闸门联审，合格信号进入人工待复核队列并同步记入信号战绩账本。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone="accent">
              <ShieldCheck className="mr-1 inline h-3 w-3" aria-hidden />
              强制人工确认
            </Pill>
            {data ? (
              <Pill tone={data.bridge.configured ? "positive" : "neutral"}>
                {data.bridge.configured
                  ? `密钥已就绪 (${data.bridge.secret_masked || "已掩码"})`
                  : "外部密钥未配 · 本地模拟可用"}
              </Pill>
            ) : null}
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setConfigOpen((v) => !v)}
              icon={<SlidersHorizontal className="h-3.5 w-3.5" />}
            >
              {configOpen ? "收起接入说明" : canAccessPrivate ? "接入地址与密钥" : "接入架构说明"}
            </Button>
          </div>
        }
      />

      <div className="space-y-3 border-t border-line px-4 py-3.5">
        {/* Collapsible Secret & Endpoint Configuration Drawer */}
        <Collapsible open={configOpen}>
          <div className="mb-3 space-y-3 rounded-subcard border border-line/80 bg-panelAlt/70 p-3.5">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 flex-1">
                <div className="text-nano font-medium text-muted">
                  TradingView Webhook 接收地址（BFF 限流 + 常量时间 HMAC 校验）
                </div>
                <div className="mt-0.5 truncate font-mono text-micro text-ink">{webhookUrl}</div>
              </div>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => copyText(webhookUrl, "endpoint")}
                icon={
                  copiedKey === "endpoint" ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )
                }
              >
                {copiedKey === "endpoint" ? "已复制 URL" : "复制接收地址"}
              </Button>
            </div>

            {generatedOnce ? (
              <Notice tone="warn">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0 flex-1 text-micro">
                    <strong>请立即复制新生成的 Webhook 密钥（仅本次明文展示）：</strong>{" "}
                    <code className="rounded bg-surfaceMuted px-1.5 py-0.5 font-mono text-ink">
                      {generatedOnce}
                    </code>
                  </div>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => copyText(generatedOnce, "once_secret")}
                    icon={
                      copiedKey === "once_secret" ? (
                        <Check className="h-3.5 w-3.5" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )
                    }
                  >
                    {copiedKey === "once_secret" ? "已复制密钥" : "复制密钥"}
                  </Button>
                </div>
              </Notice>
            ) : null}

            {canAccessPrivate ? (
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <input
                  type="password"
                  value={customSecret}
                  onChange={(e) => setCustomSecret(e.target.value)}
                  placeholder="输入至少 12 位自定义密钥，或点击右侧一键生成随机密钥…"
                  aria-label="自定义 TradingView Webhook 密钥"
                  className="h-8 flex-1 rounded-control border border-line bg-panel px-2.5 text-micro text-ink placeholder:text-muted focus:border-accent focus:outline-none"
                />
                <div className="flex shrink-0 items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={savingSecret}
                    disabled={!customSecret.trim()}
                    onClick={handleSaveCustomSecret}
                  >
                    保存自定义密钥
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={savingSecret}
                    onClick={handleAutoGenerateSecret}
                    icon={<KeyRound className="h-3.5 w-3.5" />}
                  >
                    一键生成高强度密钥
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro text-muted">
                <span>Webhook HMAC 密钥轮换与本地模拟投递仅向管理员开放。</span>
                <Button
                  size="sm"
                  variant="secondary"
                  href="/login?next=%2Fsignals%3Ftab%3Dalerts%26sub%3Drules"
                  icon={<Lock className="h-3.5 w-3.5" />}
                >
                  管理员登录管理密钥
                </Button>
              </div>
            )}
          </div>
        </Collapsible>

        {/* Zero-Config 1-Click Local Simulation Bar */}
        <div className="flex flex-col gap-2 rounded-subcard border border-line/70 bg-panelAlt/55 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-micro font-semibold text-ink">本地零配置闭环演练：</span>
            <select
              aria-label="选择模拟 TradingView 告警预设"
              value={presetId}
              onChange={(e) => setPresetId(e.target.value)}
              className="h-8 rounded-control border border-line bg-panel px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            >
              {SIM_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => loadEvents(true)}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              刷新
            </Button>
            {canAccessPrivate ? (
              <Button
                size="sm"
                variant="primary"
                loading={simulating}
                onClick={handleSimulate}
                icon={<Send className="h-3.5 w-3.5" />}
              >
                模拟发送 TradingView 告警
              </Button>
            ) : (
              <Button
                size="sm"
                variant="secondary"
                href="/login?next=%2Fsignals%3Ftab%3Dalerts%26sub%3Drules"
                icon={<Lock className="h-3.5 w-3.5" />}
              >
                登录体验三闸联审推演
              </Button>
            )}
          </div>
        </div>

        {/* Summary KPI Strip */}
        {data ? (
          <div className="num grid grid-cols-2 gap-2 text-micro sm:grid-cols-4">
            <div className="rounded-control border border-line/70 bg-panelAlt/45 px-3 py-2">
              <div className="text-nano text-muted">累计接收告警</div>
              <div className="text-body font-semibold text-ink">{data.summary.total}</div>
            </div>
            <div className="rounded-control border border-line/70 bg-panelAlt/45 px-3 py-2">
              <div className="text-nano text-muted">GO 全仓标准放行</div>
              <div className="text-body font-semibold text-positive">{data.summary.go_count}</div>
            </div>
            <div className="rounded-control border border-line/70 bg-panelAlt/45 px-3 py-2">
              <div className="text-nano text-muted">GO SMALLER 审慎缩仓</div>
              <div className="text-body font-semibold text-caution">
                {data.summary.go_smaller_count}
              </div>
            </div>
            <div className="rounded-control border border-line/70 bg-panelAlt/45 px-3 py-2">
              <div className="text-nano text-muted">NO-GO 三闸硬拦截</div>
              <div className="text-body font-semibold text-negative">
                {data.summary.no_go_count}
              </div>
            </div>
          </div>
        ) : null}

        {/* Audited Event List */}
        {loading ? (
          <LoadingBlock label="正在读取 TradingView 外部告警审计流…" rows={3} />
        ) : errMsg ? (
          <ErrorBlock
            title="外部告警审计流读取失败"
            message={errMsg}
            onRetry={() => loadEvents(false)}
          />
        ) : !data || data.items.length === 0 ? (
          <EmptyBlock
            title="暂未收到外部或模拟 TradingView Pine 告警"
            description="可在缠论工作台导出带 Webhook 的 Pine v6 脚本，或登录后点击上方「模拟发送 TradingView 告警」体验三闸风控联审与人工复核下单。"
          />
        ) : (
          <ul className="divide-y divide-line/70 rounded-subcard border border-line/70">
            {data.items.map((ev: TradingViewWebhookEventItem) => {
              const ccy = inferCurrencyFromSymbol(ev.symbol);
              const canReview =
                canAccessPrivate &&
                ev.verdict !== "NO_GO" &&
                ev.trade_plan &&
                ev.trade_plan.status === "PENDING" &&
                Boolean(onOpenTradePlan);
              return (
                <li
                  key={ev.id}
                  className="flex flex-col gap-2.5 px-3.5 py-3 transition-colors duration-fast hover:bg-accent/[0.03] sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Pill tone={verdictTone(ev.verdict)}>{verdictLabel(ev.verdict)}</Pill>
                      <Link
                        href={`/stock/${encodeURIComponent(ev.symbol)}`}
                        className="num text-body font-bold text-ink hover:text-accentStrong"
                      >
                        {ev.symbol}
                      </Link>
                      {ev.raw_symbol !== ev.symbol ? (
                        <span className="font-mono text-nano text-muted">
                          ({ev.raw_symbol} 归一)
                        </span>
                      ) : null}
                      <Pill tone="neutral">{ev.interval}</Pill>
                      <span className="text-nano text-muted">
                        {ev.source_mode === "LOCAL_SIMULATION" ? "本地演练" : "外部 Webhook"} ·{" "}
                        {formatDateTime(ev.received_at) || "刚刚"}
                      </span>
                    </div>

                    <div className="num flex flex-wrap items-center gap-x-3 gap-y-0.5 text-micro text-inkSoft">
                      <span>
                        触发价 <strong className="text-ink">{fmtMoney(ev.trigger_price, 2, ccy)}</strong>
                      </span>
                      {ev.stop_loss_price != null ? (
                        <span>
                          止损{" "}
                          <strong className="text-negative">
                            {fmtMoney(ev.stop_loss_price, 2, ccy)}
                          </strong>
                        </span>
                      ) : null}
                      {ev.target_1_price != null ? (
                        <span>
                          T1{" "}
                          <strong className="text-positive">
                            {fmtMoney(ev.target_1_price, 2, ccy)}
                          </strong>
                        </span>
                      ) : null}
                      {ev.laws?.ev_r != null ? (
                        <span>
                          扣费期望{" "}
                          <strong
                            className={ev.laws.ev_r > 0 ? "text-positive" : "text-negative"}
                          >
                            {ev.laws.ev_r >= 0 ? `+${ev.laws.ev_r.toFixed(2)}R` : `${ev.laws.ev_r.toFixed(2)}R`}
                          </strong>
                        </span>
                      ) : null}
                    </div>

                    {/* 3-Gate Breakdown */}
                    <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
                      <span>
                        闸门 1 RiskGuard:{" "}
                        <strong className="text-inkSoft">
                          {ev.risk_guard?.verdict || "—"}
                        </strong>
                      </span>
                      <span>·</span>
                      <span>
                        闸门 2 AI Veto:{" "}
                        <strong className="text-inkSoft">{ev.veto?.decision || "—"}</strong>
                      </span>
                      <span>·</span>
                      <span>
                        闸门 3 18法则:{" "}
                        <strong className="text-inkSoft">
                          {ev.laws?.verdict || "—"}
                          {ev.laws?.size_factor != null && ev.laws.verdict === "GO_SMALLER"
                            ? ` (${ev.laws.size_factor.toFixed(2)}x)`
                            : ""}
                        </strong>
                      </span>
                    </div>

                    {ev.blocking_reasons.length > 0 ? (
                      <div className="rounded-control border border-negative/25 bg-negativeSoft/45 px-2.5 py-1 text-nano text-negative">
                        拦截原因：{ev.blocking_reasons.join("；")}
                      </div>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button
                      href={`/trend?symbol=${encodeURIComponent(ev.symbol)}`}
                      size="sm"
                      variant="secondary"
                    >
                      缠论结构
                    </Button>
                    {canReview && ev.trade_plan ? (
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => onOpenTradePlan?.(ev.trade_plan!)}
                      >
                        复核计划下单
                      </Button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Card>
  );
}
