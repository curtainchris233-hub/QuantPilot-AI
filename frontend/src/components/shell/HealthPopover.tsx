"use client";

import Link from "next/link";
import clsx from "clsx";
import { RefreshCw, X } from "lucide-react";
import { relativeTimeZh } from "@/lib/format";
import { classifyHealthStatus } from "@/lib/healthPresentation";

export interface ShellSubsystemRow {
  key: string;
  name: string;
  status: string;
  desc: string;
}

export function HealthPopover({
  healthStatusLabelZh,
  healthImpactNoteZh,
  lastHealthCheckedAt,
  probeLatencyMs,
  probingHealth,
  subsystemRows,
  onProbe,
  onClose,
}: {
  healthStatusLabelZh: string;
  healthImpactNoteZh: string;
  lastHealthCheckedAt: string | null;
  probeLatencyMs?: number | null;
  probingHealth: boolean;
  subsystemRows: ShellSubsystemRow[];
  onProbe: () => void;
  onClose: () => void;
}) {
  return (
    <div
      role="dialog"
      aria-label="系统运行状态详情"
      className="glass-card-dense absolute bottom-full left-2 z-50 mb-2 w-[min(320px,calc(100vw-24px))] p-3 shadow-raised"
    >
      <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
        <div className="min-w-0">
          <div className="text-label font-semibold text-ink">{healthStatusLabelZh}</div>
          <div className="num text-nano text-muted">
            检查时间：{lastHealthCheckedAt ? relativeTimeZh(lastHealthCheckedAt) : "检测中"}
            {typeof probeLatencyMs === "number" ? ` · 响应 ${probeLatencyMs.toFixed(0)}ms` : ""}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={onProbe}
            disabled={probingHealth}
            aria-label="立即重新检查系统状态"
            className="pressable flex h-8 w-8 items-center justify-center rounded-pill border border-line bg-panelAlt text-inkSoft hover:text-accentStrong disabled:opacity-50"
          >
            <RefreshCw className={clsx("h-3.5 w-3.5", probingHealth && "qp-spinner")} aria-hidden />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭系统状态详情"
            className="pressable flex h-8 w-8 items-center justify-center rounded-pill text-muted hover:bg-panelAlt hover:text-ink"
          >
            <X className="h-3.5 w-3.5" aria-hidden />
          </button>
        </div>
      </div>
      <p className="mt-2 text-nano leading-relaxed text-muted" aria-live="polite">
        {healthImpactNoteZh}
      </p>
      <ul className="mt-2 max-h-[260px] space-y-1.5 overflow-y-auto pr-0.5" aria-label="子系统状态明细">
        {subsystemRows.map((row) => {
          const presentation = classifyHealthStatus(row.status);
          const badgeClass =
            presentation.tone === "positive"
              ? "bg-positiveSoft text-positive"
              : presentation.tone === "caution"
                ? "bg-cautionSoft text-caution"
                : presentation.tone === "negative"
                  ? "bg-negativeSoft text-negative"
                  : presentation.tone === "accent"
                    ? "bg-accentSoft text-accentStrong"
                    : "bg-panelAlt text-muted";
          return (
            <li
              key={row.key}
              className="rounded-control border border-line/75 bg-panelAlt/75 px-2.5 py-1.5 text-micro"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-ink">{row.name}</span>
                <span
                  title={row.status ? `后端状态：${row.status}` : "后端未返回状态"}
                  className={clsx(
                    "rounded-pill px-1.5 py-0.5 text-nano font-semibold",
                    badgeClass,
                  )}
                >
                  {presentation.labelZh}
                </span>
              </div>
              <div className="mt-0.5 text-nano text-muted">{row.desc}</div>
            </li>
          );
        })}
      </ul>
      <div className="mt-2.5 flex items-center justify-between border-t border-line pt-2 text-micro">
        <Link
          href="/settings"
          onClick={onClose}
          className="font-medium text-accentStrong hover:underline"
        >
          前往系统设置与诊断 →
        </Link>
      </div>
    </div>
  );
}
