import type { Config } from "tailwindcss";
import tailwindcssAnimate from "tailwindcss-animate";

const withAlpha = (rgbVar: string, defaultAlpha = "1"): string =>
  (({ opacityValue }: { opacityValue?: string }) =>
    opacityValue !== undefined
      ? `rgb(var(${rgbVar}) / ${opacityValue})`
      : defaultAlpha === "1"
        ? `rgb(var(${rgbVar}))`
        : `rgb(var(${rgbVar}) / var(${rgbVar}-alpha, ${defaultAlpha}))`) as unknown as string;

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/features/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/lib/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        // Glacier Glass <-> Glacier Dark Polar-Midnight CSS variable tokens
        canvas: withAlpha("--qp-canvas-rgb"),
        canvasDeep: withAlpha("--qp-canvas-deep-rgb"),
        iceGlow: withAlpha("--qp-ice-glow-rgb"),
        panel: withAlpha("--qp-panel-rgb", "0.78"),
        panelSolid: withAlpha("--qp-panel-solid-rgb"),
        panelDense: withAlpha("--qp-panel-dense-rgb", "0.90"),
        panelAlt: withAlpha("--qp-panel-alt-rgb", "0.78"),
        line: withAlpha("--qp-line-rgb", "0.16"),
        lineStrong: withAlpha("--qp-line-strong-rgb", "0.30"),
        // Ink hierarchy (WCAG AA >= 4.5:1 in both Light & Glacier Dark)
        ink: withAlpha("--qp-ink-rgb"),
        inkSoft: withAlpha("--qp-ink-soft-rgb"),
        muted: withAlpha("--qp-muted-rgb"),
        mutedSoft: withAlpha("--qp-muted-soft-rgb"),
        // Glacier primary blue + ice cyan accent (zero purple on dark)
        accent: withAlpha("--qp-accent-rgb"),
        accentStrong: withAlpha("--qp-accent-strong-rgb"),
        accentSoft: withAlpha("--qp-accent-soft-rgb"),
        accentCyan: withAlpha("--qp-accent-cyan-rgb"),
        accentCyanSoft: withAlpha("--qp-accent-cyan-soft-rgb"),
        // System health & risk semantics (green = healthy/safe, red = error/stop)
        positive: withAlpha("--qp-positive-rgb"),
        positiveSoft: withAlpha("--qp-positive-soft-rgb"),
        negative: withAlpha("--qp-negative-rgb"),
        negativeSoft: withAlpha("--qp-negative-soft-rgb"),
        caution: withAlpha("--qp-caution-rgb"),
        cautionSoft: withAlpha("--qp-caution-soft-rgb"),
        // Market quote movement semantics (CN Red-Up/Green-Down default, switchable to US Green-Up)
        up: withAlpha("--qp-up-rgb"),
        upSoft: withAlpha("--qp-up-soft-rgb"),
        down: withAlpha("--qp-down-rgb"),
        downSoft: withAlpha("--qp-down-soft-rgb"),
        // 涨跌语义文字色阶（落在 upSoft/downSoft 浅底上时用它，底色与语义不变）
        upInk: withAlpha("--qp-up-ink-rgb"),
        downInk: withAlpha("--qp-down-ink-rgb"),
        // 落在实心语义底 / 品牌蓝底上的前景色（浅色=白，深色=深夜蓝墨色）
        onSolid: withAlpha("--qp-on-solid-rgb"),
        onAccent: withAlpha("--qp-on-accent-rgb"),
        // 图表图例文字色阶（与线条同色相、满足 AA 对比度）
        chartAmber: withAlpha("--qp-chart-amber-rgb"),
        chartBlue: withAlpha("--qp-chart-blue-rgb"),
        chartViolet: withAlpha("--qp-chart-violet-rgb"),
        chartGreen: withAlpha("--qp-chart-green-rgb"),
        // Legacy aliases harmonized to CSS variables
        background: withAlpha("--qp-canvas-rgb"),
        surface: withAlpha("--qp-panel-rgb", "0.78"),
        surfaceLight: withAlpha("--qp-panel-alt-rgb", "0.86"),
        borderDark: withAlpha("--qp-line-rgb", "0.18"),
        bullish: withAlpha("--qp-up-rgb"),
        bearish: withAlpha("--qp-down-rgb"),
        warning: withAlpha("--qp-caution-rgb"),
        // Frosted navigation tokens
        navBase: withAlpha("--qp-nav-base-rgb"),
        navHover: "var(--qp-nav-hover)",
        // Focus ring
        focus: withAlpha("--qp-focus-rgb"),
      },
      fontFamily: {
        sans: [
          "var(--font-inter)",
          "Inter",
          "-apple-system",
          "BlinkMacSystemFont",
          "PingFang SC",
          "Hiragino Sans GB",
          "Microsoft YaHei",
          "Noto Sans SC",
          "sans-serif",
        ],
        mono: [
          "var(--font-inter)",
          "ui-monospace",
          "SFMono-Regular",
          "Consolas",
          "Menlo",
          "monospace",
        ],
      },
      fontSize: {
        nano: ["12px", { lineHeight: "17px" }],
        micro: ["12.5px", { lineHeight: "18px" }],
        label: ["13.5px", { lineHeight: "20px" }],
        body: ["14.5px", { lineHeight: "22px" }],
        lead: ["16px", { lineHeight: "24px" }],
        h3: ["17.5px", { lineHeight: "25px" }],
        h2: ["22px", { lineHeight: "30px" }],
        h1: ["26px", { lineHeight: "35px" }],
        metric: ["30px", { lineHeight: "36px" }],
      },
      borderRadius: {
        card: "12px",
        subcard: "10px",
        control: "8px",
        pill: "9999px",
      },
      boxShadow: {
        card: "var(--qp-shadow-card)",
        subcard: "var(--qp-shadow-subcard)",
        raised: "var(--qp-shadow-raised)",
        cta: "0 6px 18px rgba(36, 116, 233, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.36)",
      },
      ringColor: {
        focus: withAlpha("--qp-focus-rgb"),
      },
      transitionTimingFunction: {
        spring: "cubic-bezier(0.22, 1.08, 0.36, 1)",
        "out-expo": "cubic-bezier(0.16, 1, 0.3, 1)",
        "in-out-apple": "cubic-bezier(0.4, 0, 0.2, 1)",
        snappy: "cubic-bezier(0.2, 0.9, 0.3, 1)",
      },
      transitionDuration: {
        instant: "120ms",
        fast: "180ms",
        normal: "240ms",
        gentle: "320ms",
        data: "520ms",
      },
      keyframes: {
        "qp-fade-up": {
          "0%": { opacity: "0", transform: "translate3d(0, 6px, 0)" },
          "100%": { opacity: "1", transform: "translate3d(0, 0, 0)" },
        },
        "qp-shake": {
          "0%, 100%": { transform: "translate3d(0, 0, 0)" },
          "22%": { transform: "translate3d(-4px, 0, 0)" },
          "48%": { transform: "translate3d(3.5px, 0, 0)" },
          "74%": { transform: "translate3d(-2px, 0, 0)" },
        },
        "qp-check-pop": {
          "0%": { opacity: "0", transform: "scale(0.65)" },
          "100%": { opacity: "1", transform: "scale(1)" },
        },
        "qp-badge-pop": {
          "0%": { opacity: "0", transform: "scale(0.72)" },
          "100%": { opacity: "1", transform: "scale(1)" },
        },
      },
      animation: {
        "qp-fade-up": "qp-fade-up 220ms cubic-bezier(0.16, 1, 0.3, 1) backwards",
        "qp-shake": "qp-shake 280ms cubic-bezier(0.2, 0.9, 0.3, 1) backwards",
        "qp-check-pop": "qp-check-pop 220ms cubic-bezier(0.22, 1.08, 0.36, 1) backwards",
        "qp-badge-pop": "qp-badge-pop 220ms cubic-bezier(0.22, 1.08, 0.36, 1) backwards",
      },
    },
  },
  plugins: [tailwindcssAnimate],
};

export default config;
