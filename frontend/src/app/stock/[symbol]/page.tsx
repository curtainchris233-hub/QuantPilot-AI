"use client";

/**
 * 03 统一个股研究 `/stock/[symbol]` (B04 / QPR-001 / QPR-002)
 *
 * 合并原 `/trend`（K线趋势）、`/predictions`（量化分析）、`/research`（AI研报）与 `/stock/[symbol]`：
 * - 标的身份严格以浏览器真实 pathname 解析（`useResolvedStockSymbol`），静态壳绝不以 NVDA 覆盖 SOXL；
 * - 五个页签对应 03-个股研究.png：走势 | 量化分析 | 财务 | 研报 | 历史信号；
 * - 加密货币在「财务」页签展示加密市场与波动指标，不渲染假企业财报。
 */

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ApiError, addWatchlistItem, fetchWatchlist, removeWatchlistItem } from "@/lib/api";
import {
  VISITOR_WATCHLIST_UPDATED_EVENT,
  readVisitorWatchlist,
  toggleVisitorWatchlistSymbol,
} from "@/lib/byokVault";
import { useViewer } from "@/lib/viewer";
import { useMarketSessions } from "@/lib/marketPulse";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { useResolvedStockSymbol } from "@/lib/symbolRoute";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import { Card, CardHeader, LoadingBlock, Notice, Pill, fmtMoney, fmtPct } from "@/components/ui";
import { useToast } from "@/components/motion";
import { StockHeader, type StockTab } from "@/features/stock/StockHeader";
import { StockChartCard, parseChartTabParam, type ChartTab } from "@/features/stock/StockChartCard";
import { StockScoreCard } from "@/features/stock/StockScoreCard";
import { StockEarningsRiskRegion } from "@/features/stock/StockRiskCards";
import { StockFinanceTab } from "@/features/stock/StockFinanceTab";
import { StockTechnicalTab } from "@/features/stock/StockTechnicalTab";
import { StockResearchTab } from "@/features/stock/StockResearchTab";
import { StockStrategyTab } from "@/features/stock/StockStrategyTab";
import { qualityLabel } from "@/features/stock/stockHelpers";
import {
  chartTabForInterval,
  timeframePrimaryText,
  timeframeSecondaryText,
  timeframeTrendLabel,
  trendPillTone,
} from "@/features/stock/timeframeSummary";
import { useStockDetail } from "@/features/stock/useStockDetail";

const KNOWN_ETF_SYMBOLS = new Set([
  "SOXL", "TQQQ", "SQQQ", "SPY", "QQQ", "DIA", "IWM", "SGOV", "GLD", "TLT", "SHY", "IEF",
  "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "XLY", "XLB", "XLC", "XLRE",
  "2800.HK", "3033.HK", "510300.SH", "512480.SH", "515030.SH", "512880.SH", "512010.SH",
]);

function humanizeQuoteSource(raw?: string | null, market?: string | null): string {
  const s = (raw || "").trim().toLowerCase();
  const m = (market || "").trim().toUpperCase();
  if (m === "CRYPTO" || s.includes("okx") || s.includes("binance") || s.includes("crypto")) {
    return "公共加密交易所行情";
  }
  if (m === "US") {
    if (s.includes("twelvedata")) return "Twelve Data 美股实时通道";
    if (s.includes("finnhub")) return "Finnhub 美股行情通道";
    if (s.includes("yahoo") || s.includes("cboe")) return "Yahoo / 美股公开行情";
    if (s.includes("showcase") || s.includes("edge") || s.includes("db")) return "Yahoo / 云端美股行情快照";
    return "Yahoo / 云端美股行情快照";
  }
  if (!s) return "多源行情网关";
  if (s.includes("showcase") || s.includes("edge") || s.includes("db")) return "云端收盘行情快照";
  if (s.includes("twelvedata")) return "Twelve Data 实时通道";
  if (s.includes("finnhub")) return "Finnhub 行情通道";
  if (s.includes("yahoo") || s.includes("cboe")) return "全球公开行情源";
  if (s.includes("tencent") || s.includes("akshare") || s.includes("eastmoney")) {
    return m === "HK" ? "港股公共行情源" : "沪深港公共行情源";
  }
  return "多源行情网关";
}

function syncStockTabUrl(nextTab: StockTab) {
  if (typeof window === "undefined") return;
  try {
    const url = new URL(window.location.href);
    url.searchParams.set("tab", nextTab);
    url.searchParams.delete("view");
    const nextUrl = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", nextUrl);
  } catch {
    /* ignore */
  }
}

