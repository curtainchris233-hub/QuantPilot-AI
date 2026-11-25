"use client";

import clsx from "clsx";
import Link from "next/link";
import { ReactNode, useId } from "react";
import { AlertCircle, Loader2, RefreshCw } from "lucide-react";

/* ------------------------------- layout ------------------------------- */

export function Card({
  children,
  className,
  as: As = "section",
}: {
  children: ReactNode;
  className?: string;
  as?: any;
}) {
  return <As className={clsx("card", className)}>{children}</As>;
}

export function CardHeader({
  title,
  description,
  aside,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  aside?: ReactNode;
  className?: string;
}) {
  return (
    <div className={clsx("flex flex-wrap items-start justify-between gap-3 px-3 pt-3 pb-2", className)}>
      <div className="min-w-0">
        <h2 className="text-lead font-semibold text-ink">{title}</h2>
        {description ? <p className="mt-1 text-label text-muted">{description}</p> : null}
      </div>
      {aside ? <div className="shrink-0">{aside}</div> : null}
    </div>
  );
}

/* ------------------------------- buttons ------------------------------ */

type ButtonProps = {
  children: ReactNode;
  onClick?: () => void;
  href?: string;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  disabled?: boolean;
  loading?: boolean;
  type?: "button" | "submit";
  className?: string;
  title?: string;
  ariaLabel?: string;
};

const VARIANTS: Record<string, string> = {
  primary:
    "bg-accent text-white hover:bg-accentStrong border border-transparent disabled:bg-mutedSoft",
  secondary:
    "bg-white text-inkSoft hover:bg-panelAlt border border-lineStrong disabled:text-mutedSoft",
  ghost: "bg-transparent text-inkSoft hover:bg-canvas border border-transparent",
  danger: "bg-negative text-white hover:bg-red-800 border border-transparent",
};

export function Button({
  children,
  onClick,
  href,
  variant = "secondary",
  size = "md",
  disabled,
  loading,
  type = "button",
  className,
  title,
  ariaLabel,
}: ButtonProps) {
  const classes = clsx(
    "inline-flex items-center justify-center gap-1.5 rounded-control font-medium transition-colors",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
    size === "sm" ? "px-2.5 py-1 text-label" : "px-3.5 py-2 text-body",
    VARIANTS[variant],
    (disabled || loading) && "cursor-not-allowed opacity-70",
    className,
  );
  const content = (
    <>
      {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : null}
      {children}
    </>
  );
  if (href && !disabled) {
    return (
      <Link href={href} className={classes} title={title} aria-label={ariaLabel}>
        {content}
      </Link>
    );
  }
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || loading}
      className={classes}
      title={title}
      aria-label={ariaLabel}
    >
      {content}
    </button>
  );
}

/* -------------------------------- badges ------------------------------ */

