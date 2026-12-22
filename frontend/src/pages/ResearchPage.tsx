import React from "react";
import { QuantChartEngine } from "@/components/QuantChartEngine";
import { RiskAnalyticsPanel } from "@/components/analytics/RiskAnalyticsCard";
import { SegmentedControl } from "@/components/SegmentedControl";
import { INSPECTOR_TABS } from "./research/researchLabels";
import { ResearchTabs } from "./research/ResearchTabs";
import { ResearchWatchlist } from "./research/ResearchWatchlist";
import { ResearchChartHeader } from "./research/ResearchChartHeader";
import { ReplayDock } from "./research/ReplayDock";
import { ResonanceStrip } from "./research/ResonanceStrip";
import { RegimePanel } from "./research/RegimePanel";
import { FinancialsPanel } from "./research/FinancialsPanel";
import { AiResearchPanel } from "./research/AiResearchPanel";
import { TradePlanPanel } from "./research/TradePlanPanel";
import { ResearchPopovers } from "./research/ResearchPopovers";
import { useResearchWorkspace } from "./research/useResearchWorkspace";
import "./hero1.css";

export { type InspectorTabId } from "./research/researchLabels";
export {
  type ObjectiveRuleType,
  type TradePlanDraft,
  type ComputedPlanMetrics,
  computePlanMetrics,
  buildObjectiveInvalidationRule,
  parsePlanQueryParams,
} from "./research/tradePlan";
export {
  type HistoricalAnchorItem,
  type ReplayPlaybackSpeed,
  computeReplayTickIntervalMs,
  parseReplayQueryParam,
  deriveHistoricalAnchors,
} from "./research/replay";
export { rubberband, clampPaneWidths } from "./research/paneWidths";

export const ResearchPage: React.FC = () => {
  const {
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
    tabs,
    watchlist,
    header,
    playback,
    resonance,
    regime,
    financials,
    ai,
    plan,
    popovers,
    chart,
  } = useResearchWorkspace();
  const {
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
  } = chart;

  return (
    <section className="ws-view-research-active" aria-label="证券研究终端">
      <ResearchTabs {...tabs} />
      <div
        ref={layoutRef}
        id="researchLayout"
        className={`research-layout ${researchFullscreen ? "is-fullscreen" : ""}`}
      >
        <ResearchWatchlist {...watchlist} />

        {/* Left 1:1 Pointer Capture Splitter */}
        <div
          id="splitLeft"
          className={`splitter-handle ${watchlistCollapsed ? "is-hidden" : ""} ${
            draggingSide === "watchlist" ? "dragging" : ""
          }`}
          role="separator"
          aria-orientation="vertical"
          aria-label="调整自选栏宽度"
          onPointerDown={startSplitterDrag("watchlist")}
        />

        {/* Center Candlestick Stage (>= 58% width guaranteed) */}
        <div id="researchCenter" className="research-center">
          <ResearchChartHeader {...header} />
          {/* Real Lightweight Charts v5 Candlestick + Volume + Wilder EMA20/SMA60 Engine */}
          <QuantChartEngine
            symbol={symbol}
            currencySymbol={currencySymbol}
            primaryTf={primaryTf}
            primaryBars={activeBars}
            primaryIndicators={research?.indicators}
            splitMode={replay.splitMode}
            secondaryTf={research?.secondary_tf || "4h"}
            secondaryBars={research?.secondary_bars_4h ?? []}
            secondaryIndicators={research?.secondary_indicators}
            theme={theme}
            marketColors={marketColors}
            replayCutoffUtc={activeReplayCutoff}
            priceLevels={chartPriceLevels}
            isLoading={researchQuery.isLoading && activeBars.length === 0}
            unavailableReason={research?.unavailable_reason}
            onCrosshairTimeChange={(tsUtc) => replay.syncCrosshair(tsUtc, true)}
            externalCrosshairTsUtc={replay.crosshairTsUtc}
            onRequestBackfill={handleRequestBackfill}
            activePlanPickRole={planLockedByReplay ? null : activePlanPickRole}
            onPickPlanLevel={handlePickPlanLevel}
          />
          <ReplayDock {...playback} />
          <ResonanceStrip {...resonance} />
        </div>

        {/* Right 1:1 Pointer Capture Splitter */}
        <div
          id="splitRight"
          className={`splitter-handle ${inspectorCollapsed ? "is-hidden" : ""} ${
            draggingSide === "inspector" ? "dragging" : ""
          }`}
          role="separator"
          aria-orientation="vertical"
          aria-label="调整检视栏宽度"
          onPointerDown={startSplitterDrag("inspector")}
        />

        {/* Right Focus Inspector (288px) */}
        <aside
          ref={inspectorElRef}
          id="researchInspector"
          className={`research-inspector ${inspectorCollapsed ? "is-collapsed" : ""}`}
          style={{ width: `${inspectorW}px`, flexBasis: `${inspectorW}px` }}
          aria-label="标的检视面板"
        >
          <div className="inspector-head">
            <SegmentedControl
              fullWidth
              ariaLabel="检视面板切换"
              options={INSPECTOR_TABS}
              value={inspectorTab}
              onChange={(tab) => {
                setActiveEvidencePop(null);
                setInspectorTab(tab);
              }}
            />
          </div>

          <div className="inspector-body">
            {inspectorTab === "regime" ? (
              <>
                <RegimePanel {...regime} />
                {(!replay.replayActive || activeReplayCutoff) && (
                  <RiskAnalyticsPanel symbol={symbol} cutoff={activeReplayCutoff} />
                )}
              </>
            ) : null}
            {inspectorTab === "financials" ? <FinancialsPanel {...financials} /> : null}
            {inspectorTab === "ai" ? <AiResearchPanel {...ai} /> : null}
            {inspectorTab === "plan" ? <TradePlanPanel {...plan} /> : null}
          </div>
        </aside>
      </div>

      <ResearchPopovers {...popovers} />
    </section>
  );
};

export default ResearchPage;
