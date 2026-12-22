import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";
import type { V2MarketRegime } from "./workbench";

export type V2MarketDiscoveryFilters = WithDefaults<"V2MarketDiscoveryFilters", "market" | "q">;

export type V2SectorLeaderItem = WithDefaults<"V2SectorLeaderItem">;

export type V2MarketSectorItem = Replace<WithDefaults<"V2MarketSectorItem">, {
  leaders: V2SectorLeaderItem[];
}>;

export type V2FrontierThemeItem = WithDefaults<"V2FrontierThemeItem">;

export type V2DiscoveryStrategySignal = Schema<"V2DiscoveryStrategySignal">;

export type V2DiscoveryInstrumentItem = Replace<DefaultedExcept<"V2DiscoveryInstrumentItem", "as_of_date">, {
  regime: V2MarketRegime;
  strategy_signals: V2DiscoveryStrategySignal[];
}>;

export type V2MarketDiscoveryResponse = Replace<WithDefaults<"V2MarketDiscoveryResponse">, {
  filters: V2MarketDiscoveryFilters;
  sectors: V2MarketSectorItem[];
  frontier_themes: V2FrontierThemeItem[];
  instruments: V2DiscoveryInstrumentItem[];
}>;

export function fetchMarketDiscovery(
  params?: { market?: string; theme?: string | null; q?: string },
  signal?: AbortSignal,
): PageResult<V2MarketDiscoveryResponse> {
  return pageResult(openapiClient.GET("/api/v2/market/discovery", {
    query: { market: params?.market, theme: params?.theme, q: params?.q },
    signal,
  }));
}
