"use client";

import clsx from "clsx";
import Link from "next/link";
import {
  forwardRef,
  type ElementType,
  type InputHTMLAttributes,
  type ReactNode,
  useEffect,
  useId,
  useState,
} from "react";
import { AlertCircle, Check, Loader2, Lock, RefreshCw } from "lucide-react";
import { AnimatedNumber, MotionTabs, type MotionTabItem } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
export {
  fmtRate,
  fmtRiskReward,
  inferCurrencyFromSymbol,
  inferMarketLabel,
  relativeTimeZh,
} from "@/lib/format";

/* ------------------------------- layout ------------------------------- */

export function Card({
  children,
  className,
  variant = "glass",
  as: As = "section",
}: {
  children: ReactNode;
  className?: string;
  variant?: "glass" | "dense" | "subtle";
  as?: ElementType;
}) {
  const surface =
    variant === "dense"
      ? "glass-card-dense"
      : variant === "subtle"
        ? "glass-subcard"
        : "glass-card";
  return <As className={clsx("min-w-0 max-w-full", surface, className)}>{children}</As>;
}

/** Alias for explicit Glacier Glass semantics across pages. */
export const GlassCard = Card;

export function CardHeader({
  title,
  description,
  aside,
  icon,
  accentBar = true,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  aside?: ReactNode;
  icon?: ReactNode;
  accentBar?: boolean;
  className?: string;
}) {
  return (
    <div className={clsx("flex flex-wrap items-start justify-between gap-3 px-4 pt-3.5 pb-2.5", className)}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {icon ? (
            <span className="shrink-0 text-accent">{icon}</span>
          ) : accentBar ? (
            <span className="glacier-accent-bar" aria-hidden />
          ) : null}
          <h2 className="text-lead font-semibold tracking-tight text-ink">{title}</h2>
        </div>
        {description ? <p className="mt-1 text-label text-muted">{description}</p> : null}
      </div>
      {aside ? <div className="min-w-0 max-w-full shrink-0">{aside}</div> : null}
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
  success?: boolean;
  icon?: ReactNode;
  type?: "button" | "submit";
  className?: string;
  title?: string;
  ariaLabel?: string;
};

const VARIANTS: Record<string, string> = {
  primary: "btn-glacier-primary disabled:opacity-55 disabled:shadow-none",
  secondary: "btn-glacier-secondary disabled:opacity-55",
  ghost:
    "pressable bg-transparent text-inkSoft hover:bg-accent/8 hover:text-ink border border-transparent",
  danger:
    "pressable bg-negative text-onSolid hover:bg-[#AE243A] border border-white/25 shadow-[0_4px_14px_rgba(199,50,73,0.26)] hover:-translate-y-[1px]",
};

export function Button({
  children,
  onClick,
  href,
  variant = "secondary",
  size = "md",
  disabled,
  loading,
  success,
  icon,
  type = "button",
  className,
  title,
  ariaLabel,
}: ButtonProps) {
  const classes = clsx(
    "relative inline-flex max-w-full items-center justify-center gap-1.5 whitespace-nowrap rounded-control font-medium",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
    size === "sm"
      ? "min-h-[40px] sm:min-h-[32px] px-3 py-1.5 text-label"
      : "min-h-[44px] sm:min-h-[38px] px-4 py-2 text-body",
    VARIANTS[variant],
    (disabled || loading) && "cursor-not-allowed opacity-65",
    className,
  );
  // Zero-width-jump loading/success morph:
  // - If `icon` prop is provided, crossfade inside a fixed 14x14 slot.
  // - Otherwise overlay centered spinner/check while dimming label text so button width changes by 0.0px.
  const content = icon ? (
    <>
      <span className="relative inline-flex h-3.5 w-3.5 shrink-0 items-center justify-center" aria-hidden>
        <span
          className={clsx(
            "absolute inset-0 flex items-center justify-center transition-[transform,opacity] duration-fast ease-snappy",
            loading || success ? "scale-75 opacity-0" : "scale-100 opacity-100",
          )}
        >
          {icon}
        </span>
        {loading ? (
          <Loader2 className="qp-spinner h-3.5 w-3.5" />
        ) : success ? (
          <Check className="h-3.5 w-3.5 animate-qp-check-pop" />
        ) : null}
      </span>
      {children}
    </>
  ) : (
    <>
      <span
        className={clsx(
          "inline-flex items-center justify-center gap-1.5 transition-opacity duration-instant ease-snappy",
          (loading || success) && "opacity-0",
        )}
      >
        {children}
      </span>
      {loading ? (
        <span className="pointer-events-none absolute inset-0 flex items-center justify-center" aria-hidden>
          <Loader2 className="qp-spinner h-3.5 w-3.5" />
        </span>
      ) : success ? (
        <span className="pointer-events-none absolute inset-0 flex items-center justify-center" aria-hidden>
          <Check className="h-4 w-4 animate-qp-check-pop" />
        </span>
      ) : null}
    </>
  );

  if (href && !disabled) {
    return (
      <Link href={href} onClick={onClick} className={classes} title={title} aria-label={ariaLabel}>
        {content}
      </Link>
    );
  }
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={classes}
      title={title}
      aria-label={ariaLabel}
    >
      {content}
    </button>
  );
}

