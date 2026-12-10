"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  createShadowSession,
  fetchStrategies,
  fetchShadowSessionDetail,
  fetchWatchlist,
  fetchWatchlistGroups,
  runBacktest,
  runBatchStrategyScan,
  runWalkForwardValidation,
  submitLocalJob,
  type BacktestResult,
  type BacktestRequest,
  type BatchValidateResponse,
  type ShadowSessionItem,
  type Strategy,
  type WalkForwardResponse,
  type WatchlistGroup,
} from "@/lib/api";
import {
  getLastSymbol,
  inferCurrencyFromSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
import { useViewer } from "@/lib/viewer";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import type { StrategyCreateMode } from "@/components/AiStrategyCopilotPanel";
import type { CreatorEditSeed, SingleBacktestPrefill } from "@/components/UnifiedStrategyStudioPanel";
import type { DslRuleSeed } from "./DslRuleBuilderPanel";
import type { PythonSandboxSeed } from "./PythonSandboxPanel";
import type { BacktestTaskState } from "./StrategyBacktestPanels";
import { useToast } from "@/components/motion";
import { fmtMoney } from "@/components/ui";
import {
  DEFAULT_FORM,
  backtestRequestSignature,
  classifyStrategyGroup,
  inferMarketCode,
  isStrategyApplicableToMarket,
  num,
  parseLabTab,
  type LabTab,
  type LoadState,
  type StrategyForm,
} from "./strategyHelpers";

/**
 * 影子盘服务端默认风控（与 backend/trading/shadow_engine.py:205,209-210 一致）。
 * 表单留空时服务端就用这三个值，因此界面必须把它们当作"实际生效值"显示，不能写"无硬止损"。
 */
export const SHADOW_DEFAULT_STOP_LOSS_PCT = 6;
export const SHADOW_DEFAULT_TAKE_PROFIT_PCT = 15;
export const SHADOW_DEFAULT_MAX_DD_PCT = 12;

export function shadowSessionStatusLabel(status: string): string {
  if (status === "RUNNING") return "运行中";
  if (status === "PAUSED") return "已暂停";
  if (status === "GRADUATED") return "已晋级";
  if (status === "KILLED_BY_MORTALITY") return "已淘汰";
  if (status === "ARCHIVED") return "已归档";
  return status || "状态未知";
}

function parseCreateMode(raw: string | null | undefined): StrategyCreateMode | null {
  const v = (raw || "").trim().toLowerCase();
  if (v === "nl" || v === "dsl" || v === "sandbox") return v;
  return null;
}

export function useStrategyLabState() {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, canMutateLocalResearch, runtimeMode, accessTier, ready: viewerReady } =
    useViewer();
  const searchParams = useSearchParams();
  const querySym = searchParams.get("symbol")?.trim() || "";
  const queryTab = searchParams.get("tab")?.trim() || "";
  const queryMode = searchParams.get("mode")?.trim() || "";
  const initialPrompt = searchParams.get("prompt")?.trim() || undefined;

  const isCloudStatic = process.env.NEXT_PUBLIC_RUNTIME_MODE === "cloud";

  const [tab, setTab] = useState<LabTab>(() =>
    isCloudStatic ? "single" : (parseLabTab(queryTab) ?? "single"),
  );
  const [createMode, setCreateMode] = useState<StrategyCreateMode>(
    () => parseCreateMode(queryMode) ?? "nl",
  );
  const [dslSeed, setDslSeed] = useState<DslRuleSeed | null>(null);
  const [sandboxSeed, setSandboxSeed] = useState<PythonSandboxSeed | null>(null);
  const [portfolioPrefill, setPortfolioPrefill] = useState<PortfolioDraftPrefill | null>(null);
  const defaultTabAppliedRef = useRef(false);
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [form, setForm] = useState<StrategyForm>(() => ({
    ...DEFAULT_FORM,
    symbol: !isCloudStatic && querySym ? normalizeSymbolInput(querySym) : DEFAULT_FORM.symbol,
  }));
  const [formParams, setFormParams] = useState<Record<string, number | boolean | string>>({});
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [result, setResult] = useState<LoadState<BacktestResult>>({ state: "idle" });
  const [singleRequest, setSingleRequest] = useState<BacktestRequest | null>(null);
  const [filledDefaults, setFilledDefaults] = useState<string[]>([]);
  const [wfSplits, setWfSplits] = useState("3");
  const [wfState, setWfState] = useState<LoadState<WalkForwardResponse>>({ state: "idle" });
  const [batchSymbols, setBatchSymbols] = useState("NVDA, AAPL, MSFT, 0700.HK, BTC-USDT");
  const [batchState, setBatchState] = useState<LoadState<BatchValidateResponse>>({ state: "idle" });
  const [robustnessTaskState, setRobustnessTaskState] = useState<BacktestTaskState>("idle");
  const [fillingWatchlist, setFillingWatchlist] = useState(false);
  const [watchGroups, setWatchGroups] = useState<WatchlistGroup[]>([]);
  const [deployingShadow, setDeployingShadow] = useState(false);
  const [shadowLaunch, setShadowLaunch] = useState<LoadState<ShadowSessionItem>>({ state: "idle" });
  const autoRanRef = useRef(false);
  const autoRanWfRef = useRef(false);
  const autoRanBatchRef = useRef(false);

  const [jobsDrawerOpen, setJobsDrawerOpen] = useState(false);
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [queuingJob, setQueuingJob] = useState(false);

  useEffect(() => {
    let resolvedTab = parseLabTab(queryTab);
    let resolvedMode = parseCreateMode(queryMode);
    if (typeof window !== "undefined") {
      try {
        const sp = new URLSearchParams(window.location.search);
        if (!resolvedTab) resolvedTab = parseLabTab(sp.get("tab") || "");
        if (!resolvedMode) resolvedMode = parseCreateMode(sp.get("mode"));
      } catch {
        /* ignore */
      }
    }
    if (resolvedMode) {
      setCreateMode(resolvedMode);
    }
    if (resolvedTab) {
      setTab(resolvedTab);
      defaultTabAppliedRef.current = true;
      return;
    }
    if (viewerReady && !defaultTabAppliedRef.current) {
      defaultTabAppliedRef.current = true;
      setTab("single");
    }
  }, [queryTab, queryMode, querySym, viewerReady]);

  const syncUrlParams = useCallback((nextTab: LabTab, nextMode?: StrategyCreateMode | null) => {
    if (typeof window === "undefined") return;
    const qs = new URLSearchParams(window.location.search);
    qs.set("tab", nextTab);
    if (nextTab === "copilot" && nextMode) {
      qs.set("mode", nextMode);
    } else if (nextTab !== "copilot") {
      qs.delete("mode");
    }
    const nextUrl = `/strategy?${qs.toString()}`;
    window.history.replaceState(window.history.state, "", nextUrl);
  }, []);

  const handleTabChange = useCallback(
    (nextTab: LabTab) => {
      setTab(nextTab);
      defaultTabAppliedRef.current = true;
      syncUrlParams(nextTab, nextTab === "copilot" ? createMode : null);
    },
    [createMode, syncUrlParams],
  );

  const handleCreateModeChange = useCallback(
    (nextMode: StrategyCreateMode) => {
      setCreateMode(nextMode);
      setTab("copilot");
      defaultTabAppliedRef.current = true;
      syncUrlParams("copilot", nextMode);
    },
    [syncUrlParams],
  );

  const openInCreator = useCallback(
    (seed: CreatorEditSeed) => {
      if (seed.mode === "dsl") {
        setDslSeed({
          sourceId: seed.sourceId,
          nameZh: seed.nameZh,
          universe: seed.universe,
          filter: seed.filter,
          orderBy: seed.orderBy,
          topN: seed.topN,
          rebalance: seed.rebalance,
          weightScheme: seed.weightScheme,
          rawSourceCode: seed.rawSourceCode,
          parseWarnings: seed.parseWarnings,
        });
        handleCreateModeChange("dsl");
      } else {
        setSandboxSeed({
          kind: seed.kind,
          nameZh: seed.nameZh,
          sourceCode: seed.sourceCode,
        });
        handleCreateModeChange("sandbox");
      }
    },
    [handleCreateModeChange],
  );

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

  const patch = (next: Partial<StrategyForm>) => setForm((prev) => ({ ...prev, ...next }));

  const commonExecPayload = useCallback(
    (f: StrategyForm = form) => {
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

  const buildBacktestRequest = useCallback(
    (
      activeForm: StrategyForm = form,
      activeParams: Record<string, number | boolean | string> = formParams,
    ): BacktestRequest => ({
      symbol: normalizeSymbolInput(activeForm.symbol),
      strategy_id: activeForm.strategy_id,
      params: { ...activeParams },
      period: activeForm.period,
      ...commonExecPayload(activeForm),
    }),
    [form, formParams, commonExecPayload],
  );

  const runSingle = useCallback(
    async (overrideForm?: StrategyForm, overrideParams?: Record<string, number | boolean | string>) => {
      const activeForm = overrideForm ?? form;
      const activeParams = overrideParams ?? formParams;
      const cleanSym = normalizeSymbolInput(activeForm.symbol);
      if (!cleanSym) return;
      if (cleanSym !== activeForm.symbol) {
        setForm((prev) => ({ ...prev, symbol: cleanSym }));
      }
      rememberSymbolGlobal(cleanSym);
      const ccy = inferCurrencyFromSymbol(cleanSym);
      const submittedRequest = buildBacktestRequest(
        { ...activeForm, symbol: cleanSym },
        activeParams,
      );
      // Bind every result label and disclosure to this immutable request snapshot.
      // Subsequent form edits must not relabel an older chart with new parameters.
      setSingleRequest(submittedRequest);
      setResult({ state: "loading" });
      const cap = num(activeForm.initial_capital);
      const comm = num(activeForm.commission);
      setFilledDefaults([
        ...(cap == null ? [`初始资金留空，本次按 ${fmtMoney(100000, 2, ccy)} 运行`] : []),
        ...(comm == null ? [`手续费留空，本次按每笔 ${fmtMoney(1, 2, ccy)} 计算`] : []),
      ]);
      try {
        const data = await runBacktest(submittedRequest);
        if (!data || typeof data !== "object" || !data.request || !data.metrics) {
          setResult({
            state: "error",
            error: "回测接口未返回完整绩效结果，请稍后重试或切换标的参数",
          });
          return;
        }
        setResult({ state: "ready", data });
      } catch (e) {
        const err = e as ApiError;
        setResult({ state: "error", error: err.message, code: err.code });
      }
    },
    [form, formParams, buildBacktestRequest],
  );

  /**
   * 从外部（策略模板/已保存源码）带参进入单股回测。
   *
   * 诚实规则（2026-12 审计修复）：**永不替用户猜策略**。
   * - 明确给了 strategy_id 且该策略已注册且适配该市场 → 才自动运行；
   * - 给了 strategy_id 但注册表里没有/不适配 → 只带入标的，停下让用户自己选，并明确报警；
   *   此前这里会回落到"当前选中或第一个可用策略"并立刻跑，用户看到的回测其实不是他点的那个模板；
   * - 完全没给 strategy_id（模板没有同名回测策略）→ 带入标的与参数但不自动运行。
   */
  const launchSingleBacktest = useCallback(
    (prefill: SingleBacktestPrefill) => {
      const nextSym = prefill.symbol ? normalizeSymbolInput(prefill.symbol) : form.symbol;
      const avail = strategies.state === "ready" ? strategies.data : [];
      const symMarket = inferMarketCode(nextSym);
      const requestedId = (prefill.strategyId || "").trim();
      const nextParams = prefill.params || {};

      if (!requestedId) {
        setForm({ ...form, symbol: nextSym });
        setFormParams(nextParams);
        handleTabChange("single");
        toast({
          tone: "info",
          title: "已带入标的与参数，请手动选择回测策略",
          description:
            "这条模板在服务端没有同名的已注册回测策略，系统不会替你猜一个，请在下拉框选定策略后再点「运行回测」。",
        });
        return;
      }

      const requestedStrat = avail.find(
        (s) => s.id === requestedId && isStrategyApplicableToMarket(s, symMarket),
      );
      if (!requestedStrat) {
        setForm({ ...form, symbol: nextSym });
        setFormParams(nextParams);
        handleTabChange("single");
        toast({
          tone: "warn",
          title: "该策略无法用于当前标的，已停止自动回测",
          description:
            `「${requestedId}」未在服务端已注册策略表中，或不适配 ${nextSym} 的市场；请手动选择策略后再运行。`,
        });
        return;
      }

      const nextForm: StrategyForm = {
        ...form,
        symbol: nextSym,
        strategy_id: requestedStrat.id,
      };
      setForm(nextForm);
      setFormParams(nextParams);
      autoRanRef.current = true;
      handleTabChange("single");
      void runSingle(nextForm, nextParams);
    },
    [form, strategies, handleTabChange, runSingle, toast],
  );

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
      void runSingle({ ...form, symbol: sym, strategy_id: chosenId });
    }
  }, [tab, strategies, form, querySym, runSingle]);

  const executeWalkForward = useCallback(
    async (silentOnInvalid: boolean) => {
      const cleanSym = normalizeSymbolInput(form.symbol);
      if (!cleanSym) return;
      if (cleanSym !== form.symbol) setForm((prev) => ({ ...prev, symbol: cleanSym }));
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
        if (!data || typeof data !== "object" || !Array.isArray(data.folds)) {
          if (silentOnInvalid) {
            setWfState({ state: "idle" });
          } else {
            setWfState({
              state: "error",
              error: "样本外检验接口未返回完整结果，请稍后重试",
            });
          }
          return;
        }
        setWfState({ state: "ready", data });
      } catch (e) {
        if (silentOnInvalid) {
          setWfState({ state: "idle" });
          return;
        }
        const err = e as ApiError;
        setWfState({ state: "error", error: err.message, code: err.code });
      }
    },
    [form, wfSplits, commonExecPayload],
  );

  const runWalkForward = useCallback(() => executeWalkForward(false), [executeWalkForward]);

  const executeBatch = useCallback(
    async (silentOnInvalid: boolean) => {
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
        if (!data || typeof data !== "object" || !Array.isArray(data.leaderboard)) {
          if (silentOnInvalid) {
            setBatchState({ state: "idle" });
          } else {
            setBatchState({
              state: "error",
              error: "批量扫描接口未返回完整结果，请稍后重试",
            });
          }
          return;
        }
        setBatchState({ state: "ready", data });
      } catch (e) {
        if (silentOnInvalid) {
          setBatchState({ state: "idle" });
          return;
        }
        const err = e as ApiError;
        setBatchState({ state: "error", error: err.message, code: err.code });
      }
    },
    [batchSymbols, form.strategy_id, form.period, commonExecPayload],
  );

  const runBatch = useCallback(() => executeBatch(false), [executeBatch]);

  // Eliminate idle "未运行" empty shells: auto-run walk_forward & batch on first visit
  useEffect(() => {
    if (tab === "walk_forward" && strategies.state === "ready" && wfState.state === "idle" && !autoRanWfRef.current) {
      autoRanWfRef.current = true;
      void executeWalkForward(true);
    }
  }, [tab, strategies.state, wfState.state, executeWalkForward]);

  useEffect(() => {
    if (tab === "batch" && strategies.state === "ready" && batchState.state === "idle" && !autoRanBatchRef.current) {
      autoRanBatchRef.current = true;
      void executeBatch(true);
    }
  }, [tab, strategies.state, batchState.state, executeBatch]);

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
    if (tab === "single") void runSingle();
    else if (tab === "walk_forward") void runWalkForward();
    else if (tab === "batch") void runBatch();
    else void runSingle();
  };

  const deployToShadow = async (source?: BacktestRequest | string) => {
    if (!canAccessPrivate) {
      router.push(`/login?next=${encodeURIComponent(`/strategy?tab=${tab}`)}`);
      return;
    }
    const currentRequest = buildBacktestRequest();
    const submitted =
      typeof source === "string"
        ? { ...currentRequest, symbol: normalizeSymbolInput(source) }
        : source || currentRequest;
    const sym = normalizeSymbolInput(submitted.symbol);
    if (!sym) return;
    setDeployingShadow(true);
    setShadowLaunch({ state: "loading" });
    // 影子盘服务端默认风控（backend/trading/shadow_engine.py:205,209-210）：
    // 表单留空时服务端会强制 止损 6% / 止盈 15% / 淘汰线 12%，因此这里把"实际生效值"
    // 明确算出来并写进成功提示，避免界面说"无硬止损"而请求里其实带了 6%。
    const effectiveStopPct = submitted.stop_loss_pct ?? SHADOW_DEFAULT_STOP_LOSS_PCT / 100;
    const effectiveTakeProfitPct =
      submitted.take_profit_pct ?? SHADOW_DEFAULT_TAKE_PROFIT_PCT / 100;
    try {
      const res = await createShadowSession({
        symbol: sym,
        strategy_id: submitted.strategy_id,
        strategy_params: submitted.params,
        interval: "1d",
        initial_capital: submitted.initial_capital,
        stop_loss_pct: effectiveStopPct,
        take_profit_pct: effectiveTakeProfitPct,
        trailing_stop_pct: submitted.trailing_stop_pct,
        partial_tp_pct: submitted.partial_tp_pct,
        cooldown_bars: submitted.cooldown_bars,
        closed_bars_only: submitted.closed_bars_only,
      });
      const session = await fetchShadowSessionDetail(res.session.id).catch(() => res.session);
      setShadowLaunch({ state: "ready", data: session });
      const stopText = (effectiveStopPct * 100).toFixed(0);
      const tpText = (effectiveTakeProfitPct * 100).toFixed(0);
      const reused = res.status === "EXISTING";
      toast({
        tone: reused ? "info" : "success",
        title: reused
          ? `已复用同一配置的影子盘「${session.name}」`
          : `已送入研究探索沙盒影子盘「${session.name}」`,
        description:
          `当前状态：${shadowSessionStatusLabel(session.status)} · 实际生效风控：止损 ${stopText}% · ` +
          `止盈 ${tpText}% · 淘汰线 ${SHADOW_DEFAULT_MAX_DD_PCT}%` +
          (submitted.stop_loss_pct == null || submitted.take_profit_pct == null
            ? "（留空项按服务端默认值生效）"
            : "") +
          "；影子盘独立记录前向模拟表现，不计入正式实盘准入。",
        action: {
          label: "查看该影子盘 →",
          href: `/trading?tab=shadow&session=${session.id}`,
        },
      });
    } catch (e) {
      const err = e as ApiError;
      setShadowLaunch({ state: "error", error: err.message, code: err.code });
      toast({
        tone: "danger",
        title: "部署影子盘失败",
        description: err.message || "请检查策略参数后重试",
      });
    } finally {
      setDeployingShadow(false);
    }
  };

  const handleQueueAsyncJob = async () => {
    const cleanSym = normalizeSymbolInput(form.symbol) || DEFAULT_FORM.symbol;
    setQueuingJob(true);
    try {
      const jobType =
        tab === "robustness" ? "parameter_sweep" : tab === "batch" ? "screener_scan" : "backtest";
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
        description: `任务号 ${created.job_id.slice(0, 8)} · 正在后台排队运行，可随时在右上角「运行任务」查看进度。`,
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
    strategies.state === "ready" ? strategies.data.find((s) => s.id === form.strategy_id) : undefined;
  const singleRequestIsStale = useMemo(() => {
    if (!singleRequest || result.state === "idle") return false;
    return (
      backtestRequestSignature(singleRequest) !==
      backtestRequestSignature(buildBacktestRequest())
    );
  }, [singleRequest, result.state, buildBacktestRequest]);

  const advancedSummary = [
    form.stop_loss_pct
      ? `止损 ${form.stop_loss_pct}%`
      : `止损留空（回测不设硬止损；影子盘按服务端默认 ${SHADOW_DEFAULT_STOP_LOSS_PCT}%）`,
    form.take_profit_pct
      ? `止盈 ${form.take_profit_pct}%`
      : `止盈留空（回测不设；影子盘按服务端默认 ${SHADOW_DEFAULT_TAKE_PROFIT_PCT}%）`,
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
    isSingleDiagnosticGroup || tab === "portfolio"
      ? "single"
      : tab === "governance"
        ? "studio"
        : tab;

  return {
    router,
    canAccessPrivate,
    canMutateLocalResearch,
    runtimeMode,
    accessTier,
    initialPrompt,
    tab,
    createMode,
    dslSeed,
    sandboxSeed,
    primaryTab,
    isSingleDiagnosticGroup,
    portfolioPrefill,
    setPortfolioPrefill,
    strategies,
    form,
    patch,
    showAdvanced,
    setShowAdvanced,
    result,
    singleRequest,
    singleRequestIsStale,
    filledDefaults,
    wfSplits,
    setWfSplits,
    wfState,
    batchSymbols,
    setBatchSymbols,
    batchState,
    robustnessTaskState,
    setRobustnessTaskState,
    fillingWatchlist,
    watchGroups,
    deployingShadow,
    shadowLaunch,
    jobsDrawerOpen,
    setJobsDrawerOpen,
    syncModalOpen,
    setSyncModalOpen,
    queuingJob,
    currentMarket,
    groupedStrategies,
    selectedStrategy,
    advancedSummary,
    handleTabChange,
    handleCreateModeChange,
    openInCreator,
    launchSingleBacktest,
    loadStrategies,
    commonExecPayload,
    runSingle,
    runWalkForward,
    runBatch,
    fillBatchFromWatchlist,
    handleFormSubmit,
    deployToShadow,
    handleQueueAsyncJob,
  };
}
