import type { V2ResearchBar } from "@/lib/apiV2";
import type { VolumeProfileBucket, BarVolumeProfileResult } from "./chartTypes";
import { isFiniteNum } from "./chartDataset";

/**
 * Pure strictly-causal Anchored VWAP series:
 * Computes `sum(typicalPrice * volume) / sum(volume)` from `anchorIndex` forward
 * where `typicalPrice = (high + low + close) / 3`.
 * Returns `null` before `anchorIndex` and skips non-finite / zero-volume bars safely.
 * Appending future bars NEVER alters earlier output values.
 */
export function computeAnchoredVwapSeries(
  bars: readonly V2ResearchBar[],
  anchorIndex: number,
): Array<number | null> {
  const n = bars.length;
  if (n === 0) return [];
  const out = new Array<number | null>(n).fill(null);
  if (!Number.isFinite(anchorIndex)) return out;
  const start = Math.max(0, Math.floor(anchorIndex));
  if (start >= n) return out;

  let cumPriceVol = 0;
  let cumVol = 0;
  for (let i = start; i < n; i += 1) {
    const b = bars[i];
    if (b && isFiniteNum(b.high) && isFiniteNum(b.low) && isFiniteNum(b.close)) {
      const vol = isFiniteNum(b.volume) && b.volume > 0 ? b.volume : 0;
      if (vol > 0) {
        const typicalPrice = (b.high + b.low + b.close) / 3;
        if (Number.isFinite(typicalPrice)) {
          cumPriceVol += typicalPrice * vol;
          cumVol += vol;
        }
      }
    }
    out[i] = cumVol > 0 ? cumPriceVol / cumVol : null;
  }
  return out;
}

/**
 * Pure causal OHLCV Bar-Approximation Volume Profile across `[minLow, maxHigh]`.
 * Explicitly tagged `approximationTag: "BAR_APPROXIMATION"` (never claims tick/L2 orderflow).
 * Computes normalized bucket ratios, POC price, and 70% Value Area (`VAH` / `VAL`).
 */
