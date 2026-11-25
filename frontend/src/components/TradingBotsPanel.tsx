"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertOctagon,
  Bot,
  ChevronDown,
  ChevronUp,
  Eye,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  StepForward,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  createTradingBot,
  deleteTradingBot,
  evaluateTradeVeto,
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
  "w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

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
      return { label: "ALLOW · 放行", tone: "positive" };
    case "REDUCE_HALF":
      return { label: "REDUCE_HALF · 半仓保护", tone: "caution" };
    case "VETO_BLOCK":
      return { label: "VETO_BLOCK · 黑天鹅拦截", tone: "negative" };
    default:
      return { label: decision, tone: "neutral" };
  }
}

export default function TradingBotsPanel({
  accounts,
  onOrdersChanged,
}: {
  accounts: BrokerAccountItem[];
  onOrdersChanged?: () => void;
}) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<TradingBotsListResponse | null>(null);

  const [toast, setToast] = useState<{
    tone: "success" | "warn" | "danger" | "info";
    text: string;
  } | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [runningAll, setRunningAll] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  const [expandedBotId, setExpandedBotId] = useState<number | null>(null);
  const [logsByBot, setLogsByBot] = useState<Record<number, BotRunLogItem[]>>({});
  const [loadingLogsId, setLoadingLogsId] = useState<number | null>(null);
  const [lastRunByBot, setLastRunByBot] = useState<Record<number, BotRunLogItem>>({});

  const [form, setForm] = useState({
    name: "",
    account_id: accounts[0] ? String(accounts[0].id) : "",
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
  const [testingVeto, setTestingVeto] = useState(false);
  const [vetoResult, setVetoResult] = useState<TradeVetoResult | null>(null);
  const [vetoErr, setVetoErr] = useState<string | null>(null);

  useEffect(() => {
    if (!form.account_id && accounts.length > 0) {
      setForm((prev) => ({ ...prev, account_id: String(accounts[0].id) }));
    }
  }, [accounts, form.account_id]);

  const loadBots = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const res = await fetchTradingBots();
      setData(res);
    } catch (err) {
      setError((err as ApiError).message || "加载自动机器人列表失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadBots(false);
  }, [loadBots]);

  const bots = useMemo(() => data?.bots ?? [], [data]);
  const strategies = useMemo(() => data?.strategies ?? [], [data]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setToast(null);
    try {
      const res = await createTradingBot({
        name: form.name.trim() || undefined,
        account_id: form.account_id ? Number(form.account_id) : undefined,
        strategy_id: form.strategy_id,
        symbols: form.symbols,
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
      setToast({
        tone: "success",
        text: `已创建自动机器人「${res.bot.name}」（状态：${res.bot.status === "RUNNING" ? "自动运行中" : "已暂停"}），建议先点「试跑 Dry-Run」校验信号与风控路由。`,
      });
      setShowCreate(false);
      setForm((prev) => ({ ...prev, name: "" }));
      await loadBots(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "创建机器人失败" });
    } finally {
      setCreating(false);
    }
  };

  const handleRunBot = async (bot: TradingBotItem, dryRun: boolean) => {
    setBusyId(bot.id);
    setToast(null);
    try {
      const res = await runTradingBot(bot.id, { dry_run: dryRun, force_refresh: false });
      setLastRunByBot((prev) => ({ ...prev, [bot.id]: res.run_log }));
      setToast({
        tone: res.run_log.status === "HALTED" ? "danger" : dryRun ? "info" : "success",
        text: `「${bot.name}」${res.run_log.summary || "扫描完成"}`,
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
      setToast({ tone: "danger", text: (err as ApiError).message || "执行扫描失败" });
    } finally {
      setBusyId(null);
    }
  };

  const handleRunAll = async () => {
    setRunningAll(true);
    setToast(null);
    try {
      const res = await runAllTradingBots(false);
      setToast({
        tone: "success",
        text:
          res.processed === 0
            ? "当前没有处于 RUNNING 状态的自动机器人。"
            : `已完成 ${res.processed} 个运行中机器人的信号扫描、Veto 审查与合规路由。`,
      });
      await loadBots(true);
      if (onOrdersChanged) onOrdersChanged();
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "批量运行失败" });
    } finally {
      setRunningAll(false);
    }
  };

  const handleToggleStatus = async (bot: TradingBotItem) => {
    const next = bot.status === "RUNNING" ? "PAUSED" : "RUNNING";
    setBusyId(bot.id);
    setToast(null);
    try {
      await updateTradingBot(bot.id, { status: next });
      setToast({
        tone: next === "RUNNING" ? "success" : "info",
        text: `机器人「${bot.name}」已${next === "RUNNING" ? "恢复自动运行" : "暂停"}。`,
      });
      await loadBots(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "更新状态失败" });
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (bot: TradingBotItem) => {
    setBusyId(bot.id);
    setToast(null);
    try {
      await deleteTradingBot(bot.id);
      if (expandedBotId === bot.id) setExpandedBotId(null);
      setToast({ tone: "warn", text: `已删除自动机器人「${bot.name}」。` });
      await loadBots(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "删除机器人失败" });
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
      setToast({ tone: "danger", text: (err as ApiError).message || "加载运行日志失败" });
    } finally {
      setLoadingLogsId(null);
    }
  };

  const handleTestVeto = async (e: React.FormEvent) => {
    e.preventDefault();
    setTestingVeto(true);
    setVetoErr(null);
    try {
      const res = await evaluateTradeVeto({
        symbol: vetoForm.symbol.trim().toUpperCase(),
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

  return (
    <div className="space-y-3">
      {/* KPI Row */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">自动运行中机器人</span>
            <Bot className="h-3.5 w-3.5 text-accent" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">{data?.running_count ?? 0}</div>
          <div className="mt-1 text-nano text-muted">总计配置 {data?.count ?? 0} 个 · 严格服从三档模式与硬风控</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">累计捕获交易信号</span>
            <Sparkles className="h-3.5 w-3.5 text-positive" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">{data?.total_signals ?? 0}</div>
          <div className="mt-1 text-nano text-muted">仅基于已闭合 K 线确定性策略计算</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">AI Veto 拦截黑天鹅</span>
            <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
          </div>
          <div
            className={clsx(
              "num mt-1 text-h2 font-semibold",
              (data?.total_veto_blocks ?? 0) > 0 ? "text-caution" : "text-ink",
            )}
          >
            {data?.total_veto_blocks ?? 0}
          </div>
          <div className="mt-1 text-nano text-muted">48h 财报黑窗 / 重大负面快讯 / LLM 反方否决</div>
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
            {data?.halted_count ?? 0}
          </div>
          <div className="mt-1 text-nano text-muted">触发全局 Kill-Switch 时自动安全锁定</div>
        </Card>
      </div>

      {/* Main Bot Console Card */}
      <Card>
        <CardHeader
          title="自动化交易机器人控制台（Auto-Trading Runner）"
          description="确定性策略产出精确信号与止损止盈 → AI 黑天鹅 Veto 审查（ALLOW/HALF/BLOCK）→ 硬风控 RiskGuard 闸门 → 按当前安全模式落单或推送待人工确认。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleRunAll}
                loading={runningAll}
                disabled={(data?.running_count ?? 0) === 0}
              >
                <StepForward className="h-3.5 w-3.5 text-accent" aria-hidden />
                执行全部运行中机器人
              </Button>
              <Button size="sm" variant="secondary" onClick={() => loadBots(false)} loading={loading}>
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                刷新
              </Button>
              <Button size="sm" variant="primary" onClick={() => setShowCreate((v) => !v)}>
                <Plus className="h-3.5 w-3.5" aria-hidden />
                {showCreate ? "收起配置" : "新建交易机器人"}
              </Button>
            </div>
          }
        />

        {toast ? (
          <div className="px-3 pb-2">
            <Notice tone={toast.tone}>{toast.text}</Notice>
          </div>
        ) : null}

        {/* Create Bot Drawer */}
        {showCreate ? (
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
                推荐先绑定本地模拟盘 / 测试网并勾选 AI 黑天鹅 Veto，试跑 Dry-Run 无误后再开启运行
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
                      {a.name} [{a.environment} · {a.access_mode === "READ_ONLY" ? "只读" : "可交易"}]
                    </option>
                  ))}
                </select>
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
                  placeholder="BTC-USDT, ETH-USDT, NVDA"
                  required
                  className={INPUT}
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6">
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
                <label className="mb-1 block text-micro font-medium text-inkSoft">LLM Veto 故障降级</label>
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

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={form.enable_ai_veto}
                    onChange={(e) => setForm((p) => ({ ...p, enable_ai_veto: e.target.checked }))}
                    className="h-3.5 w-3.5 rounded border-lineStrong accent-accent"
                  />
                  启用 AI 黑天鹅与魔鬼代言人 Veto（强烈推荐）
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
                    className="rounded-control border border-lineStrong bg-white px-2 py-0.5 text-micro text-ink"
                  >
                    <option value="PAUSED">创建后暂停（先试跑）</option>
                    <option value="RUNNING">立即投入调度运行</option>
                  </select>
                </label>
              </div>

              <div className="flex items-center gap-2">
                <Button type="button" size="sm" variant="secondary" onClick={() => setShowCreate(false)}>
                  取消
                </Button>
                <Button type="submit" size="sm" variant="primary" loading={creating}>
                  <Plus className="h-3.5 w-3.5" aria-hidden />
                  保存机器人
                </Button>
              </div>
            </div>
          </form>
        ) : null}

        {/* Bots List */}
        {bots.length === 0 ? (
          <EmptyBlock
            title="尚未创建自动化交易机器人"
            description="点击上方「新建交易机器人」，将已验证的缠论或共振策略绑定至模拟盘/测试网，并启用 AI 黑天鹅 Veto 守护。"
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
                    "rounded-control border bg-white p-3",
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
                        <Badge tone="neutral">{bot.interval}</Badge>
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
                        <span>账户：{bot.account_name} ({bot.environment || "PAPER"})</span>
                        <span>·</span>
                        <span>策略：{bot.strategy_name}</span>
                        <span>·</span>
                        <span className="num">
                          单笔风险 {bot.risk_per_trade_pct}% · SL {(bot.stop_loss_pct * 100).toFixed(1)}% / TP {(bot.take_profit_pct * 100).toFixed(1)}%
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1 pt-0.5">
                        {bot.symbols.map((sym) => (
                          <Link
                            key={sym}
                            href={`/trend?symbol=${encodeURIComponent(sym)}`}
                            className="num rounded bg-panelAlt px-1.5 py-0.5 text-nano font-semibold text-accent hover:underline"
                          >
                            {sym}
                          </Link>
                        ))}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleRunBot(bot, true)}
                        loading={isBusy}
                        title="只跑完整信号、AI Veto 与风控评估，不生成委托也不扣减资金"
                      >
                        <Eye className="h-3.5 w-3.5 text-accent" aria-hidden />
                        试跑 Dry-Run
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleRunBot(bot, false)}
                        loading={isBusy}
                      >
                        <StepForward className="h-3.5 w-3.5" aria-hidden />
                        立即执行
                      </Button>
                      <Button
                        size="sm"
                        variant={bot.status === "RUNNING" ? "ghost" : "primary"}
                        onClick={() => handleToggleStatus(bot)}
                        disabled={isBusy}
                      >
                        {bot.status === "RUNNING" ? (
                          <>
                            <Pause className="h-3.5 w-3.5" aria-hidden />
                            暂停
                          </>
                        ) : (
                          <>
                            <Play className="h-3.5 w-3.5" aria-hidden />
                            启动
                          </>
                        )}
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => handleToggleLogs(bot.id)}>
                        运行日志
                        {expanded ? (
                          <ChevronUp className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" aria-hidden />
                        )}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => handleDelete(bot)}
                        disabled={isBusy}
                        ariaLabel="删除机器人"
                      >
                        <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                      </Button>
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
                      {bot.last_run_at ? `最近运行于 ${formatDateTime(bot.last_run_at)}` : `创建于 ${formatDateTime(bot.created_at)}`}
                    </span>
                  </div>

                  {/* Inline Immediate Dry-Run / Execution Result */}
                  {latestLog && latestLog.details.length > 0 ? (
                    <div className="mt-2.5 rounded-control border border-accent/30 bg-accentSoft/20 p-2.5">
                      <div className="mb-1.5 flex items-center justify-between text-micro font-semibold text-ink">
                        <span>
                          本次{latestLog.dry_run ? "试跑（Dry-Run）" : "执行"}逐标的审计结果
                        </span>
                        <span className="num text-nano font-normal text-muted">
                          {formatDateTime(latestLog.created_at)}
                        </span>
                      </div>
                      <div className="space-y-1.5">
                        {latestLog.details.map((d, idx) => (
                          <div
                            key={`${d.symbol}-${idx}`}
                            className="flex flex-wrap items-center justify-between gap-2 rounded border border-line bg-white px-2.5 py-1.5 text-nano"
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
                                {d.status}
                              </Badge>
                              {d.veto ? (
                                <Pill tone={vetoDecisionMeta(d.veto.decision).tone}>
                                  Veto {d.veto.decision} (风险 {d.veto.risk_score})
                                </Pill>
                              ) : null}
                            </div>
                            <span className="text-inkSoft">{d.message}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {/* Expandable Run History */}
                  {expanded ? (
                    <div className="mt-3 border-t border-line pt-2.5">
                      <div className="mb-1.5 text-micro font-semibold text-ink">历史运行审计记录</div>
                      {loadingLogsId === bot.id ? (
                        <LoadingBlock label="正在加载运行日志…" rows={3} />
                      ) : !botLogs || botLogs.length === 0 ? (
                        <div className="rounded bg-panelAlt px-3 py-2 text-nano text-muted">
                          暂无历史运行记录，请先点击「试跑 Dry-Run」或「立即执行」。
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          {botLogs.map((lg) => (
                            <div key={lg.id} className="rounded border border-line bg-panelAlt/60 px-2.5 py-2 text-nano">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5">
                                  <Badge tone={lg.dry_run ? "neutral" : "accent"}>
                                    {lg.dry_run ? "Dry-Run" : "实盘/模拟执行"}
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
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {/* Standalone AI Black-Swan & Devil's Advocate Veto Tester */}
      <Card>
        <CardHeader
          title="AI 黑天鹅风控官 & 魔鬼代言人 Veto 试测器"
          description="对任意准备开仓的标的执行即席检查：确定性硬规则（48h 财报黑窗 + 退市/黑客/监管立案等双语黑天鹅快讯）+ 魔鬼代言人结构质疑 + 可选 LLM 语义复核。"
        />
        <form onSubmit={handleTestVeto} className="space-y-3 p-3">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">待检标的</label>
              <input
                value={vetoForm.symbol}
                onChange={(e) => setVetoForm((p) => ({ ...p, symbol: e.target.value }))}
                placeholder="NVDA / BTC-USDT"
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
                className={INPUT}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">结构止损价</label>
              <input
                type="number"
                step="any"
                value={vetoForm.stop_loss_price}
                onChange={(e) => setVetoForm((p) => ({ ...p, stop_loss_price: e.target.value }))}
                className={INPUT}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">目标止盈价</label>
              <input
                type="number"
                step="any"
                value={vetoForm.take_profit_price}
                onChange={(e) => setVetoForm((p) => ({ ...p, take_profit_price: e.target.value }))}
                className={INPUT}
              />
            </div>
            <div className="flex items-end">
              <Button type="submit" variant="primary" size="sm" loading={testingVeto} className="w-full justify-center">
                <ShieldAlert className="h-3.5 w-3.5" aria-hidden />
                执行黑天鹅 Veto 审查
              </Button>
            </div>
          </div>

          {vetoErr ? <Notice tone="danger">{vetoErr}</Notice> : null}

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
                <span className="text-nano text-muted">
                  LLM 复核状态：{vetoResult.llm_status}
                  {vetoResult.llm_veto_degraded ? "（已触发安全降级）" : ""}
                </span>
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
                  <div className="text-nano font-semibold text-inkSoft">魔鬼代言人（Devil&apos;s Advocate）反方质疑：</div>
                  <ul className="list-disc space-y-0.5 pl-4 text-micro text-inkSoft">
                    {vetoResult.devils_advocate.map((q, idx) => (
                      <li key={idx}>{q}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : null}
        </form>
      </Card>
    </div>
  );
}
