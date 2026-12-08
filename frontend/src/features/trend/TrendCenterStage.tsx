"use client";

import clsx from "clsx";
import {
  BarChart3,
  ChevronDown,
  History,
  Layers,
  Link2,
  PencilRuler,
  RefreshCw,
  Sparkles,
  Star,
} from "lucide-react";
import type { ChanlunPreset, StructuralPlan } from "@/lib/api";
import { DynamicChanlunChart as ChanlunChart } from "@/components/charts/dynamicCharts";
import { Collapsible, IconSwap, InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  QualityBadge,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { TrendIndicatorDetail } from "./TrendIndicatorDetail";
import { TrendReplayPanel } from "./TrendReplayPanel";
import { TrendSignalTable } from "./TrendSignalTable";
import { fmtTurnoverAmount, marketCodeOf } from "@/features/stock/stockHelpers";
import {
  INTERVAL_OPTIONS,
  LAYER_META,
  PRESET_OPTIONS,
  UNAVAILABLE,
  fmtSigned,
  fmtVolumeZh,
  type KeyLevelItem,
} from "./trendHelpers";

/** 后端缺计划字段时用显式「不可用」占位，图表与抽屉都不读假数据。 */
const PLAN_FALLBACK: StructuralPlan = {
  symbol: "",
  currency: "USD",
  mode: "LONG_FIRST",
  direction: "NONE",
  action: "UNAVAILABLE",
  action_label: "计划不可用",
  entry_zone: null,
  trigger_price: null,
  trigger_condition: "不可用",
  stop_loss: null,
  target_1: null,
  target_2: null,
  risk_reward_ratio: null,
  invalidation_condition: null,
  rationale: "不可用",
};

const BOTTOM_TABS = [
  { id: "signals" as const, label: "交易信号" },
  { id: "indicator" as const, label: "指标详情" },
  { id: "replay" as const, label: "历史复盘" },
];

function StatCell({
  label,
  value,
  tone,
  title,
}: {
  label: string;
  value: string;
  tone?: "up" | "down" | "muted";
  title?: string;
}) {
  return (
    <div className="flex items-baseline gap-1" title={title}>
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd
        className={clsx(
          "num truncate font-medium",
          tone === "up" ? "text-up" : tone === "down" ? "text-down" : tone === "muted" ? "text-muted" : "text-ink",
        )}
      >
        {value}
      </dd>
    </div>
  );
}

/** 中栏：主图（K 线 + 成交量，面积最大）+ 下方交易信号/指标详情/历史复盘。 */
export function TrendCenterStage({ tw }: { tw: TrendWorkbenchState }) {
  const {
    canAccessPrivate,
    symbol,
    interval,
    loading,
    refreshing,
    error,
    matchedAnalysis,
    planSafe,
    replaySafe,
    isReplayActive,
    preset,
    setPreset,
    maFilter,
    setMaFilter,
    linkedMtf,
    setLinkedMtf,
    linkedCrosshairTime,
    setLinkedCrosshairTime,
    layers,
    toggleLayer,
    mainOverlays,
    toggleMainOverlay,
    chartSubPane,
    setChartSubPane,
    companionSpec,
    linkedMtfQuery,
    matchedLinkedAnalysis,
    selectedIndicatorRef,
    setSelectedIndicatorRef,
    showLedgerSignals,
    setShowLedgerSignals,
    indicatorLibQuery,
    customIndicatorsQuery,
    indicatorOverlayQuery,
    symbolLedgerSignalsQuery,
    ccy,
    confirmedStrokeCount,
    headerQuote,
    keyLevels,
    momentum,
    bottomTab,
    setBottomTab,
    indicatorPanelOpen,
    setIndicatorPanelOpen,
    drawPanelOpen,
    setDrawPanelOpen,
    inWatchlist,
    watchPending,
    loadAnalysis,
    handleToggleWatch,
    handleIntervalChange,
    enterReplay,
    exitReplay,
  } = tw;

  const sym = matchedAnalysis?.canonical_symbol || symbol;
  // 4 小时不是每个市场都能成立：港股午休会把 4h 桶切成跨段，A 股一天只有 240 分钟
  // 连续交易（4h = 当日全天一根）。这里只做如实标注，不伪造数据。
  const marketCode = marketCodeOf(sym);
  const name = matchedAnalysis?.name || "";
  const quality = matchedAnalysis?.data_quality;
  const indicatorOptions = indicatorLibQuery.data?.indicators || [];
  const customIndicators = customIndicatorsQuery.data?.items || [];

  const priceText =
    typeof headerQuote.price === "number"
      ? fmtMoney(headerQuote.price, 2, ccy)
      : UNAVAILABLE;
  const changeText =
    typeof headerQuote.change === "number" ? fmtSigned(headerQuote.change) : "—";
  const changePctText =
    typeof headerQuote.changePct === "number" ? `${fmtSigned(headerQuote.changePct)}%` : "—";
  const changeTone =
    typeof headerQuote.changePct === "number"
      ? headerQuote.changePct > 0
        ? "text-up"
        : headerQuote.changePct < 0
          ? "text-down"
          : "text-inkSoft"
      : "text-muted";

  const priceLines = keyLevels
    .filter((lv: KeyLevelItem) => lv.key !== "strongSupport" && typeof lv.price === "number")
    .map((lv: KeyLevelItem) => ({
      price: lv.price as number,
      title: lv.label,
      color:
        lv.key === "resistance"
          ? "rgba(207, 48, 74, 0.75)"
          : "rgba(19, 131, 79, 0.75)",
      dotted: lv.key === "support",
      labelColor: lv.key === "resistance" ? "#C73249" : "#13834F",
      labelBorder:
        lv.key === "resistance" ? "rgba(215,68,89,0.35)" : "rgba(19,131,79,0.35)",
    }));

  return (
    <div className="order-1 flex min-h-0 min-w-0 flex-col gap-2 md:order-none">
      <section data-design-region="K线图与成交量" className="glass-card shrink-0">
        {/* 标的与行情表头 */}
        <div className="px-3 pt-2.5">
          <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
            <div className="min-w-0">
              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => loadAnalysis({ forceRefresh: true })}
                  className="pressable inline-flex items-center gap-1 rounded-control text-lead font-semibold text-ink hover:text-accentStrong"
                  title={`刷新 ${sym} 走势数据`}
                >
                  <span className="num">{sym}</span>
                  <RefreshCw className={clsx("h-3.5 w-3.5 text-muted", refreshing && "animate-spin")} aria-hidden />
                </button>
                <span className="max-w-[180px] truncate text-label text-muted" title={name}>
                  {name}
                </span>
                <QualityBadge quality={quality?.quality_status} asOf={quality?.fetched_at} />
                {isReplayActive ? <Pill tone="caution">回放截点视角</Pill> : null}
              </div>
              <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-0">
                <span className="num text-[26px] font-semibold leading-8 tracking-tight text-ink">
                  {priceText}
                </span>
                <span className={clsx("num text-lead font-semibold", changeTone)}>{changeText}</span>
                <span className={clsx("num text-lead font-semibold", changeTone)}>{changePctText}</span>
                {headerQuote.fromQuote ? null : (
                  <span className="text-nano text-muted">（按 K 线收盘口径）</span>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-start justify-end gap-2">
              <dl className="grid grid-cols-3 gap-x-3 gap-y-0 text-nano">
                <StatCell label="今开" value={headerQuote.open != null ? fmtMoney(headerQuote.open, 2, ccy) : UNAVAILABLE} />
                <StatCell
                  label="最高"
                  value={headerQuote.high != null ? fmtMoney(headerQuote.high, 2, ccy) : UNAVAILABLE}
                  tone="up"
                />
                <StatCell
                  label="成交量"
                  value={fmtVolumeZh(headerQuote.volume)}
                  title="当前报价成交量（股/张），非成交额"
                />
                <StatCell label="昨收" value={headerQuote.prevClose != null ? fmtMoney(headerQuote.prevClose, 2, ccy) : UNAVAILABLE} />
                <StatCell
                  label="最低"
                  value={headerQuote.low != null ? fmtMoney(headerQuote.low, 2, ccy) : UNAVAILABLE}
                  tone="down"
                />
                <StatCell
                  label="成交额"
                  value={headerQuote.amount != null ? fmtTurnoverAmount(headerQuote.amount, ccy) : UNAVAILABLE}
                  tone={headerQuote.amount != null ? undefined : "muted"}
                  title={
                    headerQuote.amount != null
                      ? "当前报价真实成交额"
                      : "上游暂未提供成交额口径，按「缺失不填估算值」规则留空"
                  }
                />
              </dl>
              <Button
                size="sm"
                variant="secondary"
                onClick={handleToggleWatch}
                loading={watchPending}
                aria-pressed={canAccessPrivate ? inWatchlist : undefined}
                className="!min-h-[30px] !px-2.5 !py-1 !text-label"
                title={
                  !canAccessPrivate
                    ? "登录后可保存个人自选监测"
                    : inWatchlist
                      ? "已在自选监测池，点击移出"
                      : "加入自选监测池"
                }
                icon={
                  <IconSwap
                    active={canAccessPrivate && inWatchlist}
                    className="h-3.5 w-3.5"
                    onIcon={<Star className="h-3.5 w-3.5 fill-current" />}
                    offIcon={<Star className="h-3.5 w-3.5" />}
                  />
                }
              >
                {canAccessPrivate && inWatchlist ? "已加入自选" : "加入自选"}
              </Button>
            </div>
          </div>
        </div>

        {/* 周期切换 + 指标/画线/历史回放 */}
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 border-t border-line/70 px-2.5 py-1">
          <div
            role="tablist"
            aria-label="K 线周期切换"
            className="flex min-w-0 items-center gap-0.5 overflow-x-auto"
          >
            {INTERVAL_OPTIONS.map((opt) => {
              const active = interval === opt.id;
              const fourHourBlocked = opt.id === "4h" && marketCode === "HK";
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  disabled={fourHourBlocked}
                  aria-disabled={fourHourBlocked}
                  title={
                    fourHourBlocked
                      ? "港股午休使 4 小时桶跨段，当前没有真实的 4 小时闭合 K 线"
                      : opt.id === "4h" && marketCode === "CN"
                        ? "A股每日连续交易 4 小时，4 小时线等于当日全天一根"
                        : undefined
                  }
                  onClick={() => {
                    if (!fourHourBlocked) handleIntervalChange(opt.id);
                  }}
                  className={clsx(
                    "-mb-px whitespace-nowrap border-b-2 px-2 py-1 text-label font-medium transition-colors duration-fast",
                    fourHourBlocked
                      ? "cursor-not-allowed border-transparent text-mutedSoft opacity-60"
                      : "pressable",
                    active
                      ? "border-accent text-accentStrong"
                      : "border-transparent text-inkSoft hover:text-ink",
                  )}
                >
                  {opt.label}
                </button>
              );
            })}
            {interval === "4h" && marketCode === "CN" ? (
              <span className="ml-1 hidden text-nano text-muted xl:inline">
                A股 4 小时 = 当日全天一根
              </span>
            ) : null}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              aria-expanded={indicatorPanelOpen}
              onClick={() => {
                setIndicatorPanelOpen((v) => !v);
                if (!indicatorPanelOpen) setDrawPanelOpen(false);
              }}
              className={clsx(
                "pressable inline-flex items-center gap-1 rounded-control border px-2 py-1 text-nano font-medium",
                indicatorPanelOpen || selectedIndicatorRef
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid text-inkSoft hover:text-ink",
              )}
            >
              <BarChart3 className="h-3.5 w-3.5" aria-hidden />
              指标
              <ChevronDown
                className={clsx("h-3 w-3 transition-transform duration-fast", indicatorPanelOpen && "rotate-180")}
                aria-hidden
              />
            </button>
            <button
              type="button"
              aria-expanded={drawPanelOpen}
              onClick={() => {
                setDrawPanelOpen((v) => !v);
                if (!drawPanelOpen) setIndicatorPanelOpen(false);
              }}
              className={clsx(
                "pressable inline-flex items-center gap-1 rounded-control border px-2 py-1 text-nano font-medium",
                drawPanelOpen
                  ? "border-accent/45 bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid text-inkSoft hover:text-ink",
              )}
            >
              <PencilRuler className="h-3.5 w-3.5" aria-hidden />
              画线
              <ChevronDown
                className={clsx("h-3 w-3 transition-transform duration-fast", drawPanelOpen && "rotate-180")}
                aria-hidden
              />
            </button>
            <button
              type="button"
              onClick={() => {
                if (isReplayActive) {
                  exitReplay();
                } else {
                  enterReplay();
                }
              }}
              disabled={!matchedAnalysis || (!isReplayActive && (matchedAnalysis?.replay.total_bars ?? 0) < 15)}
              aria-pressed={isReplayActive}
              className={clsx(
                "pressable inline-flex items-center gap-1 rounded-control border px-2 py-1 text-nano font-medium disabled:opacity-55",
                isReplayActive
                  ? "border-caution/50 bg-cautionSoft text-caution"
                  : "border-line bg-panelSolid text-inkSoft hover:text-ink",
              )}
              title={isReplayActive ? "退出历史回放返回最新 K 线" : "进入零未来函数历史回放"}
            >
              <History className="h-3.5 w-3.5" aria-hidden />
              {isReplayActive ? "退出回放" : "历史回放"}
            </button>
          </div>
        </div>

        {/* 指标叠加面板 */}
        <Collapsible open={indicatorPanelOpen}>
          <div className="space-y-1.5 border-t border-line/60 bg-panelAlt/40 px-2.5 py-2">
            {/* 标准技术指标真实开关：主图（MA/EMA/BOLL）+ 副图（成交量/MACD/RSI/KDJ/ATR） */}
            <div className="flex flex-wrap items-center gap-1.5 text-nano">
              <span className="font-medium text-inkSoft">主图指标</span>
              {(
                [
                  { id: "ma", label: "MA 均线" },
                  { id: "ema", label: "EMA" },
                  { id: "boll", label: "BOLL 布林带" },
                ] as const
              ).map((item) => {
                const on = mainOverlays[item.id];
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-indicator-toggle={`main:${item.id}`}
                    aria-pressed={on}
                    onClick={() => toggleMainOverlay(item.id)}
                    className={clsx(
                      "pressable rounded-pill border px-2 py-0.5 font-medium",
                      on
                        ? "border-accent/45 bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                  >
                    {item.label}
                  </button>
                );
              })}
              <span className="mx-1 h-3.5 w-px bg-line" aria-hidden />
              <span className="font-medium text-inkSoft">副图指标</span>
              {(
                [
                  { id: "volume", label: "成交量" },
                  { id: "macd", label: "MACD" },
                  { id: "rsi", label: "RSI" },
                  { id: "kdj", label: "KDJ" },
                  { id: "atr", label: "ATR" },
                ] as const
              ).map((item) => {
                const on = chartSubPane === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-indicator-toggle={`sub:${item.id}`}
                    aria-pressed={on}
                    onClick={() => setChartSubPane(item.id)}
                    className={clsx(
                      "pressable rounded-pill border px-2 py-0.5 font-medium",
                      on
                        ? "border-accent/45 bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 text-nano font-medium text-inkSoft">
                <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                叠加趋势指标
              </span>
              <select
                aria-label="选择要叠加到 K 线的趋势指标"
                value={selectedIndicatorRef}
                onChange={(e) => setSelectedIndicatorRef(e.target.value)}
                className="h-7 min-w-0 max-w-full flex-1 rounded-control border border-lineStrong bg-panelSolid px-2 text-nano text-ink outline-none focus:border-accent sm:max-w-[300px] sm:flex-none"
              >
                <option value="">不叠加额外指标（仅走势结构 + 均线 + MACD）</option>
                <optgroup label="内置常用指标">
                  {indicatorOptions.map((ind) => (
                    <option key={ind.id} value={`tpl:${ind.id}`}>
                      {ind.name_zh}
                    </option>
                  ))}
                </optgroup>
                {customIndicators.length > 0 ? (
                  <optgroup label="我保存的自定义指标">
                    {customIndicators.map((src) => (
                      <option key={src.id} value={`src:${src.id}`}>
                        {src.name_zh}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
              </select>
              {indicatorLibQuery.isLoading ? (
                <Badge tone="neutral">读取指标目录中…</Badge>
              ) : indicatorLibQuery.isError ? (
                <Badge tone="negative">指标目录读取失败</Badge>
              ) : indicatorOptions.length === 0 ? (
                <Badge tone="caution">暂无可用内置指标</Badge>
              ) : null}
              {selectedIndicatorRef ? (
                <button
                  type="button"
                  onClick={() => setSelectedIndicatorRef("")}
                  className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano text-muted hover:text-ink"
                >
                  清除指标
                </button>
              ) : null}
              {indicatorOverlayQuery.isFetching ? (
                <Badge tone="neutral">计算指标中…</Badge>
              ) : indicatorOverlayQuery.data ? (
                <Badge tone="accent">
                  已叠：{indicatorOverlayQuery.data.name_zh}（历史点位{" "}
                  {indicatorOverlayQuery.data.signals.length}）
                </Badge>
              ) : null}
              <InfoTip text="叠加指标来自引擎指标库（/api/engine/*），点位为历史回溯预览；圆点为指标预览信号，与已入账策略信号严格分色。" />
            </div>
            {indicatorOverlayQuery.isError ? (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-negative/30 bg-negativeSoft/70 px-2 py-1 text-nano text-inkSoft"
              >
                <span>
                  指标叠加失败：
                  {(indicatorOverlayQuery.error as Error)?.message || "后端未返回可用结果"}。
                  主图不会保留旧指标曲线。
                </span>
                <button
                  type="button"
                  onClick={() => void indicatorOverlayQuery.refetch()}
                  className="pressable rounded-pill border border-negative/30 bg-panelSolid px-2 py-0.5 font-medium text-negative hover:bg-panelAlt"
                >
                  重试计算
                </button>
              </div>
            ) : null}
            <div className="flex flex-wrap items-center gap-1.5 text-nano">
              {canAccessPrivate ? (
                <>
                  <button
                    type="button"
                    aria-pressed={showLedgerSignals}
                    onClick={() => setShowLedgerSignals((v) => !v)}
                    className={clsx(
                      "pressable inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 font-medium",
                      showLedgerSignals
                        ? "border-positive/45 bg-positiveSoft/70 text-positive"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                    title="在 K 线上标注该标的已入账的正式或影子策略买卖点，与指标预览点位分色区分"
                  >
                    策略账本信号
                    {symbolLedgerSignalsQuery.data ? ` (${symbolLedgerSignalsQuery.data.items.length})` : ""}
                  </button>
                  {(symbolLedgerSignalsQuery.data?.items.length || 0) > 0 ? (
                    <a href="/signals?tab=formal" className="pressable text-accent hover:underline">
                      查看信号账本 →
                    </a>
                  ) : null}
                </>
              ) : (
                <span className="text-muted">访客可叠加指标预览；策略账本信号需登录</span>
              )}
            </div>
          </div>
        </Collapsible>

        {/* 画线（缠论图层与成笔口径）面板 */}
        <Collapsible open={drawPanelOpen}>
          <div className="space-y-1.5 border-t border-line/60 bg-panelAlt/40 px-2.5 py-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-nano font-medium text-inkSoft">成笔口径</span>
              {PRESET_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={preset === opt.id}
                  title={opt.hint}
                  onClick={() => setPreset(opt.id as ChanlunPreset)}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 text-nano font-medium",
                    preset === opt.id
                      ? "border-accent/45 bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  {opt.label}
                </button>
              ))}
              <span className="mx-1 h-3.5 w-px bg-line" aria-hidden />
              <button
                type="button"
                aria-pressed={maFilter}
                onClick={() => setMaFilter((v) => !v)}
                title="开启后不隐藏逆势买卖点，仅对低于 MA60 的买点或高于 MA60 的卖点附加逆势风险标签"
                className={clsx(
                  "pressable rounded-pill border px-2 py-0.5 text-nano font-medium",
                  maFilter
                    ? "border-caution/45 bg-cautionSoft text-caution"
                    : "border-line bg-panelSolid text-muted hover:text-ink",
                )}
              >
                MA60 逆势标注
              </button>
              <button
                type="button"
                aria-pressed={linkedMtf}
                onClick={() => {
                  setLinkedMtf((v) => !v);
                  setLinkedCrosshairTime(null);
                }}
                title="开启 1d / 4h / 1h 双周期因果联动十字准星对比"
                className={clsx(
                  "pressable inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-nano font-medium",
                  linkedMtf
                    ? "border-accent/45 bg-accentSoft text-accentStrong"
                    : "border-line bg-panelSolid text-muted hover:text-ink",
                )}
              >
                <Link2 className="h-3 w-3" aria-hidden />
                MTF 联动（{companionSpec.label}）
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-1">
              <Layers className="mr-0.5 h-3.5 w-3.5 text-muted" aria-hidden />
              {LAYER_META.map((layer) => {
                const on = layers[layer.key];
                return (
                  <button
                    key={layer.key}
                    type="button"
                    title={layer.hint}
                    aria-pressed={on}
                    onClick={() => toggleLayer(layer.key)}
                    className={clsx(
                      "pressable rounded-pill border px-2 py-0.5 text-nano font-medium",
                      on
                        ? "border-accent/40 bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                  >
                    {layer.label}
                  </button>
                );
              })}
            </div>
            {matchedAnalysis ? (
              <p className="num text-nano text-muted">
                确认笔 {confirmedStrokeCount} · 中枢 {matchedAnalysis.chanlun.zhongshu.length} · 信号{" "}
                {matchedAnalysis.chanlun.signals.length} · 分型 {matchedAnalysis.chanlun.fractals.length}
              </p>
            ) : null}
          </div>
        </Collapsible>

        {/* 主图 + 成交量 */}
        <div className={clsx("px-2 pb-2 pt-1.5 transition-opacity duration-fast", refreshing && "opacity-80")}>
          {error ? (
            <ErrorBlock
              title="趋势结构计算失败"
              message={error}
              onRetry={() => loadAnalysis({ forceRefresh: true })}
            />
          ) : matchedAnalysis ? (
            <div className="min-w-0">
              <ChanlunChart
                bars={matchedAnalysis.chanlun.bars}
                symbol={matchedAnalysis.canonical_symbol}
                ghostFutureBars={replaySafe?.ghost_future_bars || []}
                fractals={matchedAnalysis.chanlun.fractals}
                strokes={matchedAnalysis.chanlun.strokes}
                segments={matchedAnalysis.chanlun.segments}
                zhongshu={matchedAnalysis.chanlun.zhongshu}
                signals={matchedAnalysis.chanlun.signals}
                pending={matchedAnalysis.chanlun.pending || []}
                plan={planSafe ?? PLAN_FALLBACK}
                layers={layers}
                mainOverlays={mainOverlays}
                subPaneMode={chartSubPane}
                onSubPaneModeChange={setChartSubPane}
                currency={ccy}
                intervalLabel={matchedAnalysis.interval_label}
                isIntraday={
                  matchedAnalysis.effective_interval === "60m" ||
                  matchedAnalysis.effective_interval === "4h" ||
                  matchedAnalysis.effective_interval === "240m"
                }
                replayMode={isReplayActive}
                replayCutoffLabel={replaySafe?.cutoff_label || null}
                linkedCrosshairTime={linkedMtf ? linkedCrosshairTime : null}
                onCrosshairTimeChange={linkedMtf ? setLinkedCrosshairTime : undefined}
                indicatorOverlay={selectedIndicatorRef ? indicatorOverlayQuery.data || null : null}
                ledgerSignals={
                  canAccessPrivate && showLedgerSignals ? symbolLedgerSignalsQuery.data?.items || [] : []
                }
                priceLines={priceLines}
                height={226}
                subHeight={106}
              />

              {matchedAnalysis.degraded_interval_note ? (
                <p className="mt-1 rounded-control border border-caution/40 bg-cautionSoft/40 px-2 py-1 text-nano text-ink">
                  {matchedAnalysis.degraded_interval_note}
                </p>
              ) : null}

              {linkedMtf ? (
                <div className="mt-1.5 rounded-subcard border border-accent/30 bg-panelAlt/40 p-2">
                  <div className="mb-1 flex items-center justify-between text-nano">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-accentStrong">
                      <Link2 className="h-3.5 w-3.5" aria-hidden />
                      联动次周期（{companionSpec.label} · {companionSpec.id}）因果十字准星对齐
                    </span>
                    <span className="text-muted">仅对齐已闭合 K 线，杜绝高周期前视</span>
                  </div>
                  {linkedMtfQuery.isLoading ? (
                    <LoadingBlock label={`正在同步 ${sym} ${companionSpec.label} 结构…`} rows={2} />
                  ) : matchedLinkedAnalysis ? (
                    <ChanlunChart
                      bars={matchedLinkedAnalysis.chanlun.bars}
                      symbol={matchedLinkedAnalysis.canonical_symbol}
                      fractals={matchedLinkedAnalysis.chanlun.fractals}
                      strokes={matchedLinkedAnalysis.chanlun.strokes}
                      segments={matchedLinkedAnalysis.chanlun.segments}
                      zhongshu={matchedLinkedAnalysis.chanlun.zhongshu}
                      signals={matchedLinkedAnalysis.chanlun.signals}
                      pending={matchedLinkedAnalysis.chanlun.pending || []}
                      plan={matchedLinkedAnalysis.plan}
                      layers={layers}
                      currency={ccy}
                      intervalLabel={matchedLinkedAnalysis.interval_label}
                      isIntraday={
                        matchedLinkedAnalysis.effective_interval === "60m" ||
                        matchedLinkedAnalysis.effective_interval === "4h" ||
                        matchedLinkedAnalysis.effective_interval === "240m"
                      }
                      replayMode={isReplayActive}
                      linkedCrosshairTime={linkedCrosshairTime}
                      onCrosshairTimeChange={setLinkedCrosshairTime}
                      height={170}
                      subHeight={78}
                      showMaRow={false}
                    />
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : (
            <div className="min-h-[442px]">
              <LoadingBlock
                label={
                  error
                    ? "趋势结构计算失败"
                    : loading
                      ? `正在计算 ${sym} 的 K 线与成交量…`
                      : "正在同步 K 线…"
                }
                rows={5}
              />
            </div>
          )}
        </div>
      </section>

      {/* 交易信号 / 指标详情 / 历史复盘 */}
      <section
        data-design-region="交易信号"
        className="glass-card flex min-h-[168px] flex-1 flex-col overflow-hidden"
      >
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-2">
          <div role="tablist" aria-label="信号与复盘" className="flex items-center gap-0.5">
            {BOTTOM_TABS.map((tab) => {
              const active = bottomTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setBottomTab(tab.id)}
                  className={clsx(
                    "pressable -mb-px whitespace-nowrap border-b-2 px-2.5 py-1.5 text-label font-medium transition-colors duration-fast",
                    active
                      ? "border-accent text-accentStrong"
                      : "border-transparent text-inkSoft hover:text-ink",
                  )}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
          <div className="flex items-center gap-1">
            {matchedAnalysis ? (
              <span className="num hidden text-nano text-muted sm:inline">
                {matchedAnalysis.interval_label} · {momentum.barsCount} 根 K 线
              </span>
            ) : null}
            <QualityBadge quality={quality?.quality_status} asOf={quality?.fetched_at} />
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {!matchedAnalysis ? (
            bottomTab === "signals" ? (
              <EmptyBlock title="正在同步买卖点" description="K 线加载完成后自动填充信号清单。" />
            ) : (
              <LoadingBlock label="正在准备分析数据…" rows={3} />
            )
          ) : bottomTab === "signals" ? (
            <TrendSignalTable tw={tw} />
          ) : bottomTab === "indicator" ? (
            <TrendIndicatorDetail tw={tw} />
          ) : (
            <TrendReplayPanel tw={tw} />
          )}
        </div>
      </section>
    </div>
  );
}
