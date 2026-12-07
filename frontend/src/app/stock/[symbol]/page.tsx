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
import { useViewer } from "@/lib/viewer";
import { useMarketSessions } from "@/lib/marketPulse";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { useResolvedStockSymbol } from "@/lib/symbolRoute";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import { Card, CardHeader, LoadingBlock, Notice, Pill, fmtMoney, fmtPct } from "@/components/ui";
import { useToast } from "@/components/motion";
import { StockHeader, type StockTab } from "@/features/stock/StockHeader";
import { StockChartCard } from "@/features/stock/StockChartCard";
import { StockOverviewTab } from "@/features/stock/StockOverviewTab";
import { StockFinanceTab } from "@/features/stock/StockFinanceTab";
import { StockTechnicalTab } from "@/features/stock/StockTechnicalTab";
import { StockResearchTab } from "@/features/stock/StockResearchTab";
import { StockStrategyTab } from "@/features/stock/StockStrategyTab";
import { useStockDetail } from "@/features/stock/useStockDetail";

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
  }, [sp]);

  useEffect(() => {
    if (!activeSymbol) return;
    rememberSymbol(activeSymbol);
    if (typeof document !== "undefined") {
      document.title = `${activeSymbol} 个股研究 · QuantPilot AI`;
    }
  }, [activeSymbol]);

  useEffect(() => {
    if (!activeSymbol || !viewerReady || !canAccessPrivate) {
      setInWatchlist(false);
      return;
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
      router.push(nextLoginUrl);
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
  }, [canAccessPrivate, inWatchlist, nextLoginUrl, router, activeSymbol, toast, watchPending]);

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
  const q = detail.quote.data;
  const score = detail.score.data;

  return (
    <div className="min-w-0 space-y-3">
      <StockHeader
        detail={detail}
        tab={tab}
        onTabChange={setTab}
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
                <StockChartCard detail={detail} height={360} showRanges />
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
                            <td className="py-2 pr-2 text-micro text-inkSoft">日线</td>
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
                <CardHeader title="多周期分析" />
                <div className="space-y-2.5 px-4 pb-4 text-micro">
                  <div className="flex items-center justify-between rounded-subcard border border-line/70 bg-panelSolid/70 px-3 py-2">
                    <div>
                      <div className="font-semibold text-ink">日线趋势</div>
                      <div className="text-nano text-muted">综合评分 {score?.composite_score != null ? Math.round(score.composite_score) : "—"}</div>
                    </div>
                    <Pill tone={(score?.timing_score ?? 50) >= 60 ? "positive" : (score?.timing_score ?? 50) <= 40 ? "negative" : "neutral"}>
                      {(score?.timing_score ?? 50) >= 60 ? "偏多结构" : (score?.timing_score ?? 50) <= 40 ? "偏弱整理" : "区间震荡"}
                    </Pill>
                  </div>
                  <div className="flex items-center justify-between rounded-subcard border border-line/70 bg-panelSolid/70 px-3 py-2">
                    <div>
                      <div className="font-semibold text-ink">4小时结构</div>
                      <div className="text-nano text-muted">在上方主图切 4小时 校验闭合 K 线</div>
                    </div>
                    <Pill tone="accent">按需校验</Pill>
                  </div>
                  <div className="flex items-center justify-between rounded-subcard border border-line/70 bg-panelSolid/70 px-3 py-2">
                    <div>
                      <div className="font-semibold text-ink">1小时动量</div>
                      <div className="text-nano text-muted">真实小时闭合数据，绝不以日线冒充</div>
                    </div>
                    <Pill tone="neutral">严格匹配</Pill>
                  </div>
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
                    数据质量状态：{q?.quality_status || "未标注"}（来源 {q?.source || "未知"}）
                  </li>
                  <li>
                    历史技术走势与规则信号仅供投研参考，实盘下单通道默认关闭。
                  </li>
                </ul>
              </Card>
            </div>
          </div>
        ) : null}

        {tab === "quant" ? (
          <div className="space-y-3.5">
            <StockOverviewTab detail={detail} onTabChange={setTab} />
            <StockTechnicalTab detail={detail} />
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
                  <div className="text-nano text-muted">数据来源</div>
                  <div className="mt-1 text-label font-semibold text-inkSoft">{q?.source || "公共加密接口"}</div>
                </div>
              </div>
            </Card>
          ) : (
            <StockFinanceTab detail={detail} />
          )
        ) : null}

        {tab === "research" ? <StockResearchTab detail={detail} /> : null}

        {tab === "signals" ? (
          <StockStrategyTab detail={detail} canAccessPrivate={canAccessPrivate} viewerReady={viewerReady} />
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
