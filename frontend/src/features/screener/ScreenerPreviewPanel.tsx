"use client";

import { useMemo, useState } from "react";
import clsx from "clsx";
import { Activity, ChevronDown, FileText, Lock, Sparkles, Star, TriangleAlert } from "lucide-react";
import { fetchBars, fetchQuote, type Bar, type Quote } from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useMarketSessions } from "@/lib/marketPulse";
import type { MarketCode } from "@/lib/marketSession";
import { Button, Pill, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";
import { InfoTip, MotionTabs } from "@/components/motion";
import { ScoreBadge, ScoreText } from "./ScreenerComponents";
import {
  analysisStatusLabelZh,
  financialCoverageDisplay,
  nextEarningsLabelZh,
  peTtmStatusLabelZh,
  riskLevel,
  statusLabelZh,
} from "./screenerHelpers";
import type { ScreenerData } from "./useScreenerData";

type ChartRange = "day" | "week" | "month";

const RANGES: { id: ChartRange; label: string; period: string; interval: string }[] = [
  { id: "day", label: "日K", period: "3mo", interval: "1d" },
  { id: "week", label: "周K", period: "1y", interval: "1wk" },
  { id: "month", label: "月K", period: "5y", interval: "1mo" },
];

const TZ_LABEL: Record<MarketCode, string> = {
  US: "美东",
  HK: "香港",
  CN: "北京时间",
  CRYPTO: "UTC",
};

function sessionCodeOf(item: { market?: string; symbol: string }): MarketCode {
  const market = (item.market || "").toLowerCase();
  if (market.startsWith("hk")) return "HK";
  if (market.startsWith("a_share") || market.startsWith("cn")) return "CN";
  if (market.startsWith("crypto") || /-USDT$/i.test(item.symbol)) return "CRYPTO";
  return "US";
}

function qualityLabel(raw?: string | null): string {
  if (!raw) return "未标注";
  if (raw === "REALTIME") return "实时";
  if (raw === "DELAYED") return "延迟";
  if (raw === "EOD") return "收盘";
  if (raw === "STALE") return "缓存";
  if (raw === "UNAVAILABLE") return "不可用";
  return "未标注";
}

const TZ_NAME: Record<MarketCode, string> = {
  US: "America/New_York",
  HK: "Asia/Hong_Kong",
  CN: "Asia/Shanghai",
  CRYPTO: "UTC",
};

/** 行情时间按交易所时区显示，避免把 UTC/本地时间混在一起看错时点。 */
function formatInTz(raw: string | null | undefined, code: MarketCode): string {
  if (!raw) return "";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: TZ_NAME[code],
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .format(d)
      .replace("\u200b", "");
  } catch {
    return "";
  }
}

function shortDate(raw?: string | null): string {
  if (!raw) return "";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return String(raw).slice(0, 10);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** 真实 K 线折线 + 面积图；没有数据时给出不可用说明，不画假曲线。 */
function TrendChart({ bars, rangeLabel }: { bars: Bar[]; rangeLabel: string }) {
  const closes = useMemo(
    () =>
      bars
        .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null))
        .filter((v): v is number => v !== null),
    [bars],
  );

  if (closes.length < 2) {
    return (
      <div className="flex h-[150px] items-center justify-center rounded-subcard border border-dashed border-line bg-panelAlt/50 text-nano text-muted">
        {rangeLabel}K 线暂不可用（后端未返回足够数据）
      </div>
    );
  }

  const W = 320;
  const H = 120;
  const PAD = 6;
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || 1;
  const stepX = (W - PAD * 2) / (closes.length - 1);
  const points = closes.map((v, i) => {
    const x = PAD + i * stepX;
    const y = H - PAD - ((v - min) / span) * (H - PAD * 2);
    return { x, y };
  });
  const line = points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");
  const area = `${line} L${points[points.length - 1].x.toFixed(2)},${H - PAD} L${points[0].x.toFixed(2)},${H - PAD} Z`;
  const first = bars[0]?.date;
  const last = bars[bars.length - 1]?.date;
  const mid = bars[Math.floor(bars.length / 2)]?.date;

  return (
    <div className="min-w-0">
      <div className="relative pl-9">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-y-0 left-0 flex w-8 flex-col justify-between py-0.5 text-right text-nano text-muted"
        >
          <span className="num">{fmtNumber(max, 2)}</span>
          <span className="num">{fmtNumber((max + min) / 2, 2)}</span>
          <span className="num">{fmtNumber(min, 2)}</span>
        </div>
        <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full text-accent"
        role="img"
        aria-label={`${rangeLabel}K 线走势，最高 ${fmtNumber(max, 2)}，最低 ${fmtNumber(min, 2)}`}
      >
          {[0.25, 0.5, 0.75].map((ratio) => (
            <line
              key={ratio}
              x1={PAD}
              x2={W - PAD}
              y1={PAD + (H - PAD * 2) * ratio}
              y2={PAD + (H - PAD * 2) * ratio}
              stroke="currentColor"
              strokeOpacity="0.12"
              strokeDasharray="3 3"
            />
          ))}
          <path d={area} fill="currentColor" fillOpacity="0.10" stroke="none" />
          <path d={line} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
        </svg>
      </div>
      <div className="mt-0.5 flex items-center justify-between pl-9 text-nano text-muted">
        <span className="num">{shortDate(first)}</span>
        <span className="num">{shortDate(mid)}</span>
        <span className="num">{shortDate(last)}</span>
      </div>
    </div>
  );
}

