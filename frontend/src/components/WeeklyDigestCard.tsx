"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarRange, Check, Copy, Lock, RefreshCw, Send } from "lucide-react";
import {
  ApiError,
  fetchWeeklyDigest,
  pushWeeklyDigest,
  type WeeklyDigestResponse,
} from "@/lib/api";
import { readSavedBaseCurrency, saveBaseCurrency, type DisplayCurrency } from "@/lib/format";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";
import { BriefMarkdown } from "@/components/BriefMarkdown";
import { InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtPrivateMoney,
} from "@/components/ui";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";

function maskMarkdownAmounts(md: string): string {
  return md.replace(/(¥|HK\$|\$)[\d,]+\.\d{2}/g, "$1••••••");
}

export function WeeklyDigestCard() {
  const router = useRouter();
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();
  const { canAccessPrivate } = useViewer();

  const [currency, setCurrency] = useState<DisplayCurrency>(() => readSavedBaseCurrency("CNY"));
  const [data, setData] = useState<WeeklyDigestResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [regenerating, setRegenerating] = useState(false);
  const [pushing, setPushing] = useState(false);
  const [copied, setCopied] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadDigest = useCallback(
    async (force = false) => {
      const effectiveForce = force && canAccessPrivate;
      if (effectiveForce) {
        setRegenerating(true);
      } else {
        setLoading(true);
      }
      setErrMsg(null);
      try {
        const res = await fetchWeeklyDigest(currency, effectiveForce);
        setData(res);
        if (effectiveForce) {
          toast({
            tone: "success",
            title: `已重新生成 ${res.period_key} 每周复盘归因周报`,
            description: `${res.week_start} 至 ${res.week_end} 五维归因数据已刷新。`,
          });
        }
      } catch (err) {
        const e = err as ApiError;
        if (effectiveForce) {
          toast({ tone: "danger", title: "重新生成周报失败", description: e.message });
        } else {
          setErrMsg(e.message || "加载每周复盘归因周报失败");
        }
      } finally {
        setLoading(false);
        setRegenerating(false);
      }
    },
    [canAccessPrivate, currency, toast],
  );

  useEffect(() => {
    void loadDigest(false);
    // Initial fetch only; currency switching uses precomputed multi_fx_views in 0ms
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleCurrencyChange = (next: DisplayCurrency) => {
    setCurrency(next);
    saveBaseCurrency(next);
  };

  const activePf = useMemo(() => {
    if (!data) return null;
    return data.multi_fx_views?.[currency] || data.active_portfolio;
  }, [data, currency]);

  const activeJournalFx = useMemo(() => {
    if (!data) return null;
    return data.journal_fx_views?.[currency] || data.active_realized;
  }, [data, currency]);

  const displayMarkdown = useMemo(() => {
    if (!data?.markdown) return "";
    return privacyMasked ? maskMarkdownAmounts(data.markdown) : data.markdown;
  }, [data, privacyMasked]);

  const configuredChannels = useMemo(() => {
    if (!data?.channels_configured) return [];
    return Object.entries(data.channels_configured)
      .filter(([, ok]) => ok)
      .map(([ch]) => ch.toUpperCase());
  }, [data]);

  const handleCopyMarkdown = async () => {
    if (!displayMarkdown) return;
    try {
      await navigator.clipboard.writeText(displayMarkdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
      toast({ tone: "success", title: "周报 Markdown 已复制到剪贴板", durationMs: 2200 });
    } catch {
      toast({ tone: "danger", title: "复制失败", description: "当前浏览器剪贴板权限受限。" });
    }
  };

  const handlePush = async () => {
    if (!canAccessPrivate) {
      router.push("/login?next=%2Fsignals%3Ftab%3Dbrief%26report%3Dweekly");
      return;
    }
    setPushing(true);
    try {
      const res = await pushWeeklyDigest({ base_currency: currency, dedupe: true });
      const d = res.dispatch;
      if (d.sent_count > 0) {
        toast({
          tone: "success",
          title: `周报 ${res.period_key} 已推送（成功 ${d.sent_count} 个通道）`,
          description: `去重跳过 ${d.deduped_count} 个 · 未配置跳过 ${d.skipped_count} 个`,
        });
      } else if (d.deduped_count > 0) {
        toast({
          tone: "info",
          title: `本周周报 ${res.period_key} 已推送过（幂等跳过 ${d.deduped_count} 个通道）`,
          description: "同一自然周自动去重，避免重复打扰。",
        });
      } else {
        toast({
          tone: "warn",
          title: "尚未配置外部邮件或推送通道",
          description: "管理员可在「系统设置 → 服务接入」中配置密钥，或直接点击左侧「复制 Markdown」分享。",
        });
      }
    } catch (err) {
      const e = err as ApiError;
      toast({ tone: "danger", title: "推送周报失败", description: e.message });
    } finally {
      setPushing(false);
    }
  };

  const navRedacted = activePf != null && activePf.total_nav == null && !canAccessPrivate;

  return (
    <Card>
      <CardHeader
        className={CARD_HEAD}
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <CalendarRange className="h-4 w-4 text-accent" aria-hidden />
            <span>每周复盘与归因周报</span>
            {!canAccessPrivate ? <Pill tone="neutral">公开脱敏版</Pill> : null}
            <InfoTip text="按自然周汇总五大维度：① 多币种净值与收益/汇率归因 ② 闭环成交与滑点复盘 ③ 信号账本与概率校准 ④ 模拟组合优胜劣汰 ⑤ 下周宏观与财报日历前瞻。" />
          </span>
        }
        description="基于真实闭环数据生成周度复盘，支持 CNY / USD / HKD 即时切换与金额脱敏。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            {data ? (
              <Badge tone="accent">
                {data.period_key} · {data.week_start} ~ {data.week_end}
              </Badge>
            ) : null}
            <SegmentedTabs<DisplayCurrency>
              ariaLabel="周报计价货币切换"
              size="xs"
              value={currency}
              onChange={handleCurrencyChange}
              items={[
                { id: "CNY", label: "¥ CNY" },
                { id: "USD", label: "$ USD" },
                { id: "HKD", label: "HK$" },
              ]}
            />
          </div>
        }
      />

      {loading ? (
        <LoadingBlock label="正在汇总五大维度周度归因数据…" rows={5} />
      ) : errMsg ? (
        <ErrorBlock
          title="每周复盘归因周报读取失败"
          message={errMsg}
          retrying={regenerating}
          onRetry={() => loadDigest(canAccessPrivate)}
        />
      ) : data && activePf ? (
        <div className="space-y-3.5 border-t border-line px-4 py-3.5">
          {/* Action & Channel Status Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line/70 bg-panelAlt/60 px-3 py-2">
            <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
              <span>汇率口径：</span>
              <Pill tone={data.fx_quality === "LIVE" ? "positive" : "neutral"}>
                {data.fx_quality === "LIVE"
                  ? "实时汇率"
                  : data.fx_quality === "EOD"
                    ? "收盘汇率"
                    : "基准汇率"}
              </Pill>
              <span className="ml-1">通知通道：</span>
              {configuredChannels.length > 0 ? (
                configuredChannels.map((ch) => (
                  <Pill key={ch} tone="accent">
                    {ch} 已启用
                  </Pill>
                ))
              ) : (
                <Pill tone="neutral">本地阅读模式（未配外发密钥）</Pill>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleCopyMarkdown}
                icon={copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              >
                {copied ? "已复制 Markdown" : "复制 Markdown"}
              </Button>
              {canAccessPrivate ? (
                <>
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={pushing}
                    onClick={handlePush}
                    icon={<Send className="h-3.5 w-3.5" />}
                  >
                    推送至通知通道
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={regenerating}
                    onClick={() => loadDigest(true)}
                    icon={<RefreshCw className="h-3.5 w-3.5" />}
                  >
                    重新生成周报
                  </Button>
                </>
              ) : (
                <Button
                  size="sm"
                  variant="secondary"
                  href="/login?next=%2Fsignals%3Ftab%3Dbrief%26report%3Dweekly"
                  icon={<Lock className="h-3.5 w-3.5" />}
                >
                  管理员登录以重算/外发
                </Button>
              )}
            </div>
          </div>

          {/* 4-Pillar Executive KPI Strip (respects CNY/USD/HKD & ⌘+Shift+H) */}
          <div className="num grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-subcard border border-line/70 bg-panelAlt/55 px-3.5 py-2.5">
              <div className="flex items-center justify-between gap-1 text-nano text-muted">
                <span>账户总净值 ({currency})</span>
                {navRedacted ? <Pill tone="neutral">私有保护</Pill> : <DeltaText value={activePf.return_pct} />}
              </div>
              <div className="mt-1 text-body font-bold text-ink">
                {navRedacted
                  ? "私有账户已脱敏"
                  : fmtPrivateMoney(activePf.total_nav, 2, currency, privacyMasked)}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                {navRedacted ? (
                  "登录后查看持仓金额明细"
                ) : (
                  <>
                    持仓 {activePf.holdings_count} 只 · 现金{" "}
                    {fmtPrivateMoney(activePf.cash, 0, currency, privacyMasked)}
                  </>
                )}
              </div>
            </div>

            <div className="rounded-subcard border border-line/70 bg-panelAlt/55 px-3.5 py-2.5">
              <div className="text-nano text-muted">未实现 Alpha / 汇兑零残差归因</div>
              <div className="mt-1 text-body font-bold text-ink">
                {navRedacted
                  ? "私有收益已脱敏"
                  : fmtPrivateMoney(activePf.unrealized_total_pnl, 2, currency, privacyMasked, true)}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                {navRedacted ? (
                  "公开访客展示校准与风险前瞻"
                ) : (
                  <>
                    Alpha{" "}
                    <strong className="text-inkSoft">
                      {fmtPrivateMoney(activePf.asset_alpha_pnl, 2, currency, privacyMasked, true)}
                    </strong>{" "}
                    · FX{" "}
                    <strong className="text-inkSoft">
                      {fmtPrivateMoney(activePf.fx_translation_pnl, 2, currency, privacyMasked, true)}
                    </strong>
                  </>
                )}
              </div>
            </div>

            <div className="rounded-subcard border border-line/70 bg-panelAlt/55 px-3.5 py-2.5">
              <div className="text-nano text-muted">近 7 日先买先卖配对成交与滑点</div>
              <div className="mt-1 text-body font-bold text-ink">
                {fmtPrivateMoney(
                  activeJournalFx?.realized_7d_pnl ?? 0,
                  2,
                  currency,
                  privacyMasked,
                  true,
                )}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                闭环 {data.journal.closed_roundtrips_7d} 笔 · 胜率{" "}
                {formatWinRateText(
                  data.journal.win_rate_pct,
                  data.journal.closed_roundtrips_total,
                ) ?? `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔，累计 ${data.journal.closed_roundtrips_total} 笔）`}{" "}
                · 滑点{" "}
                {data.journal.avg_slippage_bps != null
                  ? `${data.journal.avg_slippage_bps >= 0 ? "+" : ""}${data.journal.avg_slippage_bps.toFixed(1)}bps`
                  : "—"}
              </div>
            </div>

            <div className="rounded-subcard border border-line/70 bg-panelAlt/55 px-3.5 py-2.5">
              <div className="text-nano text-muted">自动多标的舰队 · 单标会话分口径</div>
              <div className="mt-1 text-body font-bold text-ink">
                {data.shadow.fleet?.status === "AVAILABLE" ? (
                  <>
                    舰队运行 {data.shadow.fleet.running_count ?? "—"}/
                    {data.shadow.fleet.fleet_count ?? "—"}
                  </>
                ) : (
                  "舰队状态暂不可读"
                )}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                单标会话运行 {data.shadow.single_symbol?.running_count ?? data.shadow.running_count} · 可晋级{" "}
                <strong className="text-positive">
                  {data.shadow.single_symbol?.graduation_ready_count ?? data.shadow.graduation_ready_count}
                </strong>{" "}
                · 淘汰{" "}
                <strong className="text-negative">
                  {data.shadow.single_symbol?.killed_count ?? data.shadow.killed_count}
                </strong>
                {" · "}Brier{" "}
                {data.signals.brier_score != null ? data.signals.brier_score.toFixed(3) : "待积累"}
              </div>
            </div>
          </div>

          {data.status === "CACHED" ? (
            <Notice tone="info">
              当前展示的是本周（<code>{data.period_key}</code>）已固化快照；后台定时任务亦会在每周六北京时间{" "}
              <code>09:00</code> 自动生成并幂等推送。如需立刻刷新最新盘面，请点击「重新生成周报」。
            </Notice>
          ) : null}

          <div className="rounded-subcard border border-line/70 bg-panel/70 px-4 py-3">
            <BriefMarkdown markdown={displayMarkdown} />
          </div>
        </div>
      ) : null}
    </Card>
  );
}