export function Badge({
  children,
  tone = "neutral",
  className,
  title,
}: {
  children: ReactNode;
  tone?: "neutral" | "positive" | "negative" | "caution" | "accent";
  className?: string;
  title?: string;
}) {
  // Pill is borderless; Badge keeps a faint border so the two read as one language.
  const tones: Record<string, string> = {
    neutral: "bg-canvas text-muted border-line/60",
    positive: "bg-positiveSoft text-positive border-line/60",
    negative: "bg-negativeSoft text-negative border-line/60",
    caution: "bg-cautionSoft text-caution border-line/60",
    accent: "bg-accentSoft text-accent border-line/60",
  };
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-micro font-medium",
        tones[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

const QUALITY_LABEL: Record<string, { text: string; tone: "positive" | "caution" | "negative" | "neutral" }> = {
  REALTIME: { text: "实时", tone: "positive" },
  DELAYED: { text: "延迟", tone: "caution" },
  EOD: { text: "收盘", tone: "neutral" },
  STALE: { text: "缓存数据", tone: "caution" },
  UNAVAILABLE: { text: "不可用", tone: "negative" },
};

export function QualityBadge({
  quality,
  asOf,
}: {
  quality?: string | null;
  asOf?: string | null;
}) {
  const meta = QUALITY_LABEL[quality || ""] || { text: "状态未知", tone: "neutral" as const };
  const time = formatDateTime(asOf);
  // Status, not a category -> Pill (matches the "Pill for status, Badge for labels" rule).
  // Timestamp inherits the Pill tone and is de-emphasised with opacity only.
  // 11px on *Soft sits near the AA edge: opacity-70 drops all five tones BELOW their
  // original contrast (2.60-3.53), while opacity-90 improves all of them (3.66-4.94).
  // Still short of 4.5:1 for caution/accent/neutral; accepted because this is secondary
  // time metadata, not a value the user must read precisely. Do not lower it to 70.
  return (
    <Pill tone={meta.tone} title={asOf ? `数据时间 ${time}` : "后端未返回数据时间"}>
      {meta.text}
      {time ? <span className="opacity-90">· {time}</span> : null}
    </Pill>
  );
}

/* ------------------------------- numbers ------------------------------ */

export function fmtNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function currencySymbol(currency?: string | null): string {
  const c = (currency || "USD").trim().toUpperCase();
  if (c === "CNY" || c === "RMB") return "¥";
  if (c === "HKD") return "HK$";
  if (c === "USDT" || c === "USDC") return `${c} `;
  if (c === "EUR") return "€";
  if (c === "GBP") return "£";
  if (c === "JPY") return "¥";
  return "$";
}

export function fmtMoney(
  value: number | null | undefined,
  digits = 2,
  currency?: string | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${currencySymbol(currency)}${value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function fmtCompact(
  value: number | null | undefined,
  currency?: string | null,
): string {
  if (value === null || value === undefined || !value) return "—";
  const prefix = currencySymbol(currency);
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${prefix}${(value / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${prefix}${(value / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${prefix}${(value / 1e6).toFixed(1)}M`;
  return `${prefix}${value.toLocaleString("en-US")}`;
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function DeltaText({ value, digits = 2 }: { value: number | null | undefined; digits?: number }) {
  if (value === null || value === undefined) return <span className="text-muted">—</span>;
  const tone = value > 0 ? "text-positive" : value < 0 ? "text-negative" : "text-muted";
  return <span className={clsx("num", tone)}>{fmtPct(value, digits)}</span>;
}

/* -------------------------------- stats ------------------------------- */

export function Metric({
  label,
  value,
  sub,
  hint,
  tone,
  className,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  hint?: string;
  tone?: "positive" | "negative" | "neutral";
  className?: string;
}) {
  return (
    <div className={clsx("px-3 py-2.5", className)} title={hint}>
      <div className="text-label text-muted">{label}</div>
      <div
        className={clsx(
          "num mt-1 text-h2 font-semibold tracking-tight",
          tone === "positive" ? "text-positive" : tone === "negative" ? "text-negative" : "text-ink",
        )}
      >
        {value}
      </div>
      {sub ? <div className="mt-1 text-micro text-muted">{sub}</div> : null}
    </div>
  );
}

/* ------------------------------ data state ---------------------------- */

export function LoadingBlock({ label = "加载中…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div className="space-y-2 px-3 py-3" role="status" aria-live="polite">
      <div className="flex items-center gap-2 text-label text-muted">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
        {label}
      </div>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-3 animate-pulse rounded bg-canvas" style={{ width: `${90 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function ErrorBlock({
  title = "加载失败",
  message,
  onRetry,
  retryLabel = "重试",
}: {
  title?: string;
  message?: string;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div className="px-3 py-3" role="alert">
      <div className="flex items-start gap-2.5 rounded-control border border-negative/25 bg-negativeSoft px-3 py-2.5">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-negative" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="text-body font-medium text-negative">{title}</div>
          {message ? <div className="mt-0.5 break-words text-label text-inkSoft">{message}</div> : null}
        </div>
        {onRetry ? (
          <Button size="sm" variant="secondary" onClick={onRetry}>
            <RefreshCw className="h-3 w-3" aria-hidden />
            {retryLabel}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

export function EmptyBlock({
  title,
  description,
  action,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="px-3 py-6 text-center">
      <div className="text-body font-medium text-inkSoft">{title}</div>
      {description ? <div className="mx-auto mt-1 max-w-md text-label text-muted">{description}</div> : null}
      {action ? <div className="mt-3 flex justify-center">{action}</div> : null}
    </div>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
}: {
  tone?: "info" | "warn" | "danger" | "success";
  title?: string;
  children?: ReactNode;
}) {
  const tones = {
    info: "border-line bg-panelAlt text-inkSoft",
    warn: "border-caution/25 bg-cautionSoft text-inkSoft",
    danger: "border-negative/25 bg-negativeSoft text-inkSoft",
    success: "border-positive/25 bg-positiveSoft text-inkSoft",
  } as const;
  return (
    <div className={clsx("rounded-control border px-3 py-2.5 text-label", tones[tone])}>
      {title ? <div className="font-medium text-ink">{title}</div> : null}
      {children ? <div className={clsx(title && "mt-0.5")}>{children}</div> : null}
    </div>
  );
}

/* ------------------------------- page head ---------------------------- */

export function PageHead({
  title,
  subtitle,
  meta,
  action,
}: {
  title: string;
  subtitle?: ReactNode;
  meta?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-h1 font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle ? <p className="mt-1 text-body text-muted">{subtitle}</p> : null}
        {meta ? <div className="mt-1">{meta}</div> : null}
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  );
}

/* -------------------------------- tables ------------------------------ */

export function TableWrap({ children }: { children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-body">{children}</table>
    </div>
  );
}

export function Th({
  children,
  align = "left",
  className,
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  className?: string;
}) {
  return (
    <th
      scope="col"
      className={clsx(
        "whitespace-nowrap border-b border-line bg-panelAlt px-3 py-1.5 text-micro font-medium uppercase tracking-wide text-muted",
        align === "right" && "text-right",
        align === "center" && "text-center",
        align === "left" && "text-left",
        className,
      )}
    >
      {children}
    </th>
  );
}

export function Td({
  children,
  align = "left",
  className,
  colSpan,
  title,
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  className?: string;
  colSpan?: number;
  title?: string;
}) {
  return (
    <td
      colSpan={colSpan}
      title={title}
      className={clsx(
        "border-b border-line/70 px-3 py-1.5 align-middle text-inkSoft",
        align === "right" && "text-right",
        align === "center" && "text-center",
        className,
      )}
    >
      {children}
    </td>
  );
}

/* --------------------------------- pills ------------------------------ */

export type PillTone = "positive" | "negative" | "caution" | "accent" | "neutral";

const PILL_TONES: Record<PillTone, string> = {
  positive: "bg-positiveSoft text-positive",
  negative: "bg-negativeSoft text-negative",
  caution: "bg-cautionSoft text-caution",
  accent: "bg-accentSoft text-accent",
  neutral: "bg-canvas text-muted",
};

export function Pill({
  tone = "neutral",
  children,
  className,
  title,
}: {
  tone?: PillTone;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={
        "inline-flex items-center gap-1 whitespace-nowrap rounded-pill px-1.5 py-0.5 text-micro font-medium " +
        PILL_TONES[tone] +
        (className ? " " + className : "")
      }
    >
      {children}
    </span>
  );
}

/* ------------------------------- sparkline ---------------------------- */

/** Only allowed raw hex in this file: SVG stops can't be Tailwind classes. */
const SPARK_TONES = {
  positive: "#047857",
  negative: "#b91c1c",
  accent: "#0e7490",
} as const;

const NOT_ENOUGH_DATA = "数据不足，无法绘制走势";

export function Sparkline({
  data,
  width = 96,
  height = 28,
  tone,
  showArea = true,
  label,
  className,
}: {
  data: (number | null)[];
  width?: number;
  height?: number;
  tone?: "positive" | "negative" | "accent";
  showArea?: boolean;
  label?: string;
  className?: string;
}) {
  // useId() keeps gradient ids unique; strip the ":" React uses so url(#id) resolves.
  const gradientId = `spark-area-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;

  const n = data.length;
  const pts: (number | null)[] = data.map((v) =>
    v === null || !Number.isFinite(v) ? null : (v as number),
  );
  const defined = pts.filter((v): v is number => v !== null);
  const hasEnough = defined.length >= 2;

  const w = Number.isFinite(width) && width > 0 ? width : 0;
  const h = Number.isFinite(height) && height > 0 ? height : 0;
  const pad = Math.min(1.5, w / 4, h / 4);
  const left = pad;
  const right = Math.max(pad, w - pad);
  const top = pad;
  const bottom = Math.max(pad, h - pad);

  // Tone is explicit, else inferred from first vs last real value.
  const first = hasEnough ? defined[0] : null;
  const last = hasEnough ? defined[defined.length - 1] : null;
  const resolvedTone: "positive" | "negative" | "accent" = tone
    ? tone
    : first !== null && last !== null
      ? last > first
        ? "positive"
        : last < first
          ? "negative"
          : "accent"
      : "accent";
  const stroke = SPARK_TONES[resolvedTone];

  // Break the series into contiguous runs: a null ends a run, never interpolates.
  const segments: { x: number; y: number }[][] = [];
  if (hasEnough) {
    // Loop rather than Math.min(...defined) so very long series can't blow the stack.
    let min = defined[0];
    let max = defined[0];
    for (const v of defined) {
      if (v < min) min = v;
      if (v > max) max = v;
    }
    const span = max - min;
    const stepX = n > 1 ? (right - left) / (n - 1) : 0;
    let run: { x: number; y: number }[] = [];
    for (let i = 0; i < n; i += 1) {
      const v = pts[i];
      if (v === null) {
        if (run.length) segments.push(run);
        run = [];
        continue;
      }
      const x = n > 1 ? left + i * stepX : (left + right) / 2;
      // flat series sits on the vertical centre line instead of dividing by zero
      const y = span === 0 ? (top + bottom) / 2 : bottom - ((v - min) / span) * (bottom - top);
      run.push({ x, y });
    }
    if (run.length) segments.push(run);
  }

  const round = (v: number) => Math.round(v * 100) / 100;
  const linePath = segments
    .map((seg) =>
      seg.map((p, i) => `${i === 0 ? "M" : "L"}${round(p.x)} ${round(p.y)}`).join(" "),
    )
    .join(" ");
  // Each run closes against the baseline on its own, so gaps stay unfilled.
  const areaPath = segments
    .filter((seg) => seg.length >= 2)
    .map((seg) => {
      const start = seg[0];
      const end = seg[seg.length - 1];
      const body = seg
        .slice(1)
        .map((p) => `L${round(p.x)} ${round(p.y)}`)
        .join(" ");
      return `M${round(start.x)} ${round(bottom)} L${round(start.x)} ${round(start.y)}${body ? ` ${body}` : ""} L${round(end.x)} ${round(bottom)} Z`;
    })
    .join(" ");

  const usesGradient = showArea && hasEnough && areaPath !== "";
  // A run of one point can't be stroked or filled, but the value is real: dot it
  // rather than let a genuine datapoint render as blank space.
  const isolatedPoints = segments.filter((seg) => seg.length === 1).map((seg) => seg[0]);
  // 无 label 时纯装饰（aria-hidden）；有 label 时是 <img>。数据不足也必须可读。
  const showAsImage = !hasEnough || Boolean(label);
  const ariaLabel = hasEnough ? label : label ? `${label}（${NOT_ENOUGH_DATA}）` : NOT_ENOUGH_DATA;

  return (
    <svg
      role={showAsImage ? "img" : undefined}
      aria-label={showAsImage ? ariaLabel : undefined}
      aria-hidden={showAsImage ? undefined : true}
      className={clsx("block shrink-0", className)}
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      focusable="false"
    >
      {usesGradient ? (
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={stroke} stopOpacity={0.22} />
            <stop offset="100%" stopColor={stroke} stopOpacity={0} />
          </linearGradient>
        </defs>
      ) : null}
      {hasEnough ? (
        <>
          {usesGradient ? <path d={areaPath} fill={`url(#${gradientId})`} stroke="none" /> : null}
          <path
            d={linePath}
            fill="none"
            stroke={stroke}
            strokeWidth={1.5}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {isolatedPoints.map((p, i) => (
            <circle key={i} cx={round(p.x)} cy={round(p.y)} r={1.25} fill={stroke} stroke="none" />
          ))}
        </>
      ) : (
        <line
          x1={0}
          y1={Math.round(h / 2)}
          x2={w}
          y2={Math.round(h / 2)}
          stroke="currentColor"
          strokeWidth={1}
          strokeDasharray="3 3"
          className="text-line"
        />
      )}
    </svg>
  );
}
