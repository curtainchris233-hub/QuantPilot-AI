import { useCallback, useEffect, useMemo, useState } from "react";
import type { ResearchTimeframe, ReplayBarrierContextValue } from "@/lib/ReplayBarrierContext";
import { type ReplayPlaybackSpeed, computeReplayTickIntervalMs } from "./replay";

export function useReplayPlayback(
  replay: ReplayBarrierContextValue,
  primaryTf: ResearchTimeframe,
  timelineTimestamps: string[],
) {
  // Bar Replay Autoplay state (strictly drives ReplayBarrierContext.setReplayCutoffUtc)
  const [replayPlaying, setReplayPlaying] = useState<boolean>(false);
  const [replaySpeed, setReplaySpeed] = useState<ReplayPlaybackSpeed>(1);

  // Auto-pause Bar Replay when exiting Replay Mode or switching timeframe
  useEffect(() => {
    if (!replay.replayActive) {
      setReplayPlaying(false);
    }
  }, [replay.replayActive, primaryTf]);

  // Replay slider current index
  const minReplayIdx = timelineTimestamps.length > 25 ? 20 : 0;
  const replayIndex = useMemo(() => {
    if (!timelineTimestamps.length) return 0;
    if (!replay.replayCutoffUtc) return timelineTimestamps.length - 1;
    const exact = timelineTimestamps.indexOf(replay.replayCutoffUtc);
    if (exact >= 0) return exact;
    const nextIdx = timelineTimestamps.findIndex((ts) => ts > replay.replayCutoffUtc!);
    if (nextIdx === -1) return timelineTimestamps.length - 1;
    return Math.max(minReplayIdx, nextIdx - 1);
  }, [timelineTimestamps, replay.replayCutoffUtc, minReplayIdx]);

  const replayMaxIdx = Math.max(minReplayIdx, timelineTimestamps.length - 1);
  const clampedReplayIdx = Math.max(minReplayIdx, Math.min(replayIndex, replayMaxIdx));
  const replaySliderPct =
    replayMaxIdx > minReplayIdx
      ? `${(((clampedReplayIdx - minReplayIdx) / (replayMaxIdx - minReplayIdx)) * 100).toFixed(1)}%`
      : "100%";

  // Causal Bar Replay Autoplay timer — strictly advances replayCutoffUtc through ReplayBarrierContext
  useEffect(() => {
    if (!replay.replayActive || !replayPlaying || timelineTimestamps.length <= 1) return;
    if (clampedReplayIdx >= replayMaxIdx) {
      setReplayPlaying(false);
      return;
    }
    const tickMs = computeReplayTickIntervalMs(replaySpeed);
    const timer = window.setTimeout(() => {
      const nextIdx = clampedReplayIdx + 1;
      const nextTs = timelineTimestamps[nextIdx];
      if (nextTs) {
        replay.setReplayCutoffUtc(nextTs, true);
      }
      if (nextIdx >= replayMaxIdx) {
        setReplayPlaying(false);
      }
    }, tickMs);
    return () => window.clearTimeout(timer);
  }, [
    replay.replayActive,
    replayPlaying,
    replaySpeed,
    clampedReplayIdx,
    replayMaxIdx,
    timelineTimestamps,
    replay.setReplayCutoffUtc,
  ]);

  const handleToggleReplayPlay = useCallback(() => {
    if (!replay.replayActive || timelineTimestamps.length <= 1) return;
    if (replayPlaying) {
      setReplayPlaying(false);
      return;
    }
    // If already at the final bar, rewind ~16 bars before starting playback
    if (clampedReplayIdx >= replayMaxIdx) {
      const startIdx = Math.max(minReplayIdx, replayMaxIdx - 16);
      const startTs = timelineTimestamps[startIdx];
      if (startTs) replay.setReplayCutoffUtc(startTs, true);
    }
    setReplayPlaying(true);
  }, [
    replay.replayActive,
    replayPlaying,
    clampedReplayIdx,
    replayMaxIdx,
    minReplayIdx,
    timelineTimestamps,
    replay.setReplayCutoffUtc,
  ]);

  return {
    replayPlaying,
    setReplayPlaying,
    replaySpeed,
    setReplaySpeed,
    minReplayIdx,
    replayMaxIdx,
    clampedReplayIdx,
    replaySliderPct,
    handleToggleReplayPlay,
  };
}
