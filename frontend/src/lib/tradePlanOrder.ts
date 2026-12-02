/**
 * Pure helper resolving order side & button copy for TradePlanModal (UX-01).
 * Extracted to pure TS for direct Vitest unit coverage without JSX compilation.
 */
export type NormalizedOrderSide = "BUY" | "SELL";

export interface TradePlanOrderMeta {
  side: NormalizedOrderSide;
  isSell: boolean;
  confirmLabel: string;
  actionWord: string;
  requiresCashCheck: boolean;
}

export function resolveTradePlanOrderMeta(
  rawSide?: string | null,
): TradePlanOrderMeta {
  const norm = String(rawSide || "BUY").trim().toUpperCase();
  const isSell = norm === "SELL" || norm === "REDUCE" || norm === "EXIT";
  return isSell
    ? {
        side: "SELL",
        isSell: true,
        confirmLabel: "确认模拟卖出",
        actionWord: "模拟卖出",
        requiresCashCheck: false,
      }
    : {
        side: "BUY",
        isSell: false,
        confirmLabel: "确认模拟买入",
        actionWord: "模拟买入",
        requiresCashCheck: true,
      };
}
