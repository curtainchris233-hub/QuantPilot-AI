/** QuantPilot AI API client — trend domain module (split from lib/api.ts). */

import {
  QualityStatus,
  request,
} from "./core";

/* ------------------------------------------- K-Line Trend Workbench API */

export type ChanlunTime = string | number;

export type ChanlunBar = {
  idx: number;
  time: ChanlunTime;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  dif: number;
  dea: number;
  macd_hist: number;
};

export type ChanlunFractal = {
  type: "TOP" | "BOTTOM";
  m_idx: number;
  raw_idx: number;
  confirm_raw_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  fractal_high: number;
  fractal_low: number;
};

export type ChanlunStroke = {
  index: number;
  direction: "UP" | "DOWN";
  confirmed: boolean;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  start_price: number;
  end_price: number;
  high: number;
  low: number;
  bars_span: number;
  macd_area: number;
  abs_area: number;
  dif_peak: number;
};

export type ChanlunSegment = {
  index: number;
  direction: "UP" | "DOWN";
  confirmed: boolean;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  start_price: number;
  end_price: number;
  stroke_count: number;
};

export type ChanlunZhongshu = {
  index: number;
  label: string;
  zd: number;
  zg: number;
  dd: number;
  gg: number;
  mid: number;
  start_stroke_idx: number;
  end_stroke_idx: number;
  entry_stroke_idx: number | null;
  stroke_count: number;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  relation: "CONSOLIDATION" | "UP_TREND" | "DOWN_TREND" | string;
};

export type ChanlunPreset = "practical" | "strict" | "loose";

export type ChanlunDivergence = {
  kind: "TREND" | "CONSOLIDATION" | string;
  kind_label: string;
  side: "TOP" | "BOTTOM" | string;
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  area_ratio: number;
  zhongshu_label: string;
};

export type ChanlunPendingSignal = {
  code: "1B" | "2B" | "3B" | "1S" | "2S" | "3S" | string;
  name: string;
  side: "BUY" | "SELL";
  trigger_price: number;
  current_price: number;
  distance_pct: number;
  abs_distance_pct: number;
  stop_ref: number;
  stop_distance_pct: number;
  stop_price_delta_pct?: number;
  stop_direction_label_zh?: string;
  status: "TRIGGERED" | "FORMING" | "OBSERVING_DIVERGENCE" | "WAITING" | string;
  status_label_zh: string;
  condition_zh: string;
  zhongshu_label?: string | null;
  is_near: boolean;
};

export type ChanlunDiagnostics = {
  preset: ChanlunPreset | string;
  min_merged_bars: number;
  ma_trend_filter: boolean;
  ma_trend_period: number;
  raw_bars_count: number;
  merged_bars_count: number;
  containment_merge_ratio_pct: number;
  fractals_count: number;
  consecutive_same_dir_fractals: number;
  confirmed_strokes_count: number;
  forming_strokes_count: number;
  segments_count: number;
  zhongshu_count: number;
  trend_divergences_count: number;
  consolidation_divergences_count: number;
  signal_counts: Record<string, number>;
  invariants: {
    strokes_alternate: boolean;
    strokes_chronological: boolean;
    zhongshu_valid: boolean;
    all_passed: boolean;
  };
};

export type ChanlunSignal = {
  code: "1B" | "2B" | "3B" | "1S" | "2S" | "3S" | string;
  name: string;
  side: "BUY" | "SELL";
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  zhongshu_label?: string | null;
  divergence_kind?: "TREND" | "CONSOLIDATION" | string;
  divergence_label?: string;
  macd_area_ratio?: number;
  stop_ref?: number;
  stop_distance_pct?: number;
  stop_price_delta_pct?: number;
  stop_direction_label_zh?: string;
  quality_score?: number;
  quality_tier?: "HIGH" | "MEDIUM" | "LOW" | string;
  quality_breakdown?: {
    divergence_pts: number;
    zhongshu_pts: number;
    trend_pts: number;
    orderflow_bonus: number;
  };
  orderflow_resonance?: {
    confirmed: boolean;
    bonus_pts: number;
    event_kind?: string | null;
    label_zh: string;
    delta_source?: string;
  };
  filtered_by?: string[];
  reason: string;
};

