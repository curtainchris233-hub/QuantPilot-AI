import { extractBarAvailableAtUtc } from "@/components/QuantChartEngine";
import type { V2ResearchBar } from "@/lib/apiV2";

export interface HistoricalAnchorItem {
  readonly id: string;
  readonly dateLabel: string;
  readonly availableAtUtc: string;
  readonly price: number;
  readonly kind: string;
  readonly detail: string;
}

export type ReplayPlaybackSpeed = 1 | 2 | 4;

/**
 * Pure replay autoplay tick cadence in milliseconds (`1x=900ms`, `2x=450ms`, `4x=225ms`).
 */
export function computeReplayTickIntervalMs(speed: ReplayPlaybackSpeed): number {
  if (speed === 4) return 225;
  if (speed === 2) return 450;
  return 900;
}

/**
 * Parse replay query parameters (`replay_cutoff_utc`, `replay`, `cutoff`) cleanly.
 */
export function parseReplayQueryParam(query: Readonly<Record<string, string>>): {
  readonly action: "none" | "toggle" | "enter_default" | "set_cutoff";
  readonly cutoffUtc: string | null;
} {
  if (query.replay_cutoff_utc && query.replay_cutoff_utc.trim()) {
    return { action: "set_cutoff", cutoffUtc: query.replay_cutoff_utc.trim() };
  }
  const raw = (query.replay || query.cutoff || query.cutoff_ts || "").trim();
  if (!raw) return { action: "none", cutoffUtc: null };
  const lower = raw.toLowerCase();
  if (lower === "toggle") return { action: "toggle", cutoffUtc: null };
  if (lower === "true" || lower === "1" || lower === "on") {
    return { action: "enter_default", cutoffUtc: null };
  }
  if (/^\d{4}-\d{2}-\d{2}/.test(raw)) {
    const normalized = /^\d{4}-\d{2}-\d{2}$/.test(raw) ? `${raw}T23:59:59Z` : raw;
    return { action: "set_cutoff", cutoffUtc: normalized };
  }
  return { action: "none", cutoffUtc: null };
}

/**
 * Derive real historical causal anchors strictly from the symbol's closed bars (zero fake events).
 */
export function deriveHistoricalAnchors(
  bars: readonly V2ResearchBar[],
  rsi14Series: readonly (number | null)[] | undefined,
  maxAnchors = 5,
): HistoricalAnchorItem[] {
  if (bars.length < 22) return [];
  const candidates: HistoricalAnchorItem[] = [];
  const usedDates = new Set<string>();

  for (let i = bars.length - 1; i >= 20 && candidates.length < maxAnchors; i -= 1) {
    const b = bars[i];
    const avail = extractBarAvailableAtUtc(b);
    if (!avail) continue;
    const dateLabel = (typeof b.date === "string" && b.date.slice(0, 10)) || avail.slice(0, 10);
    if (usedDates.has(dateLabel)) continue;

    let priorHigh = -Infinity;
    for (let j = i - 20; j < i; j += 1) {
      if (bars[j].high > priorHigh) priorHigh = bars[j].high;
    }

    const rsi = rsi14Series && i < rsi14Series.length ? rsi14Series[i] : null;

    if (b.close > priorHigh && Number.isFinite(priorHigh)) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-brk-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "20日高点突破",
        detail: `收盘 ${b.close.toFixed(2)} 突破前 20 根高点 ${priorHigh.toFixed(2)}`,
      });
      continue;
    }

    if (typeof rsi === "number" && Number.isFinite(rsi) && rsi <= 34) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-rsi-low-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "Wilder RSI 低位",
        detail: `Wilder RSI(14) = ${rsi.toFixed(1)}，收盘 ${b.close.toFixed(2)}`,
      });
      continue;
    }

    if (typeof rsi === "number" && Number.isFinite(rsi) && rsi >= 72) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-rsi-hi-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "Wilder RSI 高位",
        detail: `Wilder RSI(14) = ${rsi.toFixed(1)}，收盘 ${b.close.toFixed(2)}`,
      });
    }
  }

  return candidates;
}
