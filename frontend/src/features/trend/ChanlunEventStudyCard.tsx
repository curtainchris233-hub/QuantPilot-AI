"use client";

import { memo } from "react";
import clsx from "clsx";
import { BarChart3 } from "lucide-react";
import type { ChanlunSignalEventStudy } from "@/lib/api";
import { Badge, Card, CardHeader, Pill, TableWrap, Td, Th, fmtNumber } from "@/components/ui";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";

export const ChanlunEventStudyCard = memo(function ChanlunEventStudyCard({
  stats,
  intervalLabel,
}: {
  stats: ChanlunSignalEventStudy;
  intervalLabel: string;
}) {
  const codeRows = Object.entries(stats.by_code || {}).filter(([, b]) => b.settled_count > 0);
  const fmtOptPct = (v: number | null | undefined) =>
    v == null || !Number.isFinite(v) ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5 text-body">
            <BarChart3 className="h-4 w-4 text-accent" aria-hidden />
            <span>{intervalLabel}走势买卖点历史可交易性统计</span>
            {stats.small_sample ? (
              <Pill tone="caution">已结案样本 {stats.settled_count} 笔 · 小样本仅作观察</Pill>
            ) : (
              <Pill tone="positive">已结案样本 {stats.settled_count} 笔</Pill>
            )}
          </span>
        }
        description={`${stats.entry_basis_label_zh} · 已扣除双边真实交易成本 ${stats.roundtrip_cost_pct.toFixed(2)}%，绝不使用事后理想极值价测算。`}
      />
      {stats.settled_count === 0 ? (
        <div className="border-t border-line px-4 py-3 text-micro text-muted">
          当前窗口检测到 {stats.total_detected} 个缠论买卖点，尚无满足后续观察窗口的已结案样本。
        </div>
      ) : (
        <div className="space-y-2.5 border-t border-line p-3">
          <div className="grid grid-cols-2 gap-2 text-micro sm:grid-cols-4">
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">确认滞后 / 极值偏离</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {stats.avg_confirmation_lag_bars != null
                  ? `${fmtNumber(stats.avg_confirmation_lag_bars, 1)} 根`
                  : "—"}{" "}
                /{" "}
                {stats.avg_entry_vs_extremum_pct != null
                  ? `${fmtNumber(stats.avg_entry_vs_extremum_pct, 2)}%`
                  : "—"}
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">5 根 K 线扣费胜率 / 均值</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {formatWinRateText(stats.overall.win_rate_5b_pct, stats.settled_count) ?? `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`} ·{" "}
                <span className={(stats.overall.avg_net_ret_5b_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                  {fmtOptPct(stats.overall.avg_net_ret_5b_pct)}
                </span>
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">10 根 K 线扣费胜率 / 均值</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {formatWinRateText(stats.overall.win_rate_10b_pct, stats.settled_count) ?? `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`} ·{" "}
                <span className={(stats.overall.avg_net_ret_10b_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                  {fmtOptPct(stats.overall.avg_net_ret_10b_pct)}
                </span>
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelAlt/60 p-2">
              <div className="text-nano text-muted">先达 2 倍盈亏比占比</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {formatWinRateText(stats.overall.hit_2r_before_stop_pct, stats.settled_count) ??
                  `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
              </div>
            </div>
          </div>

          {codeRows.length > 0 ? (
            <TableWrap>
              <thead>
                <tr>
                  <Th>信号类型</Th>
                  <Th align="right">样本数</Th>
                  <Th align="right">5K 净均值</Th>
                  <Th align="right">10K 净均值</Th>
                  <Th align="right">20K 净均值</Th>
                  <Th align="right">平均顺向最大浮盈</Th>
                  <Th align="right">平均逆向最大浮亏</Th>
                </tr>
              </thead>
              <tbody>
                {codeRows.map(([code, b]) => (
                  <tr key={code} className="border-t border-line/60">
                    <Td>
                      <Badge tone={code.endsWith("B") ? "positive" : "negative"}>{code}</Badge>
                      {b.small_sample ? (
                        <span className="ml-1.5 text-nano text-muted">小样本</span>
                      ) : null}
                    </Td>
                    <Td align="right" className="num text-inkSoft">
                      {b.settled_count}
                    </Td>
                    <Td
                      align="right"
                      className={clsx("num", (b.avg_net_ret_5b_pct ?? 0) >= 0 ? "text-up" : "text-down")}
                    >
                      {fmtOptPct(b.avg_net_ret_5b_pct)}
                    </Td>
                    <Td
                      align="right"
                      className={clsx("num", (b.avg_net_ret_10b_pct ?? 0) >= 0 ? "text-up" : "text-down")}
                    >
                      {fmtOptPct(b.avg_net_ret_10b_pct)}
                    </Td>
                    <Td
                      align="right"
                      className={clsx("num", (b.avg_net_ret_20b_pct ?? 0) >= 0 ? "text-up" : "text-down")}
                    >
                      {fmtOptPct(b.avg_net_ret_20b_pct)}
                    </Td>
                    <Td align="right" className="num text-up">
                      {fmtOptPct(b.mean_mfe_pct)}
                    </Td>
                    <Td align="right" className="num text-down">
                      {b.mean_mae_pct != null ? `-${Math.abs(b.mean_mae_pct).toFixed(2)}%` : "—"}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          ) : null}
        </div>
      )}
    </Card>
  );
});
