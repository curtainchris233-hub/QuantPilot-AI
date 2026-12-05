/** QuantPilot AI API client — intelligence domain module (split from lib/api.ts). */

import {
  request,
} from "./core";

/* ------------------------------------------- v4.6 Market Intelligence API */

export type DataSourceRegistryEntry = {
  source_id: string;
  name_zh: string;
  tier: "S0" | "S1" | "S2" | "S3" | string;
  tier_label_zh: string;
  entitlement: "PUBLIC_SOURCE" | "USER_KEY_OPTIONAL" | "LOCAL_PRIVATE" | "UNAVAILABLE" | string;
  configured: boolean;
  available: boolean;
  authorization_status: "VERIFIED_PUBLIC" | "LICENSED" | "USER_AUTHORIZED" | "NOT_VERIFIED" | "PROHIBITED" | "UNREGISTERED" | "LOCAL_PRIVATE" | "UNAVAILABLE" | string;
  authorization_label_zh: string;
  authorization_note_zh: string;
  access_scope: "PUBLIC_DISPLAY" | "RESEARCH_ONLY" | "PROHIBITED" | "EXTERNAL_LINK_ONLY" | "OPTIONAL_UNVERIFIED" | "NOT_REGISTERED" | "LOCAL_PRIVATE" | "UNLICENSED" | string;
  access_scope_label_zh: string;
  public_display_allowed: boolean;
  research_network_allowed: boolean;
  production_network_allowed: boolean;
  fallback_allowed: boolean;
  markets: string[];
  market_labels_zh: string[];
  delay_label_zh: string;
  capabilities_zh: string[];
  plain_summary_zh: string;
  limitations_zh: string;
  formal_signal_eligible: boolean;
};

export type DataSourceCatalogResponse = {
  as_of: string;
  view_scope?: "public" | "owner" | string;
  private_sources_included?: boolean;
  summary_zh: string;
  honesty_pledge_zh: string;
  tiers: Array<{ code: string; label_zh: string; plain_desc_zh: string }>;
  access_scopes?: Array<{ code: string; label_zh: string; plain_desc_zh: string }>;
  counts: {
    total: number;
    display_authorized: number;
    research_only: number;
    prohibited: number;
    not_registered: number;
    optional_configured: number;
    local_private: number;
    unlicensed_paid: number;
  };
  sources: DataSourceRegistryEntry[];
  live_provider_health?: Record<string, unknown>;
};

export type ThemeRotationRow = {
  theme_id: string;
  name_zh: string;
  short_name_zh: string;
  version: string;
  plain_desc_zh: string;
  horizon: string;
  rank: number | null;
  equal_weight_return_pct: number | null;
  weighted_return_pct: number | null;
  relative_strength_pct: number | null;
  benchmark_symbol: string;
  benchmark_return_pct: number | null;
  breadth: {
    advancing: number;
    declining: number;
    flat: number;
    missing: number;
    valid: number;
    total: number;
    advancing_ratio_pct: number | null;
  };
  top3_contribution_pct: number | null;
  breadth_pattern: string;
  breadth_pattern_zh: string;
  coverage_ratio: number;
  eligible_for_ranking: boolean;
  quality_status: string;
  plain_summary_zh: string;
  leaders: Array<{ symbol: string; name_zh: string; return_pct: number | null }>;
  laggards: Array<{ symbol: string; name_zh: string; return_pct: number | null }>;
  constituents: Array<{
    symbol: string;
    name_zh: string;
    role_zh: string;
    market: string;
    return_pct: number | null;
    available: boolean;
  }>;
};

export type ThemeOverlapWarning = {
  theme_id: string;
  theme_name_zh: string;
  matched_symbols: string[];
  matched_count: number;
  portfolio_share_pct: number;
  severity: "HIGH" | "MODERATE" | string;
  plain_warning_zh: string;
};

export type ThemeRotationResponse = {
  as_of: string;
  theme_version: string;
  horizon: "1d" | "5d" | "20d" | "60d" | string;
  horizon_label_zh: string;
  benchmark_symbol: string;
  benchmark_return_pct: number | null;
  plain_takeaway_zh: string;
  honesty_note_zh: string;
  themes: ThemeRotationRow[];
  sectors: Array<{
    symbol: string;
    name_zh: string;
    short_name_zh: string;
    return_pct: number | null;
    relative_strength_pct: number | null;
    available: boolean;
  }>;
  overlap_warnings: ThemeOverlapWarning[];
};

export type AnomalyRadarItem = {
  event_id: string;
  symbol: string;
  event_type: string;
  research_state: string;
  is_formal_signal: boolean;
  severity: "HIGH" | "MEDIUM" | "INFO" | string;
  title_zh: string;
  plain_summary_zh: string;
  plain_disclaimer_zh: string;
  tags_zh?: string[];
  is_notable?: boolean;
  activity_score?: number;
  close?: number;
  return_1d_pct?: number;
  gap_pct?: number;
  event_time_utc: string;
  published_at_utc: string;
  evidence_items: Array<{ label_zh: string; value: string }>;
  technical_metrics: {
    rvol?: number | null;
    rvol_basis?: string;
    robust_z?: number | null;
    atr_multiple?: number | null;
    low_liquidity?: boolean;
    split_or_action_flag?: boolean;
    [key: string]: unknown;
  };
  caveats_zh: string[];
};

