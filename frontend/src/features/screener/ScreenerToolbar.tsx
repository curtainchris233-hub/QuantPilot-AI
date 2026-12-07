"use client";

import clsx from "clsx";
import { RefreshCw, Search, SlidersHorizontal, RotateCcw } from "lucide-react";
import { Pill } from "@/components/ui";
import { ByokTriggerButton } from "@/components/ByokLocalVaultCard";
import { usePrefersReducedMotion } from "@/lib/motion";
import { useViewer } from "@/lib/viewer";
import { MARKET_GROUPS, SORT_OPTIONS, groupOfPool, poolsOfGroup } from "./screenerHelpers";
import type { ScreenerData } from "./useScreenerData";

export const SELECT_CLS =
  "h-9 max-w-full rounded-control border border-line bg-panelSolid px-2.5 text-label text-ink outline-none transition-colors duration-fast hover:border-accent/45 focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function useDataStatus(data: ScreenerData): {
  label: string;
  tone: "positive" | "caution" | "negative" | "neutral" | "accent";
} {
  const { result, busy, stats } = data;
  if (result.state === "loading") return { label: "正在扫描股票池", tone: "neutral" };
  if (result.state === "error") return { label: "扫描失败", tone: "negative" };
  if (busy) return { label: "刷新中", tone: "neutral" };
  const quality = stats.quality;
  if (quality.includes("REALTIME")) return { label: "含实时行情", tone: "positive" };
  if (quality.includes("DELAYED")) return { label: "延迟行情", tone: "caution" };
  if (quality.includes("EOD")) return { label: "收盘快照", tone: "neutral" };
  if (quality.length > 0) return { label: "行情质量未标注", tone: "neutral" };
  return { label: "暂无行情", tone: "neutral" };
}