export const GlassButton = Button;

/* ---------------------------- segmented tabs -------------------------- */

export function SegmentedTabs<T extends string>({
  items,
  value,
  onChange,
  ariaLabel,
  size = "sm",
  variant = "pill",
  underlineSurface = false,
  className,
  panelIdPrefix,
}: {
  items: MotionTabItem<T>[];
  value: T;
  onChange: (next: T) => void;
  ariaLabel: string;
  size?: "xs" | "sm" | "md";
  variant?: "pill" | "frosted" | "underline";
  /** underline 变体选中页签是否带浅色底（设计原图 04 策略中心）。 */
  underlineSurface?: boolean;
  className?: string;
  panelIdPrefix?: string;
}) {
  return (
    <MotionTabs
      items={items}
      value={value}
      onChange={onChange}
      ariaLabel={ariaLabel}
      size={size}
      variant={variant}
      underlineSurface={underlineSurface}
      className={className}
      panelIdPrefix={panelIdPrefix}
    />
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
    neutral: "bg-[#E9F1FA] text-inkSoft border-[#C8DAEC]/70 dark:bg-[#162B46] dark:border-lineStrong",
    positive: "bg-positiveSoft text-positive border-positive/20",
    negative: "bg-negativeSoft text-negative border-negative/20",
    caution: "bg-cautionSoft text-caution border-caution/20",
    accent: "bg-accentSoft text-accentStrong border-accent/20",
  };
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-pill border px-2 py-0.5 text-micro font-medium",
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
  STALE: { text: "缓存", tone: "caution" },
  UNAVAILABLE: { text: "不可用", tone: "negative" },
};

export function QualityBadge({
  quality,
  asOf,
}: {
  quality?: string | null;
  asOf?: string | null;
}) {
  const meta = QUALITY_LABEL[quality || ""] || { text: "未标注", tone: "neutral" as const };
  const time = formatDateTime(asOf);
  return (
    <Pill tone={meta.tone} title={asOf ? `数据时间 ${time}` : "后端未返回数据时间"}>
      {meta.text}
      {time ? <span className="num opacity-95">· {time}</span> : null}
    </Pill>
  );
}

export const DataQualityBadge = QualityBadge;

/* ------------------------------- numbers ------------------------------ */

/**
 * 千分位分组（确定性）。
 *
 * 不用 `toLocaleString("en-US")`：服务端 Node 与浏览器 Chromium 的 ICU 数据版本
 * 可能不同（例如分组符号或窄空格），会让同一段文字在 SSR 与客户端不一致，
 * 触发 React 水合错误 #418。这里用纯字符串实现，保证两端输出完全一致。
 */
