"use client";

import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import clsx from "clsx";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { Collapsible, ConfirmDialog, useToast } from "@/components/motion";
import { Button, Pill } from "@/components/ui";
import { fetchBars, type Bar, type WatchlistQuote } from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useMarketTab, useMarketBreadth, useMarketIndexBars, useMarketIndexQuotes } from "@/lib/marketPulse";
import { MARKET_COMPARISON_SPECS, marketIndexSymbols, marketLabel, type MarketTab } from "@/lib/markets";
import { useWorkbenchState } from "@/features/workbench/useWorkbenchState";
import { WorkbenchLeftColumn } from "@/features/workbench/WorkbenchLeftColumn";
import { WorkbenchWatchlistColumn } from "@/features/workbench/WorkbenchWatchlistColumn";
import { WorkbenchRiskColumn } from "@/features/workbench/WorkbenchRiskColumn";
import { MarketOverviewCard } from "@/features/home/MarketOverviewCard";
import { NewsAlertsCard, buildAlertRows, type NewsTabId } from "@/features/home/NewsAlertsCard";
import {
  RiskOverviewCard,
  SectorPerformanceCard,
  StrategyPerformanceCard,
  WatchlistMiniCard,
} from "@/features/home/HomeBottomRow";
import {
  pickTopStrategies,
  useHomeAutopilot,
  useHomeInsightRows,
  useHomeNews,
  useHomeAlerts,
  useHomeRiskDiagnostics,
  useHomeSectors,
} from "@/features/home/useHomeData";

const OnboardingGuide = dynamic(
  () => import("@/components/OnboardingGuide").then((m) => m.OnboardingGuide),
  { loading: () => <div className="min-h-[44px]" /> },
);

const ShadowAutopilotCockpit = dynamic(
  () => import("@/components/ShadowAutopilotCockpit").then((m) => m.ShadowAutopilotCockpit),
  {
    loading: () => (
      <div className="glass-card min-h-[230px] p-4">
        <div className="glacier-skeleton h-5 w-52 rounded-control" />
        <div className="glacier-skeleton mt-3 h-36 w-full rounded-subcard" />
      </div>
    ),
  },
);

const ThemeRotationCard = dynamic(
  () => import("@/components/ThemeRotationCard").then((m) => m.ThemeRotationCard),
  {
    loading: () => (
      <div className="glass-card min-h-[290px] p-4">
        <div className="glacier-skeleton h-5 w-48 rounded-control" />
        <div className="glacier-skeleton mt-3 h-48 w-full rounded-subcard" />
      </div>
    ),
  },
);

const WorkbenchBottomRow = dynamic(
  () => import("@/features/workbench/WorkbenchBottomRow").then((m) => m.WorkbenchBottomRow),
  {
    loading: () => (
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
      </div>
    ),
  },
);

const TradePlanModal = dynamic(() => import("@/components/TradePlanModal"), { ssr: false });

