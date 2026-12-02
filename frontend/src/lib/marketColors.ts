export type ThemeMode = "light" | "dark";
export type ClarityMode = "glass" | "crisp";
export type MarketColorScheme = "cn" | "us";

export type MarketColorPalette = {
  /** Hex color for rising prices / positive returns */
  up: string;
  /** Hex color for falling prices / negative returns */
  down: string;
  /** Soft fill hex for rising badges/zones */
  upSoft: string;
  /** Soft fill hex for falling badges/zones */
  downSoft: string;
  /** Semi-transparent RGBA for rising volume/area fills */
  upAlpha: string;
  /** Semi-transparent RGBA for falling volume/area fills */
  downAlpha: string;
};

/**
 * Resolves hex & alpha colors for price movement (distinct from green/red system health status).
 * Defaults to CN convention (Red-Up / Green-Down) with instant toggle to US convention (Green-Up / Red-Down).
 */
export function resolveMarketColorPalette(
  theme: ThemeMode,
  scheme: MarketColorScheme,
): MarketColorPalette {
  const isDark = theme === "dark";
  const red = isDark
    ? { hex: "#F45C70", soft: "#401622", alpha: "rgba(244, 92, 112, 0.34)" }
    : { hex: "#CF304A", soft: "#FDECEF", alpha: "rgba(207, 48, 74, 0.28)" };
  const green = isDark
    ? { hex: "#2CD488", soft: "#0E3628", alpha: "rgba(44, 212, 136, 0.32)" }
    : { hex: "#13834F", soft: "#DFF5EA", alpha: "rgba(19, 131, 79, 0.26)" };
  const up = scheme === "cn" ? red : green;
  const down = scheme === "cn" ? green : red;
  return {
    up: up.hex,
    down: down.hex,
    upSoft: up.soft,
    downSoft: down.soft,
    upAlpha: up.alpha,
    downAlpha: down.alpha,
  };
}
