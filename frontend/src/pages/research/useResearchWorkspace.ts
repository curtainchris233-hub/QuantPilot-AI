import { useCallback, useEffect, useRef, useState } from "react";
import { formatModShortcut } from "@/lib/keyboardRegistry";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { enqueueBackfill, type V2EvidenceRef } from "@/lib/apiV2";
import { useReplayBarrier, type ResearchTimeframe } from "@/lib/ReplayBarrierContext";
import { useRouter } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import { type TradePlanDraft, parsePlanQueryParams } from "./tradePlan";
import { parseReplayQueryParam } from "./replay";
import type { InspectorTabId } from "./researchLabels";
import { useResearchData } from "./useResearchData";
import { usePaneLayout } from "./usePaneLayout";
import { useReplayPlayback } from "./useReplayPlayback";
import { useTradePlan } from "./useTradePlan";

export function useResearchWorkspace() {
  const queryClient = useQueryClient();
  const { route, openSymbol, openWorkspace, replace } = useRouter();
  const replay = useReplayBarrier();
  const {
    theme,
    marketColors,
    offlineMode,
    watchlistCollapsed,
    toggleWatchlist,
    inspectorCollapsed,
    toggleInspector,
    researchFullscreen,
    toggleResearchFullscreen,
    openTabs,
    closedTabsStack,
    closeResearchTab,
    reopenLastClosedTab,
    reorderTabs,
    togglePinTab,
    setTaskSheetOpen,
    showToast,
  } = useWorkbench();

  const symbol = route.symbol || replay.activeSymbol || "NVDA";
  const primaryTf: ResearchTimeframe = replay.splitMode ? "1d" : replay.activeTimeframe;

  // Watchlist search & Resonance strip & Inspector tabs
  const [wlFilter, setWlFilter] = useState("");
  const [resonanceExpanded, setResonanceExpanded] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTabId>("regime");
  const [openFinKeys, setOpenFinKeys] = useState<Set<string>>(() => new Set());
  const [activeQaIdx, setActiveQaIdx] = useState<number | null>(null);

  // Popover state (origin-aware Data Quality & SEC Evidence citations)
  const [dataQualityOpen, setDataQualityOpen] = useState(false);
  const dataQualityBtnRef = useRef<HTMLButtonElement | null>(null);
  const [activeEvidencePop, setActiveEvidencePop] = useState<{
    ref: V2EvidenceRef;
    anchor: HTMLElement;
  } | null>(null);

  // Trade Plan & Hypothesis form state
  const [planDraft, setPlanDraft] = useState<TradePlanDraft>({
    entry: 0,
    stop: 0,
    target: 0,
    riskBudget: 500,
    accountEquity: 100_000,
  });

  // Research symbol tab drag-and-drop transient state
  const [draggingTabSym, setDraggingTabSym] = useState<string | null>(null);
  const [dragOverTabSym, setDragOverTabSym] = useState<string | null>(null);

  // Sync URL query params (`rightTab`, `split`, `replay`, `entry`/`stop`/`target`) on route navigation
  const handledReplayQueryRef = useRef<string>("");
  const lastSeededSymRef = useRef<string>("");
  useEffect(() => {
    const rt = (route.query.rightTab || route.query.dockTab || "").toLowerCase();
    const deepPlan = parsePlanQueryParams(route.query);
    if (rt === "plan") setInspectorTab("plan");
    else if (rt === "financials" || rt === "sec") setInspectorTab("financials");
    else if (rt === "ai") setInspectorTab("ai");
    else if (rt === "regime" || rt === "strategy" || rt === "overview") setInspectorTab("regime");
    else if (deepPlan) setInspectorTab("plan");

    if (route.query.split === "true" || route.query.split === "1") {
      replay.setSplitMode(true);
    }

    const querySig = `${route.canonicalPath}${route.search}`;
    if (handledReplayQueryRef.current === querySig) return;
    handledReplayQueryRef.current = querySig;

    const parsed = parseReplayQueryParam(route.query);
    if (parsed.action === "set_cutoff" && parsed.cutoffUtc) {
      replay.setReplayCutoffUtc(parsed.cutoffUtc, true);
    } else if (parsed.action === "enter_default") {
      replay.enterReplay(null, true);
    } else if (parsed.action === "toggle") {
      replay.toggleReplay();
      replace(route.canonicalPath);
    }

    // Apply deep-linked Entry / SL / TP plan levels only when Replay Barrier is inactive
    if (deepPlan && parsed.action === "none" && !replay.replayActive) {
      setPlanDraft((prev) => ({
        ...prev,
        entry: deepPlan.entry,
        stop: deepPlan.stop,
        target: deepPlan.target,
      }));
      lastSeededSymRef.current = symbol;
    }
  }, [route.canonicalPath, route.search, route.query, replay, replace, symbol]);

  const data = useResearchData(symbol, primaryTf, replay, inspectorTab, wlFilter);
  const {
    timelineTimestamps,
    activeReplayCutoff,
    researchQuery,
    discoveryQuery,
    aiPrivacyQuery,
    research,
    currencySymbol,
    sortedWatchlist,
    currentInstrumentMeta,
    peerComps,
    activeBars,
    displayPrice,
    displayChgPct,
    historicalAnchors,
    resonanceOrder,
    evidenceRefs,
    deterministicQa,
  } = data;

  const { activePlanPickRole, chartPriceLevels, planLockedByReplay, handlePickPlanLevel, plan } =
    useTradePlan({
      symbol,
      primaryTf,
      inspectorTab,
      replay,
      data,
      planDraft,
      setPlanDraft,
      lastSeededSymRef,
    });

  const {
    replayPlaying,
    setReplayPlaying,
    replaySpeed,
    setReplaySpeed,
    minReplayIdx,
    replayMaxIdx,
    clampedReplayIdx,
    replaySliderPct,
    handleToggleReplayPlay,
  } = useReplayPlayback(replay, primaryTf, timelineTimestamps);

  // Reset per-symbol transient UI state on symbol change
  useEffect(() => {
    setActiveQaIdx(null);
    setActiveEvidencePop(null);
    setReplayPlaying(false);
  }, [symbol]);

  const backfillMutation = useMutation({
    mutationFn: enqueueBackfill,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["v2-jobs-badge"] });
      setTaskSheetOpen(true);
      showToast(
        res.data.network_deferred
          ? `离线模式下已挂起 ${symbol} (${res.data.timeframe}) 补齐任务`
          : `已排队补齐 ${symbol} (${res.data.timeframe}) 本地行情`,
        res.data.network_deferred ? "warn" : "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`提交补齐失败：${err.message}`, "warn");
      setTaskSheetOpen(true);
    },
  });

  const {
    layoutRef,
    watchlistElRef,
    inspectorElRef,
    watchlistW,
    inspectorW,
    draggingSide,
    startSplitterDrag,
  } = usePaneLayout(watchlistCollapsed, inspectorCollapsed);

  const handleRequestBackfill = useCallback(
    (tf: string) => {
      backfillMutation.mutate({
        symbols: [symbol],
        timeframe: tf,
        mode: "incremental",
        offline_mode: offlineMode,
      });
    },
    [backfillMutation, symbol, offlineMode],
  );

  const handleDetachSubWindow = useCallback(() => {
    const bridge = typeof window !== "undefined" ? window.quantpilotDesktop : undefined;
    const replayParam = activeReplayCutoff
      ? `&replay_cutoff_utc=${encodeURIComponent(activeReplayCutoff)}`
      : "";
    const detachedUrl = `/stock/${encodeURIComponent(symbol)}?detached=1&tf=${encodeURIComponent(primaryTf)}${replayParam}`;

    if (typeof bridge?.openSubWindow === "function") {
      Promise.resolve(
        bridge.openSubWindow({
          symbol,
          tf: primaryTf,
          route: detachedUrl,
          replayCutoffUtc: activeReplayCutoff,
        }),
      )
        .then(() => showToast(`已在独立副窗打开 ${symbol} (${primaryTf})`, "positive"))
        .catch(() => showToast("打开独立副窗失败，请检查桌面副窗上限", "warn"));
      return;
    }

    if (typeof bridge?.openSecondaryChartWindow === "function") {
      Promise.resolve(bridge.openSecondaryChartWindow(symbol, primaryTf))
        .then(() => showToast(`已在独立副窗打开 ${symbol} (${primaryTf})`, "positive"))
        .catch(() => showToast("打开独立副窗失败，请检查桌面副窗上限", "warn"));
      return;
    }

    if (typeof window !== "undefined" && typeof window.open === "function") {
      const popup = window.open(
        detachedUrl,
        `qp_sub_${symbol}_${Date.now()}`,
        "popup=yes,width=1180,height=760",
      );
      if (popup) {
        showToast(`已打开 ${symbol} 独立副窗（跨窗同步十字光标与回放锁）`, "positive");
      } else {
        showToast("浏览器拦截了独立副窗弹出，请允许弹窗后重试", "warn");
      }
    }
  }, [activeReplayCutoff, primaryTf, showToast, symbol]);

  const handleReopenClosedTab = useCallback(() => {
    const reopened = reopenLastClosedTab();
    if (reopened) {
      showToast(`已恢复研究标签 ${reopened} (${formatModShortcut("Shift+T")})`, "positive");
    }
  }, [reopenLastClosedTab, showToast]);

  const toggleFinRow = (key: string) => {
    setOpenFinKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const lastClosedSym =
    closedTabsStack.length > 0 ? closedTabsStack[closedTabsStack.length - 1] : null;

  return {
    layoutRef,
    researchFullscreen,
    watchlistCollapsed,
    draggingSide,
    startSplitterDrag,
    inspectorElRef,
    inspectorCollapsed,
    inspectorW,
    inspectorTab,
    setInspectorTab,
    setActiveEvidencePop,
    tabs: {
      openSymbol,
      openTabs,
      closeResearchTab,
      reorderTabs,
      togglePinTab,
      showToast,
      symbol,
      draggingTabSym,
      setDraggingTabSym,
      dragOverTabSym,
      setDragOverTabSym,
      handleReopenClosedTab,
      lastClosedSym,
    },
    watchlist: {
      openSymbol,
      replay,
      watchlistCollapsed,
      toggleWatchlist,
      symbol,
      watchlistElRef,
      watchlistW,
      wlFilter,
      setWlFilter,
      discoveryQuery,
      sortedWatchlist,
    },
    header: {
      replay,
      watchlistCollapsed,
      toggleWatchlist,
      inspectorCollapsed,
      toggleInspector,
      researchFullscreen,
      toggleResearchFullscreen,
      symbol,
      primaryTf,
      dataQualityOpen,
      setDataQualityOpen,
      dataQualityBtnRef,
      setActiveEvidencePop,
      timelineTimestamps,
      researchQuery,
      research,
      currencySymbol,
      displayPrice,
      displayChgPct,
      minReplayIdx,
      handleDetachSubWindow,
    },
    playback: {
      replay,
      replayPlaying,
      setReplayPlaying,
      replaySpeed,
      setReplaySpeed,
      timelineTimestamps,
      minReplayIdx,
      replayMaxIdx,
      clampedReplayIdx,
      replaySliderPct,
      handleToggleReplayPlay,
    },
    resonance: {
      replay,
      resonanceExpanded,
      setResonanceExpanded,
      research,
      currencySymbol,
      historicalAnchors,
      handleRequestBackfill,
      resonanceOrder,
      evidenceRefs,
    },
    regime: { replay, research, currencySymbol },
    financials: {
      openSymbol,
      replay,
      symbol,
      openFinKeys,
      research,
      currencySymbol,
      currentInstrumentMeta,
      peerComps,
      toggleFinRow,
    },
    ai: {
      replay,
      primaryTf,
      activeQaIdx,
      setActiveQaIdx,
      setDataQualityOpen,
      setActiveEvidencePop,
      aiPrivacyQuery,
      research,
      currencySymbol,
      displayPrice,
      evidenceRefs,
      deterministicQa,
    },
    plan,
    popovers: {
      openWorkspace,
      dataQualityOpen,
      setDataQualityOpen,
      dataQualityBtnRef,
      activeEvidencePop,
      setActiveEvidencePop,
      research,
    },
    chart: {
      replay,
      theme,
      marketColors,
      symbol,
      primaryTf,
      activePlanPickRole,
      activeReplayCutoff,
      researchQuery,
      research,
      currencySymbol,
      activeBars,
      chartPriceLevels,
      handleRequestBackfill,
      planLockedByReplay,
      handlePickPlanLevel,
    },
  };
}

export type ResearchWorkspace = ReturnType<typeof useResearchWorkspace>;
