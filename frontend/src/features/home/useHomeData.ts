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
import type { MarketTab } from "@/lib/markets";

const NEWS_SCOPE: Record<MarketTab, "all" | "us" | "hk" | "cn" | "macro"> = {
  us: "us",
  hk: "hk",
  cn: "cn",
  crypto: "all",
};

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
  return useResource<MarketNewsResponse>({
    queryKey: ["home", "news", market],
    queryFn: ({ signal }) => fetchMarketNews({ scope: NEWS_SCOPE[market], limit: 12, signal }),
    freshness: "standard",
    isEmpty: (d) => !Array.isArray(d?.items) || d.items.length === 0,
  });
}

/** Market regime + temperature — powers the 市场解读 / AI 观点 tabs. */
export function useHomeMarketInsight() {
  const regime = useResource<MarketRegimeResponse>({
    queryKey: ["home", "market-regime"],
    queryFn: () => fetchMarketRegime(false),
    freshness: "standard",
  });
  const temperature = useResource<MarketTemperatureResponse>({
    queryKey: ["home", "market-temperature"],
    queryFn: () => fetchMarketTemperature(false),
    freshness: "standard",
  });
  return { regime, temperature };
}

/** Real theme rotation — powers the AI 观点 tab. */
export function useHomeRotation() {
  return useResource<ThemeRotationResponse>({
    queryKey: ["home", "theme-rotation"],
    queryFn: ({ signal }) => fetchThemeRotation({ horizon: "5d" }, { signal }),
    freshness: "slow",
  });
}

/** Per-market sector/category ETF heatmap (US SPDR, HKEX, A-share ETFs, Crypto categories). */
export function useHomeSectors(market: MarketTab = "us") {
  return useResource<SectorHeatmapResponse>({
    queryKey: ["home", "sectors", "1d", market],
    queryFn: ({ signal }) => fetchSectorHeatmap("1d", false, { signal, market }),
    freshness: "standard",
    isEmpty: (d) => !Array.isArray(d?.items) || d.items.length === 0,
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
  regime: MarketRegimeResponse | undefined,
  temperature: MarketTemperatureResponse | undefined,
): InsightRow[] {
  const rows: InsightRow[] = [];
  if (regime?.vix_regime?.available && regime.vix_regime.badge_zh) {
    rows.push({
      key: "vix",
      time: hhmm(regime.updated_at),
      title: regime.vix_regime.badge_zh,
      desc: regime.vix_regime.summary_zh || "波动率状态已更新。",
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
      title: regime.cross_market_liquidity.badge_zh,
      desc: regime.cross_market_liquidity.summary_zh || "",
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
      title: `${hot.title_zh}：${Math.round(hot.score)} 分`,
      desc: hot.status_zh,
      tone: hot.score >= 70 ? "negative" : hot.score >= 50 ? "caution" : "positive",
    });
  }
  if (bottom) {
    rows.push({
      key: "bottom",
      time: hhmm(temperature?.updated_at),
      title: `${bottom.title_zh}：${Math.round(bottom.score)} 分`,
      desc: bottom.status_zh,
      tone: bottom.score >= 60 ? "positive" : "neutral",
    });
  }
  return rows;
}

/** AI 观点 rows composed from the real rotation engine + news sentiment tally. */
export function buildAiViewRows(
  rotation: ThemeRotationResponse | undefined,
  news: MarketNewsResponse | undefined,
): InsightRow[] {
  const rows: InsightRow[] = [];
  if (rotation?.plain_takeaway_zh) {
    rows.push({
      key: "rotation",
      time: hhmm(rotation.as_of),
      title: `主题轮动 · ${rotation.horizon_label_zh}`,
      desc: rotation.plain_takeaway_zh,
      tone: "neutral",
    });
  }
  const topThemes = (rotation?.themes || [])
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
  if (news?.sentiment_summary) {
    rows.push({
      key: "sentiment",
      time: hhmm(news.as_of),
      title: `资讯情绪：${news.sentiment_summary.alignment_label_zh}`,
      desc: `偏多 ${news.sentiment_summary.bullish_count} 条 · 偏空 ${news.sentiment_summary.bearish_count} 条 · 中性 ${news.sentiment_summary.neutral_count} 条（样本 ${news.count} 条）`,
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

export function useHomeInsightRows() {
  const { regime, temperature } = useHomeMarketInsight();
  const rotation = useHomeRotation();
  const news = useHomeNews("us");
  return useMemo(
    () => ({
      marketRows: buildMarketReadRows(regime.data, temperature.data),
      aiRows: buildAiViewRows(rotation.data, news.data),
    }),
    [regime.data, temperature.data, rotation.data, news.data],
  );
}

export { hhmm };