/** One shared 1-month bar request for the watchlist sparklines (deduped by query key). */
function useMiniBars(symbols: string[]) {
  const key = symbols.join(",");
  const res = useResource<Record<string, number[]>>({
    queryKey: ["home", "watchlist-spark", key],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        symbols.map(async (sym) => {
          try {
            const bars: Bar[] = await fetchBars(sym, "1mo", "1d", { signal });
            const closes = (bars || [])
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

function formatUpdateTime(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function hhmm(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

const MARKET_ORDER: MarketTab[] = ["us", "hk", "cn", "crypto"];

function marketOfSymbol(item: WatchlistQuote): MarketTab {
  const m = (item.market || "").toLowerCase();
  if (m.startsWith("hk")) return "hk";
  if (m.startsWith("a_share") || m.startsWith("cn")) return "cn";
  if (m.startsWith("crypto")) return "crypto";
  return "us";
}

export default function GlacierWorkbenchPage() {
  const wb = useWorkbenchState();
  const {
    canAccessPrivate,
    policy,
    activePlan,
    setActivePlan,
    groupToDelete,
    setGroupToDelete,
    deletingGroupBusy,
    confirmDeleteGroup,
    loadPortfolio,
    loadSignals,
    loadPrivateTradingMeta,
    pulse,
    refreshing,
    refreshAll,
    allWatchItems,
  } = wb;

  const { marketTab, setSessions } = useMarketTab();
  const market: MarketTab = MARKET_ORDER.includes(marketTab as MarketTab)
    ? (marketTab as MarketTab)
    : "us";

  // Backend exchange-calendar sessions become the authoritative source for the top bar.
  useEffect(() => {
    if (pulse.state === "ready") {
      const list = pulse.data.all_sessions?.length ? pulse.data.all_sessions : pulse.data.sessions;
      setSessions(Array.isArray(list) && list.length > 0 ? list : null);
    }
  }, [pulse, setSessions]);

  const { rows: indexRows, loading: quotesLoading, error: quotesError } = useMarketIndexQuotes(market);
  const {
    barsBySymbol: indexBars,
    loading: barsLoading,
    error: barsError,
  } = useMarketIndexBars(market);
  const {
    breadth,
    loading: breadthLoading,
    error: breadthError,
  } = useMarketBreadth(market);

  const news = useHomeNews(market);
  const trendAlerts = useHomeAlerts();
  const {
    marketRows,
    aiRows,
    marketRowsLoading,
    marketRowsError,
    aiRowsLoading,
    aiRowsError,
    scope: homeScope,
  } = useHomeInsightRows(market);
  const sectors = useHomeSectors(market);
  const autopilot = useHomeAutopilot();
  const diagnostics = useHomeRiskDiagnostics();

  const [newsTab, setNewsTab] = useState<NewsTabId>("news");

  // ---- 自选股: the visible card is always scoped to the selected market.
  const watchRows = useMemo(() => {
    const seen = new Set<string>();
    const out: WatchlistQuote[] = [];
    for (const it of allWatchItems) {
      if (!it?.canonical_symbol || marketOfSymbol(it) !== market) continue;
      const key = it.canonical_symbol.toUpperCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(it);
      if (out.length >= 6) break;
    }
    return out;
  }, [allWatchItems, market]);

  const watchSymbols = useMemo(
    () => watchRows.map((it) => it.canonical_symbol.toUpperCase()).slice(0, 6),
    [watchRows],
  );
  const watchBars = useMiniBars(watchSymbols);

  // Fill deferred quotes for the six visible watchlist rows (same mechanism as the full watchlist column).
  const deferredWatchSymbols = useMemo(
    () =>
      watchRows
        .filter((it) => it.price === null || it.quote_deferred)
        .map((it) => it.canonical_symbol)
        .slice(0, 6),
    [watchRows],
  );
  const deferredKey = deferredWatchSymbols.join(",");
  useEffect(() => {
    if (!deferredKey) return;
    const timer = window.setTimeout(() => {
      void wb.loadDeferredQuotes(deferredKey.split(","), false);
    }, 400);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deferredKey]);

  const strategies = useMemo(() => pickTopStrategies(autopilot.data, 3), [autopilot.data]);

  const alertRows = useMemo(
    () =>
      buildAlertRows(
        trendAlerts.data?.items,
        pulse.state === "ready" ? pulse.data.movers || [] : undefined,
        pulse.state === "ready" ? pulse.data.earnings_radar?.upcoming || [] : undefined,
        pulse.state === "ready" ? hhmm(pulse.data.as_of) : null,
      ),
    [trendAlerts.data, pulse],
  );

  const currentPulseCards = useMemo(() => {
    if (pulse.state !== "ready") return [];
    if (market === "crypto") return pulse.data.crypto_pulse || [];
    return pulse.data.markets[market] || [];
  }, [market, pulse]);

  const dataStatus = useMemo(() => {
    if (pulse.state === "loading") return { label: "行情加载中", tone: "neutral" as const };
    if (pulse.state === "error") return { label: "行情暂不可用", tone: "caution" as const };
    const cards = [
      ...currentPulseCards,
      ...(indexRows.map((r) => r.quote).filter((q): q is NonNullable<typeof q> => Boolean(q)) || []),
    ];
    const quality = new Set(cards.map((c) => c.quality_status).filter(Boolean));
    if (quality.has("REALTIME")) return { label: "含实时行情", tone: "positive" as const };
    if (quality.has("DELAYED")) return { label: "延迟行情", tone: "caution" as const };
    if (quality.has("EOD")) return { label: "收盘快照", tone: "neutral" as const };
    return { label: "行情未标注", tone: "neutral" as const };
  }, [currentPulseCards, pulse.state, indexRows]);

  const updatedAt =
    formatUpdateTime(
      currentPulseCards
        .map((card) => card.updated_at)
        .filter((value): value is string => Boolean(value))
        .sort()
        .at(-1) || null,
    ) ||
    formatUpdateTime(indexRows.find((r) => r.quote?.updated_at)?.quote?.updated_at) ||
    null;

  const riskMetrics = useMemo(() => {
    const diagSummary = diagnostics.data?.summary;
    const portfolioMax = autopilot.data?.portfolio_max_drawdown_pct ?? null;
    const policyMaxDd = policy?.max_total_drawdown_pct ?? 10;
    const drawdownBudgetPct =
      portfolioMax === null || policyMaxDd <= 0 ? null : (Math.abs(portfolioMax) / policyMaxDd) * 100;
    return {
      drawdownBudgetPct,
      portfolioMaxDrawdownPct: portfolioMax,
      worstDrawdownPct:
        (autopilot.data?.deployments?.length ?? 0) > 0
          ? autopilot.data?.worst_drawdown_pct ?? null
          : null,
      annualizedVolPct: diagSummary?.annualized_vol_pct ?? null,
      cvar95Pct: diagSummary?.cvar_95_1d_pct ?? null,
      nav: wb.portfolio.state === "ready" ? wb.portfolio.data.total_nav : null,
      displayCurrency: wb.portfolio.state === "ready" ? wb.portfolio.data.display_currency || "USD" : "USD",
      error:
        diagnostics.errorMessage ||
        (autopilot.errorMessage && !autopilot.data ? autopilot.errorMessage : null),
      loading: autopilot.loading || diagnostics.loading,
    };
  }, [diagnostics, autopilot, policy, wb.portfolio]);

  const sectorsForCard = sectors.data;

  return (
    <div className="space-y-3.5">
      {/* Kill-switch banner stays above everything when the server-side safety lock is active */}
      <Collapsible open={Boolean(canAccessPrivate && policy?.kill_switch_active)}>
        {canAccessPrivate && policy?.kill_switch_active ? (
          <div
            role="alert"
            className="glass-card flex flex-wrap items-center justify-between gap-2 border-negative/40 bg-negativeSoft px-4 py-2.5"
          >
            <div className="flex items-center gap-2 text-body font-semibold text-negative">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
              <span>全局 Kill-Switch 急停已激活：{policy.kill_switch_reason || "新开仓已锁定"}</span>
            </div>
            <Button size="sm" variant="danger" href="/trading?tab=risk">
              前往风控中心排查
            </Button>
          </div>
        ) : null}
      </Collapsible>

      {/* Page heading row: title + real data status, update time and refresh on the right */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">我的投资工作台</h1>
          <Pill tone={dataStatus.tone}>{dataStatus.label}</Pill>
          <span className="text-nano text-muted">
            {marketLabel(market)}视角 · 指数/自选/行业随市场联动
          </span>
        </div>
        <div className="flex items-center gap-2">
          <span className="num text-nano text-muted">{updatedAt ? `数据更新 ${updatedAt}` : "数据更新时间未知"}</span>
          <button
            type="button"
            onClick={() => void refreshAll()}
            disabled={refreshing}
            aria-label="刷新工作台数据"
            title="重新拉取行情、要闻与预警（真实接口）"
            className={clsx(
              "pressable flex h-8 w-8 items-center justify-center rounded-control border border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-accentStrong",
              refreshing && "opacity-60",
            )}
          >
            <RefreshCw className={clsx("h-4 w-4", refreshing && "qp-spinner")} aria-hidden />
          </button>
        </div>
      </div>

      {/* First screen: upper 8:4 */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-stretch">
        <div className="min-w-0 xl:col-span-8">
          <MarketOverviewCard
            market={market}
            marketLabel={marketLabel(market)}
            rows={indexRows}
            barsBySymbol={indexBars}
            barsLoading={barsLoading}
            barsError={barsError}
            breadth={breadth}
            breadthLoading={breadthLoading}
            breadthError={breadthError}
            comparisonSpecs={MARKET_COMPARISON_SPECS}
            quotesLoading={quotesLoading}
            quotesError={quotesError}
            asOfLabel={hhmm(indexRows.find((r) => r.quote?.updated_at)?.quote?.updated_at)}
          />
        </div>
        <div className="min-w-0 xl:col-span-4">
          <NewsAlertsCard
            tab={newsTab}
            onTabChange={setNewsTab}
            news={news.data}
            newsLoading={news.loading}
            newsError={news.errorMessage}
            marketLabel={marketLabel(market)}
            marketRows={marketRows}
            aiRows={aiRows}
            marketReadState={{
              loading: marketRowsLoading,
              error: marketRowsError,
              empty: homeScope.marketReadEmpty,
            }}
            aiViewState={{
              loading: aiRowsLoading,
              error: aiRowsError,
              empty: homeScope.aiViewEmpty,
            }}
            alerts={trendAlerts.data?.items}
            alertsLoading={trendAlerts.loading}
            alertRows={alertRows}
          />
        </div>
      </div>

      {/* First screen: lower 3:3:3:3 */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-4 xl:items-stretch">
        <WatchlistMiniCard
          items={watchRows}
          barsBySymbol={watchBars}
          loading={pulse.state === "loading"}
          isVisitor={wb.isVisitor}
          marketLabel={marketLabel(market)}
        />
        <SectorPerformanceCard
          sectors={sectorsForCard}
          loading={sectors.loading}
          error={sectors.errorMessage}
          market={market}
          emptyText={homeScope.sectorsEmpty}
        />
        <StrategyPerformanceCard
          strategies={strategies}
          loading={autopilot.loading}
          error={autopilot.errorMessage}
          fleetCount={autopilot.data?.fleet_count ?? null}
          totalReturnPct={autopilot.data?.total_return_pct ?? null}
        />
        <RiskOverviewCard
          drawdownBudgetPct={riskMetrics.drawdownBudgetPct}
          portfolioMaxDrawdownPct={riskMetrics.portfolioMaxDrawdownPct}
          worstDrawdownPct={riskMetrics.worstDrawdownPct}
          annualizedVolPct={riskMetrics.annualizedVolPct}
          cvar95Pct={riskMetrics.cvar95Pct}
          loading={riskMetrics.loading}
          error={riskMetrics.error}
          isVisitor={wb.isVisitor}
          nav={riskMetrics.nav}
          displayCurrency={riskMetrics.displayCurrency}
        />
      </div>

      {/* ---------------------------------------------- Below the first screen */}
      <OnboardingGuide />

      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-start">
        <div className="min-w-0 xl:col-span-8">
          <WorkbenchLeftColumn wb={wb} />
        </div>
        <div className="min-w-0 xl:col-span-4">
          <WorkbenchWatchlistColumn wb={wb} />
        </div>
      </div>
      <WorkbenchRiskColumn wb={wb} />

      <ShadowAutopilotCockpit mode="compact" />

      <ThemeRotationCard compact />

      <WorkbenchBottomRow wb={wb} />

      <TradePlanModal
        plan={activePlan?.trade_plan ?? null}
        open={Boolean(activePlan?.trade_plan)}
        onClose={() => setActivePlan(null)}
        onExecuted={() => {
          setActivePlan(null);
          void loadPortfolio();
          void loadSignals();
          void loadPrivateTradingMeta();
        }}
      />

      <ConfirmDialog
        open={Boolean(groupToDelete)}
        tone="danger"
        title="确认删除该自选分组？"
        description={
          groupToDelete
            ? `将删除自定义分组「${groupToDelete.name}」（包含 ${groupToDelete.count} 只标的）。全部自选池中的标的记录不受影响。`
            : ""
        }
        confirmLabel="确认删除分组"
        loading={deletingGroupBusy}
        onConfirm={confirmDeleteGroup}
        onCancel={() => setGroupToDelete(null)}
      />
    </div>
  );
}
