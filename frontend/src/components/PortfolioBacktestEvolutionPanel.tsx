"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import {
  Archive,
  Award,
  CheckCircle2,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  cancelLocalJob,
  createEngineDeployment,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchEngineUniverses,
  fetchEngineVersions,
  fetchLocalJob,
  fetchLocalJobs,
  freezeEngineStrategyVersion,
  runEnginePortfolioBacktest,
  runEngineStrategyEvolution,
  submitLocalJob,
  updateEngineStrategyVersion,
  type EngineEvolutionRunResponse,
  type EngineLibraryItem,
  type EnginePortfolioBacktestResponse,
  type EngineSourceItem,
  type EngineStrategyVersionItem,
  type EngineUniverseGroup,
  type LocalJobRecord,
  type OrthogonalStrategyTemplateItem,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtNumber,
} from "@/components/ui";
import { Collapsible, useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import { PortfolioBacktestConfigPanel } from "@/features/strategy/PortfolioBacktestConfigPanel";
import {
  BacktestResultHeader,
  DrawdownCard,
  EquityCurveCard,
  KeyMetricsStrip,
  SecondaryMetricsStrip,
  TradesAndValidationCard,
  resolveBacktestTaskState,
} from "@/features/strategy/StrategyBacktestPanels";
import { parseDeclaredDslScope } from "@/features/strategy/dslRuleSeed";
import {
  StrategyValidationFlow,
  type ValidationStep,
} from "@/features/strategy/StrategyValidationFlow";
import type { LabTab } from "@/features/strategy/strategyHelpers";

const OrthogonalStrategyMatrixPanel = dynamic(
  () =>
    import("@/features/strategy/OrthogonalStrategyMatrixPanel").then(
      (m) => m.OrthogonalStrategyMatrixPanel,
    ),
  { ssr: false },
);

const PENDING_JOB_KEY = "qp.strategy.pendingJob";

type PendingJob = { id: string; type: string; ts: number };

/** 读取「在途后台任务」记录；损坏或过期（>24h）就当没有。 */
function readPendingJob(): PendingJob | null {
  try {
    const raw = window.localStorage.getItem(PENDING_JOB_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PendingJob;
    if (!parsed?.id || typeof parsed.id !== "string") return null;
    if (Date.now() - (parsed.ts || 0) > 24 * 60 * 60 * 1000) {
      window.localStorage.removeItem(PENDING_JOB_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function rememberPendingJob(id: string, type: string): void {
  try {
    window.localStorage.setItem(PENDING_JOB_KEY, JSON.stringify({ id, type, ts: Date.now() }));
  } catch {
    /* 存储被禁用时不影响任务本身 */
  }
}

function clearPendingJob(id?: string): void {
  try {
    const raw = window.localStorage.getItem(PENDING_JOB_KEY);
    if (!raw) return;
    if (id) {
      const parsed = JSON.parse(raw) as PendingJob;
      if (parsed?.id && parsed.id !== id) return;
    }
    window.localStorage.removeItem(PENDING_JOB_KEY);
  } catch {
    /* ignore */
  }
}

export type PortfolioDraftPrefill = {
  sourceMode: "template" | "user_source" | "inline";
  templateId?: string;
  sourceId?: number;
  kind: "dsl_cross_section" | "strategy_v2" | "builtin_portfolio";
  nameZh: string;
  sourceCode: string;
  universeRef?: string;
  benchmarkSymbol?: string;
  params?: Record<string, unknown>;
  autoAction?: "backtest" | "evolution";
};

function verdictMeta(verdict: string | null | undefined): { label: string; tone: PillTone } {
  switch ((verdict || "").toUpperCase()) {
    case "PASS":
      return { label: "通过盲测 (PASS)", tone: "positive" };
    case "WARN":
      return { label: "谨慎观察 (WARN)", tone: "caution" };
    case "REJECT":
      return { label: "不建议启用 (REJECT)", tone: "negative" };
    default:
      return { label: "待评估", tone: "neutral" };
  }
}

function lifecycleLabel(status: string): { label: string; tone: PillTone } {
  switch ((status || "").toUpperCase()) {
    case "VALIDATED":
      return { label: "已固化验真", tone: "accent" };
    case "SIGNAL_TRACKING":
      return { label: "纯信号追踪", tone: "positive" };
    case "PAPER":
      return { label: "模拟盘运行", tone: "positive" };
    case "LIVE":
      return { label: "实盘授权", tone: "caution" };
    case "RETIRED":
      return { label: "已退役", tone: "neutral" };
    default:
      return { label: status, tone: "neutral" };
  }
}

function stageLabelZh(stage: string): string {
  switch (stage) {
    case "QUEUED":
      return "排队等待执行";
    case "STARTING":
    case "PREPARING_PORTFOLIO":
    case "PREPARING_EVOLUTION":
      return "初始化策略与参数空间";
    case "FETCHING_MARKET_DATA":
      return "拉取分组历史行情";
    case "SIMULATING_PORTFOLIO":
      return "执行四市场因果撮合回测";
    case "SEARCHING_IS_OOS":
      return "样本内寻优与滚动样本外验真";
    case "REFINING_PLATEAU":
      return "参数高原局部加密搜索";
    case "BLIND_HOLDOUT_AUDIT":
      return "盲测保留区终审（仅 Top-3）";
    case "FINALIZING_CHAMPION":
      return "生成冠军全周期体检报告";
    case "COMPLETED":
      return "全部完成";
    default:
      return stage || "计算中";
  }
}

function formatParamsCompact(params: Record<string, unknown> | undefined): string {
  if (!params) return "默认参数";
  const entries = Object.entries(params);
  if (!entries.length) return "默认参数";
  return entries.map(([k, v]) => `${k}=${String(v)}`).join(" · ");
}

function isValidPortfolioBacktest(res: unknown): res is EnginePortfolioBacktestResponse {
  if (!res || typeof res !== "object") return false;
  const candidate = res as Partial<EnginePortfolioBacktestResponse>;
  return Boolean(
    candidate.metrics &&
      typeof candidate.metrics === "object" &&
      typeof candidate.metrics.total_return_pct === "number",
  );
}

function isValidEvolutionResult(res: unknown): res is EngineEvolutionRunResponse {
  if (!res || typeof res !== "object") return false;
  const candidate = res as Partial<EngineEvolutionRunResponse>;
  return Boolean(candidate.champion && candidate.windows);
}

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

export function PortfolioBacktestEvolutionPanel({
  prefill,
  onPrefillConsumed,
  onSwitchTab,
}: {
  prefill?: PortfolioDraftPrefill | null;
  onPrefillConsumed?: () => void;
  onSwitchTab?: (tab: LabTab) => void;
}) {
  const { toast } = useToast();
  const router = useRouter();
  const { canMutate } = useViewer();

  // Catalogs
  const [templates, setTemplates] = useState<EngineLibraryItem[]>([]);
  const [sources, setSources] = useState<EngineSourceItem[]>([]);
  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);
  const [versions, setVersions] = useState<EngineStrategyVersionItem[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);

  // Selected strategy config
  const [strategyChoice, setStrategyChoice] = useState<string>("tpl:09_dsl_semiconductor_momentum_quality");
  const [customInline, setCustomInline] = useState<PortfolioDraftPrefill | null>(null);
  const [universeRef, setUniverseRef] = useState<string>("group:02｜半导体与存储");
  const [customSymbolsText, setCustomSymbolsText] = useState<string>("");
  const [benchmarkSymbol, setBenchmarkSymbol] = useState<string>("QQQ");
  const [period, setPeriod] = useState<string>("2y");
  const [initialCapital, setInitialCapital] = useState<number>(100000);
  const [rebalance, setRebalance] = useState<string>("weekly");
  const [topN, setTopN] = useState<number>(6);
  const [weightScheme, setWeightScheme] = useState<string>("inverse_vol");
  const [stopLossPct, setStopLossPct] = useState<number>(0);
  const [realisticCosts, setRealisticCosts] = useState<boolean>(true);
  const [maxSymbols, setMaxSymbols] = useState<number>(25);

  // Evolution controls
  const [searchMethod, setSearchMethod] = useState<"adaptive_refine" | "grid" | "random">("adaptive_refine");
  const [maxTrials, setMaxTrials] = useState<number>(12);

  // Execution state
  const [runningBacktest, setRunningBacktest] = useState(false);
  const [runningEvolution, setRunningEvolution] = useState(false);
  const [activeJob, setActiveJob] = useState<LocalJobRecord | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  // 最近一次触发的动作：用于把「失败」归到回测还是样本外验证，避免状态含糊
  const [lastAction, setLastAction] = useState<"backtest" | "evolution" | null>(null);

  // Results
  const [btResult, setBtResult] = useState<EnginePortfolioBacktestResponse | null>(null);
  const [evoResult, setEvoResult] = useState<EngineEvolutionRunResponse | null>(null);

  // Freeze version dialog/bar
  const [freezeNote, setFreezeNote] = useState<string>("");
  const [freezing, setFreezing] = useState(false);

  // Detail sub-toggles
  const [showTrades, setShowTrades] = useState(false);
  // 版本库是真实数据，可能几十条；默认收起前 6 条，避免把页面拉成几屏长
  const [showAllVersions, setShowAllVersions] = useState(false);
  const [showRebalances, setShowRebalances] = useState(false);
  const [pendingAutoAction, setPendingAutoAction] = useState<"backtest" | "evolution" | null>(null);

  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const autoRanInitialRef = useRef(false);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  const loadVersions = useCallback(() => {
    setVersionsLoading(true);
    fetchEngineVersions({ include_archived: false })
      .then((res) => setVersions(res.items || []))
      .catch(() => {})
      .finally(() => setVersionsLoading(false));
  }, []);

  useEffect(() => {
    fetchEngineLibrary("strategy")
      .then((res) => {
        const list = res.strategies || [];
        setTemplates(list);
        if (list.length > 0 && !prefill) {
          const dslFirst = list.find((s) => s.kind === "dsl_cross_section") || list[0];
          setStrategyChoice(`tpl:${dslFirst.id}`);
          if (dslFirst.default_universe) setUniverseRef(dslFirst.default_universe);
          if (dslFirst.benchmark_symbol) setBenchmarkSymbol(dslFirst.benchmark_symbol);
        }
      })
      .catch(() => {});

    fetchEngineUniverses()
      .then((u) => {
        setGroups(u.watchlist_groups || []);
      })
      .catch(() => {});
  }, [prefill]);

  useEffect(() => {
    fetchEngineSources()
      .then((res) => {
        setSources((res.items || []).filter((s) => s.kind !== "indicator_v2"));
      })
      .catch(() => {});
    loadVersions();
  }, [loadVersions]);

  // Apply prefill sent from My Strategies / Create Strategy / Factor Lab
  useEffect(() => {
    if (!prefill) return;
    setCustomInline(prefill);
    if (prefill.sourceMode === "template" && prefill.templateId) {
      setStrategyChoice(`tpl:${prefill.templateId}`);
    } else if (prefill.sourceMode === "user_source" && prefill.sourceId) {
      setStrategyChoice(`src:${prefill.sourceId}`);
    } else {
      setStrategyChoice("inline:draft");
    }
    if (prefill.universeRef) setUniverseRef(prefill.universeRef);
    if (prefill.benchmarkSymbol) setBenchmarkSymbol(prefill.benchmarkSymbol);
    if (prefill.params) {
      if (typeof prefill.params.top_n === "number") setTopN(prefill.params.top_n);
      if (typeof prefill.params.rebalance === "string") setRebalance(prefill.params.rebalance);
      if (typeof prefill.params.weight_scheme === "string") setWeightScheme(prefill.params.weight_scheme);
    }
    setPendingAutoAction(prefill.autoAction || "backtest");
    onPrefillConsumed?.();
  }, [prefill, onPrefillConsumed]);

  const activeStrategyInfo = useMemo(() => {
    if (strategyChoice === "inline:draft" && customInline) {
      return {
        kind: customInline.kind,
        nameZh: customInline.nameZh,
        sourceCode: customInline.sourceCode,
        templateId: customInline.templateId,
        sourceId: customInline.sourceId,
        params: customInline.params || {},
      };
    }
    if (strategyChoice.startsWith("src:")) {
      const sid = Number(strategyChoice.slice(4));
      const found = sources.find((s) => s.id === sid);
      if (found) {
        return {
          kind: found.kind as "dsl_cross_section" | "strategy_v2",
          nameZh: found.name_zh,
          sourceCode: found.source_code,
          sourceId: found.id,
          templateId: found.template_id || undefined,
          params: found.params || {},
        };
      }
    }
    const tid = strategyChoice.startsWith("tpl:") ? strategyChoice.slice(4) : strategyChoice;
    const tpl = templates.find((t) => t.id === tid) || templates[0];
    if (tpl) {
      const defParams: Record<string, unknown> = {};
      (tpl.params || []).forEach((p) => {
        defParams[p.name] = p.default;
      });
      return {
        kind: (tpl.kind === "dsl_cross_section" ? "dsl_cross_section" : "strategy_v2") as
          | "dsl_cross_section"
          | "strategy_v2",
        nameZh: tpl.name_zh,
        sourceCode: tpl.source_code,
        templateId: tpl.id,
        sourceId: undefined,
        params: defParams,
      };
    }
    return null;
  }, [strategyChoice, customInline, sources, templates]);

  const declaredRuleScope = useMemo(() => {
    if (!activeStrategyInfo || activeStrategyInfo.kind !== "dsl_cross_section") return null;
    return parseDeclaredDslScope(activeStrategyInfo.sourceCode);
  }, [activeStrategyInfo]);
  const effectiveScopeCount = declaredRuleScope?.mode === "full"
    ? Number.POSITIVE_INFINITY
    : (declaredRuleScope?.limit ?? maxSymbols);

  const buildPayload = useCallback(
    (extra?: Record<string, unknown>): Record<string, unknown> => {
      const info = activeStrategyInfo;
      const customSyms = customSymbolsText
        .split(/[,;\s]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);

      const base: Record<string, unknown> = {
        universe_ref: customSyms.length > 0 ? "custom" : universeRef,
        custom_symbols: customSyms.length > 0 ? customSyms : undefined,
        benchmark_symbol: benchmarkSymbol.trim().toUpperCase() || "QQQ",
        period,
        initial_capital: initialCapital,
        rebalance,
        top_n: topN,
        weight_scheme: weightScheme,
        realistic_costs: realisticCosts,
        stop_loss_pct: stopLossPct > 0 ? stopLossPct / 100 : undefined,
        max_symbols: maxSymbols,
      };

      if (info) {
        base.kind = info.kind;
        base.name_zh = info.nameZh;
        if (info.sourceId) base.source_id = info.sourceId;
        if (info.templateId) base.template_id = info.templateId;
        if (strategyChoice === "inline:draft") {
          base.source_code = info.sourceCode;
        }
        const rawParams = info.params || {};
        const overlayCfg = rawParams.risk_overlay;
        if (overlayCfg && typeof overlayCfg === "object" && !Array.isArray(overlayCfg)) {
          base.risk_overlay = overlayCfg;
        }
        if (info.kind === "dsl_cross_section" || info.kind === "builtin_portfolio") {
          base.params = {
            ...rawParams,
            top_n: topN,
            rebalance,
            weight_scheme: weightScheme,
          };
        } else if (Object.keys(rawParams).length > 0) {
          base.params = rawParams;
        }
      }
      return { ...base, ...(extra || {}) };
    },
    [
      activeStrategyInfo,
      customSymbolsText,
      universeRef,
      benchmarkSymbol,
      period,
      initialCapital,
      rebalance,
      topN,
      weightScheme,
      realisticCosts,
      stopLossPct,
      maxSymbols,
      strategyChoice,
    ],
  );

  const applyJobResult = useCallback(
    (rec: LocalJobRecord) => {
      if (!rec.result) return;
      if (rec.job_type === "strategy_evolution") {
        if (!isValidEvolutionResult(rec.result)) {
          setErrorMsg("参数进化返回结果不完整，请稍后重试。");
          return;
        }
        const parsed = rec.result;
        setEvoResult(parsed);
        if (isValidPortfolioBacktest(parsed.champion_backtest)) {
          setBtResult(parsed.champion_backtest);
        }
        toast({
          tone: parsed.verdict === "PASS" ? "success" : "info",
          title: `进化完成：${verdictMeta(parsed.verdict).label}`,
        });
      } else {
        if (!isValidPortfolioBacktest(rec.result)) {
          setErrorMsg("组合回测返回结果不完整，请检查行情与策略设置后重试。");
          return;
        }
        setBtResult(rec.result);
        setEvoResult(null);
        toast({ tone: "success", title: "多标组合回测已完成" });
      }
    },
    [toast],
  );
  const applyJobResultRef = useRef(applyJobResult);
  useEffect(() => {
    applyJobResultRef.current = applyJobResult;
  }, [applyJobResult]);

  const pollJobUntilDone = useCallback(
    (jobId: string, onSucceeded?: (rec: LocalJobRecord) => void) => {
      stopPolling();
      const pollOnce = async () => {
        try {
          const rec = await fetchLocalJob(jobId);
          setActiveJob(rec);
          if (rec.status === "SUCCEEDED") {
            stopPolling();
            setRunningBacktest(false);
            setRunningEvolution(false);
            clearPendingJob(rec.job_id);
            (onSucceeded || applyJobResultRef.current)(rec);
          } else if (rec.status === "FAILED" || rec.status === "CANCELLED") {
            stopPolling();
            setRunningBacktest(false);
            setRunningEvolution(false);
            clearPendingJob(rec.job_id);
            if (rec.status === "FAILED") {
              setErrorMsg(rec.error_message || "后台计算失败，请检查参数后重试。");
            } else {
              toast({ tone: "info", title: "后台研究任务已取消" });
            }
          }
        } catch (err) {
          stopPolling();
          setRunningBacktest(false);
          setRunningEvolution(false);
          setErrorMsg(err instanceof ApiError ? err.message : "查询任务进度失败");
        }
      };
      void pollOnce();
      pollTimerRef.current = setInterval(() => {
        void pollOnce();
      }, 1200);
    },
    [stopPolling, toast],
  );


  // 后台任务可离开：提交时把手上的任务号写进本地记录，回到本页后按任务号接回进度/结果，
  // 不靠「猜最近一条任务」，也不会把别人的结果当成当前配置的结果。
  useEffect(() => {
    const raw = readPendingJob();
    if (!raw) return;
    autoRanInitialRef.current = true;
    let cancelled = false;
    fetchLocalJob(raw.id)
      .then((job) => {
        if (cancelled) return;
        setActiveJob(job);
        if (job.job_type === "strategy_evolution") {
          setLastAction("evolution");
          setRunningEvolution(true);
        } else {
          setLastAction("backtest");
          setRunningBacktest(true);
        }
        if (job.status === "SUCCEEDED") {
          setRunningBacktest(false);
          setRunningEvolution(false);
          applyJobResultRef.current(job);
          clearPendingJob(job.job_id);
          toast({
            tone: "success",
            title: "离开页面期间的后台任务已完成",
            description: "结果已自动填入下方，未重复提交任务。",
          });
          return;
        }
        if (job.status === "FAILED") {
          setRunningBacktest(false);
          setRunningEvolution(false);
          setErrorMsg(job.error_message || "后台计算失败，请检查参数后重试。");
          clearPendingJob(job.job_id);
          return;
        }
        if (job.status === "CANCELLED") {
          setRunningBacktest(false);
          setRunningEvolution(false);
          clearPendingJob(job.job_id);
          return;
        }
        toast({
          tone: "info",
          title: "已接回后台任务进度",
          description: "任务在后台执行，离开页面不会中断；完成后这里会自动填入结果。",
        });
        pollJobUntilDone(job.job_id);
      })
      .catch(() => {
        clearPendingJob(raw.id);
      });
    return () => {
      cancelled = true;
    };
  }, [pollJobUntilDone, toast]);

  const handleResetConfig = useCallback(() => {
    const firstTemplate = templates.find((t) => t.kind === "dsl_cross_section") || templates[0];
    if (firstTemplate) {
      setStrategyChoice(`tpl:${firstTemplate.id}`);
      setUniverseRef(firstTemplate.default_universe || "pool:US_BROAD");
      setBenchmarkSymbol(firstTemplate.benchmark_symbol || "QQQ");
    } else {
      setStrategyChoice("tpl:09_dsl_semiconductor_momentum_quality");
      setUniverseRef("pool:US_BROAD");
      setBenchmarkSymbol("QQQ");
    }
    setCustomInline(null);
    setPeriod("2y");
    setInitialCapital(100000);
    setRebalance("weekly");
    setTopN(6);
    setWeightScheme("inverse_vol");
    setStopLossPct(0);
    setRealisticCosts(true);
    setMaxSymbols(25);
    setCustomSymbolsText("");
    setSearchMethod("adaptive_refine");
    setMaxTrials(12);
    setErrorMsg(null);
    toast({ tone: "info", title: "已恢复默认回测参数" });
  }, [templates, toast]);

  const handleRunPortfolioBacktest = useCallback(
    async (forceAsync = false, silentOnInvalid = false) => {
      if (!activeStrategyInfo) return;
      setErrorMsg(null);
      setLastAction("backtest");
      setRunningBacktest(true);

      const shouldUseAsync =
        canMutate &&
        (forceAsync ||
          effectiveScopeCount > 35 ||
          universeRef === "watchlist:all" ||
          declaredRuleScope?.mode === "full");
      try {
        if (shouldUseAsync) {
          const sub = await submitLocalJob({
            job_type: "portfolio_backtest",
            payload: buildPayload(),
          });
          if (!sub || typeof sub.job_id !== "string") {
            setRunningBacktest(false);
            if (!silentOnInvalid) {
              setErrorMsg("异步回测任务未返回有效任务号，请稍后重试。");
            }
            return;
          }
          toast({
            tone: "info",
            title: "已提交多标组合回测异步任务",
            description: `任务号 ${sub.job_id.slice(0, 12)}，正在后台拉取行情并撮合，可离开本页。`,
          });
          rememberPendingJob(sub.job_id, "portfolio_backtest");
          pollJobUntilDone(sub.job_id);
        } else {
          const res = await runEnginePortfolioBacktest(
            buildPayload({ max_symbols: Math.min(maxSymbols, 35) }),
          );
          if (!isValidPortfolioBacktest(res)) {
            setRunningBacktest(false);
            if (!silentOnInvalid) {
              setErrorMsg("组合回测接口未返回完整绩效结果，请核对股票池与区间参数后重试。");
            }
            return;
          }
          setBtResult(res);
          setEvoResult(null);
          setRunningBacktest(false);
          toast({
            tone: "success",
            title: `回测完成：净收益 ${res.metrics.total_return_pct >= 0 ? "+" : ""}${res.metrics.total_return_pct}%`,
          });
        }
      } catch (err) {
        setRunningBacktest(false);
        if (!silentOnInvalid) {
          setErrorMsg(err instanceof ApiError ? err.message : "组合回测执行失败，请检查行情与策略设置。");
        }
      }
    },
    [
      activeStrategyInfo,
      buildPayload,
      canMutate,
      declaredRuleScope?.mode,
      effectiveScopeCount,
      maxSymbols,
      pollJobUntilDone,
      toast,
      universeRef,
    ],
  );

  const handleRunEvolution = useCallback(async () => {
    if (!activeStrategyInfo) return;
    setErrorMsg(null);
    setLastAction("evolution");
    setRunningEvolution(true);

    const evoPayload = buildPayload({
      search_method: searchMethod,
      max_trials: maxTrials,
      holdout_top_k: 3,
    });

    try {
      if (canMutate) {
        const sub = await submitLocalJob({
          job_type: "strategy_evolution",
          payload: evoPayload,
        });
        if (!sub || typeof sub.job_id !== "string") {
          setRunningEvolution(false);
          setErrorMsg("异步进化任务未返回有效任务号，请稍后重试。");
          return;
        }
        toast({
          tone: "info",
          title: "已启动三段式防过拟合参数进化",
          description: `样本内寻优 → 滚动样本外验真 → 盲测保留区终审（预算 ${maxTrials} 组），可离开本页。`,
        });
        rememberPendingJob(sub.job_id, "strategy_evolution");
        pollJobUntilDone(sub.job_id);
      } else {
        const res = await runEngineStrategyEvolution({
          ...evoPayload,
          max_trials: Math.min(maxTrials, 10),
          max_symbols: Math.min(maxSymbols, 20),
        });
        if (!isValidEvolutionResult(res)) {
          setRunningEvolution(false);
          setErrorMsg("参数进化接口未返回完整体检结果，请稍后重试。");
          return;
        }
        setEvoResult(res);
        if (isValidPortfolioBacktest(res.champion_backtest)) {
          setBtResult(res.champion_backtest);
        }
        setRunningEvolution(false);
        toast({
          tone: res.verdict === "PASS" ? "success" : "info",
          title: `进化完成：${verdictMeta(res.verdict).label}`,
        });
      }
    } catch (err) {
      setRunningEvolution(false);
      setErrorMsg(err instanceof ApiError ? err.message : "参数进化执行失败。");
    }
  }, [activeStrategyInfo, buildPayload, canMutate, maxSymbols, maxTrials, pollJobUntilDone, searchMethod, toast]);

  // Eliminate blank "未运行" empty state: auto-run prefill actions or default portfolio backtest on mount
  useEffect(() => {
    if (!activeStrategyInfo) return;
    if (pendingAutoAction) {
      const action = pendingAutoAction;
      setPendingAutoAction(null);
      autoRanInitialRef.current = true;
      if (action === "evolution") {
        void handleRunEvolution();
      } else {
        void handleRunPortfolioBacktest(false, true);
      }
      return;
    }
    if (!autoRanInitialRef.current && !btResult && !runningBacktest && !runningEvolution && !errorMsg) {
      autoRanInitialRef.current = true;
      void handleRunPortfolioBacktest(false, true);
    }
  }, [
    activeStrategyInfo,
    pendingAutoAction,
    btResult,
    runningBacktest,
    runningEvolution,
    errorMsg,
    handleRunPortfolioBacktest,
    handleRunEvolution,
  ]);

  const handleCancelActiveJob = async () => {
    if (!activeJob) return;
    try {
      await cancelLocalJob(activeJob.job_id);
      stopPolling();
      setRunningBacktest(false);
      setRunningEvolution(false);
      setActiveJob((prev) => (prev ? { ...prev, status: "CANCELLED" } : null));
      clearPendingJob(activeJob.job_id);
      toast({ tone: "info", title: "已请求取消后台任务，不会写入残缺数据" });
    } catch (err) {
      toast({
        tone: "danger",
        title: "取消失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    }
  };

  const handleFreezeVersion = async () => {
    if (!btResult || !activeStrategyInfo) return;
    setFreezing(true);
    try {
      const created = await freezeEngineStrategyVersion({
        source_id: activeStrategyInfo.sourceId,
        template_id: activeStrategyInfo.templateId,
        kind: btResult.kind,
        name_zh: btResult.name_zh,
        source_code: activeStrategyInfo.sourceCode,
        universe_ref: btResult.universe_ref,
        benchmark_symbol: btResult.metrics.benchmark_symbol || benchmarkSymbol,
        params: evoResult?.champion?.params || btResult.params,
        evidence_run_id: evoResult?.trial_governance?.experiment_uid || null,
        note_zh: freezeNote.trim() || undefined,
      });
      setFreezeNote("");
      loadVersions();
      toast({
        tone: created.lifecycle_status === "VALIDATED" ? "success" : "info",
        title:
          created.lifecycle_status === "VALIDATED"
            ? `已验证版本 ${created.version_tag} 已固化`
            : `研究草稿 ${created.version_tag} 已保存`,
        description:
          created.lifecycle_status === "VALIDATED"
            ? `服务端证据已核验 · 代码指纹 ${created.code_hash.slice(0, 8)}`
            : "需要完成并保存完整的样本外、独立盲测及成本压力运行，才能获得正式提醒资格。",
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "固化版本失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setFreezing(false);
    }
  };

  const handleArchiveVersion = async (ver: EngineStrategyVersionItem) => {
    try {
      await updateEngineStrategyVersion(ver.id, { is_archived: true });
      loadVersions();
      toast({ tone: "info", title: `已归档版本 ${ver.name_zh} (${ver.version_tag})` });
    } catch (err) {
      toast({
        tone: "danger",
        title: "归档失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    }
  };

  const handleLoadVersionIntoForm = (ver: EngineStrategyVersionItem) => {
    setCustomInline({
      sourceMode: "inline",
      kind:
        ver.kind === "builtin_portfolio"
          ? "builtin_portfolio"
          : ver.kind === "dsl_cross_section"
            ? "dsl_cross_section"
            : "strategy_v2",
      nameZh: `${ver.name_zh} (${ver.version_tag})`,
      sourceCode: ver.source_code_snapshot,
      universeRef: ver.universe_ref,
      benchmarkSymbol: ver.benchmark_symbol,
      params: ver.params,
    });
    setStrategyChoice("inline:draft");
    setUniverseRef(ver.universe_ref);
    setBenchmarkSymbol(ver.benchmark_symbol);
    if (typeof ver.params?.top_n === "number") setTopN(ver.params.top_n);
    if (typeof ver.params?.rebalance === "string") setRebalance(ver.params.rebalance);
    if (typeof ver.params?.weight_scheme === "string") setWeightScheme(ver.params.weight_scheme);
    toast({ tone: "info", title: `已回载版本 ${ver.version_tag} 的不可变快照参数，可直接复测` });
  };

  const handleLoadOrthogonalTemplate = useCallback(
    (item: OrthogonalStrategyTemplateItem) => {
      const normalizedKind: PortfolioDraftPrefill["kind"] =
        item.kind === "builtin_portfolio"
          ? "builtin_portfolio"
          : item.kind === "strategy_v2"
            ? "strategy_v2"
            : "dsl_cross_section";
      const mergedParams: Record<string, unknown> = {
        ...(item.params || {}),
        ...(item.risk_overlay && Object.keys(item.risk_overlay).length > 0
          ? { risk_overlay: item.risk_overlay }
          : {}),
      };
      setCustomInline({
        sourceMode: "inline",
        kind: normalizedKind,
        nameZh: item.name_zh,
        sourceCode: item.source_code,
        universeRef: item.universe_ref,
        benchmarkSymbol: item.benchmark_symbol,
        params: mergedParams,
      });
      setStrategyChoice("inline:draft");
      setCustomSymbolsText("");
      setUniverseRef(item.universe_ref);
      setBenchmarkSymbol(item.benchmark_symbol);
      if (typeof item.params?.top_n === "number") setTopN(item.params.top_n);
      if (typeof item.params?.rebalance === "string") setRebalance(item.params.rebalance);
      if (typeof item.params?.weight_scheme === "string") setWeightScheme(item.params.weight_scheme);
      toast({
        tone: "info",
        title: `已载入「${item.name_zh}」`,
        description: "已同步载入标的池与同源风控配置，点击「运行组合回测」即可体验。",
      });
    },
    [toast],
  );
  const taskState = resolveBacktestTaskState({
    btResult,
    running: runningBacktest,
    errorMsg,
  });
  const resolvedRange = btResult ? { start: btResult.start_date, end: btResult.end_date } : null;
  // 第 4 步「模拟交易」只认「当前这条策略」在模拟盘的部署，不能拿历史其它版本冒充已完成
  const currentStrategyName = btResult?.name_zh ?? activeStrategyInfo?.nameZh ?? null;
  const currentCodeHash = btResult?.code_hash ?? null;
  const paperVersions = versions.filter(
    (v) =>
      ["PAPER", "LIVE"].includes(String(v.lifecycle_status).toUpperCase()) &&
      ((currentCodeHash !== null && v.code_hash === currentCodeHash) ||
        (currentStrategyName !== null && v.name_zh === currentStrategyName)),
  );

  const scrollToWorkbench = () => {
    const node = document.getElementById("qp-strategy-backtest-workbench");
    node?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const jobProgress = activeJob
    ? `${Math.min(100, Math.round(((activeJob.progress_done || 0) / Math.max(1, activeJob.progress_total || 1)) * 100))}%`
    : undefined;

  const steps: ValidationStep[] = [
    {
      key: "rules",
      label: "创建规则",
      status: activeStrategyInfo ? "done" : "pending",
      detail: activeStrategyInfo ? activeStrategyInfo.nameZh : "先在左侧选择策略模板或从「创建策略」带入",
      onSelect: () => (onSwitchTab ? onSwitchTab("copilot") : scrollToWorkbench()),
    },
    {
      key: "backtest",
      label: "历史回测",
      status: runningBacktest
        ? "running"
        : lastAction === "backtest" && errorMsg
          ? "failed"
          : btResult
            ? "done"
            : "pending",
      detail: runningBacktest
        ? `执行中${jobProgress ? ` ${jobProgress}` : ""} · 可离开页面`
        : btResult
          ? `${btResult.start_date} 至 ${btResult.end_date} · ${btResult.trading_days} 个交易日`
          : "配置参数后运行回测",
      onSelect: scrollToWorkbench,
    },
    {
      key: "oos",
      label: "样本外验证",
      status: runningEvolution
        ? "running"
        : lastAction === "evolution" && errorMsg
          ? "failed"
          : evoResult
            ? "done"
            : "pending",
      detail: runningEvolution
        ? "样本内寻优 → 滚动样本外 → 盲测终审"
        : evoResult
          ? `防过拟合终审：${verdictMeta(evoResult.verdict).label}`
          : "尚未运行，可点击左侧「防过拟合参数进化」",
      onSelect: () => {
        if (!evoResult && !runningEvolution) void handleRunEvolution();
        else scrollToWorkbench();
      },
    },
    {
      key: "paper",
      label: "模拟交易",
      status: paperVersions.length > 0 ? "done" : "pending",
      detail:
        paperVersions.length > 0
          ? `当前策略已有 ${paperVersions.length} 个版本投入模拟盘（虚拟盘，不碰真钱）`
          : currentStrategyName
            ? "当前策略尚未部署模拟盘，可先固化版本再去自动影子盘"
            : "验证通过后可固化为版本并投入自动影子盘（不碰真钱）",
      onSelect: () => router.push("/trading"),
    },
  ];

  return (
    <div className="min-w-0 space-y-3">
      <StrategyValidationFlow steps={steps} />

      <div
        id="qp-strategy-backtest-workbench"
        className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(296px,27%)_minmax(0,1fr)] xl:[&>*:first-child]:self-stretch"
      >
        <PortfolioBacktestConfigPanel
          templates={templates}
          sources={sources}
          groups={groups}
          strategyChoice={strategyChoice}
          setStrategyChoice={setStrategyChoice}
          inlineDraft={customInline}
          universeRef={universeRef}
          setUniverseRef={setUniverseRef}
          benchmarkSymbol={benchmarkSymbol}
          setBenchmarkSymbol={setBenchmarkSymbol}
          period={period}
          setPeriod={setPeriod}
          initialCapital={initialCapital}
          setInitialCapital={setInitialCapital}
          rebalance={rebalance}
          setRebalance={setRebalance}
          topN={topN}
          setTopN={setTopN}
          weightScheme={weightScheme}
          setWeightScheme={setWeightScheme}
          stopLossPct={stopLossPct}
          setStopLossPct={setStopLossPct}
          maxSymbols={maxSymbols}
          setMaxSymbols={setMaxSymbols}
          declaredRuleScope={declaredRuleScope}
          customSymbolsText={customSymbolsText}
          setCustomSymbolsText={setCustomSymbolsText}
          realisticCosts={realisticCosts}
          setRealisticCosts={setRealisticCosts}
          searchMethod={searchMethod}
          setSearchMethod={setSearchMethod}
          maxTrials={maxTrials}
          setMaxTrials={setMaxTrials}
          runningBacktest={runningBacktest}
          runningEvolution={runningEvolution}
          activeJob={activeJob}
          canMutate={canMutate}
          strategyNameZh={activeStrategyInfo?.nameZh ?? null}
          resolvedRange={resolvedRange}
          onRunBacktest={() => void handleRunPortfolioBacktest(false)}
          onRunEvolution={() => void handleRunEvolution()}
          onCancelJob={() => void handleCancelActiveJob()}
          onReset={handleResetConfig}
        />

        <div className="min-w-0 space-y-2.5">
          <section data-design-region="回测结果" aria-label="回测结果" className="min-w-0 py-0.5">
            <BacktestResultHeader
              state={taskState}
              result={btResult}
              errorMsg={errorMsg}
              job={activeJob}
              runningEvolution={runningEvolution}
            />
            {!btResult && taskState === "idle" ? (
              <div className="glass-card mt-2.5 flex flex-col items-center justify-center gap-2.5 px-6 py-10 text-center">
                <p className="text-lead font-semibold text-ink">多股组合回测参数已就绪</p>
                <p className="max-w-md text-micro text-muted">
                  系统将严格按历史收盘与次日开盘成交规则，基于真实复权日线测算组合净值曲线、最大回撤、夏普比率与交易成本影响。
                </p>
                <Button
                  variant="primary"
                  size="md"
                  loading={runningBacktest}
                  onClick={() => void handleRunPortfolioBacktest(false)}
                >
                  立即运行多股组合回测
                </Button>
              </div>
            ) : (
              <>
                <div className="mt-2.5">
                  <KeyMetricsStrip result={btResult} />
                </div>
                <div className="mt-2">
                  <SecondaryMetricsStrip result={btResult} realisticCosts={realisticCosts} />
                </div>
                {btResult?.metrics && (btResult.metrics.closed_trade_count ?? 0) < 10 ? (
                  <div className="mt-2">
                    <Notice tone="warn" title="样本充足性提示：统计置信度有限">
                      <span className="text-micro">
                        本次组合回测已平仓 <strong className="num">{btResult.metrics.closed_trade_count ?? 0}</strong> 笔（少于 10 笔），胜率与盈亏比统计置信度有限，不展示胜率结论。
                      </span>
                    </Notice>
                  </div>
                ) : null}
                {!btResult ? (
                  <p className="mt-1 text-[10px] leading-[15px] text-muted">
                    {taskState === "running"
                      ? "后台任务完成后自动填入指标与曲线；离开本页不会中断任务，回来仍能看到进度。"
                      : "本次回测未生成有效结果，请核对股票池与区间参数后重新运行。"}
                  </p>
                ) : null}
              </>
            )}
          </section>

          {btResult || runningBacktest ? (
            <>
              <EquityCurveCard result={btResult} evolution={evoResult} running={runningBacktest} />

              <div className="grid min-w-0 gap-2.5 xl:grid-cols-[minmax(0,42%)_minmax(0,1fr)]">
                <DrawdownCard result={btResult} running={runningBacktest} />
                <TradesAndValidationCard
                  result={btResult}
                  evolution={evoResult}
                  running={runningBacktest}
                  runningEvolution={runningEvolution}
                  onRunEvolution={() => void handleRunEvolution()}
                  onOpenAllTrades={() => {
                    setShowTrades(true);
                    document.getElementById("qp-strategy-backtest-details")?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                />
              </div>
            </>
          ) : null}
        </div>
      </div>

      <div id="qp-strategy-backtest-details" className="min-w-0 space-y-3">
        <OrthogonalStrategyMatrixPanel onLoadTemplate={handleLoadOrthogonalTemplate} />
      {/* 3. Three-Stage Evolution Leaderboard */}
      {evoResult ? (
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-body">
                <Award className="h-4 w-4 text-accent" aria-hidden />
                三段式防过拟合参数进化体检（{evoResult.trials_evaluated} 组候选）
              </span>
            }
            description={`样本内 ${evoResult.windows.in_sample.start} ~ ${evoResult.windows.in_sample.end} · 样本外 ${evoResult.windows.out_of_sample.start} ~ ${evoResult.windows.out_of_sample.end} · 盲测保留区 ${evoResult.windows.holdout_blind.start} ~ ${evoResult.windows.holdout_blind.end}`}
            aside={
              <Pill tone={verdictMeta(evoResult.verdict).tone}>
                {verdictMeta(evoResult.verdict).label}
              </Pill>
            }
          />

          <Notice
            tone={
              evoResult.verdict === "PASS"
                ? "success"
                : evoResult.verdict === "WARN"
                  ? "warn"
                  : "danger"
            }
            title="防过拟合终审结论"
          >
            {evoResult.verdict_summary_zh}
          </Notice>

          {evoResult.trial_governance ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/60 px-3 py-2 text-micro">
              <span className="text-muted">
                全量试验台账：当前数据集累计评估{" "}
                <strong className="num text-ink">
                  {evoResult.trial_governance.cumulative_trials_on_dataset}
                </strong>{" "}
                组参数 · 盲测保留区此前已解封{" "}
                <strong className="num text-ink">
                  {evoResult.trial_governance.prior_holdout_unseals}
                </strong>{" "}
                次
              </span>
              <Pill tone={evoResult.trial_governance.holdout_polluted ? "caution" : "positive"}>
                {evoResult.trial_governance.holdout_polluted
                  ? "保留集重复解封保护生效 (上限 WARN)"
                  : "保留集独立度正常"}
              </Pill>
            </div>
          ) : null}

          {evoResult.cost_stress_2x ? (
            <div className="mt-2 rounded-lg border border-border/70 bg-surface/60 px-3 py-2 text-micro text-inkSoft">
              {evoResult.cost_stress_2x.summary_plain_zh}
            </div>
          ) : null}

          <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-accent/30 bg-accent/5 p-3">
              <div className="flex items-center justify-between text-micro text-muted">
                <span className="font-medium text-ink">🏆 推荐稳健冠军参数</span>
                <span className="num">稳健分 {evoResult.champion.robustness_score.toFixed(2)}</span>
              </div>
              <div className="mt-1 text-micro text-accent">
                {formatParamsCompact(evoResult.champion.params)}
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 text-micro">
                <div>
                  <div className="text-muted">样本内</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.champion.is_metrics.total_return_pct >= 0 ? "+" : ""}
                    {evoResult.champion.is_metrics.total_return_pct}% / SR{" "}
                    {evoResult.champion.is_metrics.sharpe_ratio.toFixed(2)}
                  </div>
                </div>
                <div>
                  <div className="text-muted">滚动样本外</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.champion.oos_metrics.total_return_pct >= 0 ? "+" : ""}
                    {evoResult.champion.oos_metrics.total_return_pct}% / SR{" "}
                    {evoResult.champion.oos_metrics.sharpe_ratio.toFixed(2)}
                  </div>
                </div>
                <div>
                  <div className="text-muted">盲测保留区</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.champion.holdout_metrics.total_return_pct >= 0 ? "+" : ""}
                    {evoResult.champion.holdout_metrics.total_return_pct}% / SR{" "}
                    {evoResult.champion.holdout_metrics.sharpe_ratio.toFixed(2)}
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="flex items-center justify-between text-micro text-muted">
                <span className="font-medium text-ink">📌 进化前原始默认参数（对照基准）</span>
                <span className="num">稳健分 {evoResult.baseline.robustness_score.toFixed(2)}</span>
              </div>
              <div className="mt-1 text-micro text-muted">
                {formatParamsCompact(evoResult.baseline.params)}
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 text-micro">
                <div>
                  <div className="text-muted">样本内</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.baseline.is_metrics.total_return_pct >= 0 ? "+" : ""}
                    {evoResult.baseline.is_metrics.total_return_pct}% / SR{" "}
                    {evoResult.baseline.is_metrics.sharpe_ratio.toFixed(2)}
                  </div>
                </div>
                <div>
                  <div className="text-muted">滚动样本外</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.baseline.oos_metrics.total_return_pct >= 0 ? "+" : ""}
                    {evoResult.baseline.oos_metrics.total_return_pct}% / SR{" "}
                    {evoResult.baseline.oos_metrics.sharpe_ratio.toFixed(2)}
                  </div>
                </div>
                <div>
                  <div className="text-muted">盲测保留区</div>
                  <div className="num font-semibold text-ink">
                    {evoResult.baseline.holdout_metrics
                      ? `${evoResult.baseline.holdout_metrics.total_return_pct >= 0 ? "+" : ""}${evoResult.baseline.holdout_metrics.total_return_pct}% / SR ${evoResult.baseline.holdout_metrics.sharpe_ratio.toFixed(2)}`
                      : "—"}
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="mt-3">
            <TableWrap>
              <thead>
                <tr>
                  <Th>排名</Th>
                  <Th>参数组合</Th>
                  <Th className="text-right">稳健分</Th>
                  <Th className="text-right">样本内收益 / 夏普</Th>
                  <Th className="text-right">样本外收益 / 夏普 / 回撤</Th>
                  <Th className="text-right">盲测保留区（仅 Top-3 终审）</Th>
                  <Th>终审评级</Th>
                </tr>
              </thead>
              <tbody>
                {evoResult.leaderboard.map((row) => (
                  <tr key={row.rank} className={row.rank === 1 ? "bg-accent/5" : undefined}>
                    <Td className="num font-semibold">
                      #{row.rank}
                      {row.is_baseline ? (
                        <Badge tone="neutral" className="ml-1.5">
                          原默认
                        </Badge>
                      ) : null}
                    </Td>
                    <Td className="text-micro">{formatParamsCompact(row.params)}</Td>
                    <Td className="num text-right font-medium">{row.robustness_score.toFixed(2)}</Td>
                    <Td className="num text-right">
                      {row.is_return_pct >= 0 ? "+" : ""}
                      {row.is_return_pct}% / {row.is_sharpe.toFixed(2)}
                    </Td>
                    <Td className="num text-right">
                      {row.oos_return_pct >= 0 ? "+" : ""}
                      {row.oos_return_pct}% / {row.oos_sharpe.toFixed(2)} / -{row.oos_max_drawdown_pct}%
                    </Td>
                    <Td className="num text-right">
                      {row.holdout_return_pct != null ? (
                        `${row.holdout_return_pct >= 0 ? "+" : ""}${row.holdout_return_pct}% / ${(row.holdout_sharpe ?? 0).toFixed(2)}`
                      ) : (
                        <span className="text-micro text-muted">未触碰盲测区</span>
                      )}
                    </Td>
                    <Td>
                      {row.verdict ? (
                        <Pill tone={verdictMeta(row.verdict).tone}>{row.verdict}</Pill>
                      ) : (
                        <span className="text-micro text-muted">—</span>
                      )}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          </div>
        </Card>
      ) : null}

      {/* 回测明细、透明披露与全量成交（保持既有能力，放在首屏之下） */}
      {btResult ? (
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-body">
                <TrendingUp className="h-4 w-4 text-accent" aria-hidden />
                回测明细、透明披露与全量成交
              </span>
            }
            description={`${btResult.name_zh} · ${btResult.universe_label_zh || btResult.universe_ref} · ${btResult.start_date} ~ ${btResult.end_date}（${btResult.trading_days} 个交易日）· 历史回测，非实盘业绩`}
            aside={
              <div className="flex items-center gap-1.5">
                <Badge tone="neutral">{btResult.rebalance}</Badge>
                <Badge tone="accent">Top {btResult.top_n}</Badge>
                <Badge tone="neutral">指纹 {btResult.code_hash.slice(0, 8)}</Badge>
              </div>
            }
          />

          <Notice tone="info" title="回测诊断摘要">
            {btResult.plain_summary_zh}
          </Notice>

          <div className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-accent/25 bg-accent/5 p-3">
            <ShieldCheck className="h-4 w-4 shrink-0 text-accent" aria-hidden />
            <div className="min-w-[200px] flex-1">
              <div className="text-micro font-medium text-ink">
                固化为不可变策略版本（锁定当前源码、参数与历史体检单，供后续纯信号追踪或模拟盘使用）
              </div>
            </div>
            <input
              type="text"
              value={freezeNote}
              onChange={(e) => setFreezeNote(e.target.value)}
              placeholder="可选备注（如：半导体周频低波版）"
              className="w-56 rounded-lg border border-border bg-surface/90 px-2.5 py-1.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
            <Button
              variant="primary"
              size="sm"
              loading={freezing}
              icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void handleFreezeVersion()}
            >
              固化为策略版本（可投入自动影子盘）
            </Button>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div>
              <div className="mb-2 text-micro font-semibold text-ink">月度收益分布</div>
              {btResult.monthly_returns.length > 0 ? (
                <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-6">
                  {btResult.monthly_returns.slice(-24).map((m) => (
                    <div
                      key={m.ym}
                      className={clsx(
                        "rounded-lg border px-2 py-1.5 text-center",
                        m.return_pct >= 3
                          ? "border-up/30 bg-upSoft/70 text-up"
                          : m.return_pct > 0
                            ? "border-up/20 bg-upSoft/40 text-up"
                            : m.return_pct <= -3
                              ? "border-down/30 bg-downSoft/70 text-down"
                              : "border-down/20 bg-downSoft/40 text-down",
                      )}
                    >
                      <div className="text-nano text-muted">{m.ym}</div>
                      <div className="num text-micro font-semibold">
                        {m.return_pct >= 0 ? "+" : ""}
                        {m.return_pct}%
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-micro text-muted">暂无月度收益数据</div>
              )}
            </div>

            <div>
              <div className="mb-2 text-micro font-semibold text-ink">个股盈亏贡献榜（已实现 + 期末浮盈）</div>
              {btResult.symbol_contributions.length > 0 ? (
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>标的</Th>
                      <Th className="text-right">成交笔数</Th>
                      <Th className="text-right">总盈亏</Th>
                      <Th className="text-right">收益贡献</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {btResult.symbol_contributions.slice(0, 10).map((s) => (
                      <tr key={s.symbol}>
                        <Td className="font-medium">{s.symbol}</Td>
                        <Td className="num text-right">{s.trades}</Td>
                        <Td
                          className={clsx(
                            "num text-right font-medium",
                            s.total_pnl >= 0 ? "text-up" : "text-down",
                          )}
                        >
                          {s.total_pnl >= 0 ? "+" : ""}
                          {fmtNumber(s.total_pnl, 2)}
                        </Td>
                        <Td className="num text-right">
                          {s.return_contrib_pct >= 0 ? "+" : ""}
                          {s.return_contrib_pct}%
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              ) : (
                <div className="text-micro text-muted">本区间暂无个股盈亏贡献记录</div>
              )}
            </div>
          </div>

          <div className="mt-4 rounded-xl border border-border/60 bg-surface/50 p-3 text-micro text-muted">
            <div className="mb-1.5 font-medium text-ink">
              透明披露与真实市场撮合诊断（费用合计 {fmtNumber(btResult.metrics.total_fees, 2)} · 滑点{" "}
              {fmtNumber(btResult.metrics.total_slippage, 2)} · 停牌跳过{" "}
              {btResult.execution_diagnostics.suspended_skips ?? 0} · 涨跌停锁定{" "}
              {btResult.execution_diagnostics.limit_locked_skips ?? 0} · T+1 限制{" "}
              {btResult.execution_diagnostics.t_plus_one_skips ?? 0} · 止损离场{" "}
              {btResult.execution_diagnostics.stop_loss_exits ?? 0}）
            </div>
            <ul className="list-disc space-y-1 pl-4">
              {btResult.disclosures_zh.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
            </ul>
          </div>

          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="ghost" size="sm" onClick={() => setShowRebalances((v) => !v)}>
              {showRebalances ? "收起历次调仓快照" : `展开历次调仓快照 (${btResult.rebalance_history.length})`}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setShowTrades((v) => !v)}>
              {showTrades ? "收起成交明细" : `展开成交明细 (${btResult.trades.length})`}
            </Button>
          </div>

          <Collapsible open={showRebalances}>
            <div className="mt-2">
              <TableWrap>
                <thead>
                  <tr>
                    <Th>调仓日</Th>
                    <Th>买入</Th>
                    <Th>卖出</Th>
                    <Th className="text-right">持股数</Th>
                    <Th className="text-right">单期换手</Th>
                    <Th className="text-right">现金占比</Th>
                  </tr>
                </thead>
                <tbody>
                  {btResult.rebalance_history.slice(-25).reverse().map((r, i) => (
                    <tr key={`${r.date}-${i}`}>
                      <Td className="num">{r.date}</Td>
                      <Td className="text-micro text-up">{r.buys.join(", ") || "—"}</Td>
                      <Td className="text-micro text-down">{r.sells.join(", ") || "—"}</Td>
                      <Td className="num text-right">{r.holdings_count}</Td>
                      <Td className="num text-right">{r.turnover_pct}%</Td>
                      <Td className="num text-right">{r.cash_weight_pct}%</Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </div>
          </Collapsible>

          <Collapsible open={showTrades}>
            <div className="mt-2">
              <TableWrap>
                <thead>
                  <tr>
                    <Th>日期</Th>
                    <Th>标的</Th>
                    <Th>方向</Th>
                    <Th className="text-right">数量</Th>
                    <Th className="text-right">成交均价</Th>
                    <Th className="text-right">成交金额</Th>
                    <Th className="text-right">费用</Th>
                    <Th className="text-right">已实现盈亏</Th>
                    <Th>原因</Th>
                  </tr>
                </thead>
                <tbody>
                  {btResult.trades.slice(-80).reverse().map((t, i) => (
                    <tr key={`${t.date}-${t.symbol}-${i}`}>
                      <Td className="num">{t.date}</Td>
                      <Td className="font-medium">{t.symbol}</Td>
                      <Td>
                        <Pill tone={t.side === "BUY" ? "positive" : "negative"}>
                          {t.side === "BUY" ? "买入" : "卖出"}
                        </Pill>
                      </Td>
                      <Td className="num text-right">{fmtNumber(t.qty, 2)}</Td>
                      <Td className="num text-right">{fmtNumber(t.price, 3)}</Td>
                      <Td className="num text-right">
                        {fmtNumber(t.notional ?? t.qty * t.price, 2)}
                      </Td>
                      <Td className="num text-right">{fmtNumber(t.fee, 2)}</Td>
                      <Td
                        className={clsx(
                          "num text-right",
                          t.realized_pnl == null
                            ? "text-muted"
                            : t.realized_pnl >= 0
                              ? "text-up"
                              : "text-down",
                        )}
                      >
                        {t.realized_pnl == null
                          ? "—"
                          : `${t.realized_pnl >= 0 ? "+" : ""}${fmtNumber(t.realized_pnl, 2)}`}
                      </Td>
                      <Td className="text-micro text-muted">{t.reason}</Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </div>
          </Collapsible>
        </Card>
      ) : null}
      {/* 5. Immutable Frozen Strategy Versions Registry */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              已固化策略版本库（不可变快照 · {versions.length} 个版本）
            </span>
          }
          description="封存源码、参数与可追溯的运行记录。只有服务端核验完 IS/OOS/独立盲测后，版本才可进入正式信号；其余仅作研究草稿。"
          aside={
            <div className="flex items-center gap-1.5">
              {versions.length > 6 ? (
                <Button variant="ghost" size="sm" onClick={() => setShowAllVersions((v) => !v)}>
                  {showAllVersions ? "收起其余版本" : `展开全部 ${versions.length} 个版本`}
                </Button>
              ) : null}
              <Button
                variant="ghost"
                size="sm"
                loading={versionsLoading}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={loadVersions}
              >
                刷新
              </Button>
            </div>
          }
        />

        {versions.length === 0 ? (
          <EmptyBlock
            title="还没有已固化的策略版本"
            description="在上方完成一次组合回测或防过拟合参数进化后，点击「固化为策略版本」即可封存首版快照。"
          />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <Th>版本</Th>
                <Th>标的池与参数</Th>
                <Th className="text-right">全区间 / 样本外 / 盲测</Th>
                <Th>终审评级</Th>
                <Th>状态</Th>
                <Th className="text-right">操作</Th>
              </tr>
            </thead>
            <tbody>
              {(showAllVersions ? versions : versions.slice(0, 6)).map((ver) => (
                <tr key={ver.id}>
                  <Td>
                    <div className="font-medium text-ink">
                      {ver.name_zh}{" "}
                      <Badge tone="accent" className="ml-1">
                        {ver.version_tag}
                      </Badge>
                    </div>
                    <div className="text-micro text-muted">
                      指纹 {ver.code_hash.slice(0, 8)}
                      {ver.note_zh ? ` · ${ver.note_zh}` : ""}
                    </div>
                    <div className="mt-0.5 text-nano text-muted">
                      {ver.evidence_run_id
                        ? `服务端证据 ${ver.evidence_run_id}`
                        : "无可验证的服务端运行记录"}
                    </div>
                  </Td>
                  <Td className="text-micro">
                    <div>{ver.universe_ref}</div>
                    <div className="text-muted">{formatParamsCompact(ver.params)}</div>
                  </Td>
                  <Td className="num text-right text-micro">
                    <div>
                      全区{" "}
                      {ver.metrics_full
                        ? `${ver.metrics_full.total_return_pct >= 0 ? "+" : ""}${ver.metrics_full.total_return_pct}%`
                        : "—"}
                    </div>
                    <div className="text-muted">
                      OOS{" "}
                      {ver.metrics_oos
                        ? `${ver.metrics_oos.total_return_pct >= 0 ? "+" : ""}${ver.metrics_oos.total_return_pct}%`
                        : "—"}{" "}
                      · 盲测{" "}
                      {ver.metrics_holdout
                        ? `${ver.metrics_holdout.total_return_pct >= 0 ? "+" : ""}${ver.metrics_holdout.total_return_pct}%`
                        : "—"}
                    </div>
                  </Td>
                  <Td>
                    <Pill tone={verdictMeta(ver.verdict).tone}>{ver.verdict}</Pill>
                    {ver.verdict_summary_zh ? (
                      <div className="mt-1 max-w-56 text-nano text-muted">
                        {ver.verdict_summary_zh}
                      </div>
                    ) : null}
                  </Td>
                  <Td>
                    <Pill tone={lifecycleLabel(ver.lifecycle_status).tone}>
                      {lifecycleLabel(ver.lifecycle_status).label}
                    </Pill>
                  </Td>
                  <Td className="text-right">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={async () => {
                          try {
                            const dep = await createEngineDeployment({
                              version_id: ver.id,
                              mode: "VIRTUAL_PAPER",
                              initial_capital: initialCapital,
                            });
                            loadVersions();
                            toast({
                              tone: "success",
                              title: `已启动虚拟账户：${dep.name_zh}`,
                              description: "可前往「信号中心 → 正式信号 & 虚拟盘」推进水位并查看持仓账本",
                            });
                          } catch (err) {
                            toast({
                              tone: "danger",
                              title: "启动虚拟账户失败",
                              description: err instanceof ApiError ? err.message : "请稍后重试",
                            });
                          }
                        }}
                      >
                        部署虚拟盘
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => handleLoadVersionIntoForm(ver)}
                      >
                        回载复测
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        icon={<Archive className="h-3.5 w-3.5" aria-hidden />}
                        onClick={() => void handleArchiveVersion(ver)}
                      >
                        归档
                      </Button>
                    </div>
                  </Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>
      </div>
    </div>
  );
}