function groupThousands(text: string): string {
  const [intPart, fracPart] = text.split(".");
  const sign = intPart.startsWith("-") ? "-" : "";
  const digitsOnly = sign ? intPart.slice(1) : intPart;
  const grouped = digitsOnly.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${fracPart ? `.${fracPart}` : ""}`;
}

function deterministicFixed(value: number, digits: number): string {
  if (!Number.isFinite(value)) return "—";
  return groupThousands(value.toFixed(digits));
}

export function fmtNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return deterministicFixed(value, digits);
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
  const sign = value < 0 ? "-" : "";
  return `${sign}${currencySymbol(currency)}${deterministicFixed(Math.abs(value), digits)}`;
}

export function maskMoney(currency?: string | null): string {
  return `${currencySymbol(currency)}••••••`;
}

export function fmtPrivateMoney(
  value: number | null | undefined,
  digits = 2,
  currency?: string | null,
  masked = false,
  plusSign = false,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (masked) return maskMoney(currency);
  return `${plusSign && value > 0 ? "+" : ""}${fmtMoney(value, digits, currency)}`;
}

export function PrivateMoney({
  value,
  digits = 2,
  currency,
  plusSign = false,
  className,
}: {
  value: number | null | undefined;
  digits?: number;
  currency?: string | null;
  plusSign?: boolean;
  className?: string;
}) {
  const { privacyMasked } = usePreferences();
  return (
    <span className={clsx("num", className)}>
      {fmtPrivateMoney(value, digits, currency, privacyMasked, plusSign)}
    </span>
  );
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function fmtCompact(
  value: number | null | undefined,
  currency?: string | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const prefix = currencySymbol(currency);
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${prefix}${(value / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${prefix}${(value / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${prefix}${(value / 1e6).toFixed(1)}M`;
  return `${prefix}${groupThousands(value.toFixed(0))}`;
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
  const tone = value > 0 ? "text-up" : value < 0 ? "text-down" : "text-muted";
  return <span className={clsx("num font-medium", tone)}>{fmtPct(value, digits)}</span>;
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
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  hint?: string;
  tone?: "positive" | "negative" | "neutral";
  className?: string;
}) {
  return (
    <div className={clsx("px-3.5 py-2.5", className)} title={hint}>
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

export const MetricCard = Metric;

/* ------------------------------- gauges ------------------------------- */

/**
 * Glacier Glass semi-ring gauge (225° arc) for AI Composite Score (0–100, higher is better).
 * Always renders the active arc path so data arrival sweeps smoothly via stroke-dashoffset.
 */
export function ScoreGauge({
  score,
  label = "综合评分",
  gradeLabel,
  size = 118,
}: {
  score: number | null | undefined;
  label?: string;
  gradeLabel?: string;
  size?: number;
}) {
  const gradId = `score-gauge-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const valid = typeof score === "number" && Number.isFinite(score);
  const clamped = valid ? Math.max(0, Math.min(100, score)) : 0;
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => setArmed(true));
    return () => window.cancelAnimationFrame(id);
  }, []);

  const cx = 60;
  const cy = 60;
  const r = 46;
  const circumference = 2 * Math.PI * r;
  const arcSpan = circumference * (225 / 360);
  const filled = valid && armed ? (clamped / 100) * arcSpan : 0;
  const dashOffset = arcSpan - filled;
  const computedGrade =
    gradeLabel ??
    (!valid
      ? "待评估"
      : clamped >= 75
        ? "优秀"
        : clamped >= 55
          ? "良好"
          : clamped >= 40
            ? "中性"
            : "偏弱");
  const gradeTone: PillTone = !valid
    ? "neutral"
    : clamped >= 75
      ? "positive"
      : clamped >= 55
        ? "accent"
        : clamped >= 40
          ? "caution"
          : "negative";

  return (
    <div
      className="relative flex shrink-0 flex-col items-center justify-center"
      style={{ width: size, height: size * 0.86 }}
      role={valid ? "meter" : "img"}
      aria-label={valid ? label : `${label}（暂无数据）`}
      aria-valuemin={valid ? 0 : undefined}
      aria-valuemax={valid ? 100 : undefined}
      aria-valuenow={valid ? Math.round(clamped) : undefined}
    >
      <svg viewBox="0 0 120 102" className="h-full w-full overflow-visible">
        <defs>
          <linearGradient id={gradId} x1="0%" y1="100%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#26C9BF" />
            <stop offset="55%" stopColor="#29A6F2" />
            <stop offset="100%" stopColor="#2474E9" />
          </linearGradient>
        </defs>
        <g transform={`rotate(157.5 ${cx} ${cy})`}>
          <circle
            cx={cx}
            cy={cy}
            r={r}
            fill="none"
            stroke="rgba(98, 132, 169, 0.16)"
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={`${arcSpan} ${circumference}`}
          />
          <circle
            cx={cx}
            cy={cy}
            r={r}
            fill="none"
            stroke={`url(#${gradId})`}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={`${arcSpan} ${circumference}`}
            strokeDashoffset={dashOffset}
            style={{ opacity: valid ? 1 : 0 }}
            className="transition-[stroke-dashoffset,opacity] duration-data ease-out-expo"
          />
        </g>
      </svg>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center pt-3">
        <div className="flex items-baseline gap-0.5">
          <AnimatedNumber
            value={valid ? clamped : null}
            format={(n) => String(Math.round(n))}
            duration={480}
            className="text-[26px] font-bold leading-none tracking-tight text-accentStrong"
          />
          <span className="num text-nano font-medium text-muted">/100</span>
        </div>
        <span className="mt-1 text-nano text-muted">{label}</span>
        <Pill tone={gradeTone} className="mt-1">
          {computedGrade}
        </Pill>
      </div>
    </div>
  );
}

/**
 * Glacier Glass semi-ring gauge for Risk Index (0–100, HIGHER = MORE RISK).
 */
export function RiskGauge({
  riskScore,
  label = "风险指数",
  size = 112,
}: {
  riskScore: number | null | undefined;
  label?: string;
  size?: number;
}) {
  const gradId = `risk-gauge-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const valid = typeof riskScore === "number" && Number.isFinite(riskScore);
  const clamped = valid ? Math.max(0, Math.min(100, riskScore)) : 0;
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => setArmed(true));
    return () => window.cancelAnimationFrame(id);
  }, []);

  const cx = 60;
  const cy = 60;
  const r = 46;
  const circumference = 2 * Math.PI * r;
  const arcSpan = circumference * (225 / 360);
  const filled = valid && armed ? (clamped / 100) * arcSpan : 0;
  const dashOffset = arcSpan - filled;

  const isHigh = valid && clamped >= 70;
  const isMid = valid && clamped >= 45 && clamped < 70;
  const startColor = isHigh ? "#F59E0B" : isMid ? "#26C9BF" : "#18A99F";
  const endColor = isHigh ? "#D74459" : isMid ? "#D97706" : "#13834F";
  const textTone = !valid
    ? "text-muted"
    : isHigh
      ? "text-negative"
      : isMid
        ? "text-caution"
        : "text-positive";

  return (
    <div
      className="relative flex shrink-0 flex-col items-center justify-center"
      style={{ width: size, height: size * 0.84 }}
      role={valid ? "meter" : "img"}
      aria-label={valid ? label : `${label}（暂无数据）`}
      aria-valuemin={valid ? 0 : undefined}
      aria-valuemax={valid ? 100 : undefined}
      aria-valuenow={valid ? Math.round(clamped) : undefined}
    >
      <svg viewBox="0 0 120 100" className="h-full w-full overflow-visible">
        <defs>
          <linearGradient id={gradId} x1="0%" y1="100%" x2="100%" y2="0%">
            <stop offset="0%" stopColor={startColor} />
            <stop offset="100%" stopColor={endColor} />
          </linearGradient>
        </defs>
        <g transform={`rotate(157.5 ${cx} ${cy})`}>
          <circle
            cx={cx}
            cy={cy}
            r={r}
            fill="none"
            stroke="rgba(98, 132, 169, 0.16)"
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={`${arcSpan} ${circumference}`}
          />
          <circle
            cx={cx}
            cy={cy}
            r={r}
            fill="none"
            stroke={`url(#${gradId})`}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={`${arcSpan} ${circumference}`}
            strokeDashoffset={dashOffset}
            style={{ opacity: valid ? 1 : 0 }}
            className="transition-[stroke-dashoffset,opacity] duration-data ease-out-expo"
          />
        </g>
      </svg>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center pt-3">
        <div className="flex items-baseline gap-0.5">
          <AnimatedNumber
            value={valid ? clamped : null}
            format={(n) => String(Math.round(n))}
            duration={480}
            className={clsx("text-[24px] font-bold leading-none tracking-tight", textTone)}
          />
          <span className="num text-nano font-medium text-muted">/100</span>
        </div>
        <span className="mt-1 text-nano text-muted">{label}</span>
      </div>
    </div>
  );
}

/* ------------------------------ data state ---------------------------- */

export function InlineSkeleton({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={clsx("glacier-skeleton inline-block h-3.5 w-16 rounded-pill align-middle", className)}
    />
  );
}

export function LoadingBlock({ label = "加载中…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div className="space-y-2.5 px-4 py-3.5" role="status" aria-live="polite">
      <div className="flex items-center gap-2 text-label text-muted">
        <Loader2 className="qp-spinner h-3.5 w-3.5 text-accent" aria-hidden />
        {label}
      </div>
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="glacier-skeleton h-3 rounded-full"
          style={{ width: `${Math.max(42, 92 - i * 11)}%` }}
        />
      ))}
    </div>
  );
}