export type ChanlunSignalEventStudyBucket = {
  settled_count: number;
  small_sample: boolean;
  win_rate_5b_pct: number | null;
  avg_net_ret_5b_pct: number | null;
  win_rate_10b_pct: number | null;
  avg_net_ret_10b_pct: number | null;
  win_rate_20b_pct: number | null;
  avg_net_ret_20b_pct: number | null;
  hit_2r_before_stop_pct: number | null;
  mean_mfe_pct: number | null;
  mean_mae_pct: number | null;
};

export type ChanlunSignalEventStudy = {
  entry_basis: "POST_CONFIRMATION_NEXT_OPEN" | string;
  entry_basis_label_zh: string;
  roundtrip_cost_pct: number;
  total_detected: number;
  settled_count: number;
  unsettled_count: number;
  small_sample: boolean;
  avg_confirmation_lag_bars: number | null;
  avg_entry_vs_extremum_pct: number | null;
  overall: ChanlunSignalEventStudyBucket;
  buy_signals: ChanlunSignalEventStudyBucket;
  sell_signals: ChanlunSignalEventStudyBucket;
  by_code: Record<string, ChanlunSignalEventStudyBucket>;
};

export type TimeframeStage = {
  interval: string;
  interval_label: string;
  available: boolean;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  stage_code: string;
  stage_label: string;
  zhongshu_relation: string;
  latest_zhongshu?: {
    label: string;
    zd: number;
    zg: number;
    dd: number;
    gg: number;
  } | null;
  active_stroke_dir: "UP" | "DOWN" | null;
  latest_signal: ChanlunSignal | null;
  last_close: number | null;
  summary: string;
};

export type MultiTimeframeResonance = {
  verdict: "STRONG_BULL" | "BULL_BIAS" | "NEUTRAL_RANGE" | "BEAR_AVOID" | "STRONG_BEAR" | "UNAVAILABLE" | string;
  verdict_label: string;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  score?: number;
  confidence: number;
  summary: string;
  degraded_note: string | null;
  levels: TimeframeStage[];
};

export type StructuralPlan = {
  symbol: string;
  currency: string;
  mode: "LONG_FIRST" | "BIDIRECTIONAL" | string;
  direction: "LONG" | "SHORT" | "FLAT" | "NONE" | string;
  action:
    | "LONG_SETUP"
    | "WAIT_TRIGGER"
    | "WAIT_PULLBACK"
    | "SHORT_SETUP"
    | "AVOID_OR_REDUCE"
    | "OBSERVE_RANGE"
    | "UNAVAILABLE"
    | string;
  action_label: string;
  entry_zone: [number, number] | null;
  trigger_price: number | null;
  trigger_condition: string;
  stop_loss: number | null;
  target_1: number | null;
  target_2: number | null;
  risk_reward_ratio: number | null;
  invalidation_condition: string | null;
  rationale: string;
  rule_disclosure_zh?: string | null;
  fallback_used?: string[] | null;
};

export type ReplayOutcome = {
  has_future: boolean;
  future_bars_count: number;
  status:
    | "HIT_TARGET_1"
    | "HIT_TARGET_2"
    | "HIT_STOP_LOSS"
    | "ENTRY_NOT_TRIGGERED"
    | "OPEN_AT_END"
    | "NO_ACTIVE_TRADE_PLAN"
    | "AT_LATEST_BAR"
    | string;
  entry_triggered?: boolean;
  entry_bar_offset?: number | null;
  entry_fill_price?: number | null;
  outcome_bar_offset?: number | null;
  outcome_label?: string | null;
  mfe_pct?: number;
  mae_pct?: number;
  forward_return_pct?: number;
  max_up_pct?: number;
  max_down_pct?: number;
  summary: string;
};

