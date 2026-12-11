"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { ArrowUpRight, Square, Star } from "lucide-react";
import { fetchBars, type ScreenerAnalysisCoverage } from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import {
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  Sparkline,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPct,
  formatDateTime,
  inferCurrencyFromSymbol,
  type PillTone,
} from "@/components/ui";
import { MotionTabs } from "@/components/motion";
import { PAGE_SIZES, type ScreenerTab, type ScreenerData } from "./useScreenerData";
import { ScoreBadge, ScoreText, SortableTh } from "./ScreenerComponents";
import {
  analysisStatusLabelZh,
  financialCoverageDisplay,
  nextEarningsLabelZh,
  peTtmStatusLabelZh,
  scanStageLabel,
  statusLabelZh,
  type ScreenerScanProgress,
} from "./screenerHelpers";

/** 结果行迷你走势：只对当前页标的请求真实日线，缺失时留空而不是画假线。 */
function useSparkBars(symbols: string[]) {
  const key = symbols.join(",");
  const res = useResource<Record<string, number[]>>({
    queryKey: ["screener", "spark", key],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        symbols.map(async (sym) => {
          try {
            const bars = await fetchBars(sym, "1mo", "1d", { signal });
            const closes = (Array.isArray(bars) ? bars : [])
              .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null))
              .filter((v): v is number => v !== null);
            return [sym, closes] as const;
          } catch {
            return [sym, [] as number[]] as const;
          }
        }),
      );
      return Object.fromEntries(entries) as Record<string, number[]>;
    },
    freshness: "slow",
    enabled: symbols.length > 0,
  });
  return res.data || {};
}

/** 390px 等窄屏没有右预览列：点击结果行直接进入个股独立详情页。 */
function useIsCompactViewport(): boolean {
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 767px)");
    const apply = () => setCompact(mq.matches);
    apply();
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, []);
  return compact;
}

function qualityTone(quality: string | null | undefined): PillTone {
  if (quality === "REALTIME") return "positive";
  if (quality === "DELAYED") return "caution";
  return "neutral";
}

function StatTile({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={clsx("min-w-0 bg-panel px-3 py-1.5", className)}>
      <div className="truncate text-nano text-muted">{label}</div>
      <div className="mt-0.5 flex min-w-0 items-baseline gap-1 text-[19px] font-semibold leading-7 tracking-tight text-ink">
        {children}
      </div>
    </div>
  );
}

function BackgroundScanProgress({
  progress,
  onCancel,
}: {
  progress: ScreenerScanProgress;
  onCancel: () => Promise<void>;
}) {
  const total = Math.max(1, progress.total);
  const done = Math.max(0, Math.min(progress.done, total));
  const pct = Math.min(100, Math.round((done / total) * 100));
  return (
    <div
      className="mx-4 mt-2 rounded-subcard border border-accent/25 bg-accent/6 px-3 py-2"
      aria-live="polite"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-micro font-semibold text-ink">{scanStageLabel(progress.stage)}</div>
          <div className="mt-0.5 text-nano text-muted">
            全池扫描在后台运行，可离开本页；当前进度
            <span className="num ml-1 font-semibold text-inkSoft">
              {done} / {total}（{pct}%）
            </span>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void onCancel()}
          className="pressable inline-flex h-7 shrink-0 items-center gap-1 rounded-control border border-line bg-panelSolid px-2 text-nano font-medium text-inkSoft hover:border-negative/40 hover:text-negative"
        >
          <Square className="h-3 w-3 fill-current" aria-hidden />
          停止扫描
        </button>
      </div>
      <div
        role="progressbar"
        aria-label="股票池后台扫描进度"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="mt-1.5 h-1.5 overflow-hidden rounded-pill bg-line"
      >
        <div
          className="h-full rounded-pill bg-accent transition-[width] duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

function pageList(page: number, total: number): (number | "gap")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const out: (number | "gap")[] = [];
  const push = (v: number | "gap") => out.push(v);
  push(1);
  if (page > 3) push("gap");
  for (let p = Math.max(2, page - 1); p <= Math.min(total - 1, page + 1); p += 1) push(p);
  if (page < total - 2) push("gap");
  push(total);
  return out;
}

