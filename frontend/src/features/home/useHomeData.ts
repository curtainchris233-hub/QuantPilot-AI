"use client";

import { useMemo } from "react";
import {
  fetchMarketNews,
  fetchMarketRegime,
  fetchMarketTemperature,
  fetchPortfolioDiagnostics,
  fetchSectorHeatmap,
  fetchShadowAutopilotStatus,
  fetchThemeRotation,
  type MarketNewsResponse,
  type MarketRegimeResponse,
  type MarketTemperatureResponse,
  type PortfolioDiagnosticsResponse,
  type SectorHeatmapResponse,
  type ThemeRotationResponse,
  type EngineAutopilotStatusResponse,
  type TrendAlertsResponse,
  fetchTrendAlerts,
} from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { marketLabel, type MarketTab } from "@/lib/markets";

export interface HomeMarketScope {
  market: MarketTab;
  label: string;
  newsScope: "all" | "us" | "hk" | "cn" | "macro";
  hasMarketNews: boolean;
  hasMarketRead: boolean;
  hasThemeRotation: boolean;
  hasSectors: boolean;
  marketReadEmpty: string;
  aiViewEmpty: string;
  sectorsEmpty: string;
}

export const HOME_MARKET_SCOPES: Record<MarketTab, HomeMarketScope> = {
  us: {
    market: "us",
    label: marketLabel("us"),
    newsScope: "us",
    hasMarketNews: true,
    hasMarketRead: true,
    hasThemeRotation: true,
    hasSectors: true,
    marketReadEmpty: "美股市场解读暂无可用的真实数据。",
    aiViewEmpty: "美股 AI 观点暂无可用的真实数据。",
    sectorsEmpty: "美股行业涨跌数据暂不可用。",
  },
  hk: {
    market: "hk",
    label: marketLabel("hk"),
    newsScope: "hk",
    hasMarketNews: true,
    hasMarketRead: false,
    hasThemeRotation: false,
    hasSectors: false,
    marketReadEmpty: "港股暂无独立的 VIX、市场温度与流动性解读数据；当前不套用美股口径。",
    aiViewEmpty: "港股暂无可展示的真实资讯情绪数据。",
    sectorsEmpty: "港股暂无独立的行业分类数据；当前不套用美股 SPDR 行业口径。",
  },
  cn: {
    market: "cn",
    label: marketLabel("cn"),
    newsScope: "cn",
    hasMarketNews: true,
    hasMarketRead: false,
    hasThemeRotation: false,
    hasSectors: false,
    marketReadEmpty: "A 股暂无独立的 VIX、市场温度与流动性解读数据；当前不套用美股口径。",
    aiViewEmpty: "A 股暂无可展示的真实资讯情绪数据。",
    sectorsEmpty: "A 股暂无独立的行业分类数据；当前不套用美股 SPDR 行业口径。",
  },
  crypto: {
    market: "crypto",
    label: marketLabel("crypto"),
    newsScope: "all",
    hasMarketNews: false,
    hasMarketRead: false,
    hasThemeRotation: false,
    hasSectors: false,
    marketReadEmpty: "加密市场暂无可核验的市场解读数据；当前不套用美股 VIX 与市场温度口径。",
    aiViewEmpty: "加密市场暂无按市场范围授权的资讯情绪数据；跨市场新闻不会被当作加密观点。",
    sectorsEmpty: "加密资产没有股票行业分类；当前不套用美股 SPDR 行业口径。",
  },
};

export function homeMarketScope(market: MarketTab): HomeMarketScope {
  return HOME_MARKET_SCOPES[market];
}

/** Real structural alerts for the 智能预警 block (backend stays the permission authority). */
export function useHomeAlerts() {
  return useResource<TrendAlertsResponse>({
    queryKey: ["home", "trend-alerts"],
    queryFn: () => fetchTrendAlerts(true, 6),
    freshness: "standard",
    isEmpty: (d) => !Array.isArray(d?.items) || d.items.length === 0,
  });
}

/** Real headlines for the 今日要闻 tab. */
export function useHomeNews(market: MarketTab) {
  const scope = homeMarketScope(market);
  return useResource<MarketNewsResponse>({
    queryKey: ["home", "news", market],
    queryFn: ({ signal }) => fetchMarketNews({ scope: scope.newsScope, limit: 12, signal }),
    freshness: "standard",
    isEmpty: (d) => !Array.isArray(d?.items) || d.items.length === 0,
    enabled: scope.hasMarketNews,
  });
}

/** Market regime + temperature — powers the 市场解读 / AI 观点 tabs. */
export function useHomeMarketInsight(market: MarketTab) {
  const scope = homeMarketScope(market);
  const regime = useResource<MarketRegimeResponse>({
    queryKey: ["home", "market-regime", market],
    queryFn: () => fetchMarketRegime(false),
    freshness: "standard",
    enabled: scope.hasMarketRead,
  });
  const temperature = useResource<MarketTemperatureResponse>({
    queryKey: ["home", "market-temperature", market],
    queryFn: () => fetchMarketTemperature(false),
    freshness: "standard",
    enabled: scope.hasMarketRead,
  });
  return { regime, temperature, scope };
}

