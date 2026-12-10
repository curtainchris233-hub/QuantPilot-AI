"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  BookOpenCheck,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingUp,
  X,
} from "lucide-react";
import {
  ApiError,
  fetchTradeJournal,
  generateTradeJournalReview,
  type BrokerAccountItem,
  type TradeJournalResponse,
  type TradeJournalReviewResponse,
} from "@/lib/api";
import {
  VETO_ACTION_ZH,
  inferCurrencyFromSymbol,
  labelOrderSide,
  labelOrderStatus,
  normalizeSymbolInput,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import { usePrefersReducedMotion } from "@/lib/motion";
import { usePreferences } from "@/lib/preferences";
import {
  AnimatedNumber,
  ChevronToggle,
  Collapsible,
  InfoTip,
  MotionPanel,
  useToast,
} from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  fmtPrivateMoney,
  formatDateTime,
  maskMoney,
} from "@/components/ui";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";

const INPUT =
  "rounded-control border border-lineStrong bg-panel px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

const SNAPSHOT_KEY_ZH: Record<string, string> = {
  symbol: "标的",
  interval: "周期",
  stage: "趋势阶段",
  stage_label: "趋势阶段",
  stance: "多空倾向",
  resonance: "多周期共振",
  verdict_label: "共振结论",
  signal: "触发信号",
  signal_code: "触发信号",
  action: "计划动作",
  action_label: "计划动作",
  entry_price: "参考入场价",
  stop_loss: "止损位",
  target_1: "第一止盈",
  confidence: "置信度",
  bar_label: "K线时间",
  reason: "触发说明",
};

function attributionTone(attr: string): PillTone {
  switch (attr) {
    case "HIT_T1":
    case "HIT_T2":
      return "positive";
    case "STOP_LOSS":
    case "KILL_SWITCH":
      return "negative";
    case "SIGNAL_EXIT":
      return "accent";
    default:
      return "neutral";
  }
}

