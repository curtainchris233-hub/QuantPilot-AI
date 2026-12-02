"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  ArrowRight,
  BellRing,
  KeyRound,
  Mail,
  Play,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Wallet,
} from "lucide-react";
import {
  ApiError,
  fetchShadowAutopilotStatus,
  runShadowAutopilot,
  saveResendVaultConfig,
  sendTestOpportunityEmail,
  triggerAutopilotCronTick,
  type EngineAutopilotStatusResponse,
  type EngineFormalSignalItem,
} from "@/lib/api";
import { readSavedBaseCurrency, saveBaseCurrency, type DisplayCurrency } from "@/lib/format";
import { useToast } from "@/components/motion";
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
  fmtMoney,
  type PillTone,
} from "@/components/ui";

type CockpitMode = "compact" | "full" | "email_only";

const ACTION_META: Record<string, { label: string; tone: PillTone }> = {
  ENTRY: { label: "新开仓买入", tone: "positive" },
  INCREASE: { label: "加仓增强", tone: "accent" },
  REDUCE: { label: "逢高减仓", tone: "caution" },
  EXIT: { label: "清仓退出", tone: "negative" },
  RISK_STOP: { label: "风控止损", tone: "negative" },
};

const DELIVERY_META: Record<string, { label: string; tone: PillTone }> = {
  SENT: { label: "邮件已发", tone: "positive" },
  FAILED: { label: "发信失败", tone: "negative" },
  SKIPPED: { label: "已跳过", tone: "neutral" },
  NOT_CONFIGURED: { label: "待配邮箱", tone: "neutral" },
};

function fmtPriceSimple(price?: number | null, market?: string | null) {
  if (price == null || !Number.isFinite(price)) return "—";
  const prefix = market === "CN" ? "¥" : market === "HK" ? "HK$" : "$";
  return `${prefix}${Math.abs(price) >= 1 ? price.toFixed(2) : price.toFixed(4)}`;
}