/** Real theme rotation — powers the AI 观点 tab. */
export function useHomeRotation(market: MarketTab) {
  const scope = homeMarketScope(market);
  return useResource<ThemeRotationResponse>({
    queryKey: ["home", "theme-rotation", market],
    queryFn: ({ signal }) => fetchThemeRotation({ horizon: "5d" }, { signal }),
    freshness: "slow",
    enabled: scope.hasThemeRotation,
  });
}

/** US sector ETF heatmap (the only market with a real sector breakdown feed). */
export function useHomeSectors(market: MarketTab) {
  const scope = homeMarketScope(market);
  return useResource<SectorHeatmapResponse>({
    queryKey: ["home", "sectors", market, "1d"],
    queryFn: ({ signal }) => fetchSectorHeatmap("1d", false, { signal }),
    freshness: "standard",
    isEmpty: (d) => !Array.isArray(d?.items) || d.items.length === 0,
    enabled: scope.hasSectors,
  });
}

/** Shadow-portfolio strategy performance. Backend remains the permission authority. */
export function useHomeAutopilot() {
  return useResource<EngineAutopilotStatusResponse>({
    queryKey: ["home", "autopilot-status"],
    queryFn: () => fetchShadowAutopilotStatus(),
    freshness: "standard",
  });
}

/** Portfolio risk diagnostics (annualized volatility / CVaR). */
export function useHomeRiskDiagnostics() {
  return useResource<PortfolioDiagnosticsResponse>({
    queryKey: ["home", "portfolio-diagnostics", "USD"],
    queryFn: () => fetchPortfolioDiagnostics("USD"),
    freshness: "slow",
  });
}

export interface StrategyRow {
  id: number;
  name: string;
  subtitle: string;
  returnPct: number | null;
  drawdownPct: number | null;
  drawdownBudgetPct: number | null;
  equity: number;
  initialCapital: number;
}

/** Top running strategies by cumulative return, straight from the autopilot fleet. */
export function pickTopStrategies(
  status: EngineAutopilotStatusResponse | undefined,
  limit = 3,
): StrategyRow[] {
  if (!status?.deployments?.length) return [];
  const live = status.deployments.filter((d) => !d.is_archived);
  return [...live]
    .sort((a, b) => {
      const at = a.total_virtual_trades > 0 ? 1 : 0;
      const bt = b.total_virtual_trades > 0 ? 1 : 0;
      if (at !== bt) return bt - at;
      if (at === 0) {
        const as = a.total_signals > 0 ? 1 : 0;
        const bs = b.total_signals > 0 ? 1 : 0;
        if (as !== bs) return bs - as;
      }
      return (b.total_return_pct ?? -Infinity) - (a.total_return_pct ?? -Infinity);
    })
    .slice(0, limit)
    .map((d) => ({
      id: d.id,
      name: d.name_zh || `策略 #${d.id}`,
      subtitle: `${d.classification === "FORMAL" ? "正式策略" : "研究观察"} · ${d.status === "RUNNING" ? "运行中" : d.status}`,
      returnPct: typeof d.total_return_pct === "number" ? d.total_return_pct : null,
      drawdownPct: typeof d.max_drawdown_pct === "number" ? d.max_drawdown_pct : null,
      drawdownBudgetPct:
        typeof d.max_drawdown_pct === "number" && typeof d.max_allowed_dd_pct === "number" && d.max_allowed_dd_pct > 0
          ? Math.min(100, Math.max(0, (d.max_drawdown_pct / d.max_allowed_dd_pct) * 100))
          : null,
      equity: d.current_equity,
      initialCapital: d.initial_capital,
    }));
}

export interface InsightRow {
  key: string;
  time: string | null;
  title: string;
  desc: string;
  tone: "positive" | "negative" | "caution" | "neutral";
}

