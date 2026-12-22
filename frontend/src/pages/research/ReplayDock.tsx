import React from "react";
import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { fmtUtcShort } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ReplayDock({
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
}: ResearchWorkspace["playback"]) {
  return (
    <div
      id="replayDock"
      className={`replay-dock ${replay.replayActive ? "" : "is-hidden"}`}
      role="region"
      aria-label="防前视回放控制条"
    >
      <span className="replay-label">
        <span className="status-dot status-dot-warn" aria-hidden="true" />
        防前视回放
      </span>

      <div className="replay-transport" role="group" aria-label="K 线回放控制">
        <button
          type="button"
          className="replay-step-btn"
          title="上一根已收盘 K 线 (-1 / ←)"
          aria-label="上一根 (-1)"
          disabled={clampedReplayIdx <= minReplayIdx}
          onClick={() => {
            setReplayPlaying(false);
            replay.stepReplay(-1, timelineTimestamps);
          }}
        >
          <SkipBack size={12} strokeWidth={1.8} aria-hidden="true" />
          <span className="replay-step-lbl tabular">上一根 (-1)</span>
        </button>

        <button
          type="button"
          className={`replay-play-btn ${replayPlaying ? "is-playing" : ""}`}
          title={replayPlaying ? "暂停逐根自动回放" : "开始逐根自动回放"}
          aria-label={replayPlaying ? "暂停回放" : "播放回放"}
          aria-pressed={replayPlaying}
          disabled={timelineTimestamps.length <= 1}
          onClick={handleToggleReplayPlay}
        >
          {replayPlaying ? (
            <Pause size={12} strokeWidth={1.9} aria-hidden="true" />
          ) : (
            <Play size={12} strokeWidth={1.9} aria-hidden="true" />
          )}
          <span>{replayPlaying ? "暂停" : "播放"}</span>
        </button>

        <button
          type="button"
          className="replay-step-btn"
          title="下一根已收盘 K 线 (+1 / →)"
          aria-label="下一根 (+1)"
          disabled={clampedReplayIdx >= replayMaxIdx}
          onClick={() => {
            setReplayPlaying(false);
            replay.stepReplay(1, timelineTimestamps);
          }}
        >
          <span className="replay-step-lbl tabular">下一根 (+1)</span>
          <SkipForward size={12} strokeWidth={1.8} aria-hidden="true" />
        </button>
      </div>

      <div className="replay-speed-group" role="group" aria-label="回放倍速">
        {([1, 2, 4] as const).map((spd) => (
          <button
            key={spd}
            type="button"
            className={`replay-speed-pill tabular ${replaySpeed === spd ? "is-active" : ""}`}
            aria-pressed={replaySpeed === spd}
            title={`回放速度 ${spd}×`}
            onClick={() => setReplaySpeed(spd)}
          >
            {spd}×
          </button>
        ))}
      </div>

      <input
        type="range"
        className="replay-slider replay-slider-fluid"
        aria-label="回放时间游标"
        min={minReplayIdx}
        max={replayMaxIdx}
        value={clampedReplayIdx}
        style={{ "--slider-pct": replaySliderPct } as React.CSSProperties}
        disabled={timelineTimestamps.length <= 1}
        onChange={(e) => {
          setReplayPlaying(false);
          const idx = Number(e.target.value);
          const ts = timelineTimestamps[idx];
          if (ts) replay.setReplayCutoffUtc(ts, true);
        }}
      />

      <span className="replay-time tabular" title={replay.replayCutoffUtc || ""}>
        {fmtUtcShort(replay.replayCutoffUtc)}
      </span>

      <button
        type="button"
        className="ghost-btn"
        onClick={() => {
          setReplayPlaying(false);
          replay.exitReplay(true);
        }}
      >
        退出
      </button>
    </div>
  );
}
