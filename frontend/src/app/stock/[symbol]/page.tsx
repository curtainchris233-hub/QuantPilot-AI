"use client";

/**
 * 07 个股详情 `/stock/[symbol]`
 *
 * 已批准设计：docs/design/approved/reference/07-stock-detail.png（1672×941）
 * 结构：顶部「标的行情」摘要 + 五个页签（概览 / 财务数据 / 技术分析 / 研报与资讯 / 策略记录），
 * 概览页签左约 63%（K线行情、关键基本面、季度营业收入、公司最新动态）、右约 37%（综合评分、
 * 近期策略信号、财报与风险）。
 *
 * 一致性与真实性：
 * - 标的身份只有一个来源 —— 路由参数 `symbol`；行情/评分/财务/K线/信号/新闻全部按该 symbol 请求，
 *   与 01 选股雷达、02 K线趋势、03 投研分析、05 信号中心使用同一批接口；
 * - 切标的时旧请求不会覆盖新数据：每次查询 key 都带 symbol，实时推送按 symbol 取值；
 * - 缺失就显示「不可用 / 行情时间不可用」，不填 0、不用现价冒充昨收/开高低；
 * - 交易状态取真实交易所日历（`useMarketSessions`），不是写死的文案。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ApiError, addWatchlistItem, fetchWatchlist, removeWatchlistItem } from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import { useMarketSessions } from "@/lib/marketPulse";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import { Notice } from "@/components/ui";
import { useToast } from "@/components/motion";
import { StockHeader, type StockTab } from "@/features/stock/StockHeader";
import { StockOverviewTab } from "@/features/stock/StockOverviewTab";
import { StockFinanceTab } from "@/features/stock/StockFinanceTab";
import { StockTechnicalTab } from "@/features/stock/StockTechnicalTab";
import { StockResearchTab } from "@/features/stock/StockResearchTab";
import { StockStrategyTab } from "@/features/stock/StockStrategyTab";
import { useStockDetail } from "@/features/stock/useStockDetail";

export default function StockPage() {
  const router = useRouter();
  const params = useParams<{ symbol: string }>();
  const rawSymbol = Array.isArray(params?.symbol) ? params.symbol[0] : params?.symbol;
  const symbol = decodeURIComponent(rawSymbol || "").trim().toUpperCase();

  const detail = useStockDetail(symbol);
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const { toast } = useToast();
  const { clocks } = useMarketSessions();
  const [tab, setTab] = useState<StockTab>("overview");
  const [alertOpen, setAlertOpen] = useState(false);
  const [inWatchlist, setInWatchlist] = useState(false);
  const [watchPending, setWatchPending] = useState(false);

  const sessionClock = useMemo(
    () => clocks.find((clock) => clock.code === detail.marketCode) || null,
    [clocks, detail.marketCode],
  );

  useEffect(() => {
    if (symbol) rememberSymbol(symbol);
  }, [symbol]);

  // 换标的时回到概览，避免停留在上一只票的策略记录里误读。
  useEffect(() => {
    setTab("overview");
  }, [symbol]);

  useEffect(() => {
    if (!symbol || !viewerReady || !canAccessPrivate) {
      setInWatchlist(false);
      return;
    }
    let alive = true;
    fetchWatchlist()
      .then((res) => {
        if (!alive) return;
        const found = (res.items || []).some(
          (item) =>
            item.canonical_symbol.toUpperCase() === symbol || item.symbol.toUpperCase() === symbol,
        );
        setInWatchlist(found);
      })
      .catch(() => {
        /* 自选列表失败不影响主行情 */
      });
    return () => {
      alive = false;
    };
  }, [symbol, viewerReady, canAccessPrivate]);

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/stock/${encodeURIComponent(symbol)}`)}`;

  const toggleWatchlist = useCallback(async () => {
    if (!symbol || watchPending) return;
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setWatchPending(true);
    const previous = inWatchlist;
    setInWatchlist(!previous);
    try {
      if (previous) {
        await removeWatchlistItem(symbol);
        toast({
          tone: "info",
          title: `已将 ${symbol} 移出自选`,
          action: {
            label: "撤销",
            onClick: async () => {
              try {
                await addWatchlistItem({ symbol });
                setInWatchlist(true);
                toast({ tone: "success", title: `已恢复 ${symbol} 至自选` });
              } catch {
                /* 撤销失败保持原状 */
              }
            },
          },
        });
      } else {
        await addWatchlistItem({ symbol });
        toast({ tone: "success", title: `已将 ${symbol} 加入自选观察池` });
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
  }, [canAccessPrivate, inWatchlist, nextLoginUrl, router, symbol, toast, watchPending]);

  const handleBack = useCallback(() => {
    if (typeof window !== "undefined" && window.history.length > 1) {
      router.back();
    } else {
      router.push("/");
    }
  }, [router]);

  const openAlert = useCallback(() => {
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setAlertOpen(true);
  }, [canAccessPrivate, nextLoginUrl, router]);

  if (!symbol) {
    return (
      <div className="glass-card p-4 text-label text-muted">
        未识别标的代码。请从选股雷达、K 线趋势或顶栏搜索进入个股详情。
      </div>
    );
  }

  const guards = detail.guards;
  const haltActive = Boolean(guards?.crash_halt?.halt_active || guards?.crash_halt?.cooldown_active);
  const splitSuspect = Boolean(guards?.split_guard?.split_suspect_unhealed);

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
          title={guards?.crash_halt?.halt_active ? "单标 ATR 暴跌熔断防接刀生效" : "3 日暴跌防接飞刀冷却保护中"}
        >
          {guards?.crash_halt?.reason}
        </Notice>
      ) : null}

      {splitSuspect ? (
        <Notice tone="warn" title="检测到疑似未除权拆合股跳变">
          {guards?.split_guard?.warning_zh}
        </Notice>
      ) : null}

      <div
        role="tabpanel"
        id={`stock-tab-${tab}`}
        className="min-w-0"
      >
        {tab === "overview" ? <StockOverviewTab detail={detail} onTabChange={setTab} /> : null}
        {tab === "finance" ? <StockFinanceTab detail={detail} /> : null}
        {tab === "technical" ? <StockTechnicalTab detail={detail} /> : null}
        {tab === "research" ? <StockResearchTab detail={detail} /> : null}
        {tab === "strategy" ? (
          <StockStrategyTab detail={detail} canAccessPrivate={canAccessPrivate} viewerReady={viewerReady} />
        ) : null}
      </div>

      <PriceAlertModal
        open={alertOpen}
        defaultSymbol={symbol}
        currentPrice={detail.quote.data?.price ?? null}
        currency={detail.currency}
        onClose={() => setAlertOpen(false)}
      />
    </div>
  );
}
