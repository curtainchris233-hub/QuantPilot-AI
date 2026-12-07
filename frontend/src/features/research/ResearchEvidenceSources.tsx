"use client";

import { Fragment, useMemo, useState } from "react";
import clsx from "clsx";
import { ChevronDown, CircleAlert } from "lucide-react";
import type { ResearchEvidence } from "@/lib/api";
import { labelMetricKey } from "@/lib/format";
import { formatDateTime, Pill, TableWrap } from "@/components/ui";
import { evidenceCategoryZh, splitSources } from "@/features/research/researchDerive";

function fmtIsoDate(iso?: string | null): string {
  if (!iso) return "时间未返回";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "时间未返回";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * 区域「证据与来源」——参考图首屏左下：
 * 时间 / 来源 / 关键信息 三列证据表，默认 4 条、可展开全部；每行可展开精确采集时间与数据源。
 * 底部如实披露本次拉取的缺失字段，绝不用 0 或推测替代。
 */
export function ResearchEvidenceSources({
  evidences,
  unavailableMetrics,
  activeEvidence,
  onSelectEvidence,
  loading,
}: {
  evidences: ResearchEvidence[];
  unavailableMetrics: string[];
  activeEvidence: string | null;
  onSelectEvidence: (id: string | null) => void;
  loading: boolean;
}) {
  const [showAll, setShowAll] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const rows = useMemo(() => (showAll ? evidences : evidences.slice(0, 4)), [evidences, showAll]);

  return (
    <section
      data-design-region="证据与来源"
      aria-label="证据与来源"
      className="glass-card flex h-full min-w-0 flex-col"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pb-1 pt-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <h2 className="text-[15px] font-semibold tracking-tight text-ink">证据与来源参考</h2>
          {evidences.length > 0 ? (
            <Pill tone="neutral" title="全部来自后端证据链，逐条含采集时间与数据源">
              {evidences.length} 条
            </Pill>
          ) : null}
        </div>
        {evidences.length > 4 ? (
          <button
            type="button"
            onClick={() => setShowAll((v) => !v)}
            aria-expanded={showAll}
            className="pressable inline-flex items-center gap-0.5 rounded-pill px-1.5 py-0.5 text-micro font-medium text-accentStrong hover:bg-accentSoft"
          >
            {showAll ? "收起" : "查看更多"}
            <ChevronDown
              className={clsx("h-3.5 w-3.5 transition-transform duration-fast", showAll && "rotate-180")}
              aria-hidden
            />
          </button>
        ) : null}
      </div>

      {loading && evidences.length === 0 ? (
        <div className="space-y-2 px-3.5 pb-3">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="glacier-skeleton h-8 w-full rounded-control" />
          ))}
        </div>
      ) : evidences.length === 0 ? (
        <div className="px-3.5 pb-3 text-micro text-muted">
          证据表不可用：后端本次未返回可核验证据（无法追溯来源与时间的结论一律不展示）。
        </div>
      ) : (
        <div className="min-w-0 px-1.5 pb-1">
          <TableWrap minWidth="min-w-0" tableClassName="table-fixed">
            <thead>
              <tr>
                <th scope="col" className="w-[78px] whitespace-nowrap border-y border-line bg-panelAlt/70 px-1.5 py-1 text-left text-[11px] font-semibold text-muted">
                  时间
                </th>
                <th scope="col" className="w-[84px] whitespace-nowrap border-y border-line bg-panelAlt/70 px-1.5 py-1 text-left text-[11px] font-semibold text-muted">
                  来源
                </th>
                <th scope="col" className="border-y border-line bg-panelAlt/70 px-1.5 py-1 text-left text-[11px] font-semibold text-muted">
                  标题 / 关键信息
                </th>
                <th scope="col" className="w-[50px] border-y border-line bg-panelAlt/70 py-1 pl-1 pr-2.5" />
              </tr>
            </thead>
            <tbody>
              {rows.map((ev) => {
                const isActive = activeEvidence === ev.id;
                const isOpen = openId === ev.id;
                const sources = splitSources(ev.source);
                return (
                  <Fragment key={ev.id}>
                    <tr
                      id={`evidence-card-${ev.id}`}
                      onClick={() => onSelectEvidence(isActive ? null : ev.id)}
                      className={clsx(
                        "cursor-pointer border-b border-line/60 transition-colors duration-fast",
                        isActive ? "bg-accentSoft/70" : "hover:bg-panelAlt/80",
                      )}
                    >
                      <td className="num whitespace-nowrap px-1.5 py-1 align-middle text-[11px] leading-4 text-inkSoft">
                        {fmtIsoDate(ev.as_of)}
                      </td>
                      <td
                        className="truncate px-1.5 py-1 align-middle text-[11px] leading-4 text-inkSoft"
                        title={`${evidenceCategoryZh(ev.category)} · 数据源：${sources.join(" / ") || "后端未标注"}`}
                      >
                        {evidenceCategoryZh(ev.category)}
                      </td>
                      <td className="max-w-0 px-1.5 py-1 align-middle">
                        <span className="flex items-center gap-1">
                          <span className="min-w-0 flex-1 truncate text-[11.5px] leading-4 text-ink" title={ev.fact}>
                            {ev.fact}
                          </span>
                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              setOpenId(isOpen ? null : ev.id);
                            }}
                            aria-expanded={isOpen}
                            aria-label={`展开证据 ${ev.id} 的完整来源与采集时间`}
                            className="pressable inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-control text-muted hover:bg-accentSoft hover:text-accent"
                          >
                            <ChevronDown
                              className={clsx("h-3.5 w-3.5 transition-transform duration-fast", isOpen && "rotate-180")}
                              aria-hidden
                            />
                          </button>
                        </span>
                      </td>
                      <td className="whitespace-nowrap py-1 pl-1 pr-2.5 text-right align-middle">
                        <span className="num shrink-0 text-[10.5px] font-semibold text-accent">[{ev.id}]</span>
                      </td>
                    </tr>
                    {isOpen ? (
                      <tr className="border-b border-line bg-panelAlt/60">
                        <td colSpan={4} className="px-2.5 py-1.5">
                          <p className="text-[11.5px] leading-5 text-inkSoft">{ev.fact}</p>
                          <p className="num mt-0.5 text-[10.5px] text-muted">
                            数据源：{sources.join(" / ") || "后端未标注"} · 采集时间：{formatDateTime(ev.as_of) || "未返回"}
                          </p>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                );
              })}
            </tbody>
          </TableWrap>
        </div>
      )}

      <div className="mt-auto border-t border-line px-3.5 py-1">
        {unavailableMetrics.length > 0 ? (
          <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
            <span className="inline-flex items-center gap-1 text-nano font-medium text-caution">
              <CircleAlert className="h-3.5 w-3.5" aria-hidden />
              本次缺失（已按中性降级，未用 0 替代）：
            </span>
            {unavailableMetrics.map((metric) => (
              <span
                key={metric}
                className="rounded-pill bg-cautionSoft px-1.5 py-0.5 text-[11px] text-caution"
                title={labelMetricKey(metric)}
              >
                {labelMetricKey(metric)}
              </span>
            ))}
          </div>
        ) : (
          <p className="text-nano text-muted">本次拉取未报告缺失字段；所有指标均来自上表可核验证据。</p>
        )}
      </div>
    </section>
  );
}
