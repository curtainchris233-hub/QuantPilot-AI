"use client";

import { useMemo } from "react";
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
import { Info, ShieldAlert } from "lucide-react";
import type { Bar, SrAnchorResponse, SymbolPredictionResponse } from "@/lib/api";
import { inferCurrencyFromSymbol } from "@/lib/format";
import { usePreferences } from "@/lib/preferences";
import { LoadingBlock, Pill } from "@/components/ui";
import {
  deriveScenarioBand,
  resolveScenarioStatus,
  type ScenarioBand,
} from "@/features/research/researchDerive";

const NUM2 = (value: number | null | undefined): string =>
  typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : "不可用";

function ScenarioLegendRow({
  color,
  title,
  text,
  value,
  percentile,
  ccy,
}: {
  color: string;
  title: string;
  text: string;
  value: number | null;
  percentile: string;
  ccy: string;
}) {
  return (
    <li className="min-w-0">
      <div className="flex items-center gap-1.5">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: color }} aria-hidden />
        <span className="text-micro font-semibold text-ink">{title}</span>
      </div>
      <p className="mt-0.5 pl-3.5 text-[11px] leading-4 text-inkSoft">{text}</p>
      <p className="num pl-3.5 text-[11px] leading-4 text-muted">
        {value === null ? "价位不可用" : `${NUM2(value)} ${ccy}（${percentile}）`}
      </p>
    </li>
  );
}

/**
 * 区域「情景分析」——参考图首屏右下。
 *
 * 真实性约束（本页最关键）：
 * - 仅当后端概率模型通过样本外质量门槛、且允许点位外推时，才绘制乐观/基准/谨慎三档区间；
 * - 否则一律显示「不可用 + 原因」，并只给出可核验的实际价位（支撑/阻力/ATR/近20日区间），
 *   绝不生成看似精确的假概率。
 */
