import type { Config } from "tailwindcss";
import tailwindcssAnimate from "tailwindcss-animate";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        // Glacier Glass canvas & translucent surfaces
        canvas: "#EAF3FC",
        canvasDeep: "#DCEBFA",
        iceGlow: "#D0F2F1",
        panel: "rgba(255, 255, 255, 0.78)",
        panelSolid: "#FFFFFF",
        panelDense: "rgba(255, 255, 255, 0.90)",
        panelAlt: "rgba(240, 247, 254, 0.78)",
        line: "rgba(98, 132, 169, 0.16)",
        lineStrong: "rgba(98, 132, 169, 0.30)",
        // Deep navy ink hierarchy (WCAG AA >= 4.5:1 on ice glass)
        ink: "#112440",
        inkSoft: "#354F70",
        muted: "#536C8A",
        mutedSoft: "#7A93B0",
        // Glacier primary blue + ice cyan accent
        accent: "#2486EC",
        accentStrong: "#1969C9",
        accentSoft: "#E2F1FE",
        accentCyan: "#18A99F",
        accentCyanSoft: "#D6F5F3",
        // Financial & risk semantics (independent of brand blue, WCAG AA checked)
        positive: "#13834F",
        positiveSoft: "#DFF5EA",
        negative: "#C73249",
        negativeSoft: "#FDECEF",
        caution: "#A15B0E",
        cautionSoft: "#FEF3E2",
        // Legacy aliases preserved so all subpages stay harmonized
        background: "#EAF3FC",
        surface: "rgba(255, 255, 255, 0.78)",
        surfaceLight: "rgba(244, 249, 255, 0.86)",
        borderDark: "rgba(98, 132, 169, 0.18)",
        bullish: "#13834F",
        bearish: "#C73249",
        warning: "#A15B0E",
        // Glacier frosted navigation tokens
        navBase: "#EFF6FE",
        navHover: "rgba(36, 134, 236, 0.08)",
        // Focus ring
        focus: "#2486EC",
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
        nano: ["11px", { lineHeight: "15px" }],
        micro: ["11.5px", { lineHeight: "16px" }],
        label: ["12.5px", { lineHeight: "18px" }],
        body: ["13.5px", { lineHeight: "21px" }],
        lead: ["15.5px", { lineHeight: "23px" }],
        h3: ["17px", { lineHeight: "25px" }],
        h2: ["22px", { lineHeight: "30px" }],
        h1: ["26px", { lineHeight: "35px" }],
        metric: ["30px", { lineHeight: "36px" }],
      },
      borderRadius: {
        card: "18px",
        subcard: "13px",
        control: "11px",
        pill: "9999px",
      },
      boxShadow: {
        card: "0 6px 24px rgba(50, 96, 150, 0.095), 0 1px 2px rgba(17, 36, 64, 0.04)",
        subcard: "0 3px 12px rgba(50, 96, 150, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.82)",
        raised: "0 14px 36px rgba(36, 92, 158, 0.14), 0 2px 6px rgba(17, 36, 64, 0.05)",
        cta: "0 6px 18px rgba(36, 116, 233, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.36)",
      },
      ringColor: {
        focus: "#2486EC",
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
