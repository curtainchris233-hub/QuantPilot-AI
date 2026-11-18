import type { Config } from "tailwindcss";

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
        // Light workspace canvas
        canvas: "#f4f6f9",
        panel: "#ffffff",
        panelAlt: "#fafbfd",
        line: "#e3e8ef",
        lineStrong: "#cbd5e1",
        // Ink
        ink: "#0f172a",
        inkSoft: "#334155",
        muted: "#64748b",
        mutedSoft: "#94a3b8",
        // Accent (teal / cyan)
        accent: "#0e7490",
        accentSoft: "#e0f2f5",
        accentStrong: "#155e75",
        // Semantics
        positive: "#047857",
        positiveSoft: "#e7f6f0",
        negative: "#b91c1c",
        negativeSoft: "#fdecec",
        caution: "#b45309",
        cautionSoft: "#fdf3e3",
        // Legacy aliases kept so any untouched style still resolves
        background: "#f4f6f9",
        surface: "#ffffff",
        surfaceLight: "#f8fafc",
        borderDark: "#e3e8ef",
        bullish: "#047857",
        bearish: "#b91c1c",
        warning: "#b45309",
        // Deep nav
        navBase: "#0b1b2b",
        navHover: "#14293d",
        // Focus ring / outline token used by `ring-focus` and `outline-focus`
        focus: "#0891b2",
      },
      fontFamily: {
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "PingFang SC",
          "Hiragino Sans GB",
          "Microsoft YaHei",
          "sans-serif",
        ],
        mono: ["ui-monospace", "SFMono-Regular", "Consolas", "Menlo", "monospace"],
      },
      fontSize: {
        nano: ["10px", { lineHeight: "14px" }],
        micro: ["11px", { lineHeight: "16px" }],
        label: ["12px", { lineHeight: "18px" }],
        body: ["14px", { lineHeight: "22px" }],
        lead: ["16px", { lineHeight: "26px" }],
        h3: ["18px", { lineHeight: "28px" }],
        h2: ["22px", { lineHeight: "32px" }],
        h1: ["28px", { lineHeight: "38px" }],
        metric: ["30px", { lineHeight: "36px" }],
      },
      borderRadius: {
        card: "10px",
        control: "8px",
        pill: "9999px",
      },
      boxShadow: {
        card: "0 1px 2px rgba(15,23,42,0.05), 0 1px 3px rgba(15,23,42,0.04)",
        raised: "0 6px 20px rgba(15,23,42,0.10)",
      },
      ringColor: {
        focus: "#0891b2",
      },
    },
  },
  plugins: [],
};
export default config;
