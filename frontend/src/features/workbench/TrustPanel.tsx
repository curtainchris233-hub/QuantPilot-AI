"use client";

import { memo } from "react";
import Link from "next/link";
import { ShieldCheck } from "lucide-react";
import type { PulseCard, WatchlistQuote } from "@/lib/api";
import { Card, Pill, type PillTone } from "@/components/ui";

export const TrustPanel = memo(function TrustPanel({
  watchItems,
  pulseCards,
}: {
  watchItems: WatchlistQuote[];
  pulseCards: PulseCard[];
}) {
  const stats = { REALTIME: 0, DELAYED: 0, EOD: 0, STALE: 0, DEFERRED: 0, UNAVAILABLE: 0, UNKNOWN: 0 };
  const all = [...watchItems, ...pulseCards];
  for (const q of all) {
    const k = q.quality_status;
    if (
      k === "REALTIME" ||
      k === "DELAYED" ||
      k === "EOD" ||
      k === "STALE" ||
      k === "DEFERRED" ||
      k === "UNAVAILABLE"
    ) {
      stats[k] += 1;
    } else {
      stats.UNKNOWN += 1;
    }
  }
  const rows: { label: string; tone: PillTone; value: number }[] = [
    { label: "实时", tone: "positive", value: stats.REALTIME },
    { label: "延迟", tone: "caution", value: stats.DELAYED },
    { label: "收盘", tone: "neutral", value: stats.EOD },
    { label: "缓存", tone: "caution", value: stats.STALE },
    ...(stats.DEFERRED > 0 ? [{ label: "按需加载", tone: "neutral" as PillTone, value: stats.DEFERRED }] : []),
    { label: "不可用", tone: "negative", value: stats.UNAVAILABLE },
  ];

  return (
    <Card className="px-4 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2.5 text-micro">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
            <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
            数据质量与可信度分布
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            {rows.map((r) => (
              <Pill key={r.label} tone={r.value > 0 ? r.tone : "neutral"}>
                {r.label} <span className="num font-semibold">{r.value}</span>
              </Pill>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-3 text-nano text-muted">
          <span className="hidden sm:inline">缺失行情显式标注「不可用」，绝不伪造 0 或假曲线</span>
          <Link href="/settings" className="font-medium text-accentStrong hover:underline">
            数据源健康 →
          </Link>
        </div>
      </div>
    </Card>
  );
});
