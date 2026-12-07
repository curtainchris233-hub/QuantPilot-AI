export type ThemeMode = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";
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
  /**
   * 涨/跌语义的「文字」色阶：只用在 upSoft/downSoft 浅底上的文字。
   * 与 up/down 同色相、更深一档，保证 AA 4.5:1（语义与浅底色都不变）。
   */
  upInk: string;
  downInk: string;
  /** 落在实心语义底（up/down 本身当背景）上的前景色。 */
  onSolid: string;
  /** Semi-transparent RGBA for rising volume/area fills */
  upAlpha: string;
  /** Semi-transparent RGBA for falling volume/area fills */
  downAlpha: string;
};

/** 把 #RRGGBB 转成 rgba()，用于「同一浅底色 + 不同透明度」表达强弱，替代父元素整体 opacity。 */
export function withAlphaHex(hex: string, alpha: number): string {
  const raw = hex.replace("#", "");
  const full =
    raw.length === 3
      ? raw
          .split("")
          .map((c) => `${c}${c}`)
          .join("")
      : raw;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  const a = Math.max(0, Math.min(1, alpha));
  return `rgba(${r}, ${g}, ${b}, ${a.toFixed(3)})`;
}

/**
 * Resolves hex & alpha colors for price movement (distinct from green/red system health status).
 * Defaults to CN convention (Red-Up / Green-Down) with instant toggle to US convention (Green-Up / Red-Down).
 */
export function resolveMarketColorPalette(
  theme: ThemeMode,
  scheme: MarketColorScheme,
): MarketColorPalette {
  const isDark =
    theme === "dark" ||
    (theme === "system" &&
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  const red = isDark
    ? { hex: "#F45C70", soft: "#401622", ink: "#F45C70", alpha: "rgba(244, 92, 112, 0.34)" }
    : { hex: "#CF304A", soft: "#FDECEF", ink: "#C02A42", alpha: "rgba(207, 48, 74, 0.28)" };
  const green = isDark
    ? { hex: "#2CD488", soft: "#0E3628", ink: "#2CD488", alpha: "rgba(44, 212, 136, 0.32)" }
    : { hex: "#13834F", soft: "#DFF5EA", ink: "#0F7647", alpha: "rgba(19, 131, 79, 0.26)" };
  const up = scheme === "cn" ? red : green;
  const down = scheme === "cn" ? green : red;
  return {
    up: up.hex,
    down: down.hex,
    upSoft: up.soft,
    downSoft: down.soft,
    upInk: up.ink,
    downInk: down.ink,
    // 实心底：浅色主题用白字，深色主题语义色本身是亮色，前景改深夜蓝墨色。
    onSolid: isDark ? "#08111E" : "#FFFFFF",
    upAlpha: up.alpha,
    downAlpha: down.alpha,
  };
}
