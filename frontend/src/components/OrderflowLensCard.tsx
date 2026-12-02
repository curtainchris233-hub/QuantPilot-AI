"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type CandlestickData,
  type IChartApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import clsx from "clsx";
import { Activity, Layers, RefreshCw, Waves } from "lucide-react";
import {
  ApiError,
  fetchOrderflowAnalysis,
  type OrderflowAnalysisResponse,
  type OrderflowBarPoint,
} from "@/lib/api";
import { InfoTip } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  SegmentedTabs,
  type PillTone,
  fmtMoney,
} from "@/components/ui";

function fmtSignedVol(v: number | null | undefined, showPlus = true): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? (showPlus ? "+" : "") : v < 0 ? "-" : "";
  const abs = Math.abs(v);
  if (abs >= 1e9) return `${sign}${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}${(abs / 1e3).toFixed(1)}K`;
  return `${sign}${abs.toFixed(abs >= 10 ? 0 : 2)}`;
}

function toChartTime(t: string | number): Time {
  return t as Time;
}

function compareChartTime(a: Time, b: Time): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
}

function sourceBadgeTone(tier: string): PillTone {
  if (tier === "TRUE") return "positive";
  if (tier === "LTF_PROXY") return "accent";
  return "caution";
}

function stanceTone(stance: string): PillTone {
  if (stance === "BULLISH") return "positive";
  if (stance === "BEARISH") return "negative";
  return "neutral";
}

function deltaHeatColor(bar: OrderflowBarPoint): { body: string; border: string } {
  const z = bar.delta_z;
  const k = Math.max(0.15, Math.min(1.0, bar.heat_intensity));
  if (z >= 0.45) {
    // Ice-cyan to vibrant emerald gradient for aggressive buying
    const alpha = (0.35 + k * 0.65).toFixed(2);
    return {
      body: z >= 1.8 ? `rgba(19, 131, 79, ${alpha})` : `rgba(24, 169, 159, ${alpha})`,
      border: z >= 1.8 ? "#13834F" : "#18A99F",
    };
  }
  if (z <= -0.45) {
    // Soft coral to vibrant rose gradient for aggressive selling
    const alpha = (0.35 + k * 0.65).toFixed(2);
    return {
      body: `rgba(215, 68, 89, ${alpha})`,
      border: "#D74459",
    };
  }
  return {
    body: "rgba(148, 163, 184, 0.55)",
    border: "#94A3B8",
  };
}

