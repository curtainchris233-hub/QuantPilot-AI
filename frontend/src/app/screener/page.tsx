"use client";

import { Suspense, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { SegmentedTabs, LoadingBlock } from "@/components/ui";
import { useScreenerData } from "@/features/screener/useScreenerData";
import { ScreenerHeader, ScreenerToolbar, type ScreenerViewTab } from "@/features/screener/ScreenerToolbar";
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

const SCREENER_VIEW_TABS: { id: ScreenerViewTab; label: string }[] = [
  { id: "watchlist", label: "我的自选" },
  { id: "market", label: "市场选股" },
  { id: "themes", label: "行业主题" },
  { id: "patterns", label: "形态扫描" },
];

function syncScreenerUrl(tab: ScreenerViewTab, themeId?: string | null) {
  if (typeof window === "undefined") return;
  try {
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tab);
    if (themeId) url.searchParams.set("theme", themeId);
    else url.searchParams.delete("theme");
    const nextUrl = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", nextUrl);
  } catch {
    /* ignore */
  }
}

/**
 * 02 行情与选股 `/screener` (B03 — 02-行情与选股.png)
 *
 * 4 个子视图（我的自选 | 市场选股 | 行业主题 | 形态扫描）+ 单一顶部横向筛选栏 + 68:32 列表与预览分栏。
 * 移除重复的左侧筛选栏，消除同一页双筛选器混乱。
 */
function ScreenerInner() {
  const sp = useSearchParams();
  const data = useScreenerData();
  const [coverageOpen, setCoverageOpen] = useState(false);

  const initialTab = ((): ScreenerViewTab => {
    const raw = (sp.get("tab") || "market").toLowerCase();
    if (raw === "watchlist" || raw === "themes" || raw === "patterns") return raw;
    return "market";
  })();
  const [viewTab, setViewTab] = useState<ScreenerViewTab>(initialTab);

  useEffect(() => {
    const raw = (sp.get("tab") || "").toLowerCase();
    const themeParam = (sp.get("theme") || "").trim();
    if (raw === "watchlist" || raw === "market" || raw === "themes" || raw === "patterns") {
      setViewTab(raw);
      if (raw === "watchlist" && data.form.pool !== "watchlist:all") {
        data.selectPool("watchlist:all");
      }
    }
    if (themeParam && data.form.pool.toLowerCase() !== themeParam.toLowerCase()) {
      setViewTab("market");
      data.selectTheme(themeParam);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp]);

  const handleTabChange = (next: ScreenerViewTab) => {
    setViewTab(next);
    syncScreenerUrl(next);
    if (next === "watchlist") {
      data.selectPool("watchlist:all");
    } else if (next === "market" && (data.form.pool === "watchlist:all" || data.form.pool.startsWith("group:"))) {
      data.selectMarket("us");
    }
  };

  const handleSelectThemeFromRotation = (themeId: string) => {
    const cleanId = themeId.replace(/^theme:/i, "");
    setViewTab("market");
    syncScreenerUrl("market", cleanId);
    data.selectTheme(cleanId);
  };

  const effectiveWatchlistTotal = data.canAccessPrivate
    ? (data.universe?.watchlist_total ?? data.watchSet.size)
    : data.watchSet.size;

  return (
    <div className="min-w-0 space-y-3">
      <ScreenerHeader data={data} viewTab={viewTab} />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-1">
        <SegmentedTabs
          ariaLabel="行情与选股视图"
          value={viewTab}
          onChange={handleTabChange}
          items={SCREENER_VIEW_TABS}
          variant="underline"
        />
      </div>

      {viewTab === "watchlist" || viewTab === "market" ? (
        <>
          <div data-design-region="筛选栏" className="glass-card p-2.5">
            <ScreenerToolbar data={data} viewTab={viewTab} />
          </div>

          <div className="grid min-w-0 grid-cols-1 gap-3.5 xl:grid-cols-[68fr_32fr] xl:items-start">
            <ScreenerResultsPanel data={data} className="min-w-0" />
            <ScreenerPreviewPanel data={data} className="hidden min-w-0 md:flex" />
          </div>
        </>
      ) : null}

      {viewTab === "themes" ? (
        <div data-design-region="行业主题">
          <ThemeRotationCard onSelectTheme={handleSelectThemeFromRotation} />
        </div>
      ) : null}

      {viewTab === "patterns" ? (
        <div data-design-region="形态扫描" className="space-y-3.5">
          <PatternRadarPanel
            watchlistGroups={data.watchlistGroups}
            watchlistTotal={effectiveWatchlistTotal}
            defaultUniverseRef={!data.canAccessPrivate && data.watchSet.size > 0 ? "watchlist:all" : undefined}
          />
          <AnomalyRadarCard />
        </div>
      ) : null}

      <ScreenerCoverageCard
        capabilities={data.capabilities}
        open={coverageOpen}
        onToggle={() => setCoverageOpen((v) => !v)}
        loading={data.universeLoading}
      />
    </div>
  );
}

export default function ScreenerPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在加载行情与选股…" rows={5} />}>
      <ScreenerInner />
    </Suspense>
  );
}
