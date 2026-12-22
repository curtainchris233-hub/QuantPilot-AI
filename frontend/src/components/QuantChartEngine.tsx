import React, { useCallback } from "react";
import { Trash2 } from "lucide-react";
import type { PlanPickRole, QuantChartEngineProps } from "./chart/chartTypes";
import { saveSymbolDrawings } from "./chart/drawings";
import { ChartHudBar } from "./chart/ChartHudBar";
import { useChartPanes } from "./chart/useChartPanes";
import { useChartUpdates } from "./chart/useChartUpdates";
import { useChartState } from "./chart/useChartState";

export {
  type ChartPriceLevels,
  type PlanPickRole,
  type ChartDrawMode,
  type ChartHorizontalDrawing,
  type ChartTrendlineDrawing,
  type ChartDrawingItem,
  type VolumeProfileBucket,
  type BarVolumeProfileResult,
  type ChartHudSnapshot,
  type ChartPalette,
  type PreparedChartDataset,
  type QuantChartEngineProps,
} from "./chart/chartTypes";
export { CHART_DRAWINGS_STORAGE_KEY, loadSymbolDrawings, saveSymbolDrawings } from "./chart/drawings";
export { resolveChartPalette } from "./chart/chartPalette";
export {
  extractBarAvailableAtUtc,
  parseBarTimestampSec,
  sliceBarsAtReplayCutoff,
  prepareChartDataset,
  findNearestBarByTime,
} from "./chart/chartDataset";
export { computeAnchoredVwapSeries, computeBarVolumeProfile } from "./chart/volumeStudies";

const PLAN_ROLE_LABEL: Readonly<Record<PlanPickRole, string>> = Object.freeze({
  entry: "入场价",
  stop: "止损位",
  target: "目标位",
});

