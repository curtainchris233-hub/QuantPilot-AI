import { ImageResponse } from "next/og";

export const runtime = "edge";
export const alt = "QuantPilot AI — Multi-Market AI Investment Research & Quantitative Strategy Workbench";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "56px 64px",
          background: "linear-gradient(145deg, #09172A 0%, #102A4C 52%, #144A86 100%)",
          color: "#F0F7FF",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "14px",
              padding: "10px 22px",
              borderRadius: "9999px",
              background: "rgba(255, 255, 255, 0.12)",
              border: "1px solid rgba(148, 197, 255, 0.35)",
              fontSize: "22px",
              fontWeight: 700,
              color: "#7BD5FF",
            }}
          >
            <span>QuantPilot AI</span>
            <span style={{ color: "rgba(255,255,255,0.45)" }}>|</span>
            <span style={{ color: "#E6F3FF", fontWeight: 500 }}>Open-Source Quant Workbench</span>
          </div>
          <div
            style={{
              fontSize: "20px",
              color: "#8EE8DC",
              background: "rgba(38, 201, 191, 0.16)",
              border: "1px solid rgba(38, 201, 191, 0.45)",
              padding: "8px 18px",
              borderRadius: "9999px",
              fontWeight: 600,
            }}
          >
            Shadow Paper Default · Live Locked
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "18px", maxWidth: "980px" }}>
          <div
            style={{
              fontSize: "58px",
              fontWeight: 800,
              lineHeight: 1.12,
              letterSpacing: "-0.02em",
              color: "#FFFFFF",
            }}
          >
            Evidence-Driven Multi-Market Research & Strategy Validation
          </div>
          <div style={{ fontSize: "26px", lineHeight: 1.4, color: "#C6DDF5" }}>
            US · HK · China A-Shares · Crypto Spot — Traceable Research Briefs, Zero-Lookahead Backtesting & Autonomous Shadow Paper Fleet
          </div>
        </div>

        <div style={{ display: "flex", gap: "18px" }}>
          {[
            { k: "Markets", v: "US / HK / CN / Crypto" },
            { k: "Honesty", v: "Zero Fabricated Data" },
            { k: "Validation", v: "Out-of-Sample & 2x Cost" },
            { k: "Risk Gate", v: "Hard Kill-Switch" },
          ].map((item) => (
            <div
              key={item.k}
              style={{
                flex: 1,
                display: "flex",
                flexDirection: "column",
                gap: "6px",
                padding: "16px 20px",
                borderRadius: "16px",
                background: "rgba(255, 255, 255, 0.08)",
                border: "1px solid rgba(168, 212, 255, 0.22)",
              }}
            >
              <span style={{ fontSize: "16px", color: "#8DB9E6", fontWeight: 600 }}>{item.k}</span>
              <span style={{ fontSize: "20px", color: "#FFFFFF", fontWeight: 700 }}>{item.v}</span>
            </div>
          ))}
        </div>
      </div>
    ),
    { ...size },
  );
}
