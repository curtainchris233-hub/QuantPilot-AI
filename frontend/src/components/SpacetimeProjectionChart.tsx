"use client";

import clsx from "clsx";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { type SpacetimeProjection15d } from "@/lib/api";
import { inferCurrencyFromSymbol } from "@/lib/format";
import { usePreferences } from "@/lib/preferences";
import { InfoTip } from "@/components/motion";
import { EmptyBlock, Pill, fmtMoney, fmtPct } from "@/components/ui";

type ChartRow = {
  date: string;
  historyClose: number | null;
  p50: number | null;
  p25: number | null;
  p75: number | null;
  corridorBase: number | null;
  corridorBand: number | null;
  ret50Pct: number | null;
};

function compactAxisPrice(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 10000) return `${(v / 1000).toFixed(1)}k`;
  if (abs >= 100) return v.toFixed(0);
  if (abs >= 1) return v.toFixed(2);
  return v.toFixed(4);
}

export function SpacetimeProjectionChart({
  projection,
  symbol,
  qualityPassed = true,
  height = 290,
}: {
  projection: SpacetimeProjection15d | null | undefined;
  symbol: string;
  qualityPassed?: boolean;
  height?: number;
}) {
  const { isDark } = usePreferences();
  const ccy = inferCurrencyFromSymbol(symbol);

  if (!projection || !projection.available || !projection.points?.length) {
    return (
      <EmptyBlock
        title="暂无法生成 15 日历史相似情景带"
        description={
          projection?.reason || "该标的已完成历史日线不足 55 根，系统拒绝伪造推演扇形。"
        }
      />
    );
  }

  const safeFinite = (v: unknown, fallback = 0): number =>
    typeof v === "number" && Number.isFinite(v) ? v : fallback;

  const anchorPrice = safeFinite(
    projection.anchor_price ?? projection.points[0]?.p50_price,
    0,
  );
  const rawTail = Array.isArray(projection.history_tail) ? projection.history_tail : [];
  const anchorDate =
    projection.anchor_date || (rawTail.length > 0 ? String(rawTail[rawTail.length - 1]?.date || "T+0") : "T+0");

  const rows: ChartRow[] = [];
  rawTail.forEach((pt, idx) => {
    const isLast = idx === rawTail.length - 1;
    const rawClose = safeFinite(pt?.close, anchorPrice);
    const closeVal = isLast && projection.reanchored_live ? anchorPrice : rawClose;
    rows.push({
      date: String(pt?.date || ""),
      historyClose: Number(closeVal.toFixed(4)),
      p50: isLast ? Number(anchorPrice.toFixed(4)) : null,
      p25: isLast ? Number(anchorPrice.toFixed(4)) : null,
      p75: isLast ? Number(anchorPrice.toFixed(4)) : null,
      corridorBase: isLast ? Number(anchorPrice.toFixed(4)) : null,
      corridorBand: isLast ? 0 : null,
      ret50Pct: isLast ? 0 : null,
    });
  });

  if (rows.length === 0) {
    rows.push({
      date: anchorDate,
      historyClose: Number(anchorPrice.toFixed(4)),
      p50: Number(anchorPrice.toFixed(4)),
      p25: Number(anchorPrice.toFixed(4)),
      p75: Number(anchorPrice.toFixed(4)),
      corridorBase: Number(anchorPrice.toFixed(4)),
      corridorBand: 0,
      ret50Pct: 0,
    });
  }

  for (const pt of projection.points) {
    const p25 = safeFinite(pt?.p25_price, anchorPrice);
    const p50 = safeFinite(pt?.p50_price, anchorPrice);
    const p75 = safeFinite(pt?.p75_price, anchorPrice);
    const low = Math.min(p25, p75);
    const high = Math.max(p25, p75);
    rows.push({
      date: String(pt?.date || ""),
      historyClose: null,
      p50: Number(p50.toFixed(4)),
      p25: Number(low.toFixed(4)),
      p75: Number(high.toFixed(4)),
      corridorBase: Number(low.toFixed(4)),
      corridorBand: Number(Math.max(0, high - low).toFixed(4)),
      ret50Pct: typeof pt?.p50_ret_pct === "number" && Number.isFinite(pt.p50_ret_pct) ? pt.p50_ret_pct : null,
    });
  }

  const priceCandidates: number[] = [];
  for (const r of rows) {
    if (r.historyClose !== null) priceCandidates.push(r.historyClose);
    if (r.p25 !== null) priceCandidates.push(r.p25);
    if (r.p50 !== null) priceCandidates.push(r.p50);
    if (r.p75 !== null) priceCandidates.push(r.p75);
  }
  const rawMin = priceCandidates.length ? Math.min(...priceCandidates) : 0;
  const rawMax = priceCandidates.length ? Math.max(...priceCandidates) : 100;
  const pad = Math.max((rawMax - rawMin) * 0.14, rawMax * 0.018, 0.01);
  const yDomain: [number, number] = [Math.max(0, rawMin - pad), rawMax + pad];

  const is24x7 = projection.calendar_mode === "CONTINUOUS_24X7";
  const resWin = projection.cycle_resistance_window;
  const supWin = projection.cycle_support_window;
  const axisTickColor = isDark ? "#8BA7C7" : "#536C8A";

  return (
    <div className="space-y-2.5">
      {/* Metadata & Honesty Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
        <div className="flex flex-wrap items-center gap-1.5">
          {!qualityPassed ? (
            <Pill tone="caution" title="样本外 AUC/Brier 未达强门槛，仅展示历史相似走势区间供研究参考，不做点预测">
              仅作历史相似情景带参考
            </Pill>
          ) : null}
          <Pill tone={is24x7 ? "accent" : "neutral"}>
            {projection.calendar_label_zh || (is24x7 ? "7×24 连续自然日情景带" : "交易日情景带（跳过周末）")}
          </Pill>
          {projection.reanchored_live ? (
            <Pill tone="positive" title="已按毫秒级最新实时价等比平移锚定 T+0 起点">
              现价实时重锚定
            </Pill>
          ) : null}
          {projection.regime_brake_applied ? (
            <Pill tone="caution" title="当前处于 VIX 倒挂或单标暴跌风控期，已自动归零 FFT 谐波反弹权重">
              风控压制谐波反弹
            </Pill>
          ) : projection.dominant_cycle_days && projection.dominant_cycle_days.length > 0 ? (
            <span className="num rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-[10.5px] text-inkSoft">
              FFT 主频：{projection.dominant_cycle_days.map((d) => `${d}d`).join(" / ")}
            </span>
          ) : null}
        </div>

        <span className="inline-flex items-center gap-1 text-nano text-muted">
          <span>非重叠 KNN-{projection.k_neighbors ?? 5} 历史相似窗 × 0.55 收缩</span>
          <InfoTip text="仅检索互不重叠的历史已完成周期（最小间隔 ≥15 日且严格 i + 15 < t，零未来函数泄漏），全部 P25/P50/P75 分位数统一施以 0.55 样本外收缩。" />
        </span>
      </div>

      {/* Composed Trajectory & Fan Corridor */}
      <div style={{ height }} className="w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 8, right: 14, left: 2, bottom: 4 }}>
            <defs>
              <linearGradient id={`qpCorridor-${symbol}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#2486EC" stopOpacity={isDark ? 0.34 : 0.25} />
                <stop offset="100%" stopColor="#26C9BF" stopOpacity={isDark ? 0.16 : 0.10} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke={isDark ? "rgba(68,108,152,0.22)" : "rgba(98,132,169,0.16)"} />
            <XAxis
              dataKey="date"
              tick={{ fontSize: 10.5, fill: axisTickColor }}
              tickLine={false}
              axisLine={{ stroke: isDark ? "rgba(68,108,152,0.3)" : "rgba(98,132,169,0.2)" }}
              minTickGap={30}
            />
            <YAxis
              orientation="right"
              domain={yDomain}
              allowDataOverflow
              tickFormatter={compactAxisPrice}
              tick={{ fontSize: 10.5, fill: axisTickColor }}
              tickLine={false}
              axisLine={false}
              width={56}
            />
            <Tooltip
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                const row = payload[0]?.payload as ChartRow | undefined;
                if (!row) return null;
                return (
                  <div className="glass-card-dense rounded-[12px] px-3 py-2 text-micro shadow-raised">
                    <div className="num font-semibold text-ink">{label}</div>
                    {row.historyClose !== null && row.p50 === null ? (
                      <div className="mt-1 flex items-center justify-between gap-4 text-inkSoft">
                        <span>历史实盘收盘</span>
                        <strong className="num text-ink">{fmtMoney(row.historyClose, 2, ccy)}</strong>
                      </div>
                    ) : null}
                    {row.p50 !== null ? (
                      <div className="mt-1 space-y-0.5">
                        <div className="flex items-center justify-between gap-4">
                          <span className="text-accentStrong">相似情景中位 P50</span>
                          <strong className="num text-ink">
                            {fmtMoney(row.p50, 2, ccy)}
                            {row.ret50Pct !== null ? ` (${fmtPct(row.ret50Pct)})` : ""}
                          </strong>
                        </div>
                        {row.p25 !== null && row.p75 !== null && row.corridorBand !== 0 ? (
                          <div className="flex items-center justify-between gap-4 text-nano text-muted">
                            <span>15日相似情景带 (P25~P75)</span>
                            <span className="num">
                              {fmtMoney(row.p25, 2, ccy)} ~ {fmtMoney(row.p75, 2, ccy)}
                            </span>
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                );
              }}
            />
            <ReferenceLine
              x={anchorDate}
              stroke="#389BFF"
              strokeDasharray="3 3"
              strokeOpacity={0.65}
            />
            <Area
              type="monotone"
              dataKey="corridorBase"
              stackId="fan"
              stroke="none"
              fill="transparent"
              connectNulls={false}
              isAnimationActive={false}
            />
            <Area
              type="monotone"
              dataKey="corridorBand"
              stackId="fan"
              stroke="none"
              fill={`url(#qpCorridor-${symbol})`}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="p75"
              stroke="#45B9F5"
              strokeWidth={1.1}
              strokeDasharray="3 3"
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="p25"
              stroke="#26C9BF"
              strokeWidth={1.1}
              strokeDasharray="3 3"
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="historyClose"
              stroke={isDark ? "#D4E8FF" : "#1C3554"}
              strokeWidth={2.2}
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="p50"
              stroke="#2474E9"
              strokeWidth={qualityPassed ? 2.2 : 1.4}
              strokeOpacity={qualityPassed ? 0.95 : 0.48}
              strokeDasharray="5 3"
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Cycle Support / Resistance Window Callouts */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <div className="glass-subcard flex items-center justify-between px-3 py-2 text-micro">
          <span className="text-muted">T+0 锚定基准价</span>
          <strong className="num text-ink">{fmtMoney(anchorPrice, 2, ccy)}</strong>
        </div>
        <div className="glass-subcard flex items-center justify-between px-3 py-2 text-micro">
          <span className="text-muted">相似情景回踩窗</span>
          {supWin ? (
            <span className="num font-semibold text-ink">
              T+{supWin.step} ({String(supWin.date ?? "").slice(5) || "—"}) ·{" "}
              <span className={clsx((supWin.ret_pct ?? 0) >= 0 ? "text-positive" : "text-negative")}>
                {fmtMoney(supWin.price, 2, ccy)}
              </span>
            </span>
          ) : (
            <span className="text-muted">—</span>
          )}
        </div>
        <div className="glass-subcard flex items-center justify-between px-3 py-2 text-micro">
          <span className="text-muted">相似情景上沿窗</span>
          {resWin ? (
            <span className="num font-semibold text-ink">
              T+{resWin.step} ({String(resWin.date ?? "").slice(5) || "—"}) ·{" "}
              <span className={clsx((resWin.ret_pct ?? 0) >= 0 ? "text-positive" : "text-negative")}>
                {fmtMoney(resWin.price, 2, ccy)}
              </span>
            </span>
          ) : (
            <span className="text-muted">—</span>
          )}
        </div>
      </div>

      {projection.analog_match_dates && projection.analog_match_dates.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-muted">
          <span>非重叠历史相似形态锚点日：</span>
          {projection.analog_match_dates.map((d) => (
            <span
              key={d}
              className="num rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-inkSoft"
            >
              {d}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
