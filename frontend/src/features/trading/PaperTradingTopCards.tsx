"use client";

/**
 * 06 模拟交易 — 上部四张卡：组合净值 / 组合净值曲线 / 市场配置 / 风险指标。
 * 全部数值来自影子策略虚拟账本的真实汇总（见 paperTradingHelpers）；缺失一律「不可用」。
 */

import { useMemo, useState } from "react";
import clsx from "clsx";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Info, RefreshCw } from "lucide-react";
import { EmptyBlock, Pill } from "@/components/ui";
import { usePreferences } from "@/lib/preferences";
import {
  money,
  pct,
  signedMoney,
  type FleetAggregate,
  type RiskMetric,
} from "./paperTradingHelpers";

/* ------------------------------ 组合净值 ------------------------------ */

export function PortfolioNavCard({
  aggregate,
  loading,
  scopeLabel,
  onRetry,
}: {
  aggregate: FleetAggregate | null;
  loading: boolean;
  scopeLabel: string;
  onRetry: () => void;
}) {
  const currency = aggregate?.displayCurrency ?? "CNY";
  const nav = aggregate?.equityDisplay ?? null;
  const plain = (value: number | null | undefined): string =>
    value === null || value === undefined || !Number.isFinite(value)
      ? "不可用"
      : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  // 千万级金额在窄卡内会被截断：大于 1 万时用「万」为单位，精确值放 title。
  const compact = (value: number | null | undefined): string => {
    if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
    if (Math.abs(value) >= 1e4) return `${(value / 1e4).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}万`;
    return plain(value);
  };
  const cells: { label: string; value: string; exact: string }[] = [
    { label: "初始资金", value: compact(aggregate?.initialDisplay), exact: plain(aggregate?.initialDisplay) },
    { label: "可用资金", value: compact(aggregate?.cashDisplay), exact: plain(aggregate?.cashDisplay) },
    { label: "持仓市值", value: compact(aggregate?.holdingsDisplay), exact: plain(aggregate?.holdingsDisplay) },
    {
      label: "仓位比例",
      value: pct(aggregate?.positionRatioPct ?? null, 2, false),
      exact: pct(aggregate?.positionRatioPct ?? null, 2, false),
    },
    {
      label: "现金比例",
      value: pct(aggregate?.cashRatioPct ?? null, 2, false),
      exact: pct(aggregate?.cashRatioPct ?? null, 2, false),
    },
    { label: "总资产", value: compact(aggregate?.equityDisplay), exact: plain(aggregate?.equityDisplay) },
  ];

  return (
    <section
      data-design-region="组合净值"
      aria-label="组合净值"
      className="glass-card flex min-w-0 flex-col p-3.5"
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <h2 className="min-w-0 truncate text-lead font-semibold tracking-tight text-ink">
          组合净值
          <span className="ml-1 text-micro font-normal text-muted">（模拟，{currency}）</span>
        </h2>
        <Pill tone="accent">{scopeLabel}</Pill>
      </div>

      <div className="num mt-0.5 truncate text-metric font-bold leading-tight tracking-tight text-ink">
        {loading && nav === null ? "…" : money(nav, currency)}
      </div>

      <div className="mt-0.5 grid grid-cols-2 gap-x-1.5 gap-y-0.5">
        <div className="min-w-0">
          <div className="text-nano text-muted">当日盈亏</div>
          <div className="flex flex-wrap items-baseline gap-1">
            <span
              className={clsx(
                "num whitespace-nowrap text-[11px] font-semibold",
                aggregate?.dayPnlDisplay === null || aggregate?.dayPnlDisplay === undefined
                  ? "text-muted"
                  : aggregate.dayPnlDisplay > 0
                    ? "text-up"
                    : aggregate.dayPnlDisplay < 0
                      ? "text-down"
                      : "text-inkSoft",
              )}
            >
              {signedMoney(aggregate?.dayPnlDisplay ?? null, currency)}
            </span>
            <span className="num whitespace-nowrap text-[10px] text-muted">{pct(aggregate?.dayPnlPct ?? null)}</span>
          </div>
        </div>
        <div className="min-w-0">
          <div className="text-nano text-muted">累计盈亏</div>
          <div className="flex flex-wrap items-baseline gap-1">
            <span
              className={clsx(
                "num whitespace-nowrap text-[11px] font-semibold",
                aggregate?.cumulativePnlDisplay === null || aggregate?.cumulativePnlDisplay === undefined
                  ? "text-muted"
                  : aggregate.cumulativePnlDisplay > 0
                    ? "text-up"
                    : aggregate.cumulativePnlDisplay < 0
                      ? "text-down"
                      : "text-inkSoft",
              )}
            >
              {signedMoney(aggregate?.cumulativePnlDisplay ?? null, currency)}
            </span>
            <span className="num whitespace-nowrap text-[10px] text-muted">{pct(aggregate?.cumulativePnlPct ?? null)}</span>
          </div>
        </div>
      </div>

      <div className="mt-1 grid grid-cols-3 gap-x-2 gap-y-0 rounded-subcard bg-panelAlt/80 px-2.5 py-1">
        {cells.map((cell) => (
          <div key={cell.label} className="min-w-0">
            <div className="truncate text-[11px] leading-[14px] text-muted">{cell.label}</div>
            <div className="num truncate text-[11px] font-semibold leading-[14px] text-ink" title={`${cell.exact} ${currency}`}>
              {cell.value}
            </div>
          </div>
        ))}
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] leading-[16px] text-muted">
        <span>
          单位 {currency}
          {currency === "CNY" ? ` · 1USD=${(aggregate?.cnyRate ?? 0).toFixed(4)}CNY 折算` : "（原币）"}
        </span>
        {aggregate ? <span>· {aggregate.totalCount} 套虚拟账本</span> : null}
        {aggregate?.failedLedgerIds && aggregate.failedLedgerIds.length > 0 ? (
          <button
            type="button"
            onClick={onRetry}
            className="pressable inline-flex items-center gap-1 font-medium text-caution hover:underline"
          >
            <RefreshCw className="h-3 w-3" aria-hidden />
            {aggregate.failedLedgerIds.length} 套读取失败，重试
          </button>
        ) : null}
      </div>
    </section>
  );
}

