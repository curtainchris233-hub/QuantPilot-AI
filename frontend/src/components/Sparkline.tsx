import React, { useId } from "react";

export interface SparklineProps {
  readonly values: readonly number[];
  readonly positive?: boolean;
  readonly tone?: "up" | "down" | "accent" | "muted";
  readonly width?: number;
  readonly height?: number;
  readonly className?: string;
}

/** Token-driven inline SVG sparkline with soft gradient area fill (<70L). */
export const Sparkline: React.FC<SparklineProps> = ({
  values,
  positive,
  tone,
  width = 72,
  height = 24,
  className = "macro-spark",
}) => {
  const gradId = `sp-${useId().replace(/:/g, "")}`;
  const clean = values.filter((v) => typeof v === "number" && Number.isFinite(v));
  if (clean.length < 2) {
    return (
      <svg className={className} width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
        <line x1={2} y1={height / 2} x2={width - 2} y2={height / 2} stroke="var(--line-strong)" strokeWidth={1.2} strokeDasharray="2 3" />
      </svg>
    );
  }

  const min = Math.min(...clean);
  const span = Math.max(1e-6, Math.max(...clean) - min);
  const pts = clean.map((v, i) => {
    const x = (i / (clean.length - 1)) * width;
    const y = 2 + (1 - (v - min) / span) * (height - 4);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p}`).join(" ");
  const areaD = `${lineD} L${width},${height} L0,${height} Z`;
  const inferredUp = positive ?? clean[clean.length - 1] >= clean[0];
  const colorVar =
    tone === "accent"
      ? "var(--accent)"
      : tone === "muted"
        ? "var(--text-muted)"
        : tone === "up" || (tone === undefined && inferredUp)
          ? "var(--up)"
          : "var(--down)";

  return (
    <svg className={className} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={colorVar} stopOpacity="0.22" />
          <stop offset="100%" stopColor={colorVar} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={areaD} fill={`url(#${gradId})`} />
      <path d={lineD} fill="none" stroke={colorVar} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};