export function ResearchScenarioCard({
  prediction,
  predictionLoading,
  predictionError,
  bars,
  srAnchors,
  symbol,
}: {
  prediction: SymbolPredictionResponse | null;
  predictionLoading: boolean;
  predictionError: string | null;
  bars: Bar[];
  srAnchors: SrAnchorResponse | null;
  symbol: string;
}) {
  const { isDark } = usePreferences();
  const status = resolveScenarioStatus(prediction, predictionLoading, predictionError);
  const band = useMemo<ScenarioBand | null>(() => deriveScenarioBand(prediction), [prediction]);
  const modelCard = prediction?.model_card ?? null;
  const trainWindow =
    modelCard && typeof modelCard.train_window === "object" ? modelCard.train_window : null;
  const oosWindow =
    modelCard && typeof modelCard.oos_window === "object" ? modelCard.oos_window : null;
  const ccy = inferCurrencyFromSymbol(symbol, prediction?.prediction?.market === "US" ? "USD" : null);

  const history = useMemo(() => {
    const closes = (bars || [])
      .filter((bar) => typeof bar.close === "number" && Number.isFinite(bar.close))
      .slice(-20)
      .map((bar) => ({ date: String(bar.date).slice(0, 10), hist: bar.close as number }));
    return closes;
  }, [bars]);

  const lastClose = history.length > 0 ? history[history.length - 1].hist : null;
  const window20 = useMemo(() => {
    if (history.length < 5) return null;
    const values = history.map((point) => point.hist);
    return { low: Math.min(...values), high: Math.max(...values) };
  }, [history]);

  const chartRows = useMemo(() => {
    if (status.state !== "available" || !prediction?.spacetime_15d?.points) {
      return history.map((point) => ({ ...point, p25: null, p50: null, p75: null }));
    }
    const projection = prediction.spacetime_15d.points;
    const seen = new Set(history.map((point) => point.date));
    const future = projection
      .filter((point) => point.date && !seen.has(String(point.date).slice(0, 10)))
      .map((point) => ({
        date: String(point.date).slice(0, 10),
        hist: null as number | null,
        p25: typeof point.p25_price === "number" ? point.p25_price : null,
        p50: typeof point.p50_price === "number" ? point.p50_price : null,
        p75: typeof point.p75_price === "number" ? point.p75_price : null,
      }));
    return [...history.map((point) => ({ ...point, p25: null, p50: null, p75: null })), ...future];
  }, [history, prediction, status.state]);

  const stroke = isDark ? "#7BA0FF" : "#315CF5";
  const gridStroke = isDark ? "rgba(130,167,214,0.24)" : "rgba(120,156,199,0.22)";
  const axisColor = isDark ? "#9DBBD8" : "#64748B";
  const upColor = isDark ? "#4FD69A" : "#0F7B4F";
  const baseColor = isDark ? "#7BA0FF" : "#315CF5";
  const downColor = isDark ? "#F46678" : "#C02A42";

  const statusPill =
    status.state === "available" ? (
      <Pill tone="positive">已通过质量门槛</Pill>
    ) : status.state === "loading" ? (
      <Pill tone="neutral">概率模型加载中</Pill>
    ) : (
      <Pill tone="caution">情景推演不可用</Pill>
    );

  return (
    <section
      data-design-region="情景分析"
      aria-label="情景分析"
      className="glass-card flex h-full min-w-0 flex-col p-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">情景分析</h2>
          {statusPill}
          {status.state === "available" && band ? (
            <span className="text-nano text-muted">推演区间：{band.horizonLabel}</span>
          ) : null}
        </div>
        {prediction?.prediction?.as_of_date ? (
          <span className="num text-nano text-muted">数据截止 {prediction.prediction.as_of_date}</span>
        ) : null}
      </div>

      {status.state === "loading" ? (
        <LoadingBlock label="正在读取该标的概率模型与质量门槛…" rows={3} />
      ) : (
        <div className="mt-1.5 flex min-w-0 flex-1 flex-col gap-2.5 lg:flex-row">
          <div className="min-w-0 flex-1">
            {chartRows.length > 0 ? (
              <div className="h-[138px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={chartRows} margin={{ top: 8, right: 6, bottom: 0, left: -18 }}>
                    <defs>
                      <linearGradient id="scenario-up" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={upColor} stopOpacity={0.16} />
                        <stop offset="100%" stopColor={upColor} stopOpacity={0.02} />
                      </linearGradient>
                      <linearGradient id="scenario-down" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={downColor} stopOpacity={0.02} />
                        <stop offset="100%" stopColor={downColor} stopOpacity={0.16} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid stroke={gridStroke} strokeDasharray="3 3" vertical={false} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 10.5, fill: axisColor }}
                      tickLine={false}
                      axisLine={{ stroke: gridStroke }}
                      minTickGap={18}
                    />
                    <YAxis
                      tick={{ fontSize: 10.5, fill: axisColor }}
                      tickLine={false}
                      axisLine={false}
                      width={54}
                      domain={["auto", "auto"]}
                    />
                    <Tooltip
                      formatter={(value: unknown, name: string) => {
                        const label =
                          name === "hist"
                            ? "真实收盘"
                            : name === "p75"
                              ? "上四分位"
                              : name === "p50"
                                ? "中位"
                                : name === "p25"
                                  ? "下四分位"
                                  : String(name);
                        return [typeof value === "number" ? value.toFixed(2) : "不可用", label];
                      }}
                      labelStyle={{ color: isDark ? "#EAF2FB" : "#112440", fontWeight: 600 }}
                      contentStyle={{
                        fontSize: 12,
                        borderRadius: 10,
                        borderColor: isDark ? "rgba(112,160,214,0.28)" : "rgba(196,216,238,0.9)",
                        background: isDark ? "rgba(13,24,41,0.96)" : "rgba(255,255,255,0.97)",
                      }}
                    />
                    {status.state === "available" && prediction?.spacetime_15d?.anchor_date ? (
                      <ReferenceLine
                        x={String(prediction.spacetime_15d.anchor_date)}
                        stroke={isDark ? "rgba(180,205,230,0.5)" : "rgba(100,116,139,0.45)"}
                        strokeDasharray="4 3"
                      />
                    ) : null}
                    {status.state === "available" ? (
                      <Area dataKey="p75" stroke="none" fill="url(#scenario-up)" />
                    ) : null}
                    {status.state === "available" ? (
                      <Area dataKey="p25" stroke="none" fill="url(#scenario-down)" />
                    ) : null}
                    <Line
                      type="monotone"
                      dataKey="hist"
                      name="hist"
                      stroke={stroke}
                      strokeWidth={2}
                      dot={false}
                      connectNulls={false}
                    />
                    {status.state === "available" ? (
                      <>
                        <Line
                          type="monotone"
                          dataKey="p75"
                          stroke={upColor}
                          strokeWidth={1.6}
                          strokeDasharray="5 4"
                          dot={false}
                          connectNulls={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="p50"
                          stroke={baseColor}
                          strokeWidth={1.6}
                          strokeDasharray="5 4"
                          dot={false}
                          connectNulls={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="p25"
                          stroke={downColor}
                          strokeWidth={1.6}
                          strokeDasharray="5 4"
                          dot={false}
                          connectNulls={false}
                        />
                      </>
                    ) : null}
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <div className="flex h-[138px] items-center justify-center rounded-subcard bg-panelAlt/60 px-3 text-center text-micro text-muted">
                该标的近期日线不可用，无法绘制走势图。
              </div>
            )}
          </div>

          <div className="min-w-0 lg:w-[206px] lg:shrink-0">
            {status.state === "available" && band ? (
              <ul className="space-y-1.5 rounded-subcard border border-line bg-panelAlt/40 p-2">
                <ScenarioLegendRow
                  color={upColor}
                  title={band.optimistic.label}
                  text={band.optimistic.text}
                  value={band.optimistic.value}
                  percentile={band.optimistic.percentile}
                  ccy={ccy}
                />
                <ScenarioLegendRow
                  color={baseColor}
                  title={band.base.label}
                  text={band.base.text}
                  value={band.base.value}
                  percentile={band.base.percentile}
                  ccy={ccy}
                />
                <ScenarioLegendRow
                  color={downColor}
                  title={band.cautious.label}
                  text={band.cautious.text}
                  value={band.cautious.value}
                  percentile={band.cautious.percentile}
                  ccy={ccy}
                />
              </ul>
            ) : (
              <div className="rounded-subcard border border-caution/35 bg-cautionSoft/30 p-2">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-caution">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" aria-hidden />
                  概率与区间情景不可用
                </div>
                <p
                  className="mt-1 line-clamp-3 text-[11px] leading-4 text-inkSoft"
                  title={status.state === "unavailable" ? status.reason : undefined}
                >
                  {status.state === "unavailable" ? status.reason : "概率模型尚未返回。"}
                  {status.state === "unavailable" && status.detail.length > 0
                    ? ` ${status.detail.slice(0, 2).join(" · ")}`
                    : ""}
                </p>
                <p className="mt-1 text-[11px] leading-4 text-caution">
                  按数据质量门槛，不展示上涨/下跌概率与点位区间。
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5 border-t border-line pt-1 sm:grid-cols-4">
        <div className="flex min-w-0 items-baseline justify-between gap-1">
          <dt className="truncate text-[11px] text-inkSoft">最新收盘</dt>
          <dd className="num shrink-0 text-[11px] font-semibold text-ink">
            {lastClose === null ? "不可用" : NUM2(lastClose)}
          </dd>
        </div>
        <div className="flex min-w-0 items-baseline justify-between gap-1">
          <dt className="truncate text-[11px] text-inkSoft">20日支撑/阻力</dt>
          <dd className="num shrink-0 text-[11px] font-semibold text-ink">
            {srAnchors?.available === false ? "不可用" : `${NUM2(srAnchors?.s1)} / ${NUM2(srAnchors?.r1)}`}
          </dd>
        </div>
        <div className="flex min-w-0 items-baseline justify-between gap-1">
          <dt className="truncate text-[11px] text-inkSoft">近20日区间</dt>
          <dd className="num shrink-0 text-[11px] font-semibold text-ink">
            {window20 ? `${NUM2(window20.low)} – ${NUM2(window20.high)}` : "不可用"}
          </dd>
        </div>
        <div className="flex min-w-0 items-baseline justify-between gap-1">
          <dt className="flex min-w-0 items-center gap-1 truncate text-[11px] text-inkSoft">
            14日波动
            <span title="ATR14 ÷ 现价，来自后端结构性价位接口" className="text-muted">
              <Info className="h-3 w-3" aria-hidden />
            </span>
          </dt>
          <dd className="num shrink-0 text-[11px] font-semibold text-ink">
            {typeof srAnchors?.atr_pct_14 === "number" ? `${srAnchors.atr_pct_14.toFixed(1)}%` : "不可用"}
          </dd>
        </div>
      </dl>

      <p className="mt-1 line-clamp-1 text-[11px] leading-4 text-muted" title={`${prediction?.disclaimer || ""}`}>
        {status.state === "available"
          ? "实线为真实收盘；虚线为历史相似形态 25%/50%/75% 分位推演，不是价格承诺。"
          : "实线为真实收盘价；未来情景带在质量门槛通过前不绘制。"}
        {prediction?.disclaimer ? ` ${prediction.disclaimer}` : ""}
        {prediction?.model_version ? <span className="num"> · 模型 {prediction.model_version}</span> : null}
        {prediction?.data_cutoff_date ? <span className="num"> · 样本截止 {prediction.data_cutoff_date}</span> : null}
      </p>
      {modelCard ? (
        <p className="mt-0.5 line-clamp-2 text-[11px] leading-4 text-muted">
          <span>
            回测区间与成本口径：策略信号按次日开盘进场，双边 10 bps（手续费+滑点）。
          </span>
          {trainWindow?.start_date && trainWindow?.end_date ? (
            <span className="num">
              {" "}
              · 训练区间 {trainWindow.start_date} — {trainWindow.end_date}
              （{trainWindow.sample_count ?? 0} 样本）
            </span>
          ) : null}
          {oosWindow?.start_date && oosWindow?.end_date ? (
            <span className="num">
              {" "}
              · 样本外区间 {oosWindow.start_date} — {oosWindow.end_date}
              （{oosWindow.sample_count ?? 0} 样本）
            </span>
          ) : null}
        </p>
      ) : null}
    </section>
  );
}
