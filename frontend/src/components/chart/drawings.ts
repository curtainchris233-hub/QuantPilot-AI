import type { ChartDrawingItem } from "./chartTypes";
import { isFiniteNum } from "./chartDataset";

export const CHART_DRAWINGS_STORAGE_KEY = "qp_chart_drawings_v2";

export function loadSymbolDrawings(symbol: string): ChartDrawingItem[] {
  if (typeof window === "undefined" || !window.localStorage) return [];
  const key = symbol.trim().toUpperCase();
  if (!key) return [];
  try {
    const raw = window.localStorage.getItem(CHART_DRAWINGS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const list = parsed?.[key];
    if (!Array.isArray(list)) return [];
    return list.filter((item): item is ChartDrawingItem => {
      if (!item || typeof item !== "object") return false;
      const obj = item as Record<string, unknown>;
      if (obj.kind === "hline") {
        return typeof obj.id === "string" && isFiniteNum(obj.price) && obj.price > 0;
      }
      if (obj.kind === "trendline") {
        const p1 = obj.p1 as Record<string, unknown> | undefined;
        const p2 = obj.p2 as Record<string, unknown> | undefined;
        return (
          typeof obj.id === "string" &&
          Boolean(p1) &&
          Boolean(p2) &&
          isFiniteNum(p1?.timeSec) &&
          isFiniteNum(p1?.price) &&
          isFiniteNum(p2?.timeSec) &&
          isFiniteNum(p2?.price) &&
          p1.timeSec !== p2.timeSec
        );
      }
      return false;
    });
  } catch {
    return [];
  }
}

export function saveSymbolDrawings(symbol: string, drawings: readonly ChartDrawingItem[]): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  const key = symbol.trim().toUpperCase();
  if (!key) return;
  try {
    const raw = window.localStorage.getItem(CHART_DRAWINGS_STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, ChartDrawingItem[]>) : {};
    const store = parsed && typeof parsed === "object" ? parsed : {};
    if (drawings.length === 0) {
      delete store[key];
    } else {
      store[key] = drawings.slice(-40);
    }
    window.localStorage.setItem(CHART_DRAWINGS_STORAGE_KEY, JSON.stringify(store));
  } catch {
    // Ignore storage quota errors
  }
}
