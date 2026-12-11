import type { Config } from "tailwindcss";
import tailwindcssAnimate from "tailwindcss-animate";

/**
 * QuantPilot AI · Tailwind 令牌映射（S4-1）
 *
 * 本文件**只做键名 → CSS 变量的映射，不写任何色值**。
 * 唯一颜色真源是 `src/styles/globals.css` 的 `:root` / `html.dark` / `[data-clarity]`。
 * 依据：docs/design/approved/Apple改版方案.md §4.1。
 */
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
        // ── 中性骨架（浅色 #F5F5F7 / #FFF，深色 #0A0A0C / #1C1C1E） ──
        canvas: withAlpha("--qp-canvas-rgb"),
        canvasDeep: withAlpha("--qp-canvas-deep-rgb"),
        iceGlow: withAlpha("--qp-ice-glow-rgb"), // 兼容位（已无彩色 glow）
        panel: withAlpha("--qp-panel-rgb", "0.78"),
        panelSolid: withAlpha("--qp-panel-solid-rgb"),
        panelDense: withAlpha("--qp-panel-dense-rgb", "0.90"),
        panelAlt: withAlpha("--qp-panel-alt-rgb", "0.78"),
        track: withAlpha("--qp-track-rgb"),
        line: withAlpha("--qp-line-rgb", "0.16"),
        lineStrong: withAlpha("--qp-line-strong-rgb", "0.30"),
        // 以边界为唯一识别线索的控件才用它（3.44:1 浅 / 4.94:1 深）
        lineControl: withAlpha("--qp-line-control-rgb"),
        // 序号/箭头/禁用图标——禁止用于文字
        faint: withAlpha("--qp-faint-rgb"),
        // ── 文字灰度（WCAG AA 已逐项实测，见方案 §4.3 / §4.7） ──
        ink: withAlpha("--qp-ink-rgb"),
        inkSoft: withAlpha("--qp-ink-soft-rgb"),
        muted: withAlpha("--qp-muted-rgb"),
        mutedSoft: withAlpha("--qp-muted-soft-rgb"),
        // ── 强调色：accent = 填充（白字 4.70）；accentStrong = 文字（5.57/5.11） ──
        accent: withAlpha("--qp-accent-rgb"),
        accentStrong: withAlpha("--qp-accent-strong-rgb"),
        accentSoft: withAlpha("--qp-accent-soft-rgb"),
        accentCyan: withAlpha("--qp-accent-cyan-rgb"), // 退役（已并入中性）
        accentCyanSoft: withAlpha("--qp-accent-cyan-soft-rgb"),
        // ── 系统健康与风险语义（保留原值） ──
        positive: withAlpha("--qp-positive-rgb"),
        positiveSoft: withAlpha("--qp-positive-soft-rgb"),
        negative: withAlpha("--qp-negative-rgb"),
        negativeSoft: withAlpha("--qp-negative-soft-rgb"),
        caution: withAlpha("--qp-caution-rgb"),
        cautionSoft: withAlpha("--qp-caution-soft-rgb"),
        // ── 行情涨跌语义（保留原值；默认红涨绿跌，可切美股习惯） ──
        up: withAlpha("--qp-up-rgb"),
        upSoft: withAlpha("--qp-up-soft-rgb"),
        down: withAlpha("--qp-down-rgb"),
        downSoft: withAlpha("--qp-down-soft-rgb"),
        upInk: withAlpha("--qp-up-ink-rgb"),
        downInk: withAlpha("--qp-down-ink-rgb"),
        onSolid: withAlpha("--qp-on-solid-rgb"),
        onAccent: withAlpha("--qp-on-accent-rgb"),
        // ── 图表图例文字（保留原值） ──
        chartAmber: withAlpha("--qp-chart-amber-rgb"),
        chartBlue: withAlpha("--qp-chart-blue-rgb"),
        chartViolet: withAlpha("--qp-chart-violet-rgb"),
        chartGreen: withAlpha("--qp-chart-green-rgb"),
        // ── 遗留别名（键名保留，值仍指向令牌） ──
        background: withAlpha("--qp-canvas-rgb"),
        surface: withAlpha("--qp-panel-rgb", "0.78"),
        surfaceLight: withAlpha("--qp-panel-alt-rgb", "0.86"),
        borderDark: withAlpha("--qp-line-rgb", "0.18"),
        bullish: withAlpha("--qp-up-rgb"),
        bearish: withAlpha("--qp-down-rgb"),
        warning: withAlpha("--qp-caution-rgb"),
        // 顶栏/导航
        navBase: withAlpha("--qp-nav-base-rgb"),
        navHover: "var(--qp-nav-hover)",
        // 焦点环
        focus: withAlpha("--qp-focus-rgb"),
      },
      fontFamily: {
        // 系统字优先：-apple-system / SF / PingFang（Apple 字体纪律）
        sans: ["var(--qp-font-sans)", "sans-serif"],
        // 等宽栈必须从等宽字开始（此前首位误用 sans 变量，导致等宽失效）
        mono: ["var(--qp-font-mono)", "monospace"],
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
        // 与布局合同「10–12px 圆角」一致；不为 Apple 化放大圆角
        card: "12px",
        subcard: "10px",
        control: "10px",
        sheet: "16px",
        pill: "9999px",
      },
      boxShadow: {
        card: "var(--qp-shadow-card)",
        subcard: "var(--qp-shadow-subcard)",
        raised: "var(--qp-shadow-raised)",
        panel: "var(--qp-shadow-panel)",
        lift: "var(--qp-shadow-raised)",
        overlay: "var(--qp-shadow-overlay)",
        cta: "var(--qp-shadow-cta)",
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