function ScoreBar({
  label,
  value,
  tone,
  unavailable,
  hint,
}: {
  label: string;
  value: number | null | undefined;
  tone: "positive" | "accent" | "negative";
  unavailable?: boolean;
  hint?: string;
}) {
  const usable = !unavailable && typeof value === "number" && Number.isFinite(value);
  const width = usable ? Math.max(2, Math.min(100, value as number)) : 0;
  return (
    <div className="flex items-center gap-2" title={hint}>
      <span className="w-[104px] shrink-0 truncate text-micro text-inkSoft">{label}</span>
      <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-pill bg-line/60">
        <div
          className={clsx(
            "h-full rounded-pill transition-[width] duration-gentle",
            tone === "positive" && "bg-positive",
            tone === "accent" && "bg-accent",
            tone === "negative" && "bg-negative",
          )}
          style={{ width: `${width}%` }}
        />
      </div>
      <span className="w-11 shrink-0 text-right">
        <ScoreText value={value} unavailable={unavailable} />
      </span>
    </div>
  );
}

/**
 * 右栏「标的预览」：点击结果行后同步展示真实价格、K 线、三维评分与数据说明，
 * 并提供加入自选、查看 K 线、深度研报三个真实入口（标的身份沿 URL 传递）。
 */
export function ScreenerPreviewPanel({ data, className }: { data: ScreenerData; className?: string }) {
  const { selectedItem, watchSet, watchBusySym, toggleWatch, canAccessPrivate } = data;
  const [range, setRange] = useState<ChartRange>("day");
  const { clocks } = useMarketSessions();

  const symbol = selectedItem?.symbol || "";
  const quoteRes = useResource<Quote>({
    queryKey: ["screener", "quote", symbol],
    queryFn: ({ signal }) => fetchQuote(symbol, false, { signal }),
    freshness: "realtime",
    enabled: Boolean(symbol),
  });
  const rangeSpec = RANGES.find((r) => r.id === range) || RANGES[0];
  const barsRes = useResource<Bar[]>({
    queryKey: ["screener", "preview-bars", symbol, range],
    queryFn: ({ signal }) => fetchBars(symbol, rangeSpec.period, rangeSpec.interval, { signal }),
    freshness: "slow",
    enabled: Boolean(symbol),
  });
  const bars = Array.isArray(barsRes.data) ? barsRes.data : [];

  if (!selectedItem) {
    return (
      <section
        data-design-region="标的预览"
        aria-label="标的预览"
        className={clsx("glass-card flex min-w-0 flex-col", className)}
      >
        <div className="flex items-center justify-between gap-2 px-4 py-3">
          <h2 className="text-lead font-semibold tracking-tight text-ink">标的预览</h2>
        </div>
        <div className="flex flex-1 items-center justify-center border-t border-line px-4 py-10 text-center text-micro leading-relaxed text-muted">
          点击中间结果表的任意标的，
          <br />
          这里会同步显示价格、K 线与三维评分。
        </div>
      </section>
    );
  }

  const item = selectedItem;
  const key = item.symbol.toUpperCase();
  const inWatch = watchSet.has(key);
  const quote = quoteRes.data && !quoteRes.error ? quoteRes.data : null;
  const price = quote?.price ?? (item.price > 0 ? item.price : null);
  const changePercent = quote?.change_percent ?? item.change_percent;
  const change = quote?.change ?? null;
  const unavailable = item.score_status === "UNAVAILABLE";
  const analysisComplete = item.analysis_status === "COMPLETE";
  const financialCoverage = financialCoverageDisplay(item);
  const code = sessionCodeOf(item);
  const clock = clocks.find((c) => c.code === code);
  const risk = riskLevel(unavailable ? null : item.risk_score);
  const riskWarning =
    !unavailable && typeof item.risk_score === "number" && item.risk_score >= 55
      ? risk
      : item.inputs_complete === false
        ? { label: "含缺省项", tone: "caution" as const }
        : null;

  return (
    <section
      data-design-region="标的预览"
      aria-label="标的预览"
      className={clsx("glass-card flex min-w-0 flex-col", className)}
    >
      <div className="flex items-start justify-between gap-2 px-4 pt-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <h2 className="num text-h3 font-bold tracking-tight text-ink">{item.symbol}</h2>
            <span className="max-w-[9rem] truncate text-micro text-muted">{item.name || "名称不可用"}</span>
            <Pill tone={item.price_quality === "REALTIME" ? "positive" : "neutral"}>
              {qualityLabel(item.price_quality)}
            </Pill>
            <Pill tone={analysisComplete ? "positive" : "caution"}>
              {analysisStatusLabelZh(item)}
            </Pill>
          </div>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="num text-h2 font-bold tracking-tight text-ink">
              {price === null ? "不可用" : fmtMoney(price, 2, quote?.currency || item.currency)}
            </span>
            {change !== null ? (
              <span
                className={clsx(
                  "num text-label font-semibold",
                  change > 0 ? "text-up" : change < 0 ? "text-down" : "text-muted",
                )}
              >
                {change > 0 ? "+" : ""}
                {fmtNumber(change, 2)}
              </span>
            ) : null}
            {typeof changePercent === "number" ? (
              <span
                className={clsx(
                  "num text-label font-semibold",
                  changePercent > 0 ? "text-up" : changePercent < 0 ? "text-down" : "text-muted",
                )}
              >
                {fmtPct(changePercent)}
              </span>
            ) : (
              <span className="text-micro text-muted">涨跌幅不可用</span>
            )}
          </div>
          <div className="mt-0.5 truncate text-nano text-muted">
            {clock ? `${clock.phaseLabel} · ${clock.localTime}（${TZ_LABEL[code]}）` : "交易时段未知"}
            {" · 行情时间 "}
            {formatInTz(item.price_as_of, code) || "不可用"}
          </div>
        </div>
        <button
          type="button"
          disabled={watchBusySym === key}
          onClick={() => void toggleWatch(item.symbol)}
          aria-pressed={canAccessPrivate ? inWatch : undefined}
          aria-label={
            !canAccessPrivate
              ? `登录后可将 ${item.symbol} 加入自选`
              : inWatch
                ? `从自选移除 ${item.symbol}`
                : `将 ${item.symbol} 加入自选`
          }
          title={!canAccessPrivate ? "登录后可加入自选" : inWatch ? "已加入自选（点击移除）" : "加入自选"}
          className={clsx(
            "pressable flex h-8 w-8 shrink-0 items-center justify-center rounded-control border disabled:opacity-45",
            inWatch
              ? "border-caution/40 bg-cautionSoft text-caution"
              : "border-line bg-panelSolid text-mutedSoft hover:border-accent/45 hover:text-caution",
          )}
        >
          {!canAccessPrivate ? (
            <Lock className="h-4 w-4" aria-hidden />
          ) : (
            <Star className={clsx("h-4 w-4", inWatch && "fill-current")} aria-hidden />
          )}
        </button>
      </div>

      <div className="mt-2 border-t border-line px-4 pt-1.5">
        <MotionTabs<ChartRange>
          variant="underline"
          size="sm"
          ariaLabel="K 线周期"
          items={RANGES.map((r) => ({ id: r.id, label: r.label }))}
          value={range}
          onChange={setRange}
        />
        <div className="pb-2">
          <TrendChart bars={bars} rangeLabel={rangeSpec.label} />
        </div>
      </div>

      <div className="border-t border-line px-4 py-2.5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="flex items-center gap-1 text-label font-semibold text-ink">
            三维评分
            <InfoTip text="投资价值来自财报多因子、交易时机来自技术与量价、风险来自波动/回撤/估值/事件；缺失输入按中性 50 分降级并在下方说明。" />
          </h3>
          <div className="flex items-center gap-1.5">
            <span className="text-micro text-muted">综合评分</span>
            <ScoreBadge value={item.composite_score} unavailable={unavailable} />
          </div>
        </div>
        <div className="mt-2 space-y-2">
          <ScoreBar
            label="投资价值"
            value={item.investment_score}
            tone="positive"
            unavailable={unavailable}
          />
          <ScoreBar
            label="交易时机"
            value={item.timing_score}
            tone="accent"
            unavailable={unavailable}
          />
          <ScoreBar
            label="风险"
            value={item.risk_score}
            tone="negative"
            unavailable={unavailable}
            hint="风险评分越高，代表波动、回撤与事件风险越大"
          />
        </div>
      </div>

      <details className="group border-t border-line px-4 py-2">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-label font-semibold text-ink marker:content-none [&::-webkit-details-marker]:hidden">
          <span className="flex min-w-0 items-center gap-1">
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
            <span>分析完整度</span>
            <span className={clsx("truncate text-nano font-normal", analysisComplete ? "text-positive" : "text-caution")}>
              {analysisStatusLabelZh(item)} · 财务覆盖 {financialCoverage.summary}
            </span>
          </span>
          <ChevronDown
            className="h-3.5 w-3.5 shrink-0 text-muted transition-transform duration-fast group-open:rotate-180"
            aria-hidden
          />
        </summary>
        <div className="mt-2 border-t border-line/70 pt-2">
          <dl className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-2 gap-y-0.5 text-micro leading-relaxed">
            <dt className="text-muted">总体结论</dt>
            <dd className={analysisComplete ? "text-positive" : "text-caution"}>
              {analysisStatusLabelZh(item)} · {item.analysis_status_reason_zh || "后端未返回具体原因"}
            </dd>
            <dt className="text-muted">财务覆盖</dt>
            <dd className="text-inkSoft">
              {financialCoverage.summary} · {financialCoverage.detail}
            </dd>
            <dt className="text-muted">财务缺失</dt>
            <dd className="text-inkSoft">
              {item.investment_unavailable_input_labels_zh?.length
                ? item.investment_unavailable_input_labels_zh.join("、")
                : "无"}
            </dd>
            <dt className="text-muted">财务不适用</dt>
            <dd className="text-inkSoft">
              {item.not_applicable_input_labels_zh?.length
                ? item.not_applicable_input_labels_zh.join("、")
                : "无"}
            </dd>
            <dt className="text-muted">风险缺失</dt>
            <dd className="text-inkSoft">
              {item.risk_unavailable_input_labels_zh?.length
                ? item.risk_unavailable_input_labels_zh.join("、")
                : "无"}
            </dd>
            {item.risk_not_applicable_input_labels_zh?.length ? (
              <>
                <dt className="text-muted">风险不适用</dt>
                <dd className="text-inkSoft">
                  {item.risk_not_applicable_input_labels_zh.join("、")}
                </dd>
              </>
            ) : null}
            <dt className="text-muted">PE 状态</dt>
            <dd className="text-inkSoft">{peTtmStatusLabelZh(item)}</dd>
            <dt className="text-muted">未来财报</dt>
            <dd className="text-inkSoft">{nextEarningsLabelZh(item)}</dd>
          </dl>
          <p className="mt-1 text-nano leading-relaxed text-muted">
            财务覆盖率只按适用输入计算；资产类型不适用或亏损造成的非适用项不计入缺失，也不会被算作 100% 完整。
          </p>
        </div>
      </details>

      <div className="border-t border-line px-4 py-2">
        <h3 className="flex items-center gap-1 text-label font-semibold text-ink">
          <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
          关键观察
        </h3>
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-micro leading-relaxed text-inkSoft">
          <li>{item.primary_driver_zh || "后端未返回评分归因说明"}</li>
          <li>
            行情 {qualityLabel(item.price_quality)} · 财报 {statusLabelZh(item.fundamentals_status)} · 风险输入{" "}
            {statusLabelZh(item.risk_inputs_status)}
          </li>
        </ul>
      </div>

      {riskWarning ? (
        <div
          className={clsx(
            "mx-4 mb-2 rounded-subcard border px-3 py-2 text-micro leading-relaxed",
            riskWarning.tone === "negative"
              ? "border-negative/25 bg-negativeSoft/80 text-inkSoft"
              : "border-caution/25 bg-cautionSoft/80 text-inkSoft",
          )}
        >
          <div
            className={clsx(
              "flex items-center gap-1 font-semibold",
              riskWarning.tone === "negative" ? "text-negative" : "text-caution",
            )}
          >
            <TriangleAlert className="h-3.5 w-3.5" aria-hidden />
            风险提示
          </div>
          <p className="mt-0.5">
            {unavailable
              ? "该标的缺少足够输入，风险评分不可用。"
              : item.inputs_complete === false && risk.tone === "positive"
                ? "部分财务或波动率输入缺失，评分按中性 50 分降级，结论稳健性偏弱。"
                  : `风险评分 ${fmtNumber(item.risk_score, 1)}（${risk.label}）：综合分已按风险折算扣减，短线波动可能放大，注意仓位与止损纪律。`}
          </p>
        </div>
      ) : null}

      <div className="mt-auto grid grid-cols-2 gap-2 border-t border-line px-4 py-3">
        <Button
          variant="primary"
          size="sm"
          href={`/trend?symbol=${encodeURIComponent(item.symbol)}`}
          icon={<Activity className="h-3.5 w-3.5" />}
          title="打开 K 线趋势页并带上当前标的"
        >
          查看K线
        </Button>
        <Button
          variant="secondary"
          size="sm"
          href={`/predictions?view=report&symbol=${encodeURIComponent(item.symbol)}`}
          icon={<FileText className="h-3.5 w-3.5" />}
          title="打开投研分析 AI 研报页并带上当前标的"
        >
          深度研报
        </Button>
      </div>
    </section>
  );
}
