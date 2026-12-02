"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  Bot,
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
import { AiStrategyCopilotPanel } from "@/components/AiStrategyCopilotPanel";
import { AsyncJobsDrawer } from "@/components/AsyncJobsDrawer";
const CashParkingPanel = dynamic(() => import("@/components/CashParkingPanel").then((m) => m.CashParkingPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载现金停泊防守分析…" rows={4} /> });
const StrategyResearchCenterPanel = dynamic(() => import("@/components/StrategyResearchCenterPanel").then((m) => m.StrategyResearchCenterPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载策略严选与防过拟合验证中心…" rows={5} /> });
const StrategyRobustnessPanel = dynamic(() => import("@/components/StrategyRobustnessPanel").then((m) => m.StrategyRobustnessPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载参数高原与稳健性压测…" rows={5} /> });
const UnifiedStrategyStudioPanel = dynamic(() => import("@/components/UnifiedStrategyStudioPanel").then((m) => m.UnifiedStrategyStudioPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载统一策略工作室…" rows={5} /> });
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
const PortfolioBacktestEvolutionPanel = dynamic(() => import("@/components/PortfolioBacktestEvolutionPanel").then((m) => m.PortfolioBacktestEvolutionPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载组合回测与进化面板…" rows={5} /> });
const FactorResearchLabPanel = dynamic(() => import("@/components/FactorResearchLabPanel").then((m) => m.FactorResearchLabPanel), { ssr: false, loading: () => <LoadingBlock label="正在加载因子研究实验室…" rows={5} /> });
import { SyncConflictModal } from "@/components/SyncConflictModal";
import { BacktestView } from "@/features/strategy/BacktestView";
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
  | "copilot"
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
    raw === "copilot" ||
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

  const [tab, setTab] = useState<LabTab>(() => parseLabTab(queryTab) ?? (querySym ? "single" : "copilot"));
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
      setTab(querySym ? "single" : "copilot");
    }
  }, [queryTab, querySym, viewerReady]);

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
  const primaryTab: "copilot" | "portfolio" | "single" | "factors" | "studio" | "governance" =
    isSingleDiagnosticGroup ? "single" : tab;

  return (
    <div className={`min-w-0 space-y-3 overflow-x-clip ${DENSE_TABLE}`}>
      <PageHead
        stage="策略与执行 · 写策略与验证"
        title="策略中心"
        subtitle="用大白话写下交易想法，系统自动转为可执行规则并完成含真实费率与双倍成本回测，验证通过即可一键投入自动影子盘。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setJobsDrawerOpen(true)}
              icon={<ListTodo className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              运行任务
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setSyncModalOpen(true)}
              icon={<GitCompareArrows className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              云端同步
            </Button>
            <Button
              variant="primary"
              size="sm"
              href="/trading"
              icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
            >
              前往自动影子盘 →
            </Button>
          </div>
        }
      />

      {/* 4-Step Human-First Strategy Workflow & Plain-Chinese Status Guide */}
      <Card className="p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
          <div className="text-micro font-semibold text-ink">
            策略四步验证路线（点任意步骤直达对应工作区）
          </div>
          <div className="flex flex-wrap items-center gap-1 text-nano text-muted">
            <span>状态流转：</span>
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
            onClick={() => handleTabChange(tab === "copilot" ? "studio" : "copilot")}
            className={clsx(
              "pressable rounded-control border p-2.5 text-left transition-colors duration-fast",
              tab === "copilot" || tab === "single" || tab === "studio" || tab === "factors"
                ? "border-accent/55 bg-accentSoft/45"
                : "border-line bg-panelAlt/40 hover:border-accent/35",
            )}
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>① 选规则跑历史回测</span>
              <Badge tone="neutral">第 1 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              用大白话生成、选内置模板或组合选股因子，按真实手续费与次日开盘价检验历史表现。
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
              通过未来区间防过拟合验证与双倍手续费压测，筛掉只靠运气好看的假高收益。
            </p>
          </button>

          <button
            type="button"
            onClick={() => router.push("/trading")}
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>③ 前向独立虚拟盘模拟</span>
              <Badge tone="accent">第 3 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              一键投入自动影子盘，每天按新收盘行情模拟下单、记录收益并在榜单优胜劣汰。
            </p>
          </button>

          <button
            type="button"
            onClick={() => router.push("/signals")}
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>④ 正式提醒与守护暂停</span>
              <Badge tone="positive">第 4 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              精选买卖与止损机会直发邮箱提醒；回撤超线自动暂停开新仓，全程不碰真钱。
            </p>
          </button>
        </div>
      </Card>

      {/* Primary Mode Switch Tabs (5 clean investor-friendly entries + collapsible advanced diagnostics, 100% URL ?tab= compatible) */}
      <div className="space-y-2">
        <SegmentedTabs
          ariaLabel="策略中心模式"
          size="md"
          variant="frosted"
          value={primaryTab === "governance" ? "studio" : primaryTab}
          onChange={(nextPrimary) => handleTabChange(nextPrimary)}
          items={[
            {
              id: "copilot",
              label: "AI 一句话写策略",
              icon: <Bot className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "portfolio",
              label: "多股组合回测与优化",
              icon: <Layers className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "single",
              label: "单股深度回测",
              icon: <LineChart className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "factors",
              label: "选股因子检验",
              icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "studio",
              label: "策略模板与档案",
              icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden />,
            },
          ]}
        />

        {tab === "studio" || tab === "governance" ? (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano"
            aria-label="策略模板与历史档案切换"
          >
            <span className="font-medium text-muted">子视图：</span>
            <button
              type="button"
              onClick={() => handleTabChange("studio")}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                tab === "studio"
                  ? "border-accent bg-accent text-white"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              策略模板与规则库
            </button>
            <button
              type="button"
              onClick={() => handleTabChange("governance")}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                tab === "governance"
                  ? "border-accent bg-accent text-white"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              历史版本与检验档案
            </button>
          </div>
        ) : null}

        {isSingleDiagnosticGroup ? (
          <details
            open={tab !== "single"}
            className="rounded-control border border-line bg-panelAlt/45 px-3 py-1.5 text-nano"
          >
            <summary className="cursor-pointer select-none font-medium text-inkSoft hover:text-ink">
              展开进阶稳健性检验工具（未来行情滚动检验 / 参数稳健与随机压测 / 大盘均线避险 / 多股对比配仓）
            </summary>
            <div
              className="mt-2 flex flex-wrap items-center gap-1.5 pb-0.5"
              aria-label="单股与进阶稳健性诊断子工具"
            >
              {(
                [
                  { id: "single" as LabTab, label: "单股深度回测" },
                  { id: "walk_forward" as LabTab, label: "未来行情滚动检验" },
                  { id: "robustness" as LabTab, label: "参数稳健与随机压测" },
                  { id: "cash_parking" as LabTab, label: "大盘均线避险轮动" },
                  { id: "batch" as LabTab, label: "多股对比与分散配仓" },
                ] as const
              ).map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  onClick={() => handleTabChange(sub.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-1 font-medium transition-colors duration-fast",
                    tab === sub.id
                      ? "border-accent bg-accent text-white"
                      : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                  )}
                >
                  {sub.label}
                </button>
              ))}
            </div>
          </details>
        ) : null}
      </div>

      {/* Shared Strategy & Practical Execution Rules Form (hidden in Copilot, Studio, Factors & Portfolio tabs) */}
      {tab !== "copilot" && tab !== "studio" && tab !== "factors" && tab !== "portfolio" ? (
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
                    运行单股深度回测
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
                    <span className="text-nano text-muted">分组快填：</span>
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
                        className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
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
        {tab === "copilot" ? (
          <AiStrategyCopilotPanel
            initialPrompt={searchParams.get("prompt")?.trim() || undefined}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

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
                  title="准备运行单股深度回测"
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
                  title="多标的批量扫描与风险分散配仓"
                  description="横向比较同一策略在多个股票/加密标的上的风险收益比、极端亏损幅度与总盈亏比，并自动测算风险均衡与低波动配仓方案。"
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
                <LoadingBlock label="正在批量回测多标的并测算风险均衡配仓比例…" rows={6} />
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
                    description="按风险收益比与累计收益降序排列，支持将表现突出的标的直接部署到自动影子盘跟踪。"
                  />
                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>标的</Th>
                        <Th align="right">累计收益</Th>
                        <Th align="right">最大回撤</Th>
                        <Th align="right">夏普比</Th>
                        <Th align="right">单日风险估算</Th>
                        <Th align="right">胜率 / 盈亏比</Th>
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
                                  (row.total_return_pct || 0) >= 0 ? "text-up" : "text-down",
                                )}
                              >
                                {fmtPct(row.total_return_pct)}
                              </Td>
                              <Td align="right" className="num text-down">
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

                {/* Portfolio Risk Parity / HRP / Min-Variance / Min-CVaR Allocation Card */}
                {batchState.data.portfolio_allocation ? (
                  <Card>
                    <CardHeader
                      title={
                        <span className="flex items-center gap-1.5">
                          <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                          组合仓位优化方案（均衡分散 · 低波动 · 防大跌）
                          <InfoTip text="结合历史收益率相关性自动计算多种组合配仓方案：均衡风控（各标的承担同等波动风险）、按相关性分层分散（避免扎堆同涨同跌）、低波动防守以及防极端大跌配仓。" />
                        </span>
                      }
                      description={batchState.data.portfolio_allocation.note}
                      aside={
                        <div className="flex flex-wrap items-center gap-1.5 text-nano">
                          <Badge tone="accent">
                            对齐交易日 {batchState.data.portfolio_allocation.aligned_observations} 天
                          </Badge>
                          <Badge tone="neutral">
                            稳健平滑系数 {batchState.data.portfolio_allocation.ledoit_wolf_shrinkage}
                          </Badge>
                        </div>
                      }
                    />
                    <div className="grid gap-3 p-3 md:grid-cols-2">
                      {(
                        [
                          {
                            title: "等风险配仓（让每只标的承担相近波动）",
                            data: batchState.data.portfolio_allocation.risk_parity,
                          },
                          ...(batchState.data.portfolio_allocation.hrp
                            ? [
                                {
                                  title: "分层分散配仓（按相关性拆解拥挤板块）",
                                  data: batchState.data.portfolio_allocation.hrp,
                                },
                              ]
                            : []),
                          {
                            title: "低波动稳健配仓（追求净值平稳）",
                            data: batchState.data.portfolio_allocation.min_variance,
                          },
                          ...(batchState.data.portfolio_allocation.min_cvar
                            ? [
                                {
                                  title: "防大跌控回撤配仓（压缩极端单日亏损）",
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
                                ? ` · 极端单日估损 -${box.data.cvar_95_1d_pct.toFixed(2)}%`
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
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <PageHead
            stage="策略执行 · 研究与验真"
            title="策略中心"
            subtitle="用大白话写策略、组合与单股深度回测、因子检验及 2× 交易成本压测，先验证再投入模拟交易（影子盘）。"
          />
          <LoadingBlock label="正在初始化策略中心…" rows={5} />
        </div>
      }
    >
      <StrategyLabInner />
    </Suspense>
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