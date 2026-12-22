import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  compareStrategies,
  evaluateFactorLab,
  fetchStrategyMortality,
  fetchStrategyRegistry,
  retireStrategyMortality,
  type CompareStrategiesResponse,
  type StrategyComparisonRecord,
  type V2FactorLabResponse,
  type V2MortalityCascadeResponse,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import { type StrategyStudioMode, DEFAULT_COMPARE_IDS, toggleCompareSelection } from "./strategyComparison";
import { type WorkshopDraft, buildStrategySpecYaml } from "./workshopDraft";
import { type FactorCostStressMode, CANONICAL_FACTOR_OPTIONS } from "./factorAnalysis";
import { useStrategyWorkshop } from "./useStrategyWorkshop";
import { useStrategyVerification } from "./useStrategyVerification";

export function useStrategyStudio() {
  const queryClient = useQueryClient();
  const { theme, marketColors, showToast } = useWorkbench();

  const [mode, setMode] = useState<StrategyStudioMode>("compare");
  const [selectedIds, setSelectedIds] = useState<string[]>([...DEFAULT_COMPARE_IDS]);
  const [includeEventFamily, setIncludeEventFamily] = useState(false);
  const [mortalityOpen, setMortalityOpen] = useState(false);

  // Factor Lab state
  const [selectedFactors, setSelectedFactors] = useState<string[]>(() =>
    CANONICAL_FACTOR_OPTIONS.map((f) => f.key),
  );
  const [costStressMode, setCostStressMode] = useState<FactorCostStressMode>("2x");
  const [factorLabResult, setFactorLabResult] = useState<V2FactorLabResponse | null>(null);
  const [factorLabError, setFactorLabError] = useState<string | null>(null);

  // Mortality cascade retirement state
  const [retireFormOpen, setRetireFormOpen] = useState(false);
  const [retireTargetId, setRetireTargetId] = useState<string>("A1_TSMOM_EMA_ADX");
  const [retireReasonCodes, setRetireReasonCodes] = useState<string[]>(["M2_CUSUM_DRIFT"]);
  const [retireSummary, setRetireSummary] = useState<string>(
    "前向模拟收益偏离样本外预期或成本压力未通过，按统计治理规范永久退役归档并保留全部累计试验记录。",
  );
  const [retireConfirmed, setRetireConfirmed] = useState(false);
  const [lastCascadeProof, setLastCascadeProof] = useState<V2MortalityCascadeResponse | null>(null);

  const registryQuery = useQuery({
    queryKey: ["v2-strategy-registry"],
    queryFn: ({ signal }) => fetchStrategyRegistry(signal),
    staleTime: 30_000,
    retry: false,
  });

  const mortalityQuery = useQuery({
    queryKey: ["v2-strategy-mortality"],
    queryFn: ({ signal }) => fetchStrategyMortality(signal),
    staleTime: 60_000,
    retry: false,
  });

  const registry = registryQuery.data?.data;
  const allStrategies = registry?.strategies ?? [];

  const tableStrategies = useMemo(() => {
    if (includeEventFamily) return allStrategies;
    const core = allStrategies.filter((s) => s.is_core_family);
    return core.length > 0 ? core : allStrategies;
  }, [allStrategies, includeEventFamily]);

  // Keep selectedIds synced with actual registry strategy IDs
  useEffect(() => {
    if (!allStrategies.length) return;
    const validSet = new Set(allStrategies.map((s) => s.strategy_id));
    const filtered = selectedIds.filter((id) => validSet.has(id));
    if (filtered.length < 2) {
      const defaults = allStrategies.slice(0, 3).map((s) => s.strategy_id);
      setSelectedIds(defaults);
    } else if (filtered.length !== selectedIds.length) {
      setSelectedIds(filtered);
    }
  }, [allStrategies]);

  const compareQuery = useQuery({
    queryKey: ["v2-strategy-compare", ...selectedIds],
    queryFn: () => compareStrategies(selectedIds),
    enabled: selectedIds.length >= 2 && selectedIds.length <= 3 && allStrategies.length > 0,
    staleTime: 30_000,
    retry: false,
  });

  const {
    editorMode,
    setEditorMode,
    draft,
    setDraft,
    yamlText,
    setYamlText,
    yamlDirty,
    setYamlDirty,
    validationState,
    setValidationState,
    btBundle,
    nlPrompt,
    setNlPrompt,
    nlDraftMeta,
    setNlDraftMeta,
    setActiveCompiledSpec,
    validateMutation,
    backtestMutation,
    nlDraftMutation,
    chartSeries,
    cagrPct,
  } = useStrategyWorkshop(mode);

  const {
    plateauResult,
    plateauError,
    twelveStageMode,
    setTwelveStageMode,
    setTwelveStageRunResult,
    twelveStageError,
    setTwelveStageError,
    twelveStagePendingPersist,
    plateauMutation,
    latestTwelveStageQuery,
    twelveStageMutation,
    activeTwelveStageReport,
    activeTwelveStageBadge,
  } = useStrategyVerification(mode, draft);

  const factorLabMutation = useMutation({
    mutationFn: (factors: string[]) =>
      evaluateFactorLab({
        factors,
        timeframe: "1d",
        primary_horizon: 5,
        horizons: [1, 3, 5, 10],
        compile_top_draft: true,
      }),
    onSuccess: (res) => {
      setFactorLabError(null);
      setFactorLabResult(res.data);
      showToast(
        `Polars 因果因子评估完成 · ${res.data.factors.length} 项因子 · ${res.data.symbols_evaluated.length} 标的`,
        "positive",
      );
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : "因子评估失败，请确认本机已缓存 Parquet 日线行情";
      setFactorLabError(msg);
      showToast(`因子实验室评估失败：${msg}`, "warn");
    },
  });

  // Trigger an initial Factor Lab evaluation upon first entering the Factor Lab view
  useEffect(() => {
    if (
      mode === "factor-lab" &&
      !factorLabResult &&
      !factorLabMutation.isPending &&
      !factorLabMutation.isError
    ) {
      factorLabMutation.mutate(selectedFactors);
    }
  }, [mode]);

  const retireTargetStrategy = useMemo(
    () => allStrategies.find((s) => s.strategy_id === retireTargetId) ?? allStrategies[0] ?? null,
    [allStrategies, retireTargetId],
  );

  useEffect(() => {
    if (allStrategies.length > 0 && !allStrategies.some((s) => s.strategy_id === retireTargetId)) {
      setRetireTargetId(allStrategies[0].strategy_id);
    }
  }, [allStrategies, retireTargetId]);

  const retireMutation = useMutation({
    mutationFn: () => {
      const sid = retireTargetStrategy?.strategy_id || retireTargetId || "A1_TSMOM_EMA_ADX";
      const snapId =
        retireTargetStrategy?.snapshot_hash
          ? `snap_${retireTargetStrategy.snapshot_hash.slice(0, 16)}`
          : `snap_${sid.toLowerCase()}_v2`;
      const nTrialsBefore = Math.max(1, retireTargetStrategy?.oos?.n_trials ?? 1);
      return retireStrategyMortality({
        strategy_id: sid,
        snapshot_id: snapId,
        reason_codes: retireReasonCodes.length > 0 ? retireReasonCodes : ["MANUAL_GOVERNANCE_RETIRE"],
        obituary_summary:
          retireSummary.trim() || "触发策略退役联锁，永久封存墓志铭并保留累计试验次数。",
        n_trials_before: nTrialsBefore,
      });
    },
    onSuccess: (res) => {
      setLastCascadeProof(res.data);
      setRetireFormOpen(false);
      setRetireConfirmed(false);
      queryClient.invalidateQueries({ queryKey: ["v2-strategy-mortality"] });
      queryClient.invalidateQueries({ queryKey: ["v2-strategy-registry"] });
      showToast(
        `退役联锁完成 · ${res.data.strategy_id} 已归档为 RETIRED_OBITUARY (N_trials=${res.data.n_trials_after} 已保留)`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`触发退役联锁失败：${err.message}`, "warn");
    },
  });

  const handleLoadFactorDraftToYaml = () => {
    const compiled = factorLabResult?.compiled_strategy_draft;
    if (!compiled?.spec_yaml) {
      showToast("当前评估结果暂无可编译的因子策略草稿，请先运行评估", "warn");
      return;
    }
    setYamlText(compiled.spec_yaml);
    setYamlDirty(true);
    setEditorMode("yaml");
    setValidationState({
      ok: Boolean(compiled.audit_ok),
      snapshotHash: compiled.snapshot_hash ?? null,
      lifecycleStage: compiled.lifecycle_stage || "RESEARCH_DRAFT",
      formalEligible: Boolean(compiled.formal_eligible),
      violations: [],
      warnings: [],
    });
    setMode("workshop");
    showToast(
      `已将因果因子 ${compiled.factor_name} 编译草稿 (RESEARCH_DRAFT) 载入 YAML 编辑器`,
      "positive",
    );
  };

  const counts = useMemo(() => {
    let watch = 0;
    let demote = 0;
    let retired = 0;
    for (const st of tableStrategies) {
      const v = String(st.forward_paper.retention_verdict || "").toUpperCase();
      if (v === "WATCH") watch += 1;
      else if (v === "DEMOTE") demote += 1;
      else if (v === "RETIRED") retired += 1;
    }
    return { watch, demote, retired };
  }, [tableStrategies]);

  const compareData: CompareStrategiesResponse | undefined = compareQuery.data?.data;
  const comparedStrategies: StrategyComparisonRecord[] = useMemo(() => {
    if (compareData?.strategies?.length) return compareData.strategies;
    return allStrategies.filter((s) => selectedIds.includes(s.strategy_id));
  }, [compareData, allStrategies, selectedIds]);

  const winnerByMetric = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of compareData?.metric_comparisons ?? []) {
      if (row.winner_strategy_id) {
        map.set(row.metric, row.winner_strategy_id);
      }
    }
    return map;
  }, [compareData]);

  const isLeader = (metric: string, strategyId: string): boolean =>
    winnerByMetric.get(metric) === strategyId;

  const handleToggleCompare = (id: string) => {
    const res = toggleCompareSelection(selectedIds, id);
    if (res.notice) {
      showToast(res.notice, "neutral");
      return;
    }
    setSelectedIds(res.nextIds);
  };

  const handleLoadIntoWorkshop = (
    st: StrategyComparisonRecord,
    options?: { focusTwelveStage?: boolean },
  ) => {
    const nextDraft: WorkshopDraft = {
      ...draft,
      strategyId: st.strategy_id,
      tfMode: st.sample.timeframe === "4h" ? "4h" : "1d+4h",
    };
    setDraft(nextDraft);
    setYamlDirty(false);
    setYamlText(buildStrategySpecYaml(nextDraft));
    setValidationState(null);
    setTwelveStageError(null);
    setTwelveStageRunResult(null);
    setMode("workshop");
    backtestMutation.mutate({
      draft: nextDraft,
      useCustomYaml: false,
      rawYaml: buildStrategySpecYaml(nextDraft),
    });
    if (options?.focusTwelveStage && typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        const panel = document.getElementById("twelve-stage-panel");
        if (panel) {
          const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
          panel.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
        }
      });
    }
  };

  const obituaries = mortalityQuery.data?.data?.obituaries ?? [];
  const totalObituaries = mortalityQuery.data?.data?.total_obituaries ?? obituaries.length;

  return {
    mode,
    setMode,
    registry,
    registryQuery,
    tableStrategies,
    counts,
    mortalityOpen,
    library: {
      selectedIds,
      includeEventFamily,
      setIncludeEventFamily,
      registryQuery,
      allStrategies,
      tableStrategies,
      handleToggleCompare,
      handleLoadIntoWorkshop,
    },
    comparison: {
      setMortalityOpen,
      compareData,
      comparedStrategies,
      isLeader,
      handleLoadIntoWorkshop,
      totalObituaries,
    },
    factors: {
      selectedFactors,
      setSelectedFactors,
      costStressMode,
      setCostStressMode,
      factorLabResult,
      factorLabError,
      factorLabMutation,
      handleLoadFactorDraftToYaml,
    },
    editor: {
      editorMode,
      setEditorMode,
      draft,
      setDraft,
      yamlText,
      setYamlText,
      yamlDirty,
      setYamlDirty,
      validationState,
      setValidationState,
      nlPrompt,
      setNlPrompt,
      nlDraftMeta,
      setNlDraftMeta,
      setActiveCompiledSpec,
      validateMutation,
      backtestMutation,
      nlDraftMutation,
      btBundle,
    },
    results: { theme, marketColors, draft, btBundle, backtestMutation, chartSeries, cagrPct },
    plateau: { plateauResult, plateauError, plateauMutation },
    verification: {
      draft,
      twelveStageMode,
      setTwelveStageMode,
      twelveStageError,
      twelveStagePendingPersist,
      latestTwelveStageQuery,
      twelveStageMutation,
      activeTwelveStageReport,
      activeTwelveStageBadge,
    },
    horizons: { btBundle, backtestMutation },
    mortality: {
      setMortalityOpen,
      retireFormOpen,
      setRetireFormOpen,
      retireTargetId,
      setRetireTargetId,
      retireReasonCodes,
      setRetireReasonCodes,
      retireSummary,
      setRetireSummary,
      retireConfirmed,
      setRetireConfirmed,
      lastCascadeProof,
      mortalityQuery,
      allStrategies,
      retireMutation,
      obituaries,
    },
  };
}

export type StrategyStudio = ReturnType<typeof useStrategyStudio>;