export type GhostBar = {
  idx: number;
  time: ChanlunTime;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type TrendSignalBookmark = {
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  code: string;
  name: string;
  side: "BUY" | "SELL";
  price: number;
  quality_score?: number;
};

export type TrendAnalysisResponse = {
  symbol: string;
  canonical_symbol: string;
  name: string;
  market: string;
  currency: string;
  market_timezone: string;
  requested_interval: string;
  effective_interval: string;
  interval_label: string;
  preset?: ChanlunPreset | string;
  ma_trend_filter?: boolean;
  degraded_interval_note: string | null;
  generated_at: string;
  data_quality: {
    quality_status: QualityStatus;
    source: string;
    fetched_at: string | null;
  };
  replay: {
    is_replay: boolean;
    cutoff_index: number;
    total_bars: number;
    cutoff_label: string;
    cutoff_close: number;
    cutoff_change_pct: number | null;
    remaining_future_bars: number;
    reveal_outcome: boolean;
    outcome: ReplayOutcome | null;
    ghost_future_bars: GhostBar[];
    signal_bookmarks: TrendSignalBookmark[];
  };
  chanlun: {
    preset?: ChanlunPreset | string;
    bars: ChanlunBar[];
    bars_count: number;
    merged_count: number;
    insufficient_data: boolean;
    fractals: ChanlunFractal[];
    strokes: ChanlunStroke[];
    segments: ChanlunSegment[];
    zhongshu: ChanlunZhongshu[];
    divergences?: ChanlunDivergence[];
    signals: ChanlunSignal[];
    pending?: ChanlunPendingSignal[];
    signal_stats?: ChanlunSignalEventStudy;
    diagnostics?: ChanlunDiagnostics;
  };
  primary_stage: TimeframeStage;
  resonance: MultiTimeframeResonance;
  plan: StructuralPlan;
};

export type WatchlistTrendRadarItem = {
  symbol: string;
  name: string;
  market: string;
  currency: string;
  available: boolean;
  last_close?: number | null;
  verdict: string;
  verdict_label: string;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  confidence?: number;
  levels_summary?: string;
  levels?: {
    interval: string;
    interval_label: string;
    stance: string;
    stage_label: string;
  }[];
  daily_stage_label?: string;
  zhongshu_relation?: string;
  latest_signal?: ChanlunSignal | null;
  pending_near?: {
    code: string;
    name: string;
    side: "BUY" | "SELL";
    trigger_price: number;
    distance_pct: number;
    abs_distance_pct: number;
    stop_ref: number;
    status_label_zh: string;
    zhongshu_label?: string | null;
  }[];
  plan_action?: string;
  plan_action_label?: string;
  entry_zone?: [number, number] | null;
  stop_loss?: number | null;
  target_1?: number | null;
};

export type WatchlistTrendSummary = {
  scanned_at: string;
  count: number;
  new_alerts_count: number;
  unread_alerts_count: number;
  new_alerts: {
    id: number;
    symbol: string;
    change_type: string;
    severity: string;
    title: string;
    summary: string;
    new_state_label: string;
  }[];
  items: WatchlistTrendRadarItem[];
};

export type TrendAlertItem = {
  id: number;
  symbol: string;
  change_type: string;
  severity: "HIGH" | "MEDIUM" | "INFO" | string;
  title: string;
  summary: string;
  prev_state_label: string | null;
  new_state_label: string;
  is_read: boolean;
  webhook_sent: boolean;
  created_at: string;
};

export type TrendAlertsResponse = {
  unread_count: number;
  count: number;
  items: TrendAlertItem[];
};

export type WebhookSettingsPublic = {
  enabled: boolean;
  configured: boolean;
  provider: string;
  url_masked: string;
  telegram_chat_id: string;
  supported_providers: string[];
  updated_at: string | null;
};

export function fetchTrendAnalysis(
  symbol: string,
  params?: {
    interval?: string;
    period?: string;
    cutoff_index?: number | null;
    allow_short?: boolean;
    reveal_outcome?: boolean;
    preset?: ChanlunPreset;
    ma_filter?: boolean;
    refresh?: boolean;
    signal?: AbortSignal;
  },
): Promise<TrendAnalysisResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.interval) qs.set("interval", params.interval);
  if (params?.period) qs.set("period", params.period);
  if (params?.cutoff_index !== undefined && params?.cutoff_index !== null) {
    qs.set("cutoff_index", String(params.cutoff_index));
  }
  if (params?.allow_short) qs.set("allow_short", "true");
  if (params?.reveal_outcome) qs.set("reveal_outcome", "true");
  if (params?.preset && params.preset !== "practical") qs.set("preset", params.preset);
  if (params?.ma_filter) qs.set("ma_filter", "true");
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<TrendAnalysisResponse>(`/api/trend/analyze/${sym}${suffix}`, {
    timeoutMs: 45_000,
    signal: params?.signal,
  });
}