function hhmm(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** 市场解读 rows composed from real regime + temperature payloads (no invented text). */
export function buildMarketReadRows(
  market: MarketTab,
  regime: MarketRegimeResponse | undefined,
  temperature: MarketTemperatureResponse | undefined,
): InsightRow[] {
  if (!homeMarketScope(market).hasMarketRead) return [];
  const rows: InsightRow[] = [];
  if (regime?.vix_regime?.available && regime.vix_regime.badge_zh) {
    rows.push({
      key: "vix",
      time: hhmm(regime.updated_at),
      title: `美股 VIX · ${regime.vix_regime.badge_zh}`,
      desc: `${regime.vix_regime.summary_zh || "波动率状态已更新。"} 来源：美股 VIX 期限结构。`,
      tone:
        regime.vix_regime.tone === "negative"
          ? "negative"
          : regime.vix_regime.tone === "positive"
            ? "positive"
            : "caution",
    });
  }
  if (regime?.cross_market_liquidity?.available && regime.cross_market_liquidity.badge_zh) {
    rows.push({
      key: "liquidity",
      time: hhmm(regime.updated_at),
      title: `跨市场流动性 · ${regime.cross_market_liquidity.badge_zh}`,
      desc: `${regime.cross_market_liquidity.summary_zh || "流动性状态已更新。"} 来源：美股市场体制接口。`,
      tone: regime.cross_market_liquidity.stress_level === "danger" ? "negative" : "neutral",
    });
  }
  const dims = temperature?.dimensions || [];
  const hot = dims.find((d) => d.key === "intraday_bubble_score");
  const bottom = dims.find((d) => d.key === "macro_bottom_score");
  if (hot) {
    rows.push({
      key: "intraday",
      time: hhmm(temperature?.updated_at),
      title: `美股温度 · ${hot.title_zh}：${Math.round(hot.score)} 分`,
      desc: `${hot.status_zh} 来源：纯美股四维温度计。`,
      tone: hot.score >= 70 ? "negative" : hot.score >= 50 ? "caution" : "positive",
    });
  }
  if (bottom) {
    rows.push({
      key: "bottom",
      time: hhmm(temperature?.updated_at),
      title: `美股温度 · ${bottom.title_zh}：${Math.round(bottom.score)} 分`,
      desc: `${bottom.status_zh} 来源：纯美股四维温度计。`,
      tone: bottom.score >= 60 ? "positive" : "neutral",
    });
  }
  return rows;
}

/** AI 观点 rows composed from the real rotation engine + news sentiment tally. */
export function buildAiViewRows(
  market: MarketTab,
  rotation: ThemeRotationResponse | undefined,
  news: MarketNewsResponse | undefined,
): InsightRow[] {
  const scope = homeMarketScope(market);
  const rows: InsightRow[] = [];
  if (scope.hasThemeRotation && rotation?.plain_takeaway_zh) {
    rows.push({
      key: "rotation",
      time: hhmm(rotation.as_of),
      title: `主题轮动 · ${rotation.horizon_label_zh}`,
      desc: rotation.plain_takeaway_zh,
      tone: "neutral",
    });
  }
  const topThemes = (!scope.hasThemeRotation ? [] : rotation?.themes || [])
    .filter((t) => typeof t.equal_weight_return_pct === "number")
    .sort((a, b) => (b.equal_weight_return_pct ?? 0) - (a.equal_weight_return_pct ?? 0))
    .slice(0, 2);
  for (const t of topThemes) {
    const pct = t.equal_weight_return_pct as number;
    rows.push({
      key: `theme-${t.theme_id}`,
      time: hhmm(rotation?.as_of),
      title: `${t.name_zh} ${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`,
      desc: t.plain_summary_zh || t.plain_desc_zh,
      tone: pct > 0 ? "positive" : pct < 0 ? "negative" : "neutral",
    });
  }
  if (scope.hasMarketNews && news?.sentiment_summary) {
    const sentimentPrefix = market === "us" ? "资讯情绪" : `${scope.label}资讯情绪`;
    rows.push({
      key: "sentiment",
      time: hhmm(news.as_of),
      title: `${sentimentPrefix}：${news.sentiment_summary.alignment_label_zh}`,
      desc:
        market === "us"
          ? `偏多 ${news.sentiment_summary.bullish_count} 条 · 偏空 ${news.sentiment_summary.bearish_count} 条 · 中性 ${news.sentiment_summary.neutral_count} 条（样本 ${news.count} 条）`
          : `来源：${scope.label}授权资讯；偏多 ${news.sentiment_summary.bullish_count} 条 · 偏空 ${news.sentiment_summary.bearish_count} 条 · 中性 ${news.sentiment_summary.neutral_count} 条（样本 ${news.count} 条）`,
      tone:
        news.sentiment_summary.alignment === "BEARISH"
          ? "negative"
          : news.sentiment_summary.alignment === "BULLISH"
            ? "positive"
            : "neutral",
    });
  }
  return rows;
}

export function useHomeInsightRows(market: MarketTab) {
  const { regime, temperature, scope } = useHomeMarketInsight(market);
  const rotation = useHomeRotation(market);
  const news = useHomeNews(market);
  return useMemo(
    () => ({
      marketRows: buildMarketReadRows(market, regime.data, temperature.data),
      aiRows: buildAiViewRows(market, rotation.data, news.data),
      marketRowsLoading: scope.hasMarketRead && (regime.loading || temperature.loading),
      marketRowsError: scope.hasMarketRead ? regime.errorMessage || temperature.errorMessage : null,
      aiRowsLoading: (scope.hasMarketNews && news.loading) || (scope.hasThemeRotation && rotation.loading),
      aiRowsError:
        (scope.hasMarketNews ? news.errorMessage : null) ||
        (scope.hasThemeRotation ? rotation.errorMessage : null),
      scope,
    }),
    [
      market,
      scope,
      regime.data,
      regime.loading,
      regime.errorMessage,
      temperature.data,
      temperature.loading,
      temperature.errorMessage,
      rotation.data,
      rotation.loading,
      rotation.errorMessage,
      news.data,
      news.loading,
      news.errorMessage,
    ],
  );
}

export { hhmm };