/* ---------------------------- 组合净值曲线 ---------------------------- */

type CurveWindow = "1m" | "3m" | "6m" | "1y" | "all";

const CURVE_WINDOWS: { id: CurveWindow; label: string; months: number | null }[] = [
  { id: "1m", label: "近1月", months: 1 },
  { id: "3m", label: "近3月", months: 3 },
  { id: "6m", label: "近6月", months: 6 },
  { id: "1y", label: "近1年", months: 12 },
  { id: "all", label: "运行以来", months: null },
];

function monthCutoff(lastDate: string, months: number): string {
  const d = new Date(`${lastDate.slice(0, 10)}T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() - months);
  return d.toISOString().slice(0, 10);
}

export function EquityCurveCard({
  aggregate,
  loading,
  gapReason,
  onRetry,
}: {
  aggregate: FleetAggregate | null;
  loading: boolean;
  gapReason: string | null;
  onRetry: () => void;
}) {
  const { isDark } = usePreferences();
  const [range, setRange] = useState<CurveWindow>("all");
  const tickColor = isDark ? "#92AECC" : "#64748B";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.16)";
  const lineColor = "#315CF5";
  const currency = aggregate?.displayCurrency ?? "CNY";
  const base = aggregate?.initialDisplay ?? null;

  const series = useMemo(() => {
    const curve = aggregate?.curve ?? [];
    if (curve.length === 0 || base === null || base <= 0) return [];
    const lastDate = curve[curve.length - 1].date;
    const windowMeta = CURVE_WINDOWS.find((item) => item.id === range);
    const cutoff = windowMeta?.months ? monthCutoff(lastDate, windowMeta.months) : null;
    return curve
      .filter((point) => !cutoff || point.date >= cutoff)
      .map((point) => ({
        date: point.date,
        nav: point.equityDisplay / base,
        equityDisplay: point.equityDisplay,
      }));
  }, [aggregate, base, range]);

  const windowReturn = useMemo(() => {
    if (series.length < 2) return null;
    const first = series[0].nav;
    const last = series[series.length - 1].nav;
    return first > 0 ? (last / first - 1) * 100 : null;
  }, [series]);

  const domain = useMemo<[number, number]>(() => {
    if (series.length === 0) return [0.98, 1.02];
    const values = series.map((p) => p.nav);
    const lo = Math.min(...values, 1);
    const hi = Math.max(...values, 1);
    const pad = Math.max(0.0008, (hi - lo) * 0.22);
    return [Math.floor((lo - pad) * 1000) / 1000, Math.ceil((hi + pad) * 1000) / 1000];
  }, [series]);

  const yTicks = useMemo(() => {
    const [lo, hi] = domain;
    const step = (hi - lo) / 4;
    return [0, 1, 2, 3, 4].map((i) => Math.round((lo + step * i) * 1000) / 1000);
  }, [domain]);

  const historyDays = aggregate?.curve.length ?? 0;
  const availableFrom = aggregate?.curve[0]?.date ?? null;
  const requestedWindow = CURVE_WINDOWS.find((item) => item.id === range);
  const truncatedByHistory =
    requestedWindow?.months !== null &&
    requestedWindow?.months !== undefined &&
    availableFrom !== null &&
    series.length > 0 &&
    series[0].date === availableFrom &&
    historyDays < (requestedWindow.months ?? 0) * 21;

  return (
    <section aria-label="组合净值曲线" className="glass-card flex min-w-0 flex-col p-3.5">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <h2 className="flex min-w-0 items-center gap-1.5 text-lead font-semibold tracking-tight text-ink">
          组合净值曲线
          <Pill tone="neutral">合并虚拟账本</Pill>
        </h2>
        <div
          className="flex shrink-0 items-center gap-0.5 rounded-pill border border-line bg-panelAlt/70 p-0.5"
          role="group"
          aria-label="净值曲线区间"
        >
          {CURVE_WINDOWS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={range === item.id}
              onClick={() => setRange(item.id)}
              className={clsx(
                "pressable rounded-pill px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                range === item.id
                  ? "bg-accent text-onAccent shadow-subcard"
                  : "text-muted hover:text-ink",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {series.length >= 2 ? (
        <div className="relative mt-1 min-w-0 flex-1">
          <div className="absolute right-0 top-0 z-10">
            <span
              className={clsx(
                "num rounded-pill px-1.5 py-0.5 text-[11px] font-semibold",
                windowReturn === null
                  ? "bg-panelAlt text-muted"
                  : windowReturn > 0
                    ? "bg-upSoft text-upInk"
                    : windowReturn < 0
                      ? "bg-downSoft text-downInk"
                      : "bg-panelAlt text-inkSoft",
              )}
            >
              区间收益：{pct(windowReturn)}
            </span>
          </div>
          <div className="h-[118px] w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 18, right: 4, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="qpPaperCurveFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={lineColor} stopOpacity={0.22} />
                    <stop offset="100%" stopColor={lineColor} stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: tickColor }}
                  tickFormatter={(value: string) => value.slice(5)}
                  tickLine={false}
                  axisLine={{ stroke: gridColor }}
                  minTickGap={38}
                />
                <YAxis
                  domain={domain}
                  ticks={yTicks}
                  interval={0}
                  tick={{ fontSize: 10, fill: tickColor }}
                  tickFormatter={(value: number) => value.toFixed(3)}
                  tickLine={false}
                  axisLine={false}
                  width={38}
                />
                <Tooltip
                  formatter={(value: unknown) => [
                    typeof value === "number" ? value.toFixed(4) : "不可用",
                    "净值（初始 = 1.000）",
                  ]}
                  labelFormatter={(label) => `日期 ${label}`}
                  contentStyle={{
                    backgroundColor: isDark ? "#0D1A2B" : "#FFFFFF",
                    borderColor: gridColor,
                    borderRadius: "10px",
                    fontSize: 12,
                  }}
                />
                <ReferenceLine y={1} stroke={tickColor} strokeDasharray="3 3" strokeOpacity={0.55} />
                <Area
                  type="monotone"
                  dataKey="nav"
                  stroke={lineColor}
                  strokeWidth={1.8}
                  fill="url(#qpPaperCurveFill)"
                  dot={false}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      ) : (
        <div className="mt-1 flex-1">
          <EmptyBlock
            title={loading ? "正在读取影子策略逐日净值…" : "净值曲线不可用"}
            description={
              loading
                ? "逐套账本净值加载完成后自动绘制，不预置替代曲线。"
                : gapReason || "后端未返回可用的逐日净值序列，不绘制替代曲线。"
            }
            action={
              loading ? undefined : (
                <button
                  type="button"
                  onClick={onRetry}
                  className="pressable inline-flex items-center gap-1 rounded-control border border-line px-2.5 py-1 text-nano font-medium text-inkSoft hover:border-accent/45 hover:text-accentStrong"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden /> 重新读取
                </button>
              )
            }
          />
        </div>
      )}

      <div className="mt-1 flex min-w-0 items-center gap-1 text-[12px] leading-[16px] text-muted">
        <Info className="h-3 w-3 shrink-0" aria-hidden />
        <span className="min-w-0 truncate" title={truncatedByHistory ? "所选区间长于可用历史，按实际区间展示" : undefined}>
          {availableFrom ? `可用历史 ${availableFrom.slice(5)} 起 · ${historyDays} 个交易日` : "逐日净值由各影子账本接口提供"}
          {series.length > 0
            ? ` · 初始 1.000 · 当前 ${series[series.length - 1].nav.toFixed(4)}${currency === "CNY" ? "（折算）" : ""}`
            : ""}
        </span>
      </div>
    </section>
  );
}

/* ------------------------------ 市场配置 ------------------------------ */

export function AllocationCard({ aggregate, loading }: { aggregate: FleetAggregate | null; loading: boolean }) {
  const { isDark } = usePreferences();
  const currency = aggregate?.displayCurrency ?? "CNY";
  const slices = aggregate?.allocation ?? [];
  const holdingsValue = aggregate?.holdingsDisplay ?? null;
  const tooltipBg = isDark ? "#0D1A2B" : "#FFFFFF";

  return (
    <section
      data-design-region="市场配置"
      aria-label="市场配置"
      className="glass-card flex min-w-0 flex-col p-3.5"
    >
      <div className="flex min-w-0 items-center justify-between gap-1.5">
        <h2 className="min-w-0 truncate text-lead font-semibold tracking-tight text-ink">市场配置</h2>
        <span className="shrink-0 text-nano text-muted">按持仓市值</span>
      </div>

      {slices.length > 0 ? (
        <div className="mt-1 flex min-w-0 flex-1 items-center gap-1">
          <div className="relative h-[100px] w-[100px] shrink-0">
            {/* 环形图只是图例的可视化复述：数据由图右侧列表与「持仓市值」数字承载，
                因此整块图（含 recharts 的无名 role=img 扇区）对辅助技术隐藏，不重复播报。 */}
            <div aria-hidden="true" className="h-full w-full">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={slices}
                  dataKey="valueDisplay"
                  nameKey="label"
                  innerRadius={31}
                  outerRadius={49}
                  paddingAngle={0.6}
                  stroke="none"
                  isAnimationActive={false}
                  // 图表整块对辅助技术隐藏（数据由图例列表承载），因此不再保留键盘 tab 停留点
                  rootTabIndex={-1}
                >
                  {slices.map((slice) => (
                    <Cell key={slice.key} fill={slice.color} />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(value: unknown, name: unknown) => [
                    `${money(typeof value === "number" ? value : null, currency)} · ${
                      slices.find((s) => s.label === name)?.pct.toFixed(1) ?? "—"
                    }%`,
                    String(name),
                  ]}
                  contentStyle={{
                    backgroundColor: tooltipBg,
                    borderColor: isDark ? "rgba(112,160,214,0.28)" : "rgba(98,132,169,0.2)",
                    borderRadius: "10px",
                    fontSize: 12,
                  }}
                />
              </PieChart>
            </ResponsiveContainer>
            </div>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
              <span className="text-nano text-muted">持仓市值</span>
              <span className="num text-micro font-semibold text-ink" title={money(holdingsValue, currency)}>
                {holdingsValue !== null && Math.abs(holdingsValue) >= 1e8
                  ? `${(holdingsValue / 1e8).toFixed(2)}亿`
                  : holdingsValue !== null
                    ? `${(holdingsValue / 1e4).toFixed(1)}万`
                    : "不可用"}
              </span>
            </div>
          </div>
          <ul className="min-w-0 flex-1 space-y-[5px]">
            {slices.map((slice) => (
              <li key={slice.key} className="flex items-center justify-between gap-1.5 text-nano">
                <span className="flex min-w-0 items-center gap-1.5">
                  <span
                    className="inline-block h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: slice.color }}
                    aria-hidden
                  />
                  <span className="truncate text-inkSoft">{slice.label}</span>
                </span>
                <span className="num shrink-0 font-medium text-ink">{slice.pct.toFixed(1)}%</span>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="mt-2 flex-1">
          <EmptyBlock
            title={loading ? "正在汇总持仓市值…" : "市场配置不可用"}
            description={
              loading
                ? "逐套账本持仓加载完成后自动计算；不使用演示比例。"
                : "当前账本没有可用的持仓市值，不显示虚构的市场占比。"
            }
          />
        </div>
      )}

      <div className="mt-1 truncate text-[12px] leading-[16px] text-muted" title="口径：持仓市值 ÷ 总资产；现金单列；市场按后端仓位所在市场归类">
        口径：持仓市值 ÷ 总资产；现金单列
      </div>
    </section>
  );
}

/* ------------------------------ 风险指标 ------------------------------ */

const RISK_TONE: Record<RiskMetric["tone"], string> = {
  up: "text-up",
  down: "text-down",
  caution: "text-caution",
  neutral: "text-ink",
};

export function RiskMetricsCard({ aggregate, loading }: { aggregate: FleetAggregate | null; loading: boolean }) {
  const metrics = aggregate?.riskMetrics ?? [];
  const sampleDays = aggregate?.riskContract.returnSamples ?? 0;

  return (
    <section
      data-design-region="风险指标"
      aria-label="风险指标"
      className="glass-card flex min-w-0 flex-col p-3.5"
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1">
        <h2 className="min-w-0 truncate text-lead font-semibold tracking-tight text-ink">风险指标</h2>
        <Pill tone="neutral">模拟组合</Pill>
      </div>

      {metrics.length > 0 ? (
        <ul className="mt-1 min-w-0 flex-1 divide-y divide-line/70">
          {metrics.map((metric) => (
            <li
              key={metric.key}
              className="flex items-center justify-between gap-2 py-[3px]"
              title={metric.hint}
            >
              <span className="min-w-0 truncate text-[11.5px] leading-[15px] text-inkSoft">{metric.label}</span>
              <span className={clsx("num shrink-0 text-[11.5px] font-semibold leading-[15px]", RISK_TONE[metric.tone])}>
                {metric.value}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <div className="mt-2 flex-1">
          <EmptyBlock title={loading ? "正在计算组合风险…" : "风险指标不可用"} description="缺少净值序列，无法计算回撤与波动。" />
        </div>
      )}

      <div
        className="mt-1 truncate text-[12px] leading-[16px] text-muted"
        title="模拟账本口径：日简单收益按 252 年化；VaR 至少需 60 个样本；回撤按各账本初始资金起算；虚拟手续费与成交滑点已进入账本，但未单独归因费用和汇率损益。"
      >
        样本 {sampleDays > 0 ? `${sampleDays} 个日收益` : "历史不足"} · 回撤按初始资金起算
      </div>
    </section>
  );
}
