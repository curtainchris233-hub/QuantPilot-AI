import type { CandlestickData, HistogramData, LineData, UTCTimestamp } from "lightweight-charts";
import type { V2ResearchBar, V2ResearchIndicators } from "@/lib/apiV2";
import type { MarketColorConvention, ThemeMode } from "@/lib/workbenchContext";

export interface ChartPriceLevels {
  readonly entry?: number | null;
  readonly stop?: number | null;
  readonly target?: number | null;
  readonly vpoc?: number | null;
}

export type PlanPickRole = "entry" | "stop" | "target";
export type ChartDrawMode = "none" | "hline" | "trendline";

export interface ChartHorizontalDrawing {
  readonly id: string;
  readonly kind: "hline";
  readonly price: number;
  readonly createdAtUtc: string;
}

export interface ChartTrendlineDrawing {
  readonly id: string;
  readonly kind: "trendline";
  readonly p1: { readonly timeSec: number; readonly price: number };
  readonly p2: { readonly timeSec: number; readonly price: number };
  readonly createdAtUtc: string;
}

export type ChartDrawingItem = ChartHorizontalDrawing | ChartTrendlineDrawing;

export interface VolumeProfileBucket {
  readonly index: number;
  readonly priceLow: number;
  readonly priceHigh: number;
  readonly priceMid: number;
  readonly volume: number;
  readonly ratio: number;
  readonly inValueArea: boolean;
  readonly isPoc: boolean;
}

export interface BarVolumeProfileResult {
  readonly approximationTag: "BAR_APPROXIMATION";
  readonly minLow: number | null;
  readonly maxHigh: number | null;
  readonly totalVolume: number;
  readonly pocPrice: number | null;
  readonly pocBucketIndex: number | null;
  readonly vah: number | null;
  readonly val: number | null;
  readonly buckets: readonly VolumeProfileBucket[];
}

export interface ChartHudSnapshot {
  readonly timeSec: number;
  readonly dateLabel: string;
  readonly open: number;
  readonly high: number;
  readonly low: number;
  readonly close: number;
  readonly changePct: number | null;
  readonly volume: number;
  readonly ema20: number | null;
  readonly sma60: number | null;
  readonly rsi14: number | null;
  readonly atr14: number | null;
  readonly availableAtUtc: string | null;
}

export interface ChartPalette {
  readonly background: string;
  readonly text: string;
  readonly grid: string;
  readonly border: string;
  readonly crosshair: string;
  readonly crosshairLabelBg: string;
  readonly up: string;
  readonly down: string;
  readonly upVol: string;
  readonly downVol: string;
  readonly ema20: string;
  readonly sma60: string;
  readonly avwap: string;
  readonly vpoc: string;
  readonly vpBar: string;
  readonly vpValueArea: string;
  readonly vpPoc: string;
  readonly drawingLine: string;
  readonly entry: string;
  readonly stop: string;
  readonly target: string;
}

export interface PreparedChartDataset {
  readonly bars: V2ResearchBar[];
  readonly times: number[];
  readonly candles: CandlestickData<UTCTimestamp>[];
  readonly volumes: HistogramData<UTCTimestamp>[];
  readonly ema20Line: LineData<UTCTimestamp>[];
  readonly sma60Line: LineData<UTCTimestamp>[];
  readonly hudByTime: Map<number, ChartHudSnapshot>;
  readonly latestHud: ChartHudSnapshot | null;
  readonly vpocPrice: number | null;
  readonly firstTime: number | null;
  readonly lastTime: number | null;
}

export interface QuantChartEngineProps {
  readonly symbol: string;
  readonly currencySymbol: string;
  readonly primaryTf: string;
  readonly primaryBars: readonly V2ResearchBar[];
  readonly primaryIndicators?: V2ResearchIndicators | null;
  readonly splitMode: boolean;
  readonly secondaryTf?: string;
  readonly secondaryBars?: readonly V2ResearchBar[];
  readonly secondaryIndicators?: V2ResearchIndicators | null;
  readonly theme: ThemeMode;
  readonly marketColors: MarketColorConvention;
  readonly replayCutoffUtc?: string | null;
  readonly priceLevels?: ChartPriceLevels;
  readonly isLoading?: boolean;
  readonly unavailableReason?: string | null;
  readonly onCrosshairTimeChange?: (tsUtc: string | null) => void;
  readonly externalCrosshairTsUtc?: string | null;
  readonly onRequestBackfill?: (tf: string) => void;
  readonly activePlanPickRole?: PlanPickRole | null;
  readonly onPickPlanLevel?: (role: PlanPickRole, price: number) => void;
}
