"use client";

import { useMemo } from "react";
import clsx from "clsx";
import {
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
} from "recharts";
import type { FundamentalSnapshot, ResearchBrief, ScoreResult } from "@/lib/api";
import { usePreferences } from "@/lib/preferences";
import { EmptyBlock, Pill, QualityBadge } from "@/components/ui";
import {
  DIMENSION_STATUS_LABEL,
  deriveCompositeScore,
  deriveFiveDimensions,
  deriveProfitabilityRows,
  deriveValuationRows,
  type FiveDimensionRow,
  type SnapshotRow,
} from "@/features/research/researchDerive";

const STATUS_TONE: Record<string, string> = {
  strong: "text-positive",
  mid: "text-muted",
  weak: "text-negative",
};

const STATUS_LABEL: Record<string, { text: string; arrow: string }> = DIMENSION_STATUS_LABEL;

function fmtSnapshotValue(row: SnapshotRow): { text: string; missing: boolean } {
  if (row.value === null) return { text: "不可用", missing: true };
  if (row.kind === "ratio") return { text: `${(row.value * 100).toFixed(1)}%`, missing: false };
  return { text: row.value.toFixed(1), missing: false };
}

function SnapshotColumn({ title, rows, note }: { title: string; rows: SnapshotRow[]; note?: string }) {
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center gap-1.5">
        <h3 className="text-label font-semibold text-ink">{title}</h3>
        <span className="text-nano text-muted">（TTM）</span>
      </div>
      <dl className="divide-y divide-line">
        {rows.map((row) => {
          const { text, missing } = fmtSnapshotValue(row);
          return (
            <div key={row.label} className="flex items-baseline justify-between gap-2 py-0.5">
              <dt className="min-w-0 truncate text-micro text-inkSoft" title={row.unitNote || (row.label === "净利率" ? "净利率 = 净利润 ÷ 总营收，由后端两字段复算" : undefined)}>
                {row.label}
              </dt>
              <dd
                className={clsx(
                  "num shrink-0 text-micro",
                  missing ? "font-normal text-mutedSoft" : "font-semibold text-ink",
                )}
                title={missing ? "上游财报接口未返回该字段，按不可用展示，不用 0 替代。" : undefined}
              >
                {text}
              </dd>
            </div>
          );
        })}
      </dl>
      {note ? <p className="mt-1 text-[11px] leading-4 text-muted">{note}</p> : null}
    </div>
  );
}

/**
 * 区域「五维量化体检」——参考图首屏右侧：
 * 五维雷达 + 后端综合评分 + 分项强弱表 + 估值概览 / 盈利能力。
 * 全部分值来自 /api/scoring/evaluate 因子分，缺失维度显式标注不可用。
 */