function formatHm(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 页面标题行：真实数据状态 + 更新时间 + 重新扫描。 */
export function ScreenerHeader({ data }: { data: ScreenerData }) {
  const status = useDataStatus(data);
  const { result, busy, refresh, stats, activePoolLabel } = data;
  const { accessTier } = useViewer();
  const reduced = usePrefersReducedMotion();
  const asOf = formatHm(result.state === "ready" ? result.data.as_of : null);

  return (
    <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
        <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">行情与选股</h1>
        <Pill tone={status.tone}>{status.label}</Pill>
        <span className="text-micro text-muted">
          基于后端真实三维评分筛选，当前标的池「
          <span className="font-medium text-inkSoft">{activePoolLabel}</span>」符合条件{" "}
          <span className="num font-semibold text-inkSoft">{stats.matched}</span> 只
        </span>
      </div>
      <div className="flex items-center gap-2">
        {accessTier === "PUBLIC_READ_ONLY" ? <ByokTriggerButton /> : null}
        <span className="num text-nano text-muted">
          {asOf ? `数据更新 ${asOf}` : "数据更新时间未知"}
        </span>
        <button
          type="button"
          onClick={refresh}
          disabled={busy}
          aria-label="重新扫描当前股票池"
          title="重新扫描当前股票池（真实接口）"
          className={clsx(
            "pressable flex h-8 w-8 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong disabled:cursor-not-allowed disabled:opacity-60",
          )}
        >
          <RefreshCw className={clsx("h-4 w-4", busy && !reduced && "qp-spinner")} aria-hidden />
        </button>
      </div>
    </div>
  );
}

/** 工具条：市场、股票池、主题、搜索、排序、更多筛选、重置。 */
export function ScreenerToolbar({ data }: { data: ScreenerData }) {
  const {
    form,
    markets,
    themes,
    watchlistGroups,
    selectMarket,
    selectPool,
    selectTheme,
    search,
    setSearch,
    handleSortFieldChange,
    patchThresholds,
    resetFilters,
    advancedOpen,
    setAdvancedOpen,
    setPanelOpen,
    panelOpen,
  } = data;

  const group = groupOfPool(form.pool, markets);
  const poolLabel =
    [...markets, ...watchlistGroups].find((p) => p.id.toLowerCase() === form.pool.toLowerCase())?.label_zh || "";
  const themeActive = !group && !form.pool.startsWith("group:") && form.pool !== "watchlist:all";
  const watchActive = form.pool.startsWith("group:") || form.pool === "watchlist:all";
  const currentPools = group ? poolsOfGroup(markets, group) : [];

  return (
    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1.5">
      <label className="flex items-center gap-1.5 text-label font-medium text-inkSoft">
        <span className="whitespace-nowrap">市场：</span>
        <select
          className={SELECT_CLS}
          aria-label="选择市场"
          value={group ?? "__derived"}
          onChange={(e) => {
            const next = e.target.value;
            if (next === "__derived") return;
            selectMarket(next as (typeof MARKET_GROUPS)[number]["id"]);
          }}
        >
          {group === null ? (
            <option value="__derived">{themeActive ? "由主题池决定" : "由自选分组决定"}</option>
          ) : null}
          {MARKET_GROUPS.map((g) => (
            <option key={g.id} value={g.id}>
              {g.label}
            </option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-1.5 text-label font-medium text-inkSoft">
        <span className="whitespace-nowrap">股票池：</span>
        <select
          className={clsx(SELECT_CLS, "max-w-[220px]")}
          aria-label="选择股票池"
          value={themeActive ? "__theme" : form.pool}
          onChange={(e) => {
            const next = e.target.value;
            if (next === "__theme") return;
            selectPool(next);
          }}
        >
          {themeActive ? <option value="__theme">由主题池决定</option> : null}
          {group
            ? currentPools.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label_zh}
                  {p.symbols?.length ? `（${p.symbols.length} 只）` : ""}
                </option>
              ))
            : null}
          {watchActive && poolLabel ? <option value={form.pool}>{poolLabel}</option> : null}
          {watchlistGroups.length > 0 ? (
            <optgroup label="我的自选分组">
              {watchlistGroups.map((wg) => (
                <option key={wg.id} value={wg.id}>
                  {wg.label_zh}
                  {typeof wg.count === "number" ? `（${wg.count} 只）` : ""}
                </option>
              ))}
              <option value="watchlist:all">全部自选池</option>
            </optgroup>
          ) : null}
        </select>
      </label>

      <label className="flex items-center gap-1.5 text-label font-medium text-inkSoft">
        <span className="whitespace-nowrap">主题：</span>
        <select
          className={clsx(SELECT_CLS, "max-w-[190px]")}
          aria-label="选择产业主题"
          value={themeActive ? form.pool : ""}
          onChange={(e) => selectTheme(e.target.value)}
        >
          <option value="">全部主题</option>
          {themes.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label_zh}
              {t.symbols?.length ? `（${t.symbols.length} 只）` : ""}
            </option>
          ))}
        </select>
      </label>

      <label className="relative flex min-w-[150px] flex-1 items-center md:max-w-[320px]">
        <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-muted" aria-hidden />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="在当前结果中搜索股票"
          placeholder="搜索股票/代码/名称"
          className="h-9 w-full rounded-control border border-line bg-panelSolid pl-8 pr-2.5 text-label text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-focus/30"
        />
      </label>

      <button
        type="button"
        role="switch"
        aria-checked={form.complete_analysis_only}
        aria-label="仅完整分析"
        title="只显示适用财务输入与风险输入均无缺失的标的"
        onClick={() =>
          patchThresholds({ complete_analysis_only: !form.complete_analysis_only })
        }
        className={clsx(
          "pressable inline-flex h-9 items-center gap-2 rounded-control border px-3 text-label font-medium transition-colors duration-fast focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
          form.complete_analysis_only
            ? "border-accent bg-accentSoft text-accentStrong"
            : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
        )}
      >
        <span
          aria-hidden
          className={clsx(
            "relative inline-flex h-4 w-7 shrink-0 items-center rounded-pill transition-colors",
            form.complete_analysis_only ? "bg-accent" : "bg-lineStrong",
          )}
        >
          <span
            className={clsx(
              "absolute h-3 w-3 rounded-full bg-white shadow-sm transition-transform",
              form.complete_analysis_only ? "translate-x-3.5" : "translate-x-0.5",
            )}
          />
        </span>
        仅完整分析
      </button>

      <label className="flex items-center gap-1.5 text-label font-medium text-inkSoft">
        <span className="whitespace-nowrap">排序：</span>
        <select
          className={SELECT_CLS}
          aria-label="选择排序字段"
          value={form.sort_by}
          onChange={(e) => handleSortFieldChange(e.target.value)}
        >
          {SORT_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </label>

      <button
        type="button"
        onClick={() => {
          setAdvancedOpen(!advancedOpen);
          if (!panelOpen && !advancedOpen) setPanelOpen(true);
        }}
        aria-expanded={advancedOpen}
        className={clsx(
          "pressable inline-flex h-9 items-center gap-1.5 rounded-control border px-3 text-label font-medium",
          advancedOpen
            ? "border-accent bg-accentSoft text-accentStrong"
            : "border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong",
        )}
      >
        <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />
        更多筛选
      </button>

      <button
        type="button"
        onClick={resetFilters}
        className="pressable inline-flex h-9 items-center gap-1.5 rounded-control border border-transparent px-2.5 text-label font-medium text-inkSoft hover:bg-accent/8 hover:text-accentStrong"
      >
        <RotateCcw className="h-3.5 w-3.5" aria-hidden />
        重置
      </button>
    </div>
  );
}
