"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  Award,
  ChevronDown,
  ChevronUp,
  FlaskConical,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Skull,
  StepForward,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  createShadowSession,
  deleteShadowSession,
  fetchShadowSessionDetail,
  fetchShadowSessions,
  fetchStrategies,
  stepAllShadowSessions,
  stepShadowSession,
  updateShadowSessionStatus,
  type ShadowSessionItem,
  type ShadowSessionsListResponse,
  type ShadowTradeItem,
  type Strategy,
} from "@/lib/api";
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
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

type StatusFilter = "ALL" | "RUNNING" | "GRADUATION_READY" | "KILLED";

function statusMeta(status: string): { label: string; tone: PillTone } {
  switch (status) {
    case "RUNNING":
      return { label: "运行中", tone: "positive" };
    case "PAUSED":
      return { label: "已暂停", tone: "neutral" };
    case "GRADUATED":
      return { label: "已晋级", tone: "accent" };
    case "KILLED_BY_MORTALITY":
      return { label: "触线淘汰", tone: "negative" };
    default:
      return { label: status, tone: "neutral" };
  }
}

function tradeActionMeta(action: string): { label: string; tone: PillTone } {
  switch (action) {
    case "BUY":
      return { label: "模拟买入", tone: "accent" };
    case "SELL_PARTIAL":
      return { label: "T1分批止盈", tone: "positive" };
    case "SELL_EXIT":
      return { label: "信号/止盈平仓", tone: "positive" };
    case "SELL_STOP":
      return { label: "止损/追踪平仓", tone: "caution" };
    case "SELL_MORTALITY":
      return { label: "触线强平淘汰", tone: "negative" };
    default:
      return { label: action, tone: "neutral" };
  }
}