function AnalysisCoverageSummary({
  coverage,
}: {
  coverage: ScreenerAnalysisCoverage;
}) {
  const gapEntries = Object.entries(coverage.gap_counts || {})
    .filter(([, count]) => count > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);
  const total = coverage.total_evaluated ?? 0;
  const complete = coverage.complete_count ?? 0;
  const partial = coverage.partial_count ?? 0;

  return (
    <div
      aria-label="分析完整度摘要"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line bg-panelAlt px-4 py-1.5 text-nano text-muted"
      title={coverage.definition_zh}
    >
      <span className="font-medium text-inkSoft">分析完整度</span>
      <span>
        完整 <span className="num font-semibold text-positive">{complete}</span>
        <span className="num"> / {total}</span>
      </span>
      <span>
        部分 <span className="num font-semibold text-caution">{partial}</span>
      </span>
      <span>
        财务完整 <span className="num font-semibold text-inkSoft">{coverage.financial_complete_count ?? 0}</span>
      </span>
      <span>
        财务部分 <span className="num font-semibold text-inkSoft">{coverage.financial_partial_count ?? 0}</span>
      </span>
      <span>
        财务不适用 <span className="num font-semibold text-inkSoft">{coverage.financial_na_count ?? 0}</span>
      </span>
      {gapEntries.length > 0 ? (
        <span className="flex min-w-0 items-center gap-1 overflow-hidden">
          <span className="shrink-0">主要缺口</span>
          {gapEntries.map(([key, count]) => (
            <span key={key} className="shrink-0 rounded-pill bg-cautionSoft px-1.5 py-0.5 text-caution">
              {coverage.gap_labels_zh?.[key] || "适用输入"} <span className="num">{count}</span>
            </span>
          ))}
        </span>
      ) : null}
    </div>
  );
}

/**
 * 中栏「筛选结果」：真实命中统计 + 可排序结果表 + 分页。
 * 列只放后端真实返回的字段（代码/名称/最新价/涨跌幅/综合评分/交易时机/风险），
 * 后端没有「量价形态」字段，因此不显示该列，也不伪造形态名称。
 */
