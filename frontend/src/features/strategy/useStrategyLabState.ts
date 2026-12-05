"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  createShadowSession,
  fetchBacktestResult,
  fetchStrategies,
  fetchShadowSessions,
  fetchWatchlist,
  fetchWatchlistGroups,
  fetchWalkForwardResult,
  runBacktest,
  runBatchStrategyScan,
  runWalkForwardValidation,
  submitLocalJob,
  type BacktestResult,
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
import { useToast } from "@/components/motion";
import { fmtMoney } from "@/components/ui";
import {
  DEFAULT_FORM,
  classifyStrategyGroup,
  inferMarketCode,
  isStrategyApplicableToMarket,
  num,
  parseLabTab,
  walkForwardUnlocksPaper,
  type LabTab,
  type LoadState,
  type StrategyForm,
} from "./strategyHelpers";
import {
  clearStrategyTaskSnapshot,
  draftMatchesQuery,
  readStrategyTaskDraft,
  writeStrategyTaskSnapshot,
} from "./strategyTaskSnapshot";
import {
  backtestMatchesStrategyForm,
  walkForwardMatchesStrategyForm,
} from "./strategyTaskIdentity";

export function useStrategyLabState() {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, canMutateLocalResearch, runtimeMode, accessTier, ready: viewerReady } =
    useViewer();
  const searchParams = useSearchParams();
  const querySym = searchParams.get("symbol")?.trim() || "";
  const queryTab = searchParams.get("tab")?.trim() || "";
  const initialPrompt = searchParams.get("prompt")?.trim() || undefined;

  const [tab, setTab] = useState<LabTab>(() => parseLabTab(queryTab) ?? (querySym ? "single" : "portfolio"));
  const [portfolioPrefill, setPortfolioPrefill] = useState<PortfolioDraftPrefill | null>(null);
  const defaultTabAppliedRef = useRef(false);
  const [strategies, setStrategies] = useState<LoadState<Strategy[]>>({ state: "loading" });
  const [form, setForm] = useState<StrategyForm>(() => ({
    ...DEFAULT_FORM,
    symbol: querySym ? normalizeSymbolInput(querySym) : DEFAULT_FORM.symbol,
  }));
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [result, setResult] = useState<LoadState<BacktestResult>>({ state: "idle" });
  const [filledDefaults, setFilledDefaults] = useState<string[]>([]);
  const [wfSplits, setWfSplits] = useState("3");
  const [wfState, setWfState] = useState<LoadState<WalkForwardResponse>>({ state: "idle" });
  const [batchSymbols, setBatchSymbols] = useState("NVDA, AAPL, MSFT, 0700.HK, BTC-USDT");
  const [batchState, setBatchState] = useState<LoadState<BatchValidateResponse>>({ state: "idle" });
  const [fillingWatchlist, setFillingWatchlist] = useState(false);
  const [watchGroups, setWatchGroups] = useState<WatchlistGroup[]>([]);
  const [shadowSessions, setShadowSessions] = useState<ShadowSessionItem[]>([]);
  const [referenceError, setReferenceError] = useState<string | null>(null);
  const [deployingShadow, setDeployingShadow] = useState(false);
  const autoRanRef = useRef(false);
  const snapshotHydratedRef = useRef(false);
  const walkForwardSplitsUsedRef = useRef("3");
  const [taskSnapshotReady, setTaskSnapshotReady] = useState(false);

  const [jobsDrawerOpen, setJobsDrawerOpen] = useState(false);
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [queuingJob, setQueuingJob] = useState(false);

  useEffect(() => {
    const explicit = parseLabTab(queryTab);
    if (explicit) {
      setTab(explicit);
      defaultTabAppliedRef.current = true;
      return;
    }
    if (viewerReady && !defaultTabAppliedRef.current) {
      defaultTabAppliedRef.current = true;
      setTab(querySym ? "single" : "portfolio");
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

  useEffect(() => {
    const resolved = querySym ? normalizeSymbolInput(querySym) : getLastSymbol(DEFAULT_FORM.symbol);
    setForm((prev) => (prev.symbol === resolved ? prev : { ...prev, symbol: resolved }));
  }, [querySym]);

  useEffect(() => {
    if (snapshotHydratedRef.current) return;
    snapshotHydratedRef.current = true;
    if (typeof window === "undefined") {
      setTaskSnapshotReady(true);
      return;
    }
    const draft = readStrategyTaskDraft(window.sessionStorage);
    if (!draft || !draftMatchesQuery(draft, querySym)) {
      setTaskSnapshotReady(true);
      return;
    }

    autoRanRef.current = true;
    setForm(draft.form);
    setWfSplits(draft.wfSplits);
    walkForwardSplitsUsedRef.current = draft.wfSplits;
    setResult({ state: "loading" });
    let active = true;
    void (async () => {
      try {
        const storedResult = await fetchBacktestResult(draft.backtestResultId);
        if (!active) return;
        if (!backtestMatchesStrategyForm(draft.form, storedResult)) {
          throw new ApiError("服务端返回的任务结果与刷新前配置不一致，已停止恢复。", {
            code: "RESULT_IDENTITY_MISMATCH",
          });
        }
        setResult({ state: "ready", data: storedResult });

        if (!draft.walkForwardResultId) return;
        try {
          const storedWf = await fetchWalkForwardResult(draft.walkForwardResultId);
          if (!active) return;
          if (
            !walkForwardMatchesStrategyForm(
              draft.form,
              storedResult,
              storedWf,
              draft.wfSplits,
            )
          ) {
            throw new ApiError("服务端返回的样本外结果与刷新前任务不一致，已停止恢复。", {
              code: "WALK_FORWARD_IDENTITY_MISMATCH",
            });
          }
          setWfState({ state: "ready", data: storedWf });
        } catch (error) {
          if (!active) return;
          const apiError = error as ApiError;
          setWfState({
            state: "error",
            error: apiError.message || "样本外结果恢复失败。",
            code: apiError.code,
          });
        }
      } catch (error) {
        if (!active) return;
        const apiError = error as ApiError;
        setResult({
          state: "error",
          error: apiError.message || "原任务结果恢复失败，请重新运行。",
          code: apiError.code,
        });
        clearStrategyTaskSnapshot(window.sessionStorage);
      }
    })();
    setTaskSnapshotReady(true);
    return () => {
      active = false;
    };
  }, [querySym]);

  useEffect(() => {
    if (!taskSnapshotReady || typeof window === "undefined") return;
    const readyResult = result.state === "ready" ? result.data : null;
    const readyWf = wfState.state === "ready" ? wfState.data : null;
    if (!readyResult && !readyWf) return;
    if (readyResult && !backtestMatchesStrategyForm(form, readyResult)) return;
    const wfMatches =
      readyWf !== null &&
      walkForwardMatchesStrategyForm(form, readyResult, readyWf, wfSplits) &&
      walkForwardSplitsUsedRef.current === wfSplits;
    writeStrategyTaskSnapshot(window.sessionStorage, {
      form,
      wfSplits,
      result: readyResult,
      wfResult: wfMatches ? readyWf : null,
    });
  }, [form, result, taskSnapshotReady, wfSplits, wfState]);

  useEffect(() => {
    if (!taskSnapshotReady || result.state !== "ready") return;
    if (backtestMatchesStrategyForm(form, result.data)) return;
    setResult({ state: "idle" });
    setWfState({ state: "idle" });
    setFilledDefaults([]);
    if (typeof window !== "undefined") clearStrategyTaskSnapshot(window.sessionStorage);
  }, [form, result, taskSnapshotReady]);

  useEffect(() => {
    if (!taskSnapshotReady || wfState.state !== "ready") return;
    const readyResult = result.state === "ready" ? result.data : null;
    if (
      walkForwardSplitsUsedRef.current === wfSplits &&
      walkForwardMatchesStrategyForm(form, readyResult, wfState.data, wfSplits)
    ) {
      return;
    }
    setWfState({ state: "idle" });
    if (typeof window !== "undefined") clearStrategyTaskSnapshot(window.sessionStorage);
  }, [form, result, taskSnapshotReady, wfSplits, wfState]);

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
      setShadowSessions([]);
      setReferenceError(null);
      return;
    }
    setWatchGroups([]);
    setShadowSessions([]);
    setReferenceError(null);
    let active = true;
    void Promise.allSettled([fetchWatchlistGroups(), fetchShadowSessions()]).then(
      ([watchResult, shadowResult]) => {
        if (!active) return;
        const errors: string[] = [];
        if (watchResult.status === "fulfilled") {
          setWatchGroups(watchResult.value.groups || []);
        } else {
          errors.push(
            watchResult.reason instanceof ApiError
              ? `自选分组：${watchResult.reason.message}`
              : "自选分组读取失败",
          );
        }
        if (shadowResult.status === "fulfilled") {
          setShadowSessions(shadowResult.value.sessions || []);
        } else {
          errors.push(
            shadowResult.reason instanceof ApiError
              ? `影子盘：${shadowResult.reason.message}`
              : "影子盘记录读取失败",
          );
        }
        setReferenceError(errors.length > 0 ? errors.join("；") : null);
      },
    );
    return () => {
      active = false;
    };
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

  const runSingle = useCallback(
    async (overrideForm?: StrategyForm) => {
      const activeForm = overrideForm ?? form;
      const cleanSym = normalizeSymbolInput(activeForm.symbol);
      if (!cleanSym) return;
      if (cleanSym !== activeForm.symbol) {
        setForm((prev) => ({ ...prev, symbol: cleanSym }));
      }
      rememberSymbolGlobal(cleanSym);
      const ccy = inferCurrencyFromSymbol(cleanSym);
      setResult({ state: "loading" });
      setWfState({ state: "idle" });
      setFilledDefaults([]);
      if (typeof window !== "undefined") clearStrategyTaskSnapshot(window.sessionStorage);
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

  useEffect(() => {
    if (
      (tab === "single" || tab === "walk_forward") &&
      strategies.state === "ready" &&
      taskSnapshotReady &&
      !autoRanRef.current &&
      result.state === "idle"
    ) {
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
  }, [tab, strategies, form, querySym, result.state, runSingle, taskSnapshotReady]);

  const runWalkForward = async () => {
    const cleanSym = normalizeSymbolInput(form.symbol);
    if (!cleanSym) return;
    if (cleanSym !== form.symbol) patch({ symbol: cleanSym });
    if (
      result.state !== "ready" ||
      !backtestMatchesStrategyForm(form, result.data)
    ) {
      setWfState({
        state: "error",
        code: "BACKTEST_REQUIRED",
        error: "请先完成同一标的、同一策略、同一区间与同一执行参数的历史回测，样本外验证未解锁。",
      });
      toast({
        tone: "danger",
        title: "样本外验证尚未解锁",
        description: "先完成同一任务的历史回测，失败或参数已变更的结果不能进入下一步。",
      });
      return;
    }
    rememberSymbolGlobal(cleanSym);
    setWfState({ state: "loading" });
    walkForwardSplitsUsedRef.current = wfSplits;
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
    const backtestPermitsSandbox =
      result.state === "ready" &&
      backtestMatchesStrategyForm(form, result.data) &&
      normalizeSymbolInput(result.data.request.symbol) === sym &&
      result.data.research_verdict?.can_send_to_shadow_sandbox === true;
    const walkForwardPermitsSandbox =
      wfState.state === "ready" &&
      walkForwardUnlocksPaper(form, result, wfState, wfSplits) &&
      normalizeSymbolInput(wfState.data.symbol) === sym;
    if (!backtestPermitsSandbox && !walkForwardPermitsSandbox) {
      toast({
        tone: "danger",
        title: "研究裁决尚未允许进入模拟沙盒",
        description:
          "只有同一标的、策略、周期和全部执行参数的当前回测裁决允许，或同一任务的样本外验证明确通过后，才能创建影子盘。",
      });
      return;
    }
    setDeployingShadow(true);
    const exec = commonExecPayload();
    try {
      const res = await createShadowSession({
        symbol: sym,
        strategy_id: form.strategy_id,
        track: "SANDBOX_EXPLORATORY",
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
      setShadowSessions((prev) => [
        res.session,
        ...prev.filter((session) => session.id !== res.session.id),
      ]);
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
    strategies.state === "ready" ? strategies.data.find((s) => s.id === form.strategy_id) : undefined;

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

  return {
    router,
    canAccessPrivate,
    canMutateLocalResearch,
    runtimeMode,
    accessTier,
    initialPrompt,
    tab,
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
    filledDefaults,
    wfSplits,
    setWfSplits,
    wfState,
    batchSymbols,
    setBatchSymbols,
    batchState,
    fillingWatchlist,
    watchGroups,
    shadowSessions,
    referenceError,
    deployingShadow,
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
    loadStrategies,
    commonExecPayload,
    runSingle,
    runWalkForward,
    runBatch,
    fillBatchFromWatchlist,
    handleFormSubmit,
    deployToShadow,
    handleQueueAsyncJob,
    taskSnapshotReady,
  };
}
