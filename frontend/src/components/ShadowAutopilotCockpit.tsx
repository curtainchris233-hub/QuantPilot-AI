"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { useQueryClient } from "@tanstack/react-query";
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
import {
  labelDeliveryStageZh,
  labelExecutionStatusZh,
  labelUniversePoolZh,
} from "@/lib/copy";
import { readSavedBaseCurrency, saveBaseCurrency, type DisplayCurrency } from "@/lib/format";
import { usePreferences } from "@/lib/preferences";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useViewer } from "@/lib/viewer";
import { useResource } from "@/hooks/useResource";
import { useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  KpiCard,
  LoadingBlock,
  Notice,
  PermissionNotice,
  Pill,
  fmtPrivateMoney,
  type PillTone,
} from "@/components/ui";

const AUTOPILOT_STATUS_KEY = buildCompositeQueryKey({ domain: "shadow.autopilot.status" });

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

function ShadowAutopilotCockpitImpl({
  mode = "full",
  hideEmailCard = false,
  onAfterRun,
}: {
  mode?: CockpitMode;
  hideEmailCard?: boolean;
  onAfterRun?: () => void;
}) {
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;
  const queryClient = useQueryClient();
  const [runningCycle, setRunningCycle] = useState(false);
  const [sendingTest, setSendingTest] = useState(false);
  const [lastRunBanner, setLastRunBanner] = useState<string | null>(null);
  const [displayCcy, setDisplayCcy] = useState<"USD" | "CNY">("CNY");

  // Encrypted Email Vault state (admin/local owner only)
  const [vaultApiKey, setVaultApiKey] = useState("");
  const [vaultRecipient, setVaultRecipient] = useState("");
  const [savingVault, setSavingVault] = useState(false);
  const [vaultFeedback, setVaultFeedback] = useState<string | null>(null);

  const autoCatchupAttemptedRef = useRef(false);

  const {
    data: status = null,
    loading,
    errorMessage: error,
    refetch,
  } = useResource<EngineAutopilotStatusResponse>({
    queryKey: AUTOPILOT_STATUS_KEY,
    queryFn: () => fetchShadowAutopilotStatus(),
    freshness: "realtime",
    errorFallback: "暂未能读取模拟交易总览状态",
  });

  useEffect(() => {
    const saved = readSavedBaseCurrency("CNY");
    if (saved === "CNY" || saved === "USD") {
      setDisplayCcy(saved);
    }
  }, []);

  const toggleCurrency = (next: "USD" | "CNY") => {
    setDisplayCcy(next);
    saveBaseCurrency(next as DisplayCurrency);
  };

  const loadStatus = useCallback(
    async (_silent = false) => {
      await refetch();
    },
    [refetch],
  );

  // Silent auto-catchup (`if_stale` > 6h): ONLY for admin / local research owner (never fires 403 for visitors)
  useEffect(() => {
    if (!canMutate || mode === "email_only" || !status || autoCatchupAttemptedRef.current) return;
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
          queryClient.setQueryData(AUTOPILOT_STATUS_KEY, tick.status);
          onAfterRun?.();
        }
      })
      .catch(() => {
        /* non-blocking silent catchup */
      });
  }, [canMutate, mode, status, onAfterRun, queryClient]);

  const handleRunAutopilot = async () => {
    if (!canMutate) return;
    setRunningCycle(true);
    setLastRunBanner(null);
    try {
      const res = await runShadowAutopilot({
        lookback_bars: 15,
        dispatch_email: true,
      });
      queryClient.setQueryData(AUTOPILOT_STATUS_KEY, res.status);
      setLastRunBanner(res.summary_plain_zh);
      toast({
        tone: res.ok ? "success" : "warn",
        title:
          res.total_new_signals > 0 || res.total_filled_orders > 0
            ? `模拟盘推演完成：新增 ${res.total_new_signals} 条机会 · 模拟成交 ${res.total_filled_orders} 笔`
            : "模拟盘已对齐最新闭合行情",
        description: res.summary_plain_zh,
      });
      onAfterRun?.();
    } catch (err) {
      toast({
        tone: "danger",
        title: "推演模拟盘失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setRunningCycle(false);
    }
  };

  const handleSaveVault = async (sendTestNow: boolean) => {
    if (!canMutate) return;
    setSavingVault(true);
    setVaultFeedback(null);
    try {
      const res = await saveResendVaultConfig({
        api_key: vaultApiKey.trim() || undefined,
        alert_email_to: vaultRecipient.trim() || undefined,
        send_test_now: sendTestNow,
      });
      setVaultApiKey("");
      setVaultFeedback(res.message_plain_zh || "邮件发送密钥与收件箱已加密安全保存！");
      await loadStatus(true);
      toast({
        tone: "success",
        title: sendTestNow ? "邮件提醒已加密保存并发送测试信" : "邮件提醒配置已加密保存",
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
    if (!canMutate) return;
    setSendingTest(true);
    try {
      const res = await sendTestOpportunityEmail({});
      toast({
        tone: res.ok ? "success" : "warn",
        title: res.ok ? "测试交易机会邮件已提交发送" : `邮件未发出 (${res.status})`,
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
      <Card className={mode === "email_only" ? "min-h-[160px]" : "min-h-[230px]"}>
        <LoadingBlock
          label={
            mode === "email_only"
              ? "正在检查邮件提醒通道状态…"
              : "正在加载跨市场模拟交易（影子盘）状态…"
          }
          rows={mode === "email_only" ? 2 : 4}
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

  const rawEmail = status.email_status;
  const email = {
    configured: Boolean(rawEmail?.configured),
    ready_to_send: Boolean(rawEmail?.ready_to_send),
    resend_priority: Boolean(rawEmail?.resend_priority),
    provider: rawEmail?.provider ?? null,
    key_source: rawEmail?.key_source ?? null,
    status_plain_zh: rawEmail?.status_plain_zh ?? "当前处于只读快照模式，仅展示脱敏状态。",
    delivery_stage: rawEmail?.delivery_stage ?? "NOT_CONFIGURED",
    sender_masked: rawEmail?.sender_masked ?? null,
    recipients_masked: Array.isArray(rawEmail?.recipients_masked) ? rawEmail.recipients_masked : [],
    env_key_locked: Boolean(rawEmail?.env_key_locked),
    sandbox_note_zh: rawEmail?.sandbox_note_zh ?? null,
  };
  const deployments = Array.isArray(status.deployments) ? status.deployments : [];
  const totalReturnPct = typeof status.total_return_pct === "number" ? status.total_return_pct : 0;
  const worstDrawdownPct = typeof status.worst_drawdown_pct === "number" ? status.worst_drawdown_pct : 0;
  const totalEquity = typeof status.total_equity === "number" ? status.total_equity : 0;
  const totalInitialCapital = typeof status.total_initial_capital === "number" ? status.total_initial_capital : 0;
  const totalPnl = typeof status.total_pnl === "number" ? status.total_pnl : 0;
  const fxRate = status.usd_cny_rate || 7.2;
  const totalEqShown =
    displayCcy === "CNY"
      ? status.total_equity_cny ?? totalEquity * fxRate
      : totalEquity;
  const totalInitShown =
    displayCcy === "CNY"
      ? status.total_initial_capital_cny ?? totalInitialCapital * fxRate
      : totalInitialCapital;
  const totalPnlShown =
    displayCcy === "CNY"
      ? status.total_pnl_cny ?? totalPnl * fxRate
      : totalPnl;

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
            <div className="text-nano text-muted">当前发信状态</div>
            <div className="mt-1 text-label font-semibold text-ink">
              {email.ready_to_send
                ? "邮件外发已就绪"
                : labelDeliveryStageZh(email.delivery_stage || "NOT_CONFIGURED").label}
            </div>
            <div className="mt-0.5 text-nano text-muted">
              发件人：{email.sender_masked || "默认测试发件地址（管理员可自定义域名）"}
            </div>
          </div>
          <div className="rounded-subcard border border-line bg-panelSolid p-3">
            <div className="text-nano text-muted">默认收件邮箱</div>
            <div className="mt-1 text-label font-semibold text-ink">
              {email.recipients_masked.length > 0
                ? email.recipients_masked.join("、")
                : "暂未绑定（当前仅站内生成）"}
            </div>
            <div className="mt-0.5 text-nano text-muted">
              管理员登录后可安全加密保存发信密钥与收件邮箱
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

        {canMutate ? (
          <>
            {/* Inline Encrypted Email Vault Form (Env-First, DB Encrypted Fallback, Admin-Only) */}
            <div
              className="space-y-2.5 rounded-subcard border border-line bg-panelAlt/35 p-3"
              data-testid="resend-vault-form"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <KeyRound className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>
                    {email.env_key_locked
                      ? "服务端已优先配置邮件发送密钥（下方可补充默认收件邮箱）"
                      : "配置邮件发送密钥与收件邮箱（已加密安全保存 · 仅写入不回显）"}
                  </span>
                </div>
                <span className="text-nano text-muted">仅管理员可修改 · 保存后立即生效</span>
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
                        ? "已加密安全保存密钥（留空保持不变，或输入新密钥替换）"
                        : "粘贴邮件发送密钥（如 re_ 开头的服务商密钥）"
                    }
                    aria-label="邮件发送密钥"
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

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/40 p-3">
              <div className="flex items-center gap-2 text-micro text-inkSoft">
                <BellRing className="h-4 w-4 shrink-0 text-accent" aria-hidden />
                <span>
                  {email.recipients_masked.length > 0
                    ? `测试邮件将发送至已认证收件箱（${email.recipients_masked[0]}，上限 5 次/日）`
                    : "请先在上方保存收件邮箱后再发送测试邮件（上限 5 次/日）"}
                </span>
              </div>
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
          </>
        ) : (
          <PermissionNotice
            title="邮件外发配置与测试发送仅限管理员操作"
            description="公开演示环境默认仅生成站内早晚报与机会记录，防止匿名修改共享发信凭据或滥发邮件。站长请先登录管理员账号。"
            loginHref="/login?next=/signals"
          />
        )}
      </div>
    </Card>
  );

  if (mode === "email_only") {
    return resendCard;
  }

  const retPositive = totalReturnPct >= 0;
  const recentSignals: EngineFormalSignalItem[] = Array.isArray(status.recent_signals) ? status.recent_signals : [];
  const showSignals = mode === "compact" ? recentSignals.slice(0, 4) : recentSignals.slice(0, 10);

  return (
    <div className="space-y-3.5" data-testid="shadow-autopilot-cockpit">
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Sparkles className="h-4 w-4 text-accent" aria-hidden />
              <span>模拟交易（影子盘）总览</span>
              <Pill tone="positive">虚拟资金自动模拟 · 零真金风险</Pill>
              <Pill tone={email.ready_to_send ? "accent" : "neutral"}>
                {email.ready_to_send ? "邮件外发已就绪" : "仅站内生成（未配置外发）"}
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
                aria-label="模拟盘总资产计价币种切换"
              >
                <button
                  type="button"
                  onClick={() => toggleCurrency("USD")}
                  className={clsx(
                    "rounded-pill px-2 py-0.5 font-semibold transition-colors",
                    displayCcy === "USD"
                      ? "bg-accent text-onAccent"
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
                      ? "bg-accent text-onAccent"
                      : "text-muted hover:text-ink",
                  )}
                >
                  CNY ¥
                </button>
              </div>
              {canMutate ? (
                <Button
                  variant="primary"
                  size="sm"
                  loading={runningCycle}
                  icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void handleRunAutopilot()}
                >
                  立即更新行情并模拟下单
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  size="sm"
                  icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void loadStatus(true)}
                >
                  刷新模拟盘
                </Button>
              )}
              <Button
                variant="secondary"
                size="sm"
                href="/strategy?tab=copilot"
                icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
              >
                新建模拟策略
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
            <KpiCard
              label={`模拟盘折合总资产 (${displayCcy})`}
              icon={<Wallet className="h-3.5 w-3.5 text-accent" aria-hidden />}
              value={fmtPrivateMoney(totalEqShown, 0, displayCcy, privacyMasked)}
              sub={`初始虚拟本金 ${fmtPrivateMoney(totalInitShown, 0, displayCcy, privacyMasked)} · 实盘已锁定`}
            />
            <KpiCard
              label="累计模拟收益"
              icon={
                <TrendingUp
                  className={clsx("h-3.5 w-3.5", retPositive ? "text-up" : "text-down")}
                  aria-hidden
                />
              }
              tone={retPositive ? "up" : "down"}
              value={`${totalReturnPct >= 0 ? "+" : ""}${totalReturnPct.toFixed(2)}%`}
              sub={
                status.portfolio_max_drawdown_pct != null
                  ? `盈亏 ${fmtPrivateMoney(totalPnlShown, 0, displayCcy, privacyMasked, true)} · 组合最大回撤 -${status.portfolio_max_drawdown_pct.toFixed(1)}%（单策略最深 -${worstDrawdownPct.toFixed(1)}%）`
                  : `盈亏 ${fmtPrivateMoney(totalPnlShown, 0, displayCcy, privacyMasked, true)} · 单策略最深回撤 -${worstDrawdownPct.toFixed(1)}%`
              }
            />
            <KpiCard
              label="跨市场策略组合"
              icon={<Activity className="h-3.5 w-3.5 text-accent" aria-hidden />}
              value={`${status.running_count}/${status.fleet_count} 套运行中`}
              sub={
                <>
                  正式信号 <span className="num font-semibold text-ink">{status.formal_active_count ?? 0}</span> · 研究观察{" "}
                  <span className="num font-semibold text-ink">{status.research_active_count ?? 0}</span> · 风控拦截{" "}
                  <span className="num font-semibold text-ink">{status.rejected_orders_count ?? 0}</span> · 模拟成交{" "}
                  <span className="num font-semibold text-ink">{status.filled_orders_count ?? status.total_virtual_trades}</span>
                </>
              }
            />
            <KpiCard
              label="5 日跟踪胜率与风控"
              icon={<ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />}
              value={
                (status.posterior_stats?.evaluated_5d_count ?? 0) >= 10 &&
                status.posterior_stats?.win_rate_5d_pct != null
                  ? `${status.posterior_stats.win_rate_5d_pct.toFixed(1)}%`
                  : status.posterior_stats?.evaluated_5d_count
                    ? `样本不足 (${status.posterior_stats.evaluated_5d_count} 笔)`
                    : "跟踪中"
              }
              sub={
                status.guardian_alert_count > 0
                  ? `${status.guardian_alert_count} 套触发回撤风控暂停`
                  : `大盘保护伞在线 · 更新至 ${status.latest_watermark_date || "待首次推演"}`
              }
            />
          </div>

          {/* 5-Strategy Cross-Market Fleet Grid */}
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-3">
            {deployments.slice(0, 6).map((dep) => {
              const depPos = dep.total_return_pct >= 0;
              const depCcy = dep.account_currency || "USD";
              const depEqShown =
                displayCcy === "CNY" && dep.equity_cny != null
                  ? fmtPrivateMoney(dep.equity_cny, 0, "CNY", privacyMasked)
                  : displayCcy === "USD" && dep.equity_usd != null
                    ? fmtPrivateMoney(dep.equity_usd, 0, "USD", privacyMasked)
                    : fmtPrivateMoney(dep.current_equity, 0, depCcy, privacyMasked);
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
                        {dep.status === "RUNNING" ? "运行中" : dep.status === "PAUSED" ? "已暂停" : "观察中"}
                      </Pill>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-nano text-muted">
                      <span>标的池：{labelUniversePoolZh(dep.universe_ref)}</span>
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
                          depPos ? "text-up" : "text-down",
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
                  最新捕捉的交易机会（大白话买/卖依据 + 波动止损底线）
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
                title="暂无最新模拟交易机会记录"
                description="系统已内置跨市场模拟策略（虚拟资金零真金风险），管理员可手动推演或等待后台定时更新生成机会与站内早晚报。"
              />
            ) : (
              <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
                {showSignals.map((sig) => {
                  const act = ACTION_META[sig.action] || { label: sig.action, tone: "neutral" as PillTone };
                  const deliv = DELIVERY_META[sig.delivery_status] || {
                    label: labelDeliveryStageZh(sig.delivery_status).label,
                    tone: "neutral" as PillTone,
                  };
                  const execMeta = labelExecutionStatusZh(sig.execution_status);
                  return (
                    <div
                      key={sig.signal_uid}
                      className="rounded-subcard border border-line bg-panelSolid p-3 transition-colors hover:border-accent/40"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <Pill tone={act.tone}>{act.label}</Pill>
                          <Link
                            href={`/stock/${encodeURIComponent(sig.symbol)}`}
                            className="text-body font-bold text-ink hover:text-accentStrong hover:underline"
                          >
                            {sig.symbol}
                          </Link>
                          <span className="text-nano text-muted">{sig.bar_date} 收盘</span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <Pill tone={deliv.tone}>{deliv.label}</Pill>
                          <Pill tone={execMeta.tone}>{execMeta.label}</Pill>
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

      {mode === "full" && !hideEmailCard ? resendCard : null}
    </div>
  );
}

export const ShadowAutopilotCockpit = memo(ShadowAutopilotCockpitImpl);
