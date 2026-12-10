"use client";

/**
 * 07 个股详情 · 「K线行情」
 *
 * 结构对齐原图：标题 + 数据质量 → 今日开高低收/成交量/成交额/换手率一行 →
 * 周期页签（5日 / 日K / 周K / 月K）+ 区间 → K 线图。
 *
 * 口径（布局合同 §2「共享标的身份和来源」）：
 * - 行情数字只取 `/api/market/quote/{symbol}`，与顶栏、01/02/03 页同一个网关结果；
 * - K 线只取 `/api/market/bars/{symbol}`，与 02 K线趋势同一个接口；
 * - 后端没有的字段（成交额、换手率）显示「不可用」并说明原因，不用现价 × 成交量估算冒充。
 */

import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import clsx from "clsx";
import { ArrowRight, BellRing, Info } from "lucide-react";
import { Pill, SegmentedTabs } from "@/components/ui";
import {
  fetchEngineSignalMarkers,
  fetchEngineSignalsCatalog,
  fetchPo3Levels,
  type EngineSignalConfigItem,
  type EngineSignalMarkerItem,
  type EngineSignalTriggerItem,
  type Quote,
  type Po3LevelsResponse,
} from "@/lib/api";
import { selectChartLevels } from "@/lib/po3Levels";
import { usePreferences } from "@/lib/preferences";
import {
  fetchStrategyAlertTriggerRange,
  mapStrategyAlertTriggersToBars,
  strategyAlertCoverageNotice,
  type StrategyAlertFetchResult,
} from "./strategyAlertMarkers";
import type { StockDetail } from "./useStockDetail";
import { useStockBars } from "./useStockDetail";
import {
  fmtPrice,
  fmtTurnoverAmount,
  fmtTurnoverRate,
  fmtVolume,
  qualityLabel,
  qualityTone,
  type StockMarketCode,
} from "./stockHelpers";

const Chart = dynamic(() => import("@/components/CandlestickChart").then((m) => m.CandlestickChart), {
  ssr: false,
  loading: () => (
    <div className="flex h-[280px] items-center justify-center text-label text-muted">正在加载交互 K 线…</div>
  ),
});

export type ChartTab = "1h" | "4h" | "day" | "week" | "month";

export function parseChartTabParam(raw?: string | null): ChartTab | null {
  const s = (raw || "").trim().toLowerCase();
  if (s === "1h" || s === "60m") return "1h";
  if (s === "4h" || s === "240m") return "4h";
  if (s === "1d" || s === "day") return "day";
  if (s === "1wk" || s === "1w" || s === "week") return "week";
  if (s === "1mo" || s === "month") return "month";
  return null;
}

const CHART_TABS: { id: ChartTab; label: string; interval: string; fixedPeriod?: string }[] = [
  { id: "1h", label: "1小时", interval: "1h", fixedPeriod: "3mo" },
  { id: "4h", label: "4小时", interval: "4h", fixedPeriod: "3mo" },
  { id: "day", label: "日线", interval: "1d" },
  { id: "week", label: "周线", interval: "1wk" },
  { id: "month", label: "月线", interval: "1mo" },
];

const RANGES = [
  { id: "1mo", label: "近 1 个月" },
  { id: "3mo", label: "近 3 个月" },
  { id: "6mo", label: "近 6 个月" },
  { id: "1y", label: "近 1 年" },
  { id: "2y", label: "近 2 年" },
  { id: "3y", label: "近 3 年" },
  { id: "5y", label: "近 5 年" },
  { id: "10y", label: "近 10 年" },
] as const;

const INTERVAL_LABEL: Record<string, string> = {
  "1h": "1小时",
  "4h": "4小时",
  "1d": "日线",
  "1wk": "周线",
  "1mo": "月线",
};

function QuoteStat({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: "up" | "down" | null;
}) {
  const missing = value === "不可用";
  return (
    <div className="min-w-0" title={hint}>
      <div className="whitespace-nowrap text-nano text-muted">{label}</div>
      <div
        className={clsx(
          "num mt-0.5 truncate text-label font-semibold tabular-nums",
          missing ? "text-muted" : tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-ink",
        )}
      >
        {value}
      </div>
    </div>
  );
}

function quoteStatValue(
  quote: Quote | null,
  field: "open" | "high" | "low" | "previous_close",
  digits = 2,
): string {
  if (!quote) return "不可用";
  const value = quote[field];
  return typeof value === "number" && Number.isFinite(value) ? fmtPrice(value, digits) : "不可用";
}

