"use client";

import Link from "next/link";
import clsx from "clsx";
import { RefreshCw } from "lucide-react";
import { relativeTimeZh } from "@/lib/format";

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
      className="glass-card-dense absolute bottom-full left-3 z-50 mb-2 w-[300px] p-3 shadow-raised"
    >
      <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
        <div>
          <div className="text-label font-semibold text-ink">{healthStatusLabelZh}</div>
          <div className="num text-[10px] text-muted">
            检查时间：{lastHealthCheckedAt ? relativeTimeZh(lastHealthCheckedAt) : "检测中"}
            {typeof probeLatencyMs === "number" ? ` · 响应 ${probeLatencyMs.toFixed(0)}ms` : ""}
          </div>
        </div>
        <button
          type="button"
          onClick={onProbe}
          disabled={probingHealth}
          aria-label="立即重新检查系统状态"
          className="pressable rounded-pill border border-line bg-panelAlt p-1.5 text-inkSoft hover:text-accentStrong disabled:opacity-50"
        >
          <RefreshCw className={clsx("h-3.5 w-3.5", probingHealth && "qp-spinner")} aria-hidden />
        </button>
      </div>
      <p className="mt-2 text-[11px] leading-relaxed text-muted">{healthImpactNoteZh}</p>
      <ul className="mt-2 max-h-[260px] space-y-1.5 overflow-y-auto pr-0.5">
        {subsystemRows.map((row) => {
          const st = String(row.status || "").toUpperCase();
          const ok =
            st === "OK" ||
            st === "HEALTHY" ||
            st === "READY" ||
            st === "ACTIVE" ||
            st === "ADMIN" ||
            st === "LOCAL_OWNER" ||
            st === "LOCAL_RESEARCH" ||
            st === "LOCAL_DEV" ||
            st === "PUBLIC_READ_ONLY";
          const warn =
            st === "DEGRADED" ||
            st === "STANDBY" ||
            st === "RESTRICTED" ||
            st === "STALE" ||
            st === "DISABLED_LOCAL" ||
            st === "UNCONFIGURED";
          return (
            <li
              key={row.key}
              className="rounded-control border border-line/75 bg-panelAlt/75 px-2.5 py-1.5 text-micro"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-ink">{row.name}</span>
                <span
                  className={clsx(
                    "rounded-pill px-1.5 py-0.5 text-[10px] font-semibold",
                    ok
                      ? "bg-positiveSoft text-positive"
                      : warn
                        ? "bg-cautionSoft text-caution"
                        : "bg-negativeSoft text-negative",
                  )}
                >
                  {ok ? "正常" : warn ? "待命/受限" : "异常"}
                </span>
              </div>
              <div className="mt-0.5 text-[10.5px] text-muted">{row.desc}</div>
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
