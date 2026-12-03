"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import clsx from "clsx";
import {
  Archive,
  Award,
  CheckCircle2,
  Cpu,
  Layers,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  StopCircle,
  TrendingUp,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ApiError,
  cancelLocalJob,
  createEngineDeployment,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchEngineUniverses,
  fetchEngineVersions,
  fetchLocalJob,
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
  ErrorBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtNumber,
} from "@/components/ui";
import { Collapsible, MotionBar, useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";

const OrthogonalStrategyMatrixPanel = dynamic(
  () =>
    import("@/features/strategy/OrthogonalStrategyMatrixPanel").then(
      (m) => m.OrthogonalStrategyMatrixPanel,
    ),
  { ssr: false },
);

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

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

export function PortfolioBacktestEvolutionPanel({
  prefill,
  onPrefillConsumed,
}: {
  prefill?: PortfolioDraftPrefill | null;
  onPrefillConsumed?: () => void;
}) {
  const { toast } = useToast();
  const { isDark } = usePreferences();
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

  // Results
  const [btResult, setBtResult] = useState<EnginePortfolioBacktestResponse | null>(null);
  const [evoResult, setEvoResult] = useState<EngineEvolutionRunResponse | null>(null);

  // Freeze version dialog/bar
  const [freezeNote, setFreezeNote] = useState<string>("");
  const [freezing, setFreezing] = useState(false);

  // Detail sub-toggles
  const [showTrades, setShowTrades] = useState(false);
  const [showRebalances, setShowRebalances] = useState(false);

  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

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

  // Apply prefill sent from UnifiedStrategyStudioPanel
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

  const pollJobUntilDone = useCallback(
    (jobId: string, onSucceeded: (rec: LocalJobRecord) => void) => {
      stopPolling();
      const pollOnce = async () => {
        try {
          const rec = await fetchLocalJob(jobId);
          setActiveJob(rec);
          if (rec.status === "SUCCEEDED") {
            stopPolling();
            setRunningBacktest(false);
            setRunningEvolution(false);
            onSucceeded(rec);
          } else if (rec.status === "FAILED" || rec.status === "CANCELLED") {
            stopPolling();
            setRunningBacktest(false);
            setRunningEvolution(false);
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

  const handleRunPortfolioBacktest = async (forceAsync = false) => {
    if (!activeStrategyInfo) return;
    setErrorMsg(null);
    setRunningBacktest(true);

    const shouldUseAsync = canMutate && (forceAsync || maxSymbols > 35 || universeRef === "watchlist:all");
    try {
      if (shouldUseAsync) {
        const sub = await submitLocalJob({
          job_type: "portfolio_backtest",
          payload: buildPayload(),
        });
        toast({
          tone: "info",
          title: "已提交多标组合回测异步任务",
          description: `任务号 ${sub.job_id.slice(0, 12)}，正在后台拉取行情并撮合...`,
        });
        pollJobUntilDone(sub.job_id, (rec) => {
          if (rec.result) {
            setBtResult(rec.result as unknown as EnginePortfolioBacktestResponse);
            setEvoResult(null);
            toast({ tone: "success", title: "多标组合回测已完成" });
          }
        });
      } else {
        const res = await runEnginePortfolioBacktest(buildPayload({ max_symbols: Math.min(maxSymbols, 35) }));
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
      setErrorMsg(err instanceof ApiError ? err.message : "组合回测执行失败，请检查行情与策略设置。");
    }
  };

  const handleRunEvolution = async () => {
    if (!activeStrategyInfo) return;
    setErrorMsg(null);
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
        toast({
          tone: "info",
          title: "已启动三段式防过拟合参数进化",
          description: `样本内寻优 → 滚动样本外验真 → 盲测保留区终审（预算 ${maxTrials} 组）`,
        });
        pollJobUntilDone(sub.job_id, (rec) => {
          if (rec.result) {
            const parsed = rec.result as unknown as EngineEvolutionRunResponse;
            setEvoResult(parsed);
            if (parsed.champion_backtest) {
              setBtResult(parsed.champion_backtest);
            }
            toast({
              tone: parsed.verdict === "PASS" ? "success" : "info",
              title: `进化完成：${verdictMeta(parsed.verdict).label}`,
            });
          }
        });
      } else {
        const res = await runEngineStrategyEvolution({
          ...evoPayload,
          max_trials: Math.min(maxTrials, 10),
          max_symbols: Math.min(maxSymbols, 20),
        });
        setEvoResult(res);
        if (res.champion_backtest) setBtResult(res.champion_backtest);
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
  };

  const handleCancelActiveJob = async () => {
    if (!activeJob) return;
    try {
      await cancelLocalJob(activeJob.job_id);
      stopPolling();
      setRunningBacktest(false);
      setRunningEvolution(false);
      setActiveJob((prev) => (prev ? { ...prev, status: "CANCELLED" } : null));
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
      const inferredVerdict =
        evoResult?.verdict ||
        (btResult.metrics.total_return_pct > 0 && btResult.metrics.sharpe_ratio >= 0.45
          ? "PASS"
          : btResult.metrics.total_return_pct > -10
            ? "WARN"
            : "REJECT");

      const created = await freezeEngineStrategyVersion({
        source_id: activeStrategyInfo.sourceId,
        template_id: activeStrategyInfo.templateId,
        kind: btResult.kind,
        name_zh: btResult.name_zh,
        source_code: activeStrategyInfo.sourceCode,
        universe_ref: btResult.universe_ref,
        benchmark_symbol: btResult.metrics.benchmark_symbol || benchmarkSymbol,
        params: evoResult?.champion?.params || btResult.params,
        metrics_is: evoResult?.champion?.is_metrics || null,
        metrics_oos: evoResult?.champion?.oos_metrics || null,
        metrics_holdout: evoResult?.champion?.holdout_metrics || null,
        metrics_full: btResult.metrics,
        verdict: inferredVerdict,
        verdict_summary_zh: evoResult?.verdict_summary_zh || btResult.plain_summary_zh,
        note_zh: freezeNote.trim() || undefined,
      });
      setFreezeNote("");
      loadVersions();
      toast({
        tone: "success",
        title: `已固化不可变版本 ${created.version_tag}`,
        description: `代码指纹 ${created.code_hash.slice(0, 8)} · 后续改写原策略源码不会影响此版本快照`,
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

  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";
  const isBusy = runningBacktest || runningEvolution;

  return (
    <div className="space-y-4">
      <OrthogonalStrategyMatrixPanel onLoadTemplate={handleLoadOrthogonalTemplate} />

      {/* 1. Configuration Card */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Layers className="h-4 w-4 text-accent" aria-hidden />
              统一多标的组合回测 & 防过拟合参数进化
            </span>
          }
          description="直接在自选主题分组或公共股票池上跑真实调仓回测（含 A 股 T+1/涨跌停/印花税、港股整手、美股滑点），并经「样本内 → 样本外 → 盲测保留区」三段检验后固化不可变版本。"
        />

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
          {/* Strategy Selector */}
          <label className="block space-y-1">
            <span className="text-micro font-medium text-muted">选择策略（模板 / 自定义 / 版本快照）</span>
            <select
              value={strategyChoice}
              onChange={(e) => {
                const val = e.target.value;
                setStrategyChoice(val);
                if (val.startsWith("tpl:")) {
                  const found = templates.find((t) => t.id === val.slice(4));
                  if (found?.default_universe) setUniverseRef(found.default_universe);
                  if (found?.benchmark_symbol) setBenchmarkSymbol(found.benchmark_symbol);
                } else if (val.startsWith("src:")) {
                  const found = sources.find((s) => s.id === Number(val.slice(4)));
                  if (found?.universe_ref) setUniverseRef(found.universe_ref);
                  if (found?.benchmark_symbol) setBenchmarkSymbol(found.benchmark_symbol);
                }
              }}
              className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
            >
              {customInline ? (
                <option value="inline:draft">📌 当前带入：{customInline.nameZh}</option>
              ) : null}
              <optgroup label="精选跨市场轮动模板">
                {templates
                  .filter((t) => t.kind === "dsl_cross_section")
                  .map((t) => (
                    <option key={t.id} value={`tpl:${t.id}`}>
                      [轮动] {t.name_zh}
                    </option>
                  ))}
              </optgroup>
              <optgroup label="精选经典择时模板">
                {templates
                  .filter((t) => t.kind !== "dsl_cross_section")
                  .map((t) => (
                    <option key={t.id} value={`tpl:${t.id}`}>
                      [择时] {t.name_zh}
                    </option>
                  ))}
              </optgroup>
              {sources.length > 0 ? (
                <optgroup label="我保存的自定义策略">
                  {sources.map((s) => (
                    <option key={s.id} value={`src:${s.id}`}>
                      [自建] {s.name_zh}
                    </option>
                  ))}
                </optgroup>
              ) : null}
            </select>
          </label>

          {/* Universe Selector */}
          <label className="block space-y-1">
            <span className="text-micro font-medium text-muted">
              标的池（{groups.length > 0 ? `${groups.length} 个主题分组 / ` : ""}市场池）
            </span>
            <select
              value={universeRef}
              onChange={(e) => setUniverseRef(e.target.value)}
              className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
            >
              {groups.length > 0 ? (
                <optgroup label={`自选主题分组（当前 ${groups.length} 组）`}>
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.label_zh} ({g.count} 只)
                    </option>
                  ))}
                </optgroup>
              ) : null}
              <optgroup label="跨市场公共核心池">
                <option value="pool:US">美股核心池</option>
                <option value="pool:US_BROAD">美股跨行业均衡池</option>
                <option value="pool:US_ETF">美股股债金 ETF 池</option>
                <option value="pool:CN">A 股核心池</option>
                <option value="pool:HK">港股核心池</option>
                <option value="pool:CRYPTO">加密现货核心池</option>
                <option value="watchlist:all">全部 721 只自选（自动走后台异步）</option>
              </optgroup>
            </select>
          </label>

          {/* Period & Benchmark */}
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">历史区间</span>
              <select
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              >
                <option value="1y">近 1 年</option>
                <option value="2y">近 2 年（推荐）</option>
                <option value="3y">近 3 年</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">对照基准</span>
              <input
                type="text"
                value={benchmarkSymbol}
                onChange={(e) => setBenchmarkSymbol(e.target.value)}
                placeholder="QQQ / SPY"
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              />
            </label>
          </div>

          {/* Rebalance & Top-N */}
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">调仓周期</span>
              <select
                value={rebalance}
                onChange={(e) => setRebalance(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              >
                <option value="weekly">每周调仓</option>
                <option value="monthly">每月调仓</option>
                <option value="daily">每日调仓</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">持股上限 (Top-N)</span>
              <input
                type="number"
                min={1}
                max={30}
                value={topN}
                onChange={(e) => setTopN(Math.max(1, Math.min(30, Number(e.target.value) || 6)))}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              />
            </label>
          </div>

          {/* Weighting & Stop Loss */}
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">仓位配权方式</span>
              <select
                value={weightScheme}
                onChange={(e) => setWeightScheme(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              >
                <option value="inverse_vol">低波动加权</option>
                <option value="equal">等权平均</option>
                <option value="score_weighted">按打分加权</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">单票止损 (%)</span>
              <input
                type="number"
                min={0}
                max={40}
                step={1}
                value={stopLossPct}
                onChange={(e) => setStopLossPct(Math.max(0, Math.min(40, Number(e.target.value) || 0)))}
                placeholder="0 = 关闭"
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              />
            </label>
          </div>

          {/* Capital & Max symbols */}
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">初始资金</span>
              <input
                type="number"
                min={10000}
                step={10000}
                value={initialCapital}
                onChange={(e) => setInitialCapital(Math.max(10000, Number(e.target.value) || 100000))}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">标的数上限</span>
              <input
                type="number"
                min={2}
                max={120}
                value={maxSymbols}
                onChange={(e) => setMaxSymbols(Math.max(2, Math.min(120, Number(e.target.value) || 25)))}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              />
            </label>
          </div>

          {/* Evolution settings */}
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">进化搜索算法</span>
              <select
                value={searchMethod}
                onChange={(e) => setSearchMethod(e.target.value as "adaptive_refine" | "grid" | "random")}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              >
                <option value="adaptive_refine">智能高原加密</option>
                <option value="grid">网格遍历</option>
                <option value="random">随机探索</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-micro font-medium text-muted">参数尝试组数</span>
              <select
                value={maxTrials}
                onChange={(e) => setMaxTrials(Number(e.target.value) || 12)}
                className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
              >
                <option value={8}>8 组（快速）</option>
                <option value={12}>12 组（标准）</option>
                <option value={20}>20 组（深度）</option>
                <option value={32}>32 组（全面）</option>
              </select>
            </label>
          </div>

          {/* Optional Custom Symbols */}
          <label className="block space-y-1">
            <span className="text-micro font-medium text-muted">自定义股票（留空则用上方分组）</span>
            <input
              type="text"
              value={customSymbolsText}
              onChange={(e) => setCustomSymbolsText(e.target.value)}
              placeholder="例如 NVDA, AAPL, MSFT, AVGO"
              className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-border/60 pt-3">
          <label className="inline-flex items-center gap-2 text-micro text-muted">
            <input
              type="checkbox"
              checked={realisticCosts}
              onChange={(e) => setRealisticCosts(e.target.checked)}
              className="rounded border-border text-accent focus:ring-accent"
            />
            启用真实四市场交易成本与微结构约束（A 股 T+1 / 涨跌停 / 印花税、港股整手、美股滑点与冲击成本）
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              size="sm"
              loading={runningBacktest}
              disabled={isBusy || !activeStrategyInfo}
              icon={<Play className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void handleRunPortfolioBacktest(false)}
            >
              运行多标组合回测
            </Button>
            <Button
              variant="secondary"
              size="sm"
              loading={runningEvolution}
              disabled={isBusy || !activeStrategyInfo}
              icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void handleRunEvolution()}
            >
              防过拟合参数进化（三段盲测）
            </Button>
          </div>
        </div>
      </Card>

      {/* 2. Live Async Progress Banner */}
      {activeJob && (activeJob.status === "QUEUED" || activeJob.status === "RUNNING") ? (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Cpu className="h-4 w-4 animate-pulse text-accent" aria-hidden />
              <span className="text-body font-medium text-ink">
                {activeJob.job_type === "strategy_evolution"
                  ? "正在后台执行三段式防过拟合参数进化"
                  : "正在后台执行多标组合回测"}
              </span>
              <Pill tone="accent">{stageLabelZh(activeJob.stage)}</Pill>
            </div>
            <div className="flex items-center gap-2">
              <span className="num text-micro text-muted">
                进度 {activeJob.progress_done} / {Math.max(1, activeJob.progress_total)}
              </span>
              <Button
                variant="ghost"
                size="sm"
                icon={<StopCircle className="h-3.5 w-3.5 text-negative" aria-hidden />}
                onClick={() => void handleCancelActiveJob()}
              >
                取消任务
              </Button>
            </div>
          </div>
          <div className="mt-2.5">
            <MotionBar
              percent={
                (Math.max(0, activeJob.progress_done) / Math.max(1, activeJob.progress_total)) * 100
              }
            />
          </div>
        </Card>
      ) : null}

      {errorMsg ? <ErrorBlock message={errorMsg} /> : null}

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

      {/* 4. Portfolio Backtest Full Report */}
      {btResult ? (
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-body">
                <TrendingUp className="h-4 w-4 text-accent" aria-hidden />
                {btResult.name_zh} · 多标的组合回测体检
              </span>
            }
            description={`${btResult.universe_label_zh || btResult.universe_ref} · 覆盖 ${btResult.symbols_evaluated} 只标的（${btResult.markets.join("/") || "多市场"}）· ${btResult.start_date} ~ ${btResult.end_date}（${btResult.trading_days} 个交易日）`}
            aside={
              <div className="flex items-center gap-1.5">
                <Badge tone="neutral">{btResult.rebalance}</Badge>
                <Badge tone="accent">Top {btResult.top_n}</Badge>
                <Badge tone="neutral">指纹 {btResult.code_hash.slice(0, 8)}</Badge>
              </div>
            }
          />

          {/* Plain-Chinese Executive Summary */}
          <Notice tone="info" title="一句话大白话体检结论">
            {btResult.plain_summary_zh}
          </Notice>

          {btResult.cost_stress_2x ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/60 px-3 py-2 text-micro">
              <span className="text-inkSoft">{btResult.cost_stress_2x.summary_plain_zh}</span>
              <Pill tone={btResult.cost_stress_2x.survives_2x_cost ? "positive" : "caution"}>
                {btResult.cost_stress_2x.survives_2x_cost
                  ? `2x摩擦净收益 ${btResult.cost_stress_2x.net_return_2x_pct >= 0 ? "+" : ""}${btResult.cost_stress_2x.net_return_2x_pct}%`
                  : `2x摩擦转弱 (${btResult.cost_stress_2x.net_return_2x_pct}%)`}
              </Pill>
            </div>
          ) : null}

          {/* 6 KPI Tiles */}
          <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">扣费净收益</div>
              <div
                className={clsx(
                  "num mt-1 text-lg font-semibold",
                  btResult.metrics.total_return_pct >= 0 ? "text-positive" : "text-negative",
                )}
              >
                {btResult.metrics.total_return_pct >= 0 ? "+" : ""}
                {btResult.metrics.total_return_pct}%
              </div>
              <div className="num text-micro text-muted">
                毛收益 {btResult.metrics.gross_return_pct >= 0 ? "+" : ""}
                {btResult.metrics.gross_return_pct}% · 成本 -{btResult.metrics.cost_drag_pct}%
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">跑赢基准 ({btResult.metrics.benchmark_symbol})</div>
              <div
                className={clsx(
                  "num mt-1 text-lg font-semibold",
                  btResult.metrics.excess_return_pct >= 0 ? "text-positive" : "text-negative",
                )}
              >
                {btResult.metrics.excess_return_pct >= 0 ? "+" : ""}
                {btResult.metrics.excess_return_pct}%
              </div>
              <div className="num text-micro text-muted">
                基准 {btResult.metrics.benchmark_return_pct >= 0 ? "+" : ""}
                {btResult.metrics.benchmark_return_pct}%
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">最大回撤</div>
              <div className="num mt-1 text-lg font-semibold text-negative">
                -{btResult.metrics.max_drawdown_pct}%
              </div>
              <div className="num text-micro text-muted">
                最长水下 {btResult.metrics.max_drawdown_duration_days} 交易日
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">夏普 / 卡玛比率</div>
              <div className="num mt-1 text-lg font-semibold text-ink">
                {btResult.metrics.sharpe_ratio.toFixed(2)} / {btResult.metrics.calmar_ratio.toFixed(2)}
              </div>
              <div className="num text-micro text-muted">
                年化波动 {btResult.metrics.annual_volatility_pct}%
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">已平仓胜率 / 盈亏比</div>
              <div className="num mt-1 text-lg font-semibold text-ink">
                {btResult.metrics.win_rate_pct}% / {btResult.metrics.profit_factor.toFixed(2)}
              </div>
              <div className="num text-micro text-muted">
                总成交 {btResult.metrics.trade_count} 笔
              </div>
            </div>

            <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
              <div className="text-micro text-muted">平均持股 / 年化换手</div>
              <div className="num mt-1 text-lg font-semibold text-ink">
                {btResult.metrics.avg_holdings.toFixed(1)} 只
              </div>
              <div className="num text-micro text-muted">
                换手 {btResult.metrics.annual_turnover_pct}% · 调仓 {btResult.metrics.rebalance_count} 次
              </div>
            </div>
          </div>

          {/* Equity & Benchmark Chart + Drawdown */}
          {btResult.equity_curve.length > 1 ? (
            <div className="mt-4 space-y-2">
              <div className="flex flex-wrap items-center gap-3 px-1 text-micro text-muted">
                <span className="flex items-center gap-1.5">
                  <span className="inline-block h-0.5 w-4 bg-accent" aria-hidden />
                  组合净值（扣费后）
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="inline-block h-0.5 w-4 bg-mutedSoft" aria-hidden />
                  对照基准（{btResult.metrics.benchmark_symbol}）
                </span>
                <span className="num ml-auto">
                  初始 {fmtNumber(btResult.metrics.initial_capital, 0)} → 期末{" "}
                  {fmtNumber(btResult.metrics.final_equity, 0)}
                </span>
              </div>

              <div className="h-[260px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart
                    data={btResult.equity_curve}
                    margin={{ top: 8, right: 16, left: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 11, fill: tickColor }}
                      tickLine={false}
                      axisLine={{ stroke: gridColor }}
                      minTickGap={36}
                    />
                    <YAxis
                      orientation="right"
                      domain={["auto", "auto"]}
                      tickFormatter={compactMoney}
                      tick={{ fontSize: 11, fill: tickColor }}
                      tickLine={false}
                      axisLine={false}
                      width={56}
                    />
                    <Tooltip
                      formatter={(value: unknown, name: unknown) => [
                        typeof value === "number" ? fmtNumber(value, 2) : "—",
                        name === "equity"
                          ? "组合净值"
                          : `基准 (${btResult.metrics.benchmark_symbol})`,
                      ]}
                      labelFormatter={(label) => `日期 ${label}`}
                      contentStyle={{
                        backgroundColor: isDark ? "#0D1A2B" : "#FFFFFF",
                        borderColor: gridColor,
                        borderRadius: "10px",
                      }}
                    />
                    <Line
                      type="monotone"
                      dataKey="equity"
                      stroke="#2563EB"
                      strokeWidth={2}
                      dot={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="benchmark"
                      stroke={isDark ? "#64748B" : "#94A3B8"}
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div className="h-[100px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={btResult.equity_curve.map((p) => ({
                      date: p.date,
                      dd: -Math.abs(p.drawdown_pct),
                    }))}
                    margin={{ top: 2, right: 16, left: 4, bottom: 2 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />
                    <XAxis dataKey="date" hide />
                    <YAxis
                      orientation="right"
                      tickFormatter={(v) => `${v}%`}
                      tick={{ fontSize: 10, fill: tickColor }}
                      tickLine={false}
                      axisLine={false}
                      width={56}
                    />
                    <Tooltip
                      formatter={(v: unknown) => [
                        typeof v === "number" ? `${v.toFixed(2)}%` : "—",
                        "动态回撤",
                      ]}
                      labelFormatter={(label) => `日期 ${label}`}
                      contentStyle={{
                        backgroundColor: isDark ? "#0D1A2B" : "#FFFFFF",
                        borderColor: gridColor,
                        borderRadius: "10px",
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="dd"
                      stroke="#EF4444"
                      fill="rgba(239,68,68,0.18)"
                      strokeWidth={1.5}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : null}

          {/* Freeze Immutable Version Bar */}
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

          {/* Monthly Returns Strip & Symbol Contributions */}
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
                          ? "border-positive/30 bg-positive/15 text-positive"
                          : m.return_pct > 0
                            ? "border-positive/20 bg-positive/5 text-positive"
                            : m.return_pct <= -3
                              ? "border-negative/30 bg-negative/15 text-negative"
                              : "border-negative/20 bg-negative/5 text-negative",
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
                            s.total_pnl >= 0 ? "text-positive" : "text-negative",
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

          {/* Disclosures & Execution Microstructure Diagnostics */}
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

          {/* Collapsible Rebalance & Trade Logs */}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowRebalances((v) => !v)}
            >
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
                      <Td className="text-micro text-positive">{r.buys.join(", ") || "—"}</Td>
                      <Td className="text-micro text-negative">{r.sells.join(", ") || "—"}</Td>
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
                    <Th className="text-right">费用</Th>
                    <Th className="text-right">已实现盈亏</Th>
                    <Th>原因</Th>
                  </tr>
                </thead>
                <tbody>
                  {btResult.trades.slice(-50).reverse().map((t, i) => (
                    <tr key={`${t.date}-${t.symbol}-${i}`}>
                      <Td className="num">{t.date}</Td>
                      <Td className="font-medium">{t.symbol}</Td>
                      <Td>
                        <Pill tone={t.side === "BUY" ? "positive" : "negative"}>{t.side}</Pill>
                      </Td>
                      <Td className="num text-right">{fmtNumber(t.qty, 2)}</Td>
                      <Td className="num text-right">{fmtNumber(t.price, 3)}</Td>
                      <Td className="num text-right">{fmtNumber(t.fee, 2)}</Td>
                      <Td
                        className={clsx(
                          "num text-right",
                          t.realized_pnl == null
                            ? "text-muted"
                            : t.realized_pnl >= 0
                              ? "text-positive"
                              : "text-negative",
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
              已固化策略版本库（不可变快照）
            </span>
          }
          description="封存通过检验的源码、参数与 IS/OOS/盲测体检单。修改原策略不会影响已固化版本，后续可直接接入纯信号虚拟账户与模拟盘。"
          aside={
            <Button
              variant="ghost"
              size="sm"
              loading={versionsLoading}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              onClick={loadVersions}
            >
              刷新
            </Button>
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
              {versions.map((ver) => (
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
  );
}