export function ShadowAutopilotCockpit({
  mode = "full",
  onAfterRun,
}: {
  mode?: CockpitMode;
  onAfterRun?: () => void;
}) {
  const { toast } = useToast();
  const [status, setStatus] = useState<EngineAutopilotStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [runningCycle, setRunningCycle] = useState(false);
  const [testEmailTo, setTestEmailTo] = useState("");
  const [sendingTest, setSendingTest] = useState(false);
  const [lastRunBanner, setLastRunBanner] = useState<string | null>(null);
  const [displayCcy, setDisplayCcy] = useState<"USD" | "CNY">("USD");

  // V7.0 Encrypted Resend Vault state
  const [vaultApiKey, setVaultApiKey] = useState("");
  const [vaultRecipient, setVaultRecipient] = useState("");
  const [vaultVerifyEmail, setVaultVerifyEmail] = useState("");
  const [savingVault, setSavingVault] = useState(false);
  const [vaultFeedback, setVaultFeedback] = useState<string | null>(null);

  const autoCatchupAttemptedRef = useRef(false);

  useEffect(() => {
    const saved = readSavedBaseCurrency("USD");
    if (saved === "CNY" || saved === "USD") {
      setDisplayCcy(saved);
    }
  }, []);

  const toggleCurrency = (next: "USD" | "CNY") => {
    setDisplayCcy(next);
    saveBaseCurrency(next as DisplayCurrency);
  };

  const loadStatus = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const res = await fetchShadowAutopilotStatus();
      setStatus(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "暂未能读取自动影子盘状态");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  // V7.0 Silent 7x24 browser-visit auto-catchup (`if_stale` > 6h)
  useEffect(() => {
    if (mode === "email_only" || !status || autoCatchupAttemptedRef.current) return;
    const lastIso = status.last_evaluated_at;
    let isStale = !lastIso;
    if (lastIso) {
      const parsed = Date.parse(lastIso);
      if (Number.isFinite(parsed) && Date.now() - parsed > 6 * 3600 * 1000) {
        isStale = true;
      }
    }
    if (!isStale) return;
    autoCatchupAttemptedRef.current = true;
    void triggerAutopilotCronTick({
      mode: "if_stale",
      max_age_minutes: 360,
      dispatch_email: true,
    })
      .then((tick) => {
        if (!tick.skipped_fresh && tick.status) {
          setStatus(tick.status);
          onAfterRun?.();
        }
      })
      .catch(() => {
        /* non-blocking silent catchup */
      });
  }, [mode, status, onAfterRun]);

  const handleRunAutopilot = async () => {
    setRunningCycle(true);
    setLastRunBanner(null);
    try {
      const res = await runShadowAutopilot({
        lookback_bars: 15,
        dispatch_email: true,
        to: testEmailTo.trim() || undefined,
      });
      setStatus(res.status);
      setLastRunBanner(res.summary_plain_zh);
      toast({
        tone: res.ok ? "success" : "warn",
        title:
          res.total_new_signals > 0 || res.total_filled_orders > 0
            ? `影子盘推演完成：新增 ${res.total_new_signals} 条机会 · 模拟成交 ${res.total_filled_orders} 笔`
            : "影子盘已对齐最新闭合行情",
        description: res.summary_plain_zh,
      });
      onAfterRun?.();
    } catch (err) {
      toast({
        tone: "danger",
        title: "推演自动影子盘失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setRunningCycle(false);
    }
  };

  const handleSaveVault = async (sendTestNow: boolean) => {
    setSavingVault(true);
    setVaultFeedback(null);
    try {
      const res = await saveResendVaultConfig({
        api_key: vaultApiKey.trim() || undefined,
        alert_email_to: vaultRecipient.trim() || undefined,
        verify_current_email: vaultVerifyEmail.trim() || undefined,
        send_test_now: sendTestNow,
      });
      setVaultApiKey("");
      setVaultVerifyEmail("");
      setVaultFeedback(res.message_plain_zh || "Resend 密钥与收件箱已加密保存！");
      await loadStatus(true);
      toast({
        tone: "success",
        title: sendTestNow ? "邮件提醒已加密绑定并发送测试信" : "邮件提醒配置已加密保存",
        description: res.message_plain_zh || "交易机会提醒与每日 08:00 早报已立即生效。",
      });
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "保存邮件配置失败";
      setVaultFeedback(null);
      toast({
        tone: "danger",
        title: "未能保存邮件配置",
        description: msg,
      });
    } finally {
      setSavingVault(false);
    }
  };

  const handleSendTestEmail = async () => {
    setSendingTest(true);
    try {
      const res = await sendTestOpportunityEmail({
        to: testEmailTo.trim() || undefined,
      });
      toast({
        tone: res.ok ? "success" : "warn",
        title: res.ok ? "测试交易机会邮件已发出" : `邮件未发出 (${res.status})`,
        description: res.message_plain_zh,
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "测试邮件请求失败",
        description: err instanceof ApiError ? err.message : "请检查网络或后端状态",
      });
    } finally {
      setSendingTest(false);
    }
  };

  if (loading && !status) {
    return (
      <Card>
        <LoadingBlock
          label={
            mode === "email_only"
              ? "正在检查邮件提醒通道状态…"
              : "正在加载跨市场自动影子盘状态…"
          }
          rows={3}
        />
      </Card>
    );
  }

  if (error && !status) {
    return (
      <Card>
        <ErrorBlock
          message={error}
          onRetry={() => {
            void loadStatus();
          }}
        />
      </Card>
    );
  }

  if (!status) return null;

  const email = status.email_status;
  const fxRate = status.usd_cny_rate || 7.2;
  const totalEqShown =
    displayCcy === "CNY"
      ? status.total_equity_cny ?? status.total_equity * fxRate
      : status.total_equity;
  const totalInitShown =
    displayCcy === "CNY"
      ? status.total_initial_capital_cny ?? status.total_initial_capital * fxRate
      : status.total_initial_capital;
  const totalPnlShown =
    displayCcy === "CNY"
      ? status.total_pnl_cny ?? status.total_pnl * fxRate
      : status.total_pnl;

  const resendCard = (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <Mail className="h-4 w-4 text-accent" aria-hidden />
            <span>交易机会邮件提醒</span>
            <Pill tone={email.ready_to_send ? "positive" : email.configured ? "caution" : "neutral"}>
              {email.ready_to_send
                ? email.resend_priority
                  ? "Resend 通道已就绪"
                  : `${email.provider || "邮件"} 已就绪`
                : email.configured
                  ? "待填收件邮箱"
                  : "待配置发信密钥"}
            </Pill>
            {email.key_source === "ENV" ? (
              <Badge tone="accent">服务端已配置</Badge>
            ) : email.key_source === "DB_ENCRYPTED" ? (
              <Badge tone="positive">已加密保存</Badge>
            ) : null}
          </span>
        }
        description={email.status_plain_zh}
        aside={
          <Button
            variant="ghost"
            size="sm"
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            onClick={() => void loadStatus(true)}
          >
            刷新状态
          </Button>
        }
      />
      <div className="space-y-3 border-t border-line p-4">
        <div className="grid gap-2.5 sm:grid-cols-3">
          <div className="rounded-subcard border border-line bg-panelSolid p-3">
            <div className="text-nano text-muted">当前发信通道</div>
            <div className="mt-1 text-label font-semibold text-ink">
              {email.provider === "resend"
                ? "Resend 邮件服务（优先）"
                : email.provider
                  ? email.provider.toUpperCase()
                  : "未配置（推荐 Resend）"}
            </div>
            <div className="mt-0.5 text-nano text-muted">
              发件人：{email.sender_masked || "默认使用 onboarding@resend.dev"}
            </div>
          </div>
          <div className="rounded-subcard border border-line bg-panelSolid p-3">
            <div className="text-nano text-muted">默认收件邮箱</div>
            <div className="mt-1 text-label font-semibold text-ink">
              {email.recipients_masked.length > 0
                ? email.recipients_masked.join("、")
                : "暂未绑定（下方可直接加密保存）"}
            </div>
            <div className="mt-0.5 text-nano text-muted">
              优先读取服务端配置，也可在下方直接加密绑定
            </div>
          </div>
          <div className="rounded-subcard border border-line bg-panelSolid p-3">
            <div className="text-nano text-muted">双轨防骚扰机制</div>
            <div className="mt-1 text-label font-semibold text-ink">精选机会/止损即时推 + 08:00 早报</div>
            <div className="mt-0.5 text-nano text-muted">
              弱势行情直说「管住手」，同一信号绝不重复轰炸
            </div>
          </div>
        </div>

        {vaultFeedback ? (
          <Notice tone="success" title="邮件加密配置已生效">
            <span className="text-micro">{vaultFeedback}</span>
          </Notice>
        ) : null}

        {/* Inline Encrypted Email Vault Form (Env-First, DB Encrypted Fallback) */}
        <div
          className="space-y-2.5 rounded-subcard border border-line bg-panelAlt/35 p-3"
          data-testid="resend-vault-form"
        >
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
              <KeyRound className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span>
                {email.env_key_locked
                  ? "服务端已优先配置发信密钥（下方可补充默认收件邮箱）"
                  : "一键绑定 Resend 发信密钥与收件邮箱（加密保存 · 仅写入不回显）"}
              </span>
            </div>
            <span className="text-nano text-muted">无需自备域名 · 保存后立即生效</span>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            {!email.env_key_locked ? (
              <input
                type="password"
                autoComplete="off"
                value={vaultApiKey}
                onChange={(e) => setVaultApiKey(e.target.value)}
                placeholder={
                  email.configured
                    ? "已加密保存密钥（留空保持不变，或输入新 re_ 密钥替换）"
                    : "粘贴 Resend 发信密钥（以 re_ 开头）"
                }
                aria-label="Resend 发信密钥"
                className="min-w-0 rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-micro text-ink outline-none focus:border-accent"
              />
            ) : null}
            <input
              type="email"
              value={vaultRecipient}
              onChange={(e) => setVaultRecipient(e.target.value)}
              placeholder={
                email.recipients_masked.length > 0
                  ? `新收件邮箱（当前 ${email.recipients_masked[0]}，留空保持不变）`
                  : "接收提醒的邮箱（如 you@example.com）"
              }
              aria-label="默认收件邮箱"
              className="min-w-0 rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-micro text-ink outline-none focus:border-accent"
            />
          </div>

          {email.requires_email_verification_to_modify ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="email"
                value={vaultVerifyEmail}
                onChange={(e) => setVaultVerifyEmail(e.target.value)}
                placeholder={`安全校验：修改已绑定的配置前，请输入原完整邮箱（${email.recipients_masked[0] || "原邮箱"}）`}
                aria-label="原收件邮箱校验"
                className="min-w-[220px] flex-1 rounded-control border border-caution/50 bg-panelSolid px-3 py-1.5 text-micro text-ink outline-none focus:border-accent"
              />
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              size="sm"
              loading={savingVault}
              icon={<KeyRound className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void handleSaveVault(true)}
            >
              加密保存并发一封测试邮件
            </Button>
            <Button
              variant="secondary"
              size="sm"
              loading={savingVault}
              onClick={() => void handleSaveVault(false)}
            >
              仅加密保存配置
            </Button>
          </div>
        </div>

        {email.sandbox_note_zh ? (
          <Notice tone="info" title="发信模式提示">
            <span className="text-micro">{email.sandbox_note_zh}</span>
          </Notice>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 rounded-subcard border border-line bg-panelAlt/40 p-3">
          <BellRing className="h-4 w-4 shrink-0 text-accent" aria-hidden />
          <input
            type="email"
            value={testEmailTo}
            onChange={(e) => setTestEmailTo(e.target.value)}
            placeholder={
              email.recipients_masked.length > 0
                ? `留空发至默认收件箱（${email.recipients_masked[0]}），或输入临时邮箱测试`
                : "输入临时测试收件邮箱（如 yourname@gmail.com）"
            }
            className="min-w-[200px] flex-1 rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-micro text-ink outline-none focus:border-accent"
          />
          <Button
            variant="secondary"
            size="sm"
            loading={sendingTest}
            icon={<Send className="h-3.5 w-3.5" aria-hidden />}
            onClick={() => void handleSendTestEmail()}
          >
            发送测试机会邮件
          </Button>
        </div>
      </div>
    </Card>
  );

  if (mode === "email_only") {
    return resendCard;
  }

  const retPositive = status.total_return_pct >= 0;
  const recentSignals: EngineFormalSignalItem[] = status.recent_signals || [];
  const showSignals = mode === "compact" ? recentSignals.slice(0, 4) : recentSignals.slice(0, 10);

  return (
    <div className="space-y-3.5" data-testid="shadow-autopilot-cockpit">
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Sparkles className="h-4 w-4 text-accent" aria-hidden />
              <span>自动影子盘总览</span>
              <Pill tone="positive">虚拟资金自动模拟 · 零真金风险</Pill>
              <Pill tone={email.ready_to_send ? "accent" : "neutral"}>
                {email.ready_to_send ? "邮件提醒已开启" : "邮件提醒待配置"}
              </Pill>
            </span>
          }
          description={status.headline_plain_zh}
          aside={
            <div className="flex flex-wrap items-center gap-2">
              {/* CNY / USD 1-Click Valuation Toggle */}
              <div
                className="inline-flex items-center rounded-pill border border-lineStrong bg-panelAlt p-0.5 text-nano"
                role="group"
                aria-label="影子盘总资产计价币种切换"
              >
                <button
                  type="button"
                  onClick={() => toggleCurrency("USD")}
                  className={clsx(
                    "rounded-pill px-2 py-0.5 font-semibold transition-colors",
                    displayCcy === "USD"
                      ? "bg-accent text-white"
                      : "text-muted hover:text-ink",
                  )}
                >
                  USD $
                </button>
                <button
                  type="button"
                  onClick={() => toggleCurrency("CNY")}
                  className={clsx(
                    "rounded-pill px-2 py-0.5 font-semibold transition-colors",
                    displayCcy === "CNY"
                      ? "bg-accent text-white"
                      : "text-muted hover:text-ink",
                  )}
                >
                  CNY ¥
                </button>
              </div>
              <Button
                variant="primary"
                size="sm"
                loading={runningCycle}
                icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleRunAutopilot()}
              >
                立即更新行情并模拟下单
              </Button>
              <Button
                variant="secondary"
                size="sm"
                href="/strategy?tab=copilot"
                icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
              >
                新建影子策略
              </Button>
              {mode === "compact" ? (
                <Button
                  variant="ghost"
                  size="sm"
                  href="/trading"
                  icon={<ArrowRight className="h-3.5 w-3.5" aria-hidden />}
                >
                  全部明细
                </Button>
              ) : null}
            </div>
          }
        />

        <div className="space-y-4 border-t border-line p-4">
          {lastRunBanner ? (
            <Notice tone="success" title="已完成本轮影子盘推演">
              <span className="text-micro">{lastRunBanner}</span>
            </Notice>
          ) : null}

          {/* 4-KPI Profit Scorecard */}
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="flex items-center justify-between text-nano text-muted">
                <span>影子盘折合总资产 ({displayCcy})</span>
                <Wallet className="h-3.5 w-3.5 text-accent" aria-hidden />
              </div>
              <div className="num mt-1 text-title font-bold text-ink">
                {fmtMoney(totalEqShown, 0, displayCcy)}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                初始虚拟本金 {fmtMoney(totalInitShown, 0, displayCcy)} · 实盘已锁定
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="flex items-center justify-between text-nano text-muted">
                <span>累计模拟收益</span>
                <TrendingUp
                  className={clsx("h-3.5 w-3.5", retPositive ? "text-positive" : "text-negative")}
                  aria-hidden
                />
              </div>
              <div
                className={clsx(
                  "num mt-1 text-title font-bold",
                  retPositive ? "text-positive" : "text-negative",
                )}
              >
                {status.total_return_pct >= 0 ? "+" : ""}
                {status.total_return_pct.toFixed(2)}%
              </div>
              <div className="num mt-0.5 text-nano text-muted">
                盈亏 {totalPnlShown >= 0 ? "+" : ""}
                {fmtMoney(totalPnlShown, 0, displayCcy)} · 最大回撤 -{status.worst_drawdown_pct.toFixed(1)}%
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="flex items-center justify-between text-nano text-muted">
                <span>跨市场策略组合</span>
                <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
              </div>
              <div className="num mt-1 text-title font-bold text-ink">
                {status.running_count}/{status.fleet_count} 套运行中
              </div>
              <div className="mt-0.5 text-nano text-muted">
                已成交 <span className="num font-semibold text-ink">{status.total_virtual_trades}</span> 笔 · 有效机会{" "}
                <span className="num font-semibold text-ink">{status.active_opportunities_count}</span> 条
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="flex items-center justify-between text-nano text-muted">
                <span>5 日跟踪胜率与风控</span>
                <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
              </div>
              <div className="num mt-1 text-title font-bold text-ink">
                {status.posterior_stats?.win_rate_5d_pct != null
                  ? `${status.posterior_stats.win_rate_5d_pct.toFixed(1)}%`
                  : "跟踪中"}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                {status.guardian_alert_count > 0
                  ? `${status.guardian_alert_count} 套触发回撤风控暂停`
                  : `大盘保护伞在线 · 更新至 ${status.latest_watermark_date || "待首次推演"}`}
              </div>
            </div>
          </div>

          {/* 5-Strategy Cross-Market Fleet Grid */}
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-3">
            {status.deployments.slice(0, 6).map((dep) => {
              const depPos = dep.total_return_pct >= 0;
              const depCcy = dep.account_currency || "USD";
              const depEqShown =
                displayCcy === "CNY" && dep.equity_cny != null
                  ? fmtMoney(dep.equity_cny, 0, "CNY")
                  : displayCcy === "USD" && dep.equity_usd != null
                    ? fmtMoney(dep.equity_usd, 0, "USD")
                    : fmtMoney(dep.current_equity, 0, depCcy);
              return (
                <div
                  key={dep.id}
                  className="flex flex-col justify-between rounded-subcard border border-line bg-panelSolid p-3 transition-colors hover:border-accent/50"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-label font-semibold text-ink leading-snug">
                        {dep.name_zh}
                      </div>
                      <Pill
                        tone={
                          dep.guardian_state === "PAUSED_BY_GUARDIAN"
                            ? "negative"
                            : dep.guardian_state === "WATCH"
                              ? "caution"
                              : "positive"
                        }
                      >
                        {dep.status === "RUNNING" ? "运行中" : dep.status}
                      </Pill>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-nano text-muted">
                      <span>池：{dep.universe_ref}</span>
                      <span>·</span>
                      <span>基准 {dep.benchmark_symbol}</span>
                      <span>·</span>
                      <span>红线 -{dep.max_allowed_dd_pct}%</span>
                    </div>
                  </div>
                  <div className="mt-3 flex items-end justify-between border-t border-line/60 pt-2">
                    <div>
                      <div className="text-nano text-muted">虚拟净值 ({displayCcy})</div>
                      <div className="num text-body font-bold text-ink">{depEqShown}</div>
                    </div>
                    <div className="text-right">
                      <div
                        className={clsx(
                          "num text-body font-bold",
                          depPos ? "text-positive" : "text-negative",
                        )}
                      >
                        {depPos ? "+" : ""}
                        {dep.total_return_pct.toFixed(2)}%
                      </div>
                      <div className="num text-nano text-muted">
                        成交 {dep.total_virtual_trades} 笔 · 信号 {dep.total_signals}
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Plain-Chinese Trade Opportunity Feed */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-label font-semibold text-ink">
                  最新捕捉的交易机会（大白话买/卖依据 + ATR 止损底线）
                </span>
                <Badge tone="accent">{recentSignals.length} 条记录</Badge>
              </div>
              <Link
                href="/signals"
                className="text-micro font-medium text-accentStrong hover:underline"
              >
                查看完整交易机会账本与早晚报 →
              </Link>
            </div>

            {showSignals.length === 0 ? (
              <EmptyBlock
                title="点击右上角「立即推演最新行情并模拟下单」，50/30/20 全天候影子盘立刻开始实战记账"
                description="系统已内置美股 50% · 港/A股 30% · 加密 20% 共 5 套正交自动影子盘策略（总折合 $500,000 / ¥360 万虚拟本金）。所有精选买卖与 ATR 风控信号会自动发往你的 Resend 邮箱。"
              />
            ) : (
              <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
                {showSignals.map((sig) => {
                  const act = ACTION_META[sig.action] || { label: sig.action, tone: "neutral" as PillTone };
                  const deliv = DELIVERY_META[sig.delivery_status] || {
                    label: sig.delivery_status,
                    tone: "neutral" as PillTone,
                  };
                  return (
                    <div
                      key={sig.signal_uid}
                      className="rounded-subcard border border-line bg-panelSolid p-3 transition-colors hover:border-accent/40"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <Pill tone={act.tone}>{act.label}</Pill>
                          <Link
                            href={`/trend?symbol=${encodeURIComponent(sig.symbol)}`}
                            className="text-body font-bold text-ink hover:text-accentStrong hover:underline"
                          >
                            {sig.symbol}
                          </Link>
                          <span className="text-nano text-muted">{sig.bar_date} 收盘</span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <Pill tone={deliv.tone}>{deliv.label}</Pill>
                          <span className="text-nano text-muted">
                            {sig.execution_status === "VIRTUAL_FILLED"
                              ? "虚拟盘已成"
                              : sig.execution_status === "VIRTUAL_PENDING"
                                ? "待次日开盘"
                                : sig.execution_status}
                          </span>
                        </div>
                      </div>
                      <div className="mt-1.5 grid grid-cols-3 gap-2 rounded-control bg-panelAlt/45 px-2.5 py-1.5 text-nano">
                        <div>
                          <span className="text-muted">收盘参考</span>
                          <div className="num font-semibold text-ink">
                            {fmtPriceSimple(sig.reference_price, sig.market)}
                          </div>
                        </div>
                        <div>
                          <span className="text-muted">目标仓位</span>
                          <div className="num font-semibold text-ink">
                            {sig.prev_weight_pct.toFixed(0)}% → {sig.target_weight_pct.toFixed(0)}%
                          </div>
                        </div>
                        <div>
                          <span className="text-muted">止损参考</span>
                          <div className="num font-semibold text-negative">
                            {sig.invalidation_price
                              ? fmtPriceSimple(sig.invalidation_price, sig.market)
                              : "随调仓退出"}
                          </div>
                        </div>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-micro leading-relaxed text-inkSoft">
                        <strong className="text-ink">{sig.strategy_name_zh}：</strong>
                        {sig.reason_zh}
                      </p>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </Card>

      {mode === "full" ? resendCard : null}
    </div>
  );
}
