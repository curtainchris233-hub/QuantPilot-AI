/**
 * Pure windowed-chart slicing, incremental bar update detection, and
 * 10,000-bar historical pan lazy-loading helpers for CandlestickChart & ChanlunChart (F15).
 */

export const ACTIVE_VIEWPORT_BARS = 2000;
export const MAX_HISTORY_BARS = 10000;
export const PAN_EXPAND_CHUNK_BARS = 1000;
export const LEFT_PAN_TRIGGER_THRESHOLD = 25;

export type WindowSliceResult<T> = {
  visibleBars: T[];
  windowStartIndex: number;
  windowEndIndex: number;
  totalAvailable: number;
  hasOlderHistory: boolean;
  maxHistoryLimit: number;
};

/**
 * Slices the active chart viewport window (default 2,000 bars) from an ordered
 * historical series (capped up to 10,000 bars when expanded via left-pan lazy load)
 * without downsampling or dropping OHLCV extremes within the active window.
 */
export function sliceActiveChartWindow<T>(
  bars: readonly T[],
  requestedWindowSize: number = ACTIVE_VIEWPORT_BARS,
  maxHistoryBars: number = MAX_HISTORY_BARS,
): WindowSliceResult<T> {
  const totalAvailable = bars.length;
  if (totalAvailable === 0) {
    return {
      visibleBars: [],
      windowStartIndex: 0,
      windowEndIndex: 0,
      totalAvailable: 0,
      hasOlderHistory: false,
      maxHistoryLimit: maxHistoryBars,
    };
  }
  const cappedWindow = Math.max(
    1,
    Math.min(Math.floor(requestedWindowSize), maxHistoryBars, totalAvailable),
  );
  const windowStartIndex = Math.max(0, totalAvailable - cappedWindow);
  const visibleBars = bars.slice(windowStartIndex, totalAvailable);
  return {
    visibleBars,
    windowStartIndex,
    windowEndIndex: totalAvailable,
    totalAvailable,
    hasOlderHistory: windowStartIndex > 0 && cappedWindow < maxHistoryBars,
    maxHistoryLimit: maxHistoryBars,
  };
}

export function computeNextExpandedWindowSize(
  currentWindowSize: number,
  totalAvailable: number,
  chunkSize: number = PAN_EXPAND_CHUNK_BARS,
  maxHistoryBars: number = MAX_HISTORY_BARS,
): number {
  const ceiling = Math.min(totalAvailable, maxHistoryBars);
  if (currentWindowSize >= ceiling) return ceiling;
  return Math.min(ceiling, currentWindowSize + chunkSize);
}

export type IncrementalDiffResult =
  | { mode: "reset" }
  | { mode: "noop" }
  | { mode: "update_tail"; tailIndex: number };

/**
 * Determines whether a new bars array can be applied via incremental `series.update(...)`
 * on the tail bar (same prefix, length identical or +1) instead of full `series.setData(...)`.
 */
export function classifyBarSeriesDiff<
  T extends { open: number; high: number; low: number; close: number; volume?: number },
>(
  prevBars: readonly T[],
  nextBars: readonly T[],
  getKey: (bar: T) => string,
): IncrementalDiffResult {
  if (prevBars.length === 0 || nextBars.length === 0) return { mode: "reset" };
  const prevLen = prevBars.length;
  const nextLen = nextBars.length;
  if (nextLen !== prevLen && nextLen !== prevLen + 1) return { mode: "reset" };

  // Verify the anchor start & penultimate/prior tail keys match so symbol or full reload always resets
  if (getKey(prevBars[0]) !== getKey(nextBars[0])) return { mode: "reset" };
  if (prevLen >= 2 && getKey(prevBars[prevLen - 2]) !== getKey(nextBars[prevLen - 2])) {
    return { mode: "reset" };
  }

  if (nextLen === prevLen) {
    const prevLast = prevBars[prevLen - 1];
    const nextLast = nextBars[nextLen - 1];
    if (getKey(prevLast) !== getKey(nextLast)) return { mode: "reset" };
    if (
      prevLast.open === nextLast.open &&
      prevLast.high === nextLast.high &&
      prevLast.low === nextLast.low &&
      prevLast.close === nextLast.close &&
      (prevLast.volume ?? 0) === (nextLast.volume ?? 0)
    ) {
      return { mode: "noop" };
    }
    return { mode: "update_tail", tailIndex: nextLen - 1 };
  }

  // nextLen === prevLen + 1: verify previous tail key is preserved and new tail is strictly appended
  if (getKey(prevBars[prevLen - 1]) !== getKey(nextBars[prevLen - 1])) {
    return { mode: "reset" };
  }
  return { mode: "update_tail", tailIndex: nextLen - 1 };
}
