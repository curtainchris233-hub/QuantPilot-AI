"use client";

import clsx from "clsx";
import { Info } from "lucide-react";
import { Badge, Pill, fmtMoney, fmtNumber } from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import {
  MA_PERIODS,
  UNAVAILABLE,
  fmtSigned,
  fmtVolumeZh,
  kdjMeta,
  macdMeta,
  momentumMeta,
} from "./trendHelpers";

const PRESET_LABEL: Record<string, string> = {
  practical: "实用新笔（≥4 合并 K 成笔）",
  strict: "严格五K（经典 5 合并 K 两阶段）",
  loose: "敏锐短线（3 合并 K 快速成笔）",
};

function Row({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: "positive" | "negative" | "neutral" | "caution";
}) {
  return (
    <div className="flex items-center justify-between gap-2 py-0.5">
      <span className="shrink-0 text-muted">{label}</span>
      <span
        className={clsx(
          "num min-w-0 truncate text-right font-semibold",
          tone === "positive"
            ? "text-positive"
            : tone === "negative"
              ? "text-negative"
              : tone === "caution"
                ? "text-caution"
                : "text-ink",
        )}
        title={hint || value}
      >
        {value}
      </span>
    </div>
  );
}

/** 「指标详情」页签：所有数值都由当前标的、当前周期的真实 K 线本地计算，口径写在块内。 */
export function TrendIndicatorDetail({ tw }: { tw: TrendWorkbenchState }) {
  const {
    matchedAnalysis,
    momentum,
    ccy,
    interval,
    selectedIndicatorRef,
    indicatorOverlayQuery,
    setSelectedIndicatorRef,
    indicatorLibQuery,
    preset,
    layers,
  } = tw;

  if (!matchedAnalysis) {
    return <div className="px-3 py-4 text-micro text-muted">正在计算指标…</div>;
  }

  const bars = matchedAnalysis.chanlun.bars;
  const latestMa = momentum.ma.latest;
  const lastBar = bars.length ? bars[bars.length - 1] : null;
  const indicatorName =
    indicatorOverlayQuery.data?.name_zh ||
    (selectedIndicatorRef
      ? (indicatorLibQuery.data?.indicators || []).find(
          (ind) => `tpl:${ind.id}` === selectedIndicatorRef,
        )?.name_zh || "已选择（计算中）"
      : null);
  const diag = matchedAnalysis.chanlun.diagnostics;
  const divergences = matchedAnalysis.chanlun.divergences || [];
  const macdTone = macdMeta(momentum.macd.hist, momentum.macd.dif, momentum.macd.dea);
  const rsiMeta = momentumMeta(momentum.rsi.value);
  const kMeta = kdjMeta(momentum.kdj.k);

  return (
    <div className="grid min-h-0 grid-cols-1 gap-2 overflow-y-auto p-2 md:grid-cols-2">
      <section className="rounded-subcard border border-line bg-panelAlt/40 p-2">
        <h3 className="mb-1 flex items-center justify-between text-nano font-semibold text-ink">
          均线与量能
          <Badge tone="accent">{matchedAnalysis.interval_label}</Badge>
        </h3>
        {MA_PERIODS.map((period) => (
          <Row
            key={period}
            label={`MA${period}`}
            value={
              typeof latestMa[period] === "number"
                ? fmtMoney(latestMa[period], 2, ccy)
                : UNAVAILABLE
            }
            hint={
              typeof latestMa[period] === "number"
                ? `简单移动平均，${period} 根收盘均值`
                : `K 线不足 ${period} 根，按规则留空不补值`
            }
          />
        ))}
        <div className="mt-1 border-t border-line/60 pt-1">
          <Row
            label="成交量"
            value={fmtVolumeZh(momentum.volume.latest)}
            hint={lastBar ? `最后一根：${lastBar.label}` : undefined}
          />
          <Row label="量能 MA5" value={fmtVolumeZh(momentum.volume.ma5)} />
          <Row label="量能 MA10" value={fmtVolumeZh(momentum.volume.ma10)} />
        </div>
      </section>

      <section className="rounded-subcard border border-line bg-panelAlt/40 p-2">
        <h3 className="mb-1 flex items-center justify-between text-nano font-semibold text-ink">
          动量指标
          <span className="inline-flex items-center gap-1">
            <Pill tone={macdTone.tone}>{macdTone.label}</Pill>
            <Pill tone={kMeta.tone}>{kMeta.label}</Pill>
          </span>
        </h3>
        <Row
          label="MACD DIF"
          value={fmtNumber(momentum.macd.dif, 3)}
          hint="12 / 26 指数平滑差"
        />
        <Row label="MACD DEA" value={fmtNumber(momentum.macd.dea, 3)} />
        <Row
          label="MACD 柱"
          value={fmtNumber(momentum.macd.hist, 3)}
          tone={typeof momentum.macd.hist === "number" && momentum.macd.hist >= 0 ? "positive" : "negative"}
          hint="2 ×（DIF − DEA）"
        />
        <div className="mt-1 border-t border-line/60 pt-1">
          <Row
            label="RSI (14)"
            value={
              typeof momentum.rsi.value === "number"
                ? `${fmtNumber(momentum.rsi.value, 1)}（${fmtSigned(momentum.rsi.delta, 1)}）`
                : UNAVAILABLE
            }
            hint={`Wilder 平滑；状态：${rsiMeta.label}`}
          />
          <Row
            label="KDJ (9,3,3)"
            value={
              typeof momentum.kdj.k === "number"
                ? `K ${fmtNumber(momentum.kdj.k, 1)} / D ${fmtNumber(momentum.kdj.d, 1)} / J ${fmtNumber(momentum.kdj.j, 1)}`
                : UNAVAILABLE
            }
          />
        </div>
      </section>

      <section className="rounded-subcard border border-line bg-panelAlt/40 p-2">
        <h3 className="mb-1 text-nano font-semibold text-ink">数据来源与计算口径</h3>
        <p className="flex items-start gap-1 text-nano leading-relaxed text-muted">
          <Info className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
          <span>
            K 线来源 <strong className="font-medium text-inkSoft">{matchedAnalysis.data_quality.source}</strong>
            · 共 <span className="num">{bars.length}</span> 根 · 周期 {matchedAnalysis.interval_label}
            {lastBar ? ` · 最新一根 ${lastBar.label}` : ""}。
            均线（MA5/10/20/60）、RSI(14)、KDJ(9,3,3)、量能均线均为本地按收盘价计算，
            与主图、右栏、信号表使用同一份 K 线，不存在第二套口径。
          </span>
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-1">
          <Badge tone="neutral">
            主图叠加：{indicatorName || "未叠加额外指标"}
          </Badge>
          {indicatorOverlayQuery.data ? (
            <button
              type="button"
              onClick={() => setSelectedIndicatorRef("")}
              className="pressable rounded-pill border border-line bg-panelSolid px-1.5 py-0.5 text-nano text-muted hover:text-ink"
            >
              清除叠加
            </button>
          ) : null}
        </div>
      </section>

      <section className="rounded-subcard border border-line bg-panelAlt/40 p-2">
        <h3 className="mb-1 flex items-center justify-between text-nano font-semibold text-ink">
          结构诊断与背离
          <span className="num font-normal text-muted">
            {matchedAnalysis.effective_interval === interval ? "" : matchedAnalysis.interval_label}
          </span>
        </h3>
        <Row label="成笔口径" value={PRESET_LABEL[diag?.preset || preset] || "实用新笔"} />
        <Row
          label="合并比例"
          value={
            diag ? `${fmtNumber(diag.containment_merge_ratio_pct, 1)}%` : UNAVAILABLE
          }
          hint="包含处理后合并 K 线占比"
        />
        <Row
          label="结构不变量"
          value={diag ? (diag.invariants.all_passed ? "全部通过" : "存在告警") : UNAVAILABLE}
          tone={diag ? (diag.invariants.all_passed ? "positive" : "caution") : "neutral"}
        />
        <Row
          label="笔 / 中枢 / 信号"
          value={`${matchedAnalysis.chanlun.strokes.length} / ${matchedAnalysis.chanlun.zhongshu.length} / ${matchedAnalysis.chanlun.signals.length}`}
        />
        <Row label="图层开启" value={
          Object.entries(layers).filter(([, v]) => v).length + " 层"
        } />
        {(matchedAnalysis.chanlun.pending || []).length > 0 ? (
          <div className="mt-1 border-t border-line/60 pt-1">
            <div className="mb-0.5 flex items-center justify-between text-nano font-medium text-ink">
              <span>结构预判触发监控</span>
              <span className="text-muted">
                {(matchedAnalysis.chanlun.pending || []).filter((p) => p.is_near).length} 项临近（≤0.5%）
              </span>
            </div>
            <ul className="space-y-0.5">
              {(matchedAnalysis.chanlun.pending || []).slice(0, 5).map((p) => (
                <li
                  key={`${p.code}-${p.trigger_price}`}
                  className="flex items-center justify-between gap-1 text-nano text-muted"
                  title={p.condition_zh}
                >
                  <span className="min-w-0 truncate">
                    <span className={p.side === "BUY" ? "text-positive" : "text-negative"}>{p.code}</span>{" "}
                    {p.name} · {p.status_label_zh}
                  </span>
                  <span className="num shrink-0 text-inkSoft">
                    {fmtMoney(p.trigger_price, 2, ccy)}（{fmtSigned(p.distance_pct)}%）
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {divergences.length > 0 ? (
          <ul className="mt-1 space-y-0.5 border-t border-line/60 pt-1">
            {divergences
              .slice(-3)
              .reverse()
              .map((d) => (
                <li
                  key={`${d.kind}-${d.bar_idx}`}
                  className="flex items-center justify-between gap-1 text-nano text-muted"
                >
                  <span className="truncate">
                    {d.label} · {d.kind_label}
                  </span>
                  <span className="num shrink-0 text-inkSoft">{fmtMoney(d.price, 2, ccy)}</span>
                </li>
              ))}
          </ul>
        ) : (
          <p className="mt-1 text-nano text-muted">当前窗口未出现 MACD 背驰。</p>
        )}
      </section>
    </div>
  );
}
