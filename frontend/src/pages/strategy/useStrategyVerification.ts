import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchLatestTwelveStageReport,
  runStrategyPlateau,
  runTwelveStageVerification,
  type V2PlateauResponse,
  type V2TwelveStageVerifyResponse,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import type { StrategyStudioMode } from "./strategyComparison";
import type { WorkshopDraft } from "./workshopDraft";
import { summarizeTwelveStageBadge, formatBacktestErrorZh } from "./strategyVerification";

export function useStrategyVerification(mode: StrategyStudioMode, draft: WorkshopDraft) {
  const queryClient = useQueryClient();
  const { showToast } = useWorkbench();

  const [plateauResult, setPlateauResult] = useState<V2PlateauResponse | null>(null);
  const [plateauError, setPlateauError] = useState<string | null>(null);

  // 12-Stage Scientific Verification state
  const [twelveStageMode, setTwelveStageMode] = useState<"universe" | "single_symbol">("universe");
  const [twelveStageRunResult, setTwelveStageRunResult] = useState<V2TwelveStageVerifyResponse | null>(null);
  const [twelveStageError, setTwelveStageError] = useState<string | null>(null);
  const [twelveStagePendingPersist, setTwelveStagePendingPersist] = useState<boolean | null>(null);

  const plateauMutation = useMutation({
    mutationFn: () =>
      runStrategyPlateau({
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        strategy_id: draft.strategyId,
        interval: draft.tfMode === "4h" ? "4h" : "1d",
        in_sample_ratio: 0.7,
        cost_multiplier: 1.0,
      }),
    onSuccess: (res) => {
      setPlateauError(null);
      setPlateauResult(res.data);
      showToast(
        `2D 参数高原完成 · ${res.data.total_cells} 格 (N_trials +${res.data.n_trials_increment}) · OOS 通过率 ${res.data.plateau_pass_pct.toFixed(1)}%`,
        "positive",
      );
    },
    onError: (err) => {
      const sym = draft.symbol.trim().toUpperCase() || "NVDA";
      const iv = draft.tfMode === "4h" ? "4h" : "1d";
      const msg = formatBacktestErrorZh(err, sym, iv);
      setPlateauError(msg);
      showToast(`2D 参数高原计算失败：${msg}`, "warn");
    },
  });

  const latestTwelveStageQuery = useQuery({
    queryKey: ["v2-strategy-12stage-latest", draft.strategyId],
    queryFn: ({ signal }) => fetchLatestTwelveStageReport(draft.strategyId, signal),
    enabled: mode === "workshop" && Boolean(draft.strategyId),
    staleTime: 30_000,
    retry: false,
  });

  useEffect(() => {
    setTwelveStageError(null);
    setTwelveStageRunResult((prev) => (prev && prev.strategy_id === draft.strategyId ? prev : null));
  }, [draft.strategyId]);

  const twelveStageMutation = useMutation({
    mutationFn: (persist: boolean) => {
      setTwelveStagePendingPersist(persist);
      return runTwelveStageVerification({
        strategy_id: draft.strategyId,
        mode: twelveStageMode,
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        interval: draft.tfMode === "4h" ? "4h" : "1d",
        persist,
      });
    },
    onSuccess: (res, persist) => {
      setTwelveStagePendingPersist(null);
      setTwelveStageError(null);
      setTwelveStageRunResult(res.data);
      if (persist || res.data.persisted) {
        queryClient.invalidateQueries({ queryKey: ["v2-strategy-registry"] });
        queryClient.invalidateQueries({ queryKey: ["v2", "strategy", "registry"] });
        queryClient.invalidateQueries({ queryKey: ["v2-strategy-compare"] });
        queryClient.invalidateQueries({
          queryKey: ["v2-strategy-12stage-latest", res.data.strategy_id],
        });
        queryClient.invalidateQueries({ queryKey: ["v2-today-brief"] });
      }
      const badge = summarizeTwelveStageBadge(res.data);
      showToast(
        `12 阶段验证完成 · ${badge.label} (${badge.sealTag})`,
        res.data.core_10_passed ? "positive" : "warn",
      );
    },
    onError: (err) => {
      setTwelveStagePendingPersist(null);
      const sym = draft.symbol.trim().toUpperCase() || "NVDA";
      const iv = draft.tfMode === "4h" ? "4h" : "1d";
      const msg = formatBacktestErrorZh(err, sym, iv);
      setTwelveStageError(msg);
      showToast(`12 阶段验证失败：${msg}`, "warn");
    },
  });

  const activeTwelveStageReport: V2TwelveStageVerifyResponse | null = useMemo(() => {
    if (twelveStageRunResult && twelveStageRunResult.strategy_id === draft.strategyId) {
      return twelveStageRunResult;
    }
    const latest = latestTwelveStageQuery.data?.data;
    if (latest?.found && latest.report && latest.strategy_id === draft.strategyId) {
      return latest.report;
    }
    return null;
  }, [twelveStageRunResult, latestTwelveStageQuery.data, draft.strategyId]);

  const activeTwelveStageBadge = useMemo(
    () => summarizeTwelveStageBadge(activeTwelveStageReport),
    [activeTwelveStageReport],
  );

  return {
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
  };
}
