import { ChevronLeft, ChevronRight, ExternalLink, Info } from "lucide-react";
import { formatModShortcut } from "@/lib/keyboardRegistry";
import { SegmentedControl } from "@/components/SegmentedControl";
import { TF_OPTIONS, fmtPrice, fmtPct } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ResearchChartHeader({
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
}: ResearchWorkspace["header"]) {
  return (
    <div className="chart-header">
      <div className="chart-head-left">
        {watchlistCollapsed ? (
          <button
            type="button"
            className="icon-btn"
            title={`展开自选栏 (${formatModShortcut("[")})`}
            aria-label="展开自选栏"
            onClick={toggleWatchlist}
          >
            <ChevronRight size={15} strokeWidth={1.6} />
          </button>
        ) : null}
        <span className="chart-sym">{symbol}</span>
        <span className="chart-price tabular">{fmtPrice(displayPrice, currencySymbol)}</span>
        <span
          className={`chart-delta tabular ${
            typeof displayChgPct !== "number"
              ? "txt-muted"
              : displayChgPct > 0
                ? "txt-up"
                : displayChgPct < 0
                  ? "txt-down"
                  : "txt-muted"
          }`}
        >
          {fmtPct(displayChgPct)}
        </span>

        <button
          ref={dataQualityBtnRef}
          id="btnDataQualityPop"
          type="button"
          className="pill-trigger"
          aria-haspopup="dialog"
          aria-expanded={dataQualityOpen}
          onClick={() => {
            setActiveEvidencePop(null);
            setDataQualityOpen((prev) => !prev);
          }}
        >
          <Info size={11.5} strokeWidth={1.7} aria-hidden="true" />
          <span>{research?.data_quality?.active_tier_label || "数据源"}</span>
        </button>

        {researchQuery.data?.fromCache ? (
          <span className="cache-banner" style={{ padding: "2px 7px", fontSize: 10.5 }}>
            离线缓存
          </span>
        ) : null}
      </div>

      <div className="chart-head-right">
        <SegmentedControl
          ariaLabel="K 线周期"
          options={TF_OPTIONS}
          value={primaryTf}
          onChange={(tf) => {
            replay.setSplitMode(false);
            replay.syncTimeframe(tf, true);
          }}
        />
        <button
          id="btnSplitMode"
          type="button"
          className={`ghost-btn ${replay.splitMode ? "is-active" : ""}`}
          title="双图 1d+4h 同步视图"
          onClick={() => replay.setSplitMode(!replay.splitMode)}
        >
          双图
        </button>
        <button
          id="btnReplayToggle"
          type="button"
          className={`ghost-btn ${replay.replayActive ? "is-active" : ""}`}
          title="防前视历史回放 (R)"
          onClick={() => {
            if (replay.replayActive) {
              replay.exitReplay(true);
            } else {
              const idx = Math.max(minReplayIdx, timelineTimestamps.length - 16);
              replay.enterReplay(timelineTimestamps[idx] ?? null, true);
            }
          }}
        >
          回放
        </button>
        <button
          id="btnFullscreenToggle"
          type="button"
          className={`ghost-btn ${researchFullscreen ? "is-active" : ""}`}
          title="K 线专注全屏 (F)"
          onClick={toggleResearchFullscreen}
        >
          {researchFullscreen ? "退出全屏" : "全屏"}
        </button>
        <button
          id="btnDetachSubWindow"
          type="button"
          className="ghost-btn chart-detach-btn"
          title="分离独立副窗（通过 BroadcastChannel 同步十字光标与回放截点）"
          aria-label="打开独立副窗"
          onClick={handleDetachSubWindow}
        >
          <ExternalLink size={12.5} strokeWidth={1.65} aria-hidden="true" />
          <span className="chart-detach-label">副窗</span>
        </button>
        {inspectorCollapsed ? (
          <button
            type="button"
            className="icon-btn"
            title={`展开右侧检视栏 (${formatModShortcut("]")})`}
            aria-label="展开右侧检视栏"
            onClick={toggleInspector}
          >
            <ChevronLeft size={15} strokeWidth={1.6} />
          </button>
        ) : null}
      </div>
    </div>
  );
}
