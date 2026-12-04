"use client";

import { useId, type ReactNode } from "react";
import clsx from "clsx";
import { ArrowDown, ArrowUp, Check, ChevronDown, ChevronsUpDown } from "lucide-react";
import { Badge, Th, fmtNumber } from "@/components/ui";
import { Collapsible } from "@/components/motion";
import { scoreTone } from "./screenerHelpers";

/* ------------------------------------------------------------- capability */

export function CapBadge({ ok, naLabel = "规划/降级" }: { ok: boolean; naLabel?: string }) {
  if (ok) return <Badge tone="positive">已支持</Badge>;
  return <Badge tone="neutral">{naLabel}</Badge>;
}

/* ----------------------------------------------------------------- sorting */

export function SortableTh({
  label,
  col,
  activeCol,
  desc,
  onToggle,
  align = "right",
  title,
}: {
  label: string;
  col: string;
  activeCol: string;
  desc: boolean;
  onToggle: (c: string) => void;
  align?: "left" | "right" | "center";
  title?: string;
}) {
  const active = activeCol === col;
  return (
    <Th align={align} className="px-1.5">
      <button
        type="button"
        onClick={() => onToggle(col)}
        title={title || `按${label}排序`}
        aria-label={`按${label}排序${active ? (desc ? "（当前降序）" : "（当前升序）") : ""}`}
        className={clsx(
          "pressable inline-flex items-center gap-0.5 font-semibold hover:text-accentStrong",
          align === "right" ? "justify-end" : "justify-start",
          active ? "text-accentStrong" : "text-inkSoft",
        )}
      >
        <span>{label}</span>
        {active ? (
          desc ? (
            <ArrowDown className="h-3 w-3" aria-hidden />
          ) : (
            <ArrowUp className="h-3 w-3" aria-hidden />
          )
        ) : (
          <ChevronsUpDown className="h-3 w-3 opacity-45" aria-hidden />
        )}
      </button>
    </Th>
  );
}

/* ------------------------------------------------------------------ scores */

export function ScoreBadge({ value, unavailable }: { value: number | null | undefined; unavailable?: boolean }) {
  if (unavailable || value === null || value === undefined || !Number.isFinite(value)) {
    return <span className="text-micro text-muted">不可用</span>;
  }
  const tone = scoreTone(value);
  return (
    <span
      className={clsx(
        "num inline-flex min-w-[46px] items-center justify-center rounded-control px-1.5 py-0.5 text-label font-semibold",
        tone === "positive" && "bg-positiveSoft text-positive",
        tone === "accent" && "bg-accentSoft text-accentStrong",
        tone === "caution" && "bg-cautionSoft text-caution",
        tone === "neutral" && "bg-panelAlt text-inkSoft",
      )}
    >
      {fmtNumber(value, 1)}
    </span>
  );
}

export function ScoreText({
  value,
  unavailable,
  title,
}: {
  value: number | null | undefined;
  unavailable?: boolean;
  title?: string;
}) {
  if (unavailable || value === null || value === undefined || !Number.isFinite(value)) {
    return (
      <span className="text-micro text-muted" title={title}>
        不可用
      </span>
    );
  }
  return (
    <span className="num text-label text-inkSoft" title={title}>
      {fmtNumber(value, 1)}
    </span>
  );
}

/* -------------------------------------------------------- filter controls */

export function FilterSection({
  title,
  open,
  onToggle,
  children,
  hint,
}: {
  title: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
  hint?: ReactNode;
}) {
  const panelId = useId();
  return (
    <div className="border-b border-line/80 last:border-b-0">
      <h3 className="m-0">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={panelId}
          className="flex w-full items-center justify-between gap-2 px-4 py-1.5 text-left"
        >
          <span className="text-label font-semibold text-ink">{title}</span>
          <ChevronDown
            className={clsx(
              "h-4 w-4 shrink-0 text-muted transition-transform duration-fast",
              !open && "-rotate-90",
            )}
            aria-hidden
          />
        </button>
      </h3>
      <Collapsible open={open}>
        <div id={panelId} className="px-4 pb-2">
          {children}
          {hint ? <p className="mt-1.5 text-nano leading-relaxed text-muted">{hint}</p> : null}
        </div>
      </Collapsible>
    </div>
  );
}

export function ChoiceRow({
  label,
  count,
  checked,
  onSelect,
  title,
}: {
  label: string;
  count?: number | null;
  checked: boolean;
  onSelect: () => void;
  title?: string;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      title={title}
      onClick={onSelect}
      className={clsx(
        "flex w-full items-center gap-2 rounded-control px-1 py-0.5 text-left transition-colors duration-fast",
        "hover:bg-accent/[0.06] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus",
      )}
    >
      <span
        aria-hidden
        className={clsx(
          "flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] border transition-colors duration-fast",
          checked ? "border-accent bg-accent text-onAccent" : "border-lineStrong bg-panelSolid",
        )}
      >
        {checked ? <Check className="h-3 w-3" strokeWidth={3} /> : null}
      </span>
      <span className={clsx("min-w-0 flex-1 truncate text-label", checked ? "font-medium text-ink" : "text-inkSoft")}>
        {label}
      </span>
      {typeof count === "number" ? (
        <span className="num hidden shrink-0 text-micro text-muted 2xl:inline">({count})</span>
      ) : null}
    </button>
  );
}

export function RangeField({
  label,
  kind,
  value,
  onChange,
  showLabel = false,
}: {
  label: string;
  kind: "min" | "max";
  value: string;
  onChange: (next: string) => void;
  showLabel?: boolean;
}) {
  const inputId = useId();
  const numeric = Number(value);
  const current = value !== "" && Number.isFinite(numeric) ? Math.max(0, Math.min(100, numeric)) : 0;
  const unlimited = value === "" || current === 0;
  return (
    <div className="space-y-0.5">
      <div className="flex items-center justify-between gap-2 text-nano leading-4">
        <label htmlFor={inputId} className={clsx("font-medium text-inkSoft", !showLabel && "sr-only")}>
          {label}
        </label>
        <span className="num text-muted">{unlimited ? "不限" : `${kind === "min" ? "≥" : "≤"} ${current} 分`}</span>
      </div>
      <input
        id={inputId}
        type="range"
        min={0}
        max={100}
        step={1}
        value={current}
        aria-valuetext={unlimited ? "不限" : `${kind === "min" ? "不低于" : "不高于"} ${current} 分`}
        onChange={(e) => {
          const next = Number(e.target.value);
          onChange(next === 0 ? "" : String(next));
        }}
        className="h-1.5 w-full cursor-pointer accent-accent"
      />

    </div>
  );
}
