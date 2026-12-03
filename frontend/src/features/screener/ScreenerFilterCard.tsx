"use client";

import clsx from "clsx";
import { BookmarkPlus, Filter, Globe2, Layers, Star, Trash2 } from "lucide-react";
import type { ScreenerPoolSpec, ScreenerUniverseResponse } from "@/lib/api";
import { Button, Card, CardHeader } from "@/components/ui";
import { ChevronToggle, Collapsible } from "@/components/motion";
import { Field, GroupLabel } from "./ScreenerComponents";
import {
  DEFAULT_THRESHOLDS,
  INPUT_CLS,
  PRESETS,
  SORT_OPTIONS,
  type FormState,
  type SavedPreset,
  type ThresholdState,
} from "./screenerHelpers";

interface ScreenerFilterCardProps {
  form: FormState;
  patch: (next: Partial<FormState>) => void;
  switchPool: (nextPool: string) => void;
  handleSortFieldChange: (nextField: string) => void;
  applyPreset: (thresholds: ThresholdState) => void;
  scan: (f: FormState, forceNetwork?: boolean) => void;
  busy: boolean;
  filtersOpen: boolean;
  setFiltersOpen: (fn: (v: boolean) => boolean) => void;
  activeFilterSummary: string;
  formulaText: string;
  marketPools: ScreenerPoolSpec[];
  themePools: ScreenerPoolSpec[];
  watchlistGroups: ScreenerPoolSpec[];
  universe: ScreenerUniverseResponse | null;
  savedPresets: SavedPreset[];
  presetDraftName: string;
  setPresetDraftName: (v: string) => void;
  handleSavePreset: () => void;
  handleDeletePreset: (id: string) => void;
}

