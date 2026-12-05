"use client";

import Link from "next/link";
import clsx from "clsx";
import { Info } from "lucide-react";
import type { Bar, Quote } from "@/lib/api";
import { fmtNumber, fmtPct, Pill, Sparkline } from "@/components/ui";
import { MARKET_INDEX_SPECS, type IndexSpec, type MarketTab } from "@/lib/markets";
import type { MarketBreadth } from "@/lib/marketPulse";
import { MarketComparisonChart } from "./MarketComparisonChart";
import { marketOverviewBadge } from "./marketOverviewStatus";

function priceText(quote: Quote | null): string {
  if (!quote || typeof quote.price !== "number" || quote.price <= 0 || quote.quality_status === "UNAVAILABLE") {
    return "不可用";
  }
  return fmtNumber(quote.price, 2);
}

function changeTone(v: number | null | undefined): string {
  if (v === null || v === undefined) return "text-muted";
  if (v > 0) return "text-up";
  if (v < 0) return "text-down";
  return "text-muted";
}

function IndexTile({
  spec,
  quote,
  bars,
  loading,
}: {
  spec: IndexSpec;
  quote: Quote | null;
  bars: Bar[];
  loading: boolean;
}) {
  const usable =
    quote && typeof quote.price === "number" && quote.price > 0 && quote.quality_status !== "UNAVAILABLE";
  const changePct = usable ? quote.change_percent ?? null : null;
  const changeAbs = usable ? quote.change ?? null : null;
  const closes = bars
    .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null))
    .filter((v): v is number => v !== null)
    .slice(-20);
  const sparkTone = changePct === null ? "accent" : changePct > 0 ? "positive" : changePct < 0 ? "negative" : "accent";

  return (
    <div className="flex h-full min-w-0 flex-col rounded-subcard bg-panelAlt px-3 pb-2 pt-2.5">
      <div className="flex items-baseline gap-1.5">
        <span className="truncate text-micro font-semibold text-ink">{spec.label}</span>
        <span className="shrink-0 text-nano text-muted">{spec.code}</span>
      </div>
      <div className="num mt-1 text-[19px] font-bold leading-tight tracking-tight text-ink">
        {priceText(quote)}
      </div>
      <div className="mt-0.5 flex items-center gap-1.5 text-nano font-semibold">
        {changeAbs !== null ? (
          <span className={clsx("num", changeTone(changeAbs))}>
            {changeAbs > 0 ? "+" : ""}
            {fmtNumber(changeAbs, 2)}
          </span>
        ) : null}
        <span className={clsx("num", changeTone(changePct))}>{changePct === null ? "" : fmtPct(changePct)}</span>
      </div>
      <div className="mt-1.5 h-[42px] w-full">
        {loading ? (
          <div className="glacier-skeleton h-full w-full rounded-[6px]" />
        ) : closes.length >= 2 ? (
          <Sparkline data={closes} width={150} height={42} tone={sparkTone} className="h-full w-full" />
        ) : (
          <div className="flex h-full items-center text-nano text-muted">走势暂不可用</div>
        )}
      </div>
    </div>
  );
}