function SnapshotSummary({ snapshot }: { snapshot: Record<string, unknown> }) {
  const entries = Object.entries(snapshot).filter(
    ([, v]) => v !== null && v !== undefined && typeof v !== "object",
  );
  return (
    <div className="mt-1 space-y-2">
      {entries.length > 0 ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1 rounded border border-line bg-panelSolid p-2 text-nano sm:grid-cols-3">
          {entries.slice(0, 9).map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="truncate text-muted">{SNAPSHOT_KEY_ZH[k] || k}</dt>
              <dd className="num truncate font-medium text-ink">{String(v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <details className="text-nano text-muted">
        <summary className="cursor-pointer font-medium text-accent hover:underline">
          查看原始 JSON 快照
        </summary>
        <pre className="mt-1 max-h-40 overflow-auto rounded border border-line bg-panelSolid p-2 text-nano text-inkSoft">
          {JSON.stringify(snapshot, null, 2)}
        </pre>
      </details>
    </div>
  );
}

export default function TradeJournalPanel({
  accounts,
  refreshSignal = 0,
}: {
  accounts: BrokerAccountItem[];
  refreshSignal?: number;
}) {
  const { toast } = useToast();
  const reducedMotion = usePrefersReducedMotion();
  const { isDark, privacyMasked } = usePreferences();

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [journal, setJournal] = useState<TradeJournalResponse | null>(null);

  const [baseCurrency, setBaseCurrency] = useState<DisplayCurrency>(() =>
    readSavedBaseCurrency("CNY"),
  );
  const [accountFilter, setAccountFilter] = useState<string>("");
  const [symbolInput, setSymbolInput] = useState<string>("");
  const [debouncedSymbol, setDebouncedSymbol] = useState<string>("");
  const [ledgerTab, setLedgerTab] = useState<"roundtrips" | "executions">("roundtrips");
  const [expandedKey, setExpandedKey] = useState<string | null>(null);

  const [generatingReview, setGeneratingReview] = useState(false);
  const [review, setReview] = useState<TradeJournalReviewResponse | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewErr, setReviewErr] = useState<string | null>(null);

  // P0 Fix: 350ms debounce on symbolFilter so typing "BTC-USDT" makes 1 clean request instead of 8
  useEffect(() => {
    const t = window.setTimeout(() => {
      const trimmed = symbolInput.trim();
      setDebouncedSymbol(trimmed ? normalizeSymbolInput(trimmed) : "");
    }, 350);
    return () => window.clearTimeout(t);
  }, [symbolInput]);

  const loadJournal = useCallback(
    async (silent = false) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await fetchTradeJournal({
          account_id: accountFilter ? Number(accountFilter) : undefined,
          symbol: debouncedSymbol || undefined,
          base_currency: baseCurrency,
          limit: 120,
        });
        setJournal(res);
      } catch (err) {
        setError((err as ApiError).message || "加载交易复盘日志失败");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [accountFilter, debouncedSymbol, baseCurrency],
  );

  useEffect(() => {
    loadJournal(journal !== null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadJournal]);

  const prevSignalRef = useRef(refreshSignal);
  useEffect(() => {
    if (refreshSignal !== prevSignalRef.current) {
      prevSignalRef.current = refreshSignal;
      loadJournal(true);
    }
  }, [refreshSignal, loadJournal]);

  const handleCurrencyChange = (next: DisplayCurrency) => {
    saveBaseCurrency(next);
    setBaseCurrency(next);
  };

  const handleGenerateReview = async () => {
    setGeneratingReview(true);
    setReviewErr(null);
    try {
      const res = await generateTradeJournalReview({
        account_id: accountFilter ? Number(accountFilter) : undefined,
      });
      setReview(res);
      setReviewOpen(true);
      toast({ tone: "success", title: "周期量化复盘报告已生成" });
    } catch (err) {
      const msg = (err as ApiError).message || "生成周期复盘报告失败";
      setReviewErr(msg);
      toast({ tone: "danger", title: "生成复盘失败", description: msg });
    } finally {
      setGeneratingReview(false);
    }
  };

  if (loading && !journal) {
    return (
      <Card>
        <LoadingBlock label="正在聚合交易回合、滑点与归因日志…" rows={5} />
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <ErrorBlock title="加载交易复盘日志失败" message={error} onRetry={() => loadJournal(false)} />
      </Card>
    );
  }

  const s = journal?.summary;
  const displayCcy: DisplayCurrency =
    (journal?.display_currency as DisplayCurrency | undefined) || baseCurrency;
  const pnlCurve = journal?.pnl_curve ?? [];

  return (
    <div className={clsx("space-y-3 transition-opacity duration-fast", refreshing && "opacity-75")}>
      {/* Filter & Actions Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panel px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <SegmentedTabs
            ariaLabel="复盘折算本位币"
            size="xs"
            value={baseCurrency}
            onChange={(v) => handleCurrencyChange(v as DisplayCurrency)}
            items={[
              { id: "CNY", label: "¥ CNY" },
              { id: "USD", label: "$ USD" },
              { id: "HKD", label: "HK$" },
            ]}
          />
          <select
            value={accountFilter}
            onChange={(e) => setAccountFilter(e.target.value)}
            className={INPUT}
            aria-label="按账户筛选"
          >
            <option value="">全部交易账户</option>
            {accounts.map((a) => (
              <option key={a.id} value={String(a.id)}>
                {a.name} ({a.environment === "LIVE" ? "实盘 LIVE" : a.environment})
              </option>
            ))}
          </select>
          <div className="relative">
            <input
              value={symbolInput}
              onChange={(e) => setSymbolInput(e.target.value)}
              placeholder="按代码或中文名筛选（如 腾讯 / BTC-USDT）"
              className={clsx(INPUT, "w-64 pr-7")}
            />
            {symbolInput ? (
              <button
                type="button"
                aria-label="清空筛选代码"
                onClick={() => setSymbolInput("")}
                className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            ) : null}
          </div>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => loadJournal(true)}
            loading={refreshing}
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
          >
            刷新日志
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            href="/signals?tab=brief&report=weekly"
            size="sm"
            variant="secondary"
            icon={<BookOpenCheck className="h-3.5 w-3.5" aria-hidden />}
          >
            查看每周归因周报
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={handleGenerateReview}
            loading={generatingReview}
            icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}
          >
            生成周期量化复盘报告
          </Button>
        </div>
      </div>

      {/* KPI Row */}
      {s ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
                <span>累计已实现净盈亏 ({displayCcy})</span>
                <InfoTip text="按先进先出（FIFO）规则自动配对买卖成交并折算至当前本位币，同时拆解原币资产 Alpha 与建仓-平仓汇率损益。" />
              </span>
              <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
            </div>
            <div
              className={clsx(
                "num mt-1 text-h2 font-semibold",
                s.total_realized_pnl > 0
                  ? "text-positive"
                  : s.total_realized_pnl < 0
                    ? "text-negative"
                    : "text-ink",
              )}
            >
              {privacyMasked ? (
                <span>{maskMoney(displayCcy)}</span>
              ) : (
                <AnimatedNumber
                  value={s.total_realized_pnl}
                  format={(v) => `${v > 0 ? "+" : ""}${fmtMoney(v, 2, displayCcy)}`}
                />
              )}
            </div>
            <div className="num mt-1 text-nano text-muted">
              Alpha{" "}
              {s.total_asset_alpha_pnl !== undefined
                ? fmtPrivateMoney(s.total_asset_alpha_pnl, 2, displayCcy, privacyMasked, true)
                : "—"}{" "}
              · 汇率{" "}
              {s.total_fx_translation_pnl !== undefined
                ? fmtPrivateMoney(s.total_fx_translation_pnl, 2, displayCcy, privacyMasked, true)
                : "—"}{" "}
              · 手续费 {fmtPrivateMoney(s.total_fees, 2, displayCcy, privacyMasked)}
            </div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">胜率与总盈亏比</span>
              <BookOpenCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
            </div>
            <div className="num mt-1 text-h2 font-semibold text-ink">
              {formatWinRateText(s.win_rate_pct, s.closed_roundtrips) ??
                `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
              <span className="mx-1.5 text-body font-normal text-muted">/</span>
              {s.profit_factor !== null ? s.profit_factor.toFixed(2) : "—"}
            </div>
            <div className="num mt-1 text-nano text-muted">
              盈利 {s.winning_trades} 笔 · 亏损 {s.losing_trades} 笔 · 单笔期望{" "}
              {fmtPrivateMoney(s.expectancy_pnl, 2, displayCcy, privacyMasked, true)}
            </div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
                <span>平均实测成交滑点</span>
                <InfoTip text="1 bps = 0.01%（万分之一）。正值代表实际成交价比参考价不利，负值代表成交价优于参考价。" />
              </span>
              <Badge tone="neutral">bps</Badge>
            </div>
            <div
              className={clsx(
                "num mt-1 text-h2 font-semibold",
                s.avg_slippage_bps !== null && s.avg_slippage_bps > 15
                  ? "text-negative"
                  : s.avg_slippage_bps !== null && s.avg_slippage_bps <= 0
                    ? "text-positive"
                    : "text-ink",
              )}
            >
              {s.avg_slippage_bps !== null ? `${s.avg_slippage_bps > 0 ? "+" : ""}${s.avg_slippage_bps.toFixed(1)} bps` : "—"}
            </div>
            <div className="mt-1 text-nano text-muted">正值代表不利滑点，负值代表优于参考价</div>
          </Card>

          <Card className="p-3">
            <div className="flex items-center justify-between">
              <span className="text-micro font-medium text-muted">双防线拦截统计</span>
              <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
            </div>
            <div className="num mt-1 text-h2 font-semibold text-ink">
              <AnimatedNumber
                value={s.veto_blocked_count + s.risk_rejected_count}
                format={(v) => String(Math.round(v))}
              />
            </div>
            <div className="num mt-1 text-nano text-muted">
              AI 黑天鹅拦截 {s.veto_blocked_count} · 硬风控拒单 {s.risk_rejected_count}
            </div>
          </Card>
        </div>
      ) : null}

      {/* Closable Collapsible Coaching Review Card */}
      {reviewErr ? (
        <Notice tone="danger" shake>
          {reviewErr}
        </Notice>
      ) : null}
      <Collapsible open={Boolean(review) && reviewOpen}>
        {review ? (
          <Card className="border-accent/40">
            <CardHeader
              title="周期量化复盘与行为纠偏报告"
              description={`生成于 ${formatDateTime(review.generated_at)} · 基于真实先买先卖成交与归因统计（确定性指标与可选 AI 教练分离展示）`}
              aside={
                <button
                  type="button"
                  aria-label="收起复盘报告"
                  onClick={() => setReviewOpen(false)}
                  className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
                >
                  <X className="h-4 w-4" aria-hidden />
                </button>
              }
            />
            <div className="grid gap-3 p-3 lg:grid-cols-2">
              <div className="space-y-2 rounded-control bg-panelAlt p-3">
                <div className="text-micro font-semibold text-ink">确定性核心诊断（事实统计）</div>
                <ul className="list-disc space-y-1 pl-4 text-micro text-inkSoft">
                  {review.findings.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </div>
              <div className="space-y-2 rounded-control bg-accentSoft/35 p-3">
                <div className="text-micro font-semibold text-accent">下阶段量化纠偏建议</div>
                <ul className="list-disc space-y-1 pl-4 text-micro text-inkSoft">
                  {review.recommendations.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            </div>

            {review.ai_coach ? (
              <div className="mx-3 mb-3 rounded-control border border-accent/30 bg-panelSolid p-3">
                <div className="mb-1 flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-accent">
                    <Sparkles className="h-3.5 w-3.5" aria-hidden />
                    AI 复盘教练深度解读（{review.ai_coach.provider} / {review.ai_coach.model}）
                  </span>
                  <Badge tone="accent">可选 AI 解读</Badge>
                </div>
                <p className="whitespace-pre-wrap text-micro leading-relaxed text-inkSoft">{review.ai_coach.content}</p>
              </div>
            ) : (
              <div className="mx-3 mb-3 text-nano text-muted">
                {review.llm_status === "not_configured" ? (
                  <span>
                    未配置大模型密钥，当前展示 100% 免费确定性统计复盘。{" "}
                    <Link href="/settings" className="font-medium text-accent hover:underline">
                      前往系统配置解锁 AI 深度教练 →
                    </Link>
                  </span>
                ) : review.llm_error ? (
                  `AI 深度教练暂不可用（${review.llm_error}），已自动降级为确定性复盘。`
                ) : null}
              </div>
            )}
          </Card>
        ) : null}
      </Collapsible>

      {/* Cumulative PnL Curve + Attribution Breakdown */}
      <div className="grid gap-3 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="累计已实现盈亏曲线"
            description="按已平仓买卖回合时间顺序累加，剔除手续费后的真实净盈亏轨迹。"
          />
          {pnlCurve.length < 2 ? (
            <EmptyBlock
              title="需至少 2 笔已平仓买卖回合才绘制净盈亏曲线"
              description="当前已平仓回合不足 2 笔；随着机器人或人工完成买卖闭环，曲线将自动绘制。"
            />
          ) : (
            <div className="h-56 w-full px-3 pb-3">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={pnlCurve} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="journalPnlFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3DA8F5" stopOpacity={0.30} />
                      <stop offset="95%" stopColor="#2486EC" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke={isDark ? "rgba(68,108,152,0.22)" : "rgba(98,132,169,0.18)"} />
                  <XAxis
                    dataKey="symbol"
                    tick={{ fontSize: 11, fill: isDark ? "#8BA7C7" : "#536C8A" }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: isDark ? "#8BA7C7" : "#536C8A" }}
                    tickFormatter={(v: number) => (privacyMasked ? "•••" : String(v))}
                    tickLine={false}
                    width={58}
                  />
                  <Tooltip
                    formatter={(val) => [
                      fmtPrivateMoney(Number(val), 2, displayCcy, privacyMasked, true),
                      `累计净盈亏 (${displayCcy})`,
                    ]}
                    labelFormatter={(lbl, payload) => {
                      const pt = payload?.[0]?.payload as { symbol?: string; strategy_id?: string } | undefined;
                      return pt ? `${pt.symbol} (${pt.strategy_id})` : String(lbl);
                    }}
                    contentStyle={{
                      fontSize: 12,
                      borderRadius: 12,
                      borderColor: isDark ? "rgba(112,160,214,0.24)" : "rgba(255,255,255,0.9)",
                      background: isDark ? "rgba(13,24,41,0.95)" : "rgba(255,255,255,0.94)",
                      color: isDark ? "#E6F0FA" : "#112440",
                      boxShadow: isDark ? "0 12px 28px rgba(0,0,0,0.45)" : "0 8px 24px rgba(50,96,150,0.12)",
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="cumulative_pnl"
                    stroke="#2486EC"
                    strokeWidth={2.4}
                    fill="url(#journalPnlFill)"
                    connectNulls={false}
                    isAnimationActive={!reducedMotion}
                    animationDuration={360}
                    animationEasing="ease-out"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="平仓归因分布" description="统计盈利来自止盈目标还是被动止损。" />
          {!journal || !journal.by_attribution?.length ? (
            <EmptyBlock title="暂无平仓归因统计" description="产生平仓成交后自动汇总。" />
          ) : (
            <div className="space-y-2 p-3">
              {journal.by_attribution.map((row) => (
                <div
                  key={row.attribution}
                  className="flex items-center justify-between rounded-control border border-line bg-panelAlt/60 px-2.5 py-2"
                >
                  <div className="flex items-center gap-1.5">
                    <Pill tone={attributionTone(row.attribution)}>{row.label}</Pill>
                    <span className="num text-nano text-muted">{row.count} 笔</span>
                  </div>
                  <span
                    className={clsx(
                      "num text-label font-semibold",
                      row.total_pnl > 0 ? "text-positive" : row.total_pnl < 0 ? "text-negative" : "text-ink",
                    )}
                  >
                    {fmtPrivateMoney(row.total_pnl, 2, displayCcy, privacyMasked, true)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Strategy Breakdown Table */}
      {journal && (journal.by_strategy?.length ?? 0) > 0 ? (
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-1.5">
                <span>分策略绩效贡献榜 & 动态配权</span>
                <InfoTip text="t-stat 衡量实盘收益的统计显著性（>2 通常显著优于随机）。系统据此输出 0.25x ~ 1.25x 建议资金乘数，样本不足 10 笔时维持 1.00x 基准。" />
              </span>
            }
            description="基于实盘收益率序列计算统计显著性并向 1.00x 先验收缩，输出建议资金乘数。"
          />
          <TableWrap>
            <thead>
              <tr>
                <Th>策略 ID</Th>
                <Th align="right">回合数</Th>
                <Th align="right">胜 / 负</Th>
                <Th align="right">胜率</Th>
                <Th align="right">总盈亏比</Th>
                <Th align="right">平均滑点</Th>
                <Th align="right">实盘 t-stat</Th>
                <Th align="right">建议资金乘数</Th>
                <Th align="right">净盈亏 ({displayCcy})</Th>
              </tr>
            </thead>
            <tbody>
              {journal.by_strategy.map((row) => {
                const mult = row.allocation_multiplier ?? 1.0;
                const multTone: PillTone =
                  mult >= 1.1 ? "positive" : mult <= 0.75 ? "negative" : "neutral";
                return (
                  <tr key={row.strategy_id} className="hover:bg-panelAlt">
                    <Td className="font-medium text-ink">{row.strategy_id}</Td>
                    <Td align="right" className="num">{row.trades}</Td>
                    <Td align="right" className="num">{row.wins} / {row.losses}</Td>
                    <Td align="right" className="num">
                      {formatWinRateText(row.win_rate_pct, row.trades) ?? "样本不足"}
                    </Td>
                    <Td align="right" className="num">
                      {row.profit_factor !== null ? row.profit_factor.toFixed(2) : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {row.avg_slippage_bps !== null ? `${row.avg_slippage_bps > 0 ? "+" : ""}${row.avg_slippage_bps.toFixed(1)} bps` : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {row.t_stat !== null && row.t_stat !== undefined
                        ? `${row.t_stat >= 0 ? "+" : ""}${row.t_stat.toFixed(2)}`
                        : "—"}
                    </Td>
                    <Td align="right" title={row.allocation_note || ""}>
                      <Pill tone={multTone}>{mult.toFixed(2)}x</Pill>
                    </Td>
                    <Td
                      align="right"
                      className={clsx(
                        "num font-semibold",
                        row.total_pnl > 0 ? "text-positive" : row.total_pnl < 0 ? "text-negative" : "text-ink",
                      )}
                    >
                      {fmtPrivateMoney(row.total_pnl, 2, displayCcy, privacyMasked, true)}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        </Card>
      ) : null}

      {/* Ledger Tables: Closed Roundtrips vs All Executions & Veto Blocks */}
      <Card>
        <CardHeader
          title="交易复盘明细台账"
          description="点击任意回合行可展开入场当刻的结构快照与 AI 黑天鹅 Veto 审查证据。"
          aside={
            <SegmentedTabs
              ariaLabel="台账视图切换"
              size="xs"
              value={ledgerTab}
              onChange={setLedgerTab}
              items={[
                { id: "roundtrips", label: `闭环回合 (${journal?.roundtrips?.length ?? 0})` },
                { id: "executions", label: `全量成交与拦截 (${journal?.recent_executions?.length ?? 0})` },
              ]}
            />
          }
        />

        <MotionPanel panelKey={ledgerTab}>
          {ledgerTab === "roundtrips" ? (
            !journal || !journal.roundtrips?.length ? (
              <EmptyBlock
                title="暂无已平仓交易回合"
                description="完成一笔买入并卖出平仓后，系统将自动配对计算实测滑点、持仓时长与归因。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的 / 策略</Th>
                    <Th align="right">数量</Th>
                    <Th align="right">入场 → 离场价</Th>
                    <Th align="right">净盈亏 ({displayCcy}) / 收益率</Th>
                    <Th align="right">平均滑点</Th>
                    <Th>平仓归因</Th>
                    <Th align="right">快照</Th>
                  </tr>
                </thead>
                <tbody>
                  {journal.roundtrips.map((rt) => {
                    const rowKey = `rt-${rt.entry_order_id}-${rt.exit_order_id}`;
                    const open = expandedKey === rowKey;
                    const nativeCcy = inferCurrencyFromSymbol(rt.symbol, rt.currency);
                    const pnlCcy = rt.display_currency || displayCcy;
                    return (
                      <Fragment key={rowKey}>
                        <tr
                          onClick={() => setExpandedKey(open ? null : rowKey)}
                          className="cursor-pointer transition-colors duration-fast hover:bg-panelAlt"
                        >
                          <Td>
                            <Link
                              href={`/trend?symbol=${encodeURIComponent(rt.symbol)}`}
                              onClick={(e) => e.stopPropagation()}
                              className="num font-semibold text-accent hover:underline"
                            >
                              {rt.symbol}
                            </Link>
                            <div className="text-nano text-muted">
                              {rt.strategy_id} · {rt.account_name}
                            </div>
                          </Td>
                          <Td align="right" className="num">
                            {privacyMasked ? "••••" : fmtNumber(rt.quantity, 4)}
                          </Td>
                          <Td align="right" className="num text-micro">
                            {fmtMoney(rt.entry_price, 2, nativeCcy)} → {fmtMoney(rt.exit_price, 2, nativeCcy)}
                            <div className="text-nano text-muted">持仓 {rt.hold_hours.toFixed(1)}h</div>
                          </Td>
                          <Td align="right">
                            <div
                              className={clsx(
                                "num font-semibold",
                                rt.realized_pnl >= 0 ? "text-positive" : "text-negative",
                              )}
                            >
                              {fmtPrivateMoney(rt.realized_pnl, 2, pnlCcy, privacyMasked, true)}
                            </div>
                            <DeltaText value={rt.pnl_pct} />
                          </Td>
                          <Td align="right" className="num text-micro">
                            {rt.avg_slippage_bps !== null ? `${rt.avg_slippage_bps > 0 ? "+" : ""}${rt.avg_slippage_bps.toFixed(1)} bps` : "—"}
                          </Td>
                          <Td>
                            <Pill tone={attributionTone(rt.attribution)}>{rt.attribution_label}</Pill>
                          </Td>
                          <Td align="right">
                            <button
                              type="button"
                              aria-expanded={open}
                              onClick={(e) => {
                                e.stopPropagation();
                                setExpandedKey(open ? null : rowKey);
                              }}
                              className="inline-flex items-center gap-0.5 text-micro font-medium text-accent hover:underline"
                            >
                              快照
                              <ChevronToggle open={open} />
                            </button>
                          </Td>
                        </tr>
                        {open ? (
                          <tr>
                            <td colSpan={7} className="border-b border-line bg-panelAlt px-3 py-2.5 text-nano">
                              <div className="grid gap-3 md:grid-cols-2">
                                <div>
                                  <div className="font-semibold text-ink">入场当刻结构快照</div>
                                  {rt.entry_snapshot ? (
                                    <SnapshotSummary snapshot={rt.entry_snapshot as Record<string, unknown>} />
                                  ) : (
                                    <div className="mt-1 text-muted">无结构快照记录（人工直接下单）。</div>
                                  )}
                                </div>
                                <div>
                                  <div className="font-semibold text-ink">AI 黑天鹅 Veto 审计</div>
                                  {rt.veto ? (
                                    <div className="mt-1 rounded border border-line bg-panelSolid p-2 text-inkSoft">
                                      <div>
                                        决策：
                                        <span className="font-semibold">
                                          {VETO_ACTION_ZH[rt.veto.decision] || rt.veto.decision}
                                        </span>
                                        （风险分 {rt.veto.risk_score}）
                                      </div>
                                      <div className="mt-0.5">{rt.veto.reason}</div>
                                    </div>
                                  ) : (
                                    <div className="mt-1 text-muted">该笔未经过 AI Veto 过滤。</div>
                                  )}
                                </div>
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </TableWrap>
            )
          ) : !journal || !journal.recent_executions?.length ? (
            <EmptyBlock title="暂无成交或风控拦截记录" description="机器人与人工委托审计记录将汇集于此。" />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>时间</Th>
                  <Th>标的 / 方向</Th>
                  <Th>来源 / 策略</Th>
                  <Th align="right">参考价 / 成交价</Th>
                  <Th align="right">滑点 (bps)</Th>
                  <Th>状态 / 拦截说明</Th>
                </tr>
              </thead>
              <tbody>
                {journal.recent_executions.map((ex) => {
                  const ccy = inferCurrencyFromSymbol(ex.symbol, ex.currency);
                  return (
                    <tr key={ex.order_id} className="hover:bg-panelAlt">
                      <Td className="num text-nano">{formatDateTime(ex.created_at)}</Td>
                      <Td>
                        <span className="num font-semibold text-ink">{ex.symbol}</span>
                        <Badge tone={ex.side === "BUY" ? "positive" : "negative"} className="ml-1.5">
                          {labelOrderSide(ex.side)}
                        </Badge>
                      </Td>
                      <Td className="text-nano text-inkSoft">
                        {ex.source} · {ex.strategy_id}
                      </Td>
                      <Td align="right" className="num text-micro">
                        {fmtMoney(ex.reference_price, 2, ccy)}
                        {ex.filled_avg_price !== null ? ` / ${fmtMoney(ex.filled_avg_price, 2, ccy)}` : ""}
                      </Td>
                      <Td align="right" className="num text-micro">
                        {ex.slippage_bps !== null ? `${ex.slippage_bps > 0 ? "+" : ""}${ex.slippage_bps.toFixed(1)}` : "—"}
                      </Td>
                      <Td>
                        <Pill
                          tone={
                            ex.status === "FILLED"
                              ? "positive"
                              : ex.status === "VETO_BLOCKED" || ex.status === "RISK_REJECTED"
                                ? "negative"
                                : "neutral"
                          }
                        >
                          {labelOrderStatus(ex.status)}
                        </Pill>
                        {ex.reject_reason ? (
                          <div className="mt-0.5 max-w-[260px] truncate text-nano text-negative" title={ex.reject_reason}>
                            {ex.reject_reason}
                          </div>
                        ) : null}
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </MotionPanel>
      </Card>
    </div>
  );
}