export const Skeleton = LoadingBlock;

export function ErrorBlock({
  title = "加载失败",
  message,
  onRetry,
  retrying = false,
  retryLabel = "重试",
}: {
  title?: string;
  message?: string;
  onRetry?: () => void;
  retrying?: boolean;
  retryLabel?: string;
}) {
  return (
    <div className="animate-qp-fade-up px-4 py-3" role="alert">
      <div className="flex items-start gap-2.5 rounded-subcard border border-negative/25 bg-negativeSoft/90 px-3.5 py-2.5">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-negative" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="text-body font-medium text-negative">{title}</div>
          {message ? <div className="mt-0.5 break-words text-label text-inkSoft">{message}</div> : null}
        </div>
        {onRetry ? (
          <Button
            size="sm"
            variant="secondary"
            loading={retrying}
            icon={<RefreshCw className="h-3 w-3" />}
            onClick={onRetry}
          >
            {retryLabel}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

export const ErrorState = ErrorBlock;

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
    <div className="animate-qp-fade-up px-4 py-6 text-center">
      <div className="text-body font-medium text-inkSoft">{title}</div>
      {description ? <div className="mx-auto mt-1 max-w-md text-label text-inkSoft">{description}</div> : null}
      {action ? <div className="mt-3 flex justify-center">{action}</div> : null}
    </div>
  );
}

export const EmptyState = EmptyBlock;

export function Notice({
  tone = "info",
  title,
  shake = false,
  children,
}: {
  tone?: "info" | "warn" | "danger" | "success";
  title?: string;
  shake?: boolean;
  children?: ReactNode;
}) {
  const tones = {
    info: "border-accent/20 bg-accentSoft/70 text-inkSoft",
    warn: "border-caution/25 bg-cautionSoft/90 text-inkSoft",
    danger: "border-negative/25 bg-negativeSoft/90 text-inkSoft",
    success: "border-positive/25 bg-positiveSoft/90 text-inkSoft",
  } as const;
  return (
    <div
      className={clsx(
        "rounded-subcard border px-3.5 py-2.5 text-label",
        shake ? "animate-qp-shake" : "animate-qp-fade-up",
        tones[tone],
      )}
    >
      {title ? <div className="font-semibold text-ink">{title}</div> : null}
      {children ? <div className={clsx(title && "mt-0.5")}>{children}</div> : null}
    </div>
  );
}

/* ------------------------------- page head ---------------------------- */

export function PageHead({
  title,
  stage,
  subtitle,
  meta,
  action,
}: {
  title: string;
  stage?: string;
  subtitle?: ReactNode;
  meta?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {stage ? (
          <div className="mb-1 text-nano font-semibold tracking-[0.06em] text-accentStrong/90">
            {stage}
          </div>
        ) : null}
        <h1 className="text-h1 font-bold tracking-tight text-ink">{title}</h1>
        {subtitle ? (
          <p className="mt-1 max-w-[780px] text-body leading-relaxed text-inkSoft">{subtitle}</p>
        ) : null}
        {meta ? <div className="mt-1.5">{meta}</div> : null}
      </div>
      {action ? <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div> : null}
    </div>
  );
}

/* -------------------------------- tables ------------------------------ */

export function TableWrap({
  children,
  minWidth = "min-w-[640px]",
  tableClassName,
}: {
  children: ReactNode;
  minWidth?: string;
  /** 追加到 <table> 的样式（例如 table-fixed 固定列宽，避免关键列被挤出可视区）。 */
  tableClassName?: string;
}) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="数据表格"
      className="w-full max-w-full overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
    >
      <table className={clsx("w-full border-collapse text-body", minWidth, tableClassName)}>
        {children}
      </table>
    </div>
  );
}