export function OrderflowLensCard({
  symbol,
  currency = "USD",
}: {
  symbol: string;
  currency?: string | null;
}) {
  const { isDark, marketColors } = usePreferences();
  const [interval, setIntervalMode] = useState<"1d" | "60m">("1d");
  const [anchor, setAnchor] = useState<"session" | "continuous">("session");
  const [showHeatmap, setShowHeatmap] = useState<boolean>(true);
  const [showProfile, setShowProfile] = useState<boolean>(true);
  const [showMarkers, setShowMarkers] = useState<boolean>(true);

  const [data, setData] = useState<OrderflowAnalysisResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [hoverBar, setHoverBar] = useState<OrderflowBarPoint | null>(null);

  const wrapRef = useRef<HTMLDivElement | null>(null);
  const mainElRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const cvdElRef = useRef<HTMLDivElement | null>(null);
  const mainChartRef = useRef<IChartApi | null>(null);
  const cvdChartRef = useRef<IChartApi | null>(null);

  const load = useCallback(
    async (forceRefresh = false) => {
      if (!symbol) return;
      if (forceRefresh) setRefreshing(true);
      else if (!data) setLoading(true);
      setError(null);
      try {
        const res = await fetchOrderflowAnalysis(symbol, {
          interval,
          lookback: interval === "60m" ? 180 : 120,
          anchor,
          refresh: forceRefresh,
        });
        setData(res);
      } catch (e) {
        setError((e as ApiError).message || "订单流数据暂不可用");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [symbol, interval, anchor],
  );

  useEffect(() => {
    setData(null);
    setHoverBar(null);
    load(false);
  }, [load]);

  const series = useMemo(() => data?.series || [], [data]);
  const latestBar = series.length ? series[series.length - 1] : null;
  const activeBar = hoverBar || latestBar;

  // Render synchronized Main Price + Leg Delta Profile HiDPI Overlay + Lower CVD Sub-Pane
  useEffect(() => {
    const mainEl = mainElRef.current;
    const cvdEl = cvdElRef.current;
    const canvasEl = canvasRef.current;
    const wrapEl = wrapRef.current;
    if (!mainEl || !cvdEl || !canvasEl || !wrapEl || !data?.available || series.length < 10) {
      return;
    }

    const mainH = 310;
    const cvdH = 124;
    const isIntraday = data.effective_interval === "60m";
    const initW = Math.max(300, mainEl.clientWidth || wrapEl.clientWidth || 680);

    const commonLayout = {
      background: { type: ColorType.Solid, color: isDark ? "#0C1829" : "#FFFFFF" },
      textColor: isDark ? "#8BA7C7" : "#536C8A",
      fontFamily: "Inter, ui-monospace, SFMono-Regular, Menlo, monospace",
      fontSize: 11,
    };
    const borderCol = isDark ? "rgba(62, 102, 146, 0.28)" : "rgba(98, 132, 169, 0.22)";
    const gridCol = isDark ? "rgba(62, 102, 146, 0.16)" : "rgba(98, 132, 169, 0.11)";

    const mainChart = createChart(mainEl, {
      width: initW,
      height: mainH,
      layout: commonLayout,
      grid: {
        vertLines: { color: gridCol },
        horzLines: { color: gridCol },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2486EC", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2486EC" },
        horzLine: { color: "#2486EC", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2486EC" },
      },
      rightPriceScale: {
        borderColor: borderCol,
        scaleMargins: { top: 0.08, bottom: 0.10 },
      },
      timeScale: {
        borderColor: borderCol,
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: showProfile ? 14 : 4,
      },
    });

    const cvdChart = createChart(cvdEl, {
      width: initW,
      height: cvdH,
      layout: { ...commonLayout, background: { type: ColorType.Solid, color: isDark ? "#091322" : "#F8FBFF" } },
      grid: {
        vertLines: { color: gridCol },
        horzLines: { color: gridCol },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2486EC", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2486EC" },
        horzLine: { color: "#536C8A", width: 1, style: LineStyle.Dotted, labelBackgroundColor: "#536C8A" },
      },
      rightPriceScale: {
        borderColor: borderCol,
        scaleMargins: { top: 0.12, bottom: 0.12 },
      },
      timeScale: {
        borderColor: borderCol,
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: showProfile ? 14 : 4,
      },
    });

    const candleSeries = mainChart.addCandlestickSeries({
      upColor: marketColors.up,
      downColor: marketColors.down,
      borderUpColor: marketColors.up,
      borderDownColor: marketColors.down,
      wickUpColor: marketColors.up,
      wickDownColor: marketColors.down,
    });

    const candleData: CandlestickData<Time>[] = series.map((b) => {
      if (showHeatmap) {
        const hc = deltaHeatColor(b);
        return {
          time: toChartTime(b.time),
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
          color: hc.body,
          borderColor: hc.border,
          wickColor: hc.border,
        };
      }
      return {
        time: toChartTime(b.time),
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      };
    });
    candleSeries.setData(candleData);

    // Causal Orderflow Markers (Classic CVD Div / Absorption / Climax)
    if (showMarkers && data.events.length > 0) {
      const markers: SeriesMarker<Time>[] = [];
      for (const ev of data.events) {
        const isBull = ev.side === "BULLISH";
        const shortTag =
          ev.kind === "CLASSIC_BULL"
            ? "CVD底背离"
            : ev.kind === "CLASSIC_BEAR"
              ? "CVD顶背离"
              : ev.kind === "ABSORPTION_BULL" || ev.kind === "ABSORPTION_BOTTOM"
                ? "◆承接"
                : ev.kind === "ABSORPTION_BEAR" || ev.kind === "ABSORPTION_TOP"
                  ? "◆派发"
                  : ev.kind === "CLIMAX_LOW"
                    ? "●抛竭"
                    : "●买竭";
        markers.push({
          time: toChartTime(ev.time),
          position: isBull ? "belowBar" : "aboveBar",
          color: isBull ? marketColors.up : marketColors.down,
          shape: ev.category === "CLIMAX" ? "circle" : isBull ? "arrowUp" : "arrowDown",
          text: shortTag,
          size: 0.9,
        });
      }
      markers.sort((a, b) => compareChartTime(a.time, b.time));
      candleSeries.setMarkers(markers);
    }

    // Lower Pane: Per-Bar Net Delta Histogram + Session-Anchored CVD Baseline Line
    const deltaHist = cvdChart.addHistogramSeries({
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: "volume" },
      priceScaleId: "delta_bars",
    });
    deltaHist.priceScale().applyOptions({
      scaleMargins: { top: 0.65, bottom: 0.02 },
    });
    deltaHist.setData(
      series.map((b) => ({
        time: toChartTime(b.time),
        value: b.delta,
        color: b.delta >= 0 ? "rgba(24, 169, 159, 0.34)" : "rgba(215, 68, 89, 0.34)",
      })),
    );

    const cvdLine = cvdChart.addBaselineSeries({
      baseValue: { type: "price", price: 0 },
      topLineColor: "#2486EC",
      topFillColor1: "rgba(36, 134, 236, 0.22)",
      topFillColor2: "rgba(36, 134, 236, 0.02)",
      bottomLineColor: "#D74459",
      bottomFillColor1: "rgba(215, 68, 89, 0.02)",
      bottomFillColor2: "rgba(215, 68, 89, 0.22)",
      lineWidth: 2,
      priceFormat: { type: "volume" },
    });
    cvdLine.setData(series.map((b) => ({ time: toChartTime(b.time), value: b.cvd })));

    mainChartRef.current = mainChart;
    cvdChartRef.current = cvdChart;
    mainChart.timeScale().fitContent();
    cvdChart.timeScale().fitContent();

    // Right-Anchored Active-Leg Net-Delta Price Profile Canvas Overlay
    const drawOverlay = () => {
      const w = mainEl.clientWidth;
      const h = mainH;
      const dpr = window.devicePixelRatio || 1;
      if (canvasEl.width !== Math.floor(w * dpr) || canvasEl.height !== Math.floor(h * dpr)) {
        canvasEl.width = Math.floor(w * dpr);
        canvasEl.height = Math.floor(h * dpr);
        canvasEl.style.width = `${w}px`;
        canvasEl.style.height = `${h}px`;
      }
      const ctx = canvasEl.getContext("2d");
      if (!ctx) return;
      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);

      const plotRight = Math.max(0, w - 68);
      ctx.beginPath();
      ctx.rect(0, 0, plotRight, h - 26);
      ctx.clip();

      const lp = data.leg_profile;
      if (showProfile && lp?.available && lp.rows.length > 0) {
        const maxBarW = Math.min(126, Math.max(58, plotRight * 0.19));
        const rightEdge = plotRight - 4;

        // Faint anchor vertical spine for profile
        ctx.save();
        ctx.strokeStyle = "rgba(98, 132, 169, 0.22)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(rightEdge, 8);
        ctx.lineTo(rightEdge, h - 30);
        ctx.stroke();
        ctx.restore();

        for (const row of lp.rows) {
          if (row.is_neutral && !row.is_poc && !row.is_dpoc) continue;
          const yTop = candleSeries.priceToCoordinate(row.price_high);
          const yBot = candleSeries.priceToCoordinate(row.price_low);
          if (yTop === null || yBot === null) continue;
          const topY = Math.min(yTop, yBot);
          const rowH = Math.max(2.5, Math.abs(yBot - yTop) - 1);
          const barW = Math.max(4, row.norm_width * maxBarW);
          const xLeft = rightEdge - barW;

          if (row.side === "BUY") {
            ctx.fillStyle = row.is_dpoc
              ? "rgba(24, 169, 159, 0.78)"
              : "rgba(36, 134, 236, 0.44)";
          } else if (row.side === "SELL") {
            ctx.fillStyle = row.is_dpoc
              ? "rgba(215, 68, 89, 0.78)"
              : "rgba(215, 68, 89, 0.42)";
          } else {
            ctx.fillStyle = "rgba(148, 163, 184, 0.25)";
          }
          ctx.fillRect(xLeft, topY, barW, rowH);
        }

        const drawRefLine = (
          price: number | null,
          tag: string,
          color: string,
          dashed: boolean,
          yNudge = 0,
        ) => {
          if (price == null) return;
          const y = candleSeries.priceToCoordinate(price);
          if (y === null || y < 12 || y > h - 32) return;
          ctx.save();
          if (dashed) ctx.setLineDash([4, 3]);
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(rightEdge - maxBarW - 14, y);
          ctx.lineTo(rightEdge, y);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.font = "600 10px Inter, ui-monospace, SFMono-Regular, monospace";
          const tw = ctx.measureText(tag).width;
          const rx = Math.max(4, rightEdge - maxBarW - tw - 16);
          const ry = Math.max(4, Math.min(h - 44, y - 8 + yNudge));
          ctx.fillStyle = isDark ? "rgba(13, 25, 43, 0.92)" : "rgba(255, 255, 255, 0.92)";
          ctx.strokeStyle = color;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.roundRect(rx, ry, tw + 8, 15, 5);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = color;
          ctx.fillText(tag, rx + 4, ry + 11);
          ctx.restore();
        };

        const pocY = lp.poc_price != null ? candleSeries.priceToCoordinate(lp.poc_price) : null;
        const dpocY = lp.dpoc_price != null ? candleSeries.priceToCoordinate(lp.dpoc_price) : null;
        const closeOverlap = pocY !== null && dpocY !== null && Math.abs(pocY - dpocY) < 18;

        drawRefLine(lp.poc_price, `POC ${lp.poc_price?.toFixed(2)}`, isDark ? "#62B8FF" : "#1969C9", false, closeOverlap ? -9 : 0);
        drawRefLine(
          lp.dpoc_price,
          `dPOC ${lp.dpoc_price?.toFixed(2)}`,
          lp.dpoc_side === "SELL" ? (isDark ? "#F45C70" : "#C73249") : isDark ? "#28CD82" : "#13834F",
          true,
          closeOverlap ? 9 : 0,
        );
      }

      ctx.restore();
    };

    let syncing = false;
    mainChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (syncing || !range) return;
      syncing = true;
      cvdChart.timeScale().setVisibleLogicalRange(range);
      syncing = false;
      drawOverlay();
    });
    cvdChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (syncing || !range) return;
      syncing = true;
      mainChart.timeScale().setVisibleLogicalRange(range);
      syncing = false;
      drawOverlay();
    });

    const barByTime = new Map<string, OrderflowBarPoint>();
    for (const b of series) barByTime.set(String(b.time), b);
    mainChart.subscribeCrosshairMove((param) => {
      drawOverlay();
      if (param.time === undefined) {
        setHoverBar(null);
        return;
      }
      setHoverBar(barByTime.get(String(param.time)) || null);
    });

    const raf = window.requestAnimationFrame(drawOverlay);
    let resizeRaf = 0;
    const ro = new ResizeObserver((entries) => {
      const nextW = Math.floor(entries[0]?.contentRect?.width || 0);
      if (nextW <= 0) return;
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      resizeRaf = window.requestAnimationFrame(() => {
        mainChart.applyOptions({ width: nextW });
        cvdChart.applyOptions({ width: nextW });
        drawOverlay();
      });
    });
    ro.observe(wrapEl);

    return () => {
      window.cancelAnimationFrame(raf);
      if (resizeRaf) window.cancelAnimationFrame(resizeRaf);
      ro.disconnect();
      mainChartRef.current = null;
      cvdChartRef.current = null;
      mainChart.remove();
      cvdChart.remove();
    };
  }, [data, series, showHeatmap, showProfile, showMarkers, isDark, marketColors]);

  const recentEvents = useMemo(() => (data?.events || []).slice(-5).reverse(), [data]);

  return (
    <Card>
      <CardHeader
        className="!px-3 !pb-2 !pt-2.5"
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Waves className="h-4 w-4 text-accent" aria-hidden />
            <span>订单流透镜 · CVD / Delta Pulse / 波段剖面</span>
            {data ? (
              <span className="inline-flex items-center gap-1">
                <Pill tone={sourceBadgeTone(data.delta_source)}>
                  {data.delta_source_badge_zh} · {data.fidelity_pct_range}
                </Pill>
                <InfoTip
                  text={`${data.fidelity_label_zh}（数据源：${data.provider}）。加密现货优先启用免费真实逐笔主动买卖口径；股票在无 L2 逐笔时诚实披露近似精度，绝不伪造盘口数据。`}
                />
              </span>
            ) : null}
          </span>
        }
        description="追踪时段净主动买卖累计（CVD）、滚动 Z-Score 压迫热度、高潮/吸收背离，以及当前活跃波段 POC 与 dPOC。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedTabs
              ariaLabel="订单流周期"
              size="xs"
              value={interval}
              onChange={(v) => setIntervalMode(v as "1d" | "60m")}
              items={[
                { id: "1d", label: "日线" },
                { id: "60m", label: "60分钟" },
              ]}
            />
            <SegmentedTabs
              ariaLabel="CVD 锚定模式"
              size="xs"
              variant="frosted"
              value={anchor}
              onChange={(v) => setAnchor(v as "session" | "continuous")}
              items={[
                { id: "session", label: "时段重置" },
                { id: "continuous", label: "连续累计" },
              ]}
            />
            <Button
              size="sm"
              variant="secondary"
              loading={refreshing}
              onClick={() => load(true)}
              className="!px-2 !py-1 !text-nano"
              icon={<RefreshCw className="h-3 w-3" aria-hidden />}
            >
              刷新
            </Button>
          </div>
        }
      />

      {loading && !data ? (
        <div className="border-t border-line px-3 py-4">
          <LoadingBlock label={`正在计算 ${symbol} 订单流 CVD、Delta Pulse 与活跃波段剖面…`} rows={5} />
        </div>
      ) : error ? (
        <div className="border-t border-line px-3 py-3">
          <ErrorBlock title="订单流透镜暂不可用" message={error} onRetry={() => load(true)} />
        </div>
      ) : !data || !data.available ? (
        <div className="border-t border-line px-3 py-3">
          <EmptyBlock
            title="历史 K 线样本不足"
            description="需要至少 10 根有效 K 线才能计算 CVD、Delta Z-Score 与活跃波段净 Delta 剖面。"
          />
        </div>
      ) : (
        <div className={clsx("space-y-3 border-t border-line px-3 py-3 transition-opacity duration-fast", refreshing && "opacity-75")}>
          {/* 4-Tile KPI Summary Strip */}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="glass-subcard px-2.5 py-2">
              <div className="text-nano text-muted">订单流态势</div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <Pill tone={stanceTone(data.summary.stance)}>{data.summary.stance_label_zh}</Pill>
              </div>
              <div className="num mt-1 text-[11px] text-muted">
                近 12 根：看涨 {data.summary.recent_bull_events} · 看空 {data.summary.recent_bear_events}
              </div>
            </div>

            <div className="glass-subcard px-2.5 py-2">
              <div className="text-nano text-muted">最新 Delta Z-Score</div>
              <div
                className={clsx(
                  "num mt-0.5 text-[16px] font-bold",
                  data.summary.latest_delta_z >= 0.8
                    ? "text-positive"
                    : data.summary.latest_delta_z <= -0.8
                      ? "text-negative"
                      : "text-ink",
                )}
              >
                {data.summary.latest_delta_z >= 0 ? "+" : ""}
                {data.summary.latest_delta_z.toFixed(2)}σ
              </div>
              <div className="num text-[11px] text-muted">
                单根净 Delta {fmtSignedVol(data.summary.latest_delta)}
              </div>
            </div>

            <div className="glass-subcard px-2.5 py-2">
              <div className="text-nano text-muted">活跃波段 POC / dPOC</div>
              <div className="num mt-0.5 text-[14px] font-bold text-ink">
                {data.leg_profile.poc_price != null
                  ? fmtMoney(data.leg_profile.poc_price, 2, currency)
                  : "—"}
                <span className="mx-1 text-muted">/</span>
                <span
                  className={
                    data.leg_profile.dpoc_side === "SELL"
                      ? "text-negative"
                      : data.leg_profile.dpoc_side === "BUY"
                        ? "text-positive"
                        : "text-inkSoft"
                  }
                >
                  {data.leg_profile.dpoc_price != null
                    ? fmtMoney(data.leg_profile.dpoc_price, 2, currency)
                    : "—"}
                </span>
              </div>
              <div className="text-[11px] text-muted">
                dPOC 侧：{data.leg_profile.dpoc_side === "BUY" ? "买方主导" : data.leg_profile.dpoc_side === "SELL" ? "卖方主导" : "均衡"}（{data.leg_profile.bars_in_leg} 根）
              </div>
            </div>

            <div className="glass-subcard px-2.5 py-2">
              <div className="text-nano text-muted">
                {anchor === "session" ? "当前时段净 CVD" : "区间累计净 CVD"}
              </div>
              <div
                className={clsx(
                  "num mt-0.5 text-[16px] font-bold",
                  data.summary.latest_cvd >= 0 ? "text-accentStrong" : "text-negative",
                )}
              >
                {fmtSignedVol(data.summary.latest_cvd)}
              </div>
              <div className="text-[11px] text-muted">
                周期：{data.effective_interval === "60m" ? "60分钟" : "日线"} · {data.bars_count} 根
              </div>
            </div>
          </div>

          {/* Layer Toggles & Live Crosshair Readout */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-nano">
            {activeBar ? (
              <div className="num flex flex-wrap items-center gap-x-3 gap-y-1 text-inkSoft">
                <span className="font-semibold text-ink">{activeBar.label}</span>
                <span>
                  收 <strong className="text-ink">{fmtMoney(activeBar.close, 2, currency)}</strong>
                </span>
                <span className={activeBar.delta >= 0 ? "text-positive" : "text-negative"}>
                  Delta <strong>{fmtSignedVol(activeBar.delta)}</strong>
                </span>
                <span className={activeBar.delta_z >= 0 ? "text-positive" : "text-negative"}>
                  Z <strong>{activeBar.delta_z >= 0 ? "+" : ""}{activeBar.delta_z.toFixed(2)}σ</strong>
                </span>
                <span className={activeBar.cvd >= 0 ? "text-accentStrong" : "text-negative"}>
                  CVD <strong>{fmtSignedVol(activeBar.cvd)}</strong>
                </span>
              </div>
            ) : <span />}

            <div className="flex flex-wrap items-center gap-1">
              <Layers className="mr-0.5 h-3.5 w-3.5 text-muted" aria-hidden />
              {[
                { label: "Delta 热力K线", active: showHeatmap, toggle: () => setShowHeatmap((v) => !v) },
                { label: "右侧波段剖面", active: showProfile, toggle: () => setShowProfile((v) => !v) },
                { label: "吸收/背离标", active: showMarkers, toggle: () => setShowMarkers((v) => !v) },
              ].map((btn) => (
                <button
                  key={btn.label}
                  type="button"
                  aria-pressed={btn.active}
                  onClick={btn.toggle}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 font-medium transition-colors duration-fast",
                    btn.active
                      ? "border-accent/40 bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  {btn.label}
                </button>
              ))}
            </div>
          </div>

          {/* Synchronized Dual-Pane Price + Leg Profile + CVD Chart */}
          <div ref={wrapRef} className="w-full min-w-0 select-none">
            <div className="relative w-full overflow-hidden rounded-t-control border border-line">
              <div ref={mainElRef} className="w-full" style={{ height: 310 }} />
              <canvas
                ref={canvasRef}
                className="pointer-events-none absolute left-0 top-0 z-10"
                aria-hidden
              />
            </div>
            <div className="w-full overflow-hidden rounded-b-control border-x border-b border-line bg-panelAlt">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 px-2.5 py-1 text-nano text-muted">
                <span>
                  CVD（{anchor === "session" ? "时段重置" : "连续累计"}）· 蓝=买方占优 · 红=卖方占优 · 柱体=单根净 Delta
                </span>
                <span>实线 POC=波段成交锚 · 虚线 dPOC=净 Delta 极值区</span>
              </div>
              <div ref={cvdElRef} className="w-full" style={{ height: 124 }} />
            </div>
          </div>

          {/* Active-Leg Structural Readout & Recent Causal Orderflow Events */}
          <div className="rounded-subcard border border-line/80 bg-panelAlt/55 px-3 py-2 text-micro">
            <div className="flex items-start gap-2 text-inkSoft">
              <Activity className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
              <div className="space-y-1">
                <p className="font-medium text-ink">{data.leg_profile.absorption_hint_zh}</p>
                {recentEvents.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    {recentEvents.map((ev, idx) => (
                      <span
                        key={`${ev.kind}-${ev.confirm_idx}-${idx}`}
                        title={ev.detail_zh}
                        className="inline-flex items-center gap-1 text-nano"
                      >
                        <Badge tone={ev.side === "BULLISH" ? "positive" : "negative"}>
                          {ev.label_zh}
                        </Badge>
                        <span className="num text-muted">
                          {ev.label} ({fmtMoney(ev.price, 2, currency)})
                        </span>
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-nano text-muted">
                    当前观察窗口未触发极端吸收或 CVD 背离信号，维持常态流向跟踪。
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