export function ResearchFiveDimensionCard({
  score,
  fundamentals,
  brief,
  loading,
}: {
  score: ScoreResult | null;
  fundamentals: FundamentalSnapshot | null;
  brief: ResearchBrief | null;
  loading: boolean;
}) {
  const { isDark } = usePreferences();
  const fundamentalsApplicable = fundamentals?.fundamentals_applicable !== false;
  const rows = useMemo(
    () => deriveFiveDimensions(score, { valuationApplicable: fundamentalsApplicable }),
    [score, fundamentalsApplicable],
  );
  const composite = useMemo(() => deriveCompositeScore(score, brief), [score, brief]);
  const valuationRows = useMemo(() => deriveValuationRows(fundamentals), [fundamentals]);
  const profitabilityRows = useMemo(() => deriveProfitabilityRows(fundamentals), [fundamentals]);

  const chartRows = rows
    .filter((row) => row.value !== null)
    .map((row) => ({ label: row.label, value: row.value as number, raw: row }));
  const chartReady = chartRows.length >= 3;
  const missingCount = rows.filter((row) => row.value === null).length;

  const stroke = isDark ? "#7BA0FF" : "#315CF5";
  const fill = isDark ? "#7BA0FF" : "#315CF5";
  const gridStroke = isDark ? "rgba(130,167,214,0.30)" : "rgba(120,156,199,0.28)";
  const axisText = isDark ? "#C9DCEE" : "#334155";
  const valueColor = (status: FiveDimensionRow["status"]) =>
    status === "strong" ? (isDark ? "#4FD69A" : "#0F7B4F") : status === "weak" ? (isDark ? "#F46678" : "#C02A42") : axisText;

  const quoteQuality = brief?.data_quality?.quote_quality || null;
  // 研究简报的 data_quality 类型只覆盖行情口径；财报质量从财务快照 provenance 里安全读取
  const fundProvenance = (fundamentals?.provenance || {}) as Record<string, unknown>;
  const fundQuality =
    typeof fundProvenance.quality_status === "string" ? (fundProvenance.quality_status as string) : null;

  return (
    <section
      data-design-region="五维量化体检"
      aria-label="五维量化体检"
      className="glass-card flex h-full min-w-0 flex-col p-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <h2 className="text-[15px] font-semibold tracking-tight text-ink">五维量化体检</h2>
        <span className="flex flex-wrap items-center gap-1">
          <QualityBadge quality={quoteQuality} asOf={brief?.data_quality?.quote_updated_at} />
          {!fundamentalsApplicable ? (
            <Pill tone="neutral" title="加密现货资产不适用公司财报估值口径">
              财报不适用
            </Pill>
          ) : fundQuality ? (
            <Pill tone={fundQuality === "DELAYED" ? "caution" : "neutral"} title="财报口径来自后端 fundamentals_quality">
              财报{fundQuality === "DELAYED" ? "延迟" : fundQuality === "REALTIME" ? "实时" : "收盘"}
            </Pill>
          ) : null}
        </span>
      </div>

      {loading && !score ? (
        <div className="mt-3 space-y-2">
          <div className="glacier-skeleton h-[190px] w-full rounded-subcard" />
          <div className="glacier-skeleton h-24 w-full rounded-subcard" />
        </div>
      ) : (
        <>
          <div className="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,152px)]">
            <div className="min-w-0">
              {chartReady ? (
                <div className="h-[168px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <RadarChart data={chartRows} outerRadius="68%" margin={{ top: 14, right: 26, bottom: 10, left: 26 }}>
                      <PolarGrid stroke={gridStroke} />
                      <PolarAngleAxis
                        dataKey="label"
                        tick={(props: {
                          x?: number;
                          y?: number;
                          textAnchor?: "start" | "middle" | "end" | "inherit";
                          payload?: { value?: string; index?: number };
                        }) => {
                          const { x = 0, y = 0, textAnchor = "middle", payload } = props;
                          const row = rows[payload?.index ?? -1];
                          if (!row) return <g />;
                          const dy = y < 60 ? -4 : y > 150 ? 10 : 4;
                          return (
                            <g>
                              <text x={x} y={y + dy} textAnchor={textAnchor} fill={axisText} fontSize={12}>
                                {row.label}
                              </text>
                              <text
                                x={x}
                                y={y + dy + 15}
                                textAnchor={textAnchor}
                                fill={valueColor(row.status)}
                                fontSize={13}
                                fontWeight={700}
                              >
                                {row.value === null ? "不可用" : row.value.toFixed(0)}
                              </text>
                            </g>
                          );
                        }}
                      />
                      <Radar
                        dataKey="value"
                        stroke={stroke}
                        strokeWidth={2}
                        fill={fill}
                        fillOpacity={0.22}
                        dot={{ r: 3, fill: stroke, strokeWidth: 0 }}
                      />
                    </RadarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyBlock
                  title="五维雷达图不可用"
                  description={
                    missingCount > 0
                      ? `后端评分缺少 ${missingCount} 个维度（历史K线或财报不足），按数据质量门槛不绘制补零雷达图；右侧逐项列出可核实分数。`
                      : "后端未返回五维因子分。"
                  }
                />
              )}
              {chartReady && missingCount > 0 ? (
                <p className="mt-0.5 text-center text-[10.5px] leading-4 text-muted">
                  雷达按 {chartRows.length} 个可用维度绘制；缺失维度在右侧标为不可用，未补 0。
                </p>
              ) : null}
            </div>

            <div className="min-w-0">
              <div className="flex items-center justify-between gap-2 rounded-subcard bg-positiveSoft/70 px-2.5 py-1">
                <span className="text-micro font-medium text-positive">综合评分</span>
                {composite === null ? (
                  <span className="text-micro font-semibold text-muted">不可用</span>
                ) : (
                  <span className="flex items-baseline gap-0.5">
                    <span className="num text-h3 font-bold leading-6 text-positive">{composite.toFixed(1)}</span>
                    <span className="text-nano text-positive">/100</span>
                  </span>
                )}
              </div>

              <ul className="mt-1 divide-y divide-line">
                {rows.map((row) => (
                  <li key={row.key} className="flex items-center justify-between gap-2 py-0.5" title={row.basis}>
                    <span className="text-micro text-inkSoft">{row.label}</span>
                    <span className="flex items-baseline gap-1.5">
                      <span
                        className={clsx(
                          "num text-micro font-semibold",
                          row.value === null ? "text-mutedSoft" : "text-ink",
                        )}
                      >
                        {row.value === null ? "不可用" : row.value.toFixed(0)}
                      </span>
                      <span
                        className={clsx(
                          "w-[34px] text-right text-nano font-medium",
                          row.status ? STATUS_TONE[row.status] : "text-mutedSoft",
                        )}
                      >
                        {row.status ? `${STATUS_LABEL[row.status].arrow} ${STATUS_LABEL[row.status].text}` : "—"}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="mt-2 grid grid-cols-1 gap-3 border-t border-line pt-2 sm:grid-cols-2 sm:gap-4">
            {fundamentalsApplicable ? (
              <>
                <SnapshotColumn title="估值概览" rows={valuationRows} />
                <SnapshotColumn title="盈利能力" rows={profitabilityRows} />
              </>
            ) : (
              <p className="text-[11px] leading-5 text-muted sm:col-span-2">
                加密现货资产没有上市公司利润表与资产负债表，估值与盈利能力指标不适用（不展示 PE / PB / ROE 等公司口径数值，也不以 0 填充）。
              </p>
            )}
          </div>

          <p className="mt-1.5 border-t border-line pt-1.5 text-[11px] leading-4 text-muted">
            口径：趋势/动量/量价取交易时机因子，波动/估值为 100−风险因子（越高越安全）；综合评分为后端 3D 融合结果，非五维均值；缺失项显式标不可用。
          </p>
        </>
      )}
    </section>
  );
}