export const QuantChartEngine: React.FC<QuantChartEngineProps> = (props) => {
  const { panes, updates, view } = useChartState(props);
  useChartPanes(panes);
  useChartUpdates(updates);

  const {
    symbol,
    currencySymbol,
    primaryTf,
    splitMode,
    secondaryTf,
    replayCutoffUtc,
    isLoading,
    unavailableReason,
    onRequestBackfill,
    effectivePlanPickRole,
    primaryDataset,
    secondaryDataset,
    showAvwap,
    setShowAvwap,
    showVp,
    setShowVp,
    drawMode,
    setDrawMode,
    pendingTrendPoint,
    setPendingTrendPoint,
    symbolDrawings,
    setSymbolDrawings,
    avwapComputed,
    fallbackVpProfile,
    liveVpPoc,
    primaryContainerRef,
    vpCanvasRef,
    secondaryContainerRef,
    hoverPrimaryHud,
    hoverSecondaryHud,
  } = view;

  const handleClearDrawings = useCallback(() => {
    setSymbolDrawings([]);
    saveSymbolDrawings(symbol, []);
    setDrawMode("none");
    setPendingTrendPoint(null);
  }, [symbol]);

  const primaryEmpty = !isLoading && primaryDataset.candles.length === 0;
  const secondaryEmpty = splitMode && !isLoading && (!secondaryDataset || secondaryDataset.candles.length === 0);

  const activePrimaryHud =
    (hoverPrimaryHud && primaryDataset.hudByTime.get(hoverPrimaryHud.timeSec)) ||
    primaryDataset.latestHud;
  const activeAvwapValue =
    activePrimaryHud !== null
      ? (avwapComputed.byTime.get(activePrimaryHud.timeSec) ?? avwapComputed.latest)
      : avwapComputed.latest;
  const activeSecondaryHud =
    (hoverSecondaryHud && secondaryDataset?.hudByTime.get(hoverSecondaryHud.timeSec)) ||
    secondaryDataset?.latestHud ||
    null;

  const activeModeBanner = effectivePlanPickRole
    ? `点击 K 线设定${PLAN_ROLE_LABEL[effectivePlanPickRole]} · Esc 取消`
    : drawMode === "hline"
      ? "水平线：点击 K 线添加 · Esc 退出"
      : drawMode === "trendline"
        ? pendingTrendPoint
          ? "趋势线：点击第 2 点完成 · Esc 退出"
          : "趋势线：点击第 1 点 · Esc 退出"
        : null;

  const primaryOverlayControls = (
    <>
      <button
        type="button"
        className={`chart-tool-btn ${showAvwap ? "is-active" : ""}`}
        aria-pressed={showAvwap}
        title="锚定成交量加权均价（严格因果，按当前已收盘序列计算）"
        onClick={() => setShowAvwap((prev) => !prev)}
      >
        AVWAP
      </button>
      <button
        type="button"
        className={`chart-tool-btn ${showVp ? "is-active" : ""}`}
        aria-pressed={showVp}
        title="成交量分布直方图（OHLCV 柱内分桶近似 BAR_APPROXIMATION）"
        onClick={() => setShowVp((prev) => !prev)}
      >
        VP
      </button>
      <span className="chart-tool-sep" aria-hidden="true" />
      <button
        type="button"
        className={`chart-tool-btn chart-tool-icon ${drawMode === "hline" ? "is-active" : ""}`}
        aria-pressed={drawMode === "hline"}
        aria-label="水平线"
        title="水平线：点击 K 线添加持久化价格线（Esc 退出）"
        onClick={() => {
          setPendingTrendPoint(null);
          setDrawMode((prev) => (prev === "hline" ? "none" : "hline"));
        }}
      >
        <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
          <line x1="1.5" y1="7" x2="12.5" y2="7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          <circle cx="7" cy="7" r="1.5" fill="currentColor" />
        </svg>
        <span className="chart-tool-lbl">水平线</span>
      </button>
      <button
        type="button"
        className={`chart-tool-btn chart-tool-icon ${drawMode === "trendline" ? "is-active" : ""}`}
        aria-pressed={drawMode === "trendline"}
        aria-label="趋势线"
        title="趋势线：在主图点击两点绘制持久化趋势线（Esc 退出）"
        onClick={() => {
          setPendingTrendPoint(null);
          setDrawMode((prev) => (prev === "trendline" ? "none" : "trendline"));
        }}
      >
        <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
          <line x1="2.5" y1="11.5" x2="11.5" y2="2.5" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" />
          <circle cx="2.5" cy="11.5" r="1.4" fill="currentColor" />
          <circle cx="11.5" cy="2.5" r="1.4" fill="currentColor" />
        </svg>
        <span className="chart-tool-lbl">趋势线</span>
      </button>
      {symbolDrawings.length > 0 ? (
        <button
          type="button"
          className="chart-tool-btn chart-tool-icon"
          aria-label="清除画线"
          title={`清除 ${symbol} 的全部 ${symbolDrawings.length} 条画线`}
          onClick={handleClearDrawings}
        >
          <Trash2 size={11.5} strokeWidth={1.7} aria-hidden="true" />
          <span className="chart-tool-lbl">清除</span>
        </button>
      ) : null}
    </>
  );

  return (
    <div id="chartViewport" className="chart-viewport">
      <div
        className={`chart-pane ${drawMode !== "none" || effectivePlanPickRole ? "is-interactive-pick" : ""}`}
        id="paneMain"
      >
        <ChartHudBar
          tf={primaryTf}
          hud={activePrimaryHud}
          currencySymbol={currencySymbol}
          avwapValue={activeAvwapValue}
          showAvwap={showAvwap}
          showVp={showVp}
          vpPocPrice={liveVpPoc ?? fallbackVpProfile.pocPrice}
          controls={primaryOverlayControls}
        />
        {activeModeBanner ? (
          <div className="chart-mode-hint" role="status" aria-live="polite">
            {activeModeBanner}
          </div>
        ) : null}
        <div ref={primaryContainerRef} className="lwc-mount" data-testid="quant-chart-primary" />
        <canvas
          ref={vpCanvasRef}
          className={`vp-overlay-canvas ${showVp ? "" : "is-hidden"}`}
          aria-hidden="true"
        />

        {isLoading && primaryDataset.candles.length === 0 ? (
          <div className="chart-empty-overlay" aria-busy="true">
            <div className="chart-empty-card">
              <div className="hero-skeleton" style={{ width: 160, height: 14, margin: "0 auto 10px" }} />
              <div className="hero-skeleton" style={{ width: 240, height: 11, margin: "0 auto" }} />
            </div>
          </div>
        ) : null}

        {primaryEmpty ? (
          <div className="chart-empty-overlay">
            <div className="chart-empty-card">
              <div className="chart-empty-title">
                {replayCutoffUtc
                  ? `${symbol} 在当前回放截点前无已收盘 ${primaryTf} 数据`
                  : `${symbol} 暂无本地 ${primaryTf} 已收盘 K 线`}
              </div>
              <p className="chart-empty-sub">
                {replayCutoffUtc
                  ? "请向右拖动回放游标，或退出防前视回放以查看完整收盘序列。"
                  : unavailableReason === "LOCAL_BARS_NOT_SYNCED"
                    ? "本地 Parquet 分区尚未拉取该周期行情，绝不以模拟曲线或未收盘数据占位。"
                    : "可在本地任务与数据中心一键补齐对应市场与周期分区。"}
              </p>
              {onRequestBackfill && !replayCutoffUtc ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onRequestBackfill(primaryTf)}
                >
                  补齐 {symbol} ({primaryTf}) 本地行情
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {splitMode ? (
        <div className="chart-pane chart-pane-sub" id="paneSub">
          <ChartHudBar
            tf={secondaryTf}
            hud={activeSecondaryHud}
            currencySymbol={currencySymbol}
          />
          <div ref={secondaryContainerRef} className="lwc-mount" data-testid="quant-chart-secondary" />

          {secondaryEmpty ? (
            <div className="chart-empty-overlay">
              <div className="chart-empty-card">
                <div className="chart-empty-title">
                  {symbol} 暂无本地 {secondaryTf} 分区数据
                </div>
                <p className="chart-empty-sub">
                  主图 {primaryTf} 仍可正常分析；如需双周期同步，请补齐 {secondaryTf} 分区。
                </p>
                {onRequestBackfill ? (
                  <button
                    type="button"
                    className="btn btn-subtle"
                    onClick={() => onRequestBackfill(secondaryTf)}
                  >
                    补齐 {secondaryTf} 本地分区
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

export default QuantChartEngine;
