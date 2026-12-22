import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ChartPriceLevels, PlanPickRole } from "@/components/QuantChartEngine";
import { createHypothesis } from "@/lib/apiV2";
import type { ResearchTimeframe, ReplayBarrierContextValue } from "@/lib/ReplayBarrierContext";
import { useRouter } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import {
  type ObjectiveRuleType,
  type TradePlanDraft,
  computePlanMetrics,
  buildObjectiveInvalidationRule,
  loadSavedPlans,
  savePlanToStorage,
} from "./tradePlan";
import { type InspectorTabId, fmtPrice } from "./researchLabels";
import type { useResearchData } from "./useResearchData";

interface TradePlanInputs {
  symbol: string;
  primaryTf: ResearchTimeframe;
  inspectorTab: InspectorTabId;
  replay: ReplayBarrierContextValue;
  data: ReturnType<typeof useResearchData>;
  planDraft: TradePlanDraft;
  setPlanDraft: React.Dispatch<React.SetStateAction<TradePlanDraft>>;
  lastSeededSymRef: React.RefObject<string>;
}

export function useTradePlan({
  symbol,
  primaryTf,
  inspectorTab,
  replay,
  data,
  planDraft,
  setPlanDraft,
  lastSeededSymRef,
}: TradePlanInputs) {
  const { openWorkspace } = useRouter();
  const queryClient = useQueryClient();
  const { showToast } = useWorkbench();
  const { activeReplayCutoff, research, currencySymbol, latestBar, displayPrice, hypotheses, hypothesesQuery } = data;

  const [thesisText, setThesisText] = useState("");
  const [ruleType, setRuleType] = useState<ObjectiveRuleType>("PRICE_BELOW");
  const [horizonDays, setHorizonDays] = useState<number>(30);
  const [activePlanPickRole, setActivePlanPickRole] = useState<PlanPickRole | null>(null);

  // Seed or restore trade plan defaults when symbol or latest close changes (never seed during Replay)
  useEffect(() => {
    if (replay.replayActive || activeReplayCutoff) return;
    const bars = research?.bars ?? [];
    const lastBar = bars.length ? bars[bars.length - 1] : null;
    if (!lastBar || typeof lastBar.close !== "number") return;
    if (lastSeededSymRef.current === symbol) return;

    const saved = loadSavedPlans()[symbol];
    if (saved && saved.entry > 0) {
      setPlanDraft(saved);
      lastSeededSymRef.current = symbol;
      return;
    }

    const px = lastBar.close;
    const atr = research?.indicators?.latest?.atr14;
    const stopDist = typeof atr === "number" && atr > 0 ? atr * 1.5 : px * 0.05;
    const targetDist = typeof atr === "number" && atr > 0 ? atr * 3.0 : px * 0.1;
    setPlanDraft({
      entry: Number(px.toFixed(2)),
      stop: Number(Math.max(0.01, px - stopDist).toFixed(2)),
      target: Number((px + targetDist).toFixed(2)),
      riskBudget: 500,
      accountEquity: 100_000,
    });
    lastSeededSymRef.current = symbol;
  }, [symbol, research?.bars, research?.indicators?.latest?.atr14, replay.replayActive, activeReplayCutoff]);

  useEffect(() => {
    setThesisText("");
    setActivePlanPickRole(null);
  }, [symbol]);

  // Strictly cancel plan level picking when entering Replay Mode or leaving Plan tab
  useEffect(() => {
    if (replay.replayActive || Boolean(activeReplayCutoff) || inspectorTab !== "plan") {
      setActivePlanPickRole(null);
    }
  }, [replay.replayActive, activeReplayCutoff, inspectorTab]);

  // Pressing Esc cancels active plan level picking cleanly without exiting fullscreen
  useEffect(() => {
    if (!activePlanPickRole) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setActivePlanPickRole(null);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [activePlanPickRole]);

  const hypothesisMutation = useMutation({
    mutationFn: createHypothesis,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-hypotheses", symbol] });
      setThesisText("");
      showToast(
        `已冻结写入不可变假设 #${res.data.frozen_judgment_hash.slice(0, 8)}`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`保存投资假设失败：${err.message}`, "warn");
    },
  });

  // Live plan metrics + chart price lines (NEVER leak future live trade plan lines during Replay!)
  const planMetrics = useMemo(() => computePlanMetrics(planDraft), [planDraft]);
  const chartPriceLevels = useMemo<ChartPriceLevels>(
    () =>
      replay.replayActive || Boolean(activeReplayCutoff)
        ? {}
        : {
            entry: planDraft.entry > 0 ? planDraft.entry : null,
            stop: planDraft.stop > 0 ? planDraft.stop : null,
            target: planDraft.target > 0 ? planDraft.target : null,
          },
    [planDraft.entry, planDraft.stop, planDraft.target, replay.replayActive, activeReplayCutoff],
  );

  const planLockedByReplay = replay.replayActive || Boolean(activeReplayCutoff);

  const handlePickPlanLevel = useCallback(
    (role: PlanPickRole, price: number) => {
      if (planLockedByReplay) return;
      if (!Number.isFinite(price) || price <= 0) return;
      const rounded = Number(price.toFixed(2));
      setPlanDraft((prev) => ({ ...prev, [role]: rounded }));
      setActivePlanPickRole(null);
      const label = role === "entry" ? "入场价" : role === "stop" ? "止损位" : "目标位";
      showToast(`已从主图点选${label}：${fmtPrice(rounded, currencySymbol)}`, "positive");
    },
    [planLockedByReplay, currencySymbol, showToast],
  );

  const handleSavePlan = useCallback(() => {
    if (planLockedByReplay) {
      showToast("防前视回放模式下禁止编辑交易计划价位", "warn");
      return;
    }
    if (!(planDraft.entry > 0 && planDraft.stop > 0 && planDraft.target > 0)) {
      showToast("请填写有效的入场价、止损位与目标位", "warn");
      return;
    }
    savePlanToStorage(symbol, planDraft);
    showToast(`已保存 ${symbol} 结构化交易计划 (${planMetrics.rMultiple.toFixed(2)}R)`, "positive");
  }, [planDraft, planLockedByReplay, planMetrics.rMultiple, showToast, symbol]);

  const handleFreezeJudgment = useCallback(() => {
    const anchor = displayPrice ?? planDraft.entry;
    if (!anchor || anchor <= 0) {
      showToast("当前标的尚无已收盘锚定价，无法冻结判断", "warn");
      return;
    }
    const direction = planDraft.target >= planDraft.entry ? "BULL" : "BEAR";
    const stopVal = planDraft.stop > 0 ? planDraft.stop : Number((anchor * 0.95).toFixed(2));
    const autoThesis =
      thesisText.trim() ||
      `${symbol} 截至 ${latestBar?.date || "最新收盘"} 方向判断（${direction === "BULL" ? "看多" : "看空"}）：入场 ${fmtPrice(planDraft.entry || anchor, currencySymbol)}，止损 ${fmtPrice(stopVal, currencySymbol)}，目标 ${fmtPrice(planDraft.target || anchor * 1.1, currencySymbol)}，客观体制 ${research?.regime?.label || "待确认"}。`;

    hypothesisMutation.mutate({
      symbol,
      direction,
      thesis_text: autoThesis,
      book_type: "RESEARCH_ONLY",
      horizon_days: horizonDays,
      anchor_price: Number(anchor.toFixed(4)),
      invalidation_rules: [
        buildObjectiveInvalidationRule(direction === "BULL" ? "PRICE_BELOW" : "PRICE_ABOVE", {
          stop: stopVal,
          timeframe: primaryTf,
        }),
      ],
    });
  }, [
    currencySymbol,
    displayPrice,
    horizonDays,
    hypothesisMutation,
    latestBar?.date,
    planDraft.entry,
    planDraft.stop,
    planDraft.target,
    primaryTf,
    research?.regime?.label,
    showToast,
    symbol,
    thesisText,
  ]);

  const handleRecordHypothesis = useCallback(() => {
    const anchor = displayPrice ?? planDraft.entry;
    const direction = planDraft.target >= planDraft.entry ? "BULL" : "BEAR";
    const stopVal = planDraft.stop > 0 ? planDraft.stop : (anchor ? anchor * 0.95 : 1);
    const cleanedThesis =
      thesisText.trim() ||
      `${symbol} 客观证据假设：基于 ${research?.regime?.label || "已收盘结构"}，计划入场 ${fmtPrice(planDraft.entry, currencySymbol)}，目标 ${fmtPrice(planDraft.target, currencySymbol)}。`;

    hypothesisMutation.mutate({
      symbol,
      direction,
      thesis_text: cleanedThesis,
      book_type: "RESEARCH_ONLY",
      horizon_days: horizonDays,
      anchor_price: anchor && anchor > 0 ? Number(anchor.toFixed(4)) : undefined,
      invalidation_rules: [
        buildObjectiveInvalidationRule(ruleType, {
          stop: stopVal,
          timeframe: primaryTf,
        }),
      ],
    });
  }, [
    currencySymbol,
    displayPrice,
    horizonDays,
    hypothesisMutation,
    planDraft.entry,
    planDraft.stop,
    planDraft.target,
    primaryTf,
    research?.regime?.label,
    ruleType,
    symbol,
    thesisText,
  ]);

  return {
    activePlanPickRole,
    chartPriceLevels,
    planLockedByReplay,
    handlePickPlanLevel,
    plan: {
      openWorkspace,
      replay,
      showToast,
      symbol,
      planDraft,
      setPlanDraft,
      thesisText,
      setThesisText,
      ruleType,
      setRuleType,
      horizonDays,
      setHorizonDays,
      activePlanPickRole,
      setActivePlanPickRole,
      hypothesesQuery,
      research,
      currencySymbol,
      hypothesisMutation,
      planMetrics,
      planLockedByReplay,
      handleSavePlan,
      handleFreezeJudgment,
      handleRecordHypothesis,
      hypotheses,
    },
  };
}
