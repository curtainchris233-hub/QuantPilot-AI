"use client";

import clsx from "clsx";
import Link from "next/link";
import { ReactNode } from "react";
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
    <div className={clsx("flex flex-wrap items-start justify-between gap-3 px-5 pt-4 pb-3", className)}>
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
  const tones: Record<string, string> = {
    neutral: "bg-canvas text-muted border-line",
    positive: "bg-positiveSoft text-positive border-positive/20",
    negative: "bg-negativeSoft text-negative border-negative/20",
    caution: "bg-cautionSoft text-caution border-caution/20",
    accent: "bg-accentSoft text-accent border-accent/20",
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
  return (
    <Badge tone={meta.tone} title={asOf ? `数据时间 ${time}` : "后端未返回数据时间"}>
      {meta.text}
      {time ? <span className="text-mutedSoft">· {time}</span> : null}
    </Badge>
  );
}

/* ------------------------------- numbers ------------------------------ */

export function fmtNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtMoney(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function fmtCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || !value) return "—";
  const abs = Math.abs(value);
  if (abs >= 1e12) return `$${(value / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `$${(value / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `$${(value / 1e6).toFixed(1)}M`;
  return `$${value.toLocaleString("en-US")}`;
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
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  hint?: string;
  tone?: "positive" | "negative" | "neutral";
}) {
  return (
    <div className="px-5 py-4" title={hint}>
      <div className="text-label text-muted">{label}</div>
      <div
        className={clsx(
          "num mt-1 text-metric font-semibold tracking-tight",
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
    <div className="space-y-2 px-5 py-4" role="status" aria-live="polite">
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
    <div className="px-5 py-4" role="alert">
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
    <div className="px-5 py-8 text-center">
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
        "whitespace-nowrap border-b border-line bg-panelAlt px-4 py-2 text-micro font-medium uppercase tracking-wide text-muted",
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
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  className?: string;
}) {
  return (
    <td
      className={clsx(
        "border-b border-line/70 px-4 py-2.5 align-middle text-inkSoft",
        align === "right" && "text-right",
        align === "center" && "text-center",
        className,
      )}
    >
      {children}
    </td>
  );
}
