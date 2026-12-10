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
                <CardHeader title="多周期切换" />
                <div className="space-y-2 px-4 pb-4 text-micro">
                  {[
                    {
                      id: "day" as ChartTab,
                      title: "日线趋势",
                      sub: `综合评分 ${score?.composite_score != null ? Math.round(score.composite_score) : "—"}`,
                      // 评分缺失时必须写「评分未就绪」，不能拿 50 分兜底说成"区间震荡"（那是编结论）
                      badge:
                        score?.timing_score == null
                          ? "评分未就绪"
                          : score.timing_score >= 60
                            ? "偏多结构"
                            : score.timing_score <= 40
                              ? "偏弱整理"
                              : "区间震荡",
                      tone: (score?.timing_score == null
                        ? "neutral"
                        : score.timing_score >= 60
                          ? "positive"
                          : score.timing_score <= 40
                            ? "negative"
                            : "neutral") as "positive" | "negative" | "neutral" | "accent",
                      disabled: false,
                    },
                    {
                      id: "4h" as ChartTab,
                      title: "4小时结构",
                      // 数据能力必须如实说明：美股/加密是真正的 4 小时桶；A 股每天只有 4 小时
                      // 连续交易，4h 必然等于当日全天一根；港股午休让 4h 桶跨段，暂不提供。
                      sub:
                        detail.marketCode === "CN"
                          ? "A股每日连续交易 4 小时，4 小时线=当日全天一根"
                          : detail.marketCode === "HK"
                            ? "港股午休无法组成完整 4 小时桶，暂不提供"
                            : "点击切换 4 小时闭合 K 线与短波段节奏",
                      badge:
                        detail.marketCode === "HK"
                          ? "不可用"
                          : chartTab === "4h"
                            ? "当前查看"
                            : "切换",
                      tone: (detail.marketCode === "HK"
                        ? "neutral"
                        : chartTab === "4h"
                          ? "accent"
                          : "neutral") as "positive" | "negative" | "neutral" | "accent",
                      disabled: detail.marketCode === "HK",
                    },
                    {
                      id: "1h" as ChartTab,
                      title: "1小时动量",
                      sub: "点击切换 1 小时真实闭合 K 线",
                      badge: chartTab === "1h" ? "当前查看" : "切换",
                      tone: (chartTab === "1h" ? "accent" : "neutral") as "positive" | "negative" | "neutral" | "accent",
                      disabled: false,
                    },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setChartTab(item.id)}
                      disabled={item.disabled}
                      aria-disabled={item.disabled}
                      className={`flex w-full items-center justify-between rounded-subcard border px-3 py-2 text-left transition-colors ${
                        item.disabled
                          ? "cursor-not-allowed border-line/50 bg-panelAlt/40 opacity-70"
                          : "pressable"
                      } ${
                        chartTab === item.id
                          ? "border-accent/55 bg-accentSoft/40"
                          : "border-line/70 bg-panelSolid/70 hover:border-accent/40"
                      }`}
                    >
                      <div className="min-w-0 pr-2">
                        <div className="font-semibold text-ink">{item.title}</div>
                        <div className="truncate text-nano text-muted">{item.sub}</div>
                      </div>
                      <Pill tone={item.tone}>{item.badge}</Pill>
                    </button>
                  ))}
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