export default function ShadowTradingPanel() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ShadowSessionsListResponse | null>(null);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [filter, setFilter] = useState<StatusFilter>("ALL");

  const [toast, setToast] = useState<{
    tone: "success" | "warn" | "danger" | "info";
    text: string;
  } | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [steppingAll, setSteppingAll] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  // Lazy-loaded trade ledgers keyed by session id
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [tradesBySession, setTradesBySession] = useState<Record<number, ShadowTradeItem[]>>({});
  const [loadingDetailId, setLoadingDetailId] = useState<number | null>(null);

  const [form, setForm] = useState({
    name: "",
    symbol: "BTC-USDT",
    strategy_id: "chanlun_structure",
    interval: "1d",
    initial_capital: "100000",
    max_allowed_dd_pct: "12",
    stop_loss_pct: "6",
    take_profit_pct: "15",
    trailing_stop_pct: "5",
    partial_tp_pct: "8",
    cooldown_bars: "3",
    min_graduation_trades: "5",
    closed_bars_only: true,
  });

  const loadData = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const [sessRes, stratRes] = await Promise.all([
        fetchShadowSessions(),
        fetchStrategies().catch(() => [] as Strategy[]),
      ]);
      setData(sessRes);
      if (stratRes.length > 0) {
        setStrategies(stratRes);
      }
    } catch (err) {
      setError((err as ApiError).message || "加载影子盘列表失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData(false);
  }, [loadData]);

  const strategyNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const s of strategies) {
      map[s.id] = s.name;
    }
    return map;
  }, [strategies]);

  const sessions = useMemo(() => data?.sessions ?? [], [data]);

  const filteredSessions = useMemo(() => {
    return sessions.filter((s) => {
      if (filter === "RUNNING") return s.status === "RUNNING" || s.status === "PAUSED";
      if (filter === "GRADUATION_READY") return s.stats.graduation_ready || s.status === "GRADUATED";
      if (filter === "KILLED") return s.status === "KILLED_BY_MORTALITY";
      return true;
    });
  }, [sessions, filter]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = form.symbol.trim().toUpperCase();
    if (!sym) {
      setToast({ tone: "warn", text: "请填写监控标的（例如 AAPL、BTC-USDT、0700.HK）。" });
      return;
    }
    setCreating(true);
    setToast(null);
    try {
      const toFrac = (v: string): number | null => {
        const trimmed = v.trim();
        if (!trimmed) return null;
        const n = Number(trimmed);
        return Number.isFinite(n) && n > 0 ? n / 100 : null;
      };
      const res = await createShadowSession({
        name: form.name.trim() || undefined,
        symbol: sym,
        strategy_id: form.strategy_id,
        interval: form.interval,
        initial_capital: Number(form.initial_capital) || 100000,
        max_allowed_dd_pct: Number(form.max_allowed_dd_pct) || 12,
        stop_loss_pct: toFrac(form.stop_loss_pct) ?? 0.06,
        take_profit_pct: toFrac(form.take_profit_pct) ?? 0.15,
        trailing_stop_pct: toFrac(form.trailing_stop_pct),
        partial_tp_pct: toFrac(form.partial_tp_pct),
        cooldown_bars: Math.max(0, Number(form.cooldown_bars) || 0),
        min_graduation_trades: Math.max(2, Number(form.min_graduation_trades) || 5),
        closed_bars_only: form.closed_bars_only,
      });
      setToast({
        tone: "success",
        text: `已启动零资金影子盘「${res.session.name}」，淘汰红线设为 -${res.session.max_allowed_dd_pct}%。可点击「立即推演」拉取最新闭合 K 线检验。`,
      });
      setShowCreate(false);
      setForm((prev) => ({ ...prev, name: "" }));
      await loadData(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "创建影子盘失败" });
    } finally {
      setCreating(false);
    }
  };

  const handleStepAll = async () => {
    setSteppingAll(true);
    setToast(null);
    try {
      const res = await stepAllShadowSessions(true);
      const killed = res.results.filter((r) => r.killed).length;
      setToast({
        tone: killed > 0 ? "warn" : "success",
        text:
          res.processed === 0
            ? "当前没有运行中的影子盘会话。"
            : `已完成 ${res.processed} 个运行中影子盘的最新闭合 K 线推演${killed > 0 ? `，其中 ${killed} 个触及回撤红线并已生成策略墓碑` : ""}。`,
      });
      await loadData(true);
      if (expandedId !== null) {
        const detail = await fetchShadowSessionDetail(expandedId).catch(() => null);
        if (detail?.trades) {
          setTradesBySession((prev) => ({ ...prev, [expandedId]: detail.trades || [] }));
        }
      }
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "批量推演失败" });
    } finally {
      setSteppingAll(false);
    }
  };

  const handleStepOne = async (sess: ShadowSessionItem) => {
    setBusyId(sess.id);
    setToast(null);
    try {
      const res = await stepShadowSession(sess.id, true);
      setToast({
        tone: res.killed_by_mortality ? "danger" : res.stepped ? "success" : "info",
        text: res.killed_by_mortality
          ? `「${sess.name}」触发 Mortality Engineering 淘汰红线，已自动平仓并永久写入策略墓碑！`
          : `「${sess.name}」推演完成：${res.event_note || res.reason || "已更新至最新闭合 K 线"}`,
      });
      await loadData(true);
      if (expandedId === sess.id) {
        const detail = await fetchShadowSessionDetail(sess.id).catch(() => null);
        if (detail?.trades) {
          setTradesBySession((prev) => ({ ...prev, [sess.id]: detail.trades || [] }));
        }
      }
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "推演失败" });
    } finally {
      setBusyId(null);
    }
  };

  const handleStatusChange = async (
    sess: ShadowSessionItem,
    nextStatus: "RUNNING" | "PAUSED" | "GRADUATED",
  ) => {
    setBusyId(sess.id);
    setToast(null);
    try {
      await updateShadowSessionStatus(sess.id, nextStatus);
      const label =
        nextStatus === "PAUSED"
          ? "已暂停"
          : nextStatus === "GRADUATED"
            ? "已标记晋级，可在测试网/半自动模式上线"
            : "已恢复运行";
      setToast({ tone: nextStatus === "GRADUATED" ? "success" : "info", text: `「${sess.name}」${label}。` });
      await loadData(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "更新状态失败" });
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (sess: ShadowSessionItem) => {
    setBusyId(sess.id);
    setToast(null);
    try {
      await deleteShadowSession(sess.id);
      if (expandedId === sess.id) setExpandedId(null);
      setToast({ tone: "warn", text: `已删除影子盘记录「${sess.name}」。` });
      await loadData(true);
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "删除失败" });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleTrades = async (sessId: number) => {
    if (expandedId === sessId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(sessId);
    setLoadingDetailId(sessId);
    try {
      const detail = await fetchShadowSessionDetail(sessId);
      setTradesBySession((prev) => ({ ...prev, [sessId]: detail.trades || [] }));
    } catch (err) {
      setToast({ tone: "danger", text: (err as ApiError).message || "加载虚拟成交明细失败" });
    } finally {
      setLoadingDetailId(null);
    }
  };

  if (loading && !data) {
    return (
      <Card>
        <LoadingBlock label="正在加载零资金影子盘与淘汰墓碑…" rows={5} />
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <ErrorBlock title="加载影子盘失败" message={error} onRetry={() => loadData(false)} />
      </Card>
    );
  }

  return (
    <div className="space-y-3">
      {/* KPI Summary Row */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">运行中影子盘</span>
            <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">{data?.running_count ?? 0}</div>
          <div className="mt-1 text-nano text-muted">零真实资金风险 · 定时同步前向推演</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">已达标可晋级</span>
            <Award className="h-3.5 w-3.5 text-positive" aria-hidden />
          </div>
          <div
            className={clsx(
              "num mt-1 text-h2 font-semibold",
              (data?.graduation_ready_count ?? 0) > 0 ? "text-positive" : "text-ink",
            )}
          >
            {data?.graduation_ready_count ?? 0}
          </div>
          <div className="mt-1 text-nano text-muted">胜率 ≥ 45% · 盈亏比 ≥ 1.25 · 回撤安全</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">已淘汰策略墓碑</span>
            <Skull className="h-3.5 w-3.5 text-negative" aria-hidden />
          </div>
          <div
            className={clsx(
              "num mt-1 text-h2 font-semibold",
              (data?.killed_count ?? 0) > 0 ? "text-negative" : "text-ink",
            )}
          >
            {data?.killed_count ?? 0}
          </div>
          <div className="mt-1 text-nano text-muted">触线自动封存 · 不可复活 · 留存复盘教训</div>
        </Card>

        <Card className="p-3">
          <div className="flex items-center justify-between">
            <span className="text-micro font-medium text-muted">累计影子会话</span>
            <FlaskConical className="h-3.5 w-3.5 text-muted" aria-hidden />
          </div>
          <div className="num mt-1 text-h2 font-semibold text-ink">{data?.count ?? 0}</div>
          <div className="mt-1 text-nano text-muted">
            <Link href="/strategy" className="text-accent hover:underline">
              去策略实验室做 Walk-Forward 样本外检验 →
            </Link>
          </div>
        </Card>
      </div>

      {/* Main Shadow Trading Card */}
      <Card>
        <CardHeader
          title="零资金影子盘与淘汰墓碑（Mortality Engineering）"
          description="所有策略在动用真实资金前，必须先经过闭合 K 线零资金影子推演。一旦最大回撤触及设定红线，系统自动虚拟平仓并永久写入策略墓碑（不可复活）。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleStepAll}
                loading={steppingAll}
                disabled={(data?.running_count ?? 0) === 0}
              >
                <StepForward className="h-3.5 w-3.5 text-accent" aria-hidden />
                全部推演一轮
              </Button>
              <Button size="sm" variant="secondary" onClick={() => loadData(false)} loading={loading}>
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                刷新
              </Button>
              <Button size="sm" variant="primary" onClick={() => setShowCreate((v) => !v)}>
                <Plus className="h-3.5 w-3.5" aria-hidden />
                {showCreate ? "收起表单" : "新建影子盘"}
              </Button>
            </div>
          }
        />

        {toast ? (
          <div className="px-3 pb-2">
            <Notice tone={toast.tone}>{toast.text}</Notice>
          </div>
        ) : null}

        {/* Create Form Drawer */}
        {showCreate ? (
          <form
            onSubmit={handleCreate}
            className="mx-3 mb-3 space-y-3 rounded-control border border-accent/35 bg-panelAlt p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
                <FlaskConical className="h-4 w-4 text-accent" aria-hidden />
                启动新的零资金影子盘会话
              </div>
              <span className="text-nano text-muted">
                不消耗任何券商/交易所资金，仅按最新闭合 K 线模拟成交与风控淘汰
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-4">
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">
                  监控标的 <span className="text-negative">*</span>
                </label>
                <input
                  value={form.symbol}
                  onChange={(e) => setForm((p) => ({ ...p, symbol: e.target.value }))}
                  placeholder="AAPL / BTC-USDT / 0700.HK"
                  required
                  className={INPUT}
                />
              </div>

              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">策略模型</label>
                <select
                  value={form.strategy_id}
                  onChange={(e) => setForm((p) => ({ ...p, strategy_id: e.target.value }))}
                  className={INPUT}
                >
                  {strategies.length > 0 ? (
                    strategies.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))
                  ) : (
                    <>
                      <option value="chanlun_structure">缠论结构买卖点 (Chanlun Structure)</option>
                      <option value="rsi_ema_confluence">RSI + EMA 共振计分卡 (Confluence)</option>
                      <option value="ma_crossover">双均线交叉 (MA Crossover)</option>
                      <option value="rsi_mean_reversion">RSI 均值回归 (RSI Mean Reversion)</option>
                    </>
                  )}
                </select>
              </div>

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
                <label className="mb-1 block text-micro font-medium text-inkSoft">自定义名称（可选）</label>
                <input
                  value={form.name}
                  onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                  placeholder="留空自动按标的与策略生成"
                  className={INPUT}
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7">
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">虚拟初始资金</label>
                <input
                  type="number"
                  min={100}
                  step="1000"
                  value={form.initial_capital}
                  onChange={(e) => setForm((p) => ({ ...p, initial_capital: e.target.value }))}
                  className={INPUT}
                />
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-negative">
                  淘汰红线最大回撤 %
                </label>
                <input
                  type="number"
                  min={2}
                  max={40}
                  step="0.5"
                  value={form.max_allowed_dd_pct}
                  onChange={(e) => setForm((p) => ({ ...p, max_allowed_dd_pct: e.target.value }))}
                  className={INPUT}
                />
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">固定止损 %</label>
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
                <label className="mb-1 block text-micro font-medium text-inkSoft">最终止盈 %</label>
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
                <label className="mb-1 block text-micro font-medium text-inkSoft">追踪止损 %</label>
                <input
                  type="number"
                  min={0}
                  max={50}
                  step="0.5"
                  value={form.trailing_stop_pct}
                  onChange={(e) => setForm((p) => ({ ...p, trailing_stop_pct: e.target.value }))}
                  placeholder="留空关闭"
                  className={INPUT}
                />
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">T1 锁利 %</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step="0.5"
                  value={form.partial_tp_pct}
                  onChange={(e) => setForm((p) => ({ ...p, partial_tp_pct: e.target.value }))}
                  placeholder="留空关闭"
                  className={INPUT}
                />
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">冷静期（根）</label>
                <input
                  type="number"
                  min={0}
                  max={30}
                  step={1}
                  value={form.cooldown_bars}
                  onChange={(e) => setForm((p) => ({ ...p, cooldown_bars: e.target.value }))}
                  className={INPUT}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={form.closed_bars_only}
                    onChange={(e) => setForm((p) => ({ ...p, closed_bars_only: e.target.checked }))}
                    className="h-3.5 w-3.5 rounded border-lineStrong accent-accent"
                  />
                  仅在已闭合 K 线评估信号（防盘中毛刺）
                </label>
                <label className="inline-flex items-center gap-1.5 text-micro text-inkSoft">
                  晋级最少成交笔数：
                  <input
                    type="number"
                    min={2}
                    max={50}
                    value={form.min_graduation_trades}
                    onChange={(e) => setForm((p) => ({ ...p, min_graduation_trades: e.target.value }))}
                    className="w-16 rounded-control border border-lineStrong bg-white px-2 py-0.5 text-micro text-ink"
                  />
                </label>
              </div>
              <div className="flex items-center gap-2">
                <Button type="button" size="sm" variant="secondary" onClick={() => setShowCreate(false)}>
                  取消
                </Button>
                <Button type="submit" size="sm" variant="primary" loading={creating}>
                  <Play className="h-3.5 w-3.5" aria-hidden />
                  启动影子盘
                </Button>
              </div>
            </div>
          </form>
        ) : null}

        {/* Filter Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-y border-line bg-panelAlt/60 px-3 py-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "ALL", label: `全部 (${sessions.length})` },
                { id: "RUNNING", label: `运行/暂停 (${sessions.filter((s) => s.status === "RUNNING" || s.status === "PAUSED").length})` },
                { id: "GRADUATION_READY", label: `可晋级/已晋级 (${sessions.filter((s) => s.stats.graduation_ready || s.status === "GRADUATED").length})` },
                { id: "KILLED", label: `淘汰墓碑 (${data?.killed_count ?? 0})` },
              ] as const
            ).map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setFilter(f.id)}
                className={clsx(
                  "rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors",
                  filter === f.id
                    ? "border-accent bg-accent text-white"
                    : "border-lineStrong bg-white text-inkSoft hover:border-accent",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>
          <span className="text-nano text-muted">
            后台调度器每轮行情同步时也会自动推进所有运行中的影子盘
          </span>
        </div>

        {/* Sessions List */}
        {filteredSessions.length === 0 ? (
          <EmptyBlock
            title={sessions.length === 0 ? "尚未启动零资金影子盘" : "当前筛选条件下无影子盘会话"}
            description={
              sessions.length === 0
                ? "点击上方「新建影子盘」，或前往 /strategy 策略实验室通过 Walk-Forward 样本外检验后一键部署。"
                : "可切换上方状态筛选，或新建一个策略影子盘。"
            }
          />
        ) : (
          <div className="space-y-3 p-3">
            {filteredSessions.map((s) => {
              const sm = statusMeta(s.status);
              const isKilled = s.status === "KILLED_BY_MORTALITY";
              const isBusy = busyId === s.id;
              const expanded = expandedId === s.id;
              const ddRatio =
                s.max_allowed_dd_pct > 0
                  ? Math.min(100, (s.max_drawdown_pct / s.max_allowed_dd_pct) * 100)
                  : 0;
              const ddBarColor =
                ddRatio >= 100
                  ? "bg-negative"
                  : ddRatio >= 60
                    ? "bg-caution"
                    : "bg-accent";
              const sessionTrades = tradesBySession[s.id];

              return (
                <div
                  key={s.id}
                  className={clsx(
                    "rounded-control border bg-white p-3 transition-colors",
                    isKilled
                      ? "border-negative/40 bg-negativeSoft/15"
                      : s.stats.graduation_ready
                        ? "border-positive/45"
                        : "border-line",
                  )}
                >
                  {/* Card Top Header */}
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-body font-semibold text-ink">{s.name}</span>
                        <Pill tone={sm.tone}>{sm.label}</Pill>
                        {s.stats.graduation_ready ? (
                          <Pill tone="positive">
                            <Award className="h-3 w-3" aria-hidden />
                            可晋级实盘
                          </Pill>
                        ) : null}
                        <Badge tone="neutral">{s.interval}</Badge>
                        {s.closed_bars_only ? <Badge tone="neutral">闭合K线</Badge> : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-nano text-muted">
                        <Link
                          href={`/trend?symbol=${encodeURIComponent(s.symbol)}`}
                          className="num font-semibold text-accent hover:underline"
                        >
                          {s.symbol}
                        </Link>
                        <span>·</span>
                        <span>{strategyNameMap[s.strategy_id] || s.strategy_id}</span>
                        <span>·</span>
                        <span className="num">
                          SL {(s.stop_loss_pct * 100).toFixed(1)}% / TP {(s.take_profit_pct * 100).toFixed(1)}%
                          {s.trailing_stop_pct ? ` / 追踪 ${(s.trailing_stop_pct * 100).toFixed(1)}%` : ""}
                          {s.partial_tp_pct ? ` / T1 ${(s.partial_tp_pct * 100).toFixed(1)}%` : ""}
                          {s.cooldown_bars > 0 ? ` / 冷静期 ${s.cooldown_bars} 根` : ""}
                        </span>
                      </div>
                    </div>

                    {/* Action Controls */}
                    <div className="flex flex-wrap items-center gap-1">
                      {!isKilled && s.status !== "GRADUATED" ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => handleStepOne(s)}
                          loading={isBusy}
                        >
                          <StepForward className="h-3.5 w-3.5 text-accent" aria-hidden />
                          立即推演
                        </Button>
                      ) : null}

                      {s.status === "RUNNING" ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleStatusChange(s, "PAUSED")}
                          disabled={isBusy}
                        >
                          <Pause className="h-3.5 w-3.5" aria-hidden />
                          暂停
                        </Button>
                      ) : s.status === "PAUSED" ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleStatusChange(s, "RUNNING")}
                          disabled={isBusy}
                        >
                          <Play className="h-3.5 w-3.5 text-positive" aria-hidden />
                          恢复
                        </Button>
                      ) : null}

                      {s.stats.graduation_ready && s.status === "RUNNING" ? (
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => handleStatusChange(s, "GRADUATED")}
                          disabled={isBusy}
                        >
                          <Award className="h-3.5 w-3.5" aria-hidden />
                          标记晋级
                        </Button>
                      ) : null}

                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => handleToggleTrades(s.id)}
                      >
                        成交明细
                        {expanded ? (
                          <ChevronUp className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" aria-hidden />
                        )}
                      </Button>

                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => handleDelete(s)}
                        disabled={isBusy}
                        ariaLabel="删除影子盘"
                      >
                        <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                      </Button>
                    </div>
                  </div>

                  {/* KPI Strip */}
                  <div className="mt-2.5 grid gap-2 rounded-control bg-panelAlt p-2.5 sm:grid-cols-2 lg:grid-cols-4">
                    <div>
                      <div className="text-nano text-muted">虚拟净值 / 总收益率</div>
                      <div className="mt-0.5 flex items-baseline gap-1.5">
                        <span className="num text-body font-semibold text-ink">
                          {fmtMoney(s.current_equity, 2, s.currency)}
                        </span>
                        <DeltaText value={s.stats.total_return_pct} />
                      </div>
                    </div>

                    <div>
                      <div className="text-nano text-muted">前向胜率 / 盈亏比 (PF)</div>
                      <div className="num mt-0.5 text-body font-semibold text-ink">
                        {s.stats.win_rate_pct !== null ? `${s.stats.win_rate_pct.toFixed(1)}%` : "—"}
                        <span className="mx-1 text-muted">/</span>
                        {s.stats.profit_factor !== null ? s.stats.profit_factor.toFixed(2) : "—"}
                      </div>
                    </div>

                    <div>
                      <div className="text-nano text-muted">已平仓笔数（晋级门槛）</div>
                      <div className="num mt-0.5 text-body font-semibold text-ink">
                        {s.stats.trade_count}
                        <span className="ml-1 text-micro font-normal text-muted">
                          / {s.min_graduation_trades} 笔（胜 {s.stats.winning_trades} · 负 {s.stats.losing_trades}）
                        </span>
                      </div>
                    </div>

                    <div>
                      <div className="text-nano text-muted">当前模拟持仓</div>
                      <div className="num mt-0.5 text-body font-semibold text-ink">
                        {s.position_qty > 0 ? (
                          <span>
                            {fmtNumber(s.position_qty, s.market === "crypto" ? 4 : 0)}{" "}
                            <span className="text-micro font-normal text-muted">
                              @ {fmtMoney(s.avg_entry_price, 2, s.currency)}
                            </span>
                          </span>
                        ) : (
                          <span className="text-micro font-medium text-inkSoft">
                            空仓观望
                            {s.cooldown_remaining > 0 ? `（冷静期余 ${s.cooldown_remaining} 根）` : ""}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Drawdown vs Mortality Redline Bar */}
                  <div className="mt-2.5">
                    <div className="mb-1 flex items-center justify-between text-nano">
                      <span className="font-medium text-inkSoft">
                        历史最大回撤 vs 淘汰红线（Mortality Limit）
                      </span>
                      <span
                        className={clsx(
                          "num font-semibold",
                          ddRatio >= 100
                            ? "text-negative"
                            : ddRatio >= 60
                              ? "text-caution"
                              : "text-inkSoft",
                        )}
                      >
                        -{s.max_drawdown_pct.toFixed(2)}% / -{s.max_allowed_dd_pct.toFixed(2)}%（已耗 {ddRatio.toFixed(0)}%）
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-pill bg-canvas">
                      <div
                        className={clsx("h-full rounded-pill transition-all", ddBarColor)}
                        style={{ width: `${Math.max(ddRatio, s.max_drawdown_pct > 0 ? 2 : 0)}%` }}
                      />
                    </div>
                  </div>

                  {/* Latest Check Metadata */}
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
                    <span>
                      最近推进：{s.last_bar_label || "尚未推演"}
                      {s.last_note ? ` · ${s.last_note}` : ""}
                    </span>
                    <span className="num">
                      {s.last_checked_at ? `更新于 ${formatDateTime(s.last_checked_at)}` : `创建于 ${formatDateTime(s.created_at)}`}
                    </span>
                  </div>

                  {/* Strategy Mortality Obituary Card (Non-Negotiable Death) */}
                  {isKilled && s.obituary ? (
                    <div className="mt-3 rounded-control border border-negative/40 bg-negativeSoft/45 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-label font-semibold text-negative">
                          <Skull className="h-4 w-4" aria-hidden />
                          策略墓碑（Mortality Obituary · 永久封存不可复活）
                        </div>
                        <span className="num text-nano text-negative/85">
                          淘汰时间：{formatDateTime(s.obituary.died_at)}
                        </span>
                      </div>

                      <div className="mt-1.5 text-micro font-medium text-ink">
                        死因诊断：{s.obituary.cause_of_death}
                      </div>

                      {s.obituary.worst_trade ? (
                        <div className="mt-1.5 rounded border border-negative/25 bg-white/80 px-2.5 py-1.5 text-nano text-inkSoft">
                          <span className="font-semibold text-negative">最大单笔亏损：</span>
                          <span className="num">
                            {s.obituary.worst_trade.bar_label} · {s.obituary.worst_trade.action} · 盈亏{" "}
                            {s.obituary.worst_trade.pnl !== null
                              ? fmtMoney(s.obituary.worst_trade.pnl, 2, s.currency)
                              : "—"}
                            {s.obituary.worst_trade.pnl_pct !== null
                              ? ` (${s.obituary.worst_trade.pnl_pct.toFixed(2)}%)`
                              : ""}
                          </span>
                          {s.obituary.worst_trade.reason ? ` · ${s.obituary.worst_trade.reason}` : ""}
                        </div>
                      ) : null}

                      {s.obituary.lessons && s.obituary.lessons.length > 0 ? (
                        <ul className="mt-2 list-disc space-y-1 pl-4 text-micro text-inkSoft">
                          {s.obituary.lessons.map((lesson, idx) => (
                            <li key={idx}>{lesson}</li>
                          ))}
                        </ul>
                      ) : null}

                      <div className="mt-2 border-t border-negative/20 pt-1.5 text-nano text-negative/90">
                        遵循 Mortality Engineering 铁律：触线淘汰实例禁止原地复活。请根据上述教训调整策略或风控参数，并在策略实验室重新通过样本外检验后开启新会话。
                      </div>
                    </div>
                  ) : null}

                  {/* Expandable Virtual Trades Table */}
                  {expanded ? (
                    <div className="mt-3 border-t border-line pt-2.5">
                      <div className="mb-1.5 text-micro font-semibold text-ink">
                        虚拟成交明细（共 {sessionTrades ? sessionTrades.length : "…"} 条）
                      </div>
                      {loadingDetailId === s.id ? (
                        <LoadingBlock label="正在加载虚拟成交记录…" rows={3} />
                      ) : !sessionTrades || sessionTrades.length === 0 ? (
                        <div className="rounded bg-panelAlt px-3 py-2 text-nano text-muted">
                          暂无模拟成交记录（尚未触发入场条件，或尚未执行首次推演）。
                        </div>
                      ) : (
                        <TableWrap>
                          <thead>
                            <tr>
                              <Th>K 线时间</Th>
                              <Th>动作</Th>
                              <Th align="right">成交价</Th>
                              <Th align="right">数量</Th>
                              <Th align="right">已实现盈亏</Th>
                              <Th align="right">交易后净值</Th>
                              <Th>触发说明</Th>
                            </tr>
                          </thead>
                          <tbody>
                            {sessionTrades.map((t) => {
                              const am = tradeActionMeta(t.action);
                              return (
                                <tr key={t.id} className="hover:bg-panelAlt">
                                  <Td className="num text-nano">{t.bar_label}</Td>
                                  <Td>
                                    <Pill tone={am.tone}>{am.label}</Pill>
                                  </Td>
                                  <Td align="right" className="num">
                                    {fmtMoney(t.price, 2, s.currency)}
                                  </Td>
                                  <Td align="right" className="num">
                                    {fmtNumber(t.quantity, s.market === "crypto" ? 4 : 0)}
                                  </Td>
                                  <Td align="right">
                                    {t.pnl !== null ? (
                                      <div className="flex items-center justify-end gap-1">
                                        <span className="num">{fmtMoney(t.pnl, 2, s.currency)}</span>
                                        {t.pnl_pct !== null ? <DeltaText value={t.pnl_pct} /> : null}
                                      </div>
                                    ) : (
                                      <span className="text-muted">—</span>
                                    )}
                                  </Td>
                                  <Td align="right" className="num font-medium">
                                    {fmtMoney(t.equity_after, 2, s.currency)}
                                  </Td>
                                  <Td className="max-w-[260px] truncate text-nano text-muted" title={t.reason || ""}>
                                    {t.reason || "—"}
                                  </Td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </TableWrap>
                      )}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
