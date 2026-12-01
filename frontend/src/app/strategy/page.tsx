"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useVirtualizer } from "@tanstack/react-virtual";
import clsx from "clsx";
import {
  FlaskConical,
  GitCompareArrows,
  Grid3X3,
  Layers,
  LineChart,
  ListTodo,
  Lock,
  Play,
  Rocket,
  Scale,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  createShadowSession,
  fetchStrategies,
  fetchWatchlist,
  fetchWatchlistGroups,
  runBacktest,
  runBatchStrategyScan,
  runWalkForwardValidation,
  submitLocalJob,
  type BacktestResult,
  type BatchValidateResponse,
  type Strategy,
  type WalkForwardResponse,
  type WatchlistGroup,
} from "@/lib/api";
import {
  fmtRate,
  getLastSymbol,
  inferCurrencyFromSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
import { useViewer } from "@/lib/viewer";
import { AsyncJobsDrawer } from "@/components/AsyncJobsDrawer";
import { BacktestEquityChart } from "@/components/BacktestEquityChart";
import { CashParkingPanel } from "@/components/CashParkingPanel";
import { StrategyResearchCenterPanel } from "@/components/StrategyResearchCenterPanel";
import { StrategyRobustnessPanel } from "@/components/StrategyRobustnessPanel";
import { UnifiedStrategyStudioPanel } from "@/components/UnifiedStrategyStudioPanel";
import {
  PortfolioBacktestEvolutionPanel,
  type PortfolioDraftPrefill,
} from "@/components/PortfolioBacktestEvolutionPanel";
import { FactorResearchLabPanel } from "@/components/FactorResearchLabPanel";
import { SyncConflictModal } from "@/components/SyncConflictModal";
import {
  ChevronToggle,
  Collapsible,
  InfoTip,
  MotionBar,
  MotionPanel,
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
  Metric,
  Notice,
  PageHead,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";

const DENSE_TABLE = "[&_th]:py-1";
const METRIC_GRID =
  "grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel";

type LabTab =
  | "studio"
  | "factors"
  | "portfolio"
  | "governance"
  | "single"
  | "cash_parking"
  | "robustness"
  | "walk_forward"
  | "batch";

type LoadState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

const INPUT =
  "num w-full min-w-0 max-w-full truncate rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

const PERIODS = [
  { value: "6mo", label: "6 个月" },
  { value: "1y", label: "1 年" },
  { value: "2y", label: "2 年" },
  { value: "3y", label: "3 年" },
];

type Form = {
  symbol: string;
  strategy_id: string;
  period: string;
  initial_capital: string;
  commission: string;
  slippage_pct: string;
  stop_loss_pct: string;
  take_profit_pct: string;
  cooldown_bars: string;
  trailing_stop_pct: string;
  partial_tp_pct: string;
  closed_bars_only: boolean;
};

const DEFAULT_FORM: Form = {
  symbol: "AAPL",
  strategy_id: "chanlun_structure",
  period: "2y",
  initial_capital: "100000",
  commission: "1",
  slippage_pct: "0.05",
  stop_loss_pct: "7",
  take_profit_pct: "20",
  cooldown_bars: "3",
  trailing_stop_pct: "6",
  partial_tp_pct: "10",
  closed_bars_only: true,
};

function inferMarketCode(rawSymbol: string): "US" | "CN" | "HK" | "CRYPTO" {
  const s = normalizeSymbolInput(rawSymbol).toUpperCase();
  if (s.endsWith(".HK")) return "HK";
  if (/\.(SH|SS|SZ|BJ)$/.test(s)) return "CN";
  if (s.includes("-USDT") || s.includes("-USD") || s.includes("-USDC")) return "CRYPTO";
  return "US";
}

function isStrategyApplicableToMarket(strategy: Strategy, market: string): boolean {
  if (!strategy.applicable_markets || strategy.applicable_markets.length === 0) return true;
  return strategy.applicable_markets.map((m) => m.toUpperCase()).includes(market.toUpperCase());
}

function classifyStrategyGroup(s: Strategy): string {
  const fam = (s.family || s.id).toLowerCase();
  if (fam.includes("crypto") || fam.includes("pead") || fam.includes("earning")) {
    return "事件驱动与加密现货";
  }
  if (fam.includes("rotation") || fam.includes("multifactor") || fam.includes("etf")) {
    return "多因子选股与资产轮动";
  }
  if (fam.includes("chanlun") || fam.includes("reversion") || fam.includes("rsi") || fam.includes("bollinger")) {
    return "缠论结构与均值回归";
  }
  return "趋势跟踪与突破动量";
}

function verdictTone(verdict: string): PillTone {
  if (verdict === "EXPECTANCY_PASS") return "positive";
  if (verdict === "OVERFIT_WARN") return "caution";
  if (verdict === "NEGATIVE_EXPECTANCY") return "negative";
  return "neutral";
}

function parseLabTab(raw: string): LabTab | null {
  if (
    raw === "studio" ||
    raw === "factors" ||
    raw === "portfolio" ||
    raw === "single" ||
    raw === "cash_parking" ||
    raw === "robustness" ||
    raw === "walk_forward" ||
    raw === "batch" ||
    raw === "governance"
  ) {
    return raw;
  }
  return null;
}

function StrategyLabInner() {
  const router = useRouter();
  const { toast } = useToast();
  const {
    canAccessPrivate,
    canMutateLocalResearch,
    runtimeMode,
    accessTier,
    ready: viewerReady,
  } = useViewer();
  const searchParams = useSearchParams();
  const querySym = searchParams.get("symbol")?.trim() || "";
  const queryTab = searchParams.get("tab")?.trim() || "";

  const [tab, setTab] = useState<LabTab>(() => parseLabTab(queryTab) ?? (querySym ? "single" : "single"));
  const [portfolioPrefill, setPortfolioPrefill] = useState<PortfolioDraftPrefill | null>(null);
  const defaultTabAppliedRef = useRef(false);
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [form, setForm] = useState<Form>(() => ({
    ...DEFAULT_FORM,
    symbol: querySym ? normalizeSymbolInput(querySym) : DEFAULT_FORM.symbol,
  }));
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [result, setResult] = useState<LoadState<BacktestResult>>({ state: "idle" });
  const [filledDefaults, setFilledDefaults] = useState<string[]>([]);

  // Walk-Forward OOS state
  const [wfSplits, setWfSplits] = useState("3");
  const [wfState, setWfState] = useState<LoadState<WalkForwardResponse>>({ state: "idle" });

  // Multi-Symbol Batch Scan + Ledoit-Wolf Risk Parity state
  const [batchSymbols, setBatchSymbols] = useState("NVDA, AAPL, MSFT, 0700.HK, BTC-USDT");
  const [batchState, setBatchState] = useState<LoadState<BatchValidateResponse>>({ state: "idle" });
  const [fillingWatchlist, setFillingWatchlist] = useState(false);
  const [watchGroups, setWatchGroups] = useState<WatchlistGroup[]>([]);

  // One-click Deploy to Shadow Trading state
  const [deployingShadow, setDeployingShadow] = useState(false);
  const autoRanRef = useRef(false);

  // Set default tab once viewer capabilities resolve when ?tab= is not explicitly specified
  useEffect(() => {
    const explicit = parseLabTab(queryTab);
    if (explicit) {
      setTab(explicit);
      defaultTabAppliedRef.current = true;
      return;
    }
    if (viewerReady && !defaultTabAppliedRef.current) {
      defaultTabAppliedRef.current = true;
      setTab(canAccessPrivate && !querySym ? "portfolio" : "single");
    }
  }, [queryTab, querySym, viewerReady, canAccessPrivate]);

  const handleTabChange = useCallback(
    (nextTab: LabTab) => {
      setTab(nextTab);
      const qs = new URLSearchParams(searchParams.toString());
      qs.set("tab", nextTab);
      router.replace(`/strategy?${qs.toString()}`, { scroll: false });
    },
    [router, searchParams],
  );

  // Adopt query param or last visited symbol on mount
  useEffect(() => {
    const resolved = querySym ? normalizeSymbolInput(querySym) : getLastSymbol(DEFAULT_FORM.symbol);
    setForm((prev) => (prev.symbol === resolved ? prev : { ...prev, symbol: resolved }));
  }, [querySym]);

  const loadStrategies = useCallback(async () => {
    setStrategies({ state: "loading" });
    try {
      const data = await fetchStrategies();
      setStrategies({ state: "ready", data });
      if (data.length && !data.some((s) => s.id === DEFAULT_FORM.strategy_id)) {
        setForm((prev) => ({ ...prev, strategy_id: data[0].id }));
      }
    } catch (e) {
      const err = e as ApiError;
      setStrategies({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    loadStrategies();
  }, [loadStrategies]);

  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setWatchGroups([]);
      return;
    }
    fetchWatchlistGroups()
      .then((res) => setWatchGroups(res.groups || []))
      .catch(() => {});
  }, [viewerReady, canAccessPrivate]);

  const currentMarket = useMemo(() => inferMarketCode(form.symbol), [form.symbol]);

  // Auto-switch strategy if user changes symbol to a market where the selected strategy is inapplicable
  useEffect(() => {
    if (strategies.state !== "ready") return;
    const cur = strategies.data.find((s) => s.id === form.strategy_id);
    if (cur && !isStrategyApplicableToMarket(cur, currentMarket)) {
      const fallback =
        strategies.data.find((s) => s.id === "chanlun_structure" && isStrategyApplicableToMarket(s, currentMarket)) ||
        strategies.data.find((s) => isStrategyApplicableToMarket(s, currentMarket));
      if (fallback) {
        setForm((prev) => ({ ...prev, strategy_id: fallback.id }));
      }
    }
  }, [currentMarket, form.strategy_id, strategies]);

  const groupedStrategies = useMemo(() => {
    if (strategies.state !== "ready") return [];
    const groups = new Map<string, Strategy[]>();
    for (const s of strategies.data) {
      const g = classifyStrategyGroup(s);
      const arr = groups.get(g) || [];
      arr.push(s);
      groups.set(g, arr);
    }
    return Array.from(groups.entries());
  }, [strategies]);

  const patch = (next: Partial<Form>) => setForm((prev) => ({ ...prev, ...next }));

  const commonExecPayload = useCallback(
    (f: Form = form) => {
      const sl = num(f.stop_loss_pct);
      const tp = num(f.take_profit_pct);
      const trail = num(f.trailing_stop_pct);
      const partial = num(f.partial_tp_pct);
      const cap = num(f.initial_capital);
      const comm = num(f.commission);
      const cd = num(f.cooldown_bars);
      return {
        initial_capital: cap ?? 100000,
        commission: comm ?? 1,
        slippage_pct: (num(f.slippage_pct) ?? 0) / 100,
        stop_loss_pct: sl != null ? sl / 100 : null,
        take_profit_pct: tp != null ? tp / 100 : null,
        cooldown_bars: cd != null ? Math.max(0, Math.round(cd)) : 0,
        trailing_stop_pct: trail != null ? trail / 100 : null,
        partial_tp_pct: partial != null ? partial / 100 : null,
        closed_bars_only: f.closed_bars_only,
      };
    },
    [form],
  );

  const runSingle = useCallback(
    async (overrideForm?: Form) => {
      const activeForm = overrideForm ?? form;
      const cleanSym = normalizeSymbolInput(activeForm.symbol);
      if (!cleanSym) return;
      if (cleanSym !== activeForm.symbol) {
        setForm((prev) => ({ ...prev, symbol: cleanSym }));
      }
      rememberSymbolGlobal(cleanSym);
      const ccy = inferCurrencyFromSymbol(cleanSym);
      setResult({ state: "loading" });
      const cap = num(activeForm.initial_capital);
      const comm = num(activeForm.commission);
      setFilledDefaults([
        ...(cap == null ? [`初始资金留空，本次按 ${fmtMoney(100000, 2, ccy)} 运行`] : []),
        ...(comm == null ? [`手续费留空，本次按每笔 ${fmtMoney(1, 2, ccy)} 计算`] : []),
      ]);
      try {
        const data = await runBacktest({
          symbol: cleanSym,
          strategy_id: activeForm.strategy_id,
          params: {},
          period: activeForm.period,
          ...commonExecPayload(activeForm),
        });
        setResult({ state: "ready", data });
      } catch (e) {
        const err = e as ApiError;
        setResult({ state: "error", error: err.message, code: err.code });
      }
    },
    [form, commonExecPayload],
  );

  // Only auto-run single backtest when the user is actually viewing the `single` tab!
  useEffect(() => {
    if (tab === "single" && strategies.state === "ready" && !autoRanRef.current) {
      autoRanRef.current = true;
      const sym = querySym ? normalizeSymbolInput(querySym) : getLastSymbol(DEFAULT_FORM.symbol);
      const symMarket = inferMarketCode(sym);
      const curStrat = strategies.data.find((s) => s.id === form.strategy_id);
      const chosenId =
        curStrat && isStrategyApplicableToMarket(curStrat, symMarket)
          ? curStrat.id
          : strategies.data.find((s) => isStrategyApplicableToMarket(s, symMarket))?.id || form.strategy_id;
      runSingle({ ...form, symbol: sym, strategy_id: chosenId });
    }
  }, [tab, strategies, form, querySym, runSingle]);

  const runWalkForward = async () => {
    const cleanSym = normalizeSymbolInput(form.symbol);
    if (!cleanSym) return;
    if (cleanSym !== form.symbol) patch({ symbol: cleanSym });
    rememberSymbolGlobal(cleanSym);
    setWfState({ state: "loading" });
    try {
      const data = await runWalkForwardValidation({
        symbol: cleanSym,
        strategy_id: form.strategy_id,
        period: form.period,
        n_splits: Number(wfSplits) || 3,
        ...commonExecPayload(),
      });
      setWfState({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setWfState({ state: "error", error: err.message, code: err.code });
    }
  };

  const runBatch = async () => {
    const normalizedList = batchSymbols
      .split(/[,，\s]+/)
      .map((s) => normalizeSymbolInput(s))
      .filter(Boolean)
      .join(", ");
    if (normalizedList && normalizedList !== batchSymbols) {
      setBatchSymbols(normalizedList);
    }
    setBatchState({ state: "loading" });
    try {
      const data = await runBatchStrategyScan({
        symbols: normalizedList || batchSymbols,
        strategy_id: form.strategy_id,
        period: form.period,
        ...commonExecPayload(),
      });
      setBatchState({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setBatchState({ state: "error", error: err.message, code: err.code });
    }
  };

  const fillBatchFromWatchlist = async () => {
    if (!canAccessPrivate) {
      router.push(`/login?next=${encodeURIComponent("/strategy?tab=batch")}`);
      return;
    }
    setFillingWatchlist(true);
    try {
      const res = await fetchWatchlist();
      const syms = (res.items || []).map((w) => w.canonical_symbol);
      if (syms.length === 0) {
        toast({ tone: "info", title: "自选观察池暂无标的" });
      } else {
        const picked = syms.slice(0, 10);
        setBatchSymbols(picked.join(", "));
        toast({
          tone: "success",
          title:
            syms.length > 10
              ? `已填入前 10 只核心自选（共 ${syms.length} 只，单次批量上限 10 只）`
              : `已一键填入 ${picked.length} 只自选标的`,
        });
      }
    } catch (e) {
      toast({ tone: "danger", title: "读取自选失败", description: (e as ApiError).message });
    } finally {
      setFillingWatchlist(false);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (tab === "single") runSingle();
    else if (tab === "walk_forward") runWalkForward();
    else if (tab === "batch") runBatch();
    else runSingle();
  };

  const deployToShadow = async (targetSymbol?: string) => {
    if (!canAccessPrivate) {
      router.push(`/login?next=${encodeURIComponent(`/strategy?tab=${tab}`)}`);
      return;
    }
    const sym = normalizeSymbolInput(targetSymbol || form.symbol);
    if (!sym) return;
    setDeployingShadow(true);
    const exec = commonExecPayload();
    try {
      const res = await createShadowSession({
        symbol: sym,
        strategy_id: form.strategy_id,
        interval: "1d",
        initial_capital: exec.initial_capital,
        stop_loss_pct: exec.stop_loss_pct ?? 0.06,
        take_profit_pct: exec.take_profit_pct ?? 0.15,
        trailing_stop_pct: exec.trailing_stop_pct,
        partial_tp_pct: exec.partial_tp_pct,
        cooldown_bars: exec.cooldown_bars,
        closed_bars_only: exec.closed_bars_only,
        max_allowed_dd_pct: 12.0,
      });
      toast({
        tone: "success",
        title: `已送入研究探索沙盒影子盘「${res.session.name}」`,
        description: "研究探索沙盒独立记录前向模拟表现，不计入正式实盘准入。",
        action: { label: "查看影子盘 →", href: "/trading?tab=shadow" },
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "部署影子盘失败",
        description: (e as ApiError).message || "请检查策略参数后重试",
      });
    } finally {
      setDeployingShadow(false);
    }
  };

  const [jobsDrawerOpen, setJobsDrawerOpen] = useState(false);
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [queuingJob, setQueuingJob] = useState(false);

  const handleQueueAsyncJob = async () => {
    const cleanSym = normalizeSymbolInput(form.symbol) || DEFAULT_FORM.symbol;
    setQueuingJob(true);
    try {
      const jobType =
        tab === "robustness"
          ? "parameter_sweep"
          : tab === "batch"
            ? "screener_scan"
            : "backtest";
      const created = await submitLocalJob({
        job_type: jobType,
        payload: {
          symbol: cleanSym,
          strategy_id: form.strategy_id,
          period: form.period,
          ...commonExecPayload(),
          ...(tab === "walk_forward" ? { n_splits: Number(wfSplits) || 3 } : {}),
          ...(tab === "batch" ? { symbols: batchSymbols } : {}),
        },
      });
      toast({
        tone: "success",
        title: "已加入后台任务中心",
        description: `任务号 ${created.job_id.slice(0, 8)} · 正在后台排队运行，可随时在右上角「任务」里查看进度或安全取消。`,
      });
      setJobsDrawerOpen(true);
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "提交后台任务失败",
        description: err.message || "请检查本地研究引擎是否正常运行。",
      });
    } finally {
      setQueuingJob(false);
    }
  };

  const selectedStrategy =
    strategies.state === "ready"
      ? strategies.data.find((s) => s.id === form.strategy_id)
      : undefined;

  const advancedSummary = [
    form.stop_loss_pct ? `止损 ${form.stop_loss_pct}%` : "无硬止损",
    form.take_profit_pct ? `止盈 ${form.take_profit_pct}%` : "无硬止盈",
    form.trailing_stop_pct ? `追踪 ${form.trailing_stop_pct}%` : null,
    form.partial_tp_pct ? `T1 分批 ${form.partial_tp_pct}%` : null,
    `冷静期 ${form.cooldown_bars || 0} 根`,
    form.closed_bars_only ? "闭合K线" : "含未闭合K线",
  ]
    .filter(Boolean)
    .join(" · ");

  const isSingleDiagnosticGroup =
    tab === "single" ||
    tab === "walk_forward" ||
    tab === "robustness" ||
    tab === "cash_parking" ||
    tab === "batch";
  const primaryTab: "portfolio" | "single" | "factors" | "studio" | "governance" =
    isSingleDiagnosticGroup ? "single" : tab;

  return (
    <div className={`min-w-0 space-y-3 overflow-x-clip ${DENSE_TABLE}`}>
      <PageHead
        title="策略中心"
        subtitle="四步把选股或择时想法变成可跟踪策略：先扣费回测、再做样本外与双倍成本抗压、通过后进独立虚拟盘观察、最后再开启正式信号提醒。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setJobsDrawerOpen(true)}
              icon={<ListTodo className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              异步队列
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setSyncModalOpen(true)}
              icon={<GitCompareArrows className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              草稿云同步
            </Button>
            {canAccessPrivate ? (
              <Button
                variant="primary"
                size="sm"
                href="/signals?tab=formal"
                icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
              >
                独立虚拟盘 & 正式信号
              </Button>
            ) : (
              <Button
                variant="secondary"
                size="sm"
                href={`/login?next=${encodeURIComponent("/signals?tab=formal")}`}
                icon={<Lock className="h-3.5 w-3.5 text-muted" aria-hidden />}
              >
                登录查看虚拟盘与信号账本
              </Button>
            )}
          </div>
        }
      />

      {/* V5.4: 4-Step Human-First Strategy Workflow & Plain-Chinese Status Guide */}
      <Card className="p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
          <div className="text-micro font-semibold text-ink">
            策略四步检验路线（点任意步骤直达对应工作区）
          </div>
          <div className="flex flex-wrap items-center gap-1 text-[10.5px] text-muted">
            <span>大白话状态流转：</span>
            <Badge tone="neutral">证据不足</Badge>
            <span>→</span>
            <Badge tone="negative">需要改进</Badge>
            <span>→</span>
            <Badge tone="caution">可进入模拟</Badge>
            <span>→</span>
            <Badge tone="accent">模拟观察中</Badge>
            <span>→</span>
            <Badge tone="positive">可发正式提醒</Badge>
            <span>/</span>
            <Badge tone="neutral">已暂停</Badge>
          </div>
        </div>

        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <button
            type="button"
            onClick={() => handleTabChange(tab === "studio" || tab === "factors" ? tab : "single")}
            className={clsx(
              "pressable rounded-control border p-2.5 text-left transition-colors duration-fast",
              tab === "single" || tab === "studio" || tab === "factors"
                ? "border-accent/55 bg-accentSoft/45"
                : "border-line bg-panelAlt/40 hover:border-accent/35",
            )}
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>① 选规则跑历史回测</span>
              <Badge tone="neutral">第 1 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              从内置模板、因子合成或单标回测开始，按真实手续费与次日开盘成交价检验基础收益。
            </p>
          </button>

          <button
            type="button"
            onClick={() => handleTabChange("portfolio")}
            className={clsx(
              "pressable rounded-control border p-2.5 text-left transition-colors duration-fast",
              tab === "portfolio" || tab === "walk_forward" || tab === "robustness"
                ? "border-accent/55 bg-accentSoft/45"
                : "border-line bg-panelAlt/40 hover:border-accent/35",
            )}
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>② 样本外与双倍成本抗压</span>
              <Badge tone="caution">第 2 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              通过样本内/样本外/密封盲测三段进化与 2x 交易成本压力测试，固化不可篡改策略版本。
            </p>
          </button>

          <button
            type="button"
            onClick={() =>
              router.push(
                canAccessPrivate
                  ? "/signals?tab=formal"
                  : `/login?next=${encodeURIComponent("/signals?tab=formal")}`,
              )
            }
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>③ 前向独立虚拟盘模拟</span>
              <Badge tone="accent">第 3 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              为固化版本开通独立多标虚拟账户，按未来每日新收盘数据推进水位与虚拟成交记账。
            </p>
          </button>

          <button
            type="button"
            onClick={() =>
              router.push(
                canAccessPrivate
                  ? "/signals?tab=formal"
                  : `/login?next=${encodeURIComponent("/signals?tab=formal")}`,
              )
            }
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>④ 正式提醒与守护暂停</span>
              <Badge tone="positive">第 4 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              仅盲测达标版本可发正式信号与 08:00 晨报；回撤超限自动暂停开新仓，真实交易默认关闭。
            </p>
          </button>
        </div>
      </Card>

      {/* Primary Mode Switch Tabs (5 clean human-first groups, 100% URL ?tab= compatible) */}
      <div className="space-y-2">
        <SegmentedTabs
          ariaLabel="策略中心模式"
          size="md"
          variant="frosted"
          value={primaryTab}
          onChange={(nextPrimary) => handleTabChange(nextPrimary)}
          items={[
            {
              id: "portfolio",
              label: "多标组合回测 & 进化",
              icon: <Layers className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "single",
              label: "单标深度回测",
              icon: <LineChart className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "factors",
              label: "因子实验室 · IC/分位",
              icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "studio",
              label: "策略工坊 · 模板/DSL/V2",
              icon: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "governance",
              label: "版本排行 & 历史档案",
              icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden />,
            },
          ]}
        />

        {isSingleDiagnosticGroup ? (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano"
            aria-label="单标与进阶稳健性诊断子工具"
          >
            <span className="font-medium text-muted">单标与稳健诊断：</span>
            {(
              [
                { id: "single" as LabTab, label: "单标深度回测" },
                { id: "walk_forward" as LabTab, label: "样本外检验 (WFO)" },
                { id: "robustness" as LabTab, label: "参数高原 & 蒙特卡洛" },
                { id: "cash_parking" as LabTab, label: "双轨底仓停泊 (SMA200)" },
                { id: "batch" as LabTab, label: "多标扫描 & 风险平价" },
              ] as const
            ).map((sub) => (
              <button
                key={sub.id}
                type="button"
                onClick={() => handleTabChange(sub.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                  tab === sub.id
                    ? "border-accent bg-accent text-white"
                    : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                )}
              >
                {sub.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      {/* Shared Strategy & Practical Execution Rules Form (hidden in Studio, Factors & Portfolio tabs) */}
      {tab !== "studio" && tab !== "factors" && tab !== "portfolio" ? (
      <Card>
        <form onSubmit={handleFormSubmit}>
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
                策略与执行参数（自动按标的所属市场校验策略适用性）
              </span>
            }
            description={
              <span className="text-micro text-muted">
                按 Enter 即可直接运行；美/港/A 股按 252 日、加密货币（如 BTC-USDT）按 365 日年化。
              </span>
            }
            aside={
              <div className="flex flex-wrap items-center gap-1.5">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  loading={queuingJob}
                  onClick={handleQueueAsyncJob}
                  icon={<ListTodo className="h-3.5 w-3.5" aria-hidden />}
                >
                  加入异步队列
                </Button>
                {tab === "single" ? (
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={result.state === "loading"}
                    icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                  >
                    运行单标回测
                  </Button>
                ) : tab === "walk_forward" ? (
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={wfState.state === "loading"}
                    icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                  >
                    运行样本外检验
                  </Button>
                ) : tab === "batch" ? (
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={batchState.state === "loading"}
                    icon={<Scale className="h-3.5 w-3.5" aria-hidden />}
                  >
                    扫描并计算风险平价
                  </Button>
                ) : null}
              </div>
            }
          />

          {strategies.state === "error" ? (
            <ErrorBlock
              title="策略列表加载失败"
              message={`${strategies.error}${strategies.code ? `（${strategies.code}）` : ""}`}
              onRetry={loadStrategies}
            />
          ) : null}

          <div className="grid gap-2.5 border-t border-line px-3 py-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {tab === "batch" ? (
              <div className="sm:col-span-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-label font-medium text-inkSoft">批量标的池（逗号分隔）</span>
                  <div className="flex items-center gap-1.5">
                    {canAccessPrivate ? (
                      <button
                        type="button"
                        onClick={fillBatchFromWatchlist}
                        disabled={fillingWatchlist}
                        className="pressable inline-flex items-center gap-1 text-nano font-medium text-accent hover:underline disabled:opacity-50"
                      >
                        <Sparkles className="h-3 w-3" aria-hidden />
                        一键填入自选池
                      </button>
                    ) : null}
                    {batchSymbols ? (
                      <button
                        type="button"
                        onClick={() => setBatchSymbols("")}
                        className="pressable text-nano text-muted hover:text-ink"
                      >
                        清空
                      </button>
                    ) : null}
                  </div>
                </div>
                <div className="relative mt-0.5">
                  <input
                    className={`${INPUT} pr-7`}
                    value={batchSymbols}
                    onChange={(e) => setBatchSymbols(e.target.value)}
                    placeholder="如 NVDA, 腾讯, 600519, BTC-USDT"
                  />
                  {batchSymbols ? (
                    <button
                      type="button"
                      onClick={() => setBatchSymbols("")}
                      aria-label="清空标的池"
                      className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  ) : null}
                </div>
                {watchGroups.length > 0 ? (
                  <div className="mt-1.5 flex max-h-[82px] flex-wrap items-center gap-1 overflow-y-auto pr-0.5">
                    <span className="text-[10.5px] text-muted">分组快填：</span>
                    {watchGroups.map((g) => (
                      <button
                        key={g.id}
                        type="button"
                        onClick={() => {
                          if (!g.symbols.length) return;
                          const picked = g.symbols.slice(0, 10);
                          setBatchSymbols(picked.join(", "));
                          toast({
                            tone: "info",
                            title:
                              g.symbols.length > 10
                                ? `已导入「${g.name}」前 10 只代表标的（共 ${g.symbols.length} 只，批量上限 10 只）`
                                : `已导入「${g.name}」分组（${picked.length} 只标的）`,
                            durationMs: 2400,
                          });
                        }}
                        className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-[10.5px] font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
                      >
                        {g.name} ({g.count})
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : (
              <Field label="标的代码" hint={`当前识别：${currentMarket}`}>
                <input
                  className={INPUT}
                  value={form.symbol}
                  onChange={(e) => patch({ symbol: e.target.value })}
                  placeholder="AAPL / 腾讯 / 600519 / BTC-USDT"
                />
              </Field>
            )}

            <Field label="策略引擎" hint="按市场自动禁用错配策略">
              <select
                className={INPUT}
                value={form.strategy_id}
                onChange={(e) => patch({ strategy_id: e.target.value })}
                disabled={strategies.state !== "ready"}
              >
                {groupedStrategies.map(([groupLabel, list]) => (
                  <optgroup key={groupLabel} label={groupLabel}>
                    {list.map((s) => {
                      const ok = tab === "batch" || isStrategyApplicableToMarket(s, currentMarket);
                      const marketHint =
                        !ok && s.applicable_markets?.length
                          ? `（仅适用 ${s.applicable_markets.join("/")}）`
                          : "";
                      return (
                        <option key={s.id} value={s.id} disabled={!ok}>
                          {s.name}
                          {marketHint}
                        </option>
                      );
                    })}
                  </optgroup>
                ))}
              </select>
            </Field>

            <Field label="回测区间">
              <select
                className={INPUT}
                value={form.period}
                onChange={(e) => patch({ period: e.target.value })}
              >
                {PERIODS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </Field>

            {tab === "walk_forward" ? (
              <Field label="样本外折数（Folds）" hint="2 ~ 4 折">
                <select
                  className={INPUT}
                  value={wfSplits}
                  onChange={(e) => setWfSplits(e.target.value)}
                >
                  <option value="2">2 折滚动检验</option>
                  <option value="3">3 折滚动检验（推荐）</option>
                  <option value="4">4 折滚动检验</option>
                </select>
              </Field>
            ) : tab === "single" ? (
              <Field label="初始资金" hint={inferCurrencyFromSymbol(form.symbol)}>
                <input
                  className={INPUT}
                  inputMode="decimal"
                  value={form.initial_capital}
                  onChange={(e) => patch({ initial_capital: e.target.value })}
                />
              </Field>
            ) : null}
          </div>

          {/* Collapsible Advanced Execution & Risk Rules */}
          <div className="border-t border-line/70 px-3 py-2">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              aria-expanded={showAdvanced}
              className="pressable flex w-full flex-wrap items-center justify-between gap-2 text-left text-micro text-inkSoft hover:text-ink"
            >
              <span className="inline-flex items-center gap-1.5 font-medium">
                <SlidersHorizontal className="h-3.5 w-3.5 text-accent" aria-hidden />
                高级风控与交易成本
                <span className="font-normal text-muted">（{advancedSummary}）</span>
              </span>
              <span className="inline-flex items-center gap-1 text-nano text-accent">
                {showAdvanced ? "收起参数" : "展开微调"}
                <ChevronToggle open={showAdvanced} />
              </span>
            </button>

            <Collapsible open={showAdvanced}>
              <div className="mt-2.5 grid gap-2.5 border-t border-line/60 pt-2.5 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="手续费 / 滑点%" hint="每笔 / %">
                  <div className="grid grid-cols-2 gap-1">
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.commission}
                      onChange={(e) => patch({ commission: e.target.value })}
                      title="每笔手续费"
                    />
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.slippage_pct}
                      onChange={(e) => patch({ slippage_pct: e.target.value })}
                      title="滑点百分比 %"
                    />
                  </div>
                </Field>
                <Field label="硬止损 / T2 止盈%" hint="留空关闭">
                  <div className="grid grid-cols-2 gap-1">
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.stop_loss_pct}
                      onChange={(e) => patch({ stop_loss_pct: e.target.value })}
                      placeholder="止损%"
                    />
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.take_profit_pct}
                      onChange={(e) => patch({ take_profit_pct: e.target.value })}
                      placeholder="止盈%"
                    />
                  </div>
                </Field>
                <Field label="追踪止损% / T1分批%" hint="先平50%保本">
                  <div className="grid grid-cols-2 gap-1">
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.trailing_stop_pct}
                      onChange={(e) => patch({ trailing_stop_pct: e.target.value })}
                      placeholder="追踪%"
                    />
                    <input
                      className={INPUT}
                      inputMode="decimal"
                      value={form.partial_tp_pct}
                      onChange={(e) => patch({ partial_tp_pct: e.target.value })}
                      placeholder="T1%"
                    />
                  </div>
                </Field>
                <Field label="卖出冷静期（根）" hint="防损后接飞刀">
                  <div className="grid grid-cols-[minmax(52px,1fr)_auto] items-center gap-1.5">
                    <input
                      className={INPUT}
                      type="number"
                      min="0"
                      max="30"
                      value={form.cooldown_bars}
                      onChange={(e) => patch({ cooldown_bars: e.target.value })}
                    />
                    <label className="inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-control border border-line bg-panelSolid px-2 py-1.5 text-nano font-medium text-inkSoft hover:border-accent/40">
                      <input
                        type="checkbox"
                        checked={form.closed_bars_only}
                        onChange={(e) => patch({ closed_bars_only: e.target.checked })}
                        className="accent-accent"
                      />
                      闭合K线
                    </label>
                  </div>
                </Field>
              </div>
            </Collapsible>
          </div>

          {selectedStrategy ? (
            <div className="border-t border-line px-3 py-1.5 text-micro text-muted">
              {selectedStrategy.description}
              {selectedStrategy.applicable_markets?.length ? (
                <span className="ml-2 text-inkSoft">
                  · 适用市场：{selectedStrategy.applicable_markets.join(" / ")}
                </span>
              ) : null}
            </div>
          ) : null}
        </form>
      </Card>
      ) : null}

      <MotionPanel panelKey={tab} className="space-y-3">
        {tab === "studio" ? (
          <UnifiedStrategyStudioPanel
            defaultSymbol={normalizeSymbolInput(form.symbol) || "NVDA"}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

        {tab === "factors" ? (
          <FactorResearchLabPanel
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

        {tab === "portfolio" ? (
          <PortfolioBacktestEvolutionPanel
            prefill={portfolioPrefill}
            onPrefillConsumed={() => setPortfolioPrefill(null)}
          />
        ) : null}

        {/* ================================================= TAB 0: 6-STAGE / 12-STAGE CREDIBLE GOVERNANCE */}
        {tab === "governance" ? (
          <StrategyResearchCenterPanel
            symbol={normalizeSymbolInput(form.symbol) || "AAPL"}
            strategyId={form.strategy_id}
            period={form.period}
            initialCapital={commonExecPayload(form).initial_capital}
            commission={commonExecPayload(form).commission}
            slippagePct={commonExecPayload(form).slippage_pct}
            stopLossPct={commonExecPayload(form).stop_loss_pct}
            takeProfitPct={commonExecPayload(form).take_profit_pct}
            cooldownBars={commonExecPayload(form).cooldown_bars}
          />
        ) : null}

        {/* ================================================= TAB 1: SINGLE BACKTEST */}
        {tab === "single" ? (
          <>
            {result.state === "idle" ? (
              <Card>
                <EmptyBlock
                  title="准备运行单标回测"
                  description="推荐选择「缠论 1B/2B/3B 与中枢突破」或「RSI + EMA 共振计分卡」，查看首屏研究裁决与含 95% VaR / CVaR 的完整体检。"
                  action={
                    <Button variant="primary" size="sm" onClick={() => runSingle()}>
                      立即运行回测
                    </Button>
                  }
                />
              </Card>
            ) : null}
            {result.state === "loading" ? (
              <Card>
                <LoadingBlock label={`正在拉取 ${form.symbol} 历史行情并严格零未来函数逐根回放…`} rows={5} />
              </Card>
            ) : null}
            {result.state === "error" ? (
              <Card>
                <ErrorBlock
                  title="回测未通过适用性或数据门禁"
                  message={`${result.error}${result.code ? `（${result.code}）` : ""}。没有产生任何指标，不要据此判断策略优劣。`}
                  onRetry={() => runSingle()}
                />
              </Card>
            ) : null}
            {result.state === "ready" ? (
              <>
                {filledDefaults.length > 0 ? (
                  <Notice tone="warn" title="本次使用了兜底参数">
                    <ul className="list-disc pl-4 text-micro">
                      {filledDefaults.map((m) => (
                        <li key={m}>{m}</li>
                      ))}
                    </ul>
                  </Notice>
                ) : null}
                <BacktestView
                  result={result.data}
                  canAccessPrivate={canAccessPrivate}
                  onDeployShadow={() => deployToShadow(result.data.request.symbol)}
                  onOpenRobustness={() => handleTabChange("robustness")}
                  onOpenGovernance={() => handleTabChange("governance")}
                  deployingShadow={deployingShadow}
                />
              </>
            ) : null}
          </>
        ) : null}

        {/* ================================================= TAB 2: WALK-FORWARD OOS */}
        {tab === "walk_forward" ? (
          <>
            {wfState.state === "idle" ? (
              <Card>
                <EmptyBlock
                  title="Walk-Forward 滚动样本外检验"
                  description="把历史数据切分为多段「样本内（IS）→ 样本外（OOS）」前向窗口，严防参数过拟合，验证策略在未知行情中是否仍保持正期望。"
                  action={
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={runWalkForward}
                      icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                    >
                      立即运行样本外检验
                    </Button>
                  }
                />
              </Card>
            ) : null}
            {wfState.state === "loading" ? (
              <Card>
                <LoadingBlock label="正在切分多折样本外窗口并滚动验证…" rows={5} />
              </Card>
            ) : null}
            {wfState.state === "error" ? (
              <Card>
                <ErrorBlock title="样本外检验失败" message={wfState.error} onRetry={runWalkForward} />
              </Card>
            ) : null}
            {wfState.state === "ready" ? (
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      <span>
                        样本外滚动检验结论 · <span className="num">{wfState.data.symbol}</span>
                      </span>
                      <InfoTip text="Walk-Forward（WFO）将历史切分为连续的训练段（IS）与未知验证段（OOS），避免只挑历史最高分参数导致的过拟合。" />
                      <Pill tone={verdictTone(wfState.data.verdict)}>
                        {wfState.data.verdict_label}
                      </Pill>
                    </span>
                  }
                  aside={
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => deployToShadow(wfState.data.symbol)}
                      loading={deployingShadow}
                      icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
                    >
                      部署至零资金影子盘
                    </Button>
                  }
                />

                {wfState.data.summary ? (
                  <div className={METRIC_GRID}>
                    <Metric
                      label="样本内平均收益 (IS)"
                      value={fmtPct(wfState.data.summary.avg_is_return_pct)}
                    />
                    <Metric
                      label="样本外平均收益 (OOS)"
                      value={fmtPct(wfState.data.summary.avg_oos_return_pct)}
                      tone={wfState.data.summary.avg_oos_return_pct > 0 ? "positive" : "negative"}
                      sub={`盈利折数 ${wfState.data.summary.positive_oos_folds}/${wfState.data.summary.folds_count}`}
                    />
                    <Metric
                      label="样本外均值夏普"
                      value={
                        wfState.data.summary.avg_oos_sharpe == null
                          ? "—"
                          : fmtNumber(wfState.data.summary.avg_oos_sharpe, 2)
                      }
                      sub={
                        wfState.data.summary.oos_retention_ratio != null
                          ? `收益留存率 ${(wfState.data.summary.oos_retention_ratio * 100).toFixed(0)}%`
                          : "样本外成交 " + wfState.data.summary.total_oos_trades + " 笔"
                      }
                    />
                    <Metric
                      label="样本外最差回撤"
                      value={fmtPct(-wfState.data.summary.worst_oos_drawdown_pct)}
                      tone={wfState.data.summary.worst_oos_drawdown_pct > 20 ? "negative" : "neutral"}
                    />
                  </div>
                ) : null}

                {wfState.data.folds.length > 0 ? (
                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>折次</Th>
                        <Th>样本内区间 (IS)</Th>
                        <Th>样本外区间 (OOS)</Th>
                        <Th align="right">IS 收益</Th>
                        <Th align="right">OOS 收益</Th>
                        <Th align="right">OOS 夏普</Th>
                        <Th align="right">OOS 最大回撤</Th>
                        <Th align="right">OOS 胜率 / 笔数</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {wfState.data.folds.map((f) => (
                        <tr key={f.fold} className="hover:bg-panelAlt">
                          <Td className="num font-semibold">第 {f.fold} 折</Td>
                          <Td className="num text-nano text-muted">{f.is_range}</Td>
                          <Td className="num text-nano text-ink">{f.oos_range}</Td>
                          <Td align="right" className="num">{fmtPct(f.is_return_pct)}</Td>
                          <Td
                            align="right"
                            className={clsx(
                              "num font-semibold",
                              f.oos_return_pct > 0 ? "text-positive" : "text-negative",
                            )}
                          >
                            {fmtPct(f.oos_return_pct)}
                          </Td>
                          <Td align="right" className="num">
                            {f.oos_sharpe == null ? "—" : fmtNumber(f.oos_sharpe, 2)}
                          </Td>
                          <Td align="right" className="num text-negative">
                            {fmtPct(-f.oos_max_dd_pct)}
                          </Td>
                          <Td align="right" className="num text-nano">
                            {f.oos_win_rate_pct == null ? "—" : fmtRate(f.oos_win_rate_pct)} · {f.oos_trades} 笔
                          </Td>
                        </tr>
                      ))}
                    </tbody>
                  </TableWrap>
                ) : null}
              </Card>
            ) : null}
          </>
        ) : null}

        {/* ================================================= TAB 3: BATCH & RISK PARITY */}
        {tab === "batch" ? (
          <>
            {batchState.state === "idle" ? (
              <Card>
                <EmptyBlock
                  title="多标的批量扫描 & 风险平价配仓"
                  description="横向比较同一策略在多个股票/加密货币上的夏普、VaR 与总盈亏比，并基于 Ledoit-Wolf 收缩协方差矩阵计算等风险贡献（风险平价）与最小方差配仓。"
                  action={
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={runBatch}
                      icon={<Scale className="h-3.5 w-3.5" aria-hidden />}
                    >
                      开始扫描并计算配仓
                    </Button>
                  }
                />
              </Card>
            ) : null}
            {batchState.state === "loading" ? (
              <Card>
                <LoadingBlock label="正在批量回测多标的并求解 Ledoit-Wolf 风险平价权重…" rows={6} />
              </Card>
            ) : null}
            {batchState.state === "error" ? (
              <Card>
                <ErrorBlock title="批量扫描失败" message={batchState.error} onRetry={runBatch} />
              </Card>
            ) : null}
            {batchState.state === "ready" ? (
              <div className="space-y-3">
                {/* Leaderboard */}
                <Card>
                  <CardHeader
                    title={`多标的策略表现排行榜（成功 ${batchState.data.succeeded_count}/${batchState.data.count}）`}
                    description="按夏普比率与累计收益降序排列，支持将表现优异的标的直接部署至影子盘前向验证。"
                  />
                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>标的</Th>
                        <Th align="right">累计收益</Th>
                        <Th align="right">最大回撤</Th>
                        <Th align="right">夏普</Th>
                        <Th align="right">95% VaR / CVaR</Th>
                        <Th align="right">胜率 / 总盈亏比</Th>
                        <Th align="right">交易数</Th>
                        <Th align="right">操作</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {batchState.data.leaderboard.map((row) => (
                        <tr key={row.symbol} className="hover:bg-panelAlt">
                          <Td className="num font-semibold text-ink">{row.symbol}</Td>
                          {!row.success ? (
                            <Td colSpan={7} className="text-micro text-negative">
                              {row.error || "回测失败"}
                            </Td>
                          ) : (
                            <>
                              <Td
                                align="right"
                                className={clsx(
                                  "num font-semibold",
                                  (row.total_return_pct || 0) >= 0 ? "text-positive" : "text-negative",
                                )}
                              >
                                {fmtPct(row.total_return_pct)}
                              </Td>
                              <Td align="right" className="num text-negative">
                                {fmtPct(-(row.max_drawdown_pct || 0))}
                              </Td>
                              <Td align="right" className="num">
                                {row.sharpe_ratio == null ? "—" : fmtNumber(row.sharpe_ratio, 2)}
                              </Td>
                              <Td align="right" className="num text-nano">
                                {row.var_95_1d_pct == null ? "—" : `-${row.var_95_1d_pct}%`} /{" "}
                                {row.cvar_95_1d_pct == null ? "—" : `-${row.cvar_95_1d_pct}%`}
                              </Td>
                              <Td align="right" className="num text-nano">
                                {row.win_rate_pct == null ? "—" : fmtRate(row.win_rate_pct)} /{" "}
                                {row.profit_factor == null ? "—" : fmtNumber(row.profit_factor, 2)}
                              </Td>
                              <Td align="right" className="num">{row.trade_count}</Td>
                              <Td align="right">
                                <button
                                  type="button"
                                  onClick={() => deployToShadow(row.symbol)}
                                  disabled={deployingShadow}
                                  className="pressable text-micro font-medium text-accent hover:underline"
                                >
                                  部署影子盘 →
                                </button>
                              </Td>
                            </>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </TableWrap>
                </Card>

                {/* skfolio Risk Parity, HRP, Min-Variance & Min-CVaR Card */}
                {batchState.data.portfolio_allocation ? (
                  <Card>
                    <CardHeader
                      title={
                        <span className="flex items-center gap-1.5">
                          <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                          skfolio 机构级组合优化 · 风险平价 / HRP / Min-CVaR
                          <InfoTip text="由开源组合库 skfolio（BSD-3）+ Ledoit-Wolf 收缩协方差驱动：同时给出等风险贡献（Risk Parity）、层次聚类风险平价（HRP）、最小方差与最小 95% CVaR 尾部风险配仓。" />
                        </span>
                      }
                      description={batchState.data.portfolio_allocation.note}
                      aside={
                        <div className="flex flex-wrap items-center gap-1.5 text-nano">
                          <Badge tone="accent">
                            对齐样本 {batchState.data.portfolio_allocation.aligned_observations} 日
                          </Badge>
                          <Badge tone="neutral">
                            收缩系数 λ={batchState.data.portfolio_allocation.ledoit_wolf_shrinkage}
                          </Badge>
                        </div>
                      }
                    />
                    <div className="grid gap-3 p-3 md:grid-cols-2">
                      {(
                        [
                          {
                            title: "风险平价 Risk Parity（等风险贡献）",
                            data: batchState.data.portfolio_allocation.risk_parity,
                          },
                          ...(batchState.data.portfolio_allocation.hrp
                            ? [
                                {
                                  title: "层次风险平价 HRP（抗协方差噪声）",
                                  data: batchState.data.portfolio_allocation.hrp,
                                },
                              ]
                            : []),
                          {
                            title: "最小方差 Min-Variance（低波防守）",
                            data: batchState.data.portfolio_allocation.min_variance,
                          },
                          ...(batchState.data.portfolio_allocation.min_cvar
                            ? [
                                {
                                  title: "最小尾部风险 Min-CVaR（95% 防极端回撤）",
                                  data: batchState.data.portfolio_allocation.min_cvar,
                                },
                              ]
                            : []),
                        ]
                      ).map((box) => (
                        <div key={box.title} className="rounded-control border border-line bg-panelAlt p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-label font-semibold text-ink">{box.title}</span>
                            <span className="num text-nano text-muted">
                              年化波动 {fmtRate(box.data.annualized_volatility_pct, 2)}
                              {box.data.cvar_95_1d_pct != null
                                ? ` · 95% CVaR -${box.data.cvar_95_1d_pct.toFixed(2)}%`
                                : ""}
                            </span>
                          </div>
                          <div className="mt-2.5 space-y-2">
                            {Object.entries(box.data.weights).map(([sym, wPct]) => {
                              const rcPct = box.data.risk_shares[sym] ?? 0;
                              return (
                                <div key={sym}>
                                  <div className="flex items-center justify-between text-micro">
                                    <span className="num font-semibold text-ink">{sym}</span>
                                    <span className="num text-inkSoft">
                                      资金权重 <strong>{wPct.toFixed(1)}%</strong> · 风险贡献{" "}
                                      {rcPct.toFixed(1)}%
                                    </span>
                                  </div>
                                  <MotionBar
                                    percent={Math.max(2, wPct)}
                                    trackClassName="mt-1 h-1.5 bg-line"
                                    barClassName="bg-gradient-to-r from-[#26C9BF] to-[#2486EC]"
                                  />
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      ))}
                    </div>
                  </Card>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}

        {/* ================================================= TAB 4: SMA200 CASH PARKING */}
        {tab === "cash_parking" ? (
          <CashParkingPanel
            symbol={form.symbol}
            strategyId={form.strategy_id}
            period={form.period}
            execPayload={commonExecPayload()}
          />
        ) : null}

        {/* ================================================= TAB 5: 2D PLATEAU & MONTE CARLO */}
        {tab === "robustness" ? (
          <StrategyRobustnessPanel
            symbol={form.symbol}
            strategyId={form.strategy_id}
            period={form.period}
            initialCapital={commonExecPayload().initial_capital}
            commission={commonExecPayload().commission}
            slippagePct={commonExecPayload().slippage_pct}
            stopLossPct={commonExecPayload().stop_loss_pct}
            takeProfitPct={commonExecPayload().take_profit_pct}
            cooldownBars={commonExecPayload().cooldown_bars}
            preloadedTrades={result.state === "ready" ? result.data.trades : undefined}
          />
        ) : null}
      </MotionPanel>

      <AsyncJobsDrawer
        open={jobsDrawerOpen}
        onClose={() => setJobsDrawerOpen(false)}
        canMutate={canMutateLocalResearch}
        scope={accessTier}
      />

      <SyncConflictModal
        open={syncModalOpen}
        onClose={() => setSyncModalOpen(false)}
        runtimeMode={runtimeMode}
      />
    </div>
  );
}

export default function StrategyPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化策略实验室…" rows={5} />}>
      <StrategyLabInner />
    </Suspense>
  );
}

function BacktestView({
  result,
  canAccessPrivate,
  onDeployShadow,
  onOpenRobustness,
  onOpenGovernance,
  deployingShadow,
}: {
  result: BacktestResult;
  canAccessPrivate: boolean;
  onDeployShadow: () => void;
  onOpenRobustness?: () => void;
  onOpenGovernance?: () => void;
  deployingShadow: boolean;
}) {
  const { metrics, benchmark, request, research_verdict: rv } = result;
  const ccy = inferCurrencyFromSymbol(request.symbol);
  const selfBuyHoldIntentional = benchmark.source === "SELF_BUY_AND_HOLD";
  const degraded = benchmark.source === "BUY_AND_HOLD_SELF";
  const noBenchmark = benchmark.source === "NONE" || !benchmark.available;
  const dd = metrics.drawdown_detail;

  const tradesScrollRef = useRef<HTMLDivElement | null>(null);
  const tradesVirtualizer = useVirtualizer({
    count: result.trades.length,
    getScrollElement: () => tradesScrollRef.current,
    estimateSize: () => 40,
    overscan: 8,
  });
  const virtualTrades = tradesVirtualizer.getVirtualItems();
  const tradePadTop = virtualTrades.length > 0 ? virtualTrades[0].start : 0;
  const tradePadBottom =
    virtualTrades.length > 0
      ? Math.max(0, tradesVirtualizer.getTotalSize() - virtualTrades[virtualTrades.length - 1].end)
      : 0;

  const rvNoticeTone =
    rv?.tone === "positive"
      ? "success"
      : rv?.tone === "danger"
        ? "danger"
        : rv?.tone === "warning"
          ? "warn"
          : "info";

  return (
    <>
      {/* P1-01 / T10: First-Screen 4-State Research Verdict Banner */}
      {rv ? (
        <Notice
          tone={rvNoticeTone}
          title={`首屏研究裁决：${rv.label_zh}（单次回测非实盘准入许可）`}
        >
          <div className="space-y-2 text-micro">
            <p className="text-inkSoft">{rv.summary_zh}</p>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-ink">下一步建议：{rv.next_step_zh}</span>
              <div className="flex flex-wrap items-center gap-1.5">
                {onOpenGovernance ? (
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={onOpenGovernance}
                    icon={<ShieldCheck className="h-3.5 w-3.5" aria-hidden />}
                  >
                    前往六阶/12阶正式验真
                  </Button>
                ) : null}
                {rv.can_send_to_shadow_sandbox ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={onDeployShadow}
                    loading={deployingShadow}
                    icon={
                      !canAccessPrivate ? (
                        <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                      ) : (
                        <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
                      )
                    }
                  >
                    {canAccessPrivate ? "送入研究探索沙盒（不计入准入）" : "登录送入探索沙盒"}
                  </Button>
                ) : null}
              </div>
            </div>
          </div>
        </Notice>
      ) : null}

      <Card>
        <CardHeader
          title="回测结论与尾部风险体检"
          description={
            <span className="text-micro text-muted">
              <span className="num">{request.symbol}</span> · {result.strategy.name} ·{" "}
              <span className="num">{result.period.start ?? "—"}</span> 至{" "}
              <span className="num">{result.period.end ?? "—"}</span>（
              <span className="num">{result.period.bars}</span> 根 · 按{" "}
              <span className="num">{metrics.periods_per_year ?? 252}</span> 日年化）
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone="neutral">历史回测 · 非预测</Pill>
              {onOpenRobustness ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={onOpenRobustness}
                  icon={<Grid3X3 className="h-3.5 w-3.5 text-accent" aria-hidden />}
                >
                  参数高原 & 蒙特卡洛压测
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={onDeployShadow}
                loading={deployingShadow}
                icon={
                  !canAccessPrivate ? (
                    <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                  ) : (
                    <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
                  )
                }
              >
                {canAccessPrivate ? "送入研究探索沙盒" : "登录送入探索沙盒"}
              </Button>
            </div>
          }
        />

        <div className={METRIC_GRID}>
          <Metric
            label="累计收益"
            value={fmtPct(metrics.total_return_pct)}
            sub={`期末净值 ${fmtMoney(metrics.final_equity, 2, ccy)}`}
            tone={
              metrics.total_return_pct > 0
                ? "positive"
                : metrics.total_return_pct < 0
                  ? "negative"
                  : "neutral"
            }
          />
          <Metric
            label="年化收益"
            value={fmtPct(metrics.annualized_return_pct)}
            sub={`毛收益（未扣成本） ${fmtPct(metrics.gross_return_pct)}`}
            tone={
              metrics.annualized_return_pct > 0
                ? "positive"
                : metrics.annualized_return_pct < 0
                  ? "negative"
                  : "neutral"
            }
          />
          <Metric
            label="最大回撤"
            value={fmtPct(-metrics.max_drawdown_pct)}
            sub={
              dd
                ? dd.recovered
                  ? `已于 ${dd.recovered_date || "当期"} 修复`
                  : `谷底 ${dd.trough_date || "—"} · 尚未修复`
                : `年化波动 ${fmtRate(metrics.annualized_volatility_pct, 2)}`
            }
          />
          <Metric
            label={
              <span className="inline-flex items-center gap-1">
                <span>1日 95% VaR / CVaR</span>
                <InfoTip text="VaR 表示 95% 置信水平下单日可能出现的最大跌幅；CVaR（期望亏空）是跌破 VaR 后的极端尾部平均亏损。" />
              </span>
            }
            value={
              metrics.var_95_1d_pct == null
                ? "—"
                : `-${metrics.var_95_1d_pct}% / -${metrics.cvar_95_1d_pct ?? metrics.var_95_1d_pct}%`
            }
            sub={
              metrics.var_95_1d_pct == null
                ? "样本 < 60 根不硬算尾部风险"
                : "正常日 95% 置信亏损 / 尾部均值亏损"
            }
          />
        </div>

        <div className={METRIC_GRID}>
          <Metric
            label={
              <span className="inline-flex items-center gap-1">
                <span>夏普 / Sortino</span>
                <InfoTip text="夏普衡量每单位总波动换取的超额收益（>1 较优）；Sortino 仅惩罚下行波动；Calmar = 年化收益 / 最大回撤。" />
              </span>
            }
            value={`${metrics.sharpe_ratio == null ? "—" : fmtNumber(metrics.sharpe_ratio, 2)} / ${
              metrics.sortino_ratio == null ? "—" : fmtNumber(metrics.sortino_ratio, 2)
            }`}
            sub={`Calmar ${metrics.calmar_ratio == null ? "—" : fmtNumber(metrics.calmar_ratio, 2)}`}
          />
          <Metric
            label="胜率"
            value={metrics.win_rate_pct == null ? "—" : fmtRate(metrics.win_rate_pct)}
            sub={
              <span className="num">
                {metrics.winning_trades} 胜 / {metrics.losing_trades} 负
              </span>
            }
          />
          <Metric
            label={
              <span className="inline-flex items-center gap-1">
                <span>总盈亏比</span>
                <InfoTip text="总盈亏比（Profit Factor）= 总盈利金额 ÷ 总亏损金额，>1.5 通常具备正向优势；下方「单笔均盈/均亏」为平均每笔盈利与亏损之比。" />
              </span>
            }
            value={metrics.profit_factor == null ? "—" : fmtNumber(metrics.profit_factor, 2)}
            sub={
              metrics.payoff_ratio == null
                ? undefined
                : `单笔均盈/均亏 ${fmtNumber(metrics.payoff_ratio, 2)}`
            }
          />
          <Metric
            label="单笔数学期望"
            value={
              metrics.expectancy_r == null
                ? metrics.expectancy_amount == null
                  ? "—"
                  : fmtMoney(metrics.expectancy_amount, 2, ccy)
                : `${metrics.expectancy_r > 0 ? "+" : ""}${metrics.expectancy_r} R`
            }
            tone={
              (metrics.expectancy_amount || 0) > 0
                ? "positive"
                : (metrics.expectancy_amount || 0) < 0
                  ? "negative"
                  : "neutral"
            }
            sub={
              metrics.expectancy_amount != null
                ? `单笔均盈亏 ${fmtMoney(metrics.expectancy_amount, 2, ccy)}`
                : "需产生已平仓交易"
            }
          />
        </div>

        <dl className="grid gap-x-5 gap-y-0 px-3 py-2 text-label sm:grid-cols-2 lg:grid-cols-3">
          <Row
            label="已平仓次数"
            value={`${metrics.trade_count}`}
            sub={metrics.total_orders == null ? undefined : `共 ${metrics.total_orders} 笔成交`}
          />
          <Row
            label="平均持仓"
            value={metrics.avg_holding_days == null ? "—" : `${fmtNumber(metrics.avg_holding_days, 1)} 天`}
          />
          <Row
            label="交易成本"
            value={fmtMoney(metrics.total_fees_paid, 2, ccy)}
            sub={`占初始资金 ${fmtPct(-metrics.cost_drag_pct)}`}
          />
          <Row
            label="概率夏普比 (PSR)"
            value={
              metrics.probabilistic_sharpe_pct == null
                ? "—"
                : `${metrics.probabilistic_sharpe_pct.toFixed(1)}%`
            }
            sub={
              metrics.return_t_stat != null
                ? `t-stat ${metrics.return_t_stat >= 0 ? "+" : ""}${metrics.return_t_stat.toFixed(2)}（≥1.96 显著）`
                : undefined
            }
          />
          <Row
            label="Omega / Tail 比率"
            value={`${metrics.omega_ratio == null ? "—" : fmtNumber(metrics.omega_ratio, 2)} / ${
              metrics.tail_ratio == null ? "—" : fmtNumber(metrics.tail_ratio, 2)
            }`}
          />
          <Row
            label="Beta / 信息比率 (IR)"
            value={`${metrics.beta == null ? "—" : fmtNumber(metrics.beta, 2)} / ${
              metrics.information_ratio == null ? "—" : fmtNumber(metrics.information_ratio, 2)
            }`}
            sub={
              metrics.alpha_annualized_pct != null
                ? `年化 Alpha ${fmtPct(metrics.alpha_annualized_pct)}`
                : "需真实指数基准"
            }
          />
        </dl>
      </Card>

      <Card>
        <CardHeader
          title="基准对比与 Alpha / Beta 剥离"
          description={
            <span className="text-micro text-muted">
              {benchmark.source === "INDEX_BARS"
                ? `基准为 ${benchmark.label} 的真实日线，由 QuantStats 剥离指数 Beta 与主动信息比率（IR）。`
                : selfBuyHoldIntentional
                  ? `该标的自身即为核心宽基或加密基准锚（${benchmark.label}），直接对比策略择时净值与买入持有本标的的长期表现。`
                  : degraded
                    ? "未取到指数基准行情，当前只展示标的自购持有曲线，不能据此判断跑赢大盘。"
                    : "本次没有可用的基准数据，因此不比较基准收益与 Alpha。"}
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill
                tone={
                  benchmark.source === "INDEX_BARS" || selfBuyHoldIntentional
                    ? "positive"
                    : degraded
                      ? "caution"
                      : "negative"
                }
              >
                {benchmark.source === "INDEX_BARS"
                  ? "真实指数"
                  : selfBuyHoldIntentional
                    ? "买入持有自身"
                    : degraded
                      ? "降级基准"
                      : "无基准"}
              </Pill>
              <span className="text-micro text-muted">{benchmark.label}</span>
            </div>
          }
        />

        <div className={METRIC_GRID}>
          <Metric
            label="策略收益"
            value={fmtPct(metrics.total_return_pct)}
            tone={metrics.total_return_pct > 0 ? "positive" : metrics.total_return_pct < 0 ? "negative" : "neutral"}
          />
          <Metric
            label="基准收益"
            value={metrics.benchmark_return_pct == null ? "—" : fmtPct(metrics.benchmark_return_pct)}
            sub={noBenchmark ? "基准不可用" : degraded ? "降级基准，非指数" : benchmark.label}
          />
          <Metric
            label="超额收益（Alpha）"
            value={metrics.alpha_pct == null ? "—" : fmtPct(metrics.alpha_pct)}
            tone={metrics.alpha_pct == null ? "neutral" : metrics.alpha_pct > 0 ? "positive" : "negative"}
            sub={
              metrics.information_ratio != null
                ? `信息比率 IR ${metrics.information_ratio.toFixed(2)}`
                : undefined
            }
          />
          <Metric
            label="指数 Beta / 对齐"
            value={
              metrics.beta != null
                ? `β ${metrics.beta.toFixed(2)}`
                : benchmark.total_dates > 0
                  ? `${benchmark.aligned_dates}/${benchmark.total_dates}`
                  : "—"
            }
            sub={benchmark.total_dates > 0 ? `对齐 ${benchmark.aligned_dates}/${benchmark.total_dates} 日` : undefined}
          />
        </div>

        {degraded || noBenchmark || result.benchmark_error ? (
          <div className="px-3 pb-2.5">
            <Notice tone="warn" title={degraded ? "基准已降级，不是真实指数" : "基准数据说明"}>
              <span className="text-micro">
                {degraded
                  ? "指数基准拉取失败或日期对齐不足，已降级为「买持本标的自身」。"
                  : "基准行情缺失，资金曲线只画策略净值。"}
              </span>
              {result.benchmark_error ? (
                <div className="mt-1 text-micro text-caution">
                  后端原文：<span className="num">{result.benchmark_error}</span>
                </div>
              ) : null}
            </Notice>
          </div>
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title="资金曲线"
          description={
            <span className="text-micro text-muted">
              策略净值与基准净值按初始资金归一化；缺失的基准点不插值，直接断开。
            </span>
          }
        />
        <div className="px-2 pb-2.5 pt-2">
          <BacktestEquityChart result={result} />
        </div>
      </Card>

      {/* QuantStats Year x Month Return Heatmap Matrix */}
      {metrics.monthly_returns_matrix && metrics.monthly_returns_matrix.length > 0 ? (
        <Card>
          <CardHeader
            title="月度收益热力矩阵（Year × Month）"
            description="基于真实策略逐日净值复利聚合，直观检验收益来自持续分布还是单月偶发幸存。"
          />
          <TableWrap>
            <thead>
              <tr>
                <Th>年份</Th>
                {Array.from({ length: 12 }, (_, idx) => (
                  <Th key={idx + 1} align="right">
                    {idx + 1}月
                  </Th>
                ))}
                <Th align="right">全年累计</Th>
              </tr>
            </thead>
            <tbody>
              {metrics.monthly_returns_matrix.map((yrRow) => (
                <tr key={yrRow.year}>
                  <Td className="num font-semibold text-ink">{yrRow.year}</Td>
                  {Array.from({ length: 12 }, (_, idx) => {
                    const mVal = yrRow.months[String(idx + 1)] ?? null;
                    return (
                      <Td
                        key={idx + 1}
                        align="right"
                        className={clsx(
                          "num text-nano",
                          mVal === null
                            ? "text-mutedSoft"
                            : mVal > 3
                              ? "bg-positiveSoft/75 font-semibold text-positive"
                              : mVal > 0
                                ? "bg-positiveSoft/35 text-positive"
                                : mVal < -3
                                  ? "bg-negativeSoft/75 font-semibold text-negative"
                                  : mVal < 0
                                    ? "bg-negativeSoft/35 text-negative"
                                    : "text-inkSoft",
                        )}
                      >
                        {mVal === null ? "—" : `${mVal >= 0 ? "+" : ""}${mVal.toFixed(1)}%`}
                      </Td>
                    );
                  })}
                  <Td
                    align="right"
                    className={clsx(
                      "num font-bold",
                      yrRow.ytd_pct >= 0 ? "text-positive" : "text-negative",
                    )}
                  >
                    {fmtPct(yrRow.ytd_pct)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        </Card>
      ) : null}

      <Card>
        <CardHeader
          title="交易明细"
          description={
            <span className="text-micro text-muted">
              共 <span className="num">{result.trades.length}</span> 条记录（含 T1 分批止盈、追踪止损与信号平仓原因）。
            </span>
          }
        />
        {result.trades.length === 0 ? (
          <EmptyBlock title="本次回测没有产生交易" description="策略在该区间内未触发任何买卖条件。" />
        ) : (
          <div
            ref={tradesScrollRef}
            className="max-h-[480px] w-full max-w-full overflow-auto"
            data-virtualized-trades={result.trades.length}
          >
            <table className="w-full min-w-[640px] border-collapse text-body">
              <thead className="sticky top-0 z-10">
                <tr>
                  <Th>日期</Th>
                  <Th>动作 / 原因</Th>
                  <Th align="right">价格</Th>
                  <Th align="right">数量</Th>
                  <Th align="right">金额</Th>
                  <Th align="right">手续费</Th>
                  <Th align="right">滑点</Th>
                  <Th align="right">已实现盈亏</Th>
                </tr>
              </thead>
              <tbody>
                {virtualTrades.length > 0 ? (
                  <>
                    {tradePadTop > 0 ? (
                      <tr aria-hidden>
                        <td colSpan={8} style={{ height: `${tradePadTop}px`, padding: 0, border: 0 }} />
                      </tr>
                    ) : null}
                    {virtualTrades.map((vRow) => {
                      const t = result.trades[vRow.index];
                      if (!t) return null;
                      return (
                        <tr key={`${t.date}-${t.action}-${vRow.index}`} className="hover:bg-panelAlt">
                          <Td className="num text-muted">{t.date}</Td>
                          <Td>
                            <div className="flex items-center gap-1.5">
                              <Pill
                                tone={
                                  t.action === "BUY"
                                    ? "accent"
                                    : t.action === "SELL_PARTIAL"
                                      ? "positive"
                                      : "neutral"
                                }
                              >
                                {t.action === "BUY"
                                  ? "买入"
                                  : t.action === "SELL_PARTIAL"
                                    ? "T1 分批止盈"
                                    : "平仓卖出"}
                              </Pill>
                              {t.exit_reason ? (
                                <span className="text-nano text-muted">{t.exit_reason}</span>
                              ) : null}
                            </div>
                          </Td>
                          <Td align="right" className="num text-inkSoft">{fmtMoney(t.price, 2, ccy)}</Td>
                          <Td align="right" className="num text-inkSoft">{t.shares}</Td>
                          <Td align="right" className="num text-inkSoft">{fmtMoney(t.amount ?? t.price * t.shares, 2, ccy)}</Td>
                          <Td align="right" className="num text-muted">{fmtMoney(t.commission, 2, ccy)}</Td>
                          <Td align="right" className="num text-muted">{fmtMoney(t.slippage, 2, ccy)}</Td>
                          <Td align="right" className="num">
                            {t.pnl == null ? (
                              <span className="text-muted">—</span>
                            ) : (
                              <span className={t.pnl >= 0 ? "text-positive" : "text-negative"}>
                                {fmtMoney(t.pnl, 2, ccy)}
                                {t.pnl_pct != null ? `（${fmtPct(t.pnl_pct)}）` : ""}
                              </span>
                            )}
                          </Td>
                        </tr>
                      );
                    })}
                    {tradePadBottom > 0 ? (
                      <tr aria-hidden>
                        <td colSpan={8} style={{ height: `${tradePadBottom}px`, padding: 0, border: 0 }} />
                      </tr>
                    ) : null}
                  </>
                ) : (
                  result.trades.slice(0, 40).map((t, i) => (
                    <tr key={`${t.date}-${t.action}-${i}`} className="hover:bg-panelAlt">
                      <Td className="num text-muted">{t.date}</Td>
                      <Td>
                        <div className="flex items-center gap-1.5">
                          <Pill
                            tone={
                              t.action === "BUY"
                                ? "accent"
                                : t.action === "SELL_PARTIAL"
                                  ? "positive"
                                  : "neutral"
                            }
                          >
                            {t.action === "BUY"
                              ? "买入"
                              : t.action === "SELL_PARTIAL"
                                ? "T1 分批止盈"
                                : "平仓卖出"}
                          </Pill>
                          {t.exit_reason ? (
                            <span className="text-nano text-muted">{t.exit_reason}</span>
                          ) : null}
                        </div>
                      </Td>
                      <Td align="right" className="num text-inkSoft">{fmtMoney(t.price, 2, ccy)}</Td>
                      <Td align="right" className="num text-inkSoft">{t.shares}</Td>
                      <Td align="right" className="num text-inkSoft">{fmtMoney(t.amount ?? t.price * t.shares, 2, ccy)}</Td>
                      <Td align="right" className="num text-muted">{fmtMoney(t.commission, 2, ccy)}</Td>
                      <Td align="right" className="num text-muted">{fmtMoney(t.slippage, 2, ccy)}</Td>
                      <Td align="right" className="num">
                        {t.pnl == null ? (
                          <span className="text-muted">—</span>
                        ) : (
                          <span className={t.pnl >= 0 ? "text-positive" : "text-negative"}>
                            {fmtMoney(t.pnl, 2, ccy)}
                            {t.pnl_pct != null ? `（${fmtPct(t.pnl_pct)}）` : ""}
                          </span>
                        )}
                      </Td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}

function Row({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-1 last:border-0">
      <dt className="text-micro text-muted">{label}</dt>
      <dd className="num text-label font-medium text-ink">
        {value}
        {sub ? <span className="ml-1.5 font-normal text-micro text-muted">{sub}</span> : null}
      </dd>
    </div>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="flex flex-wrap items-baseline justify-between gap-1">
        <span className="text-label font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-micro text-muted">{hint}</span> : null}
      </span>
      <div className="mt-0.5 min-w-0">{children}</div>
    </label>
  );
}

function num(raw: string): number | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
}