export type AnomalyRadarResponse = {
  as_of: string;
  scanned_count: number;
  evaluated_count: number;
  notable_count: number;
  research_state: string;
  is_formal_signal: boolean;
  plain_summary_zh: string;
  honesty_note_zh: string;
  items: AnomalyRadarItem[];
};

export type CompanyEventsResponse = {
  as_of: string;
  symbol: string;
  market: string;
  cik?: string | null;
  quality_status: string;
  source_tier: string;
  source_authorization_status?: string;
  public_display_allowed?: boolean;
  plain_summary_zh: string;
  themes: Array<{
    theme_id: string;
    name_zh: string;
    short_name_zh: string;
    role_zh: string;
    evidence_zh: string;
  }>;
  official_links: Array<{ label_zh: string; url: string; source_tier: string }>;
  filings: Array<{
    event_id: string;
    form: string;
    label_zh: string;
    plain_summary_zh: string;
    report_period?: string | null;
    filing_date?: string | null;
    url: string;
  }>;
  insider_transactions: Array<{
    transaction_code: string;
    is_open_market: boolean;
    is_discretionary: boolean;
    is_10b5_1_plan: boolean;
    direction: string;
    label_zh: string;
    plain_meaning_zh: string;
    insider_name: string;
    insider_title: string;
    shares?: number | null;
    estimated_value_usd?: number | null;
    transaction_date?: string | null;
  }>;
  insider_reading_guide_zh: string;
  analyst_consensus: {
    status: string;
    consensus_eps: number | null;
    target_price_mean: number | null;
    analyst_count: number | null;
    plain_note_zh: string;
  };
};

export type IndustryKpiItem = {
  metric_id: string;
  theme_id: string;
  theme_name_zh: string;
  name_zh: string;
  unit_zh: string;
  frequency_zh: string;
  source_name: string;
  source_tier: string;
  source_url: string;
  data_status: string;
  latest_period: string;
  trend_direction: string;
  trend_label_zh: string;
  key_facts_zh: string[];
  plain_takeaway_zh: string;
  related_symbols: string[];
  observations: Array<{ period: string; value_display: string; note_zh: string }>;
};

export type IndustryKpiResponse = {
  as_of: string;
  version: string;
  count: number;
  plain_summary_zh: string;
  items: IndustryKpiItem[];
};

export type ShortOtcResponse = {
  as_of: string;
  symbol: string;
  market: string;
  applicable: boolean;
  quality_status: string;
  plain_summary_zh: string;
  short_interest: {
    available: boolean;
    title_zh?: string;
    short_percent_of_float: number | null;
    days_to_cover: number | null;
    settlement_date: string | null;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  short_sale_volume: {
    available: boolean;
    title_zh?: string;
    short_volume_ratio_pct: number | null;
    trade_date: string | null;
    is_net_short_opening: boolean;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  weekly_ats: {
    available: boolean;
    title_zh?: string;
    is_realtime_dark_pool: boolean;
    official_lag_weeks: number | null;
    ats_volume_share_pct: number | null;
    week_ending: string | null;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  anti_misleading_warning_zh: string;
  official_reference_url?: string;
};

export function fetchDataSourceCatalog(
  opts?: { signal?: AbortSignal },
): Promise<DataSourceCatalogResponse> {
  return request<DataSourceCatalogResponse>("/api/intelligence/data-catalog", {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchThemeRotation(
  params?: { horizon?: "1d" | "5d" | "20d" | "60d"; include_sectors?: boolean; refresh?: boolean },
  opts?: { signal?: AbortSignal },
): Promise<ThemeRotationResponse> {
  const qs = new URLSearchParams();
  if (params?.horizon) qs.set("horizon", params.horizon);
  if (params?.include_sectors !== undefined) qs.set("include_sectors", String(params.include_sectors));
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<ThemeRotationResponse>(`/api/intelligence/rotation${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export function fetchAnomalyRadar(
  params?: { symbols?: string[]; only_notable?: boolean; limit?: number },
  opts?: { signal?: AbortSignal },
): Promise<AnomalyRadarResponse> {
  const qs = new URLSearchParams();
  if (params?.symbols && params.symbols.length > 0) qs.set("symbols", params.symbols.join(","));
  if (params?.only_notable !== undefined) qs.set("only_notable", String(params.only_notable));
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<AnomalyRadarResponse>(`/api/intelligence/anomalies${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export function fetchCompanyEvents(
  symbol: string,
  opts?: { limit?: number; signal?: AbortSignal },
): Promise<CompanyEventsResponse> {
  const qs = opts?.limit ? `?limit=${opts.limit}` : "";
  return request<CompanyEventsResponse>(
    `/api/intelligence/company-events/${encodeURIComponent(symbol.trim().toUpperCase())}${qs}`,
    { signal: opts?.signal, timeoutMs: 20_000 },
  );
}

export function fetchIndustryKpis(
  params?: { theme_id?: string; symbol?: string },
  opts?: { signal?: AbortSignal },
): Promise<IndustryKpiResponse> {
  const qs = new URLSearchParams();
  if (params?.theme_id) qs.set("theme_id", params.theme_id);
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<IndustryKpiResponse>(`/api/intelligence/industry-kpis${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchShortOtc(
  symbol: string,
  opts?: { signal?: AbortSignal },
): Promise<ShortOtcResponse> {
  return request<ShortOtcResponse>(
    `/api/intelligence/short-otc/${encodeURIComponent(symbol.trim().toUpperCase())}`,
    { signal: opts?.signal, timeoutMs: 20_000 },
  );
}