/** 信号周期：只翻译后端真实字段，缺失就写「未标注」，不再一律显示「日线」。 */
function signalTimeframeZh(raw?: string | null): string {
  const key = String(raw || "").trim().toLowerCase();
  if (!key) return "未标注";
  const map: Record<string, string> = {
    "1d": "日线",
    "4h": "4小时",
    "60m": "1小时",
    "1h": "1小时",
    "1wk": "周线",
    "1w": "周线",
    "1mo": "月线",
  };
  return map[key] || "未标注";
}

function parseInitialTab(raw: string | null): StockTab {
  const s = (raw || "").trim().toLowerCase();
  if (s === "quant" || s === "overview") return "quant";
  if (s === "finance" || s === "financials") return "finance";
  if (s === "research" || s === "report") return "research";
  if (s === "signals" || s === "strategy") return "signals";
  return "chart";
}

function StockResearchInner() {
  const router = useRouter();
  const params = useParams<{ symbol: string }>();
  const sp = useSearchParams();

  // QPR-001: resolve directly from window.location.pathname before falling back to static RSC params
  const { symbol, ready: routeReady } = useResolvedStockSymbol(params?.symbol);
  const activeSymbol = routeReady ? symbol : "";

  const detail = useStockDetail(activeSymbol);
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const { toast } = useToast();
  const { clocks } = useMarketSessions();
  const [tab, setTab] = useState<StockTab>(() => parseInitialTab(sp.get("tab") || sp.get("view")));
  const [chartTab, setChartTab] = useState<ChartTab>(() => parseChartTabParam(sp.get("interval")) || "day");
  const initialPeriod = sp.get("period");
  const strategyAlertRaw = Number(sp.get("strategy_alert") || 0);
  const strategyAlertId = Number.isInteger(strategyAlertRaw) && strategyAlertRaw > 0 ? strategyAlertRaw : null;
  const [alertOpen, setAlertOpen] = useState(false);
  const [inWatchlist, setInWatchlist] = useState(false);
  const [watchPending, setWatchPending] = useState(false);

  const sessionClock = useMemo(
    () => clocks.find((clock) => clock.code === detail.marketCode) || null,
    [clocks, detail.marketCode],
  );

  useEffect(() => {
    const qTab = sp.get("tab") || sp.get("view");
    if (qTab) setTab(parseInitialTab(qTab));
    const parsedIv = parseChartTabParam(sp.get("interval"));
    if (parsedIv) setChartTab(parsedIv);
  }, [sp]);

  useEffect(() => {
    if (!activeSymbol) return;
    rememberSymbol(activeSymbol);
    if (typeof document !== "undefined") {
      document.title = `${activeSymbol} 个股研究 · QuantPilot AI`;
    }
  }, [activeSymbol]);

  useEffect(() => {
    if (!activeSymbol || !viewerReady) {
      setInWatchlist(false);
      return;
    }
    if (!canAccessPrivate) {
      const syncLocal = () => {
        setInWatchlist(readVisitorWatchlist().includes(activeSymbol.toUpperCase()));
      };
      syncLocal();
      window.addEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
      return () => window.removeEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
    }
    let alive = true;
    fetchWatchlist()
      .then((res) => {
        if (!alive) return;
        const found = (res.items || []).some(
          (item) =>
            item.canonical_symbol.toUpperCase() === activeSymbol ||
            item.symbol.toUpperCase() === activeSymbol,
        );
        setInWatchlist(found);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [activeSymbol, viewerReady, canAccessPrivate]);

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/stock/${encodeURIComponent(activeSymbol || "NVDA")}`)}`;

  const toggleWatchlist = useCallback(async () => {
    if (!activeSymbol || watchPending) return;
    if (!canAccessPrivate) {
      const res = toggleVisitorWatchlistSymbol(activeSymbol);
      setInWatchlist(res.added);
      toast({
        tone: res.added ? "success" : "info",
        title: res.added ? `已将 ${activeSymbol} 加入本地自选` : `已将 ${activeSymbol} 移出本地自选`,
        description: "自选清单已同步到首页与行情选股页。",
        durationMs: 2200,
      });
      return;
    }
    setWatchPending(true);
    const previous = inWatchlist;
    setInWatchlist(!previous);
    try {
      if (previous) {
        await removeWatchlistItem(activeSymbol);
        toast({ tone: "info", title: `已将 ${activeSymbol} 移出自选` });
      } else {
        await addWatchlistItem({ symbol: activeSymbol });
        toast({ tone: "success", title: `已将 ${activeSymbol} 加入自选` });
      }
    } catch (error) {
      setInWatchlist(previous);
      toast({
        tone: "danger",
        title: "更新自选失败",
        description: (error as ApiError).message || "请稍后重试",
      });
    } finally {
      setWatchPending(false);
    }
  }, [canAccessPrivate, inWatchlist, activeSymbol, toast, watchPending]);

  const handleTabChange = useCallback((nextTab: StockTab) => {
    setTab(nextTab);
    syncStockTabUrl(nextTab);
  }, []);

  const handleBack = useCallback(() => {
    if (typeof window !== "undefined" && window.history.length > 1) {
      router.back();
    } else {
      router.push("/screener");
    }
  }, [router]);

  const openAlert = useCallback(() => {
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setAlertOpen(true);
  }, [canAccessPrivate, nextLoginUrl, router]);

  if (!routeReady) {
    return <LoadingBlock label="正在解析标的代码与行情数据…" rows={5} />;
  }

  if (!activeSymbol) {
    return (
      <div className="glass-card p-4 text-label text-muted">
        未识别标的代码。请从「行情与选股」或顶栏搜索进入个股研究。
      </div>
    );
  }

  const guards = detail.guards;
  const haltActive = Boolean(guards?.crash_halt?.halt_active || guards?.crash_halt?.cooldown_active);
  const splitSuspect = Boolean(guards?.split_guard?.split_suspect_unhealed);
  const isCrypto = detail.marketCode === "CRYPTO";
  const isEtfAsset =
    !isCrypto &&
    (detail.fundamentals.data?.fundamentals_applicable === false ||
      String(detail.fundamentals.data?.asset_class || "").toLowerCase() === "etf" ||
      KNOWN_ETF_SYMBOLS.has(activeSymbol.toUpperCase()));
  const q = detail.quote.data;
  const score = detail.score.data;

  return (
    <div className="min-w-0 space-y-3">
      <StockHeader
        detail={detail}
        tab={tab}
        onTabChange={handleTabChange}
        sessionClock={sessionClock}
        watchlist={{ canManage: canAccessPrivate, inWatchlist, pending: watchPending }}
        onToggleWatch={() => void toggleWatchlist()}
        onOpenAlert={openAlert}
        onRefresh={() => void detail.refreshAll()}
        onBack={handleBack}
      />

      {haltActive ? (
        <Notice
          tone="danger"
          title={guards?.crash_halt?.halt_active ? "单股波动熔断保护生效" : "3 日急跌冷却保护中"}
        >
          {guards?.crash_halt?.reason}
        </Notice>
      ) : null}

      {splitSuspect ? (
        <Notice tone="warn" title="检测到疑似未除权拆合股跳变">
          {guards?.split_guard?.warning_zh}
        </Notice>
      ) : null}

      <div role="tabpanel" id={`stock-tab-${tab}`} className="min-w-0">
        {tab === "chart" ? (
          <div className="grid min-w-0 grid-cols-1 gap-3.5 xl:grid-cols-[70fr_30fr] xl:items-start">
            <div className="min-w-0 space-y-3.5">
              <div data-design-region="K线走势">
                <StockChartCard
                  detail={detail}
                  height={360}
                  showRanges
                  controlledTab={chartTab}
                  onTabChange={setChartTab}
                  initialPeriod={initialPeriod}
                  enableSignalMarkers
                  strategyAlertId={strategyAlertId}
                />
              </div>
              <Card data-design-region="信号历史">
                <CardHeader title="信号历史" />
                <div className="overflow-x-auto px-4 pb-3">
                  {(detail.signals.data?.items || []).length === 0 ? (
                    <p className="py-4 text-center text-micro text-muted">
                      {activeSymbol} 暂无已记录的历史策略信号。
                    </p>
                  ) : (
                    <table className="w-full min-w-[460px] text-left text-label">
                      <thead>
                        <tr className="border-b border-line text-nano text-muted">
                          <th className="py-2 font-medium">触发时间</th>
                          <th className="py-2 font-medium">周期</th>
                          <th className="py-2 font-medium">信号类型</th>
                          <th className="py-2 font-medium">触发条件</th>
                          <th className="py-2 text-right font-medium">状态</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line/60">
                        {(detail.signals.data?.items || []).slice(0, 6).map((sig) => (
                          <tr key={sig.id}>
                            <td className="num py-2 pr-2 text-micro text-muted">{sig.bar_date || "—"}</td>
                            <td className="py-2 pr-2 text-micro text-inkSoft">{signalTimeframeZh(sig.timeframe)}</td>
                            <td className="py-2 pr-2">
                              <Pill tone={sig.action === "ENTRY" || sig.action === "INCREASE" ? "positive" : "negative"}>
                                {sig.action === "ENTRY" || sig.action === "INCREASE" ? "趋势增强" : "防守退出"}
                              </Pill>
                            </td>
                            <td className="max-w-[220px] truncate py-2 pr-2 text-micro text-inkSoft">
                              {sig.reason_zh || sig.strategy_name_zh || "规则触发"}
                            </td>
                            <td className="py-2 text-right">
                              <Pill tone={sig.classification === "FORMAL" ? "positive" : "neutral"}>
                                {sig.classification === "FORMAL" ? "已触发" : "研究观察"}
                              </Pill>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </Card>
            </div>

            {/* Right 30% analysis rail matching 03-个股研究.png */}
            <div data-design-region="多周期与风控" className="min-w-0 space-y-3.5">
              <Card>
                <CardHeader
                  title="多周期分析"
                  aside={<span className="text-nano text-muted">仅已闭合 K 线</span>}
                />
                <div className="space-y-2 px-4 pb-4 text-micro">
                  {detail.timeframes.loading && !detail.timeframes.data ? (
                    <LoadingBlock label="正在读取逐周期分析…" rows={3} />
                  ) : detail.timeframes.error ? (
                    <div className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
                      多周期分析未读取：{detail.timeframes.error}。未用默认评分代替。
                    </div>
                  ) : !detail.timeframes.data?.timeframes?.length ? (
                    <div className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
                      该标的暂无逐周期分析数据。
                    </div>
                  ) : (
                    detail.timeframes.data.timeframes.map((item) => {
                      const tab = chartTabForInterval(item.interval);
                      const disabled = !item.available || tab === null;
                      const active = tab !== null && chartTab === tab;
                      return (
                        <button
                          key={item.interval}
                          type="button"
                          onClick={() => tab && setChartTab(tab)}
                          disabled={disabled}
                          aria-disabled={disabled}
                          className={clsx(
                            "flex w-full items-start justify-between gap-2 rounded-subcard border px-3 py-2 text-left transition-colors",
                            disabled
                              ? "cursor-not-allowed border-line/50 bg-panelAlt/40 opacity-80"
                              : active
                                ? "border-accent/55 bg-accentSoft/40"
                                : "border-line/70 bg-panelSolid/70 hover:border-accent/40",
                          )}
                        >
                          <div className="min-w-0 pr-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-ink">{item.label_zh}</span>
                              {active ? <span className="text-nano text-accent">当前查看</span> : null}
                            </div>
                            <div className="mt-0.5 line-clamp-2 text-nano text-inkSoft">
                              {timeframePrimaryText(item)}
                            </div>
                            <div className="text-nano text-muted">{timeframeSecondaryText(item)}</div>
                          </div>
                          <Pill tone={trendPillTone(item.trend?.state)}>{timeframeTrendLabel(item)}</Pill>
                        </button>
                      );
                    })
                  )}
                  {detail.timeframes.data?.note_zh ? (
                    <p className="pt-1 text-[10px] leading-4 text-muted">{detail.timeframes.data.note_zh}</p>
                  ) : null}
                </div>
              </Card>

              <Card>
                <CardHeader title="支撑与压力" />
                <div className="space-y-2 px-4 pb-4 text-micro">
                  <div className="flex items-center justify-between">
                    <span className="text-muted">52周高点 / 压力参考</span>
                    <span className="num font-semibold text-ink">
                      {q?.fifty_two_week_high != null ? fmtMoney(q.fifty_two_week_high, 2, detail.currency) : "—"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-muted">当日高低区间</span>
                    <span className="num font-semibold text-ink">
                      {q?.low != null && q?.high != null
                        ? `${fmtMoney(q.low, 2, detail.currency)} ~ ${fmtMoney(q.high, 2, detail.currency)}`
                        : "—"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-muted">52周低点 / 支撑参考</span>
                    <span className="num font-semibold text-ink">
                      {q?.fifty_two_week_low != null ? fmtMoney(q.fifty_two_week_low, 2, detail.currency) : "—"}
                    </span>
                  </div>
                </div>
              </Card>

              <Card>
                <CardHeader title="风险观察" />
                <ul className="list-disc space-y-1.5 px-8 pb-4 text-micro text-inkSoft">
                  <li>
                    风控维度得分：{score?.risk_score != null ? `${Math.round(score.risk_score)} / 100` : "暂不可用"}
                  </li>
                  <li>
                    行情口径：{qualityLabel(q?.quality_status)} · {humanizeQuoteSource(q?.source, detail.marketCode)}
                  </li>
                  <li>
                    历史走势与规则信号仅作研究参考，实盘交易通道默认关闭。
                  </li>
                </ul>
              </Card>
            </div>
          </div>
        ) : null}

        {tab === "quant" ? (
          <div className="space-y-3.5">
            <div className="grid min-w-0 grid-cols-1 gap-3.5 xl:grid-cols-2 xl:items-start">
              <StockScoreCard
                score={detail.score.data}
                loading={detail.score.loading}
                error={detail.score.error}
                unavailable={detail.score.unavailable}
                onOpenDetail={() => handleTabChange("finance")}
              />
              <StockEarningsRiskRegion
                score={detail.score.data}
                fundamentals={detail.fundamentals.data}
                guards={detail.guards}
                currency={detail.currency}
              />
            </div>
            <StockTechnicalTab detail={detail} showChart={false} />
          </div>
        ) : null}

        {tab === "finance" ? (
          isCrypto ? (
            <Card>
              <CardHeader
                title={`${activeSymbol} 加密资产市场指标`}
                description="加密资产无传统上市公司财报，此处展示真实行情波动、成交与风险指标。"
              />
              <div className="grid grid-cols-2 gap-3 px-4 pb-4 md:grid-cols-4">
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">最新成交价</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {q?.price != null ? fmtMoney(q.price, 2, detail.currency) : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">24H / 当日涨跌</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {q?.change_percent != null ? fmtPct(q.change_percent) : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">52周区间高点</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {q?.fifty_two_week_high != null ? fmtMoney(q.fifty_two_week_high, 2, detail.currency) : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">行情通道</div>
                  <div className="mt-1 text-label font-semibold text-inkSoft">
                    {humanizeQuoteSource(q?.source, detail.marketCode)}
                  </div>
                </div>
              </div>
            </Card>
          ) : isEtfAsset ? (
            <Card>
              <CardHeader
                title={`${activeSymbol} ETF 基金特征与波动指标`}
                description="ETF / 指数基金无单一公司利润表与资产负债表，系统已自动切换为基金产品波动与风险视角。"
              />
              <div className="grid grid-cols-2 gap-3 px-4 pb-4 md:grid-cols-4">
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">参考价格</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {q?.price != null ? fmtMoney(q.price, 2, detail.currency) : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">交易时机评分</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {score?.timing_score != null ? `${Math.round(score.timing_score)} / 100` : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">波动与回撤风险</div>
                  <div className="num mt-1 text-lead font-bold text-ink">
                    {score?.risk_score != null ? `${Math.round(score.risk_score)} / 100` : "—"}
                  </div>
                </div>
                <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-3">
                  <div className="text-nano text-muted">52周价格区间</div>
                  <div className="num mt-1 text-label font-semibold text-inkSoft">
                    {q?.fifty_two_week_low != null && q?.fifty_two_week_high != null
                      ? `${fmtMoney(q.fifty_two_week_low, 2, detail.currency)} ~ ${fmtMoney(q.fifty_two_week_high, 2, detail.currency)}`
                      : "暂无披露"}
                  </div>
                </div>
              </div>
              <div className="border-t border-line/70 px-4 py-3 text-micro text-muted">
                提示：杠杆类或主题类 ETF 的净值存在日度再平衡损耗，建议重点关注「走势」页签的多周期结构与「量化分析」页签的波动回撤分布，并在「策略与回测」中做多周期历史检验。
              </div>
            </Card>
          ) : (
            <StockFinanceTab detail={detail} />
          )
        ) : null}

        {tab === "research" ? <StockResearchTab detail={detail} /> : null}

        {tab === "signals" ? (
          <StockStrategyTab
            detail={detail}
            canAccessPrivate={canAccessPrivate}
            viewerReady={viewerReady}
            initialChartTab={chartTab}
          />
        ) : null}
      </div>

      <PriceAlertModal
        open={alertOpen}
        defaultSymbol={activeSymbol}
        currentPrice={detail.quote.data?.price ?? null}
        currency={detail.currency}
        onClose={() => setAlertOpen(false)}
      />
    </div>
  );
}

export default function StockPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在加载个股研究…" rows={5} />}>
      <StockResearchInner />
    </Suspense>
  );
}