export function StockChartCard({
  detail,
  height = 208,
  showRanges = true,
  controlledTab,
  onTabChange,
  initialPeriod,
  enableSignalMarkers = false,
  strategyAlertId = null,
}: {
  detail: StockDetail;
  height?: number;
  showRanges?: boolean;
  controlledTab?: ChartTab;
  onTabChange?: (next: ChartTab) => void;
  initialPeriod?: string | null;
  enableSignalMarkers?: boolean;
  strategyAlertId?: number | null;
}) {
  const { symbol, marketCode, currency, quote } = detail;
  const [innerTab, setInnerTab] = useState<ChartTab>("day");
  const { isDark } = usePreferences();
  const [po3, setPo3] = useState<Po3LevelsResponse | null>(null);
  const [signalCatalog, setSignalCatalog] = useState<EngineSignalConfigItem[]>([]);
  const [selectedSignalId, setSelectedSignalId] = useState("vol_squeeze");
  const [signalMarkers, setSignalMarkers] = useState<EngineSignalMarkerItem[]>([]);
  const [strategyAlertTriggers, setStrategyAlertTriggers] = useState<EngineSignalTriggerItem[]>([]);
  const [strategyAlertRead, setStrategyAlertRead] = useState<StrategyAlertFetchResult | null>(null);
  const [strategyAlertError, setStrategyAlertError] = useState<string | null>(null);
  const [signalMarkersError, setSignalMarkersError] = useState<string | null>(null);
  const tab = controlledTab ?? innerTab;

  /** PO3 结构位只作图表参考线；取不到就什么都不画，不编造价位。 */
  useEffect(() => {
    let alive = true;
    setPo3(null);
    fetchPo3Levels(symbol)
      .then((data) => {
        if (alive) setPo3(data);
      })
      .catch(() => {
        if (alive) setPo3(null);
      });
    return () => {
      alive = false;
    };
  }, [symbol]);

  const srLevels = useMemo(() => {
    if (!po3?.available || !po3.levels?.length) return [];
    return selectChartLevels(po3.levels, po3.reference_close, { isDark });
  }, [po3, isDark]);
  const [range, setRange] = useState<string>(() => {
    const valid = RANGES.some((r) => r.id === initialPeriod);
    return valid && initialPeriod ? initialPeriod : "6mo";
  });

  /** 周/月 K 配太短的区间只剩几根柱子，切页签时把区间抬到能看清趋势的默认值。 */
  const changeTab = (next: ChartTab) => {
    if (onTabChange) onTabChange(next);
    else setInnerTab(next);
    if (next === "week" && ["1mo", "3mo", "6mo"].includes(range)) setRange("1y");
    if (next === "month" && ["1mo", "3mo", "6mo"].includes(range)) setRange("3y");
  };

  const activeTab = CHART_TABS.find((item) => item.id === tab) ?? CHART_TABS[1];
  const period = activeTab.fixedPeriod ?? range;
  const { bars, degradedReason, loading, error, refetch } = useStockBars(symbol, period, activeTab.interval);
  const strategyAlertStartDate = useMemo(
    () =>
      bars.length > 0
        ? bars.reduce((earliest, bar) => (String(bar.date) < earliest ? String(bar.date) : earliest), String(bars[0].date)).slice(0, 10)
        : undefined,
    [bars],
  );
  const strategyAlertEndDate = useMemo(
    () =>
      bars.length > 0
        ? bars.reduce((latest, bar) => (String(bar.date) > latest ? String(bar.date) : latest), String(bars[0].date)).slice(0, 10)
        : undefined,
    [bars],
  );

  useEffect(() => {
    if (!enableSignalMarkers) return;
    let alive = true;
    fetchEngineSignalsCatalog()
      .then((res) => {
        if (!alive) return;
        const items = res.signals || [];
        setSignalCatalog(items);
        if (items.length > 0 && !items.some((item) => item.signal_id === selectedSignalId)) {
          setSelectedSignalId(items[0].signal_id);
        }
      })
      .catch(() => {
        if (alive) setSignalCatalog([]);
      });
    return () => {
      alive = false;
    };
  }, [enableSignalMarkers, selectedSignalId]);

  useEffect(() => {
    if (!enableSignalMarkers || !selectedSignalId || bars.length === 0) {
      setSignalMarkers([]);
      setSignalMarkersError(null);
      return;
    }
    let alive = true;
    setSignalMarkersError(null);
    fetchEngineSignalMarkers(selectedSignalId, {
      symbol,
      period,
      interval: activeTab.interval,
      limit: 80,
    })
      .then((res) => {
        if (alive) setSignalMarkers(res.markers || []);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setSignalMarkers([]);
        setSignalMarkersError(err instanceof Error ? err.message : "信号标记暂不可用");
      });
    return () => {
      alive = false;
    };
  }, [enableSignalMarkers, selectedSignalId, symbol, period, activeTab.interval, bars.length]);

  useEffect(() => {
    if (!strategyAlertId || bars.length === 0) {
      setStrategyAlertTriggers([]);
      setStrategyAlertRead(null);
      setStrategyAlertError(null);
      return;
    }
    let alive = true;
    setStrategyAlertTriggers([]);
    setStrategyAlertRead(null);
    setStrategyAlertError(null);
    // 分页读取当前图区的全部触发；达到防御上限时保留已读结果并向用户披露截断。
    fetchStrategyAlertTriggerRange(strategyAlertId, {
      symbol,
      start: strategyAlertStartDate,
      end: strategyAlertEndDate,
    })
      .then((result) => {
        if (!alive) return;
        setStrategyAlertTriggers(result.triggers);
        setStrategyAlertRead(result);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setStrategyAlertTriggers([]);
        setStrategyAlertRead(null);
        setStrategyAlertError(err instanceof Error ? err.message : "策略提醒标记暂不可用");
      });
    return () => {
      alive = false;
    };
  }, [strategyAlertId, symbol, strategyAlertStartDate, strategyAlertEndDate, bars]);

  const strategyAlertMapping = useMemo(
    () => mapStrategyAlertTriggersToBars(strategyAlertTriggers, bars, activeTab.interval),
    [strategyAlertTriggers, bars, activeTab.interval],
  );

  const strategyAlertNotice = useMemo(() => {
    if (!strategyAlertId) return null;
    return strategyAlertCoverageNotice(strategyAlertRead, strategyAlertMapping, strategyAlertError);
  }, [strategyAlertId, strategyAlertError, strategyAlertRead, strategyAlertMapping]);

  const chartSignalMarkers = useMemo(
    () =>
      [...signalMarkers, ...strategyAlertMapping.markers].map((marker) => ({
        bar_date: marker.bar_date,
        direction: marker.direction,
        label: marker.signal_name_zh,
        price: marker.price,
      })),
    [signalMarkers, strategyAlertMapping.markers],
  );

  const q = quote.data;
  const priceAvailable = Boolean(q && typeof q.price === "number" && q.price > 0);

  const stats = useMemo(
    () => [
      {
        label: "今开",
        value: quoteStatValue(q, "open"),
        hint: "今日开盘价（后端 quote.open）；缺失时不会用最新价代替",
      },
      {
        label: "最高",
        value: quoteStatValue(q, "high"),
        hint: "今日最高价（后端 quote.high）",
      },
      {
        label: "最低",
        value: quoteStatValue(q, "low"),
        hint: "今日最低价（后端 quote.low）",
      },
      {
        label: "昨收",
        value: quoteStatValue(q, "previous_close"),
        hint: "上一交易日收盘价（后端 quote.previous_close）；缺失时不会用现价代替",
      },
      {
        label: "成交量",
        value: q ? fmtVolume(q.volume, marketCode) : "不可用",
        hint: "当日成交量（后端 quote.volume）",
      },
      {
        label: "成交额",
        value: fmtTurnoverAmount(q?.amount, currency),
        hint: "当日真实成交额；上游未提供时显示不可用，不按成交量乘现价估算冒充",
      },
      {
        label: "换手率",
        value: fmtTurnoverRate(q?.turnover_rate),
        hint: "当日真实换手率；上游未提供时显示不可用，不显示估算值",
      },
    ],
    [q, marketCode, currency],
  );

  const rangeLabel = RANGES.find((item) => item.id === period)?.label ?? `近 ${period}`;

  return (
    <section data-design-region="K线行情" className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="text-lead font-semibold tracking-tight text-ink">K线行情</h2>
          <Pill
            tone={priceAvailable ? qualityTone(q?.quality_status) : "negative"}
            title={`数据来源 ${q?.source || "后端未标注"}；更新时间按交易所时区显示在页面顶部`}
          >
            {priceAvailable ? qualityLabel(q?.quality_status) : "行情不可用"}
          </Pill>
          <span className="hidden text-nano text-muted sm:inline">
            {currency} · {INTERVAL_LABEL[activeTab.interval] || "日线"} · {rangeLabel}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {enableSignalMarkers ? (
            <label className="flex h-[30px] items-center gap-1 rounded-control border border-line bg-panelSolid px-2 text-nano text-muted">
              <BellRing className="h-3 w-3 text-accent" aria-hidden />
              <span>信号标记</span>
              <select
                aria-label="图表信号标记"
                value={selectedSignalId}
                onChange={(event) => setSelectedSignalId(event.target.value || "vol_squeeze")}
                className="max-w-[130px] bg-transparent text-nano font-medium text-ink outline-none"
                title={signalMarkersError || "使用与扫描、回测、提醒相同的生效参数"}
              >
                {signalCatalog.length === 0 ? <option value="vol_squeeze">加载中</option> : null}
                {signalCatalog.map((signal) => (
                  <option key={signal.signal_id} value={signal.signal_id}>
                    {signal.name_zh}
                  </option>
                ))}
              </select>
              <span className="num text-accentStrong">{signalMarkers.length}</span>
            </label>
          ) : null}
          {strategyAlertId ? (
            <Pill
              tone={
                strategyAlertError || strategyAlertRead?.truncated
                  ? "caution"
                  : strategyAlertRead && strategyAlertRead.loaded > 0
                    ? "positive"
                    : "neutral"
              }
              title={
                strategyAlertError ||
                `已加载 ${strategyAlertRead?.loaded ?? 0}/${strategyAlertRead?.total ?? 0} 条实际订阅触发，按订阅周期映射到当前图区 ${strategyAlertMapping.groupedMarkerCount} 根 K 线`
              }
            >
              规则提醒{" "}
              {strategyAlertRead
                ? strategyAlertRead.truncated
                  ? `${strategyAlertRead.loaded}/${strategyAlertRead.total}`
                  : strategyAlertRead.loaded
                : "…"}
            </Pill>
          ) : null}
          <SegmentedTabs
            ariaLabel="K线周期"
            size="xs"
            value={tab}
            onChange={changeTab}
            items={CHART_TABS.map((item) => ({ id: item.id, label: item.label }))}
          />
          {showRanges ? (
            <select
              aria-label="K线区间"
              value={period}
              onChange={(event) => setRange(event.target.value)}
              disabled={Boolean(activeTab.fixedPeriod)}
              className="h-[30px] rounded-control border border-line bg-panelSolid px-2 text-micro font-medium text-inkSoft focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-60"
            >
              {RANGES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          ) : null}
        </div>
      </div>

      <div className="mt-1.5 grid grid-cols-4 gap-x-3 gap-y-1.5 border-y border-line/70 px-4 py-1.5 sm:grid-cols-7">
        {stats.map((item) => (
          <QuoteStat key={item.label} label={item.label} value={item.value} hint={item.hint} />
        ))}
      </div>

      <div className="px-2 pb-2 pt-2">
        {strategyAlertNotice ? (
          <div
            role="status"
            className="mb-2 flex items-start gap-1.5 rounded-control border border-caution/30 bg-cautionSoft/60 px-2.5 py-1.5 text-nano text-ink"
          >
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
            <span>{strategyAlertNotice}</span>
          </div>
        ) : null}
        {quote.unavailable ? (
          <div className="mb-2 flex items-center gap-1.5 rounded-control bg-cautionSoft/60 px-2.5 py-1.5 text-nano text-ink">
            <Info className="h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
            实时报价不可用，下方为后端历史收盘 K 线（真实历史数据，不代表当前可成交价）。
          </div>
        ) : null}
        {loading ? (
          <div className="flex h-[200px] items-center justify-center text-label text-muted">
            正在拉取历史 K 线…
          </div>
        ) : error ? (
          <div className="flex h-[200px] flex-col items-center justify-center gap-2 text-center">
            <p className="text-label text-muted">历史行情不可用：{error}</p>
            <button
              type="button"
              onClick={() => void refetch()}
              className="pressable inline-flex items-center gap-1 rounded-control border border-line px-2.5 py-1 text-micro font-medium text-accentStrong hover:bg-panelAlt focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            >
              重试
              <ArrowRight className="h-3 w-3" aria-hidden />
            </button>
          </div>
        ) : bars.length === 0 ? (
          <div className="flex h-[200px] flex-col items-center justify-center gap-2.5 px-4 text-center">
            <p className="max-w-md text-label text-muted">
              {degradedReason || "该标的暂无可用历史 K 线"}
            </p>
            {tab === "1h" || tab === "4h" ? (
              <button
                type="button"
                onClick={() => changeTab("day")}
                className="pressable inline-flex items-center gap-1 rounded-control border border-line bg-panelSolid px-3 py-1 text-micro font-medium text-accentStrong hover:border-accent/45 hover:bg-panelAlt focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                切换日线查看
                <ArrowRight className="h-3 w-3" aria-hidden />
              </button>
            ) : null}
          </div>
        ) : (
          <Chart
            bars={bars}
            symbol={symbol}
            currency={currency}
            srLevels={srLevels}
            signalMarkers={chartSignalMarkers}
            intervalLabel={INTERVAL_LABEL[activeTab.interval] || "日线"}
            height={height}
          />
        )}
      </div>
    </section>
  );
}
