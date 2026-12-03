"use client";

import { useRef } from "react";
import Link from "next/link";
import { useVirtualizer } from "@tanstack/react-virtual";
import clsx from "clsx";
import type { ScreenerItem, ScreenerNearMissItem } from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  Th,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";
import { ScreenerRow, SortableTh, Stat } from "./ScreenerComponents";
import {
  DEFAULT_THRESHOLDS,
  PRESETS,
  type FormState,
  type LoadState,
  type ThresholdState,
} from "./screenerHelpers";

interface ScreenerResultsCardProps {
  result: LoadState;
  rescanning: boolean;
  activePoolLabel: string;
  form: FormState;
  appliedForm: FormState;
  sortedItems: ScreenerItem[];
  excludedRows: { key: string; label: string; count: number }[];
  nearMisses: ScreenerNearMissItem[];
  watchSet: Set<string>;
  watchBusySym: string | null;
  canAccessPrivate: boolean;
  scan: (f: FormState, forceNetwork?: boolean) => void;
  applyPreset: (thresholds: ThresholdState) => void;
  toggleColumnSort: (col: string) => void;
  toggleWatch: (symbol: string) => void;
}

export function ScreenerResultsCard({
  result,
  rescanning,
  activePoolLabel,
  form,
  appliedForm,
  sortedItems,
  excludedRows,
  nearMisses,
  watchSet,
  watchBusySym,
  canAccessPrivate,
  scan,
  applyPreset,
  toggleColumnSort,
  toggleWatch,
}: ScreenerResultsCardProps) {
  const screenerScrollRef = useRef<HTMLDivElement | null>(null);
  const rowVirtualizer = useVirtualizer({
    count: sortedItems.length,
    getScrollElement: () => screenerScrollRef.current,
    estimateSize: () => 56,
    overscan: 8,
  });
  const virtualRows = rowVirtualizer.getVirtualItems();
  const virtualPaddingTop = virtualRows.length > 0 ? virtualRows[0].start : 0;
  const virtualPaddingBottom =
    virtualRows.length > 0
      ? Math.max(0, rowVirtualizer.getTotalSize() - virtualRows[virtualRows.length - 1].end)
      : 0;

  return (
    <Card variant="dense">
      <CardHeader
        title="筛选结果"
        description={
          <span className="text-micro text-muted">
            列表仅代表符合当前定量条件，点击标的核对完整证据链；带箭头的列头支持瞬时切换升降序。
          </span>
        }
        aside={
          result.state === "ready" ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill
                tone={result.data.status === "OK" ? "positive" : "caution"}
                title={
                  result.data.status === "OK"
                    ? "股票池内全部标的均已完成评估"
                    : "部分标的评分失败，结论不覆盖它们"
                }
              >
                {result.data.status === "OK" ? "评估完整" : "部分覆盖"}
              </Pill>
              <span className="text-micro text-muted">
                命中 <span className="num font-semibold text-ink">{sortedItems.length}</span> /{" "}
                <span className="num">{result.data.evaluated_count}</span>
              </span>
            </div>
          ) : null
        }
      />

      {result.state === "idle" || result.state === "loading" ? (
        <LoadingBlock label={`正在扫描 ${activePoolLabel} 行情、财务估值与三维护航评分…`} rows={5} />
      ) : null}

      {result.state === "error" ? (
        <ErrorBlock
          title="筛选失败"
          message={`${result.error}${result.code ? `（${result.code}）` : ""}。此时「0 个结果」不代表没有符合条件的标的。`}
          retrying={rescanning}
          onRetry={() => scan(form, true)}
        />
      ) : null}

      {result.state === "ready" ? (
        <div className={clsx("transition-opacity duration-fast", rescanning && "opacity-60")}>
          {result.data.status === "PARTIAL" ? (
            <div className="px-4 pb-2">
              <Notice tone="warn" title={`${result.data.failed_count} 只标的评分失败，未纳入本次筛选`}>
                <div className="text-micro">
                  <span className="num text-inkSoft">
                    {(result.data.errors || []).slice(0, 8).map((e) => e.symbol).join("、")}
                  </span>
                  {(result.data.errors?.length ?? 0) > 8 ? ` 等共 ${result.data.errors?.length ?? 0} 只` : ""}
                  ：{(result.data.errors || [])[0]?.message || "数据源未返回有效行情"}
                </div>
              </Notice>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-micro text-muted">
            <Stat label="股票池" value={result.data.total_scanned} />
            <Stat label="已评估" value={result.data.evaluated_count} />
            <Stat label="失败" value={result.data.failed_count} />
            <Stat label="命中" value={sortedItems.length} />
            <span className="num ml-auto">更新于 {formatDateTime(result.data.as_of) || "—"}</span>
          </div>

          {excludedRows.length > 0 ? (
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line px-4 py-1.5 text-micro text-muted">
              <span className="text-inkSoft">未命中原因分布：</span>
              {excludedRows.map((r) => (
                <span key={r.key}>
                  {r.label} <span className="num text-inkSoft">{r.count}</span>
                </span>
              ))}
            </div>
          ) : null}

          {sortedItems.length === 0 ? (
            <div className="space-y-3 pb-3">
              <EmptyBlock
                title="没有标的满足当前筛选门槛"
                description={
                  result.data.failed_count > 0
                    ? `另有 ${result.data.failed_count} 只标的数据缺失未参与筛选；点击「查看全部标的」无需重新扫描即可瞬时展开全池排序。`
                    : "当前门槛较严格，可点击「查看全部标的」瞬时展开完整评分榜，或参考下方最接近门槛的观察候选。"
                }
                action={
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="primary" onClick={() => applyPreset(PRESETS[0].thresholds)}>
                      查看全部标的（瞬时展开）
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => applyPreset(DEFAULT_THRESHOLDS)}>
                      恢复默认门槛
                    </Button>
                  </div>
                }
              />
            </div>
          ) : (
            <div
              ref={screenerScrollRef}
              className="max-h-[680px] w-full max-w-full overflow-auto"
              data-virtualized-rows={sortedItems.length}
            >
              <table className="w-full min-w-[640px] border-collapse text-body">
                <thead className="sticky top-0 z-20">
                  <tr>
                    <Th className="sticky left-0 z-30 bg-panelSolid/95 backdrop-blur-sm">标的与核心驱动</Th>
                    <Th align="right">现价</Th>
                    <Th align="right">涨跌</Th>
                    <SortableTh
                      label="市值"
                      col="market_cap"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="PE"
                      col="pe_ratio"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="PB"
                      col="pb_ratio"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="投资"
                      col="investment_score"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="时机"
                      col="timing_score"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="风险"
                      col="risk_score"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="综合"
                      col="composite_score"
                      activeCol={appliedForm.sort_by}
                      desc={appliedForm.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <Th align="right">数据质量</Th>
                    <Th align="right">自选</Th>
                  </tr>
                </thead>
                <tbody>
                  {virtualRows.length > 0 ? (
                    <>
                      {virtualPaddingTop > 0 ? (
                        <tr aria-hidden>
                          <td colSpan={12} style={{ height: `${virtualPaddingTop}px`, padding: 0, border: 0 }} />
                        </tr>
                      ) : null}
                      {virtualRows.map((vRow) => {
                        const item = sortedItems[vRow.index];
                        if (!item) return null;
                        const key = item.symbol.toUpperCase();
                        return (
                          <ScreenerRow
                            key={item.symbol}
                            item={item}
                            inWatch={watchSet.has(key)}
                            watchBusy={watchBusySym === key}
                            canAccessPrivate={canAccessPrivate}
                            onToggleWatch={() => toggleWatch(item.symbol)}
                          />
                        );
                      })}
                      {virtualPaddingBottom > 0 ? (
                        <tr aria-hidden>
                          <td colSpan={12} style={{ height: `${virtualPaddingBottom}px`, padding: 0, border: 0 }} />
                        </tr>
                      ) : null}
                    </>
                  ) : (
                    sortedItems.slice(0, 40).map((item) => {
                      const key = item.symbol.toUpperCase();
                      return (
                        <ScreenerRow
                          key={item.symbol}
                          item={item}
                          inWatch={watchSet.has(key)}
                          watchBusy={watchBusySym === key}
                          canAccessPrivate={canAccessPrivate}
                          onToggleWatch={() => toggleWatch(item.symbol)}
                        />
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          )}

          {sortedItems.length <= 2 && nearMisses.length > 0 ? (
            <div className="border-t border-line px-4 py-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-label font-semibold text-ink">
                    最接近当前门槛的观察候选（差距最小 Top {nearMisses.length}）
                  </span>
                  <span className="ml-2 text-micro text-muted">
                    仅用于辅助判断门槛是否过严，不自动视作命中
                  </span>
                </div>
                <Badge tone="caution">门槛边界参考</Badge>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {nearMisses.map((nm) => (
                  <Link
                    key={nm.symbol}
                    href={`/stock/${encodeURIComponent(nm.symbol)}`}
                    className="rounded-control border border-line bg-panelAlt/60 p-2.5 transition-colors duration-fast hover:border-accent/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="num text-label font-semibold text-ink">
                        {nm.symbol} <span className="font-normal text-micro text-muted">{nm.name}</span>
                      </span>
                      <span className="num text-micro font-semibold text-accentStrong">
                        综合 {fmtNumber(nm.composite_score, 0)}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1 text-nano text-caution">
                      {(nm.miss_reasons || []).map((r: string, idx: number) => (
                        <span key={idx} className="rounded bg-cautionSoft/60 px-1.5 py-0.5">
                          {r}
                        </span>
                      ))}
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          ) : null}

          {result.data.score_note ? (
            <div className="border-t border-line px-4 py-2.5">
              <Notice tone="info" title="评分口径与数据完整性说明">
                <span className="text-micro">{result.data.score_note}</span>
              </Notice>
            </div>
          ) : null}
        </div>
      ) : null}
    </Card>
  );
}