export const FinancialTable = TableWrap;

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
        "whitespace-nowrap border-b border-line bg-[#EBF3FC]/85 px-3 py-2 text-micro font-semibold tracking-wide text-muted dark:bg-[#112238]/90",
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
        "border-b border-line/70 px-3 py-2 align-middle text-inkSoft",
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
  accent: "bg-accentSoft text-accentStrong",
  neutral: "bg-[#E7F0FA] text-inkSoft dark:bg-[#172C48]",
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
      className={clsx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-pill px-2 py-0.5 text-micro font-medium",
        PILL_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export const StatusPill = Pill;

/* ------------------------------- sparkline ---------------------------- */

/** Glacier Glass SVG chart strokes (matched to semantic palette). */
const SPARK_TONES = {
  positive: "#13834F",
  negative: "#D74459",
  accent: "#2486EC",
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
  const { marketColors } = usePreferences();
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
  const stroke =
    resolvedTone === "positive"
      ? marketColors.up
      : resolvedTone === "negative"
        ? marketColors.down
        : SPARK_TONES.accent;

  // Break the series into contiguous runs: a null ends a run, never interpolates.
  const segments: { x: number; y: number }[][] = [];
  if (hasEnough) {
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
  const isolatedPoints = segments.filter((seg) => seg.length === 1).map((seg) => seg[0]);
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
            <stop offset="0%" stopColor={stroke} stopOpacity={0.26} />
            <stop offset="100%" stopColor={stroke} stopOpacity={0.01} />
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
            strokeWidth={1.7}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {isolatedPoints.map((p, i) => (
            <circle key={i} cx={round(p.x)} cy={round(p.y)} r={1.35} fill={stroke} stroke="none" />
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
          className="text-lineStrong"
        />
      )}
    </svg>
  );
}

/* -------------------------- form & kpi primitives -------------------------- */

/** Unified Glacier Glass text/number input primitive (replaces legacy components/ui/input). */
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className, type = "text", ...rest }, ref) {
    return (
      <input
        ref={ref}
        type={type}
        className={clsx(
          "flex min-h-[38px] w-full rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-label text-ink shadow-sm transition-colors duration-fast placeholder:text-mutedSoft focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/25 disabled:cursor-not-allowed disabled:opacity-50",
          className,
        )}
        {...rest}
      />
    );
  },
);

