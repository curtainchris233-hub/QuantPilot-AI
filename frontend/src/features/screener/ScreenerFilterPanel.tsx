"use client";

import { useState } from "react";
import clsx from "clsx";
import { BookmarkPlus, Filter, Info, Trash2 } from "lucide-react";
import { Button } from "@/components/ui";
import { ChevronToggle, InfoTip } from "@/components/motion";
import { ChoiceRow, FilterSection, RangeField } from "./ScreenerComponents";
import {
  INPUT_CLS,
  MARKET_GROUPS,
  PRESETS,
  groupOfPool,
  poolsOfGroup,
} from "./screenerHelpers";
import type { ScreenerData } from "./useScreenerData";

/**
 * 左栏「筛选条件」：市场、行业/主题、三个评分门槛与风险上限，
 * 真实筛选维度全部来自后端（市场池、主题池、四项评分门槛、PE/PB 上限）。
 * 后端没有「流动性 / 波动率 / 技术形态」字段，因此不显示这三类假筛选项。
 */
export function ScreenerFilterPanel({ data, className }: { data: ScreenerData; className?: string }) {
  const {
    form,
    markets,
    themes,
    watchlistGroups,
    selectMarket,
    selectPool,
    selectTheme,
    patchThresholds,
    panelOpen,
    setPanelOpen,
    advancedOpen,
    setAdvancedOpen,
    savedPresets,
    savePreset,
    deletePreset,
    applyPreset,
    activeFilterSummary,
    formulaText,
    stats,
    applied,
  } = data;

  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const [presetName, setPresetName] = useState("");
  const isOpen = (key: string) => !closed[key];
  const toggle = (key: string) => setClosed((prev) => ({ ...prev, [key]: !prev[key] }));

  const activeGroup = groupOfPool(form.pool, markets);
  const currentPools = activeGroup ? poolsOfGroup(markets, activeGroup) : [];
  const themeActive =
    form.pool !== "watchlist:all" && !form.pool.startsWith("group:") && activeGroup === null;
  const activeWatchlist = form.pool.startsWith("group:") || form.pool === "watchlist:all";

  const groupCount = (groupId: (typeof MARKET_GROUPS)[number]["id"]): number | null => {
    const pools = poolsOfGroup(markets, groupId);
    const group = MARKET_GROUPS.find((g) => g.id === groupId);
    // 跨市场综合池由后端把各池合并去重，页面上用同一个去重口径给出真实只数。
    const available = markets.filter((m) => (m.symbols?.length ?? 0) > 0);
    if (available.length === 0) return null;
    if (groupId === "all") return new Set(available.flatMap((m) => m.symbols)).size;
    const target = pools.find((p) => p.id.toUpperCase() === (group?.defaultPool || "").toUpperCase()) || pools[0];
    return target?.symbols?.length ?? null;
  };

  return (
    <section
      data-design-region="筛选条件"
      aria-label="筛选条件"
      className={clsx("glass-card flex min-w-0 flex-col", className)}
    >
      <div className="flex items-center justify-between gap-2 px-4 py-3">
        <h2 className="flex items-center gap-1.5 text-lead font-semibold tracking-tight text-ink">
          <Filter className="h-4 w-4 text-accent" aria-hidden />
          筛选条件
        </h2>
        <button
          type="button"
          onClick={() => setPanelOpen(!panelOpen)}
          aria-expanded={panelOpen}
          className="text-micro font-semibold text-accentStrong hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {panelOpen ? "收起全部" : "展开全部"}
        </button>
      </div>

      {!panelOpen ? (
        <div className="border-t border-line px-4 py-3">
          <div className="text-nano text-muted">当前门槛</div>
          <div className="mt-1 text-micro leading-relaxed text-inkSoft">{activeFilterSummary}</div>
          <div className="mt-1.5 text-nano text-muted">
            符合 <span className="num font-semibold text-ink">{stats.matched}</span> 只 · 按「
            {applied.sort_by === "composite_score" ? "综合评分" : "所选字段"}」排序
          </div>
        </div>
      ) : null}

      <div className={clsx("border-t border-line", !panelOpen && "hidden")}>
        <FilterSection title="市场" open={isOpen("market")} onToggle={() => toggle("market")}>
          <div role="radiogroup" aria-label="市场" className="space-y-0.5">
            {MARKET_GROUPS.map((g) => (
              <ChoiceRow
                key={g.id}
                label={g.label}
                count={groupCount(g.id)}
                checked={activeGroup === g.id}
                onSelect={() => selectMarket(g.id)}
                title={`切换到${g.label}的默认股票池`}
              />
            ))}
          </div>
          <div className="mt-2 space-y-1">
            <label className="flex items-center gap-1.5 text-micro font-medium text-inkSoft">
              <span className="whitespace-nowrap">股票池</span>
              <select
                aria-label="选择股票池"
                className="h-8 min-w-0 flex-1 rounded-control border border-line bg-panelSolid px-2 text-micro text-ink outline-none focus:border-accent"
                value={themeActive ? "__theme" : form.pool}
                onChange={(e) => {
                  if (e.target.value === "__theme") return;
                  selectPool(e.target.value);
                }}
              >
                {themeActive ? <option value="__theme">由主题池决定</option> : null}
                {currentPools.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label_zh}
                    {p.symbols?.length ? `（${p.symbols.length} 只）` : ""}
                  </option>
                ))}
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
          </div>
          {themeActive || activeWatchlist ? (
            <p className="mt-1.5 text-nano leading-relaxed text-caution">
              当前标的池来自{themeActive ? "产业主题" : "我的自选分组"}，不受市场选择影响；选择任一市场即可切换回市场股票池。
            </p>
          ) : null}
        </FilterSection>

        <FilterSection
          title="行业 / 主题"
          open={isOpen("theme")}
          onToggle={() => toggle("theme")}
          hint="主题池跨市场，选中后按主题成分股扫描。"
        >
          <div role="radiogroup" aria-label="行业与主题" className="space-y-0.5">
            <ChoiceRow label="全部主题" checked={!themeActive} onSelect={() => selectTheme("")} />
            {themes.map((t) => (
              <ChoiceRow
                key={t.id}
                label={t.label_zh}
                count={t.symbols?.length ?? null}
                checked={themeActive && form.pool === t.id}
                onSelect={() => selectTheme(t.id)}
                title={t.description_zh}
              />
            ))}
          </div>
        </FilterSection>

        <FilterSection title="综合评分" open={isOpen("composite")} onToggle={() => toggle("composite")}>
          <RangeField
            label="最低综合评分"
            kind="min"
            value={form.min_composite_score}
            onChange={(next) => patchThresholds({ min_composite_score: next })}
          />
        </FilterSection>

        <FilterSection
          title="高级筛选"
          open={advancedOpen}
          onToggle={() => setAdvancedOpen(!advancedOpen)}
        >
          <div className="space-y-2.5">
            <div className="space-y-2">
              <RangeField
                label="投资价值评分 ≥"
                kind="min"
                showLabel
                value={form.min_investment_score}
                onChange={(next) => patchThresholds({ min_investment_score: next })}
              />
              <RangeField
                label="交易时机评分 ≥"
                kind="min"
                showLabel
                value={form.min_timing_score}
                onChange={(next) => patchThresholds({ min_timing_score: next })}
              />
              <RangeField
                label="风险评分 ≤"
                kind="max"
                showLabel
                value={form.max_risk_score}
                onChange={(next) => patchThresholds({ max_risk_score: next })}
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <label className="block min-w-0 space-y-1">
                <span className="flex items-baseline justify-between gap-1 text-micro font-medium text-inkSoft">
                  最高市盈率 PE
                  <InfoTip text="加密现货没有公司财报，PE/PB 显式标记为不适用，不会被估算填充。" />
                </span>
                <input
                  className={INPUT_CLS}
                  inputMode="decimal"
                  placeholder="不限"
                  value={form.max_pe}
                  onChange={(e) => patchThresholds({ max_pe: e.target.value })}
                />
              </label>
              <label className="block min-w-0 space-y-1">
                <span className="flex items-baseline justify-between gap-1 text-micro font-medium text-inkSoft">
                  最高市净率 PB（暂不支持）
                  <InfoTip text="后端筛股接口 /api/screener/scan 目前不读取 PB 上限参数，所以该筛选项已禁用：不提供「看着能填、其实不生效」的控件，待后端支持后恢复。" />
                </span>
                <input
                  className={`${INPUT_CLS} cursor-not-allowed bg-panelAlt text-muted`}
                  disabled
                  readOnly
                  aria-disabled
                  title="后端暂未提供 PB 上限筛选参数，已禁用；加密现货的 PE/PB 仍显式标记为不适用，不会被估算填充。"
                  placeholder="暂不支持"
                  value=""
                />
              </label>
            </div>

            <div>
              <div className="mb-1.5 text-micro font-medium text-inkSoft">快捷方案</div>
              <div className="flex flex-wrap gap-1.5">
                {PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    title={p.desc}
                    onClick={() => applyPreset(p.thresholds)}
                    className="pressable rounded-pill border border-lineStrong/80 bg-panelSolid px-2.5 py-1 text-micro font-medium text-inkSoft hover:border-accent/50 hover:bg-accentSoft/60 hover:text-accentStrong"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            {savedPresets.length > 0 ? (
              <div>
                <div className="mb-1.5 text-micro font-medium text-inkSoft">我的预设</div>
                <div className="flex flex-wrap gap-1.5">
                  {savedPresets.map((sp) => (
                    <span
                      key={sp.id}
                      className="inline-flex items-center rounded-pill border border-accent/40 bg-accentSoft/40 py-0.5 pl-2.5 pr-1 text-micro font-medium text-accentStrong"
                    >
                      <button type="button" onClick={() => applyPreset(sp.thresholds)} className="pressable hover:underline">
                        {sp.name}
                      </button>
                      <button
                        type="button"
                        onClick={() => deletePreset(sp.id)}
                        aria-label={`删除预设 ${sp.name}`}
                        className="ml-1 rounded-full p-0.5 text-muted hover:text-negative"
                      >
                        <Trash2 className="h-3 w-3" aria-hidden />
                      </button>
                    </span>
                  ))}
                </div>
              </div>
            ) : null}

            <div className="flex items-end gap-1.5">
              <label className="min-w-0 flex-1 space-y-1">
                <span className="block text-micro font-medium text-inkSoft">保存当前门槛为该预设</span>
                <input
                  value={presetName}
                  onChange={(e) => setPresetName(e.target.value)}
                  placeholder="例如：港股低估值"
                  className="h-8 w-full rounded-control border border-line bg-panelSolid px-2 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none"
                />
              </label>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  savePreset(presetName);
                  setPresetName("");
                }}
                icon={<BookmarkPlus className="h-3.5 w-3.5 text-accent" />}
              >
                保存
              </Button>
            </div>

            <p className="flex items-start gap-1 text-nano leading-relaxed text-muted">
              <Info className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
              <span>{formulaText}</span>
            </p>
          </div>
        </FilterSection>
      </div>

      <div className="mt-auto border-t border-line px-4 py-2 text-nano text-muted">
        扫描 <span className="num text-inkSoft">{stats.totalScanned ?? "—"}</span> 只 · 已评估{" "}
        <span className="num text-inkSoft">{stats.evaluated ?? "—"}</span> · 失败{" "}
        <span className="num text-inkSoft">{stats.failed ?? "—"}</span>
      </div>
    </section>
  );
}