export function computeBarVolumeProfile(
  bars: readonly V2ResearchBar[],
  bucketCount = 24,
): BarVolumeProfileResult {
  const count = Math.max(
    1,
    Math.min(200, Math.floor(Number.isFinite(bucketCount) ? bucketCount : 24)),
  );
  const empty: BarVolumeProfileResult = {
    approximationTag: "BAR_APPROXIMATION",
    minLow: null,
    maxHigh: null,
    totalVolume: 0,
    pocPrice: null,
    pocBucketIndex: null,
    vah: null,
    val: null,
    buckets: [],
  };

  const validBars: V2ResearchBar[] = [];
  let minLow = Infinity;
  let maxHigh = -Infinity;

  for (const b of bars) {
    if (!b || !isFiniteNum(b.high) || !isFiniteNum(b.low) || !isFiniteNum(b.close)) continue;
    const lo = Math.min(b.low, b.high);
    const hi = Math.max(b.low, b.high);
    if (lo < minLow) minLow = lo;
    if (hi > maxHigh) maxHigh = hi;
    validBars.push(b);
  }

  if (validBars.length === 0 || !Number.isFinite(minLow) || !Number.isFinite(maxHigh)) {
    return empty;
  }

  // Degenerate flat price range (all valid bars share the exact same price)
  if (maxHigh <= minLow) {
    let flatVol = 0;
    for (const b of validBars) {
      if (isFiniteNum(b.volume) && b.volume > 0) flatVol += b.volume;
    }
    if (flatVol <= 0) {
      return { ...empty, minLow, maxHigh };
    }
    const price = Number(minLow.toFixed(4));
    return {
      approximationTag: "BAR_APPROXIMATION",
      minLow,
      maxHigh,
      totalVolume: flatVol,
      pocPrice: price,
      pocBucketIndex: 0,
      vah: price,
      val: price,
      buckets: [
        {
          index: 0,
          priceLow: minLow,
          priceHigh: maxHigh,
          priceMid: price,
          volume: flatVol,
          ratio: 1,
          inValueArea: true,
          isPoc: true,
        },
      ],
    };
  }

  const step = (maxHigh - minLow) / count;
  const rawVolumes = new Array<number>(count).fill(0);

  for (const b of validBars) {
    const vol = isFiniteNum(b.volume) && b.volume > 0 ? b.volume : 0;
    if (vol <= 0) continue;
    const lo = Math.min(b.low, b.high);
    const hi = Math.max(b.low, b.high);

    if (hi > lo) {
      const startBin = Math.max(0, Math.min(count - 1, Math.floor((lo - minLow) / step)));
      const endBin = Math.max(0, Math.min(count - 1, Math.floor((hi - minLow) / step)));
      const span = hi - lo;
      for (let idx = startBin; idx <= endBin; idx += 1) {
        const bLow = minLow + idx * step;
        const bHigh = idx === count - 1 ? maxHigh : minLow + (idx + 1) * step;
        const overlap = Math.max(0, Math.min(hi, bHigh) - Math.max(lo, bLow));
        if (overlap > 0) {
          rawVolumes[idx] += vol * (overlap / span);
        }
      }
    } else {
      const idx = Math.max(0, Math.min(count - 1, Math.floor((b.close - minLow) / step)));
      rawVolumes[idx] += vol;
    }
  }

  let totalVolume = 0;
  let pocIdx = 0;
  let maxBucketVol = 0;
  for (let i = 0; i < count; i += 1) {
    totalVolume += rawVolumes[i];
    if (rawVolumes[i] > maxBucketVol) {
      maxBucketVol = rawVolumes[i];
      pocIdx = i;
    }
  }

  if (totalVolume <= 0 || maxBucketVol <= 0) {
    return { ...empty, minLow, maxHigh };
  }

  // Standard 70% Value Area expansion outward from POC
  const targetVol = totalVolume * 0.7;
  let vaLowIdx = pocIdx;
  let vaHighIdx = pocIdx;
  let accVol = rawVolumes[pocIdx];

  while (accVol < targetVol && (vaLowIdx > 0 || vaHighIdx < count - 1)) {
    const lowerCandidate = vaLowIdx > 0 ? rawVolumes[vaLowIdx - 1] : -1;
    const upperCandidate = vaHighIdx < count - 1 ? rawVolumes[vaHighIdx + 1] : -1;
    if (upperCandidate >= lowerCandidate && vaHighIdx < count - 1) {
      vaHighIdx += 1;
      accVol += rawVolumes[vaHighIdx];
    } else if (vaLowIdx > 0) {
      vaLowIdx -= 1;
      accVol += rawVolumes[vaLowIdx];
    } else {
      break;
    }
  }

  const pocPrice = Number((minLow + (pocIdx + 0.5) * step).toFixed(4));
  const val = Number((minLow + vaLowIdx * step).toFixed(4));
  const vah = Number((vaHighIdx === count - 1 ? maxHigh : minLow + (vaHighIdx + 1) * step).toFixed(4));

  const buckets: VolumeProfileBucket[] = rawVolumes.map((vol, index) => {
    const priceLow = minLow + index * step;
    const priceHigh = index === count - 1 ? maxHigh : minLow + (index + 1) * step;
    return {
      index,
      priceLow,
      priceHigh,
      priceMid: (priceLow + priceHigh) / 2,
      volume: vol,
      ratio: maxBucketVol > 0 ? vol / maxBucketVol : 0,
      inValueArea: index >= vaLowIdx && index <= vaHighIdx,
      isPoc: index === pocIdx,
    };
  });

  return {
    approximationTag: "BAR_APPROXIMATION",
    minLow,
    maxHigh,
    totalVolume,
    pocPrice,
    pocBucketIndex: pocIdx,
    vah,
    val,
    buckets,
  };
}