export type KpiTone = "default" | "up" | "down" | "positive" | "negative" | "accent" | "caution";

const KPI_TONE_CLASS: Record<KpiTone, string> = {
  default: "text-ink",
  up: "text-up",
  down: "text-down",
  positive: "text-positive",
  negative: "text-negative",
  accent: "text-accentStrong",
  caution: "text-caution",
};

/** Compact Glacier subcard KPI tile with strict tabular-nums alignment and optional icon/subtext. */
export function KpiCard({
  label,
  value,
  sub,
  icon,
  tone = "default",
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: KpiTone;
  className?: string;
}) {
  return (
    <div className={clsx("rounded-subcard border border-line bg-panelSolid p-3", className)}>
      <div className="flex items-center justify-between gap-2 text-nano text-muted">
        <span className="truncate">{label}</span>
        {icon ? <span className="shrink-0">{icon}</span> : null}
      </div>
      <div className={clsx("num mt-1 text-title font-bold leading-tight", KPI_TONE_CLASS[tone])}>
        {value}
      </div>
      {sub ? <div className="num mt-0.5 text-nano text-muted">{sub}</div> : null}
    </div>
  );
}

/** Unified permission boundary banner for public/local read-only vs admin actions. */
export function PermissionNotice({
  title,
  description,
  loginHref,
  loginLabel = "前往登录",
  className,
}: {
  title: string;
  description: ReactNode;
  loginHref?: string;
  loginLabel?: string;
  className?: string;
}) {
  return (
    <div
      role="status"
      className={clsx(
        "flex flex-wrap items-center justify-between gap-3 rounded-subcard border border-accent/25 bg-accentSoft/60 px-3.5 py-2.5 text-micro text-inkSoft",
        className,
      )}
    >
      <div className="flex min-w-0 items-start gap-2">
        <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accentStrong" aria-hidden />
        <div className="min-w-0">
          <div className="font-semibold text-ink">{title}</div>
          <div className="mt-0.5 leading-relaxed text-muted">{description}</div>
        </div>
      </div>
      {loginHref ? (
        <Button size="sm" variant="secondary" href={loginHref}>
          {loginLabel}
        </Button>
      ) : null}
    </div>
  );
}

