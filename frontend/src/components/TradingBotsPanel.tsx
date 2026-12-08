"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertOctagon,
  Bot,
  Eye,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  StepForward,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiError,
  createTradingBot,
  deleteTradingBot,
  evaluateTradeVeto,
  fetchQuote,
  fetchTradingBotDetail,
  fetchTradingBots,
  runAllTradingBots,
  runTradingBot,
  updateTradingBot,
  type BotRunLogItem,
  type BrokerAccountItem,
  type TradeVetoResult,
  type TradingBotItem,
  type TradingBotsListResponse,
} from "@/lib/api";
import { resolveTradingWriteCapabilities } from "@/lib/tradingWritePolicy";
import { useViewer } from "@/lib/viewer";
import {
  VETO_ACTION_ZH,
  labelOrderStatus,
  normalizeSymbolInput,
  relativeTimeZh,
} from "@/lib/format";
import {
  AnimatedNumber,
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  IconSwap,
  InfoTip,
  useToast,
} from "@/components/motion";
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
  type PillTone,
  formatDateTime,
} from "@/components/ui";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export type BotPrefillDraft = {
  symbol: string;
  strategy_id: string;
  interval: string;
  stop_loss_pct: number;
  take_profit_pct: number;
  cooldown_bars: number;
};

function botStatusMeta(status: string): { label: string; tone: PillTone } {
  switch (status) {
    case "RUNNING":
      return { label: "自动运行中", tone: "positive" };
    case "PAUSED":
      return { label: "已暂停", tone: "neutral" };
    case "HALTED_BY_RISK":
      return { label: "风控熔断暂停", tone: "negative" };
    default:
      return { label: status, tone: "neutral" };
  }
}

function vetoDecisionMeta(decision: string): { label: string; tone: PillTone } {
  switch (decision) {
    case "ALLOW":
      return { label: VETO_ACTION_ZH.ALLOW || "放行", tone: "positive" };
    case "REDUCE_HALF":
    case "HALF":
      return { label: VETO_ACTION_ZH.HALF || "半仓通过", tone: "caution" };
    case "VETO_BLOCK":
    case "BLOCK":
      return { label: VETO_ACTION_ZH.BLOCK || "黑天鹅拦截", tone: "negative" };
    default:
      return { label: decision, tone: "neutral" };
  }
}

function botDetailStatusLabel(status: string): string {
  const s = status.toUpperCase();
  if (s === "NO_SIGNAL") return "无新信号";
  if (s === "DRY_RUN_READY" || s === "READY") return "试跑就绪";
  if (s === "COOLDOWN") return "冷静期内";
  if (s === "SKIPPED") return "已跳过";
  return labelOrderStatus(s);
}

type ConfirmAction =
  | { kind: "delete"; bot: TradingBotItem }
  | { kind: "execute"; bot: TradingBotItem }
  | { kind: "start_live"; bot: TradingBotItem }
  | { kind: "run_all"; count: number };