export function ScreenerFilterCard({
  form,
  patch,
  switchPool,
  handleSortFieldChange,
  applyPreset,
  scan,
  busy,
  filtersOpen,
  setFiltersOpen,
  activeFilterSummary,
  formulaText,
  marketPools,
  themePools,
  watchlistGroups,
  universe,
  savedPresets,
  presetDraftName,
  setPresetDraftName,
  handleSavePreset,
  handleDeletePreset,
}: ScreenerFilterCardProps) {
  return (
    <Card>
      <div className="space-y-2 border-b border-line px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
            <Globe2 className="h-3.5 w-3.5 text-accent" aria-hidden />
            市场股票池：
          </span>
          {marketPools.map((mp) => {
            const active = form.pool.toUpperCase() === mp.id.toUpperCase();
            return (
              <button
                key={mp.id}
                type="button"
                title={mp.description_zh}
                onClick={() => switchPool(mp.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-1 text-micro font-semibold transition-colors duration-fast",
                  active
                    ? "border-accent bg-accent text-white shadow-sm"
                    : "border-lineStrong/80 bg-panelSolid text-inkSoft hover:border-accent/50 hover:bg-accentSoft/60 hover:text-accentStrong",
                )}
              >
                {mp.label_zh}
                {mp.symbols?.length ? <span className="num ml-1 opacity-80">({mp.symbols.length})</span> : null}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
            <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
            产业主题池：
          </span>
          {themePools.map((tp) => {
            const active = form.pool.toLowerCase() === tp.id.toLowerCase();
            return (
              <button
                key={tp.id}
                type="button"
                title={tp.description_zh}
                onClick={() => switchPool(tp.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast",
                  active
                    ? "border-accent bg-accent text-white shadow-sm"
                    : "border-line bg-panelAlt/80 text-inkSoft hover:border-accent/50 hover:text-accentStrong",
                )}
              >
                {tp.label_zh}
              </button>
            );
          })}
        </div>

        {watchlistGroups.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
              <Star className="h-3.5 w-3.5 text-accent" aria-hidden />
              我的自选分组（{universe?.watchlist_total ?? 708} 只）：
            </span>
            <select
              aria-label="选择长桥主题自选分组扫描"
              value={form.pool.startsWith("group:") || form.pool === "watchlist:all" ? form.pool : ""}
              onChange={(e) => {
                if (e.target.value) switchPool(e.target.value);
              }}
              className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1 text-micro text-ink outline-none focus:border-accent"
            >
              <option value="">切换至任意长桥主题分组进行三维扫描…</option>
              {watchlistGroups.map((wg) => (
                <option key={wg.id} value={wg.id}>
                  {wg.label_zh}（{wg.count ?? wg.symbols.length} 只）
                </option>
              ))}
              <option value="watchlist:all">全部自选池（取前 40 只）</option>
            </select>
          </div>
        ) : null}
      </div>

      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Filter className="h-3.5 w-3.5 text-accent" aria-hidden />
            <span>筛选条件与多因子公式</span>
            {!filtersOpen ? (
              <span className="text-micro font-normal text-muted">· {activeFilterSummary}</span>
            ) : null}
          </span>
        }
        description={<span className="text-micro text-muted">{formulaText}</span>}
        aside={
          <Button size="sm" variant="ghost" onClick={() => setFiltersOpen((v) => !v)}>
            <ChevronToggle open={filtersOpen} />
            {filtersOpen ? "收起条件" : "展开调整"}
          </Button>
        }
      />

      <Collapsible open={filtersOpen}>
        <div className="space-y-2 border-t border-line px-4 pt-3 pb-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-micro font-medium text-muted">快捷策略预设：</span>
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
            {savedPresets.map((sp) => (
              <span
                key={sp.id}
                className="inline-flex items-center rounded-pill border border-accent/40 bg-accentSoft/40 pl-2.5 pr-1 py-0.5 text-micro font-medium text-accentStrong"
              >
                <button
                  type="button"
                  onClick={() => applyPreset(sp.thresholds)}
                  className="pressable hover:underline"
                >
                  {sp.name}
                </button>
                <button
                  type="button"
                  onClick={() => handleDeletePreset(sp.id)}
                  aria-label={`删除预设 ${sp.name}`}
                  className="ml-1 rounded-full p-0.5 text-muted hover:text-negative"
                >
                  <Trash2 className="h-3 w-3" aria-hidden />
                </button>
              </span>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <input
              value={presetDraftName}
              onChange={(e) => setPresetDraftName(e.target.value)}
              placeholder="保存当前门槛为常用预设（如：港股低估值）"
              className="h-7 w-60 rounded-control border border-line bg-panelSolid px-2 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none"
            />
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={handleSavePreset}
              icon={<BookmarkPlus className="h-3.5 w-3.5 text-accent" />}
            >
              保存预设
            </Button>
          </div>
        </div>

        <form
          className="grid gap-2.5 border-t border-line/70 px-4 py-3 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            scan(form, false);
          }}
        >
          <GroupLabel>评分门槛</GroupLabel>
          <Field label="最低投资价值评分" hint="0–100">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.min_investment_score}
              onChange={(e) => patch({ min_investment_score: e.target.value })}
            />
          </Field>
          <Field label="最低交易时机评分" hint="0–100">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.min_timing_score}
              onChange={(e) => patch({ min_timing_score: e.target.value })}
            />
          </Field>
          <Field label="最高风险评分" hint="越低越安全">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.max_risk_score}
              onChange={(e) => patch({ max_risk_score: e.target.value })}
            />
          </Field>
          <Field label="最低综合评分" hint="0–100">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.min_composite_score}
              onChange={(e) => patch({ min_composite_score: e.target.value })}
            />
          </Field>

          <GroupLabel>估值上限与瞬时排序</GroupLabel>
          <Field label="最高市盈率 PE" hint="加密资产不适用">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.max_pe}
              onChange={(e) => patch({ max_pe: e.target.value })}
            />
          </Field>
          <Field label="最高市净率 PB" hint="加密资产不适用">
            <input
              className={INPUT_CLS}
              inputMode="decimal"
              placeholder="不限"
              value={form.max_pb}
              onChange={(e) => patch({ max_pb: e.target.value })}
            />
          </Field>
          <Field label="排序字段">
            <select
              className={INPUT_CLS}
              value={form.sort_by}
              onChange={(e) => handleSortFieldChange(e.target.value)}
            >
              {SORT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </Field>
          <div className="flex items-end gap-1.5">
            <Button type="submit" variant="primary" loading={busy} className="flex-1">
              应用筛选
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                const resetState: FormState = { ...DEFAULT_THRESHOLDS, pool: form.pool };
                patch(DEFAULT_THRESHOLDS);
                scan(resetState, false);
              }}
              title="恢复当前股票池默认门槛"
            >
              重置
            </Button>
          </div>
        </form>
      </Collapsible>
    </Card>
  );
}
