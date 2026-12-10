"use client";

import clsx from "clsx";
import { RefreshCw, Search, SlidersHorizontal, RotateCcw } from "lucide-react";
import { Pill } from "@/components/ui";
import { ByokTriggerButton } from "@/components/ByokLocalVaultCard";
import { usePrefersReducedMotion } from "@/lib/motion";
import { useViewer } from "@/lib/viewer";
import {
  MARKET_GROUPS,
  SORT_OPTIONS,
  groupOfPool,
  poolsOfGroup,
  scanStageLabel,
} from "./screenerHelpers";
import type { ScreenerData } from "./useScreenerData";

export type ScreenerViewTab = "watchlist" | "market" | "themes" | "patterns";

export const SELECT_CLS =
  "h-8 max-w-full rounded-control border border-line bg-panelSolid px-2 text-micro text-ink outline-none transition-colors duration-fast hover:border-accent/45 focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function useDataStatus(data: ScreenerData): {
  label: string;
  tone: "positive" | "caution" | "negative" | "neutral" | "accent";
} {
  const { result, busy, scanProgress, stats } = data;
  if (scanProgress) {
    return {
      label: `${scanStageLabel(scanProgress.stage)} ${scanProgress.done}/${Math.max(1, scanProgress.total)}`,
      tone: "accent",
    };
  }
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

const VIEW_HEADER_META: Record<
  ScreenerViewTab,
  { title: string; subtitle: string; showPoolControls: boolean }
> = {
  watchlist: {
    title: "我的自选",
    subtitle: "自选标的实时与收盘横截面",
    showPoolControls: true,
  },
  market: {
    title: "行情与选股",
    subtitle: "三维评分横截面筛选",
    showPoolControls: true,
  },
  themes: {
    title: "行业主题轮动",
    subtitle: "核心产业主线与行业板块相对强弱",
    showPoolControls: false,
  },
  patterns: {
    title: "形态扫描与异动",
    subtitle: "K 线结构共振扫描与近 2 年前瞻胜率检验",
    showPoolControls: false,
  },
};

/** 页面标题行：随当前激活子页动态展示最相关的简洁标题与操作。 */
export function ScreenerHeader({
  data,
  viewTab = "market",
}: {
  data: ScreenerData;
  viewTab?: ScreenerViewTab;
}) {
  const status = useDataStatus(data);
  const { result, busy, refresh, stats, activePoolLabel } = data;
  const { accessTier } = useViewer();
  const reduced = usePrefersReducedMotion();
  const asOf = formatHm(result.state === "ready" ? result.data.as_of : null);
  const meta = VIEW_HEADER_META[viewTab];

  return (
    <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
        <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">{meta.title}</h1>
        {meta.showPoolControls ? (
          <>
            <Pill tone={status.tone}>{status.label}</Pill>
            <span className="text-micro text-muted">
              <span className="font-medium text-inkSoft">{activePoolLabel}</span> · 命中{" "}
              <span className="num font-semibold text-inkSoft">{stats.matched}</span> 只
            </span>
          </>
        ) : (
          <span className="text-micro text-muted">{meta.subtitle}</span>
        )}
      </div>
      <div className="flex items-center gap-2">
        {accessTier === "PUBLIC_READ_ONLY" ? <ByokTriggerButton /> : null}
        {meta.showPoolControls ? (
          <>
            {asOf ? <span className="num text-nano text-muted">更新 {asOf}</span> : null}
            <button
              type="button"
              onClick={refresh}
              disabled={busy}
              aria-label="重新扫描当前股票池"
              title="重新扫描当前股票池"
              className={clsx(
                "pressable flex h-8 w-8 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong disabled:cursor-not-allowed disabled:opacity-60",
              )}
            >
              <RefreshCw className={clsx("h-4 w-4", busy && !reduced && "qp-spinner")} aria-hidden />
            </button>
          </>
        ) : null}
      </div>
    </div>
  );
}

/** 工具条：桌面端压缩为高密度单行布局（市场/股票池/主题/搜索/完整度/排序/更多筛选/重置）。 */
export function ScreenerToolbar({
  data,
  viewTab = "market",
}: {
  data: ScreenerData;
  viewTab?: ScreenerViewTab;
}) {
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
    applyPreset,
    resetFilters,
    advancedOpen,
    setAdvancedOpen,
    setPanelOpen,
    panelOpen,
    canAccessPrivate,
    savedPresets,
    savePreset,
    deletePreset,
  } = data;

  const group = groupOfPool(form.pool, markets);
  const poolLabel =
    [...markets, ...watchlistGroups].find((p) => p.id.toLowerCase() === form.pool.toLowerCase())?.label_zh ||
    (form.pool === "watchlist:all" ? (canAccessPrivate ? "全部自选池" : "本地自选股") : "");
  const themeActive = !group && !form.pool.startsWith("group:") && form.pool !== "watchlist:all";
  const watchActive = form.pool.startsWith("group:") || form.pool === "watchlist:all";
  const currentPools = group ? poolsOfGroup(markets, group) : [];

  const activeThresholdCount = [
    form.min_composite_score,
    form.min_investment_score,
    form.min_timing_score,
    form.max_risk_score,
    form.max_pe,
  ].filter((v) => v !== "" && v !== null && v !== undefined).length;

  return (
    <div className="space-y-2">
    <div className="flex flex-wrap items-center gap-1.5 xl:flex-nowrap">
      {viewTab !== "watchlist" ? (
        <label className="flex shrink-0 items-center gap-1 text-micro font-medium text-inkSoft">
          <span className="whitespace-nowrap text-muted">市场</span>
          <select
            className={clsx(SELECT_CLS, "w-[88px]")}
            aria-label="选择市场"
            value={group ?? "__derived"}
            onChange={(e) => {
              const next = e.target.value;
              if (next === "__derived") return;
              selectMarket(next as (typeof MARKET_GROUPS)[number]["id"]);
            }}
          >
            {group === null ? (
              <option value="__derived">{themeActive ? "按主题" : "按自选"}</option>
            ) : null}
            {MARKET_GROUPS.map((g) => (
              <option key={g.id} value={g.id}>
                {g.label}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      <label className="flex shrink-0 items-center gap-1 text-micro font-medium text-inkSoft">
        <span className="whitespace-nowrap text-muted">{viewTab === "watchlist" ? "分组" : "股池"}</span>
        <select
          className={clsx(SELECT_CLS, "max-w-[168px]")}
          aria-label="选择股票池"
          value={themeActive ? "__theme" : form.pool}
          onChange={(e) => {
            const next = e.target.value;
            if (next === "__theme") return;
            selectPool(next);
          }}
        >
          {themeActive ? <option value="__theme">由主题决定</option> : null}
          {group && viewTab !== "watchlist"
            ? currentPools.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label_zh}
                  {p.symbols?.length ? `（${p.symbols.length}）` : ""}
                </option>
              ))
            : null}
          {watchActive && poolLabel ? <option value={form.pool}>{poolLabel}</option> : null}
          {watchlistGroups.length > 0 ? (
            <optgroup label="我的自选分组">
              {watchlistGroups.map((wg) => (
                <option key={wg.id} value={wg.id}>
                  {wg.label_zh}
                  {typeof wg.count === "number" ? `（${wg.count}）` : ""}
                </option>
              ))}
              <option value="watchlist:all">全部自选池</option>
            </optgroup>
          ) : null}
        </select>
      </label>

      {viewTab !== "watchlist" ? (
        <label className="flex shrink-0 items-center gap-1 text-micro font-medium text-inkSoft">
          <span className="whitespace-nowrap text-muted">主题</span>
          <select
            className={clsx(SELECT_CLS, "max-w-[152px]")}
            aria-label="选择产业主题"
            value={themeActive ? form.pool : ""}
            onChange={(e) => selectTheme(e.target.value)}
          >
            <option value="">全部主题</option>
            {themes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label_zh}
                {t.symbols?.length ? `（${t.symbols.length}）` : ""}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      <label className="relative flex min-w-[130px] flex-1 items-center">
        <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-muted" aria-hidden />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="在当前结果中搜索股票"
          placeholder="代码或名称…"
          className="h-8 w-full rounded-control border border-line bg-panelSolid pl-8 pr-2 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-focus/30"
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
          "pressable inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-control border px-2.5 text-micro font-medium transition-colors duration-fast focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
          form.complete_analysis_only
            ? "border-accent bg-accentSoft text-accentStrong"
            : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
        )}
      >
        <span
          aria-hidden
          className={clsx(
            "relative inline-flex h-3.5 w-6 shrink-0 items-center rounded-pill transition-colors",
            form.complete_analysis_only ? "bg-accent" : "bg-lineStrong",
          )}
        >
          <span
            className={clsx(
              "absolute h-2.5 w-2.5 rounded-full bg-white shadow-sm transition-transform",
              form.complete_analysis_only ? "translate-x-3" : "translate-x-0.5",
            )}
          />
        </span>
        仅完整
      </button>

      <label className="flex shrink-0 items-center gap-1 text-micro font-medium text-inkSoft">
        <span className="whitespace-nowrap text-muted">排序</span>
        <select
          className={clsx(SELECT_CLS, "max-w-[132px]")}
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
          "pressable inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-control border px-2.5 text-micro font-medium",
          advancedOpen || activeThresholdCount > 0
            ? "border-accent bg-accentSoft text-accentStrong"
            : "border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong",
        )}
      >
        <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />
        筛选{activeThresholdCount > 0 ? `(${activeThresholdCount})` : ""}
      </button>

      <button
        type="button"
        onClick={resetFilters}
        title="重置全部筛选条件"
        className="pressable inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-control border border-transparent px-2 text-micro font-medium text-inkSoft hover:bg-accent/8 hover:text-accentStrong"
      >
        <RotateCcw className="h-3.5 w-3.5" aria-hidden />
        重置
      </button>
    </div>

    {advancedOpen ? (
      <div className="rounded-subcard border border-line/80 bg-panelAlt/40 p-3">
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          <label className="space-y-1 text-nano text-muted">
            <span>最低综合分</span>
            <input
              type="number"
              min={0}
              max={100}
              placeholder="如 65"
              value={form.min_composite_score}
              onChange={(e) => patchThresholds({ min_composite_score: e.target.value })}
              className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-nano text-muted">
            <span>最低投资价值</span>
            <input
              type="number"
              min={0}
              max={100}
              placeholder="如 60"
              value={form.min_investment_score}
              onChange={(e) => patchThresholds({ min_investment_score: e.target.value })}
              className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-nano text-muted">
            <span>最低交易时机</span>
            <input
              type="number"
              min={0}
              max={100}
              placeholder="如 60"
              value={form.min_timing_score}
              onChange={(e) => patchThresholds({ min_timing_score: e.target.value })}
              className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-nano text-muted">
            <span>最高风险分</span>
            <input
              type="number"
              min={0}
              max={100}
              placeholder="如 55"
              value={form.max_risk_score}
              onChange={(e) => patchThresholds({ max_risk_score: e.target.value })}
              className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-nano text-muted">
            <span>最高市盈率 PE</span>
            <input
              type="number"
              min={0}
              placeholder="如 35"
              value={form.max_pe}
              onChange={(e) => patchThresholds({ max_pe: e.target.value })}
              className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro text-ink focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-nano text-muted">
            <span>最高市净率 PB（暂不支持）</span>
            {/* 后端 /api/screener/scan 没有 max_pb 参数：以前发过去会被静默丢弃。
                现在禁用并写明原因，不放"看着能填、其实不生效"的输入框。 */}
            <input
              type="number"
              disabled
              readOnly
              aria-disabled
              title="后端筛股接口暂未提供 PB 上限参数；为避免「以为筛了其实没筛」，该筛选已禁用，待后端支持后恢复。"
              placeholder="暂不支持"
              value=""
              className="num h-8 w-full cursor-not-allowed rounded-control border border-line bg-panelAlt px-2.5 text-micro text-muted"
            />
          </label>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2">
          <div className="flex flex-wrap items-center gap-1.5 text-nano">
            <span className="text-muted">快捷方案：</span>
            <button
              type="button"
              onClick={() =>
                applyPreset({
                  ...form,
                  min_composite_score: "65",
                  max_risk_score: "55",
                  min_investment_score: "",
                  min_timing_score: "",
                })
              }
              className="rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-inkSoft hover:border-accent/50 hover:text-accentStrong"
            >
              高分稳健（综合≥65·风险≤55）
            </button>
            <button
              type="button"
              onClick={() =>
                applyPreset({
                  ...form,
                  min_timing_score: "65",
                  max_risk_score: "65",
                  min_composite_score: "",
                  min_investment_score: "",
                })
              }
              className="rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-inkSoft hover:border-accent/50 hover:text-accentStrong"
            >
              动量趋势（时机≥65）
            </button>
            <button
              type="button"
              onClick={() =>
                applyPreset({
                  ...form,
                  min_investment_score: "65",
                  max_pe: "30",
                  min_composite_score: "",
                  min_timing_score: "",
                })
              }
              className="rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-inkSoft hover:border-accent/50 hover:text-accentStrong"
            >
              价值优选（价值≥65·PE≤30）
            </button>
            {savedPresets.map((preset) => (
              <span
                key={preset.id}
                className="inline-flex items-center gap-1 rounded-pill border border-accent/30 bg-accentSoft/60 px-2 py-0.5 text-accentStrong"
              >
                <button type="button" onClick={() => applyPreset(preset.thresholds)}>
                  {preset.name}
                </button>
                <button
                  type="button"
                  onClick={() => deletePreset(preset.id)}
                  aria-label={`删除预设 ${preset.name}`}
                  className="text-muted hover:text-negative"
                >
                  ×
                </button>
              </span>
            ))}
          </div>
          <button
            type="button"
            onClick={() => savePreset(`方案 ${savedPresets.length + 1}`)}
            className="rounded-control border border-line bg-panelSolid px-2.5 py-1 text-nano font-medium text-inkSoft hover:border-accent/50 hover:text-accentStrong"
          >
            保存当前条件
          </button>
        </div>
      </div>
    ) : null}
    </div>
  );
}
