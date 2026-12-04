"use client";

/**
 * 07 个股详情 · 「综合评分」与评分口径
 *
 * 数据来自 `/api/scoring/evaluate/{symbol}`（与 01 选股雷达、03 投研分析同一个评分接口）。
 * 三格分数 = 投资价值 / 交易时机 / 风险；风险方向相反（越低越好），所以低分红、高分蓝。
 * 「评分详情」里的一行说明不是模型自己写的解释，而是把后端实测输入原样列出来，方便核对口径。
 */

import { useState } from "react";
import { METRIC_KEYS } from "@/lib/metricKeys";
import clsx from "clsx";
import { ChevronDown, Info } from "lucide-react";
import { Pill, fmtNumber } from "@/components/ui";
import type { ScoreProvenance, ScoreResult } from "@/lib/api";
import { InfoTip } from "@/components/motion";
import { scoreBand, scoreValueOrNull } from "./stockHelpers";

function measured(provenance?: ScoreProvenance | null): Record<string, unknown> {
  return (provenance?.measured_inputs || {}) as Record<string, unknown>;
}

function num(inputs: Record<string, unknown>, key: string): number | null {
  const raw = inputs[key];
  return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
}

function pct(value: number | null, digits = 1): string | null {
  if (value === null) return null;
  const v = value * 100;
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

/** 用后端实测输入拼出「依据」，不写主观形容词。 */
export function scoreEvidence(
  dimension: "investment" | "timing" | "risk",
  provenance?: ScoreProvenance | null,
): string {
  const inputs = measured(provenance);
  const parts: string[] = [];
  if (dimension === "investment") {
    const gm = num(inputs, "gross_margin");
    const roe = num(inputs, "roe");
    const rg = num(inputs, METRIC_KEYS.revenueGrowthYoy);
    const pe = num(inputs, "pe_ttm");
    if (gm !== null) parts.push(`毛利率 ${(gm * 100).toFixed(1)}%`);
    if (roe !== null) parts.push(`ROE ${(roe * 100).toFixed(1)}%`);
    const rgPct = pct(rg);
    if (rgPct) parts.push(`营收同比 ${rgPct}`);
    if (pe !== null) parts.push(`PE ${pe.toFixed(1)}`);
  } else if (dimension === "timing") {
    const ma20 = num(inputs, "ma20");
    const rsi = num(inputs, "rsi14");
    const vr = num(inputs, "volume_ratio_20d");
    const r20 = num(inputs, "return_20d");
    if (ma20 !== null) parts.push(`MA20 ${ma20.toFixed(2)}`);
    if (rsi !== null) parts.push(`RSI14 ${rsi.toFixed(1)}`);
    if (vr !== null) parts.push(`20 日量比 ${vr.toFixed(2)}`);
    const r20Pct = pct(r20);
    if (r20Pct) parts.push(`近 20 日 ${r20Pct}`);
  } else {
    const vix = num(inputs, "vix");
    const beta = num(inputs, "beta");
    const pe = num(inputs, "pe_ratio");
    const vol = num(inputs, "volatility_20d");
    if (vix !== null) parts.push(`VIX ${vix.toFixed(1)}`);
    if (beta !== null) parts.push(`β ${beta.toFixed(2)}`);
    if (pe !== null) parts.push(`PE ${pe.toFixed(1)}`);
    if (vol !== null) parts.push(`20 日波动 ${(vol * 100).toFixed(1)}%`);
  }
  if (parts.length === 0) return "后端未返回该维度的实测输入";
  return parts.join("・");
}

const DIMENSIONS = [
  { key: "investment" as const, label: "投资价值", invert: false },
  { key: "timing" as const, label: "交易时机", invert: false },
  { key: "risk" as const, label: "风险", invert: true },
];

export function StockScoreCard({
  score,
  loading,
  error,
  unavailable,
  onOpenDetail,
}: {
  score: ScoreResult | null;
  loading: boolean;
  error: string | null;
  unavailable: boolean;
  onOpenDetail?: () => void;
}) {
  const [detailOpen, setDetailOpen] = useState(true);
  const values: Record<"investment" | "timing" | "risk", number | null> = {
    investment: scoreValueOrNull(score?.investment_score, unavailable),
    timing: scoreValueOrNull(score?.timing_score, unavailable),
    risk: scoreValueOrNull(score?.risk_score, unavailable),
  };
  const composite = scoreValueOrNull(score?.composite_score, unavailable);
  const status = score?.data_quality?.score_status;
  const statusLabel =
    status === "OK"
      ? "数据完整"
      : status === "PARTIAL" || status === "PARTIAL_INPUTS"
        ? "部分输入缺失"
        : status === "STALE_INPUT"
          ? "使用缓存行情"
          : status === "UNAVAILABLE"
            ? "无法计算"
            : "状态未知";

  return (
    <section data-design-region="综合评分" className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 px-3.5 pt-3">
        <div className="flex min-w-0 flex-wrap items-baseline gap-1.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">综合评分</h2>
          <span className="text-micro text-muted" title="投资价值与交易时机加权后按风险扣减">
            （量化模型，{statusLabel}）
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {composite !== null ? (
            <Pill tone="accent" title="综合评分 = 投资价值与交易时机加权后按风险扣减">
              综合 {fmtNumber(composite, 1)}
            </Pill>
          ) : null}
          <button
            type="button"
            onClick={onOpenDetail}
            className="pressable rounded-control px-1.5 py-0.5 text-nano font-medium text-accentStrong hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          >
            评分口径 →
          </button>
        </div>
      </div>

      {loading && !score ? (
        <div className="px-3.5 py-6 text-center text-micro text-muted">正在计算三维评分…</div>
      ) : error && !score ? (
        <div className="px-3.5 py-6 text-center text-micro text-muted">评分不可用：{error}</div>
      ) : (
        <>
          <div className="mt-2 grid grid-cols-3 gap-2 px-3.5">
            {DIMENSIONS.map((dim) => {
              const band = scoreBand(values[dim.key], dim.invert);
              return (
                <div
                  key={dim.key}
                  className={clsx("flex min-w-0 flex-col items-center justify-center rounded-subcard px-2 py-2", band.boxClass)}
                  title={
                    dim.invert
                      ? "风险分越低越安全，方向与投资价值/交易时机相反"
                      : "分数越高越好，满分 100"
                  }
                >
                  <span className="truncate text-micro font-medium text-inkSoft">{dim.label}</span>
                  <span className="mt-1 flex items-baseline gap-0.5">
                    <span className={clsx("num text-h2 font-bold leading-none", band.textClass)}>
                      {values[dim.key] === null ? "不可用" : fmtNumber(values[dim.key], 0)}
                    </span>
                    {values[dim.key] !== null ? <span className="text-nano text-muted">/ 100</span> : null}
                  </span>
                </div>
              );
            })}
          </div>

          <div className="mt-2.5 border-t border-line/70 px-3.5 pb-3 pt-2">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setDetailOpen((prev) => !prev)}
                aria-expanded={detailOpen}
                className="pressable inline-flex items-center gap-1.5 rounded-control py-0.5 text-left text-label font-semibold text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <ChevronDown
                  className={clsx("h-3.5 w-3.5 transition-transform duration-fast", detailOpen ? "" : "-rotate-90")}
                  aria-hidden
                />
                评分详情
              </button>
              <InfoTip text="每行数字来自后端评分接口；右侧列出的是该维度实际用到的输入，可逐项核对，不是模型自述结论。" />
            </div>

            {detailOpen ? (
              <ul className="mt-1.5 space-y-1.5">
                {DIMENSIONS.map((dim) => {
                  const band = scoreBand(values[dim.key], dim.invert);
                  const evidence = scoreEvidence(dim.key, score?.provenance?.[dim.key]);
                  return (
                    <li key={dim.key} className="flex items-baseline gap-2 text-micro">
                      <span className="w-[52px] shrink-0 text-muted">{dim.label}</span>
                      <span
                        className={clsx(
                          "num inline-flex h-[22px] w-[42px] shrink-0 items-center justify-center rounded-pill font-semibold",
                          band.boxClass,
                          band.textClass,
                        )}
                      >
                        {values[dim.key] === null ? "—" : fmtNumber(values[dim.key], 0)}
                      </span>
                      <span className="min-w-0 flex-1 text-muted">{evidence}</span>
                    </li>
                  );
                })}
              </ul>
            ) : null}
            {unavailable ? (
              <p className="mt-1.5 flex items-start gap-1 text-nano text-caution">
                <Info className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
                缺有效价格，评分已停算；这里不显示任何分数，避免被当成真实结论。
              </p>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}
