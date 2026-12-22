import type { MarketColorConvention, ThemeMode } from "@/lib/workbenchContext";
import type { ChartPalette } from "./chartTypes";

/**
 * Pure theme + US/CN polarity color palette matching globals.css Apple tokens.
 */
export function resolveChartPalette(
  theme: ThemeMode,
  marketColors: MarketColorConvention,
): ChartPalette {
  const isDark = theme === "dark";
  const pos = isDark ? "#22C55E" : "#15803D";
  const neg = isDark ? "#FB7185" : "#DC2626";
  const posVol = isDark ? "rgba(34, 197, 94, 0.24)" : "rgba(21, 128, 61, 0.22)";
  const negVol = isDark ? "rgba(251, 113, 133, 0.25)" : "rgba(220, 38, 38, 0.22)";

  const up = marketColors === "cn" ? neg : pos;
  const down = marketColors === "cn" ? pos : neg;
  const upVol = marketColors === "cn" ? negVol : posVol;
  const downVol = marketColors === "cn" ? posVol : negVol;

  return {
    background: isDark ? "#111318" : "#FFFFFF",
    text: isDark ? "#7C879B" : "#71717A",
    grid: isDark ? "rgba(255, 255, 255, 0.048)" : "rgba(0, 0, 0, 0.038)",
    border: isDark ? "rgba(255, 255, 255, 0.09)" : "rgba(0, 0, 0, 0.075)",
    crosshair: isDark ? "rgba(244, 246, 250, 0.34)" : "rgba(17, 19, 24, 0.28)",
    crosshairLabelBg: isDark ? "#1C2331" : "#1F2430",
    up,
    down,
    upVol,
    downVol,
    ema20: isDark ? "#38BDF8" : "#0071E3",
    sma60: isDark ? "#C084FC" : "#9333EA",
    avwap: isDark ? "#F59E0B" : "#B45309",
    vpoc: isDark ? "#F59E0B" : "#B45309",
    vpBar: isDark ? "rgba(148, 163, 184, 0.14)" : "rgba(113, 113, 122, 0.12)",
    vpValueArea: isDark ? "rgba(56, 189, 248, 0.22)" : "rgba(0, 113, 227, 0.17)",
    vpPoc: isDark ? "rgba(245, 158, 11, 0.42)" : "rgba(180, 83, 9, 0.36)",
    drawingLine: isDark ? "#A5B4FC" : "#4338CA",
    entry: isDark ? "#0A84FF" : "#0071E3",
    stop: neg,
    target: pos,
  };
}

export function resolveRuntimeChartBg(theme: ThemeMode, fallback: string): string {
  if (typeof window === "undefined" || typeof document === "undefined") return fallback;
  const cssBg = window.getComputedStyle(document.documentElement).getPropertyValue("--chart-bg").trim();
  if (cssBg) return cssBg;
  return theme === "dark" ? "#0B0F17" : fallback;
}