function BreadthPanel({
  breadth,
  loading,
  error,
  marketLabel,
}: {
  breadth: MarketBreadth | null;
  loading: boolean;
  error: string | null;
  marketLabel: string;
}) {
  if (loading && !breadth) {
    return (
      <div className="space-y-2.5">
        <div className="text-label font-semibold text-ink">市场涨跌分布（{marketLabel}）</div>
        <div className="glacier-skeleton h-[13px] w-full rounded-full" />
        <div className="grid grid-cols-4 gap-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="glacier-skeleton h-[58px] rounded-subcard" />
          ))}
        </div>
      </div>
    );
  }

  if (!breadth) {
    return (
      <div className="space-y-2">
        <div className="text-label font-semibold text-ink">市场涨跌分布（{marketLabel}）</div>
        <div className="rounded-subcard border border-line bg-panelAlt px-3 py-3 text-nano leading-relaxed text-muted">
          涨跌分布暂不可用：{error || "本次未取到该市场成分股报价"}。
          <br />
          未用 0 或演示数字代替，稍后刷新重试。
        </div>
      </div>
    );
  }

  const total = breadth.up + breadth.down + breadth.flat;
  const pct = (n: number) => (total > 0 ? (n / total) * 100 : 0);
  const upW = pct(breadth.up);
  const flatW = pct(breadth.flat);
  const downW = pct(breadth.down);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="text-label font-semibold text-ink">市场涨跌分布（{marketLabel}）</div>
        <span
          className="inline-flex items-center gap-1 text-nano text-muted"
          title={`统计口径：${breadth.universeLabel}共 ${breadth.universeSize} 只，本次取得 ${breadth.quotedCount} 只可用报价；仅统计真实返回的涨跌家数，未凑数。`}
        >
          统计口径：{breadth.universeLabel} {breadth.quotedCount} 只
          <Info className="h-3 w-3" aria-hidden />
        </span>
      </div>

      <div className="flex items-baseline justify-between gap-2">
        <span className="text-micro font-semibold">
          <span className="text-up">上涨</span>
          <span className="num ml-1 text-[15px] font-bold text-up">{breadth.up}</span>
          <span className="num ml-1 text-nano font-medium text-muted">({upW.toFixed(1)}%)</span>
        </span>
        <span className="text-micro font-semibold">
          <span className="text-down">下跌</span>
          <span className="num ml-1 text-[15px] font-bold text-down">{breadth.down}</span>
          <span className="num ml-1 text-nano font-medium text-muted">({downW.toFixed(1)}%)</span>
        </span>
      </div>

      <div className="flex h-[13px] w-full items-stretch overflow-hidden rounded-full bg-panelAlt">
        <span className="h-full bg-up" style={{ width: `${upW}%` }} aria-hidden />
        <span className="h-full bg-lineStrong" style={{ width: `${flatW}%` }} aria-hidden />
        <span className="h-full bg-down" style={{ width: `${downW}%` }} aria-hidden />
      </div>
      <div className="text-center text-nano text-muted">
        持平 <span className="num font-semibold text-inkSoft">{breadth.flat}</span>
        <span className="num ml-1">({flatW.toFixed(1)}%)</span>
      </div>

      <div className="grid grid-cols-4 gap-2">
        {[
          { label: breadth.strongLabel, value: breadth.strong, tone: "text-up" },
          { label: breadth.weakLabel, value: breadth.weak, tone: "text-down" },
          { label: "近一年新高", value: breadth.newHigh, tone: "text-up" },
          { label: "近一年新低", value: breadth.newLow, tone: "text-down" },
        ].map((cell) => (
          <div
            key={cell.label}
            className="rounded-subcard bg-panelAlt px-1 py-1.5 text-center"
            title={`${cell.label}：${cell.value} 只（统计口径 ${breadth.universeLabel} ${breadth.quotedCount} 只）`}
          >
            <div className="text-nano text-muted">{cell.label}</div>
            <div className={clsx("num text-[19px] font-bold leading-tight", cell.tone)}>{cell.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function MarketOverviewCard({
  market,
  marketLabel,
  rows,
  barsBySymbol,
  barsLoading,
  barsError,
  breadth,
  breadthLoading,
  breadthError,
  comparisonSpecs,
  quotesLoading,
  quotesError,
  asOfLabel,
}: {
  market: MarketTab;
  marketLabel: string;
  rows: { spec: IndexSpec; quote: Quote | null; usable: boolean }[];
  barsBySymbol: Record<string, Bar[]>;
  barsLoading: boolean;
  barsError: string | null;
  breadth: MarketBreadth | null;
  breadthLoading: boolean;
  breadthError: string | null;
  comparisonSpecs: readonly IndexSpec[];
  quotesLoading: boolean;
  quotesError: string | null;
  asOfLabel: string | null;
}) {
  const specs = MARKET_INDEX_SPECS[market];
  const bySymbol = new Map(rows.map((r) => [r.spec.symbol, r.quote]));
  const status = marketOverviewBadge(
    rows.flatMap((row) => (row.usable && row.quote ? [row.quote] : [])),
    quotesLoading,
    quotesError,
  );

  return (
    <section
      data-design-region="市场概览"
      aria-label="市场概览"
      className="glass-card flex h-full min-w-0 flex-col p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-tight text-ink">市场概览</h2>
        <span className="flex items-center gap-2 text-nano text-muted">
          <Pill tone={status.tone}>{status.label}</Pill>
          {asOfLabel ? <span className="num">更新 {asOfLabel}</span> : null}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
        {specs.map((spec) => (
          <IndexTile
            key={spec.symbol}
            spec={spec}
            quote={bySymbol.get(spec.symbol) || null}
            bars={barsBySymbol[spec.symbol] || []}
            loading={barsLoading}
          />
        ))}
      </div>

      <div className="mt-3.5 grid grid-cols-1 gap-4 border-t border-line pt-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <BreadthPanel
          breadth={breadth}
          loading={breadthLoading}
          error={breadthError}
          marketLabel={marketLabel}
        />

        <div className="min-w-0">
          <div className="mb-2 flex items-center gap-1.5">
            <h3 className="text-label font-semibold text-ink">主要市场近20日表现</h3>
            <span
              className="text-muted"
              title="每一条曲线都以该市场 20 个交易日前的收盘价为基准归一为累计涨跌幅；无历史收盘价的市场不绘制曲线。"
            >
              <Info className="h-3 w-3" aria-hidden />
            </span>
          </div>
          <MarketComparisonChart
            specs={comparisonSpecs}
            barsBySymbol={barsBySymbol}
            loading={barsLoading}
          />
          {barsError ? <p className="mt-1 text-nano text-caution">{barsError}</p> : null}
        </div>
      </div>
    </section>
  );
}

export function MarketOverviewLink({ href = "/screener" }: { href?: string }) {
  return (
    <Link href={href} className="text-micro font-medium text-accentStrong hover:underline">
      查看跨市场明细 →
    </Link>
  );
}
