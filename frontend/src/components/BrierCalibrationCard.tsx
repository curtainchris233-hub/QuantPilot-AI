"use client";

import clsx from "clsx";
import { Gauge, Scale } from "lucide-react";
import { type SignalCalibrationSummary } from "@/lib/api";
import { InfoTip } from "@/components/motion";
import { Pill, type PillTone } from "@/components/ui";

function brierTone(brier: number | null): PillTone {
  if (brier == null) return "neutral";
  if (brier <= 0.2) return "positive";
  if (brier <= 0.26) return "caution";
  return "negative";
}

export function BrierCalibrationCard({
  calibration,
}: {
  calibration: SignalCalibrationSummary | null | undefined;
}) {
  if (!calibration) return null;

  const {
    resolved_count,
    open_count,
    min_resolved_for_correction,
    calibration_active,
    hit_rate,
    mean_p_pred,
    brier_score,
    downward_scale_factor,
    loss_streak,
    t1_race_stats,
    bins,
  } = calibration;

  return (
    <div className="rounded-subcard border border-line/80 bg-panelSolid p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Scale className="h-3.5 w-3.5 text-accent" aria-hidden />
          <span className="text-micro font-semibold text-ink">
            Brier 概率自我计分与 T1 止损竞速校准（v3.6）
          </span>
          <InfoTip text="仅在触发日之后的已收盘日线结算：Target 1 先于止损触及记为 WIN，止损先触及或同日双触（日内先后未知）一律按保守原则记为 LOSS。满 20 笔已结算后按 实际命中率 / 预测均值 向下修正胜率（只降不升）。" />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Pill tone={brierTone(brier_score)}>
            Brier {brier_score != null ? brier_score.toFixed(3) : "待积累"}
          </Pill>
          <Pill tone={calibration_active ? "accent" : "neutral"}>
            {calibration_active
              ? `向下校准生效 ×${downward_scale_factor.toFixed(2)}`
              : `样本积累 ${resolved_count}/${min_resolved_for_correction}`}
          </Pill>
        </div>
      </div>

      {/* Top 4 KPIs */}
      <div className="num mt-2.5 grid grid-cols-2 gap-2 text-micro sm:grid-cols-4">
        <div className="rounded-control border border-line/60 bg-panelAlt/55 px-2.5 py-2">
          <div className="text-nano text-muted">预测均值 vs 实际命中</div>
          <div className="mt-0.5 font-semibold text-ink">
            {mean_p_pred != null ? `${(mean_p_pred * 100).toFixed(1)}%` : "—"}
            <span className="mx-1 text-muted">→</span>
            {hit_rate != null ? `${(hit_rate * 100).toFixed(1)}%` : "—"}
          </div>
        </div>

        <div className="rounded-control border border-line/60 bg-panelAlt/55 px-2.5 py-2">
          <div className="text-nano text-muted">T1 先于止损胜率</div>
          <div className="mt-0.5 font-semibold text-ink">
            {t1_race_stats.win_rate_pct != null ? `${t1_race_stats.win_rate_pct.toFixed(1)}%` : "—"}
            <span className="ml-1.5 text-nano font-normal text-muted">
              ({t1_race_stats.wins}W / {t1_race_stats.losses}L · {t1_race_stats.open} 待决)
            </span>
          </div>
        </div>

        <div className="rounded-control border border-line/60 bg-panelAlt/55 px-2.5 py-2">
          <div className="text-nano text-muted">概率样本（已结 / 待结）</div>
          <div className="mt-0.5 font-semibold text-ink">
            {resolved_count} / {open_count}
          </div>
        </div>

        <div className="rounded-control border border-line/60 bg-panelAlt/55 px-2.5 py-2">
          <div className="text-nano text-muted">近期连亏计数</div>
          <div
            className={clsx(
              "mt-0.5 font-semibold",
              loss_streak >= 3 ? "text-negative" : "text-ink",
            )}
          >
            {loss_streak} 笔{loss_streak >= 3 ? "（触发冷静期）" : ""}
          </div>
        </div>
      </div>

      {/* 4-Bin Reliability Table */}
      <div className="mt-2.5 grid grid-cols-2 gap-2 lg:grid-cols-4">
        {bins.map((b) => {
          const hitPct = b.actual_hit_rate != null ? Math.round(b.actual_hit_rate * 100) : null;
          const predPct = b.mean_p_pred != null ? Math.round(b.mean_p_pred * 100) : null;
          return (
            <div
              key={b.bin_label}
              className="rounded-control border border-line/70 bg-panelAlt/80 px-2.5 py-2 text-nano"
            >
              <div className="flex items-center justify-between gap-1">
                <span className="num font-semibold text-inkSoft">p ∈ [{b.bin_label}]</span>
                <span className="num text-muted">{b.count} 笔</span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-surfaceMuted">
                <div
                  className={clsx(
                    "h-full rounded-full transition-colors",
                    hitPct == null
                      ? "bg-line"
                      : predPct != null && hitPct >= predPct
                        ? "bg-positive"
                        : "bg-caution",
                  )}
                  style={{ width: `${hitPct != null ? Math.max(4, hitPct) : 0}%` }}
                />
              </div>
              <div className="num mt-1 flex items-center justify-between text-muted">
                <span>预测 {predPct != null ? `${predPct}%` : "—"}</span>
                <span className="font-medium text-ink">
                  实测 {hitPct != null ? `${hitPct}%` : "—"}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="mt-2 flex items-center gap-1.5 text-[11px] text-muted">
        <Gauge className="h-3 w-3 shrink-0 text-accent" aria-hidden />
        <span>
          Brier 参考锚点：0.000 为完美校准，0.250 为 50% 抛硬币基准；校准系数永远 ≤ 1.00（只下调过度自信胜率，绝不放大仓位）。
        </span>
      </div>
    </div>
  );
}