export function ScreenerResultsPanel({ data, className }: { data: ScreenerData; className?: string }) {
  const {
    result,
    busy,
    scanProgress,
    cancelScan,
    stats,
    analysisCoverage,
    excludedRows,
    activePoolLabel,
    form,
    applied,
    toggleColumnSort,
    pagedItems,
    tabItems,
    tab,
    setTab,
    watchCount,
    page,
    setPage,
    totalPages,
    pageSize,
    setPageSize,
    watchSet,
    watchlistError,
    watchBusySym,
    toggleWatch,
    canAccessPrivate,
    selectedSymbol,
    setSelectedSymbol,
    setPanelOpen,
    setAdvancedOpen,
    nearMisses,
    applyPreset,
  } = data;

  const router = useRouter();
  const compact = useIsCompactViewport();
  const openItem = (symbol: string) => {
    if (compact) {
      router.push(`/stock/${encodeURIComponent(symbol)}`);
      return;
    }
    setSelectedSymbol(symbol);
  };

  const symbols = useMemo(() => pagedItems.map((item) => item.symbol.toUpperCase()), [pagedItems]);
  const sparkBars = useSparkBars(symbols);

  const activeSortLabel =
    applied.sort_by === "composite_score"
      ? "综合评分"
      : applied.sort_by === "timing_score"
        ? "交易时机"
        : applied.sort_by === "risk_score"
          ? "风险评分"
          : applied.sort_by === "change_percent"
            ? "涨跌幅"
            : applied.sort_by === "price"
              ? "最新价"
              : "综合评分";

  const shownFrom = tabItems.length === 0 ? 0 : (page - 1) * pageSize + 1;
  const shownTo = Math.min(tabItems.length, page * pageSize);

  return (
    <section
      data-design-region="筛选结果"
      aria-label="筛选结果"
      className={clsx("glass-card flex min-w-0 flex-col", className)}
    >
      <div className="flex flex-wrap items-start justify-between gap-2 px-4 pt-3">
        <div className="min-w-0">
          <h2 className="text-lead font-semibold tracking-tight text-ink">筛选结果</h2>
          <p className="mt-0.5 truncate text-nano text-muted" title={`当前标的池「${activePoolLabel}」`}>
            {activePoolLabel} · 按{activeSortLabel}
            {applied.sort_desc ? "降序" : "升序"}
            {result.state === "ready" ? ` · ${formatDateTime(result.data.as_of) || "时间未知"}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {stats.quality.length > 0 ? (
            <Pill tone={qualityTone(stats.quality[0])} title="结果行行情质量（来自后端行情状态）">
              {stats.quality[0] === "REALTIME"
                ? "实时行情"
                : stats.quality[0] === "DELAYED"
                  ? "延迟行情"
                  : stats.quality[0] === "EOD"
                    ? "收盘快照"
                    : "行情未标注"}
            </Pill>
          ) : null}
          <Pill tone="neutral">
            扫描 <span className="num">{stats.totalScanned ?? "不可用"}</span> 只
          </Pill>
        </div>
      </div>

      <div className="mt-2.5 grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
        <StatTile label="符合标的">
          <span className="num">{stats.matched}</span>
          <span className="text-micro font-normal text-muted">只</span>
        </StatTile>
        <StatTile label="平均涨跌幅">
          <DeltaText value={stats.avgChange} />
        </StatTile>
        <StatTile label="平均综合评分">
          {stats.avgComposite === null ? (
            <span className="text-micro font-normal text-muted">不可用</span>
          ) : (
            <span className="num">{fmtNumber(stats.avgComposite, 1)}</span>
          )}
        </StatTile>
        <StatTile label="未命中原因">
          {excludedRows.length === 0 ? (
            <span className="text-micro font-normal text-muted">无（全部通过）</span>
          ) : (
            <span className="flex min-w-0 items-center gap-1 text-micro font-normal">
              <span className="truncate rounded bg-cautionSoft px-1.5 py-0.5 text-caution">
                {excludedRows[0].label} <span className="num">{excludedRows[0].count}</span>
              </span>
              {excludedRows.length > 1 ? (
                <span className="shrink-0 text-nano text-muted">+{excludedRows.length - 1} 类</span>
              ) : null}
            </span>
          )}
        </StatTile>
      </div>

      {scanProgress ? (
        <BackgroundScanProgress progress={scanProgress} onCancel={cancelScan} />
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-1">
        <MotionTabs<ScreenerTab>
          variant="underline"
          size="xs"
          ariaLabel="筛选结果视图"
          items={[
            { id: "filtered", label: "筛选结果" },
            { id: "watch", label: "自选观察", badge: watchCount },
          ]}
          value={tab}
          onChange={setTab}
        />
        <span className="text-micro text-muted">
          共 <span className="num font-semibold text-inkSoft">{tabItems.length}</span> 只
        </span>
      </div>

      {watchlistError ? (
        <div className="px-4 pt-2">
          <Notice tone="warn" title="个人自选状态读取失败">
            <span className="text-micro">
              {watchlistError}「自选观察」的数量和星标目前不可作为真实结果；筛选行情本身不受影响。
            </span>
          </Notice>
        </div>
      ) : null}

      {!scanProgress && (result.state === "idle" || result.state === "loading") ? (
        <LoadingBlock label={`正在扫描${activePoolLabel}的行情与三维评分…`} rows={6} />
      ) : null}

      {result.state === "error" ? (
        <ErrorBlock
          title="筛选失败"
          message={`${result.error}${result.code ? `（${result.code}）` : ""}。此时「0 个结果」不代表没有符合条件的标的。`}
          retrying={busy}
          onRetry={data.refresh}
        />
      ) : null}

      {result.state === "ready" ? (
        <div className={clsx("transition-opacity duration-fast", busy && "opacity-60")}>
          {analysisCoverage ? (
            <AnalysisCoverageSummary coverage={analysisCoverage} />
          ) : null}
          {result.data.status === "PARTIAL" &&
          !(form.pool === "watchlist:all" && !canAccessPrivate) &&
          (stats.failed ?? 0) > 0 ? (
            <div className="px-4 pt-2">
              <Notice tone="warn" title={`${stats.failed} 只标的评分失败，未纳入本次筛选`}>
                <span className="num text-micro text-inkSoft">
                  {(result.data.errors || []).slice(0, 8).map((e) => e.symbol).join("、")}
                </span>
              </Notice>
            </div>
          ) : null}

          {tabItems.length === 0 ? (
            <EmptyBlock
              title={tab === "watch" ? "当前结果里还没有自选标的" : "没有标的满足当前筛选门槛"}
              description={
                tab === "watch"
                  ? "把结果行左侧的星标点亮即可加入自选；访客需要登录后才能保存个人自选。"
                  : "当前门槛较严格，可点击「查看全部标的」瞬时展开完整评分榜，再逐步收紧条件。"
              }
              action={
                tab === "watch" ? (
                  <button
                    type="button"
                    onClick={() => setTab("filtered")}
                    className="pressable text-micro font-semibold text-accentStrong hover:underline"
                  >
                    返回筛选结果
                  </button>
                ) : (
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        applyPreset({
                          ...applied,
                          min_investment_score: "",
                          min_timing_score: "",
                          max_risk_score: "",
                          min_composite_score: "",
                          max_pe: "",
                        })
                      }
                      className="pressable rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-micro font-semibold text-accentStrong"
                    >
                      查看全部标的（清除门槛）
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setPanelOpen(true);
                        setAdvancedOpen(true);
                      }}
                      className="pressable rounded-control border border-line bg-panelSolid px-3 py-1.5 text-micro font-semibold text-inkSoft"
                    >
                      调整筛选条件
                    </button>
                  </div>
                )
              }
            />
          ) : (
            <div className="w-full max-w-full overflow-x-auto [--qp-down-rgb:176_32_56] [--qp-up-rgb:12_98_60] dark:[--qp-down-rgb:246_102_120] dark:[--qp-up-rgb:44_212_136]">
              <table className="w-full border-collapse text-body [&_td]:px-1.5 [&_td]:py-0.5 [&_th]:px-1.5 [&_th]:py-1.5 [&_th]:text-inkSoft">
                <thead>
                  <tr>
                    <Th className="w-7 px-1.5 text-center">
                      <span className="sr-only">自选</span>
                    </Th>
                    <Th align="left" className="px-1.5">
                      标的
                    </Th>
                    <Th className="w-[50px] px-1.5">
                      <span className="sr-only">近一月走势</span>
                    </Th>
                    <SortableTh
                      label="最新价"
                      col="price"
                      activeCol={applied.sort_by}
                      desc={applied.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="涨跌幅"
                      col="change_percent"
                      activeCol={applied.sort_by}
                      desc={applied.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="综合评分"
                      col="composite_score"
                      activeCol={applied.sort_by}
                      desc={applied.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <Th align="left" className="min-w-[118px] px-1.5">
                      <span title="适用财务输入的覆盖度与整体分析是否完整">分析完整度</span>
                    </Th>
                    <SortableTh
                      label="交易时机"
                      col="timing_score"
                      activeCol={applied.sort_by}
                      desc={applied.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="风险"
                      col="risk_score"
                      activeCol={applied.sort_by}
                      desc={applied.sort_desc}
                      onToggle={toggleColumnSort}
                      title="风险评分越高代表波动与回撤风险越大"
                    />
                  </tr>
                </thead>
                <tbody>
                  {pagedItems.map((item) => {
                    const key = item.symbol.toUpperCase();
                    const selected = selectedSymbol?.toUpperCase() === key;
                    const inWatch = watchSet.has(key);
                    const unavailable = item.score_status === "UNAVAILABLE";
                    const ccy = item.currency || inferCurrencyFromSymbol(item.symbol);
                    const spark = sparkBars[key] || [];
                    const coverageDisplay = financialCoverageDisplay(item);
                    const analysisComplete = item.analysis_status === "COMPLETE";
                    const analysisTitle = [
                      `${analysisStatusLabelZh(item)}：${item.analysis_status_reason_zh || "后端未返回原因"}`,
                      coverageDisplay.detail,
                      item.investment_unavailable_input_labels_zh?.length
                        ? `财务缺失：${item.investment_unavailable_input_labels_zh.join("、")}`
                        : "",
                      item.not_applicable_input_labels_zh?.length
                        ? `财务不适用：${item.not_applicable_input_labels_zh.join("、")}`
                        : "",
                      item.risk_unavailable_input_labels_zh?.length
                        ? `风险缺失：${item.risk_unavailable_input_labels_zh.join("、")}`
                        : "",
                      `PE：${peTtmStatusLabelZh(item)}`,
                      `财报日期：${nextEarningsLabelZh(item)}`,
                    ]
                      .filter(Boolean)
                      .join("；");
                    return (
                      <tr
                        key={item.symbol}
                        onClick={() => openItem(item.symbol)}
                        className={clsx(
                          "group/row cursor-pointer border-b border-line transition-colors duration-fast",
                          selected ? "bg-accentSoft" : "hover:bg-panelAlt",
                        )}
                      >
                        <Td className="px-1.5 text-center">
                          <button
                            type="button"
                            disabled={watchBusySym === key}
                            onClick={(e) => {
                              e.stopPropagation();
                              void toggleWatch(item.symbol);
                            }}
                            aria-pressed={inWatch}
                            aria-label={
                              inWatch
                                ? `从自选移除 ${item.symbol}`
                                : `将 ${item.symbol} 加入自选`
                            }
                            title={
                              inWatch
                                ? "已在自选（点击移除）"
                                : canAccessPrivate
                                  ? "加入个人自选"
                                  : "加入本地浏览器自选"
                            }
                            className={clsx(
                              "pressable inline-flex h-6 w-6 items-center justify-center rounded-full disabled:opacity-45",
                              inWatch ? "text-caution" : "text-mutedSoft hover:text-caution",
                            )}
                          >
                            <Star className={clsx("h-3.5 w-3.5", inWatch && "fill-current")} aria-hidden />
                          </button>
                        </Td>
                        <Td className="relative min-w-[112px] px-1.5 pr-6">
                          <div className="flex min-w-0 items-center gap-1">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                openItem(item.symbol);
                              }}
                              aria-pressed={selected}
                              title="点击在右侧查看标的预览"
                              className="min-w-0 text-left"
                            >
                              <span className="num block truncate text-label font-semibold text-ink">
                                {item.symbol}
                              </span>
                              <span className="block max-w-[10rem] truncate text-nano text-inkSoft">
                                {item.name || "名称不可用"}
                              </span>
                            </button>
                            <Link
                              href={`/stock/${encodeURIComponent(item.symbol)}`}
                              onClick={(e) => e.stopPropagation()}
                              aria-label={`打开 ${item.symbol} 个股详情`}
                              title="打开个股详情页"
                              className="pressable absolute right-1 top-1/2 inline-flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded-control text-mutedSoft opacity-0 transition-opacity duration-fast hover:bg-panelAlt hover:text-accentStrong focus-visible:opacity-100 group-hover/row:opacity-100"
                            >
                              <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                            </Link>
                          </div>
                        </Td>
                        <Td className="px-1.5">
                          {spark.length >= 2 ? (
                            <Sparkline data={spark.slice(-22)} width={56} height={20} className="h-5 w-14" />
                          ) : (
                            <span className="text-nano text-muted" title="该标的近一月日线暂不可用">
                              —
                            </span>
                          )}
                        </Td>
                        <Td align="right" className="px-1.5">
                          {item.price && item.price > 0 ? (
                            <span className="num text-label font-medium text-ink" title={`行情质量：${item.price_quality || "未标注"}`}>
                              {fmtMoney(item.price, 2, ccy)}
                            </span>
                          ) : (
                            <span className="text-micro text-muted">不可用</span>
                          )}
                        </Td>
                        <Td align="right" className="px-1.5">
                          {item.price && item.price > 0 ? (
                            <DeltaText value={item.change_percent} />
                          ) : (
                            <span className="text-micro text-muted">不可用</span>
                          )}
                        </Td>
                        <Td align="right" className="px-1.5">
                          <ScoreBadge value={item.composite_score} unavailable={unavailable} />
                        </Td>
                        <Td align="left" className="px-1.5">
                          <div className="min-w-[112px]" title={analysisTitle}>
                            <span
                              className={clsx(
                                "flex items-center gap-1 text-nano font-semibold",
                                analysisComplete ? "text-positive" : "text-caution",
                              )}
                            >
                              <span
                                aria-hidden
                                className={clsx(
                                  "h-1.5 w-1.5 shrink-0 rounded-full",
                                  analysisComplete ? "bg-positive" : "bg-caution",
                                )}
                              />
                              {analysisStatusLabelZh(item)}
                            </span>
                            <span
                              className={clsx(
                                "num mt-0.5 block whitespace-nowrap text-nano",
                                coverageDisplay.tone === "caution" ? "text-caution" : "text-muted",
                              )}
                            >
                              {coverageDisplay.summary}
                            </span>
                          </div>
                        </Td>
                        <Td align="right" className="px-1.5">
                          <ScoreText value={item.timing_score} unavailable={unavailable} />
                        </Td>
                        <Td align="right" className="px-1.5">
                          <ScoreText
                            value={item.risk_score}
                            unavailable={unavailable}
                            title="风险评分：越高代表波动、回撤与事件风险越大"
                          />
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {tabItems.length === 0 && tab === "filtered" && nearMisses.length > 0 ? (
            <div className="border-t border-line px-4 py-2.5">
              <div className="mb-1.5 text-micro font-semibold text-ink">
                最接近当前门槛的观察候选（差距最小 Top {nearMisses.length}）
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {nearMisses.slice(0, 4).map((nm) => (
                  <button
                    key={nm.symbol}
                    type="button"
                    onClick={() => openItem(nm.symbol)}
                    className="rounded-control border border-line bg-panelAlt/60 p-2 text-left hover:border-accent/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="num text-micro font-semibold text-ink">
                        {nm.symbol}{" "}
                        <span className="font-normal text-nano text-muted">{nm.name}</span>
                      </span>
                      <span className="num text-nano font-semibold text-accentStrong">
                        综合 {fmtNumber(nm.composite_score, 1)}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1 text-nano text-caution">
                      {(nm.miss_reasons || []).slice(0, 2).map((r: string, idx: number) => (
                        <span key={idx} className="rounded bg-cautionSoft/60 px-1.5 py-0.5">
                          {r}
                        </span>
                      ))}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2.5">
            <span className="text-micro text-muted">
              共 <span className="num font-semibold text-inkSoft">{tabItems.length}</span> 只
              {tabItems.length > 0 ? (
                <>
                  ，当前显示 <span className="num">{shownFrom}</span>-
                  <span className="num">{shownTo}</span> 只
                </>
              ) : null}
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage(Math.max(1, page - 1))}
                aria-label="上一页"
                className="qp-hit-44 pressable flex h-7 w-7 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft disabled:cursor-not-allowed disabled:opacity-40"
              >
                ‹
              </button>
              {pageList(page, totalPages).map((p, idx) =>
                p === "gap" ? (
                  <span key={`gap-${idx}`} className="px-0.5 text-micro text-muted">
                    …
                  </span>
                ) : (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setPage(p)}
                    aria-current={p === page ? "page" : undefined}
                    aria-label={`第 ${p} 页`}
                    className={clsx(
                      "pressable num flex h-7 min-w-[28px] items-center justify-center rounded-control border px-1.5 text-micro font-semibold",
                      p === page
                        ? "border-accent bg-accent text-onAccent"
                        : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                    )}
                  >
                    {p}
                  </button>
                ),
              )}
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage(Math.min(totalPages, page + 1))}
                aria-label="下一页"
                className="qp-hit-44 pressable flex h-7 w-7 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft disabled:cursor-not-allowed disabled:opacity-40"
              >
                ›
              </button>
              <label className="ml-1 flex items-center gap-1 text-micro text-muted">
                每页
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  aria-label="每页条数"
                  className="h-7 rounded-control border border-line bg-panelSolid px-1 text-micro text-ink"
                >
                  {PAGE_SIZES.map((size) => (
                    <option key={size} value={size}>
                      {size} 条
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          {result.data.score_note ? (
            <div className="flex flex-wrap items-center gap-x-1 border-t border-line px-4 py-1.5 text-nano text-muted">
              <span className="shrink-0 font-medium text-inkSoft">
                扫描口径 {statusLabelZh(result.data.coverage_status || result.data.status)} · 评分口径：
              </span>
              <span className="min-w-0 flex-1 truncate" title={result.data.score_note}>
                {result.data.score_note}
              </span>
              <button
                type="button"
                onClick={() => setPanelOpen(true)}
                className="pressable shrink-0 font-semibold text-accentStrong hover:underline xl:hidden"
              >
                调整筛选
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
