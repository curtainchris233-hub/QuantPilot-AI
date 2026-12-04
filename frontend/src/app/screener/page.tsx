"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { useScreenerData } from "@/features/screener/useScreenerData";
import { ScreenerHeader, ScreenerToolbar } from "@/features/screener/ScreenerToolbar";
import { ScreenerFilterPanel } from "@/features/screener/ScreenerFilterPanel";
import { ScreenerResultsPanel } from "@/features/screener/ScreenerResultsPanel";
import { ScreenerPreviewPanel } from "@/features/screener/ScreenerPreviewPanel";
import { ScreenerCoverageCard } from "@/features/screener/ScreenerCoverageCard";

const PatternRadarPanel = dynamic(
  () => import("@/components/PatternRadarPanel").then((m) => m.PatternRadarPanel),
  { loading: () => <div className="glass-card min-h-[200px] p-4" /> },
);
const ThemeRotationCard = dynamic(
  () => import("@/components/ThemeRotationCard").then((m) => m.ThemeRotationCard),
  { loading: () => <div className="glass-card min-h-[240px] p-4" /> },
);
const AnomalyRadarCard = dynamic(
  () => import("@/components/AnomalyRadarCard").then((m) => m.AnomalyRadarCard),
  { loading: () => <div className="glass-card min-h-[200px] p-4" /> },
);

/**
 * 01 选股雷达 /screener
 * 首屏严格按已批准设计：左筛选（18%）｜中结果表（55%）｜右标的预览（27%）。
 * 原有形态雷达、主题轮动、异动雷达与跨市场覆盖说明保留在首屏之下，能力不减。
 */
export default function ScreenerPage() {
  const data = useScreenerData();
  const [coverageOpen, setCoverageOpen] = useState(false);

  return (
    <div className="min-w-0 space-y-3">
      <ScreenerHeader data={data} />
      <ScreenerToolbar data={data} />

      <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-[18fr_55fr_27fr] xl:items-start">
        <ScreenerFilterPanel data={data} className="min-w-0" />
        <ScreenerResultsPanel data={data} className="min-w-0" />
        <ScreenerPreviewPanel data={data} className="hidden min-w-0 md:flex" />
      </div>

      <PatternRadarPanel
        watchlistGroups={data.watchlistGroups}
        watchlistTotal={data.universe?.watchlist_total ?? null}
      />
      <ThemeRotationCard />
      <AnomalyRadarCard limit={8} />

      <ScreenerCoverageCard
        capabilities={data.capabilities}
        open={coverageOpen}
        onToggle={() => setCoverageOpen((v) => !v)}
        loading={data.universeLoading}
      />
    </div>
  );
}