export default function TradingBotsPanel({
  accounts,
  onOrdersChanged,
  refreshSignal = 0,
  prefillBot,
  onPrefillConsumed,
}: {
  accounts: BrokerAccountItem[];
  onOrdersChanged?: () => void;
  refreshSignal?: number;
  prefillBot?: BotPrefillDraft | null;
  onPrefillConsumed?: () => void;
}) {
  const { toast } = useToast();
  const { runtimeMode } = useViewer();
  const writeCaps = useMemo(() => resolveTradingWriteCapabilities(runtimeMode), [runtimeMode]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<TradingBotsListResponse | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [showAdvancedCreate, setShowAdvancedCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [runningAll, setRunningAll] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [confirmAction, setConfirmAction] = useState<ConfirmAction | null>(null);

  const [expandedBotId, setExpandedBotId] = useState<number | null>(null);
  const [logsByBot, setLogsByBot] = useState<Record<number, BotRunLogItem[]>>({});
  const [loadingLogsId, setLoadingLogsId] = useState<number | null>(null);
  const [lastRunByBot, setLastRunByBot] = useState<Record<number, BotRunLogItem>>({});

  const firstTradableAccountId = useMemo(() => {
    const tradable = accounts.find((a) => a.access_mode !== "READ_ONLY");
    return tradable ? String(tradable.id) : accounts[0] ? String(accounts[0].id) : "";
  }, [accounts]);

  const [form, setForm] = useState({
    name: "",
    account_id: firstTradableAccountId,
    strategy_id: "chanlun_resonance",
    symbols: "BTC-USDT, NVDA",
    interval: "1d",
    risk_per_trade_pct: "1.0",
    stop_loss_pct: "6",
    take_profit_pct: "15",
    cooldown_bars: "2",
    closed_bars_only: true,
    enable_ai_veto: true,
    veto_fail_safe_mode: "DETERMINISTIC_ONLY",
    status: "PAUSED" as "PAUSED" | "RUNNING",
  });

  // Standalone AI Black-Swan Veto sandbox tester
  const [vetoForm, setVetoForm] = useState({
    symbol: "NVDA",
    entry_price: "135",
    stop_loss_price: "126",
    take_profit_price: "156",
    fail_safe_mode: "DETERMINISTIC_ONLY",
  });
  const [fetchingVetoQuote, setFetchingVetoQuote] = useState(false);
  const [testingVeto, setTestingVeto] = useState(false);
  const [vetoResult, setVetoResult] = useState<TradeVetoResult | null>(null);
  const [vetoErr, setVetoErr] = useState<string | null>(null);

  useEffect(() => {
    if (!form.account_id && firstTradableAccountId) {
      setForm((prev) => ({ ...prev, account_id: firstTradableAccountId }));
    }
  }, [firstTradableAccountId, form.account_id]);

  // Apply prefill from Shadow Trading promotion
  useEffect(() => {
    if (!prefillBot) return;
    setForm((prev) => ({
      ...prev,
      name: `${prefillBot.symbol} 晋级机器人`,
      symbols: prefillBot.symbol,
      strategy_id: prefillBot.strategy_id || prev.strategy_id,
      interval: prefillBot.interval || "1d",
      stop_loss_pct: String(Number((prefillBot.stop_loss_pct * 100).toFixed(1))),
      take_profit_pct: String(Number((prefillBot.take_profit_pct * 100).toFixed(1))),
      cooldown_bars: String(prefillBot.cooldown_bars ?? 2),
      status: "PAUSED",
    }));
    setShowCreate(true);
    toast({
      tone: "info",
      title: `已预填影子盘「${prefillBot.symbol}」参数`,
      description: "请核对绑定账户并先执行「试跑预览」。",
    });
    onPrefillConsumed?.();
  }, [prefillBot, onPrefillConsumed, toast]);

  const loadBots = useCallback(async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const res = await fetchTradingBots();
      setData(res);
    } catch (err) {
      setError((err as ApiError).message || "加载自动机器人列表失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadBots(false);
  }, [loadBots]);

  const prevSignalRef = useRef(refreshSignal);
  useEffect(() => {
    if (refreshSignal !== prevSignalRef.current) {
      prevSignalRef.current = refreshSignal;
      loadBots(true);
    }
  }, [refreshSignal, loadBots]);

  const bots = useMemo(() => data?.bots ?? [], [data]);
  const strategies = useMemo(() => data?.strategies ?? [], [data]);
  const selectedCreateAccount = useMemo(
    () => accounts.find((a) => String(a.id) === form.account_id) || null,
    [accounts, form.account_id],
  );

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const normalizedSyms = form.symbols
      .split(/[,，\s]+/)
      .map((s) => normalizeSymbolInput(s))
      .filter(Boolean)
      .join(", ");
    setCreating(true);
    try {
      const res = await createTradingBot({
        name: form.name.trim() || undefined,
        account_id: form.account_id ? Number(form.account_id) : undefined,
        strategy_id: form.strategy_id,
        symbols: normalizedSyms || form.symbols,
        interval: form.interval,
        risk_per_trade_pct: Number(form.risk_per_trade_pct) || 1.0,
        stop_loss_pct: (Number(form.stop_loss_pct) || 6) / 100,
        take_profit_pct: (Number(form.take_profit_pct) || 15) / 100,
        cooldown_bars: Math.max(0, Number(form.cooldown_bars) || 0),
        closed_bars_only: form.closed_bars_only,
        enable_ai_veto: form.enable_ai_veto,
        veto_fail_safe_mode: form.veto_fail_safe_mode,
        status: form.status,
      });
      toast({
        tone: "success",
        title: `已创建机器人「${res.bot.name}」`,
        description: "建议先点「试跑预览（不下单）」验证信号与风控路由。",
      });
      setShowCreate(false);
      setForm((prev) => ({ ...prev, name: "" }));
      await loadBots(true);
    } catch (err) {
      toast({ tone: "danger", title: "创建机器人失败", description: (err as ApiError).message });
    } finally {
      setCreating(false);
    }
  };

  const executeRunBot = async (bot: TradingBotItem, dryRun: boolean) => {
    setBusyId(bot.id);
    setConfirmAction(null);
    try {
      const res = await runTradingBot(bot.id, { dry_run: dryRun, force_refresh: false });
      setLastRunByBot((prev) => ({ ...prev, [bot.id]: res.run_log }));
      toast({
        tone: res.run_log.status === "HALTED" ? "danger" : dryRun ? "info" : "success",
        title: `「${bot.name}」${dryRun ? "试跑完成" : "扫描执行完成"}`,
        description: res.run_log.summary || undefined,
      });
      await loadBots(true);
      if (!dryRun && onOrdersChanged) onOrdersChanged();
      if (expandedBotId === bot.id) {
        const detail = await fetchTradingBotDetail(bot.id).catch(() => null);
        if (detail?.recent_logs) {
          setLogsByBot((prev) => ({ ...prev, [bot.id]: detail.recent_logs || [] }));
        }
      }
    } catch (err) {
      toast({ tone: "danger", title: "执行扫描失败", description: (err as ApiError).message });
    } finally {
      setBusyId(null);
    }
  };

  const executeRunAll = async () => {
    setRunningAll(true);
    setConfirmAction(null);
    try {
      const res = await runAllTradingBots(false);
      toast({
        tone: res.processed === 0 ? "info" : "success",
        title:
          res.processed === 0
            ? "当前没有运行中的自动机器人"
            : `已完成 ${res.processed} 个机器人扫描与风控路由`,
      });
      await loadBots(true);
      if (onOrdersChanged) onOrdersChanged();
    } catch (err) {
      toast({ tone: "danger", title: "批量运行失败", description: (err as ApiError).message });
    } finally {
      setRunningAll(false);
    }
  };

  const executeToggleStatus = async (bot: TradingBotItem) => {
    const next = bot.status === "RUNNING" ? "PAUSED" : "RUNNING";
    setBusyId(bot.id);
    setConfirmAction(null);
    try {
      await updateTradingBot(bot.id, { status: next });
      toast({
        tone: next === "RUNNING" ? "success" : "info",
        title: `机器人「${bot.name}」已${next === "RUNNING" ? "启动自动运行" : "暂停"}`,
      });
      await loadBots(true);
    } catch (err) {
      toast({ tone: "danger", title: "更新状态失败", description: (err as ApiError).message });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleClick = (bot: TradingBotItem) => {
    const willStart = bot.status !== "RUNNING";
    if (willStart && bot.environment === "LIVE") {
      setConfirmAction({ kind: "start_live", bot });
      return;
    }
    executeToggleStatus(bot);
  };

  const executeDelete = async (bot: TradingBotItem) => {
    setBusyId(bot.id);
    setConfirmAction(null);
    try {
      await deleteTradingBot(bot.id);
      if (expandedBotId === bot.id) setExpandedBotId(null);
      toast({ tone: "warn", title: `已删除自动机器人「${bot.name}」` });
      await loadBots(true);
    } catch (err) {
      toast({ tone: "danger", title: "删除机器人失败", description: (err as ApiError).message });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleLogs = async (botId: number) => {
    if (expandedBotId === botId) {
      setExpandedBotId(null);
      return;
    }
    setExpandedBotId(botId);
    setLoadingLogsId(botId);
    try {
      const detail = await fetchTradingBotDetail(botId);
      setLogsByBot((prev) => ({ ...prev, [botId]: detail.recent_logs || [] }));
    } catch (err) {
      toast({ tone: "danger", title: "加载运行日志失败", description: (err as ApiError).message });
    } finally {
      setLoadingLogsId(null);
    }
  };

  const handleAutoFillVetoQuote = async () => {
    const cleanSym = normalizeSymbolInput(vetoForm.symbol);
    if (!cleanSym) return;
    setFetchingVetoQuote(true);
    setVetoErr(null);
    try {
      const q = await fetchQuote(cleanSym);
      if (q.price && Number.isFinite(q.price) && q.price > 0) {
        const px = q.price;
        const decimals = px >= 100 ? 2 : px >= 1 ? 3 : 4;
        setVetoForm((prev) => ({
          ...prev,
          symbol: cleanSym,
          entry_price: px.toFixed(decimals),
          stop_loss_price: (px * 0.94).toFixed(decimals),
          take_profit_price: (px * 1.15).toFixed(decimals),
        }));
        toast({ tone: "success", title: `已填入 ${cleanSym} 最新价并测算止损/止盈` });
      } else {
        toast({ tone: "warn", title: `未取到 ${cleanSym} 有效报价` });
      }
    } catch (err) {
      toast({ tone: "danger", title: "拉取报价失败", description: (err as ApiError).message });
    } finally {
      setFetchingVetoQuote(false);
    }
  };

  const handleTestVeto = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanSym = normalizeSymbolInput(vetoForm.symbol);
    if (!cleanSym) return;
    if (cleanSym !== vetoForm.symbol) {
      setVetoForm((prev) => ({ ...prev, symbol: cleanSym }));
    }
    setTestingVeto(true);
    setVetoErr(null);
    try {
      const res = await evaluateTradeVeto({
        symbol: cleanSym,
        side: "BUY",
        strategy_id: "manual_veto_check",
        entry_price: vetoForm.entry_price ? Number(vetoForm.entry_price) : null,
        stop_loss_price: vetoForm.stop_loss_price ? Number(vetoForm.stop_loss_price) : null,
        take_profit_price: vetoForm.take_profit_price ? Number(vetoForm.take_profit_price) : null,
        fail_safe_mode: vetoForm.fail_safe_mode,
        enable_llm: true,
      });
      setVetoResult(res);
    } catch (err) {
      setVetoErr((err as ApiError).message || "黑天鹅 Veto 审查失败");
    } finally {
      setTestingVeto(false);
    }
  };

  if (loading && !data) {
    return (
      <Card>
        <LoadingBlock label="正在加载自动交易机器人与 Veto 状态…" rows={5} />
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <ErrorBlock title="加载自动机器人失败" message={error} onRetry={() => loadBots(false)} />
      </Card>
    );
  }

  const runningCount = data?.running_count ?? 0;

  return (
    <div className={clsx("space-y-3 transition-opacity duration-fast", refreshing && "opacity-75")}>
      {/* KPI Row */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">自动运行中机器人</span>
            <Bot className="h-3.5 w-3.5 text-accent" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">
            <AnimatedNumber value={runningCount} format={(v) => String(Math.round(v))} />
          </div>
          <div className="mt-1 text-nano text-muted">总计配置 {data?.count ?? 0} 个 · 服从三档模式与硬风控</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">累计捕获交易信号</span>
            <Sparkles className="h-3.5 w-3.5 text-positive" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">
            <AnimatedNumber value={data?.total_signals ?? 0} format={(v) => String(Math.round(v))} />
          </div>
          <div className="mt-1 text-nano text-muted">仅基于已闭合 K 线确定性策略计算</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
              <span>AI Veto 拦截黑天鹅</span>
              <InfoTip text="每笔机器人开仓信号均先经过黑天鹅风控官审查（48h 财报黑窗、退市/监管/黑客快讯与反方逻辑质询），可放行、半仓通过或直接否决。" />
            </span>
            <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
          </div>
          <div
            className={clsx(
              "num mt-1 text-h2 font-semibold",
              (data?.total_veto_blocks ?? 0) > 0 ? "text-caution" : "text-ink",
            )}
          >
            <AnimatedNumber value={data?.total_veto_blocks ?? 0} format={(v) => String(Math.round(v))} />
          </div>
          <div className="mt-1 text-nano text-muted">48h 财报黑窗 / 重大负面快讯 / 反方否决</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">风控熔断暂停</span>
            <AlertOctagon className="h-3.5 w-3.5 text-negative" aria-hidden />
          </div>
          <div
            className={clsx(
              "num mt-1 text-h2 font-semibold",
              (data?.halted_count ?? 0) > 0 ? "text-negative" : "text-ink",
            )}
          >
            <AnimatedNumber value={data?.halted_count ?? 0} format={(v) => String(Math.round(v))} />
          </div>
          <div className="mt-1 text-nano text-muted">触发全局 Kill-Switch 时自动安全锁定</div>
        </Card>
      </div>

      {/* Main Bot Console Card */}
      <Card>
        <CardHeader
          title="自动化交易机器人控制台"
          description="确定性策略产出信号与止损止盈 → AI 黑天鹅 Veto 审查（放行/半仓/拦截）→ 硬风控闸门 → 按当前安全模式落单或待审。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setConfirmAction({ kind: "run_all", count: runningCount })}
                loading={runningAll}
                disabled={runningCount === 0 || !writeCaps.canMutateBots}
                title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                icon={<StepForward className="h-3.5 w-3.5 text-accent" aria-hidden />}
              >
                执行全部运行中 ({runningCount})
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => loadBots(true)}
                loading={refreshing}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              >
                刷新
              </Button>
              <Button
                size="sm"
                variant="primary"
                onClick={() => setShowCreate((v) => !v)}
                disabled={!writeCaps.canMutateBots}
                title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                icon={
                  <Plus
                    className={clsx(
                      "h-3.5 w-3.5 transition-transform duration-fast ease-snappy",
                      showCreate && "rotate-45",
                    )}
                    aria-hidden
                  />
                }
              >
                {showCreate ? "收起配置" : "新建交易机器人"}
              </Button>
            </div>
          }
        />

        {!writeCaps.canMutateBots ? (
          <div className="px-3 pb-2">
            <Notice tone="info" title="本地研究模式已禁用交易机器人创建与执行">
              {writeCaps.frozenAdminReasonZh}
            </Notice>
          </div>
        ) : null}

        {/* Collapsible Create Bot Drawer */}
        <Collapsible open={showCreate && writeCaps.canMutateBots}>
          <form
            onSubmit={handleCreate}
            className="mx-3 mb-3 space-y-3 rounded-control border border-accent/35 bg-panelAlt p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
                <Bot className="h-4 w-4 text-accent" aria-hidden />
                配置新的自动交易机器人
              </div>
              <span className="text-nano text-muted">
                默认以「暂停」状态创建，建议先执行「试跑预览（不下单）」无误后再启动
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-4">
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">机器人名称</label>
                <input
                  value={form.name}
                  onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                  placeholder="留空按策略与标的自动命名"
                  className={INPUT}
                />
              </div>

              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">绑定交易账户</label>
                <select
                  value={form.account_id}
                  onChange={(e) => setForm((p) => ({ ...p, account_id: e.target.value }))}
                  className={INPUT}
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={String(a.id)}>
                      {a.name} [{a.environment === "LIVE" ? "实盘 LIVE" : a.environment} ·{" "}
                      {a.access_mode === "READ_ONLY" ? "只读" : "可交易"}]
                    </option>
                  ))}
                </select>
                {selectedCreateAccount?.access_mode === "READ_ONLY" ? (
                  <p className="mt-1 text-nano text-caution">所选账户当前为只读模式，可先试跑预览。</p>
                ) : null}
              </div>

              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">确定性策略引擎</label>
                <select
                  value={form.strategy_id}
                  onChange={(e) => setForm((p) => ({ ...p, strategy_id: e.target.value }))}
                  className={INPUT}
                >
                  {strategies.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">
                  监控标的池（逗号分隔）<span className="text-negative">*</span>
                </label>
                <input
                  value={form.symbols}
                  onChange={(e) => setForm((p) => ({ ...p, symbols: e.target.value }))}
                  placeholder="BTC-USDT, 腾讯, NVDA"
                  required
                  className={INPUT}
                />
              </div>
            </div>

            {/* Collapsible advanced risk parameters */}
            <div className="rounded-control border border-line bg-panelSolid px-3 py-2">
              <button
                type="button"
                onClick={() => setShowAdvancedCreate((v) => !v)}
                aria-expanded={showAdvancedCreate}
                className="pressable flex w-full flex-wrap items-center justify-between gap-2 text-left text-micro text-inkSoft hover:text-ink"
              >
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <SlidersHorizontal className="h-3.5 w-3.5 text-accent" aria-hidden />
                  风控与执行细节
                  <span className="font-normal text-muted">
                    （{form.interval === "1d" ? "日线" : "60分钟"} · 单笔风险 {form.risk_per_trade_pct}% · 止损 {form.stop_loss_pct}% / 止盈 {form.take_profit_pct}% · 冷静期 {form.cooldown_bars} 根）
                  </span>
                </span>
                <span className="inline-flex items-center gap-1 text-nano text-accent">
                  {showAdvancedCreate ? "收起" : "展开调整"}
                  <ChevronToggle open={showAdvancedCreate} />
                </span>
              </button>

              <Collapsible open={showAdvancedCreate}>
                <div className="mt-2.5 grid gap-3 border-t border-line/60 pt-2.5 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6">
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">K 线周期</label>
                    <select
                      value={form.interval}
                      onChange={(e) => setForm((p) => ({ ...p, interval: e.target.value }))}
                      className={INPUT}
                    >
                      <option value="1d">日线（1d · 推荐）</option>
                      <option value="60m">60 分钟（60m）</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">单笔风险预算 %</label>
                    <input
                      type="number"
                      min={0.1}
                      max={5}
                      step="0.1"
                      value={form.risk_per_trade_pct}
                      onChange={(e) => setForm((p) => ({ ...p, risk_per_trade_pct: e.target.value }))}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">兜底止损 %</label>
                    <input
                      type="number"
                      min={0.5}
                      max={50}
                      step="0.5"
                      value={form.stop_loss_pct}
                      onChange={(e) => setForm((p) => ({ ...p, stop_loss_pct: e.target.value }))}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">目标止盈 %</label>
                    <input
                      type="number"
                      min={1}
                      max={200}
                      step="0.5"
                      value={form.take_profit_pct}
                      onChange={(e) => setForm((p) => ({ ...p, take_profit_pct: e.target.value }))}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">止损冷静期（根）</label>
                    <input
                      type="number"
                      min={0}
                      max={30}
                      step="1"
                      value={form.cooldown_bars}
                      onChange={(e) => setForm((p) => ({ ...p, cooldown_bars: e.target.value }))}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">LLM 故障降级</label>
                    <select
                      value={form.veto_fail_safe_mode}
                      onChange={(e) => setForm((p) => ({ ...p, veto_fail_safe_mode: e.target.value }))}
                      className={INPUT}
                    >
                      <option value="DETERMINISTIC_ONLY">保留确定性硬规则继续</option>
                      <option value="FORCE_SEMI_AUTO">保守降级为待人工确认</option>
                    </select>
                  </div>
                </div>
              </Collapsible>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={form.enable_ai_veto}
                    onChange={(e) => setForm((p) => ({ ...p, enable_ai_veto: e.target.checked }))}
                    className="h-3.5 w-3.5 rounded border-lineStrong accent-accent"
                  />
                  启用 AI 黑天鹅与反方 Veto（强烈推荐）
                </label>
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={form.closed_bars_only}
                    onChange={(e) => setForm((p) => ({ ...p, closed_bars_only: e.target.checked }))}
                    className="h-3.5 w-3.5 rounded border-lineStrong accent-accent"
                  />
                  仅闭合 K 线评估信号
                </label>
                <label className="inline-flex items-center gap-1.5 text-micro text-inkSoft">
                  初始状态：
                  <select
                    value={form.status}
                    onChange={(e) => setForm((p) => ({ ...p, status: e.target.value as "PAUSED" | "RUNNING" }))}
                    className="rounded-control border border-lineStrong bg-panelSolid px-2 py-0.5 text-micro text-ink"
                  >
                    <option value="PAUSED">创建后暂停（先试跑预览）</option>
                    <option value="RUNNING">立即投入调度运行</option>
                  </select>
                </label>
              </div>

              <div className="flex items-center gap-2">
                <Button type="button" size="sm" variant="secondary" onClick={() => setShowCreate(false)}>
                  取消
                </Button>
                <Button
                  type="submit"
                  size="sm"
                  variant="primary"
                  loading={creating}
                  icon={<Plus className="h-3.5 w-3.5" aria-hidden />}
                >
                  保存机器人
                </Button>
              </div>
            </div>
          </form>
        </Collapsible>

        {/* Bots List */}
        {bots.length === 0 ? (
          <EmptyBlock
            title="尚未创建自动化交易机器人"
            description="点击上方「新建交易机器人」，将已验证的缠论或共振策略绑定至模拟盘/测试网，并启用 AI 黑天鹅 Veto 守护。"
            action={
              <Button
                size="sm"
                variant="primary"
                disabled={!writeCaps.canMutateBots}
                title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                onClick={() => setShowCreate(true)}
              >
                立即新建机器人
              </Button>
            }
          />
        ) : (
          <div className="space-y-3 p-3">
            {bots.map((bot) => {
              const sm = botStatusMeta(bot.status);
              const isBusy = busyId === bot.id;
              const expanded = expandedBotId === bot.id;
              const latestLog = lastRunByBot[bot.id];
              const botLogs = logsByBot[bot.id];

              return (
                <div
                  key={bot.id}
                  className={clsx(
                    "rounded-control border bg-panelSolid p-3 transition-colors duration-fast",
                    bot.status === "HALTED_BY_RISK"
                      ? "border-negative/45 bg-negativeSoft/15"
                      : bot.status === "RUNNING"
                        ? "border-positive/40"
                        : "border-line",
                  )}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-body font-semibold text-ink">{bot.name}</span>
                        <Pill tone={sm.tone}>{sm.label}</Pill>
                        <Badge tone="neutral">{bot.interval === "1d" ? "日线" : bot.interval}</Badge>
                        {bot.strategy_version_id ? (
                          <Badge tone="accent" className="num">
                            策略版本 v#{bot.strategy_version_id}
                          </Badge>
                        ) : null}
                        {bot.approval_id ? (
                          <Pill tone="positive" className="num">
                            实盘授权 #{bot.approval_id}
                          </Pill>
                        ) : null}
                        {bot.enforce_trade_laws ? (
                          <Badge tone="neutral">18 条铁律必检</Badge>
                        ) : null}
                        {bot.enable_ai_veto ? (
                          <Pill tone="accent">
                            <ShieldCheck className="h-3 w-3" aria-hidden />
                            AI 黑天鹅 Veto
                          </Pill>
                        ) : (
                          <Badge tone="neutral">Veto 关闭</Badge>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
                        <span>
                          账户：{bot.account_name}（{bot.environment === "LIVE" ? "实盘 LIVE" : bot.environment || "模拟盘"}）
                        </span>
                        <span>·</span>
                        <span>策略：{bot.strategy_name}</span>
                        <span>·</span>
                        <span className="num">
                          单笔风险 {bot.risk_per_trade_pct}% · 止损 {(bot.stop_loss_pct * 100).toFixed(1)}% / 止盈{" "}
                          {(bot.take_profit_pct * 100).toFixed(1)}%
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1 pt-0.5">
                        {bot.symbols.map((sym) => (
                          <Link
                            key={sym}
                            href={`/trend?symbol=${encodeURIComponent(sym)}`}
                            className="pressable num rounded bg-panelAlt px-1.5 py-0.5 text-nano font-semibold text-accent hover:underline"
                          >
                            {sym}
                          </Link>
                        ))}
                      </div>
                    </div>

                    {/* Visually separated Safe Dry-Run vs Execute/Start/Delete */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => executeRunBot(bot, true)}
                        loading={isBusy}
                        disabled={!writeCaps.canMutateBots}
                        title={
                          !writeCaps.canMutateBots
                            ? writeCaps.frozenAdminReasonZh
                            : "只跑完整信号、AI Veto 与风控评估，绝不生成委托也不扣减资金"
                        }
                        icon={<Eye className="h-3.5 w-3.5 text-accent" aria-hidden />}
                      >
                        试跑预览（不下单）
                      </Button>

                      <div className="flex flex-wrap items-center gap-1 border-l border-line pl-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setConfirmAction({ kind: "execute", bot })}
                          loading={isBusy}
                          disabled={!writeCaps.canMutateBots}
                          title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                          icon={<StepForward className="h-3.5 w-3.5" aria-hidden />}
                        >
                          立即执行扫描
                        </Button>
                        <Button
                          size="sm"
                          variant={bot.status === "RUNNING" ? "ghost" : "primary"}
                          onClick={() => handleToggleClick(bot)}
                          disabled={isBusy || !writeCaps.canMutateBots}
                          title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                          icon={
                            <IconSwap
                              active={bot.status === "RUNNING"}
                              className="h-3.5 w-3.5"
                              onIcon={<Pause className="h-3.5 w-3.5" />}
                              offIcon={<Play className="h-3.5 w-3.5" />}
                            />
                          }
                        >
                          {bot.status === "RUNNING" ? "暂停" : "启动"}
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => handleToggleLogs(bot.id)}>
                          运行日志
                          <ChevronToggle open={expanded} />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setConfirmAction({ kind: "delete", bot })}
                          disabled={isBusy || !writeCaps.canMutateBots}
                          title={!writeCaps.canMutateBots ? writeCaps.frozenAdminReasonZh : undefined}
                          ariaLabel="删除机器人"
                        >
                          <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                        </Button>
                      </div>
                    </div>
                  </div>

                  {bot.halt_reason ? (
                    <div className="mt-2 rounded border border-negative/30 bg-negativeSoft/60 px-2.5 py-1.5 text-micro text-negative">
                      熔断暂停原因：{bot.halt_reason}
                    </div>
                  ) : null}

                  <div className="mt-2.5 grid grid-cols-2 gap-2 rounded-control bg-panelAlt px-2.5 py-2 text-nano sm:grid-cols-4">
                    <div>
                      <span className="text-muted">累计扫描轮次：</span>
                      <span className="num font-semibold text-ink">{bot.total_runs}</span>
                    </div>
                    <div>
                      <span className="text-muted">触发信号：</span>
                      <span className="num font-semibold text-ink">{bot.total_signals}</span>
                    </div>
                    <div>
                      <span className="text-muted">落单/待审：</span>
                      <span className="num font-semibold text-positive">{bot.total_orders}</span>
                    </div>
                    <div>
                      <span className="text-muted">Veto 拦截：</span>
                      <span className="num font-semibold text-caution">{bot.total_veto_blocks}</span>
                    </div>
                  </div>

                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
                    <span>{bot.last_run_summary || "尚未运行过扫描"}</span>
                    <span className="num">
                      {bot.last_run_at
                        ? `最近运行于 ${relativeTimeZh(bot.last_run_at)}`
                        : `创建于 ${formatDateTime(bot.created_at)}`}
                    </span>
                  </div>

                  {/* Closable Inline Dry-Run / Execution Audit Result */}
                  <Collapsible open={Boolean(latestLog && latestLog.details.length > 0)}>
                    {latestLog && latestLog.details.length > 0 ? (
                      <div className="mt-2.5 rounded-control border border-accent/30 bg-accentSoft/20 p-2.5">
                        <div className="mb-1.5 flex items-center justify-between gap-2 text-micro font-semibold text-ink">
                          <span>
                            本次{latestLog.dry_run ? "试跑预览（不下单）" : "实盘/模拟执行"}逐标的审计结果
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="num text-nano font-normal text-muted">
                              {formatDateTime(latestLog.created_at)}
                            </span>
                            <button
                              type="button"
                              aria-label="关闭审计结果"
                              onClick={() =>
                                setLastRunByBot((prev) => {
                                  const next = { ...prev };
                                  delete next[bot.id];
                                  return next;
                                })
                              }
                              className="pressable rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
                            >
                              <X className="h-3.5 w-3.5" aria-hidden />
                            </button>
                          </div>
                        </div>
                        <div className="space-y-1.5">
                          {latestLog.details.map((d, idx) => (
                            <div
                              key={`${d.symbol}-${idx}`}
                              className="flex flex-wrap items-center justify-between gap-2 rounded border border-line bg-panelSolid px-2.5 py-1.5 text-nano"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="num font-semibold text-ink">{d.symbol}</span>
                                {d.bar_label ? <span className="num text-muted">{d.bar_label}</span> : null}
                                <Badge
                                  tone={
                                    d.status.includes("VETO") || d.status.includes("REJECTED")
                                      ? "negative"
                                      : d.status.includes("FILLED") || d.status.includes("READY")
                                        ? "positive"
                                        : "neutral"
                                  }
                                >
                                  {botDetailStatusLabel(d.status)}
                                </Badge>
                                {d.veto ? (
                                  <Pill tone={vetoDecisionMeta(d.veto.decision).tone}>
                                    风控官 {vetoDecisionMeta(d.veto.decision).label} (风险 {d.veto.risk_score})
                                  </Pill>
                                ) : null}
                              </div>
                              <span className="text-inkSoft">{d.message}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </Collapsible>

                  {/* Smooth Collapsible Run History */}
                  <Collapsible open={expanded}>
                    <div className="mt-3 border-t border-line pt-2.5">
                      <div className="mb-1.5 text-micro font-semibold text-ink">历史运行审计记录</div>
                      {loadingLogsId === bot.id ? (
                        <LoadingBlock label="正在加载运行日志…" rows={3} />
                      ) : !botLogs || botLogs.length === 0 ? (
                        <div className="rounded bg-panelAlt px-3 py-2 text-nano text-muted">
                          暂无历史运行记录，请先点击「试跑预览（不下单）」或「立即执行扫描」。
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          {botLogs.map((lg) => (
                            <div key={lg.id} className="rounded border border-line bg-panelAlt/60 px-2.5 py-2 text-nano">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5">
                                  <Badge tone={lg.dry_run ? "neutral" : "accent"}>
                                    {lg.dry_run ? "试跑预览" : "正式执行"}
                                  </Badge>
                                  <span className="font-medium text-ink">{lg.summary}</span>
                                </div>
                                <span className="num text-muted">{formatDateTime(lg.created_at)}</span>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </Collapsible>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {/* Standalone AI Black-Swan & Devil's Advocate Veto Tester */}
      <Card>
        <CardHeader
          title="AI 黑天鹅风控官 Veto 试测器"
          description="对任意准备开仓的标的执行即席检查：确定性硬规则（48h 财报黑窗 + 退市/黑客/监管快讯）+ 反方质询 + 可选大模型复核。"
        />
        <form onSubmit={handleTestVeto} className="space-y-3 p-3">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div>
              <div className="mb-1 flex items-center justify-between">
                <label className="text-micro font-medium text-inkSoft">待检标的</label>
                <button
                  type="button"
                  onClick={handleAutoFillVetoQuote}
                  disabled={fetchingVetoQuote}
                  className="pressable text-nano font-medium text-accent hover:underline disabled:opacity-50"
                >
                  {fetchingVetoQuote ? "拉取中…" : "取现价"}
                </button>
              </div>
              <input
                value={vetoForm.symbol}
                onChange={(e) => setVetoForm((p) => ({ ...p, symbol: e.target.value }))}
                placeholder="NVDA / 腾讯 / BTC-USDT"
                required
                className={INPUT}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">计划入场价</label>
              <input
                type="number"
                step="any"
                value={vetoForm.entry_price}
                onChange={(e) => setVetoForm((p) => ({ ...p, entry_price: e.target.value }))}
                className={clsx(INPUT, "num")}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">结构止损价</label>
              <input
                type="number"
                step="any"
                value={vetoForm.stop_loss_price}
                onChange={(e) => setVetoForm((p) => ({ ...p, stop_loss_price: e.target.value }))}
                className={clsx(INPUT, "num")}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">目标止盈价</label>
              <input
                type="number"
                step="any"
                value={vetoForm.take_profit_price}
                onChange={(e) => setVetoForm((p) => ({ ...p, take_profit_price: e.target.value }))}
                className={clsx(INPUT, "num")}
              />
            </div>
            <div className="flex items-end">
              <Button
                type="submit"
                variant="primary"
                size="sm"
                loading={testingVeto}
                className="w-full justify-center"
                icon={<ShieldAlert className="h-3.5 w-3.5" aria-hidden />}
              >
                执行黑天鹅 Veto 审查
              </Button>
            </div>
          </div>

          {vetoErr ? (
            <Notice tone="danger" shake>
              {vetoErr}
            </Notice>
          ) : null}

          <Collapsible open={Boolean(vetoResult)}>
            {vetoResult ? (
              <div className="space-y-2.5 rounded-control border border-line bg-panelAlt p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="num text-body font-semibold text-ink">{vetoResult.symbol}</span>
                    <Pill tone={vetoDecisionMeta(vetoResult.decision).tone}>
                      {vetoDecisionMeta(vetoResult.decision).label}
                    </Pill>
                    <span className="num text-micro font-semibold text-inkSoft">
                      综合风险分 {vetoResult.risk_score} / 100
                    </span>
                    <Badge tone="neutral">已扫快讯 {vetoResult.news_checked_count} 条</Badge>
                    {vetoResult.next_earnings_days !== null ? (
                      <Badge tone={vetoResult.next_earnings_days <= 2 ? "negative" : "neutral"}>
                        财报倒计时 {vetoResult.next_earnings_days} 天
                      </Badge>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    aria-label="收起审查结果"
                    onClick={() => setVetoResult(null)}
                    className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
                  >
                    <X className="h-3.5 w-3.5" aria-hidden />
                  </button>
                </div>

                <p className="text-micro text-ink">{vetoResult.reason}</p>

                {vetoResult.triggered_rules.length > 0 ? (
                  <div className="space-y-1">
                    <div className="text-nano font-semibold text-negative">命中的确定性硬风控规则：</div>
                    {vetoResult.triggered_rules.map((r, i) => (
                      <div
                        key={`${r.rule}-${i}`}
                        className="rounded border border-negative/30 bg-negativeSoft/45 px-2.5 py-1 text-nano text-negative"
                      >
                        [{r.label}] {r.detail}
                      </div>
                    ))}
                  </div>
                ) : null}

                {vetoResult.devils_advocate.length > 0 ? (
                  <div className="space-y-1">
                    <div className="text-nano font-semibold text-inkSoft">反方质询要点：</div>
                    <ul className="list-disc space-y-0.5 pl-4 text-micro text-inkSoft">
                      {vetoResult.devils_advocate.map((q, idx) => (
                        <li key={idx}>{q}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
          </Collapsible>
        </form>
      </Card>

      {/* Anti-misclick Confirmation Dialog */}
      <ConfirmDialog
        open={confirmAction !== null}
        tone={
          confirmAction?.kind === "delete" ||
          confirmAction?.kind === "start_live" ||
          (confirmAction?.kind === "execute" && confirmAction.bot.environment === "LIVE")
            ? "danger"
            : "warn"
        }
        title={
          confirmAction?.kind === "delete"
            ? `确认删除机器人「${confirmAction.bot.name}」？`
            : confirmAction?.kind === "start_live"
              ? `确认启动实盘机器人「${confirmAction.bot.name}」？`
              : confirmAction?.kind === "execute"
                ? `确认立即执行「${confirmAction.bot.name}」扫描？`
                : `确认立即执行全部 ${confirmAction?.count ?? 0} 个运行中机器人？`
        }
        description={
          confirmAction?.kind === "delete"
            ? "删除后该机器人的配置与运行历史将被移除，且无法撤销。"
            : confirmAction?.kind === "start_live"
              ? `该机器人绑定实盘账户（${confirmAction.bot.account_name} · LIVE）。启动后将按调度周期持续扫描并提交风控校验。`
              : confirmAction?.kind === "execute"
                ? `将对 ${confirmAction.bot.symbols.join("、")} 执行正式扫描（目标账户：${confirmAction.bot.account_name} · ${confirmAction.bot.environment || "PAPER"}）。若只想检查信号而不下单，请使用「试跑预览（不下单）」。`
                : "将对所有处于运行状态的机器人执行一次正式信号扫描，通过风控与 Veto 的信号将按全局安全模式进入待确认队列或直接报单。"
        }
        confirmLabel={
          confirmAction?.kind === "delete"
            ? "确认删除"
            : confirmAction?.kind === "start_live"
              ? "确认启动实盘机器人"
              : "确认立即执行"
        }
        cancelLabel="取消"
        loading={busyId !== null || runningAll}
        onConfirm={() => {
          if (!confirmAction) return;
          if (confirmAction.kind === "delete") executeDelete(confirmAction.bot);
          else if (confirmAction.kind === "execute") executeRunBot(confirmAction.bot, false);
          else if (confirmAction.kind === "start_live") executeToggleStatus(confirmAction.bot);
          else executeRunAll();
        }}
        onCancel={() => setConfirmAction(null)}
      />
    </div>
  );
}