export function fetchWatchlistTrendSummary(refresh = false): Promise<WatchlistTrendSummary> {
  const qs = refresh ? "?refresh=true" : "";
  return request<WatchlistTrendSummary>(`/api/trend/watchlist/summary${qs}`, {
    timeoutMs: 60_000,
  });
}

export function scanWatchlistTrends(refresh = true): Promise<WatchlistTrendSummary> {
  return request<WatchlistTrendSummary>("/api/trend/watchlist/scan", {
    method: "POST",
    body: JSON.stringify({ refresh }),
    timeoutMs: 60_000,
  });
}

export function fetchTrendAlerts(unreadOnly = false, limit = 40): Promise<TrendAlertsResponse> {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (unreadOnly) qs.set("unread_only", "true");
  return request<TrendAlertsResponse>(`/api/trend/alerts?${qs.toString()}`);
}

export function markTrendAlertsRead(payload: {
  alert_id?: number;
  all?: boolean;
}): Promise<{ updated: number; unread_count: number }> {
  return request("/api/trend/alerts/mark-read", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchWebhookSettings(): Promise<WebhookSettingsPublic> {
  return request<WebhookSettingsPublic>("/api/settings/webhook");
}

export function updateWebhookSettings(payload: {
  enabled?: boolean;
  provider?: string;
  url?: string;
  telegram_chat_id?: string;
  clear_url?: boolean;
}): Promise<{ status: string; webhook: WebhookSettingsPublic; message: string }> {
  return request("/api/settings/webhook", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function testWebhookPush(payload?: {
  provider?: string;
  url?: string;
  telegram_chat_id?: string;
}): Promise<{ ok: boolean; provider: string; message: string }> {
  return request("/api/settings/webhook/test", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 15_000,
  });
}


/* --------------------------------------- Multi-timeframe analysis (ST-02) */

export type TrendTimeframeDimension = {
  state?: string | null;
  label_zh?: string | null;
  [key: string]: unknown;
};

export type TrendTimeframeItem = {
  interval: string;
  label_zh: string;
  available: boolean;
  reason_zh?: string | null;
  bars_count: number;
  last_closed_at?: string | null;
  close?: number | null;
  trend: TrendTimeframeDimension & { ema20?: number | null; ema60?: number | null };
  momentum: TrendTimeframeDimension & { rsi14?: number | null; roc10_pct?: number | null };
  volatility: TrendTimeframeDimension & { atr14?: number | null; atr14_pct?: number | null };
  structure: TrendTimeframeDimension & { higher_highs?: boolean | null; higher_lows?: boolean | null };
  quality: string;
};

export type TrendTimeframesResponse = {
  symbol: string;
  canonical_symbol: string;
  name?: string | null;
  market: string;
  currency?: string | null;
  generated_at: string;
  timeframes: TrendTimeframeItem[];
  note_zh?: string | null;
};

/** 逐周期分析：只用已闭合 K 线；缺数据时后端返回 available=false，不补默认值。 */
export function fetchTrendTimeframes(
  symbol: string,
  params?: { intervals?: string[]; signal?: AbortSignal },
): Promise<TrendTimeframesResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.intervals?.length) qs.set("intervals", params.intervals.join(","));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<TrendTimeframesResponse>(`/api/trend/timeframes/${sym}${suffix}`, {
    timeoutMs: 45_000,
    signal: params?.signal,
  });
}
