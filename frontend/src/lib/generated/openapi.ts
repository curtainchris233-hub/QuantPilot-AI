/* eslint-disable */
/* AUTO-GENERATED FROM openapi/openapi.json — DO NOT EDIT MANUALLY */

export const OPENAPI_VERSION = "3.1.0" as const;
export const OPENAPI_INFO = {
  title: "QuantPilot AI",
  version: "2.0.0",
} as const;

export interface components {
  schemas: {
    ActiveSignalsResponse: {
      account_equity?: number | null;
      as_of?: string | null;
      cache?: Record<string, unknown> | null;
      errors?: Array<Record<string, unknown>>;
      evaluated_count?: number;
      failed_count?: number;
      l1_risk_exits?: Array<components["schemas"]["SignalItemSchema"]>;
      l2_trade_opportunities?: Array<components["schemas"]["SignalItemSchema"]>;
      l3_watchlist?: Array<components["schemas"]["SignalItemSchema"]>;
      total_count?: number;
      [key: string]: unknown;
    };
    AggregatedPortfolioResponse: {
      accounts?: Array<Record<string, unknown>>;
      accounts_count: number;
      as_of: string;
      pending_confirm_count?: number;
      positions?: Array<Record<string, unknown>>;
      risk_policy?: Record<string, unknown>;
      totals_by_currency?: Record<string, unknown>;
      [key: string]: unknown;
    };
    AnomalyRadarResponse: {
      as_of: string;
      evaluated_count: number;
      honesty_note_zh: string;
      is_formal_signal: boolean;
      items?: Array<Record<string, unknown>>;
      notable_count: number;
      plain_summary_zh: string;
      research_state: string;
      scanned_count: number;
      [key: string]: unknown;
    };
    ApiErrorDetail: {
      code?: string | null;
      message?: string | null;
      [key: string]: unknown;
    };
    ApiErrorEnvelope: {
      code?: string | null;
      detail: components["schemas"]["ApiErrorDetail"] | string | Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    AppConfigEnvelopeResponse: {
      config?: Record<string, unknown>;
      persisted: boolean;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      setting_scopes?: Record<string, "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {})> | null;
      [key: string]: unknown;
    };
    AppConfigUpdateResponse: {
      config?: Record<string, unknown>;
      message: string;
      persisted: boolean;
      rejected_keys?: unknown | null;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      status: string;
      [key: string]: unknown;
    };
    ArchiveDeleteResponse: {
      archived?: boolean | null;
      bot_id?: number | null;
      deleted: boolean;
      preserved_in_ledger?: boolean | null;
      session_id?: number | null;
      [key: string]: unknown;
    };
    BacktestRunResponse: {
      benchmark?: Record<string, unknown>;
      benchmark_error?: string | null;
      benchmark_mode?: string | null;
      completed_at?: string | null;
      data_as_of?: string | null;
      data_contract?: Record<string, unknown>;
      equity_curve?: Array<Record<string, unknown>>;
      execution_rules?: Record<string, unknown> | null;
      execution_stage?: string;
      experiment_trial?: Record<string, unknown> | null;
      gate?: Record<string, unknown> | null;
      metrics?: Record<string, unknown>;
      period?: unknown;
      request?: Record<string, unknown> | null;
      research_verdict?: Record<string, unknown> | null;
      result_id: string;
      runtime?: Record<string, unknown>;
      strategy?: Record<string, unknown>;
      success: boolean;
      trades?: Array<Record<string, unknown>>;
      workflow?: Record<string, unknown>;
      [key: string]: unknown;
    };
    BacktestRuntimeHealthResponse: {
      cache_ttl_sec?: number;
      checked_at_utc: string;
      dependencies?: Record<string, unknown>;
      error_code?: string | null;
      implementation?: string | null;
      message_zh: string;
      missing_dependencies?: Array<string>;
      probe_exit_code?: number | null;
      python_version?: string | null;
      ready: boolean;
      status: string;
      [key: string]: unknown;
    };
    BarIdentity: {
      adjustment: string;
      asset_type: string;
      available_at_utc: string;
      bar_end_utc: string;
      bar_start_utc: string;
      closed: boolean;
      dataset_version: string;
      exchange_timezone: string;
      fetched_at_utc: string;
      instrument_id: string;
      interval: string;
      market: string;
      quality: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {});
      quote_currency: string;
      session_date: string;
      source_id: string;
      symbol: string;
      venue: string;
      [key: string]: unknown;
    };
    BarItem: {
      adj_close?: number | null;
      adjustment?: string | null;
      amount?: number | null;
      asset_type?: string | null;
      available_at_utc?: string | null;
      bar_end_utc?: string | null;
      bar_start_utc?: string | null;
      close: number;
      closed?: boolean | null;
      dataset_version?: string | null;
      date: string;
      exchange_timezone?: string | null;
      fetched_at_utc?: string | null;
      high: number;
      instrument_id?: string | null;
      interval?: string | null;
      low: number;
      market?: string | null;
      open: number;
      quality?: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {}) | null;
      quote_currency?: string | null;
      session_date?: string | null;
      source_id?: string | null;
      symbol?: string | null;
      turnover_rate?: number | null;
      venue?: string | null;
      volume: number;
      [key: string]: unknown;
    };
    BatchRunSummaryResponse: {
      processed: number;
      results?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    BatchValidateResponse: {
      completed_at: string;
      count: number;
      leaderboard?: Array<Record<string, unknown>>;
      period: string;
      portfolio_allocation?: Record<string, unknown> | null;
      strategy_id: string;
      succeeded_count: number;
      [key: string]: unknown;
    };
    BlsMacroSnapshotResponse: {
      available?: boolean;
      citation?: string | null;
      error?: string | null;
      indicators?: Record<string, Record<string, unknown>>;
      retrieved_at?: string | null;
      series_count?: number;
      source?: string;
      [key: string]: unknown;
    };
    BrokerAccountDeleteResponse: {
      account_id: number;
      deleted: boolean;
      [key: string]: unknown;
    };
    BrokerAccountMutationResponse: {
      account: Record<string, unknown>;
      status: string;
      [key: string]: unknown;
    };
    BrokerAccountSyncResponse: {
      account: Record<string, unknown>;
      ok: boolean;
      snapshot?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    BrokerAccountTestResponse: {
      broker_type?: string | null;
      environment?: string | null;
      latency_ms?: number | null;
      message?: string | null;
      ok: boolean;
      [key: string]: unknown;
    };
    BrokerAccountsListResponse: {
      accounts?: Array<Record<string, unknown>>;
      catalog?: Array<Record<string, unknown>>;
      count: number;
      [key: string]: unknown;
    };
    CashParkingResponse: {
      attribution?: Record<string, unknown>;
      completed_at: string;
      equity_curve?: Array<Record<string, unknown>>;
      mode: string;
      parked_metrics?: Record<string, unknown>;
      parking?: Record<string, unknown>;
      period: string;
      satellite_symbols?: Array<string> | null;
      strategy_id?: string | null;
      success: boolean;
      symbol?: string | null;
      unparked_metrics?: Record<string, unknown>;
      [key: string]: unknown;
    };
    CnConvertibleBondsResponse: {
      available?: boolean;
      count?: number;
      items?: Array<Record<string, unknown>>;
      note_zh?: string | null;
      source?: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    CnDragonTigerResponse: {
      available?: boolean;
      date?: string | null;
      institution?: Record<string, unknown> | null;
      note_zh?: string | null;
      records?: Array<Record<string, unknown>>;
      seats?: Record<string, Array<Record<string, unknown>>> | null;
      source?: string;
      stocks?: Array<Record<string, unknown>>;
      symbol?: string | null;
      total_records?: number;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    CnFuturesSnapshotResponse: {
      a50?: Record<string, unknown> | null;
      available?: boolean;
      kline?: Array<Record<string, unknown>>;
      note_zh?: string | null;
      quotes?: Array<Record<string, unknown>>;
      sge_spot?: Record<string, unknown> | null;
      source?: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    CnInvestorQaResponse: {
      available?: boolean;
      items?: Array<Record<string, unknown>>;
      note_zh?: string | null;
      platform?: string;
      symbol: string;
      [key: string]: unknown;
    };
    CnLimitBoardResponse: {
      available?: boolean;
      break_rate_pct?: number | null;
      date?: string | null;
      dt_count?: number;
      ladder?: Record<string, number>;
      max_height?: number;
      note_zh?: string | null;
      pools?: Record<string, Array<Record<string, unknown>>> | null;
      promotion_rate_pct?: number | null;
      source?: string;
      updated_at?: string | null;
      yzt_count?: number;
      zb_count?: number;
      zt_count?: number;
      [key: string]: unknown;
    };
    CompactRegimeCell: {
      expectancy_r?: number | null;
      key: string;
      label_zh: string;
      oos_sharpe?: number | null;
      status: "VALID" | "THROTTLE" | "INSUFFICIENT_EVIDENCE";
    };
    CompanyEventsResponse: {
      analyst_consensus?: Record<string, unknown>;
      as_of: string;
      cik?: string | null;
      filings?: Array<Record<string, unknown>>;
      insider_reading_guide_zh: string;
      insider_transactions?: Array<Record<string, unknown>>;
      investor_qa?: Array<Record<string, unknown>>;
      market: string;
      official_links?: Array<Record<string, unknown>>;
      plain_summary_zh: string;
      quality_status: string;
      source_tier: string;
      symbol: string;
      themes?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    CompareStrategiesRequest: {
      strategy_ids: Array<string>;
    };
    CompareStrategiesResponse: {
      metric_comparisons: Array<components["schemas"]["MetricComparisonRow"]>;
      regime_side_by_side: Array<components["schemas"]["RegimeComparisonRow"]>;
      strategies: Array<components["schemas"]["StrategyComparisonRecord"]>;
      strategy_ids: Array<string>;
      trade_off_notes: Array<string>;
    };
    ComparisonRegistryResponse: {
      core_family_count?: number;
      execution_model_version: string;
      frozen_thresholds: Record<string, unknown>;
      indicator_manifest_hash: string;
      revoked_count: number;
      schema_version?: string;
      strategies: Array<components["schemas"]["StrategyComparisonRecord"]>;
      total_strategies: number;
      validated_count: number;
      validated_label: string;
    };
    ConsumerCapabilities: {
      alerts_a09?: boolean;
      backtest?: boolean;
      chart_marker_mode?: "DIRECT_BAR_SIGNALS" | "PORTFOLIO_REBALANCE_MARKER" | "PAIR_SPREAD_ONLY";
      market_scan?: boolean;
      paper_shadow?: boolean;
      scorecard_tracks?: Array<string>;
      [key: string]: unknown;
    };
    CostPillar: {
      breakeven_cost_mult?: number | null;
      commission_model: string;
      cost_drag_pct?: number | null;
      execution_model_version: string;
      gross_return_pct?: number | null;
      net_return_pct?: number | null;
      round_trip_cost_1x_pct: number;
      stress_1x_r?: number | null;
      stress_2x_r?: number | null;
      stress_3x_r?: number | null;
    };
    CoverageLevelSummary: {
      coverage_pct?: number | null;
      definition_zh: string;
      denominator: number;
      eligible_coverage_pct?: number | null;
      eligible_denominator: number;
      eligible_numerator: number;
      exclusion_counts?: Record<string, number>;
      label_zh: string;
      level: string;
      numerator: number;
      source_coverage_pct?: number | null;
      source_denominator?: number;
      source_eligible_coverage_pct?: number | null;
      source_eligible_denominator?: number;
      source_eligible_numerator?: number;
      source_exclusion_counts?: Record<string, number>;
      source_numerator?: number;
      [key: string]: unknown;
    };
    CoverageMarketSection: {
      additional_catalog_count?: number;
      catalog_count: number;
      levels: Record<string, components["schemas"]["CoverageLevelSummary"]>;
      market_code: string;
      market_label_zh: string;
      source_identity_count?: number;
      source_market_counts?: Record<string, number>;
      [key: string]: unknown;
    };
    DailyBriefResponse: {
      calendar_mode?: string | null;
      data_note?: string | null;
      date?: string | null;
      deliveries?: Array<Record<string, unknown>> | null;
      generated_at?: string | null;
      html?: string | null;
      l1_count?: number | null;
      l2_count?: number | null;
      l3_count?: number | null;
      markdown?: string | null;
      market_overview?: Record<string, unknown> | null;
      message?: string | null;
      report?: Record<string, unknown> | null;
      status: string;
      [key: string]: unknown;
    };
    DailyReportDeliveriesResponse: {
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    DailyReportDetailResponse: {
      calendar_mode?: string | null;
      date: string;
      deliveries?: Array<Record<string, unknown>>;
      generated_at?: string | null;
      html?: string | null;
      id: number;
      l1_count?: number;
      l2_count?: number;
      l3_count?: number;
      markdown?: string | null;
      market_overview?: Record<string, unknown> | null;
      report?: Record<string, unknown> | null;
      text?: string | null;
      [key: string]: unknown;
    };
    DailyReportGenerateResponse: {
      calendar_mode?: string | null;
      date: string;
      date_bjt?: string | null;
      delivery_stage: string;
      delivery_stage_label_zh: string;
      generated_at?: string | null;
      html?: string | null;
      id?: number | null;
      l1_count?: number;
      l2_count?: number;
      l3_count?: number;
      markdown?: string | null;
      market_overview?: Record<string, unknown> | null;
      status: string;
      subject?: string | null;
      [key: string]: unknown;
    };
    DailyReportSendResponse: {
      brief_id?: number | null;
      deduped_count?: number;
      failed_count?: number;
      kind: string;
      ok: boolean;
      report_date: string;
      results?: Array<Record<string, unknown>>;
      sent_count?: number;
      subject?: string | null;
      unconfigured_count?: number;
      [key: string]: unknown;
    };
    DailyReportsListResponse: {
      items?: Array<Record<string, unknown>>;
      limit: number;
      offset: number;
      total: number;
      [key: string]: unknown;
    };
    DataBackfillRequest: {
      idempotency_key?: string | null;
      lookback_days?: number;
      market?: string | null;
      mode?: string;
      offline_mode?: boolean;
      symbols?: Array<string>;
      timeframe?: string;
    };
    DataQualityAuditResponse: {
      bars?: Record<string, unknown>;
      canonical_symbol: string;
      checked_at: string;
      fundamentals?: Record<string, unknown>;
      market: string;
      market_timezone: string;
      overall_status: string;
      quality_score: number;
      quote?: Record<string, unknown>;
      summary_plain_zh: string;
      symbol: string;
      [key: string]: unknown;
    };
    DataSourceCatalogResponse: {
      as_of: string;
      counts?: Record<string, unknown>;
      honesty_pledge_zh: string;
      live_provider_health?: Record<string, unknown>;
      sources?: Array<Record<string, unknown>>;
      summary_zh: string;
      tiers?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    DataSourceHealthItem: {
      cooldown_remaining_s?: number | null;
      cumulative_error_count_note_zh?: string | null;
      current_state?: string | null;
      details?: string | null;
      error_count?: number;
      error_count_is_cumulative?: boolean | null;
      fault_class?: string | null;
      fault_label_zh?: string | null;
      is_current_failure?: boolean | null;
      last_failure?: string | null;
      last_failure_age_seconds?: number | null;
      last_success?: string | null;
      last_success_age_seconds?: number | null;
      last_sync?: string | null;
      latency_ms?: number | null;
      message_zh?: string | null;
      retryable?: boolean | null;
      source: string;
      status: string;
      [key: string]: unknown;
    };
    DatasetImportResponse: {
      adjustment: string;
      allow_formal_signals: boolean;
      asset_type?: string | null;
      bar_end_utc?: string | null;
      bar_start_utc?: string | null;
      dataset_version: string;
      exchange_timezone: string;
      fetched_at_utc: string;
      instrument_id: string;
      interval: string;
      market: string;
      quote_currency: string;
      row_count: number;
      snapshot_sha256: string;
      source_id: string;
      symbol: string;
      venue?: string | null;
      [key: string]: unknown;
    };
    DiagnosticsExportResponse: {
      app_name: string;
      app_version?: string | null;
      auth_context?: Record<string, unknown>;
      cache?: Record<string, unknown>;
      correlation?: Record<string, unknown>;
      database?: Record<string, unknown>;
      environment: string;
      exported_at_utc: string;
      metrics?: Record<string, unknown>;
      oms_summary?: Record<string, unknown>;
      otel?: Record<string, unknown>;
      recent_events?: Array<Record<string, unknown>>;
      redaction_applied?: boolean;
      runtime_mode: string;
      schema_version?: string;
      status: string;
      subsystems?: Record<string, unknown>;
      subsystems_v2?: components["schemas"]["SubsystemsV2MatrixSchema"] | null;
      telemetry?: Record<string, unknown>;
      version: string;
      worker_summary?: Record<string, unknown>;
      [key: string]: unknown;
    };
    EiaEnergySnapshotResponse: {
      available?: boolean;
      citation?: string | null;
      inventories?: Record<string, unknown>;
      note_zh?: string | null;
      source?: string;
      spot?: Record<string, unknown> | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    EngineArenaAuditLogResponse: {
      count?: number;
      counts_by_type?: Record<string, number>;
      guardrails?: Record<string, unknown>;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineArenaGovernanceResponse: {
      active_virtual_paper_count?: number;
      check_date: string;
      cooldown_count?: number;
      cooldown_days?: number;
      cooldown_ticks?: Array<Record<string, unknown>>;
      dry_run?: boolean;
      eliminated?: Array<Record<string, unknown>>;
      eliminated_count?: number;
      events?: Array<Record<string, unknown>>;
      guardrail_blocked_count?: number;
      guardrail_blocks?: Array<Record<string, unknown>>;
      guardrails?: Record<string, unknown>;
      max_active_cap?: number;
      max_corr_threshold?: number;
      ok?: boolean;
      promoted?: Array<Record<string, unknown>>;
      promoted_count?: number;
      summary_plain_zh?: string;
      trigger_source?: string;
      [key: string]: unknown;
    };
    EngineAutopilotCronTickResponse: {
      age_minutes?: number | null;
      autopilot?: Record<string, unknown> | null;
      mode?: string;
      morning_brief?: Record<string, unknown> | null;
      ok?: boolean;
      skipped_fresh?: boolean;
      status?: components["schemas"]["EngineAutopilotStatusResponse"] | null;
      summary_plain_zh?: string;
      [key: string]: unknown;
    };
    EngineAutopilotDigestEmailResponse: {
      delivery_stage?: string | null;
      error?: string | null;
      message_id?: string | null;
      message_plain_zh: string;
      ok?: boolean;
      provider?: string | null;
      recipients_masked?: Array<string>;
      status: string;
      subject?: string | null;
      [key: string]: unknown;
    };
    EngineAutopilotRunResponse: {
      deployments_scanned?: number;
      email_delivery?: Record<string, unknown>;
      ensured_fleet?: Record<string, unknown>;
      errors?: Array<Record<string, unknown>>;
      legacy_shadow?: Record<string, unknown> | null;
      ok?: boolean;
      per_deployment?: Array<Record<string, unknown>>;
      status: components["schemas"]["EngineAutopilotStatusResponse"];
      summary_plain_zh: string;
      total_filled_orders?: number;
      total_new_signals?: number;
      total_processed_bars?: number;
      [key: string]: unknown;
    };
    EngineAutopilotStatusResponse: {
      active_opportunities_count?: number;
      autopilot_enabled?: boolean;
      default_execution_mode?: string;
      deployments?: Array<components["schemas"]["EngineDeploymentItemResponse"]>;
      email_status?: Record<string, unknown>;
      filled_orders_count?: number;
      fleet_count?: number;
      formal_active_count?: number;
      fx_source?: string;
      fx_updated_at?: string | null;
      guardian_alert_count?: number;
      headline_plain_zh: string;
      last_evaluated_at?: string | null;
      latest_watermark_date?: string | null;
      live_trading_locked?: boolean;
      live_trading_note_zh: string;
      paused_count?: number;
      portfolio_max_drawdown_pct?: number | null;
      posterior_stats?: Record<string, unknown>;
      recent_orders?: Array<Record<string, unknown>>;
      recent_signals?: Array<components["schemas"]["EngineFormalSignalItemResponse"]>;
      rejected_orders_count?: number;
      research_active_count?: number;
      running_count?: number;
      total_equity?: number;
      total_equity_cny?: number;
      total_initial_capital?: number;
      total_initial_capital_cny?: number;
      total_pnl?: number;
      total_pnl_cny?: number;
      total_return_pct?: number;
      total_virtual_trades?: number;
      usd_cny_rate?: number;
      worst_drawdown_pct?: number;
      [key: string]: unknown;
    };
    EngineAutopilotTestEmailResponse: {
      delivery_stage?: string | null;
      error?: string | null;
      message_id?: string | null;
      message_plain_zh: string;
      ok?: boolean;
      provider?: string | null;
      recipients_masked?: Array<string>;
      status: string;
      subject?: string | null;
      [key: string]: unknown;
    };
    EngineCompileResponse: {
      code_hash?: string | null;
      kind: string;
      manifest?: Record<string, unknown> | null;
      message_zh: string;
      params?: Array<Record<string, unknown>>;
      referenced_fields?: Array<string>;
      valid: boolean;
      [key: string]: unknown;
    };
    EngineCopilotDeployShadowResponse: {
      deployment: components["schemas"]["EngineDeploymentItemResponse"];
      initial_step?: Record<string, unknown> | null;
      ok?: boolean;
      summary_plain_zh: string;
      version_id: number;
      version_tag: string;
      [key: string]: unknown;
    };
    EngineCopilotPresetsResponse: {
      count?: number;
      llm_configured?: boolean;
      presets?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineCopilotSynthesizeResponse: {
      archetype: string;
      archetype_label_zh: string;
      backtest?: Record<string, unknown> | null;
      backtest_error?: string | null;
      benchmark_symbol: string;
      code_hash: string;
      dsl?: Record<string, unknown>;
      explanation?: Record<string, unknown>;
      generated_at: string;
      max_allowed_dd_pct?: number;
      name_zh: string;
      prompt: string;
      readiness?: Record<string, unknown>;
      referenced_fields?: Array<string>;
      source_code: string;
      synthesis_mode: string;
      universe_label_zh: string;
      universe_ref: string;
      [key: string]: unknown;
    };
    EngineDeleteResponse: {
      deleted: boolean;
      id: number;
      [key: string]: unknown;
    };
    EngineDeploymentItemResponse: {
      account_currency?: string | null;
      benchmark_symbol: string;
      cash: number;
      classification: string;
      code_hash?: string | null;
      created_at?: string | null;
      current_equity: number;
      equity_cny?: number | null;
      equity_usd?: number | null;
      evidence_execution_config_fingerprint?: string | null;
      evidence_issue?: string | null;
      evidence_run_id?: string | null;
      evidence_summary_zh?: string | null;
      evidence_universe_symbols?: Array<string>;
      evidence_verified?: boolean;
      guardian_reason_zh?: string | null;
      guardian_state: string;
      id: number;
      initial_capital: number;
      is_archived?: boolean;
      kind?: string | null;
      last_evaluated_at?: string | null;
      last_summary_zh?: string | null;
      last_watermark_date?: string | null;
      max_allowed_dd_pct: number;
      max_drawdown_pct: number;
      mode: string;
      name_zh: string;
      peak_equity: number;
      realistic_costs?: boolean;
      status: string;
      timeframe: string;
      total_evaluations?: number;
      total_return_pct: number;
      total_signals?: number;
      total_virtual_trades?: number;
      universe_ref: string;
      updated_at?: string | null;
      version_id: number;
      version_tag: string;
      version_verdict?: string | null;
      [key: string]: unknown;
    };
    EngineDeploymentListResponse: {
      count: number;
      guardian_alert_count?: number;
      items?: Array<components["schemas"]["EngineDeploymentItemResponse"]>;
      running_count?: number;
      [key: string]: unknown;
    };
    EngineDeploymentStepResponse: {
      already_up_to_date?: boolean;
      classification?: string | null;
      data_blocked?: boolean;
      data_source?: string | null;
      deployment: components["schemas"]["EngineDeploymentItemResponse"];
      evidence_execution_config_fingerprint?: string | null;
      evidence_verified?: boolean;
      filled_virtual_orders?: number;
      new_signals?: Array<components["schemas"]["EngineFormalSignalItemResponse"]>;
      new_signals_count?: number;
      processed_bars: number;
      skipped_paused?: boolean;
      summary_plain_zh: string;
      [key: string]: unknown;
    };
    EngineDeviationOwnershipAuditResponse: {
      guardian_alerts?: Array<Record<string, unknown>>;
      oms_strategy_slippage?: Array<Record<string, unknown>>;
      position_ownership?: Array<Record<string, unknown>>;
      recent_oms_fills?: Array<Record<string, unknown>>;
      virtual_execution_audit?: Record<string, unknown>;
      [key: string]: unknown;
    };
    EngineDslEvaluateResponse: {
      as_of: string;
      coverage?: Record<string, unknown>;
      filter: string;
      name_zh: string;
      order_by: string;
      passed_filter_count: number;
      rebalance: string;
      referenced_fields?: Array<string>;
      rejected_sample?: Array<Record<string, unknown>>;
      result_status?: string | null;
      result_status_zh?: string | null;
      scope_limit?: number | null;
      scope_mode?: string | null;
      selected?: Array<Record<string, unknown>>;
      selected_count: number;
      top_n: number;
      total_evaluated: number;
      universe_label_zh: string;
      universe_ref: string;
      universe_scope?: Record<string, unknown>;
      weight_scheme: string;
      zero_hit_reason_zh?: string | null;
      [key: string]: unknown;
    };
    EngineDslSpecResponse: {
      examples?: Array<Record<string, unknown>>;
      fields?: Array<string>;
      functions?: Array<Record<string, unknown>>;
      rebalance_options?: Array<Record<string, unknown>>;
      weight_schemes?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineEvolutionRunResponse: {
      baseline?: Record<string, unknown>;
      champion?: Record<string, unknown>;
      champion_backtest?: Record<string, unknown>;
      code_hash: string;
      cost_stress_2x?: Record<string, unknown> | null;
      data_as_of?: string | null;
      data_contract?: Record<string, unknown>;
      execution_stage?: string;
      kind: string;
      leaderboard?: Array<Record<string, unknown>>;
      name_zh: string;
      result_id: string;
      runtime?: Record<string, unknown>;
      search_method: string;
      symbols_evaluated: number;
      trial_governance?: Record<string, unknown> | null;
      trials_evaluated: number;
      universe_label_zh?: string | null;
      universe_ref: string;
      verdict: string;
      verdict_summary_zh: string;
      windows?: Record<string, unknown>;
      workflow?: Record<string, unknown>;
      [key: string]: unknown;
    };
    EngineFactorCatalogResponse: {
      count: number;
      factors?: Array<Record<string, unknown>>;
      families?: Array<Record<string, unknown>>;
      honesty_pledge_zh: string;
      version: string;
      [key: string]: unknown;
    };
    EngineFactorEvaluateResponse: {
      correlation_matrix?: Array<Record<string, unknown>>;
      disclosures_zh?: Array<string>;
      end_date: string;
      experiment_uid?: string | null;
      factors?: Array<Record<string, unknown>>;
      lifecycle_state: string;
      markets?: Array<string>;
      primary_horizon: number;
      quantiles_requested: number;
      rebalance_days: number;
      redundant_pairs?: Array<Record<string, unknown>>;
      saved_experiment_id?: number | null;
      start_date: string;
      suggested_dsl_draft?: Record<string, unknown> | null;
      summary_plain_zh: string;
      symbols_evaluated: number;
      symbols_skipped?: number;
      trading_days: number;
      trial_uid?: string | null;
      universe_label_zh: string;
      universe_ref: string;
      [key: string]: unknown;
    };
    EngineFactorStudyListResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineFormalSignalItemResponse: {
      action: string;
      bar_date: string;
      classification: string;
      classification_at_emit?: string | null;
      classification_reason_zh?: string | null;
      created_at?: string | null;
      data_quality: string;
      data_source?: string | null;
      delivery_status: string;
      deployment_id: number;
      detail_5part?: Record<string, string>;
      entry_eval_price?: number | null;
      execution_status: string;
      id: number;
      invalidation_price?: number | null;
      mae_20d_pct?: number | null;
      market: string;
      mfe_20d_pct?: number | null;
      opportunity_status: string;
      outcome_status: string;
      prev_weight_pct: number;
      price_kind: string;
      reason_zh: string;
      reference_price: number;
      ret_1d_pct?: number | null;
      ret_20d_pct?: number | null;
      ret_5d_pct?: number | null;
      signal_uid: string;
      strategy_name_zh: string;
      symbol: string;
      symbol_name: string;
      target_weight_pct: number;
      timeframe: string;
      updated_at?: string | null;
      valid_until_date: string;
      version_id: number;
      version_tag: string;
      [key: string]: unknown;
    };
    EngineFormalSignalsListResponse: {
      as_of?: string | null;
      count: number;
      expired_count?: number;
      formal_active_count?: number;
      has_more?: boolean;
      items?: Array<components["schemas"]["EngineFormalSignalItemResponse"]>;
      lifecycle_counts?: Record<string, number>;
      limit?: number;
      offset?: number;
      posterior_stats?: Record<string, unknown>;
      research_active_count?: number;
      scope_total_count?: number;
      stale_active_reclassified_expired?: number;
      status_counts?: Record<string, number>;
      timezone_policy_zh?: string | null;
      today_new_count?: number;
      total_count?: number;
      valid_now_count?: number;
      [key: string]: unknown;
    };
    EngineIndicatorPreviewResponse: {
      bar_count: number;
      bar_dates?: Array<string>;
      code_hash: string;
      description_zh: string;
      interval: string;
      latest_signals?: Array<Record<string, unknown>>;
      name_zh: string;
      param_specs?: Array<Record<string, unknown>>;
      params?: Record<string, unknown>;
      plots?: Array<Record<string, unknown>>;
      signals?: Array<Record<string, unknown>>;
      summary?: Record<string, unknown>;
      symbol: string;
      [key: string]: unknown;
    };
    EngineLibraryItemResponse: {
      category: string;
      format: string;
      id: string;
      kind: string;
      name_zh: string;
      params?: Array<Record<string, unknown>>;
      source_code: string;
      summary_plain_zh: string;
      [key: string]: unknown;
    };
    EngineLibraryResponse: {
      indicators?: Array<Record<string, unknown>>;
      indicators_count: number;
      strategies?: Array<Record<string, unknown>>;
      strategies_count: number;
      [key: string]: unknown;
    };
    EngineOrthogonalTemplatesResponse: {
      avg_abs_pairwise_corr?: number | null;
      combined_equal_weight_metrics?: Record<string, unknown>;
      correlation_matrix?: Record<string, Record<string, number | null>>;
      count?: number;
      data_source?: string | null;
      generated_at?: string | null;
      high_correlation_pairs?: Array<Record<string, unknown>>;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EnginePatternCatalogResponse: {
      groups?: Array<Record<string, unknown>>;
      total_patterns: number;
      [key: string]: unknown;
    };
    EnginePatternScanResponse: {
      as_of: string;
      items?: Array<Record<string, unknown>>;
      match_mode: string;
      matched_count: number;
      pattern_keys?: Array<string>;
      pattern_labels_zh?: Array<string>;
      symbols_scanned: number;
      universe_label_zh: string;
      universe_ref: string;
      [key: string]: unknown;
    };
    EnginePortfolioBacktestResponse: {
      code_hash: string;
      cost_stress_2x?: Record<string, unknown> | null;
      current_holdings?: Array<Record<string, unknown>>;
      data_as_of?: string | null;
      data_contract?: Record<string, unknown>;
      disclosures_zh?: Array<string>;
      end_date: string;
      equity_curve?: Array<Record<string, unknown>>;
      evidence_governance?: Record<string, unknown> | null;
      execution_diagnostics?: Record<string, unknown>;
      execution_stage?: string;
      kind: string;
      markets?: Array<string>;
      metrics?: Record<string, unknown>;
      monthly_returns?: Array<Record<string, unknown>>;
      name_zh: string;
      params?: Record<string, unknown>;
      plain_summary_zh: string;
      realistic_costs?: boolean;
      rebalance: string;
      rebalance_history?: Array<Record<string, unknown>>;
      result_id: string;
      runtime?: Record<string, unknown>;
      start_date: string;
      symbol_contributions?: Array<Record<string, unknown>>;
      symbols_evaluated: number;
      symbols_skipped?: number;
      top_n: number;
      trades?: Array<Record<string, unknown>>;
      trading_days: number;
      trial_uid?: string | null;
      universe_label_zh?: string | null;
      universe_ref: string;
      weight_scheme: string;
      workflow?: Record<string, unknown>;
      [key: string]: unknown;
    };
    EnginePortfolioTargetPreviewResponse: {
      as_of: string;
      cash_weight?: number;
      consistency?: Record<string, unknown> | null;
      diagnostics?: Record<string, unknown> | null;
      execution?: Record<string, unknown> | null;
      gross_exposure?: number;
      inputs?: Record<string, unknown> | null;
      notes?: Array<string>;
      trading_unit?: Record<string, unknown> | null;
      weights?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineQuantAnalysisRadarResponse: {
      available?: boolean;
      generated_at: string;
      headline_plain_zh?: string;
      items?: Array<Record<string, unknown>>;
      scanned_count?: number;
      signals_triggered_count?: number;
      strong_focus_count?: number;
      universe_label_zh?: string;
      universe_ref?: string;
      [key: string]: unknown;
    };
    EngineQuantLaunchShadowResponse: {
      deployment: components["schemas"]["EngineDeploymentItemResponse"];
      draft: components["schemas"]["EngineCopilotSynthesizeResponse"];
      initial_step?: Record<string, unknown> | null;
      ok?: boolean;
      summary_plain_zh: string;
      symbol: string;
      version_id: number;
      version_tag: string;
      [key: string]: unknown;
    };
    EngineQuantSymbolAnalysisResponse: {
      action_verdict?: string | null;
      action_verdict_label_zh?: string | null;
      active_patterns?: Array<Record<string, unknown>>;
      as_of_date?: string | null;
      available?: boolean;
      bars_count?: number;
      bullish_points_zh?: Array<string>;
      caution_points_zh?: Array<string>;
      composite_score?: number | null;
      dimensions?: Array<Record<string, unknown>>;
      generated_at?: string | null;
      honesty_note_zh?: string | null;
      indicators?: Record<string, unknown>;
      last_close?: number | null;
      market?: string;
      observation_plan?: Record<string, unknown> | null;
      reason_zh?: string | null;
      regime_label_zh?: string | null;
      signals_backtest?: Array<Record<string, unknown>>;
      strategy_blueprint?: Record<string, unknown> | null;
      symbol: string;
      [key: string]: unknown;
    };
    EngineReplayParityResponse: {
      allowed_drift_bps: number;
      backtest_max_dd_pct: number;
      backtest_overlay_stop_exits: number;
      backtest_return_pct: number;
      backtest_trade_count: number;
      daily_comparison?: Array<Record<string, unknown>>;
      deployment_id: number;
      final_nav_drift_bps: number;
      kind: string;
      ledger_max_conservation_error: number;
      max_nav_drift_bps: number;
      name_zh: string;
      parity_verdict: string;
      risk_overlay?: Record<string, unknown>;
      shadow_filled_orders: number;
      shadow_max_dd_pct: number;
      shadow_return_pct: number;
      shadow_risk_stop_count: number;
      shadow_signals_count: number;
      summary_plain_zh?: string;
      trading_days: number;
      version_id: number;
      window_end: string;
      window_start: string;
      [key: string]: unknown;
    };
    EngineResearchTrialsListResponse: {
      count: number;
      failed_or_cancelled_count?: number;
      items?: Array<Record<string, unknown>>;
      polluted_count?: number;
      total_parameter_trials?: number;
      [key: string]: unknown;
    };
    EngineResendVaultStatusResponse: {
      configured?: boolean;
      custom_sender_configured?: boolean;
      env_key_locked?: boolean;
      env_recipient_locked?: boolean;
      key_source?: string;
      message_plain_zh?: string | null;
      ok?: boolean;
      ready_to_send?: boolean;
      recipient_count?: number;
      recipients_masked?: Array<string>;
      requires_email_verification_to_modify?: boolean;
      test_email_result?: Record<string, unknown> | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    EngineShadowArenaPruneResponse: {
      arena: components["schemas"]["EngineShadowArenaResponse"];
      dry_run?: boolean;
      message_plain_zh: string;
      ok?: boolean;
      pruned?: Array<Record<string, unknown>>;
      pruned_count?: number;
      [key: string]: unknown;
    };
    EngineShadowArenaResponse: {
      allocation_plan?: Array<Record<string, unknown>>;
      arena_headline_zh: string;
      champions_count?: number;
      consensus_picks?: Array<Record<string, unknown>>;
      elimination_candidates_count?: number;
      generated_at: string;
      leaderboard?: Array<Record<string, unknown>>;
      total_strategies?: number;
      watch_count?: number;
      [key: string]: unknown;
    };
    EngineShadowDailyBriefResponse: {
      action_guide_zh: string;
      available?: boolean;
      cache_hit?: boolean;
      consensus_picks?: Array<Record<string, unknown>>;
      date_bjt: string;
      email_delivery?: Record<string, unknown>;
      email_html?: string;
      fleet_summary?: Record<string, unknown>;
      generated_at: string;
      markdown?: string;
      risk_exits?: Array<Record<string, unknown>>;
      stance: string;
      stance_label_zh: string;
      top_opportunities?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineShadowMonitorFeedResponse: {
      active_counts?: Record<string, number>;
      available?: boolean;
      email_channel?: Record<string, unknown>;
      generated_at: string;
      headline_plain_zh?: string;
      items?: Array<Record<string, unknown>>;
      total_count?: number;
      [key: string]: unknown;
    };
    EngineSignalBacktestResponse: {
      avg_mae_10d_pct?: number | null;
      avg_mfe_10d_pct?: number | null;
      config?: Record<string, unknown> | null;
      direction: string;
      equity_curve?: Array<Record<string, unknown>>;
      grade: string;
      horizons?: Record<string, unknown>;
      pattern_keys?: Array<string>;
      primary_horizon: number;
      recent_events?: Array<Record<string, unknown>>;
      rule_label_zh: string;
      rule_plain_zh: string;
      signal_id?: string | null;
      symbols_evaluated: number;
      symbols_requested: number;
      total_events: number;
      universe_label_zh: string;
      universe_ref: string;
      verdict_plain_zh: string;
      [key: string]: unknown;
    };
    EngineSignalCatalogResponse: {
      count: number;
      signals?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineSignalConfigResponse: {
      category_zh: string;
      config_source: string;
      default_params?: Record<string, unknown>;
      direction: string;
      invalidation_template_zh: string;
      name_zh: string;
      note_zh?: string | null;
      oos_profit_factor?: number | null;
      oos_win_rate_pct?: number | null;
      param_specs?: Array<Record<string, unknown>>;
      params?: Record<string, unknown>;
      rule_plain_zh: string;
      signal_id: string;
      summary_plain_zh: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    EngineSignalMarkersResponse: {
      config?: Record<string, unknown>;
      count: number;
      direction: string;
      interval: string;
      markers?: Array<Record<string, unknown>>;
      name_zh: string;
      signal_id: string;
      symbol: string;
      [key: string]: unknown;
    };
    EngineSignalOptimizeResponse: {
      active_config?: Record<string, unknown>;
      applied: boolean;
      baseline?: Record<string, unknown>;
      best_candidate?: Record<string, unknown> | null;
      improved_oos: boolean;
      is_fraction: number;
      min_oos_samples_for_improvement?: number;
      name_zh: string;
      primary_horizon: number;
      signal_id: string;
      summary_plain_zh: string;
      symbols_evaluated: number;
      top_trials?: Array<Record<string, unknown>>;
      trials_evaluated: number;
      universe_label_zh: string;
      universe_ref: string;
      [key: string]: unknown;
    };
    EngineSignalScanResponse: {
      as_of: string;
      configs?: Record<string, unknown>;
      hit_count: number;
      hits?: Array<Record<string, unknown>>;
      signal_ids?: Array<string>;
      symbols_scanned: number;
      universe_label_zh: string;
      universe_ref: string;
      [key: string]: unknown;
    };
    EngineSourceItem: {
      benchmark_symbol: string;
      category: string;
      code_hash: string;
      created_at?: string | null;
      id: number;
      kind: string;
      lifecycle_status: string;
      manifest?: Record<string, unknown> | null;
      name_zh: string;
      params?: Record<string, unknown>;
      source_code: string;
      summary_plain_zh?: string | null;
      template_id?: string | null;
      universe_ref: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    EngineSourceListResponse: {
      count: number;
      items?: Array<components["schemas"]["EngineSourceItem"]>;
      [key: string]: unknown;
    };
    EngineStrategyVersionItem: {
      benchmark_symbol: string;
      code_hash: string;
      created_at?: string | null;
      evidence_config?: Record<string, unknown> | null;
      evidence_config_fingerprint?: string | null;
      evidence_data_as_of?: string | null;
      evidence_data_source?: string | null;
      evidence_dataset_fingerprint?: string | null;
      evidence_execution_config?: Record<string, unknown> | null;
      evidence_execution_config_fingerprint?: string | null;
      evidence_run_id?: string | null;
      evidence_universe_symbols?: Array<string>;
      id: number;
      interval?: string | null;
      is_archived?: boolean;
      kind: string;
      lifecycle_status: string;
      metrics_full?: Record<string, unknown> | null;
      metrics_holdout?: Record<string, unknown> | null;
      metrics_is?: Record<string, unknown> | null;
      metrics_oos?: Record<string, unknown> | null;
      name_zh: string;
      note_zh?: string | null;
      params?: Record<string, unknown>;
      source_code_snapshot: string;
      source_id?: number | null;
      template_id?: string | null;
      universe_ref: string;
      updated_at?: string | null;
      verdict: string;
      verdict_summary_zh?: string | null;
      version_tag: string;
      [key: string]: unknown;
    };
    EngineStrategyVersionListResponse: {
      count: number;
      items?: Array<components["schemas"]["EngineStrategyVersionItem"]>;
      [key: string]: unknown;
    };
    EngineSubscriptionItemResponse: {
      channels?: Array<string>;
      consecutive_failures?: number;
      custom_symbols?: Array<string>;
      id: number;
      last_attempt_at?: string | null;
      last_error_zh?: string | null;
      last_evaluated_at?: string | null;
      last_failure_at?: string | null;
      last_run_status?: string;
      last_success_at?: string | null;
      last_summary_zh?: string | null;
      name_zh: string;
      next_run_at?: string | null;
      params?: Record<string, unknown>;
      scope_limit?: number | null;
      scope_mode?: string | null;
      snapshot_code_hash?: string | null;
      snapshot_outdated?: boolean | null;
      snapshot_source_updated_at?: string | null;
      snapshot_status?: string | null;
      source_kind: string;
      source_ref: string;
      status: string;
      strategy_source_available?: boolean;
      strategy_source_code_hash?: string | null;
      strategy_source_updated_at?: string | null;
      timeframe: string;
      total_runs: number;
      total_triggers: number;
      universe_ref: string;
      [key: string]: unknown;
    };
    EngineSubscriptionTestResponse: {
      coverage?: Record<string, unknown>;
      subscription?: Record<string, unknown>;
      summary_plain_zh: string;
      symbols_scanned: number;
      triggered_count: number;
      triggers?: Array<Record<string, unknown>>;
      universe_label_zh: string;
      universe_ref: string;
      universe_scope?: Record<string, unknown>;
      [key: string]: unknown;
    };
    EngineSubscriptionTriggersResponse: {
      filters?: Record<string, unknown>;
      has_more?: boolean;
      limit: number;
      offset: number;
      total: number;
      triggers?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineSubscriptionsListResponse: {
      count: number;
      recent_triggers?: Array<Record<string, unknown>>;
      running_count: number;
      subscriptions?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    EngineUniversesResponse: {
      watchlist_groups?: Array<Record<string, unknown>>;
      watchlist_total?: number;
      [key: string]: unknown;
    };
    EngineValidateMatrixResponse: {
      avg_abs_pairwise_corr?: number | null;
      combined_equal_weight_metrics?: Record<string, unknown>;
      correlation_matrix?: Record<string, Record<string, number | null>>;
      high_corr_threshold?: number;
      high_correlation_pairs?: Array<Record<string, unknown>>;
      pass_count?: number;
      reject_count?: number;
      source?: string;
      strategies?: Array<Record<string, unknown>>;
      strategy_count?: number;
      warn_count?: number;
      [key: string]: unknown;
    };
    EngineVirtualAccountResponse: {
      deployment: components["schemas"]["EngineDeploymentItemResponse"];
      disclosures_zh?: Array<string>;
      equity_curve?: Array<Record<string, unknown>>;
      orders?: Array<Record<string, unknown>>;
      positions?: Array<Record<string, unknown>>;
      signals?: Array<components["schemas"]["EngineFormalSignalItemResponse"]>;
      [key: string]: unknown;
    };
    EventAnalysisResponse: {
      affected_assets?: Array<Record<string, unknown>> | null;
      ai_interpretation?: Record<string, unknown> | null;
      cache_hit?: boolean | null;
      deterministic_analysis?: Record<string, unknown> | null;
      disclaimer?: string | null;
      event?: Record<string, unknown> | null;
      event_fact?: Record<string, unknown> | null;
      evidences?: Array<Record<string, unknown>> | null;
      generated_at?: string | null;
      generation_mode?: string | null;
      llm_configured?: boolean | null;
      llm_error?: string | null;
      llm_model?: string | null;
      llm_provider?: string | null;
      llm_status?: string | null;
      unavailable_metrics?: Array<string> | null;
      [key: string]: unknown;
    };
    ExecutionOrdersListResponse: {
      count: number;
      orders?: Array<Record<string, unknown>>;
      pending_confirm_count?: number;
      [key: string]: unknown;
    };
    ExperimentTrialsListResponse: {
      append_only?: boolean;
      failed_or_eliminated_count?: number;
      items?: Array<Record<string, unknown>>;
      total_records: number;
      total_trials_searched: number;
      [key: string]: unknown;
    };
    FactorCatalogListResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    FactorEvaluationResponse: {
      bars_evaluated?: number | null;
      causality_audit?: Record<string, unknown> | null;
      cost_bps?: number | null;
      effective_count?: number | null;
      factors?: Array<Record<string, unknown>>;
      horizon_bars?: number | null;
      market?: string | null;
      reason?: string | null;
      success?: boolean | null;
      symbol?: string | null;
      symbols?: Array<string> | null;
      symbols_count?: number | null;
      [key: string]: unknown;
    };
    FamilyArenaRunResponse: {
      eliminated_count?: number;
      families_total: number;
      frozen_thresholds?: Record<string, unknown>;
      honesty_statement_zh?: string | null;
      interval: string;
      leaderboard?: Array<Record<string, unknown>>;
      not_applicable_count?: number;
      primary_market: string;
      primary_symbol: string;
      validated_count?: number;
      [key: string]: unknown;
    };
    ForwardPaperPillar: {
      forward_days: number;
      forward_net_expectancy_r?: number | null;
      forward_trades_n: number;
      live_vs_bt_slippage_drift_bps?: number | null;
      retention_verdict: "RETAIN" | "WATCH" | "DEMOTE" | "RETIRED";
      verdict_reason: string;
    };
    FundamentalsProvenance: {
      as_of_utc?: string | null;
      available_at_utc?: string | null;
      cache_hit?: boolean | null;
      disclosed_at_utc?: string | null;
      fallback_chain_tried?: Array<string> | null;
      fetched_at?: string | null;
      note?: string | null;
      pit_filtered?: boolean | null;
      pit_status?: string | null;
      quality_status?: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {}) | null;
      source?: string | null;
      [key: string]: unknown;
    };
    FundamentalsResponse: {
      as_of_utc?: string | null;
      asset_class?: string | null;
      available_at_utc?: string | null;
      beta?: number | null;
      canonical_symbol?: string | null;
      currency?: string | null;
      current_ratio?: number | null;
      debt_to_equity?: number | null;
      disclosed_at_utc?: string | null;
      dividend_yield?: number | null;
      earnings_growth_yoy?: number | null;
      ev_ebitda?: number | null;
      fcf_to_revenue?: number | null;
      financial_currency?: string | null;
      forward_pe?: number | null;
      free_cash_flow?: number | null;
      gross_margin?: number | null;
      industry?: string | null;
      market?: string | null;
      market_cap?: number | null;
      market_timezone?: string | null;
      name?: string | null;
      net_income?: number | null;
      next_earnings_days?: number | null;
      not_applicable_fields?: Array<string> | null;
      operating_cash_flow?: number | null;
      operating_margin?: number | null;
      pb?: number | null;
      pe_ttm?: number | null;
      pe_ttm_applicable?: boolean | null;
      pe_ttm_comparable?: number | null;
      pe_ttm_label_zh?: string | null;
      pe_ttm_raw?: number | null;
      pe_ttm_status?: string | null;
      peg_ratio?: number | null;
      pit_filtered?: boolean | null;
      pit_status?: string | null;
      provenance?: components["schemas"]["FundamentalsProvenance"] | null;
      ps_ttm?: number | null;
      revenue_growth_yoy?: number | null;
      roe?: number | null;
      roic?: number | null;
      sector?: string | null;
      shareholders_equity?: number | null;
      symbol: string;
      total_assets?: number | null;
      total_liabilities?: number | null;
      total_revenue?: number | null;
      [key: string]: unknown;
    };
    FxRatesResponse: {
      as_of: string;
      base_currency: string;
      fx_quality: string;
      rates_per_usd?: Record<string, number>;
      rates_to_base?: Record<string, number>;
      sources?: Record<string, unknown> | null;
      supported_base_currencies?: Array<string>;
      [key: string]: unknown;
    };
    GlobalCentralBankRatesResponse: {
      available?: boolean;
      bis?: Record<string, unknown>;
      citations?: Array<string>;
      ecb?: Record<string, unknown>;
      note_zh?: string | null;
      source?: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    HTTPValidationError: {
      detail?: Array<components["schemas"]["ValidationError"]>;
    };
    IdeaCard: {
      expected_regimes?: Array<string>;
      hypothesis: string;
      invalidation_criteria?: string;
      known_failure_modes?: Array<string>;
      [key: string]: unknown;
    };
    IndicatorBinding: {
      alias: string;
      fn: string;
      output_field?: string | null;
      params?: Record<string, number | boolean | string>;
      smoothing_method?: "wilder" | "ema" | "sma" | "none";
      timeframe?: string;
      unit: "PRICE" | "RATIO_0_100" | "PCT" | "VOL_RATIO" | "ZSCORE" | "ATR" | "BOOL";
      [key: string]: unknown;
    };
    IndustryKpiResponse: {
      as_of: string;
      count: number;
      items?: Array<Record<string, unknown>>;
      plain_summary_zh: string;
      version: string;
      [key: string]: unknown;
    };
    IntelligenceCandidateFactorsResponse: {
      count: number;
      factors?: Array<Record<string, unknown>>;
      lifecycle_stage: string;
      mutates_formal_scoring: boolean;
      plain_summary_zh: string;
      [key: string]: unknown;
    };
    InternalCronTickOut: {
      business_key: string;
      deduplicated: boolean;
      duration_ms?: number | null;
      errors_count?: number | null;
      job_run_id: number;
      mode?: string | null;
      ok: boolean;
      scanned_count?: number | null;
      status: string;
      summary?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    InternalCronTickRequest: {
      cron?: string;
      mode?: string;
      scheduled_time?: string | null;
    };
    JobCancelResponse: {
      cancelled_at_utc: string;
      job_id: string;
      status: "CANCELLED";
      [key: string]: unknown;
    };
    JobCreateRequest: {
      idempotency_key?: string | null;
      job_type: "backtest" | "parameter_sweep" | "screener_scan" | "ml_evaluate" | "portfolio_backtest" | "strategy_evolution";
      payload?: Record<string, unknown>;
    };
    JobListResponse: {
      count?: number;
      items?: Array<components["schemas"]["JobRecordResponse"]>;
      total?: number;
      [key: string]: unknown;
    };
    JobRecordResponse: {
      cancelled_at_utc?: string | null;
      created_at_utc: string;
      error_code?: string | null;
      error_message?: string | null;
      finished_at_utc?: string | null;
      frozen_input_sha256: string;
      idempotency_key?: string | null;
      job_id: string;
      job_type: "backtest" | "parameter_sweep" | "screener_scan" | "ml_evaluate" | "portfolio_backtest" | "strategy_evolution";
      progress_done: number;
      progress_total: number;
      result?: Record<string, unknown> | null;
      result_sha256?: string | null;
      stage: string;
      started_at_utc?: string | null;
      status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";
      validation_verdict?: string | null;
      [key: string]: unknown;
    };
    JobSubmittedResponse: {
      created_at_utc: string;
      frozen_input_sha256: string;
      idempotency_key?: string | null;
      job_id: string;
      job_type: "backtest" | "parameter_sweep" | "screener_scan" | "ml_evaluate" | "portfolio_backtest" | "strategy_evolution";
      progress_done: number;
      progress_total: number;
      stage: string;
      status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";
      [key: string]: unknown;
    };
    KillSwitchResponse: {
      cancelled_orders?: number;
      halted_bots?: number;
      policy: components["schemas"]["RiskPolicyResponse"];
      scope?: Record<string, unknown> | string | null;
      [key: string]: unknown;
    };
    LlmConnectionTestResponse: {
      latency_ms: number;
      message: string;
      model: string;
      ok: boolean;
      provider: string;
      [key: string]: unknown;
    };
    LlmSettingsPublicResponse: {
      api_key_masked: string;
      base_url: string;
      configured: boolean;
      key_source?: string | null;
      model: string;
      provider: string;
      provider_defaults?: Record<string, unknown>;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      supported_providers?: Array<string>;
      timeout_seconds: number;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    LlmSettingsUpdateResponse: {
      llm: components["schemas"]["LlmSettingsPublicResponse"];
      message: string;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      status: string;
      [key: string]: unknown;
    };
    MacroCalendarResponse: {
      active_event?: Record<string, unknown> | null;
      as_of?: string | null;
      blackout_active?: boolean;
      events?: Array<Record<string, unknown>>;
      next_event?: Record<string, unknown> | null;
      source?: string | null;
      [key: string]: unknown;
    };
    MacroRatesResponse: {
      as_of?: string | null;
      available?: boolean | null;
      curve_inverted?: boolean | null;
      macro_indicators?: Record<string, unknown> | null;
      quality_status?: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {}) | null;
      sofr?: Record<string, unknown> | null;
      source?: string | null;
      spread_10y_2y?: number | null;
      treasury_yields?: Record<string, number | null> | null;
      [key: string]: unknown;
    };
    ManualLedgerImportResponse: {
      account_id?: number | null;
      imported_events?: number;
      imported_fills?: number;
      reconciliation?: Record<string, unknown>;
      skipped_duplicates?: number;
      status?: string | null;
      [key: string]: unknown;
    };
    ManualLedgerReconcileResponse: {
      account_id?: number | null;
      cash_by_currency?: Record<string, unknown>;
      equity?: number | null;
      positions?: Array<Record<string, unknown>>;
      reconciled?: boolean;
      twr_return_pct?: number | null;
      unvalued_positions?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    MarketNewsResponse: {
      as_of: string;
      cache_hit: boolean;
      count: number;
      items?: Array<Record<string, unknown>>;
      quality_status: string;
      scope: string;
      sentiment_summary?: Record<string, unknown>;
      source_errors?: Array<string | Record<string, unknown>>;
      sources_used?: Array<string>;
      symbol?: string | null;
      [key: string]: unknown;
    };
    MarketOverviewResponse: {
      indices?: Record<string, components["schemas"]["QuoteResponse"]>;
      market_regime?: string | null;
      sessions?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      timestamp?: string | null;
      vix_available?: boolean | null;
      vix_level?: number | null;
      [key: string]: unknown;
    };
    MarketRegimeResponse: {
      cross_market_liquidity?: Record<string, unknown> | null;
      defensive_flight?: Record<string, unknown> | null;
      macro_calendar?: Record<string, unknown> | null;
      risk_lock?: Record<string, unknown> | null;
      updated_at?: string | null;
      vix_regime?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    MarketSnapshotResponse: {
      adjustment: string;
      asset_type: string;
      available_at_utc?: string | null;
      bar_end_utc?: string | null;
      bar_start_utc?: string | null;
      bars?: Array<components["schemas"]["BarItem"]>;
      cache_hit: boolean;
      dataset_version: string;
      exchange_timezone: string;
      fetched_at_utc: string;
      instrument_id: string;
      interval: string;
      market: string;
      quality: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {});
      quote_currency: string;
      row_count: number;
      snapshot_sha256: string;
      source_id: string;
      symbol: string;
      venue: string;
      [key: string]: unknown;
    };
    MarketSyncItem: {
      anomaly_count?: number;
      bars_count?: number;
      bars_source?: string | null;
      canonical_symbol?: string | null;
      error?: string | null;
      fundamentals_refreshed?: boolean;
      ok: boolean;
      price?: number | null;
      quality_status?: string | null;
      quote_quality?: string | null;
      quote_source?: string | null;
      symbol: string;
      [key: string]: unknown;
    };
    MarketSyncResponse: {
      duration_ms: number;
      failed_count: number;
      finished_at: string;
      items?: Array<components["schemas"]["MarketSyncItem"]>;
      ok: boolean;
      period: string;
      requested_count: number;
      started_at: string;
      summary_plain_zh: string;
      synced_count: number;
      total_anomalies: number;
      [key: string]: unknown;
    };
    MarketTemperatureResponse: {
      available?: boolean | null;
      contamination_audit?: Record<string, unknown> | null;
      dimensions?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      lead_sentinel?: Record<string, unknown> | null;
      temperature_score?: number | null;
      updated_at?: string | null;
      zone?: string | null;
      zone_label_zh?: string | null;
      [key: string]: unknown;
    };
    MetricComparisonRow: {
      higher_is_better?: boolean | null;
      label: string;
      metric: string;
      pillar: "sample" | "cost" | "oos" | "regime_adaptability" | "forward_paper";
      values: Array<unknown>;
      winner_index?: number | null;
      winner_strategy_id?: string | null;
    };
    ModelCard: {
      calibration: components["schemas"]["ModelCardCalibration"];
      confidence_interval_95: components["schemas"]["ModelCardConfidenceInterval95"];
      data_cutoff_date?: string | null;
      direction_models?: Record<string, unknown>;
      formal_signal_block_reason?: string;
      formal_signal_eligible?: boolean;
      generated_at?: string | null;
      market_breakdown?: Record<string, unknown>;
      missingness: components["schemas"]["ModelCardMissingness"];
      model_version: string;
      null_baseline: components["schemas"]["ModelCardNullBaseline"];
      oos_window: components["schemas"]["ModelCardWindow"];
      prediction_horizon_days?: number;
      quality_gate_passed?: boolean;
      quality_gate_status?: "VERIFIED" | "WEAK_EDGE" | "FAILED_VALIDATION" | "INSUFFICIENT_OOS";
      roc_auc_disclaimer?: string;
      sample_count: components["schemas"]["ModelCardSampleCounts"];
      schema_version?: string;
      target_definition: string;
      train_window: components["schemas"]["ModelCardWindow"];
      [key: string]: unknown;
    };
    ModelCardCalibration: {
      calibration_quality?: "GOOD" | "MODERATE" | "POOR" | "INSUFFICIENT";
      long_brier_score?: number | null;
      long_ece?: number | null;
      method?: string;
      short_brier_score?: number | null;
      short_ece?: number | null;
      [key: string]: unknown;
    };
    ModelCardConfidenceInterval95: {
      long_brier_ci_95?: Array<number> | null;
      long_roc_auc_ci_95?: Array<number> | null;
      method?: string;
      n_bootstrap?: number;
      short_brier_ci_95?: Array<number> | null;
      short_roc_auc_ci_95?: Array<number> | null;
      [key: string]: unknown;
    };
    ModelCardMissingness: {
      feature_missing_rate?: number;
      label_unsettled_rate?: number;
      per_feature_max_missing_rate?: number;
      [key: string]: unknown;
    };
    ModelCardNullBaseline: {
      beats_null_baseline?: boolean;
      brier_skill_score_long?: number | null;
      brier_skill_score_short?: number | null;
      method?: string;
      null_brier_long?: number | null;
      null_brier_short?: number | null;
      null_roc_auc?: number;
      prior_long_rate?: number | null;
      prior_short_rate?: number | null;
      [key: string]: unknown;
    };
    ModelCardSampleCounts: {
      oos_samples?: number;
      symbols_count?: number;
      total_settled?: number;
      train_samples?: number;
      [key: string]: unknown;
    };
    ModelCardWindow: {
      embargo_days?: number | null;
      end_date?: string | null;
      sample_count?: number;
      start_date?: string | null;
      [key: string]: unknown;
    };
    MonitorEventsListResponse: {
      active_counts?: Record<string, number>;
      items?: Array<Record<string, unknown>>;
      total: number;
      [key: string]: unknown;
    };
    MonitorReliabilityStatusResponse: {
      active_leases?: Array<Record<string, unknown>>;
      active_signal_counts?: Record<string, number>;
      as_of: string;
      channels?: Record<string, unknown> | Array<Record<string, unknown>>;
      data_cache_ttl_minutes: number;
      interval_decoupled_from_cache: boolean;
      jobs?: Array<Record<string, unknown>> | Record<string, unknown>;
      latency_sla?: Record<string, unknown>;
      monitor_enabled: boolean;
      monitor_interval_seconds: number;
      recent_deliveries?: Array<Record<string, unknown>>;
      scheduler_running: boolean;
      [key: string]: unknown;
    };
    MonitorScanResponse: {
      coverage_status?: string | null;
      coverage_summary_zh?: string | null;
      data_outage?: boolean;
      evaluated_count?: number;
      events?: Array<Record<string, unknown>>;
      events_count?: number;
      invalidated?: Array<Record<string, unknown>>;
      invalidated_count?: number;
      job_run_id?: number | null;
      scanned_count?: number;
      skipped_closed_count?: number;
      stale_symbols?: Array<string>;
      status: string;
      total_universe_count?: number;
      [key: string]: unknown;
    };
    MonteCarloResponse: {
      completed_at: string;
      dd_histogram?: Array<Record<string, unknown>>;
      fan_curve?: Array<Record<string, unknown>>;
      n_sims: number;
      strategy_id: string;
      success: boolean;
      summary?: Record<string, unknown>;
      symbol?: string | null;
      trade_count: number;
      verdict: string;
      verdict_label_zh: string;
      [key: string]: unknown;
    };
    MortalityLogResponse: {
      eliminated_count: number;
      obituaries: Array<components["schemas"]["StrategyObituaryRecord"]>;
      retired_count: number;
      revoked_count: number;
      schema_version?: string;
      total_n_trials_preserved: number;
      total_obituaries: number;
    };
    OosPillar: {
      is_sharpe?: number | null;
      mc_p95_max_dd_pct?: number | null;
      n_trials: number;
      oos_decay_pct?: number | null;
      oos_decay_ratio?: number | null;
      oos_sharpe?: number | null;
      validated: boolean;
      wf_folds_passed: number;
      wf_folds_total: number;
    };
    OptionsWallResponse: {
      anomalies?: Array<Record<string, unknown>> | null;
      atm_iv_pct?: number | null;
      available: boolean;
      call_wall?: Record<string, unknown> | number | null;
      degraded?: boolean | null;
      dollar_pcr?: number | null;
      expected_move_pct?: number | null;
      expiry?: string | null;
      market?: string | null;
      put_wall?: Record<string, unknown> | number | null;
      reason?: string | null;
      spot_price?: number | null;
      supported: boolean;
      symbol: string;
      [key: string]: unknown;
    };
    OrderCancelResponse: {
      order: Record<string, unknown>;
      [key: string]: unknown;
    };
    OrderExecutionOutcomeResponse: {
      duplicate?: boolean | null;
      duplicate_confirm?: boolean | null;
      idempotent_replay?: boolean | null;
      laws_evaluation?: Record<string, unknown> | null;
      order: Record<string, unknown>;
      risk_evaluation?: Record<string, unknown> | null;
      veto_evaluation?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    OrderflowAblationResponse: {
      augmented_28f?: Record<string, unknown> | null;
      available: boolean;
      baseline_24f?: Record<string, unknown> | null;
      decision?: string | null;
      delta_source?: string | null;
      deltas?: Record<string, unknown> | null;
      embargo_days?: number | null;
      generated_at?: string | null;
      horizon_days?: number | null;
      oos_rows?: number | null;
      orderflow_features?: Array<unknown> | null;
      symbols_count?: number | null;
      train_rows?: number | null;
      verdict_label_zh?: string | null;
      [key: string]: unknown;
    };
    OrderflowAnalysisResponse: {
      anchor?: string | null;
      canonical_symbol: string;
      currency?: string | null;
      delta_source?: string | null;
      delta_source_badge_zh?: string | null;
      effective_interval: string;
      generated_at: string;
      leg_profile?: Record<string, unknown> | null;
      market: string;
      requested_interval: string;
      series?: Array<Record<string, unknown>> | null;
      summary?: Record<string, unknown> | null;
      symbol: string;
      [key: string]: unknown;
    };
    OrdersReconcileResponse: {
      accounts_synced?: number | Array<number>;
      checked_submitted_count?: number;
      details?: Array<Record<string, unknown>>;
      errors?: Array<Record<string, unknown>>;
      expired_order_ids?: Array<number>;
      expired_pending_count?: number;
      reconciled_at: string;
      reconciled_cancelled_count?: number;
      reconciled_filled_count?: number;
      reconciled_partial_count?: number;
      still_open_count?: number;
      [key: string]: unknown;
    };
    ParamHeatmapResponse: {
      cells?: Array<Record<string, unknown>> | null;
      completed_at: string;
      period: string;
      plateau_ratio_pct?: number | null;
      recommended_cell?: Record<string, unknown> | null;
      strategy_id: string;
      success: boolean;
      symbol: string;
      verdict?: string | null;
      x_label?: string | null;
      x_param: string;
      x_values?: Array<unknown>;
      y_label?: string | null;
      y_param: string;
      y_values?: Array<unknown>;
      [key: string]: unknown;
    };
    PineScriptExportResponse: {
      direction: string;
      filename: string;
      interval: string;
      levels?: Record<string, number | null>;
      pine_version: string;
      preset: string;
      script: string;
      symbol: string;
      verdict: string;
      webhook_template?: Record<string, unknown>;
      zhongshu_count?: number;
      [key: string]: unknown;
    };
    Po3LevelsResponse: {
      as_of?: string | null;
      atr_14?: number | null;
      available?: boolean;
      bars_used?: number | null;
      context_zh?: string | null;
      currency?: string | null;
      disclaimer_zh?: string | null;
      lens_zh?: string | null;
      levels?: Array<Record<string, unknown>>;
      market?: string | null;
      provenance?: Record<string, unknown> | null;
      range_20d?: Record<string, unknown> | null;
      reason?: string | null;
      recent_sweeps?: Array<Record<string, unknown>>;
      reference_close?: number | null;
      session?: Record<string, unknown> | null;
      symbol: string;
      tolerance?: number | null;
      [key: string]: unknown;
    };
    PortfolioDiagnosticsResponse: {
      aligned_days?: number | null;
      alignment_mode?: string | null;
      as_of: string;
      available: boolean;
      display_currency: string;
      fx_quality: string;
      fx_rates_per_usd?: Record<string, number>;
      reason?: string | null;
      source_mode: string;
      source_note_zh?: string | null;
      summary?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    PredictionsRadarResponse: {
      available: boolean;
      feature_importance?: Array<Record<string, unknown>> | null;
      formal_signal_eligible?: boolean | null;
      generated_at?: string | null;
      items?: Array<Record<string, unknown>>;
      model_card?: components["schemas"]["ModelCard"] | null;
      model_version: string;
      oos_scorecard?: Record<string, unknown> | null;
      quality_gate?: Record<string, unknown> | null;
      reason?: string | null;
      snapshot_meta?: Record<string, unknown> | null;
      triple_barrier_spec?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    PredictionsTrainResponse: {
      available?: boolean | null;
      formal_signal_eligible?: boolean | null;
      generated_at?: string | null;
      items?: Array<Record<string, unknown>> | null;
      model_card?: components["schemas"]["ModelCard"] | null;
      model_version?: string | null;
      oos_scorecard?: Record<string, unknown> | null;
      quality_gate?: Record<string, unknown> | null;
      snapshot_meta?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    PriceAlertDeleteResponse: {
      id: number;
      status: string;
      [key: string]: unknown;
    };
    PriceAlertItem: {
      active?: boolean;
      condition: string;
      created_at?: string | null;
      current_price?: number | null;
      current_sma?: number | null;
      distance_pct?: number | null;
      expires_at?: string | null;
      id: number;
      last_side?: string | null;
      market?: string | null;
      note?: string | null;
      notify_webhook?: boolean | null;
      sma_period?: number | null;
      symbol: string;
      target_price?: number | null;
      target_type: string;
      triggered_at?: string | null;
      triggered_price?: number | null;
      triggered_reference?: number | null;
      [key: string]: unknown;
    };
    PriceAlertMutationResponse: {
      alert: components["schemas"]["PriceAlertItem"];
      status: string;
      [key: string]: unknown;
    };
    PriceAlertsCheckResponse: {
      checked: number;
      checked_at: string;
      expired?: number;
      triggered?: Array<components["schemas"]["PriceAlertItem"]>;
      triggered_count?: number;
      webhook_dispatches?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    PriceAlertsListResponse: {
      active_count?: number;
      count: number;
      items?: Array<components["schemas"]["PriceAlertItem"]>;
      triggered_count?: number;
      [key: string]: unknown;
    };
    PromoteShadowResponse: {
      shadow_session: Record<string, unknown>;
      version: Record<string, unknown>;
      [key: string]: unknown;
    };
    ProtectionsStatusResponse: {
      active_count?: number;
      checked_at: string;
      global_locks?: Array<Record<string, unknown>>;
      rules?: Array<Record<string, unknown>> | Record<string, unknown>;
      symbol_locks?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    ProviderCatalogResponse: {
      as_of?: string | null;
      fallback_chains?: Record<string, Array<string>>;
      providers?: Array<Record<string, unknown>>;
      resilience?: Record<string, unknown>;
      [key: string]: unknown;
    };
    ProviderUsageOut: {
      quota_limit: number;
      used_count: number;
      warn_level: string;
      window_key: string;
    };
    QuotaMeterOut: {
      connected: boolean;
      label: string;
      limit: number;
      used: number;
      warn_level: string;
    };
    QuotaSummaryOut: {
      compute_jobs: components["schemas"]["QuotaMeterOut"];
      email_deliveries: components["schemas"]["QuotaMeterOut"];
      market_requests: components["schemas"]["QuotaMeterOut"];
      window_key: string;
    };
    QuoteResponse: {
      amount?: number | null;
      canonical_symbol?: string | null;
      change?: number | null;
      change_percent?: number | null;
      currency?: string | null;
      dividend_yield?: number | null;
      error?: string | null;
      exchange?: string | null;
      fifty_two_week_high?: number | null;
      fifty_two_week_low?: number | null;
      high?: number | null;
      low?: number | null;
      market?: string | null;
      market_cap?: number | null;
      name?: string | null;
      open?: number | null;
      pb_ratio?: number | null;
      pe_ratio?: number | null;
      previous_close?: number | null;
      price?: number | null;
      quality_status?: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {}) | null;
      source?: string | null;
      symbol?: string | null;
      turnover_rate?: number | null;
      updated_at?: string | null;
      volume?: number | null;
      [key: string]: unknown;
    };
    RdDiscoveryRunResponse: {
      cumulative_rd_trials?: number | null;
      governance_guarantees?: Record<string, unknown> | null;
      hypotheses?: Array<Record<string, unknown>> | null;
      hypothesis?: Record<string, unknown> | null;
      session?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    RdOverviewResponse: {
      append_only?: boolean;
      counts?: Record<string, number>;
      frozen_thresholds?: Record<string, unknown>;
      hypotheses?: Array<Record<string, unknown>>;
      sandbox_spec?: Record<string, unknown>;
      sessions?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    RdSandboxSpecResponse: {
      frozen_thresholds?: Record<string, unknown>;
      governance_rules_zh?: Array<string>;
      sandbox?: Record<string, unknown>;
      [key: string]: unknown;
    };
    ReachabilityProbeResponse: {
      access_tier?: string | null;
      capabilities?: Record<string, unknown> | null;
      checked_at: string;
      gateway_auth_enabled: boolean;
      runtime_mode?: string | null;
      server_time_utc?: string | null;
      stages: components["schemas"]["ReachabilityStagesSchema"];
      stages_ms?: components["schemas"]["ReachabilityStagesMsSchema"] | null;
      status: "REACHABLE" | "OK" | "DEGRADED_DB" | "DEGRADED" | "OFFLINE" | (string & {});
      total_latency_ms: number;
      version: string;
      viewer_role: string;
      [key: string]: unknown;
    };
    ReachabilityStageOkSchema: {
      ok: boolean;
      [key: string]: unknown;
    };
    ReachabilityStageTimedSchema: {
      latency_ms?: number | null;
      ok: boolean;
      [key: string]: unknown;
    };
    ReachabilityStagesMsSchema: {
      cache_probe_ms?: number | null;
      db_ping_ms?: number | null;
      total_backend_ms: number;
      [key: string]: unknown;
    };
    ReachabilityStagesSchema: {
      api_process: components["schemas"]["ReachabilityStageOkSchema"];
      cache: components["schemas"]["ReachabilityStageTimedSchema"];
      database: components["schemas"]["ReachabilityStageTimedSchema"];
      [key: string]: unknown;
    };
    RegimeAdaptabilityPillar: {
      best_regime?: string | null;
      compact_cells: Array<components["schemas"]["CompactRegimeCell"]>;
      failure_regime?: string | null;
      matrix: Record<string, components["schemas"]["RegimeCell"]>;
    };
    RegimeCell: {
      expectancy_r?: number | null;
      n: number;
      oos_sharpe?: number | null;
      status: "VALID" | "THROTTLE" | "INSUFFICIENT_EVIDENCE";
    };
    RegimeComparisonRow: {
      cells: Array<components["schemas"]["RegimeCell"]>;
      regime: string;
      winner_index?: number | null;
      winner_strategy_id?: string | null;
    };
    ReportSettingsPublicResponse: {
      channels?: Array<string>;
      email_provider?: Record<string, unknown>;
      enabled: boolean;
      markets?: Array<string>;
      max_attempts?: number;
      other_channels?: Record<string, unknown>;
      recipients?: Array<string> | null;
      recipients_masked?: Array<string>;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      send_time: string;
      supported_channels?: Array<string>;
      supported_markets?: Array<string>;
      timezone: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    ReportSettingsUpdateResponse: {
      message: string;
      report: components["schemas"]["ReportSettingsPublicResponse"];
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      status: string;
      [key: string]: unknown;
    };
    ResearchBriefResponse: {
      ai_interpretation?: Record<string, unknown> | null;
      asset_class?: string | null;
      bear_case?: Array<Record<string, unknown>>;
      cache?: Record<string, unknown> | null;
      canonical_symbol?: string | null;
      currency?: string | null;
      evidences?: Array<Record<string, unknown>>;
      facts?: Array<Record<string, unknown>>;
      falsification_conditions?: Array<unknown>;
      financial_currency?: string | null;
      generated_at: string;
      generation_mode: string;
      inferences?: Array<Record<string, unknown>>;
      llm_configured?: boolean | null;
      llm_error?: string | null;
      llm_model?: string | null;
      llm_provider?: string | null;
      llm_status?: string | null;
      market?: string | null;
      market_timezone?: string | null;
      metric_traces?: Record<string, unknown> | null;
      name?: string | null;
      peer_context?: string | null;
      periods?: Record<string, unknown> | null;
      research_roles?: Record<string, unknown> | null;
      signal_consistency?: Record<string, unknown> | null;
      symbol: string;
      ten_dimensions?: Array<Record<string, unknown>> | null;
      valuation_percentiles?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    ResendWebhookOut: {
      duplicate?: boolean;
      event_type: string;
      ignored_reason?: string | null;
      mapped_status: string;
      ok: boolean;
      provider_message_id?: string | null;
      skipped_regression?: number;
      svix_id?: string | null;
      updated_rows: number;
    };
    RiskConfig: {
      cooldown_bars?: number;
      max_holding_bars?: number;
      max_single_weight_pct?: number;
      risk_per_trade_pct?: number;
      stop_loss_atr_mult?: number;
      take_profit_r_mult?: number;
      trailing_stop_atr_mult?: number | null;
      [key: string]: unknown;
    };
    RiskPolicyMutationResponse: {
      policy: components["schemas"]["RiskPolicyResponse"];
      status: string;
      [key: string]: unknown;
    };
    RiskPolicyResponse: {
      execution_mode: string;
      kill_switch_active: boolean;
      kill_switch_reason?: string | null;
      live_unlocked?: boolean | null;
      max_daily_loss_pct?: number | null;
      max_gross_exposure_pct?: number | null;
      max_single_order_pct?: number | null;
      max_symbol_weight_pct?: number | null;
      [key: string]: unknown;
    };
    RootStatusResponse: {
      docs_url?: string | null;
      endpoints: Array<string>;
      name: string;
      status: string;
      version: string;
      [key: string]: unknown;
    };
    SamplePillar: {
      date_range: string;
      oos_trades_n: number;
      parquet_snapshot_sha256: string;
      pit_grade: "PIT_VERIFIED" | "PARTIAL_SURVIVORSHIP_WARN" | "NON_PIT_EXPLORATORY";
      symbol_count: number;
      timeframe: string;
      total_trades_n: number;
      universe: string;
    };
    ScoreHistoryItem: {
      composite_score?: number | null;
      created_at?: string | null;
      date?: string | null;
      id: number;
      investment_score?: number | null;
      risk_score?: number | null;
      symbol: string;
      timing_score?: number | null;
      [key: string]: unknown;
    };
    ScoreResultResponse: {
      breakdown?: Record<string, unknown> | null;
      calculation_trace?: Record<string, unknown> | null;
      canonical_symbol?: string | null;
      change_percent?: number | null;
      composite_score: number;
      consensus?: Record<string, unknown> | null;
      currency?: string | null;
      data_quality?: Record<string, unknown> | null;
      date?: string | null;
      fundamentals_summary?: Record<string, unknown> | null;
      indicators_summary?: Record<string, unknown> | null;
      investment_score: number;
      market?: string | null;
      market_timezone?: string | null;
      name?: string | null;
      price?: number | null;
      price_as_of?: string | null;
      provenance?: Record<string, unknown> | null;
      risk_score: number;
      symbol: string;
      timing_score: number;
      valuation_digestion?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    ScorecardEvaluateRequest: {
      judgment_id?: string | null;
      lower_tf_bars_by_bar?: Record<string, Array<Record<string, unknown>>> | null;
      symbol?: string | null;
      timeframe?: "1h" | "60m" | "4h" | "240m" | "1d" | "1wk" | "1w" | "1mo" | null;
      [key: string]: unknown;
    };
    ScorecardEvaluateResponse: {
      evaluated_at_utc: string;
      evaluated_count: number;
      insufficient_data_count?: number;
      items?: Array<components["schemas"]["ScorecardJudgmentItem"]>;
      matured_count: number;
      non_trading_count?: number;
      pending_count: number;
      [key: string]: unknown;
    };
    ScorecardFreezeRequest: {
      anchor_price: number;
      direction: "UP" | "DOWN" | "NEUTRAL";
      entry_zone_high?: number | null;
      entry_zone_low?: number | null;
      evidence?: Record<string, unknown> | null;
      invalidation_condition?: string | null;
      published_at_utc?: string | null;
      replay_cutoff_utc?: string | null;
      rule_version?: string;
      snapshot_sha256?: string;
      source_kind?: "BACKTEST" | "HISTORICAL_BACKFILL" | "FORWARD_PAPER" | "MANUAL_ACTUAL";
      stop_price?: number | null;
      symbol: string;
      target_price?: number | null;
      timeframe?: "1h" | "60m" | "4h" | "240m" | "1d" | "1wk" | "1w" | "1mo";
      trigger_price?: number | null;
      [key: string]: unknown;
    };
    ScorecardFreezeResponse: {
      ambiguous_touch?: boolean;
      anchor_price: number;
      chart_deeplink: string;
      completed_bars_count?: number;
      created_at_utc: string;
      direction: "UP" | "DOWN" | "NEUTRAL";
      entry_zone_high?: number | null;
      entry_zone_low?: number | null;
      eval_close_price?: number | null;
      eval_detail?: Record<string, unknown> | null;
      eval_horizon_bars?: number;
      eval_status?: "PENDING" | "MATURED" | "INSUFFICIENT_DATA" | "NON_TRADING" | "INVALIDATED";
      evaluated_at_utc?: string | null;
      evidence?: Record<string, unknown> | null;
      factual_order?: string | null;
      factual_order_zh?: string | null;
      first_touch?: string | null;
      hit?: boolean | null;
      horizon_outcomes?: Record<string, unknown> | null;
      id: string;
      invalidation_condition?: string | null;
      judgment: components["schemas"]["ScorecardJudgmentItem"];
      judgment_id: string;
      mae?: number | null;
      market: string;
      matured_bar_date?: string | null;
      mfe?: number | null;
      naive_up_hit?: boolean | null;
      plan_outcome?: Record<string, unknown> | null;
      published_at_utc: string;
      replay_cutoff_utc: string;
      resolution_rule?: string | null;
      return_pct?: number | null;
      rule_version: string;
      signed_return_pct?: number | null;
      snapshot_sha256: string;
      source_kind?: string;
      status?: "PENDING" | "MATURED" | "INSUFFICIENT_DATA" | "NON_TRADING" | "INVALIDATED";
      stock_deeplink?: string | null;
      stop_price?: number | null;
      symbol: string;
      target_price?: number | null;
      timeframe: string;
      trading_day_horizons?: Record<string, unknown> | null;
      trigger_price?: number | null;
      [key: string]: unknown;
    };
    ScorecardJudgmentItem: {
      ambiguous_touch?: boolean;
      anchor_price: number;
      chart_deeplink: string;
      completed_bars_count?: number;
      created_at_utc: string;
      direction: "UP" | "DOWN" | "NEUTRAL";
      entry_zone_high?: number | null;
      entry_zone_low?: number | null;
      eval_close_price?: number | null;
      eval_detail?: Record<string, unknown> | null;
      eval_horizon_bars?: number;
      eval_status?: "PENDING" | "MATURED" | "INSUFFICIENT_DATA" | "NON_TRADING" | "INVALIDATED";
      evaluated_at_utc?: string | null;
      evidence?: Record<string, unknown> | null;
      factual_order?: string | null;
      factual_order_zh?: string | null;
      first_touch?: string | null;
      hit?: boolean | null;
      horizon_outcomes?: Record<string, unknown> | null;
      id: string;
      invalidation_condition?: string | null;
      judgment_id: string;
      mae?: number | null;
      market: string;
      matured_bar_date?: string | null;
      mfe?: number | null;
      naive_up_hit?: boolean | null;
      plan_outcome?: Record<string, unknown> | null;
      published_at_utc: string;
      replay_cutoff_utc: string;
      resolution_rule?: string | null;
      return_pct?: number | null;
      rule_version: string;
      signed_return_pct?: number | null;
      snapshot_sha256: string;
      source_kind?: string;
      status?: "PENDING" | "MATURED" | "INSUFFICIENT_DATA" | "NON_TRADING" | "INVALIDATED";
      stock_deeplink?: string | null;
      stop_price?: number | null;
      symbol: string;
      target_price?: number | null;
      timeframe: string;
      trading_day_horizons?: Record<string, unknown> | null;
      trigger_price?: number | null;
      [key: string]: unknown;
    };
    ScorecardListResponse: {
      count?: number;
      eval_horizon_bars?: number;
      hit_rate?: number | null;
      items?: Array<components["schemas"]["ScorecardJudgmentItem"]>;
      judgments?: Array<components["schemas"]["ScorecardJudgmentItem"]>;
      neutral_count?: number;
      summary: components["schemas"]["ScorecardSummary"];
      symbol?: string | null;
      timeframe?: string | null;
      [key: string]: unknown;
    };
    ScorecardSummary: {
      ambiguous_touch_count?: number;
      avg_mae_pct?: number | null;
      avg_mfe_pct?: number | null;
      benchmarks?: Record<string, unknown>;
      by_timeframe?: Record<string, unknown>;
      denominator_policy?: string;
      directional_matured_count?: number;
      eval_horizon_bars?: number;
      hit_count?: number;
      hit_rate?: number | null;
      horizon_direction_stats?: Record<string, unknown>;
      insufficient_data_count?: number;
      invalidated_count?: number;
      matured_count?: number;
      matured_neutral_count?: number;
      mean_signed_return_pct?: number | null;
      median_signed_return_pct?: number | null;
      miss_count?: number;
      naive_baseline?: Record<string, unknown>;
      neutral_count?: number;
      non_trading_count?: number;
      pending_count?: number;
      plan_execution_stats?: Record<string, unknown>;
      sl_first_count?: number;
      source_kind_breakdown?: Record<string, number>;
      total_count?: number;
      tp_first_count?: number;
      trading_day_stats?: Record<string, unknown>;
      [key: string]: unknown;
    };
    ScreenerItemSchema: {
      analysis_status?: string | null;
      analysis_status_reason_zh?: string | null;
      asset_class?: string | null;
      change_percent?: number | null;
      composite_score: number;
      currency?: string | null;
      financial_coverage_pct?: number | null;
      financial_coverage_status?: string | null;
      financial_inputs_expected?: number | null;
      financial_inputs_measured?: number | null;
      formal_rank_eligible?: boolean | null;
      inputs_complete?: boolean | null;
      investment_score: number;
      investment_unavailable_input_labels_zh?: Array<string>;
      investment_unavailable_inputs?: Array<string>;
      market?: string | null;
      market_cap?: number | null;
      missing_financial_inputs?: Array<string>;
      name?: string | null;
      next_earnings_days?: number | null;
      not_applicable_input_labels_zh?: Array<string>;
      not_applicable_inputs?: Array<string>;
      pb_ratio?: number | null;
      pe_ratio?: number | null;
      pe_ttm_label_zh?: string | null;
      pe_ttm_status?: string | null;
      price?: number | null;
      quality_status?: string | null;
      risk_not_applicable_input_labels_zh?: Array<string>;
      risk_not_applicable_inputs?: Array<string>;
      risk_score: number;
      risk_unavailable_input_labels_zh?: Array<string>;
      risk_unavailable_inputs?: Array<string>;
      summary_note?: string | null;
      symbol: string;
      timing_score: number;
      valuation_applicable?: boolean | null;
      [key: string]: unknown;
    };
    ScreenerNearMissSchema: {
      composite_score?: number | null;
      failed_reasons?: Array<string> | null;
      name?: string | null;
      symbol: string;
      [key: string]: unknown;
    };
    ScreenerScanResponse: {
      all_items?: Array<components["schemas"]["ScreenerItemSchema"]>;
      analysis_coverage?: Record<string, unknown>;
      as_of: string;
      complete_analysis_count?: number | null;
      coverage_status: string;
      degraded_inputs_count?: number | null;
      errors?: Array<Record<string, unknown>>;
      evaluated_count: number;
      excluded?: Record<string, number>;
      failed_count: number;
      filters_applied?: Record<string, unknown>;
      financial_complete_count?: number | null;
      financial_na_count?: number | null;
      financial_partial_count?: number | null;
      items?: Array<components["schemas"]["ScreenerItemSchema"]>;
      matches_count: number;
      near_misses?: Array<components["schemas"]["ScreenerNearMissSchema"]>;
      partial_analysis_count?: number | null;
      partial_fundamentals_count?: number | null;
      pool?: Record<string, unknown>;
      score_formula?: Record<string, unknown>;
      score_note?: string | null;
      status: string;
      total_scanned: number;
      [key: string]: unknown;
    };
    ScreenerUniverseResponse: {
      capabilities?: Array<Record<string, unknown>>;
      count: number;
      markets?: Array<Record<string, unknown>>;
      symbols?: Array<string>;
      themes?: Array<Record<string, unknown>>;
      watchlist_groups?: Array<Record<string, unknown>>;
      watchlist_total?: number | null;
      [key: string]: unknown;
    };
    SecHoldings13FResponse: {
      accession?: string | null;
      available?: boolean;
      cik: string;
      filed?: string | null;
      holdings?: Array<Record<string, unknown>>;
      manager?: string | null;
      note_zh?: string | null;
      period?: string | null;
      positions?: number;
      reported_total?: number | null;
      rows?: number;
      source?: string;
      total_value?: number | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    SecInsiderTradesResponse: {
      available?: boolean;
      cik?: string | null;
      company?: string | null;
      days?: number;
      filings_scanned?: number;
      form4_in_window?: number;
      note_zh?: string | null;
      source?: string;
      summary?: Record<string, unknown>;
      symbol: string;
      trades?: Array<Record<string, unknown>>;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    SectorHeatmapItem: {
      as_of?: string | null;
      available: boolean;
      bars_used?: number | null;
      change_percent?: number | null;
      en_name: string;
      name: string;
      price?: number | null;
      quality_status?: "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "PIT_FILTERED" | (string & {}) | null;
      source?: string | null;
      symbol: string;
      [key: string]: unknown;
    };
    SectorHeatmapResponse: {
      as_of: string;
      basis: string;
      items: Array<components["schemas"]["SectorHeatmapItem"]>;
      period: string;
      [key: string]: unknown;
    };
    SecurityCoverageResponse: {
      additional_catalog_count?: number;
      as_of: string;
      bar_requests_issued: number;
      by_market: Record<string, components["schemas"]["CoverageMarketSection"]>;
      catalog_count: number;
      catalog_persisted: boolean;
      catalog_source: string;
      catalog_updated_at?: string | null;
      definitions_zh?: Record<string, string>;
      duration_ms: number;
      item_count: number;
      items?: Array<Record<string, unknown>>;
      items_included: boolean;
      items_returned: number;
      levels: Record<string, components["schemas"]["CoverageLevelSummary"]>;
      limit: number;
      market_filter?: string | null;
      quote_requests_issued: number;
      scope: string;
      source_errors?: Array<Record<string, unknown>>;
      source_identity_count?: number;
      source_status?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    SecuritySearchItem: {
      analysis_route_eligible: boolean;
      analysis_route_reason_zh?: string | null;
      canonical_symbol: string;
      catalog_origins?: Array<string>;
      catalog_source?: string | null;
      coverage_note_zh?: string | null;
      currency?: string | null;
      directory_groups?: Array<string>;
      directory_included: boolean;
      display_name?: string | null;
      exchange?: string | null;
      identity_key: string;
      instrument_type: string;
      internal_market?: string | null;
      market: string;
      market_code: string;
      market_label_zh: string;
      matched_fields?: Array<string>;
      name: string;
      names?: Array<string>;
      quote_route_eligible: boolean;
      quote_route_reason_zh?: string | null;
      reason_zh?: string | null;
      relevance?: number | null;
      simulation_route_eligible: boolean;
      simulation_route_reason_zh?: string | null;
      source_code?: string | null;
      source_codes?: Array<string>;
      source_market?: string | null;
      source_markets?: Array<string>;
      support_reason_zh?: string | null;
      support_status: string;
      supported: boolean;
      symbol: string;
      timezone?: string | null;
      venue?: string | null;
      [key: string]: unknown;
    };
    SecuritySearchResponse: {
      as_of: string;
      bar_requests_issued: number;
      catalog_available: boolean;
      catalog_count: number;
      catalog_error?: string | null;
      catalog_persisted: boolean;
      catalog_source: string;
      catalog_updated_at?: string | null;
      count: number;
      coverage_evaluated: boolean;
      duration_ms: number;
      include_unsupported: boolean;
      items?: Array<components["schemas"]["SecuritySearchItem"]>;
      limit: number;
      market_filter?: string | null;
      normalized_query: string;
      query: string;
      quote_requests_issued: number;
      scope: string;
      total: number;
      total_matches: number;
      warnings?: Array<string>;
      [key: string]: unknown;
    };
    ServiceConnectionItemOut: {
      category: string;
      config?: Record<string, unknown>;
      configured: boolean;
      description_zh: string;
      last_error?: string | null;
      last_used_at?: string | null;
      last_verified_at?: string | null;
      masked_hint?: string | null;
      name: string;
      placeholder: string;
      provider: string;
      requires_key: boolean;
      source: string;
      status: string;
      subtitle: string;
      usage: components["schemas"]["ProviderUsageOut"];
    };
    ServiceConnectionSaveRequest: {
      api_key?: string | null;
      config?: Record<string, unknown>;
    };
    ServiceConnectionTestOut: {
      checked_at: string;
      message?: string | null;
      ok: boolean;
      provider: string;
      status?: string | null;
    };
    ServiceConnectionTestRequest: {
      api_key?: string | null;
    };
    ServiceConnectionsListOut: {
      encryption_active: boolean;
      owner_scope: string;
      providers: Array<components["schemas"]["ServiceConnectionItemOut"]>;
      quota_summary: components["schemas"]["QuotaSummaryOut"];
    };
    SettingItemSchema: {
      key: string;
      persisted: boolean;
      scope: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {});
      updated_at?: string | null;
      value?: unknown;
      [key: string]: unknown;
    };
    SettingMutationResponse: {
      key: string;
      scope: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {});
      status: string;
      updated_at?: string | null;
      value?: unknown;
      [key: string]: unknown;
    };
    SettingsListResponse: {
      items?: Array<components["schemas"]["SettingItemSchema"]>;
      runtime_mode: string;
      scopes?: Record<string, "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {})>;
      [key: string]: unknown;
    };
    ShadowSessionDetailResponse: {
      id: number;
      status: string;
      strategy_id: string;
      symbol: string;
      trades?: Array<Record<string, unknown>> | null;
      [key: string]: unknown;
    };
    ShadowSessionMutationResponse: {
      session: Record<string, unknown>;
      status: string;
      [key: string]: unknown;
    };
    ShadowSessionStepResponse: {
      event_note?: string | null;
      killed_by_mortality?: boolean | null;
      reason?: string | null;
      session: Record<string, unknown>;
      stepped: boolean;
      [key: string]: unknown;
    };
    ShadowSessionsListResponse: {
      archived_count?: number;
      count: number;
      graduation_ready_count?: number;
      killed_count?: number;
      running_count?: number;
      sessions?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    ShortOtcResponse: {
      anti_misleading_warning_zh: string;
      applicable: boolean;
      as_of: string;
      market: string;
      plain_summary_zh: string;
      quality_status: string;
      short_interest?: Record<string, unknown>;
      short_sale_volume?: Record<string, unknown>;
      symbol: string;
      weekly_ats?: Record<string, unknown>;
      [key: string]: unknown;
    };
    ShortVolumeResponse: {
      available?: boolean;
      finra_symbol?: string | null;
      market?: string | null;
      note_zh?: string | null;
      short_exempt_volume?: number | null;
      short_ratio?: number | null;
      short_ratio_pct?: number | null;
      short_volume?: number | null;
      source?: string;
      symbol: string;
      total_volume?: number | null;
      trade_date?: string | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    SignalCalibrationResponse: {
      bins?: Array<Record<string, unknown>> | null;
      brier_score?: number | null;
      days: number;
      filters?: Record<string, unknown>;
      resolved_count?: number | null;
      total_ledger_records?: number;
      [key: string]: unknown;
    };
    SignalItemSchema: {
      action?: string | null;
      composite_score?: number | null;
      level?: string | null;
      market?: string | null;
      name?: string | null;
      price?: number | null;
      reason?: string | null;
      research_roles?: Record<string, unknown> | null;
      signal_tier?: string | null;
      symbol?: string | null;
      [key: string]: unknown;
    };
    SignalLedgerBackfillResponse: {
      backfill: Record<string, unknown>;
      ledger: components["schemas"]["SignalLedgerResponse"];
      [key: string]: unknown;
    };
    SignalLedgerResponse: {
      avg_expectation_drift_pct?: number | null;
      calibration?: Record<string, unknown> | null;
      days: number;
      defense_stats?: Record<string, unknown>;
      formal_signals_count?: number | null;
      items?: Array<Record<string, unknown>>;
      long_stats?: Record<string, unknown>;
      research_candidates_count?: number | null;
      settled_total?: number;
      simulations_excluded?: number | null;
      total_records: number;
      [key: string]: unknown;
    };
    SimulatedOrderResultResponse: {
      cash_after?: number | null;
      cash_before?: number | null;
      cash_currency?: string | null;
      commission?: number | null;
      currency?: string | null;
      duplicate?: boolean;
      executed_at?: string | null;
      filled_price?: number | null;
      fx_rate_to_base?: number | null;
      message?: string | null;
      notional?: number | null;
      notional_base?: number | null;
      order_id: number;
      shares: number;
      side: string;
      slippage?: number | null;
      status: string;
      symbol: string;
      [key: string]: unknown;
    };
    SimulatedPortfolioResponse: {
      account_available: boolean;
      account_base_currency?: string | null;
      as_of: string;
      asset_alpha_pnl?: number | null;
      cash?: number | null;
      cash_source?: string | null;
      currency_exposure?: Array<Record<string, unknown>>;
      display_currency: string;
      fx_quality?: string | null;
      fx_rates_per_usd?: Record<string, number> | null;
      fx_translation_pnl?: number | null;
      holdings?: Array<Record<string, unknown>>;
      holdings_value?: number;
      message?: string | null;
      multi_fx_views?: Record<string, unknown> | null;
      price_errors?: Array<Record<string, unknown>>;
      realized_return_pct?: number | null;
      recent_orders?: Array<Record<string, unknown>>;
      starting_cash?: number | null;
      total_nav?: number | null;
      total_unrealized_pnl?: number;
      [key: string]: unknown;
    };
    SrAnchorsResponse: {
      anchors?: Array<Record<string, unknown>> | null;
      available?: boolean | null;
      bottom_fishing_suppressed?: boolean | null;
      delta_confirmation?: Record<string, unknown> | null;
      locked_date?: string | null;
      market?: string | null;
      r1?: Record<string, unknown> | number | null;
      r2?: Record<string, unknown> | number | null;
      s1?: Record<string, unknown> | number | null;
      s2?: Record<string, unknown> | number | null;
      spot_price?: number | null;
      symbol: string;
      [key: string]: unknown;
    };
    StrategyApprovalMutationResponse: {
      approval: Record<string, unknown>;
      status: string;
      [key: string]: unknown;
    };
    StrategyApprovalsListResponse: {
      active_count?: number;
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    StrategyComparisonRecord: {
      cost: components["schemas"]["CostPillar"];
      data_honesty_disclosure: string;
      data_tier: string;
      db_mapped_strategy_ids: Array<string>;
      evidence_source?: "LIVE_12STAGE_DB" | "BASELINE_ESTIMATE";
      family: string;
      family_code: string;
      forward_paper: components["schemas"]["ForwardPaperPillar"];
      is_core_family: boolean;
      latest_12stage_passed_count?: number | null;
      latest_core_10_passed?: boolean;
      latest_dsr_pct?: number | null;
      latest_pbo?: number | null;
      lifecycle_stage: string;
      oos: components["schemas"]["OosPillar"];
      regime_adaptability: components["schemas"]["RegimeAdaptabilityPillar"];
      sample: components["schemas"]["SamplePillar"];
      snapshot_hash: string;
      strategy_id: string;
      title: string;
      validation_badge: string;
    };
    StrategyDriftCheckResponse: {
      auto_paused_versions?: Array<unknown>;
      checked_at: string;
      events?: Array<Record<string, unknown>>;
      events_count?: number;
      [key: string]: unknown;
    };
    StrategyFamiliesListResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    StrategyHorizonCompareResponse: {
      bars_evaluated?: number | null;
      horizons?: Array<Record<string, unknown>>;
      interval?: string | null;
      strategy_id?: string | null;
      symbol?: string | null;
      [key: string]: unknown;
    };
    StrategyLabOverviewResponse: {
      counts?: Record<string, number>;
      frozen_default_thresholds?: Record<string, unknown>;
      generated_at: string;
      leaderboard?: Array<Record<string, unknown>>;
      recent_drift_events?: Array<Record<string, unknown>>;
      triage?: Record<string, unknown>;
      [key: string]: unknown;
    };
    StrategyObituaryRecord: {
      actionable_lesson_for_kb: string;
      attribution_summary_zh: string;
      death_cause_codes: Array<string>;
      family: string;
      formal_signals_blocked?: boolean;
      n_trials_preserved: number;
      obituary_id: string;
      oos_expected_vs_forward_actual: Record<string, unknown>;
      recorded_at_utc: string;
      retention_verdict?: "RETIRED";
      risk_stop_remains_active?: boolean;
      snapshot_id: string;
      status: "REVOKED_NON_REPRODUCIBLE" | "RETIRED_OBITUARY" | "ELIMINATED_CANDIDATE";
      strategy_id: string;
      version_tag: string;
    };
    StrategyPositionsListResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    StrategySpecItem: {
      applicable_markets?: Array<string> | null;
      default_params?: Record<string, unknown>;
      description: string;
      economic_rationale?: string | null;
      execution_conditions?: string | null;
      family?: string | null;
      id: string;
      invalidation_conditions?: string | null;
      name: string;
      param_bounds?: Record<string, unknown> | null;
      risk_budget_pct?: number | null;
      supported_intervals?: Array<string> | null;
      [key: string]: unknown;
    };
    StrategySpecV2: {
      api_version?: string;
      consumer_capabilities?: components["schemas"]["ConsumerCapabilities"];
      cost_profile?: string;
      direction?: "LONG_ONLY" | "SHORT_ONLY" | "LONG_SHORT";
      engine?: "dsl_ast" | "causal_primitive" | "python_v2_sandbox";
      entry_dsl: string | Array<string>;
      execution_timing?: string;
      exit_dsl: string | Array<string>;
      family: string;
      hard_gates?: Array<string>;
      id: string;
      idea_card: components["schemas"]["IdeaCard"];
      indicator_bindings?: Array<components["schemas"]["IndicatorBinding"]>;
      lifecycle_stage?: "RESEARCH_DRAFT" | "RESEARCH_BACKTEST" | "VALIDATED_OOS" | "SHADOW_PROVING" | "ACTIVE_CHAMPION" | "WATCH_DEGRADED" | "PAUSED_BY_GUARDIAN" | "RETIRED_OBITUARY" | "REVOKED_NON_REPRODUCIBLE" | "FORMAL";
      market?: string;
      params?: Record<string, unknown>;
      risk?: components["schemas"]["RiskConfig"];
      source_origin?: "BUILTIN" | "USER_DSL" | "VISUAL_BUILDER" | "NL_AI" | "PYTHON_SANDBOX";
      stress_multiplier?: number;
      timeframe?: string;
      title: string;
      universe?: Record<string, unknown> | null;
      version?: string;
      [key: string]: unknown;
    };
    StrategyTimeframeCompareResponse: {
      honesty_statement_zh?: string | null;
      strategy_id?: string | null;
      symbol?: string | null;
      timeframes?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    StrategyVersionEnvelopeResponse: {
      version: Record<string, unknown>;
      [key: string]: unknown;
    };
    StrategyVersionsListResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    SubsystemV2ItemSchema: {
      blocks_operations?: boolean;
      data_freshness?: string | null;
      details?: Record<string, unknown>;
      error?: string | null;
      freshness_seconds?: number | null;
      key: string;
      label_zh: string;
      last_success_at?: string | null;
      next_action_zh?: string | null;
      status: string;
      [key: string]: unknown;
    };
    SubsystemsV2MatrixSchema: {
      auth: components["schemas"]["SubsystemV2ItemSchema"];
      background_scan: components["schemas"]["SubsystemV2ItemSchema"];
      broker_execution: components["schemas"]["SubsystemV2ItemSchema"];
      cloud_api: components["schemas"]["SubsystemV2ItemSchema"];
      daily_report_scheduler: components["schemas"]["SubsystemV2ItemSchema"];
      data_feeds: components["schemas"]["SubsystemV2ItemSchema"];
      database: components["schemas"]["SubsystemV2ItemSchema"];
      local_engine: components["schemas"]["SubsystemV2ItemSchema"];
      notification_channels: components["schemas"]["SubsystemV2ItemSchema"];
      [key: string]: unknown;
    };
    SymbolGuardsResponse: {
      crash_halt: Record<string, unknown>;
      market: string;
      split_guard?: Record<string, unknown> | null;
      symbol: string;
      [key: string]: unknown;
    };
    SymbolPredictionResponse: {
      available: boolean;
      data_cutoff_date?: string | null;
      feature_importance?: Array<Record<string, unknown>> | null;
      formal_signal_eligible?: boolean | null;
      generated_at?: string | null;
      market?: string | null;
      model_card?: components["schemas"]["ModelCard"] | null;
      model_version: string;
      oos_scorecard?: Record<string, unknown> | null;
      prediction?: Record<string, unknown> | null;
      quality_gate?: Record<string, unknown> | null;
      reason?: string | null;
      snapshot_meta?: Record<string, unknown> | null;
      source?: string | null;
      spacetime_15d?: Record<string, unknown> | null;
      symbol: string;
      triple_barrier_spec?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    SystemHealthResponse: {
      app_name: string;
      app_version?: string | null;
      auth_context?: Record<string, unknown>;
      cache_stats?: Record<string, unknown>;
      cache_type: string;
      checked_at: string;
      data_version?: number | null;
      database_connected: boolean;
      database_error?: string | null;
      database_url_masked: string;
      db_schema_version?: string | null;
      db_table_count?: number | null;
      environment: string;
      persistence_backend: string;
      probe_latency_ms: number;
      redis_configured: boolean;
      redis_connected?: boolean | null;
      redis_error?: string | null;
      resilience?: Record<string, unknown>;
      runtime_mode?: string | null;
      score_warmup?: Record<string, unknown> | null;
      status: string;
      subsystems?: Record<string, unknown>;
      subsystems_v2?: components["schemas"]["SubsystemsV2MatrixSchema"] | null;
      version: string;
      [key: string]: unknown;
    };
    ThemeMasterListResponse: {
      count: number;
      overlap_warnings?: Array<Record<string, unknown>>;
      themes?: Array<Record<string, unknown>>;
      version: string;
      [key: string]: unknown;
    };
    ThemeRotationResponse: {
      as_of: string;
      benchmark_return_pct?: number | null;
      benchmark_symbol: string;
      honesty_note_zh: string;
      horizon: string;
      horizon_label_zh: string;
      overlap_warnings?: Array<Record<string, unknown>>;
      plain_takeaway_zh: string;
      sectors?: Array<Record<string, unknown>>;
      theme_version: string;
      themes?: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    ThesisStressTestResponse: {
      ai_adversarial_debate?: Record<string, unknown> | null;
      bull_case?: unknown;
      canonical_symbol?: string | null;
      devils_advocate?: unknown;
      generated_at: string;
      llm_error?: string | null;
      llm_status?: string | null;
      market?: string | null;
      name?: string | null;
      pre_mortem_scenarios?: Array<Record<string, unknown>>;
      symbol: string;
      verdict: string;
      verdict_label?: string | null;
      veto_snapshot?: Record<string, unknown> | null;
      vulnerability_score: number;
      [key: string]: unknown;
    };
    TradeJournalNoteResponse: {
      frozen_judgment_preserved?: boolean;
      note?: unknown | null;
      order_id?: number | null;
      status?: string;
      [key: string]: unknown;
    };
    TradeJournalResponse: {
      by_attribution?: unknown;
      by_strategy?: Array<Record<string, unknown>>;
      by_symbol?: Array<Record<string, unknown>>;
      display_currency: string;
      fx_quality: string;
      generated_at: string;
      pnl_curve?: Array<Record<string, unknown>>;
      recent_executions?: Array<Record<string, unknown>>;
      roundtrips?: Array<Record<string, unknown>>;
      summary?: Record<string, unknown>;
      [key: string]: unknown;
    };
    TradeJournalReviewResponse: {
      ai_coach?: unknown | null;
      findings?: Array<unknown>;
      generated_at: string;
      llm_error?: string | null;
      llm_status?: string | null;
      recommendations?: Array<unknown>;
      summary?: Record<string, unknown>;
      [key: string]: unknown;
    };
    TradeLawsEvaluationResponse: {
      decision?: string | null;
      equity?: number | null;
      laws?: Array<Record<string, unknown>> | null;
      market: string;
      metrics?: Record<string, unknown>;
      side: string;
      symbol: string;
      [key: string]: unknown;
    };
    TradePlanResponse: {
      account_equity?: number | null;
      cash_available?: number | null;
      entry_price?: number | null;
      estimated_allocation?: number | null;
      expiry_date?: string | null;
      fallback_used?: Array<string> | null;
      horizon?: string | null;
      invalidation_condition?: string | null;
      max_risk_dollars?: number | null;
      method?: string | null;
      missing_fields?: Array<string> | null;
      position_cap_dollars?: number | null;
      price_as_of?: string | null;
      price_quality?: string | null;
      price_source?: string | null;
      reason?: string | null;
      risk_budget_pct?: number | null;
      risk_reward_ratio?: number | null;
      rule_disclosure_zh?: string | null;
      score_provenance?: Record<string, unknown> | null;
      scores?: Record<string, number> | null;
      side?: string | null;
      status: string;
      stop_loss?: number | null;
      suggested_shares?: number | null;
      symbol: string;
      target_1?: number | null;
      target_2?: number | null;
      thesis?: string | null;
      thesis_type?: string | null;
      [key: string]: unknown;
    };
    TradeVetoEvaluationResponse: {
      decision: string;
      deterministic_decision: string;
      devils_advocate?: unknown;
      market?: string | null;
      reason: string;
      risk_score: number;
      side: string;
      strategy_id: string;
      symbol: string;
      triggered_rules?: Array<unknown>;
      [key: string]: unknown;
    };
    TradingBotDetailResponse: {
      id: number;
      logs?: Array<Record<string, unknown>> | null;
      name?: string | null;
      status: string;
      strategy_id: string;
      symbol?: string | null;
      [key: string]: unknown;
    };
    TradingBotMutationResponse: {
      bot: Record<string, unknown>;
      status: string;
      [key: string]: unknown;
    };
    TradingBotRunResponse: {
      bot: Record<string, unknown>;
      run_log: Record<string, unknown>;
      [key: string]: unknown;
    };
    TradingBotsListResponse: {
      archived_count?: number;
      bots?: Array<Record<string, unknown>>;
      count: number;
      halted_count?: number;
      running_count?: number;
      strategies?: Array<unknown>;
      total_signals?: number;
      total_veto_blocks?: number;
      [key: string]: unknown;
    };
    TrainRadarRequest: {
      horizon?: number;
      period?: string;
      symbols?: Array<string> | null;
    };
    TrendAlertsListResponse: {
      count?: number;
      items?: Array<Record<string, unknown>>;
      unread_count?: number;
      [key: string]: unknown;
    };
    TrendAlertsMarkReadResponse: {
      unread_count: number;
      updated: number;
      [key: string]: unknown;
    };
    TrendAnalysisResponse: {
      canonical_symbol: string;
      chanlun?: Record<string, unknown>;
      currency?: string | null;
      data_quality?: Record<string, unknown> | null;
      degraded_interval_note?: string | null;
      effective_interval: string;
      generated_at: string;
      interval_label?: string | null;
      ma_trend_filter: boolean;
      market: string;
      market_timezone?: string | null;
      name?: string | null;
      plan?: Record<string, unknown> | null;
      preset: string;
      primary_stage?: Record<string, unknown> | null;
      replay?: Record<string, unknown> | null;
      requested_interval: string;
      resonance?: Record<string, unknown> | null;
      symbol: string;
      [key: string]: unknown;
    };
    TrendTimeframeItemSchema: {
      available: boolean;
      bars_count?: number;
      close?: number | null;
      interval: string;
      label_zh: string;
      last_closed_at?: string | null;
      momentum?: Record<string, unknown>;
      quality?: string;
      reason_zh?: string | null;
      structure?: Record<string, unknown>;
      trend?: Record<string, unknown>;
      volatility?: Record<string, unknown>;
      [key: string]: unknown;
    };
    TrendTimeframesResponse: {
      canonical_symbol: string;
      currency?: string | null;
      generated_at: string;
      market: string;
      name?: string | null;
      note_zh?: string | null;
      symbol: string;
      timeframes?: Array<components["schemas"]["TrendTimeframeItemSchema"]>;
      [key: string]: unknown;
    };
    TwStockOverviewResponse: {
      attribution?: string | null;
      available?: boolean;
      change?: number | null;
      close?: number | null;
      code: string;
      date?: string | null;
      dividend_yield?: number | null;
      high?: number | null;
      low?: number | null;
      market?: string | null;
      name?: string | null;
      note_zh?: string | null;
      open?: number | null;
      pb?: number | null;
      pe?: number | null;
      source?: string;
      turnover?: number | null;
      volume?: number | null;
      [key: string]: unknown;
    };
    UnifiedDeliveriesListResponse: {
      items?: Array<Record<string, unknown>>;
      total: number;
      [key: string]: unknown;
    };
    UnifiedNotifyDispatchResponse: {
      deduped_count?: number;
      event_category: string;
      event_id: string;
      failed_count?: number;
      level: string;
      results?: Array<Record<string, unknown>>;
      sent_count?: number;
      symbol: string;
      unconfigured_count?: number;
      [key: string]: unknown;
    };
    UniverseScanCreateRequest: {
      batch_size?: number;
      explicit_limit?: number | null;
      idempotency_key?: string | null;
      max_workers?: number;
      scope_key?: string;
      scope_type?: string;
      start?: boolean;
    };
    UniverseScanItemResponse: {
      attempts?: number;
      canonical_symbol?: string | null;
      currency?: string | null;
      detail?: Record<string, unknown>;
      display_name?: string | null;
      error_code?: string | null;
      error_detail?: string | null;
      group_name?: string | null;
      history_bar_count?: number | null;
      history_expected_bars?: number | null;
      history_source?: string | null;
      history_status?: string | null;
      history_sufficient?: boolean | null;
      identity_reason?: string | null;
      identity_status?: string | null;
      instrument_type?: string | null;
      latency_ms?: number | null;
      market?: string | null;
      pinned?: boolean;
      position: number;
      quote_quality?: string | null;
      quote_source?: string | null;
      quote_status?: string | null;
      quote_time?: string | null;
      simulation_eligible?: boolean | null;
      source_market?: string | null;
      source_symbol: string;
      status: string;
      timezone?: string | null;
      updated_at?: string | null;
      venue?: string | null;
      [key: string]: unknown;
    };
    UniverseScanRunListResponse: {
      items?: Array<components["schemas"]["UniverseScanRunResponse"]>;
      total?: number;
      [key: string]: unknown;
    };
    UniverseScanRunResponse: {
      batch_size: number;
      cancel_requested_at?: string | null;
      created_at?: string | null;
      definition?: Record<string, unknown> | null;
      explicit_limit?: number | null;
      failed_count: number;
      finished_at?: string | null;
      heartbeat_at?: string | null;
      idempotency_key?: string | null;
      items?: Array<components["schemas"]["UniverseScanItemResponse"]>;
      items_total?: number | null;
      last_error?: string | null;
      max_workers: number;
      partial_count: number;
      pending_count: number;
      permission_missing_count: number;
      processed_count: number;
      reused?: boolean | null;
      run_id: string;
      scope_key: string;
      scope_type: string;
      source_digest?: string | null;
      stage: string;
      started_at?: string | null;
      status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "PARTIAL" | "FAILED" | "CANCELLED";
      success_count: number;
      summary?: Record<string, unknown>;
      total_count: number;
      truncated?: boolean;
      unresolved_count: number;
      unsupported_count: number;
      [key: string]: unknown;
    };
    V2A09OpportunityItem: {
      atr_14?: number | null;
      atr_distance?: number | null;
      bar_close_utc: string;
      channel: string;
      close_price?: number | null;
      entry_price?: number | null;
      expiry_reason?: string | null;
      lifecycle_stage: string;
      market: string;
      opportunity_id: string;
      proximity_label_zh: string;
      proximity_state: string;
      risk_reward_ratio?: number | null;
      rule_summary_zh: string;
      signed_gap?: number | null;
      source: "A09_EVENT" | "LIVE_CAUSAL_SCAN";
      stage: "TRIGGERED" | "NEAR" | "WATCH" | "PLAN" | "EXECUTED" | "EXPIRED";
      stop_loss_price?: number | null;
      strategy_id: string;
      strategy_title: string;
      symbol: string;
      take_profit_price?: number | null;
      threshold_price?: number | null;
      timeframe: string;
      unit_basis?: string;
      [key: string]: unknown;
    };
    V2A09OpportunityListResponse: {
      as_of_utc: string;
      opportunities?: Array<components["schemas"]["V2A09OpportunityItem"]>;
      scanned_symbols?: Array<string>;
      schema_version?: string;
      scorecard: components["schemas"]["V2DualTrackScorecardSummary"];
      stage_counts?: Record<string, number>;
      timeframe: string;
      total_count: number;
      [key: string]: unknown;
    };
    V2A09SignalEmitRequest: {
      atr?: number | null;
      bar_close_utc: string;
      channel?: "FORMAL" | "RESEARCH_OBSERVE" | "RISK_STOP";
      consumer_id: string;
      direction?: "above" | "below";
      hard_gates_passed?: boolean;
      lifecycle_stage?: string;
      near_atr_band?: number;
      opportunity_status?: string | null;
      payload?: Record<string, unknown>;
      snapshot_id: string;
      strategy_id: string;
      symbol: string;
      threshold?: number | null;
      timeframe?: string;
      transition_type: string;
      value?: number | null;
    };
    V2A09SignalEmitResponse: {
      bar_close_utc: string;
      channel: string;
      consumer_id: string;
      created_at_utc: string;
      deduplicated: boolean;
      delivered: boolean;
      event_id: string;
      idempotency_key: string;
      lifecycle_stage: string;
      opportunity_status: string;
      proximity?: components["schemas"]["V2NearProximityResult"] | null;
      schema_version?: string;
      snapshot_id: string;
      strategy_id: string;
      symbol: string;
      timeframe: string;
      transition_type: string;
      [key: string]: unknown;
    };
    V2AccountingAnomalies: {
      gross_margin_deterioration_and_leverage_jump: boolean | null;
      inventory_vs_cogs_divergence: boolean | null;
      profit_vs_ocf_divergence: boolean | null;
      receivables_vs_revenue_divergence: boolean | null;
    };
    V2AiPrivacyStatusResponse: {
      egress_audit_count?: number;
      egress_audit_log?: Array<components["schemas"]["V2EgressAuditEntry"]>;
      egress_audit_ring_capacity?: number;
      fred_cloud_blocked?: boolean;
      l2_private_execution_default?: string;
      macro_compliance_policy: components["schemas"]["V2MacroCompliancePolicy"];
      ollama_guard: components["schemas"]["V2OllamaGuardStatus"];
      [key: string]: unknown;
    };
    V2AlphaRequest: {
      replay_cutoff_utc?: string | null;
      symbol?: string | null;
    };
    V2AlphaResponse: {
      execution_mode?: "reference_only";
      factors: Array<components["schemas"]["V2AlphaSpec"]>;
      latest?: Record<string, number | null> | null;
      live_execution_impact?: false;
      reference_only?: true;
      screening?: components["schemas"]["V2AlphaScreen"] | null;
      status: "catalog" | "ok" | "insufficient_data";
      symbol?: string | null;
      trade_date?: string | null;
      vwap_basis?: "typical_price" | null;
    };
    V2AlphaScreen: {
      fdr: Record<string, components["schemas"]["V2FactorTest"]>;
      retained: Array<string>;
      trials: number;
      vif_filter: components["schemas"]["V2VifFilter"];
    };
    V2AlphaSpec: {
      id: string;
      min_bars: number;
      name_zh: string;
    };
    V2Amihud: {
      count: number;
      illiquidity: number | null;
      per_million: number | null;
      status: "ok" | "insufficient_data";
      window: number;
    };
    V2BacktestEquityPoint: {
      benchmark: number;
      date: string;
      drawdown_pct: number;
      equity: number;
      position_qty: number;
      [key: string]: unknown;
    };
    V2BacktestHorizonRow: {
      avg_gross_return_pct?: number | null;
      avg_net_return_pct?: number | null;
      horizon_bars: number;
      median_net_return_pct?: number | null;
      sample_count: number;
      sample_sufficient: boolean;
      win_rate_pct?: number | null;
      [key: string]: unknown;
    };
    V2BacktestMetrics: {
      avg_r_multiple?: number | null;
      closed_trade_count: number;
      cost_drag_pct: number;
      gross_return_pct: number;
      max_drawdown_pct: number;
      net_return_pct: number;
      sharpe_ratio?: number | null;
      total_fees: number;
      total_slippage: number;
      win_rate_pct?: number | null;
      [key: string]: unknown;
    };
    V2BacktestRequest: {
      adjustment?: string;
      cutoff_ts?: string | null;
      end?: string | null;
      include_user_imported?: boolean;
      initial_capital?: number;
      interval?: string;
      max_bar_volume_pct?: number;
      max_holding_bars?: number | null;
      source_id?: string | null;
      spec?: components["schemas"]["StrategySpecV2"] | null;
      start?: string | null;
      stop_loss_atr_mult?: number | null;
      strategy_id?: string | null;
      symbol: string;
      take_profit_r_mult?: number | null;
    };
    V2BacktestResponse: {
      bars_evaluated: number;
      closed_bars_only?: boolean;
      date_range: string;
      deterministic_hash: string;
      diagnostics?: Record<string, unknown>;
      equity_curve?: Array<components["schemas"]["V2BacktestEquityPoint"]>;
      execution_model_version: string;
      execution_timing?: string;
      horizon_summary?: Array<components["schemas"]["V2BacktestHorizonRow"]>;
      indicator_manifest_hash: string;
      interval: string;
      market: string;
      metrics: components["schemas"]["V2BacktestMetrics"];
      parquet_snapshot_sha256: string;
      schema_version?: string;
      snapshot_hash?: string | null;
      strategy_id: string;
      stress_test: components["schemas"]["V2BacktestStressTest"];
      symbol: string;
      trades?: Array<components["schemas"]["V2BacktestTradeRecord"]>;
      [key: string]: unknown;
    };
    V2BacktestStressLevel: {
      avg_r_multiple?: number | null;
      cost_multiplier: number;
      return_pct: number;
      sharpe_ratio?: number | null;
      total_fees: number;
      total_slippage: number;
      [key: string]: unknown;
    };
    V2BacktestStressTest: {
      "1x": components["schemas"]["V2BacktestStressLevel"];
      "2x": components["schemas"]["V2BacktestStressLevel"];
      "3x": components["schemas"]["V2BacktestStressLevel"];
      breakeven_cost_mult?: number | null;
      passes_2x_gate?: boolean;
      [key: string]: unknown;
    };
    V2BacktestTradeRecord: {
      entry_date: string;
      entry_price: number;
      exit_date: string;
      exit_price: number;
      exit_reason: string;
      fee: number;
      holding_bars: number;
      net_pnl: number;
      qty: number;
      r_multiple?: number | null;
      slippage_cost: number;
      [key: string]: unknown;
    };
    V2BackupCreateRequest: {
      label?: string;
    };
    V2BackupCreateResponse: {
      audit_fail_count?: number;
      audit_ok: boolean;
      audit_warn_count?: number;
      backup_id: string;
      created_at_utc: string;
      filename: string;
      has_sha256_sidecar?: boolean;
      label?: string;
      live_execution_locked_off?: boolean;
      sha256: string;
      size_bytes: number;
      status?: string;
      [key: string]: unknown;
    };
    V2BackupItem: {
      backup_id: string;
      created_at_utc: string;
      filename: string;
      has_sha256_sidecar?: boolean;
      sha256: string;
      size_bytes: number;
      [key: string]: unknown;
    };
    V2BackupListResponse: {
      backups?: Array<components["schemas"]["V2BackupItem"]>;
      count?: number;
      live_execution_locked_off?: boolean;
      [key: string]: unknown;
    };
    V2BreadthRequest: {
      replay_cutoff_utc?: string | null;
      symbol?: string | null;
      symbols?: Array<string> | null;
    };
    V2BreadthResponse: {
      dispersion: components["schemas"]["V2Dispersion"];
      internals: components["schemas"]["V2MarketInternals"];
      securities: Record<string, components["schemas"]["V2SecurityAnalytics"]>;
      status: "ok" | "insufficient_data";
      unavailable_symbols: Array<string>;
    };
    V2CalendarGroup: {
      count: number;
      low_sample: boolean;
      mean: number | null;
      median: number | null;
      period: number;
      win_rate: number | null;
    };
    V2CompiledStrategyIR: {
      cost_profile: string;
      direction: string;
      effective_lifecycle_stage: string;
      engine: string;
      entry_ast_node_count?: number;
      entry_expressions?: Array<string>;
      execution_model_version: string;
      execution_timing: string;
      exit_ast_node_count?: number;
      exit_expressions?: Array<string>;
      family: string;
      formal_eligible: boolean;
      hard_gates?: Array<string>;
      id: string;
      indicator_aliases?: Array<string>;
      indicator_manifest_hash: string;
      inferred_units?: Record<string, string>;
      market: string;
      optimizable_param_count?: number;
      source_origin: string;
      stress_multiplier: number;
      timeframe: string;
      title: string;
      version: string;
      [key: string]: unknown;
    };
    V2ConcentrationWarning: {
      code: string;
      message: string;
      sector: string;
      severity: string;
      threshold: number;
      weight: number;
      [key: string]: unknown;
    };
    V2CsvImportRowError: {
      message: string;
      row: number;
      [key: string]: unknown;
    };
    V2DataBackfillJobResponse: {
      cancelled_at_utc?: string | null;
      created_at_utc: string;
      error_code?: string | null;
      error_message?: string | null;
      finished_at_utc?: string | null;
      frozen_input_sha256: string;
      idempotency_key?: string | null;
      job_id: string;
      job_type: string;
      network_deferred?: boolean;
      offline_mode?: boolean;
      payload_summary?: components["schemas"]["V2JobPayloadSummary"] | null;
      progress_done?: number;
      progress_total?: number;
      result?: unknown | null;
      result_sha256?: string | null;
      reused?: boolean;
      stage: string;
      started_at_utc?: string | null;
      status: string;
      symbols?: Array<string>;
      timeframe?: string;
      validation_verdict?: string | null;
      [key: string]: unknown;
    };
    V2DataHealthJobSummary: {
      created_at_utc: string;
      job_type: string;
      progress_done: number;
      progress_total: number;
      status: string;
      [key: string]: unknown;
    };
    V2DataHealthResponse: {
      computing: boolean;
      datasets: Array<components["schemas"]["V2DatasetHealth"]>;
      last_error: string | null;
      last_success_at: string | null;
      overall_status: "ok" | "degraded" | "missing" | "computing";
      recent_job_summary: components["schemas"]["V2DataHealthJobSummary"] | null;
      stale: boolean;
      summary_zh: string;
      survivorship_coverage_ratio: number | null;
      survivorship_warning: boolean;
      validity_tag: "EXPLORATORY_SURVIVORSHIP_BIASED" | "PIT_SURVIVORSHIP_VERIFIED";
      [key: string]: unknown;
    };
    V2DataHealthSummaryResponse: {
      computing: boolean;
      last_error: string | null;
      last_success_at: string | null;
      overall_status: "ok" | "degraded" | "missing" | "computing";
      recent_job_summary: components["schemas"]["V2DataHealthJobSummary"] | null;
      stale: boolean;
      summary_zh: string;
      survivorship_coverage_ratio: number | null;
      survivorship_warning: boolean;
      validity_tag: "EXPLORATORY_SURVIVORSHIP_BIASED" | "PIT_SURVIVORSHIP_VERIFIED";
      [key: string]: unknown;
    };
    V2DataManagerOverviewResponse: {
      as_of_utc: string;
      computing: boolean;
      last_error: string | null;
      last_success_at: string | null;
      offline_ready?: boolean;
      parquet_storage: components["schemas"]["V2ParquetStorageSummary"] | null;
      provider_contracts: components["schemas"]["V2ProviderContractsBundle"];
      sqlite_storage: components["schemas"]["V2SqliteStorageSummary"] | null;
      tier0_active?: Array<components["schemas"]["V2ProviderCapabilityCard"]>;
      tier1_prewired?: Array<components["schemas"]["V2ProviderCapabilityCard"]>;
      [key: string]: unknown;
    };
    V2DatasetHealth: {
      as_of: string | null;
      dataset_id: string;
      expected_as_of: string | null;
      label_zh: string;
      lag_units: number | null;
      reason_zh: string;
      row_count: number | null;
      semantics: "trade_date" | "report_period";
      status: "ok" | "stale" | "missing" | "computing" | "error";
      symbol_count: number | null;
      [key: string]: unknown;
    };
    V2DiscoveryInstrumentItem: {
      as_of_date?: string | null;
      atr_pct?: number | null;
      bars_count?: number;
      change_pct?: number | null;
      data_status: string;
      market: string;
      name: string;
      name_zh: string;
      price?: number | null;
      regime: components["schemas"]["V2MarketRegime"];
      rsi14?: number | null;
      sector: string;
      sector_zh: string;
      sparkline?: Array<number>;
      strategy_signals?: Array<components["schemas"]["V2DiscoveryStrategySignal"]>;
      symbol: string;
      themes?: Array<string>;
      volume_ratio?: number | null;
      [key: string]: unknown;
    };
    V2DiscoveryStrategySignal: {
      bar_date?: string | null;
      classification: string;
      direction: string;
      family_id: string;
      family_name_zh: string;
      rule_summary: string;
      [key: string]: unknown;
    };
    V2Dispersion: {
      active: Array<number>;
      dates: Array<string>;
      iqr: Array<number | null>;
      rolling_percentile: Array<number | null>;
      status: "ok" | "insufficient_data";
      std: Array<number | null>;
      window: number;
    };
    V2Drawdown: {
      episodes: Array<components["schemas"]["V2DrawdownEpisode"]>;
      max_drawdown: number | null;
      peak_index: number | null;
      recovery_index: number | null;
      status: "ok" | "insufficient_data";
      trough_index: number | null;
      ulcer_index: number | null;
      underwater: Array<number | null>;
    };
    V2DrawdownEpisode: {
      depth: number;
      duration: number;
      peak_index: number;
      recovery_days: number | null;
      recovery_index: number | null;
      trough_index: number;
    };
    V2DualTrackScorecardSummary: {
      min_sample_threshold?: number;
      v1_legacy_12bar: components["schemas"]["V2DualTrackScorecardTrack"];
      v2_multi_h: components["schemas"]["V2DualTrackScorecardTrack"];
      [key: string]: unknown;
    };
    V2DualTrackScorecardTrack: {
      avg_net_return_pct?: number | null;
      disclosure_zh: string;
      horizons?: Array<components["schemas"]["V2ScorecardTrackHorizon"]>;
      label_zh: string;
      min_sample_threshold?: number;
      read_only: boolean;
      sample_count: number;
      sample_sufficient: boolean;
      track_id: "v2_multi_h" | "v1_legacy_12bar";
      win_rate_pct?: number | null;
      [key: string]: unknown;
    };
    V2DupontRequest: {
      annual_statements?: Array<Record<string, string | number | boolean | null>> | null;
      as_of_date?: string | null;
      market_cap?: number | null;
      pit_records?: Array<Record<string, string | number | boolean | null>> | null;
    };
    V2DupontResponse: {
      anomalies: components["schemas"]["V2AccountingAnomalies"];
      execution_mode?: "reference_only";
      fundamental_factors?: Record<string, number | null> | null;
      live_execution_impact?: false;
      reference_only?: true;
      series: Array<components["schemas"]["V2DupontYear"]>;
    };
    V2DupontYear: {
      accrual_gap: number | null;
      asset_turnover: number | null;
      debt_to_assets: number | null;
      dio: number | null;
      dso: number | null;
      ebit_margin: number | null;
      equity_multiplier: number | null;
      gross_margin: number | null;
      identity_error_3: number | null;
      identity_error_5: number | null;
      interest_burden: number | null;
      net_margin: number | null;
      period_end: string;
      roe: number | null;
      roe_3_factor: number | null;
      roe_5_factor: number | null;
      tax_burden: number | null;
      year: number;
    };
    V2EgressAuditEntry: {
      audit_id: string;
      endpoint: string;
      provider: string;
      redacted_categories?: Array<string>;
      redaction_count?: number;
      scrubbed_preview: string;
      timestamp_utc: string;
      [key: string]: unknown;
    };
    V2EvidenceRef: {
      ai_training_allowed?: boolean;
      available_at_utc?: string | null;
      category: string;
      copyright_class: string;
      derivation: string;
      evidence_id: string;
      instrument_id: string;
      local_snapshot_sha256?: string | null;
      metric_key: string;
      pit_verified?: boolean;
      source_id: string;
      source_tier: string;
      symbol: string;
      unit: string;
      value?: unknown | null;
      venue_scope: string;
      [key: string]: unknown;
    };
    V2FactorDraftSpecSummary: {
      audit_ok?: boolean;
      factor_name: string;
      formal_eligible?: boolean;
      lifecycle_stage?: string;
      snapshot_hash?: string | null;
      spec_dict?: Record<string, unknown>;
      spec_yaml?: string;
      [key: string]: unknown;
    };
    V2FactorEvaluationItem: {
      collinearity_blocked?: boolean;
      decay_curve?: Array<components["schemas"]["V2FactorHorizonPoint"]>;
      description: string;
      factor_name: string;
      fdr_q_value?: number | null;
      fdr_significant?: boolean;
      hac_tstat?: number | null;
      icir?: number | null;
      long_only_net_curve: components["schemas"]["V2FactorLongOnlyCostSummary"];
      n_dates?: number;
      ols_neutralization: components["schemas"]["V2FactorOlsNeutralizationSummary"];
      p_value?: number | null;
      primary_horizon: number;
      quantile_monotonicity?: number | null;
      quantiles?: Array<components["schemas"]["V2FactorQuantileBucket"]>;
      rank_ic?: number | null;
      uses_quant_core_indicators?: boolean;
      vif?: number | null;
      [key: string]: unknown;
    };
    V2FactorHorizonPoint: {
      hac_tstat?: number | null;
      horizon: number;
      icir?: number | null;
      n_dates?: number;
      p_value?: number | null;
      rank_ic?: number | null;
      [key: string]: unknown;
    };
    V2FactorLabRequest: {
      adjustment?: string;
      compile_top_draft?: boolean;
      factors?: Array<string> | null;
      horizons?: Array<number>;
      in_sample_ratio?: number;
      include_user_imported?: boolean;
      mad_sigma?: number;
      primary_horizon?: number;
      survivorship_coverage_ratio?: number | null;
      symbols?: Array<string> | null;
      timeframe?: string;
    };
    V2FactorLabResponse: {
      as_of_utc: string;
      collinearity_blocked_factors?: Array<string>;
      compiled_strategy_draft?: components["schemas"]["V2FactorDraftSpecSummary"] | null;
      correlation_matrix?: Record<string, Record<string, number | null>>;
      date_range?: string | null;
      engine?: string;
      execution_model_version: string;
      execution_timing?: string;
      factors?: Array<components["schemas"]["V2FactorEvaluationItem"]>;
      in_sample_ratio?: number;
      lookahead_flips?: number;
      mad_sigma?: number;
      missing_symbols?: Array<string>;
      panel_rows?: number;
      schema_version?: string;
      survivorship_coverage_ratio: number;
      survivorship_warning: boolean;
      symbols_evaluated?: Array<string>;
      symbols_requested?: Array<string>;
      timeframe: string;
      validity_tag: string;
      [key: string]: unknown;
    };
    V2FactorLongOnlyCostSummary: {
      avg_turnover_pct?: number | null;
      cost_drag_1x_pct?: number | null;
      cost_drag_2x_pct?: number | null;
      curve?: Array<components["schemas"]["V2FactorNetCurvePoint"]>;
      execution_model_version: string;
      gross_return_pct?: number | null;
      net_1x_return_pct?: number | null;
      net_2x_return_pct?: number | null;
      passes_2x_cost_gate?: boolean;
      rebalance_horizon: number;
      [key: string]: unknown;
    };
    V2FactorNetCurvePoint: {
      date: string;
      gross_nav: number;
      holdings_count?: number;
      net_1x_nav: number;
      net_2x_nav: number;
      [key: string]: unknown;
    };
    V2FactorOlsNeutralizationSummary: {
      fit_split?: string;
      is_date_cutoff?: string | null;
      is_observations?: number;
      oos_observations?: number;
      r2_in_sample?: number | null;
      sectors_used?: Array<string>;
      size_proxy_beta?: number | null;
      [key: string]: unknown;
    };
    V2FactorQuantileBucket: {
      mean_forward_return_pct?: number | null;
      observation_count?: number;
      quantile: string;
      [key: string]: unknown;
    };
    V2FactorTest: {
      n: number;
      p_value: number | null;
      q_value: number | null;
      rejected: boolean | null;
    };
    V2FamaMacBethRequest: {
      asset_returns: Array<Array<number | null>>;
      factor_returns: Array<Array<number | null>>;
      newey_west_lag?: number;
      window?: number | null;
    };
    V2FamaMacBethResponse: {
      betas: Array<Array<number | null>> | null;
      gammas: Array<Array<number | null>> | null;
      intercept: number | null;
      mean_r_squared: number | null;
      newey_west_lag: number;
      periods: number;
      reason: string | null;
      risk_premia: Array<number | null> | null;
      status: "ok" | "insufficient_data";
      t_stats: Array<number | null> | null;
      window: number | null;
    };
    V2FrontierThemeItem: {
      avg_change_pct?: number | null;
      description_zh: string;
      discovery_only_notice_zh: string;
      is_discovery_only?: boolean;
      local_cached_count?: number;
      name_en: string;
      name_zh: string;
      slug: string;
      symbol_count?: number;
      symbols?: Array<string>;
      theme_id: string;
      [key: string]: unknown;
    };
    V2FrozenBundleBuildRequest: {
      config?: Record<string, unknown>;
      strategy_snapshots?: Array<Record<string, unknown>>;
      symbols: Array<string>;
      timeframe?: string;
    };
    V2FrozenBundleResponse: {
      bundle_id: string;
      bundle_sha256: string;
      contains_secrets?: boolean;
      contains_sqlite_files?: boolean;
      created_at_utc: string;
      data_compliance?: Record<string, unknown>;
      estimated_peak_rss_mb: number;
      idempotency_key: string;
      job_type: string;
      live_execution_locked_off?: boolean;
      push_mode?: string;
      schema_version?: string;
      strategy_snapshots?: Array<Record<string, unknown>>;
      symbol_count: number;
      symbols?: Array<string>;
      timeframe: string;
      workload_config?: Record<string, unknown>;
      [key: string]: unknown;
    };
    V2HypothesisCheckRun: {
      checked_at_utc?: string | null;
      details?: Record<string, unknown>;
      hypothesis_id: string;
      id: string;
      outcome: string;
      [key: string]: unknown;
    };
    V2HypothesisListResponse: {
      allowed_invalidation_rule_types?: Array<string>;
      count?: number;
      items?: Array<components["schemas"]["V2HypothesisRecord"]>;
      [key: string]: unknown;
    };
    V2HypothesisPostmortem: {
      attribution_tag: string;
      hypothesis_id: string;
      id: string;
      note_text: string;
      updated_at_utc?: string | null;
      [key: string]: unknown;
    };
    V2HypothesisPostmortemResponse: {
      frozen_judgment_hash: string;
      frozen_judgment_preserved: boolean;
      hypothesis_id: string;
      postmortem: components["schemas"]["V2HypothesisPostmortem"];
      status: string;
      [key: string]: unknown;
    };
    V2HypothesisRecord: {
      anchor_price?: number | null;
      book_type: string;
      check_runs?: Array<components["schemas"]["V2HypothesisCheckRun"]>;
      created_at_utc: string;
      direction: string;
      frozen_judgment_hash: string;
      horizon_days: number;
      id: string;
      invalidation_rules?: Array<Record<string, unknown>>;
      invalidation_rules_json: string;
      linked_opportunity_id?: string | null;
      linked_plan_id?: string | null;
      linked_snapshot_id?: string | null;
      linked_trade_ids?: Array<string>;
      postmortem?: components["schemas"]["V2HypothesisPostmortem"] | null;
      status: string;
      symbol: string;
      thesis_text: string;
      [key: string]: unknown;
    };
    V2JobCancelResponse: {
      cancelled_at_utc: string;
      job_id: string;
      previous_status?: string | null;
      status: string;
      [key: string]: unknown;
    };
    V2JobListResponse: {
      active_count?: number;
      cancelled_count?: number;
      count?: number;
      failed_count?: number;
      items?: Array<components["schemas"]["V2JobRecord"]>;
      queued_count?: number;
      queued_offline_count?: number;
      running_count?: number;
      succeeded_count?: number;
      total?: number;
      [key: string]: unknown;
    };
    V2JobPayloadSummary: {
      market?: string | null;
      mode?: string | null;
      offline_mode?: boolean;
      symbols?: Array<string> | null;
      timeframe?: string | null;
      [key: string]: unknown;
    };
    V2JobRecord: {
      cancelled_at_utc?: string | null;
      created_at_utc: string;
      error_code?: string | null;
      error_message?: string | null;
      finished_at_utc?: string | null;
      frozen_input_sha256: string;
      idempotency_key?: string | null;
      job_id: string;
      job_type: string;
      payload_summary?: components["schemas"]["V2JobPayloadSummary"] | null;
      progress_done?: number;
      progress_total?: number;
      result?: unknown | null;
      result_sha256?: string | null;
      stage: string;
      started_at_utc?: string | null;
      status: string;
      validation_verdict?: string | null;
      [key: string]: unknown;
    };
    V2LedgerAuditFinding: {
      code: string;
      deployment_id?: unknown | null;
      invariant: string;
      level: string;
      message: string;
      scope?: string | null;
      [key: string]: unknown;
    };
    V2LedgerBookBucket: {
      account_count?: number;
      available_cash?: number | null;
      book_type: string;
      currency?: string;
      holdings_value?: number | null;
      live_execution_locked_off?: boolean;
      status?: string;
      total_equity?: number | null;
      unrealized_pnl?: number | null;
      [key: string]: unknown;
    };
    V2LedgerSummary: {
      broker_readonly: components["schemas"]["V2LedgerBookBucket"];
      cross_book_sum_forbidden?: boolean;
      live_execution_locked_off?: boolean;
      local_paper: components["schemas"]["V2LedgerBookBucket"];
      manual_imported: components["schemas"]["V2LedgerBookBucket"];
      [key: string]: unknown;
    };
    V2MacroCompliancePolicy: {
      fred_blocked_for_cloud_llm: boolean;
      fred_blocked_for_ml: boolean;
      require_ai_training_allowed: boolean;
      required_copyright_class: string;
      [key: string]: unknown;
    };
    V2MacroPulseItem: {
      as_of_date?: string | null;
      change_pct?: number | null;
      is_live?: boolean;
      key: string;
      label: string;
      label_zh: string;
      source: string;
      sparkline?: Array<number>;
      status: string;
      symbol: string;
      value?: number | null;
      [key: string]: unknown;
    };
    V2ManualCsvImportResponse: {
      account_id: number;
      book_type?: string;
      deduped_count?: number;
      errors?: Array<components["schemas"]["V2CsvImportRowError"]>;
      imported_count?: number;
      live_execution_locked_off?: boolean;
      reconciliation?: Record<string, unknown>;
      total_processed?: number;
      [key: string]: unknown;
    };
    V2MarketDiscoveryFilters: {
      market?: string;
      q?: string;
      theme?: string | null;
      [key: string]: unknown;
    };
    V2MarketDiscoveryResponse: {
      as_of_utc: string;
      filters: components["schemas"]["V2MarketDiscoveryFilters"];
      frontier_themes?: Array<components["schemas"]["V2FrontierThemeItem"]>;
      instruments?: Array<components["schemas"]["V2DiscoveryInstrumentItem"]>;
      offline_ready?: boolean;
      sectors?: Array<components["schemas"]["V2MarketSectorItem"]>;
      total_instruments?: number;
      [key: string]: unknown;
    };
    V2MarketInternals: {
      active: number;
      advance_decline_ratio: number | null;
      advances: number | null;
      declines: number | null;
      high_low_eligible: number;
      lookback: number;
      new_high_low_ratio: number | null;
      new_highs: number | null;
      new_lows: number | null;
      pct_above_sma20: number | null;
      pct_above_sma200: number | null;
      pct_above_sma50: number | null;
      sma_eligible: Record<string, number>;
      status: "ok" | "insufficient_data";
      unchanged: number | null;
    };
    V2MarketRegime: {
      as_of_date?: string | null;
      bars_used?: number;
      benchmark_symbol?: string | null;
      code: string;
      evidence?: Record<string, unknown>;
      label_zh: string;
      trend: string;
      volatility: string;
      [key: string]: unknown;
    };
    V2MarketSectorItem: {
      advancers?: number;
      avg_change_pct?: number | null;
      decliners?: number;
      instrument_count?: number;
      leaders?: Array<components["schemas"]["V2SectorLeaderItem"]>;
      priced_count?: number;
      sector: string;
      sector_zh: string;
      symbols?: Array<string>;
      unchanged?: number;
      [key: string]: unknown;
    };
    V2MortalityCascadeRequest: {
      n_trials_before: number;
      obituary_summary: string;
      reason_codes: Array<string>;
      snapshot_id: string;
      strategy_id: string;
    };
    V2MortalityCascadeResponse: {
      expired_event_ids?: Array<string>;
      expired_opportunities_count?: number;
      formal_signals_blocked?: boolean;
      lifecycle_stage?: string;
      n_trials_after: number;
      n_trials_before: number;
      n_trials_preserved?: boolean;
      obituary_id: string;
      obituary_summary: string;
      preserved_risk_stops_count?: number;
      reason_codes?: Array<string>;
      recorded_at_utc: string;
      retention_verdict?: string;
      risk_stop_remains_active?: boolean;
      schema_version?: string;
      scorecard_preserved_readonly?: boolean;
      snapshot_id: string;
      strategy_id: string;
      [key: string]: unknown;
    };
    V2NearProximityResult: {
      atr_distance?: number | null;
      direction?: string;
      hard_gates_passed?: boolean;
      near_atr_band?: number | null;
      reason?: string | null;
      signed_gap?: number | null;
      state: string;
      unit_basis?: string;
      [key: string]: unknown;
    };
    V2NlDraftAuditIssue: {
      code: string;
      expression?: string | null;
      field: string;
      message: string;
      severity?: string;
      [key: string]: unknown;
    };
    V2NlDraftRequest: {
      market?: string | null;
      prompt: string;
      symbol?: string | null;
      timeframe?: string | null;
    };
    V2NlDraftResponse: {
      compiled_ir?: Record<string, unknown> | null;
      detected_template: string;
      diagnostics_zh?: Array<string>;
      engine?: "dsl_ast";
      formal_eligible?: boolean;
      lifecycle_stage?: "RESEARCH_DRAFT";
      nl_ai_locked_to_draft?: boolean;
      parsed_parameters?: Record<string, unknown>;
      schema_version?: string;
      snapshot_hash?: string | null;
      source_origin?: "NL_AI";
      spec_dict?: Record<string, unknown> | null;
      spec_yaml?: string;
      valid: boolean;
      violations?: Array<components["schemas"]["V2NlDraftAuditIssue"]>;
      warnings?: Array<components["schemas"]["V2NlDraftAuditIssue"]>;
      [key: string]: unknown;
    };
    V2OllamaGuardStatus: {
      allow_redirects?: boolean;
      allowed_in_current_mode: boolean;
      allowed_origin: string;
      allowed_paths?: Array<string>;
      fingerprint_endpoint: string;
      fingerprint_verified?: boolean;
      last_verified_at_utc?: string | null;
      required_runtime_mode: string;
      runtime_mode: string;
      verified_models?: Array<string>;
      zero_egress_badge_active?: boolean;
      [key: string]: unknown;
    };
    V2OvernightIntraday: {
      count: number;
      cumulative_intraday: number | null;
      cumulative_overnight: number | null;
      excluded: number;
      intraday: Array<number | null>;
      overnight: Array<number | null>;
      status: "ok" | "insufficient_data" | "partial";
    };
    V2ParquetPartitionItem: {
      bytes?: number;
      date_range?: Record<string, string | null>;
      files?: number;
      market: string;
      missing_day_gap_count?: number;
      missing_day_gaps?: Array<Record<string, unknown>>;
      missing_days_total?: number;
      rows?: number;
      symbol_count?: number;
      symbols?: Array<string>;
      timeframe: string;
      [key: string]: unknown;
    };
    V2ParquetStorageSummary: {
      archive_bytes?: number;
      archive_files?: number;
      engine?: string;
      missing_day_gap_count?: number;
      partitions?: Array<components["schemas"]["V2ParquetPartitionItem"]>;
      scanned_at_utc?: string | null;
      total_bytes?: number;
      total_files?: number;
      total_rows?: number;
      total_symbols?: number;
      [key: string]: unknown;
    };
    V2Persistence: {
      autocorrelations: Array<number | null>;
      count: number;
      min_count: number;
      status: "ok" | "insufficient_data" | "constant_series";
      variance_ratios: Array<components["schemas"]["V2VarianceRatio"]>;
    };
    V2PlateauCell: {
      col_index: number;
      full_return_pct: number;
      is_default_cell?: boolean;
      is_return_pct: number;
      is_sharpe?: number | null;
      oos_max_drawdown_pct: number;
      oos_positive: boolean;
      oos_return_pct: number;
      oos_sharpe?: number | null;
      oos_trade_count: number;
      row_index: number;
      x_param: string;
      x_value: number;
      y_param: string;
      y_value: number;
      [key: string]: unknown;
    };
    V2PlateauRequest: {
      adjustment?: string;
      cost_multiplier?: number;
      in_sample_ratio?: number;
      include_user_imported?: boolean;
      initial_capital?: number;
      interval?: string;
      max_bar_volume_pct?: number;
      strategy_id?: string;
      symbol?: string;
      x_param?: string | null;
      x_values?: Array<number> | null;
      y_param?: string | null;
      y_values?: Array<number> | null;
    };
    V2PlateauResponse: {
      as_of_utc: string;
      bars_evaluated: number;
      cells?: Array<components["schemas"]["V2PlateauCell"]>;
      execution_model_version: string;
      execution_timing?: string;
      grid_cols: number;
      grid_rows: number;
      in_sample: components["schemas"]["V2WalkForwardSplitMetrics"];
      in_sample_ratio: number;
      indicator_manifest_hash: string;
      interval: string;
      market: string;
      matrix?: Array<Array<components["schemas"]["V2PlateauCell"]>>;
      n_trials_increment: number;
      oos_decay_pct?: number | null;
      oos_positive_cells: number;
      out_of_sample: components["schemas"]["V2WalkForwardSplitMetrics"];
      plateau_pass_pct: number;
      plateau_pass_ratio: number;
      plateau_verdict: "ROBUST_PLATEAU" | "FRAGILE_PEAK" | "NEGATIVE_OOS";
      schema_version?: string;
      strategy_id: string;
      symbol: string;
      total_cells: number;
      x_label_zh: string;
      x_param: string;
      x_values?: Array<number>;
      y_label_zh: string;
      y_param: string;
      y_values?: Array<number>;
      [key: string]: unknown;
    };
    V2PortfolioAccountMeta: {
      access_mode?: string | null;
      broker: string;
      environment?: string | null;
      id: number;
      name: string;
      status?: string | null;
      [key: string]: unknown;
    };
    V2PortfolioAllocateResponse: {
      buy_turnover?: number | null;
      cash_weight?: number;
      cost_breakdown?: Record<string, Record<string, unknown>>;
      cost_model?: string;
      current_weights?: Record<string, number>;
      deltas?: Record<string, number>;
      diagnostics?: Record<string, unknown>;
      engine: string;
      estimated_cost_drag?: number;
      estimated_cost_drag_bps?: number;
      expected_annual_vol?: number | null;
      expected_cvar_95?: number | null;
      gross_turnover?: number | null;
      infeasibility_reason?: string | null;
      live_execution_locked_off?: boolean;
      method: string;
      one_way_turnover?: number | null;
      sell_turnover?: number | null;
      status: string;
      total_allocation?: number | null;
      weights?: Record<string, number>;
      [key: string]: unknown;
    };
    V2PortfolioBookDetailResponse: {
      accounts?: Array<components["schemas"]["V2PortfolioAccountMeta"]>;
      attribution_breakdown?: Record<string, number>;
      attribution_state: string;
      book_type: string;
      cash?: number;
      cash_by_currency?: Record<string, number>;
      concentration_threshold?: number;
      concentration_warnings?: Array<components["schemas"]["V2ConcentrationWarning"]>;
      equity?: number;
      holdings_value?: number;
      label_zh: string;
      live_execution_locked_off?: boolean;
      positions?: Array<components["schemas"]["V2PortfolioPositionItem"]>;
      read_only?: boolean;
      sessions_count?: number;
      [key: string]: unknown;
    };
    V2PortfolioBookSummary: {
      accounts_count?: number | null;
      book_type: string;
      cash?: number;
      cash_by_currency?: Record<string, number>;
      equity?: number;
      holdings_value?: number;
      label_zh: string;
      live_execution_locked_off?: boolean;
      positions_count?: number;
      read_only?: boolean;
      sessions_count?: number | null;
      [key: string]: unknown;
    };
    V2PortfolioBooksResponse: {
      books?: Record<string, components["schemas"]["V2PortfolioBookSummary"]>;
      cross_book_aggregation_forbidden?: boolean;
      live_execution_locked_off?: boolean;
      [key: string]: unknown;
    };
    V2PortfolioJournalResponse: {
      count?: number;
      entries?: Array<components["schemas"]["V2TradeJournalEntry"]>;
      live_execution_locked_off?: boolean;
      [key: string]: unknown;
    };
    V2PortfolioPositionItem: {
      account_id?: number | null;
      attribution_state: string;
      avg_entry_price: number;
      currency: string;
      mark_price: number;
      market_value: number;
      quantity: number;
      sector?: string | null;
      session_id?: number | null;
      strategy_id: string;
      symbol: string;
      weight?: number;
      [key: string]: unknown;
    };
    V2PrewiredTier1Slot: {
      cost_note: string;
      display_name: string;
      options_coverage: string;
      orderflow_fidelity: string;
      protocol_interface: string;
      provider_id: string;
      status: string;
      tape_scope: string;
      [key: string]: unknown;
    };
    V2ProviderCapabilityCard: {
      active_in_tier0?: boolean | null;
      ai_training_allowed?: boolean | null;
      copyright_class?: string | null;
      cost_note?: string | null;
      display_name: string;
      exchange_entitlement_required?: boolean | null;
      latency_class?: string | null;
      monthly_cost?: string | null;
      options_coverage: string;
      orderflow_fidelity: string;
      protocol_interface?: string | null;
      provider_id: string;
      redistribution_allowed?: boolean | null;
      status: string;
      tape_scope: string;
      [key: string]: unknown;
    };
    V2ProviderContractsBundle: {
      tier0_active?: Array<components["schemas"]["V2ProviderCapabilityCard"]>;
      tier1_prewired?: Array<components["schemas"]["V2ProviderCapabilityCard"]>;
      total_providers?: number;
      [key: string]: unknown;
    };
    V2ResearchAiStatus: {
      disclosure_en?: string | null;
      disclosure_zh?: string | null;
      external_search_disabled?: boolean;
      fail_closed?: boolean;
      fred_cloud_blocked?: boolean | null;
      non_pit_blocked?: boolean;
      ollama_guard?: components["schemas"]["V2OllamaGuardStatus"] | null;
      status: string;
      [key: string]: unknown;
    };
    V2ResearchDataQuality: {
      active_tier_label: string;
      latency_class: string;
      options_coverage: string;
      orderflow_fidelity: string;
      prewired_tier1_note: string;
      prewired_tier1_slots?: Array<components["schemas"]["V2PrewiredTier1Slot"]>;
      source_id: string;
      tape_scope: string;
      volume_profile_disclosure: string;
      [key: string]: unknown;
    };
    V2ResearchIndicators: {
      indicator_source?: string;
      indicator_version: string;
      latest?: Record<string, number | null>;
      series?: Record<string, Array<number | null>>;
      smoothing_method?: string;
      warmup_null_counts?: Record<string, number>;
      [key: string]: unknown;
    };
    V2ResearchRegime: {
      as_of_utc?: string | null;
      atr_pct?: number | null;
      atr_pct_percentile?: number | null;
      bar_count?: number;
      label: string;
      trend: string;
      volatility: string;
      [key: string]: unknown;
    };
    V2ResearchStrategyMatch: {
      conditions_met?: Array<string>;
      conditions_missed?: Array<string>;
      evaluated_as_of_utc?: string | null;
      matched: boolean;
      name: string;
      oos_sample_count?: number;
      oos_win_rate_pct?: number | null;
      regime_label?: string | null;
      sample_sufficient?: boolean;
      signal: number;
      smoothing_method: string;
      strategy_id: string;
      [key: string]: unknown;
    };
    V2ResonanceCell: {
      atr14?: number | null;
      available?: boolean;
      bar_count?: number;
      bias?: string | null;
      ema20?: number | null;
      last_available_at_utc?: string | null;
      latest_close?: number | null;
      reason?: string | null;
      rsi14?: number | null;
      status: string;
      timeframe: string;
      [key: string]: unknown;
    };
    V2RestoreDryRunRequest: {
      backup_filename?: string | null;
      base64_db_bytes?: string | null;
      expected_sha256?: string | null;
    };
    V2RestoreDryRunResponse: {
      audit_summary?: Record<string, unknown>;
      can_hot_swap: boolean;
      candidate_name: string;
      checked_at_utc: string;
      detected_tables?: Array<string>;
      expected_sha256?: string | null;
      failure_code?: string | null;
      failure_message?: string | null;
      failures?: Array<components["schemas"]["V2LedgerAuditFinding"]>;
      gates?: Array<components["schemas"]["V2RestoreGateResult"]>;
      live_db_touched?: boolean;
      live_execution_locked_off?: boolean;
      ok: boolean;
      schema_version?: number | null;
      sha256?: string | null;
      size_bytes?: number;
      source_kind: string;
      warnings?: Array<components["schemas"]["V2LedgerAuditFinding"]>;
      [key: string]: unknown;
    };
    V2RestoreGateResult: {
      code?: string | null;
      details?: Record<string, unknown>;
      gate: string;
      message: string;
      status: string;
      title: string;
      [key: string]: unknown;
    };
    V2RiskRequest: {
      benchmark?: string | null;
      benchmark_returns?: Array<number> | null;
      confidence?: number;
      replay_cutoff_utc?: string | null;
      returns?: Array<number> | null;
      symbol?: string | null;
      window?: number;
    };
    V2RiskResponse: {
      benchmark: string | null;
      dates: Array<string>;
      drawdown: components["schemas"]["V2Drawdown"];
      liquidity: components["schemas"]["V2Amihud"] | null;
      rolling_beta: components["schemas"]["V2RollingBeta"] | null;
      status: "ok" | "insufficient_data";
      symbol: string | null;
      tail_risk: components["schemas"]["V2TailRisk"];
    };
    V2RollingBeta: {
      alpha_annualized: Array<number | null>;
      beta: Array<number | null>;
      correlation: Array<number | null>;
      downside_beta: Array<number | null>;
      r_squared: Array<number | null>;
      status: "ok" | "insufficient_data" | "degenerate";
      tracking_error: Array<number | null>;
      window: number;
    };
    V2ScorecardTrackHorizon: {
      avg_net_return_pct?: number | null;
      horizon_label: string;
      sample_count: number;
      sample_sufficient: boolean;
      win_rate_pct?: number | null;
      [key: string]: unknown;
    };
    V2SearchCommandHit: {
      category: string;
      command_id: string;
      route: string;
      shortcut: string;
      title: string;
      [key: string]: unknown;
    };
    V2SearchHypothesisHit: {
      book_type?: string;
      created_at_utc?: string | null;
      hypothesis_id: string;
      route: string;
      source_table: string;
      status: string;
      symbol?: string | null;
      title: string;
      [key: string]: unknown;
    };
    V2SearchResponse: {
      commands?: Array<components["schemas"]["V2SearchCommandHit"]>;
      elapsed_ms: number;
      hypotheses?: Array<components["schemas"]["V2SearchHypothesisHit"]>;
      offline_ready?: boolean;
      query: string;
      strategies?: Array<components["schemas"]["V2SearchStrategyHit"]>;
      symbols?: Array<components["schemas"]["V2SearchSymbolHit"]>;
      themes?: Array<components["schemas"]["V2SearchThemeHit"]>;
      total_hits?: number;
      [key: string]: unknown;
    };
    V2SearchStrategyHit: {
      code: string;
      description_zh: string;
      family_id: string;
      holding_horizon: string;
      name_en: string;
      name_zh: string;
      representative_model: string;
      route: string;
      [key: string]: unknown;
    };
    V2SearchSymbolHit: {
      as_of_date?: string | null;
      change_pct?: number | null;
      in_local_store?: boolean;
      market: string;
      name: string;
      name_zh: string;
      price?: number | null;
      route: string;
      sector: string;
      symbol: string;
      themes?: Array<string>;
      [key: string]: unknown;
    };
    V2SearchThemeHit: {
      description_zh: string;
      discovery_only_notice_zh: string;
      is_discovery_only?: boolean;
      name_en: string;
      name_zh: string;
      route: string;
      slug: string;
      symbols?: Array<string>;
      theme_id: string;
      [key: string]: unknown;
    };
    V2Seasonality: {
      months: Array<components["schemas"]["V2CalendarGroup"]>;
      status: "ok" | "insufficient_data";
      weekdays: Array<components["schemas"]["V2CalendarGroup"]>;
    };
    V2SecFundamentalsSummary: {
      available?: boolean;
      available_at_utc?: string | null;
      metrics?: Record<string, unknown> | null;
      pit_status: string;
      pit_verified?: boolean;
      source_id?: string | null;
      [key: string]: unknown;
    };
    V2SectorLeaderItem: {
      change_pct?: number | null;
      price?: number | null;
      symbol: string;
      [key: string]: unknown;
    };
    V2SecurityAnalytics: {
      dates: Array<string>;
      overnight_vs_intraday: components["schemas"]["V2OvernightIntraday"];
      persistence: components["schemas"]["V2Persistence"];
      seasonality: components["schemas"]["V2Seasonality"];
      status: "ok" | "insufficient_data";
      volatility_cone: components["schemas"]["V2VolatilityCone"];
    };
    V2SecurityResearchResponse: {
      ai_research: components["schemas"]["V2ResearchAiStatus"];
      available?: boolean;
      bar_count?: number;
      bars?: Array<Record<string, unknown>>;
      currency?: string | null;
      data_quality: components["schemas"]["V2ResearchDataQuality"];
      evidence_refs?: Array<components["schemas"]["V2EvidenceRef"]>;
      indicators: components["schemas"]["V2ResearchIndicators"];
      live_execution_locked_off?: boolean;
      market?: string | null;
      paper_order_lock_reason?: string | null;
      paper_order_locked?: boolean;
      regime: components["schemas"]["V2ResearchRegime"];
      replay_cutoff_utc?: string | null;
      replay_mode?: boolean;
      resonance_matrix?: Record<string, components["schemas"]["V2ResonanceCell"]>;
      sec_fundamentals: components["schemas"]["V2SecFundamentalsSummary"];
      secondary_available?: boolean | null;
      secondary_bars_4h?: Array<Record<string, unknown>>;
      secondary_indicators?: components["schemas"]["V2ResearchIndicators"] | null;
      secondary_tf?: string | null;
      split?: boolean;
      strategy_matches?: Array<components["schemas"]["V2ResearchStrategyMatch"]>;
      symbol: string;
      tf: string;
      unavailable_reason?: string | null;
      [key: string]: unknown;
    };
    V2SpecAuditIssue: {
      code: string;
      expression?: string | null;
      field: string;
      message: string;
      severity?: string;
      [key: string]: unknown;
    };
    V2SqlCatalog: {
      compliance_code: string;
      execution_mode?: "reference_only";
      fred_blocked: true;
      live_execution_impact?: false;
      reference_only?: true;
      restricted_table_count: number;
      row_cap: number;
      tables: Record<string, Array<string>>;
    };
    V2SqlRequest: {
      limit?: number;
      sql: string;
    };
    V2SqlResult: {
      columns: Array<string>;
      execution_mode?: "reference_only";
      live_execution_impact?: false;
      reference_only?: true;
      row_cap: number;
      row_count: number;
      rows: Array<Record<string, string | number | null>>;
    };
    V2SqliteStorageSummary: {
      db_bytes?: number;
      dialect: string;
      integrity_status?: string;
      journal_mode?: string;
      manifest_count?: number;
      shm_bytes?: number;
      table_count?: number;
      total_bytes?: number;
      wal_bytes?: number;
      wal_enabled?: boolean;
      [key: string]: unknown;
    };
    V2StrategyHealthSummary: {
      active_local_jobs?: number;
      eliminated_count?: number;
      queued_offline_jobs?: number;
      revoked_count?: number;
      running_jobs?: number;
      total_families?: number;
      validated_count?: number;
      [key: string]: unknown;
    };
    V2TailRisk: {
      confidence: number;
      cornish_fisher_var: number | null;
      count: number;
      cvar: number | null;
      excess_kurtosis: number | null;
      jarque_bera: number | null;
      jarque_bera_p_value: number | null;
      skewness: number | null;
      status: "ok" | "insufficient_data" | "constant_series" | "degenerate";
      var: number | null;
    };
    V2TodayBriefResponse: {
      as_of_utc: string;
      deltas?: Array<components["schemas"]["V2TodayDeltaItem"]>;
      ledger_summary: components["schemas"]["V2LedgerSummary"];
      macro_pulse?: Array<components["schemas"]["V2MacroPulseItem"]>;
      market_regime: components["schemas"]["V2MarketRegime"];
      offline_ready?: boolean;
      strategy_health: components["schemas"]["V2StrategyHealthSummary"];
      [key: string]: unknown;
    };
    V2TodayDeltaItem: {
      as_of_date?: string | null;
      category: string;
      id: string;
      priority: string;
      read?: boolean;
      summary: string;
      symbol?: string | null;
      target_workspace: string;
      title: string;
      [key: string]: unknown;
    };
    V2TradeJournalEntry: {
      attribution_tag: string;
      book_type: string;
      currency?: string;
      entry_bar_timestamp_utc?: string | null;
      entry_id: number;
      fee?: number;
      filled_avg_price?: number | null;
      frozen_judgment_hash: string;
      order_id: number;
      post_trade_note?: components["schemas"]["V2TradeJournalNote"] | null;
      quantity: number;
      reference_price: number;
      replay_jump_url: string;
      side: string;
      status: string;
      symbol: string;
      [key: string]: unknown;
    };
    V2TradeJournalNote: {
      deviation_note?: string | null;
      id: number;
      next_rule_to_test?: string | null;
      order_id: number;
      reason_note?: string | null;
      tags?: Array<string>;
      updated_at_utc?: string | null;
      [key: string]: unknown;
    };
    V2TradeJournalNoteUpdateResponse: {
      entry_id: number;
      frozen_judgment_hash: string;
      frozen_judgment_preserved: boolean;
      live_execution_locked_off?: boolean;
      post_trade_note?: components["schemas"]["V2TradeJournalNote"] | null;
      status: string;
      [key: string]: unknown;
    };
    V2TwelveStageItem: {
      key: string;
      metrics?: Record<string, unknown>;
      name_zh: string;
      stage_num: number;
      status: "PASS" | "FAIL" | "WARN" | "PENDING";
      summary_zh: string;
      [key: string]: unknown;
    };
    V2TwelveStageLatestResponse: {
      found: boolean;
      report?: components["schemas"]["V2TwelveStageVerifyResponse"] | null;
      schema_version?: string;
      strategy_id: string;
      [key: string]: unknown;
    };
    V2TwelveStageSymbolSummary: {
      bars_count: number;
      dev_return_pct?: number | null;
      oos_2x_return_pct?: number | null;
      oos_return_pct?: number | null;
      oos_trades?: number;
      symbol: string;
      [key: string]: unknown;
    };
    V2TwelveStageVerifyRequest: {
      adjustment?: string;
      include_user_imported?: boolean;
      initial_capital?: number;
      interval?: string;
      mode?: "universe" | "single_symbol";
      persist?: boolean;
      strategy_id?: string;
      symbol?: string;
      symbols?: Array<string> | null;
    };
    V2TwelveStageVerifyResponse: {
      as_of_utc: string;
      core_10_passed: boolean;
      cumulative_trials_used?: number;
      dataset_sha256: string;
      db_strategy_id: string;
      dsr_pct?: number | null;
      execution_model_version: string;
      failure_reasons?: Array<string>;
      frozen_thresholds?: Record<string, unknown>;
      indicator_manifest_hash: string;
      is_sharpe?: number | null;
      market?: string;
      mc_p95_max_dd_pct?: number | null;
      mode: "universe" | "single_symbol";
      net_return_pct?: number | null;
      oos_return_pct?: number | null;
      oos_sharpe?: number | null;
      oos_trades_n?: number;
      overall_status: string;
      passed_stages_count: number;
      pbo?: number | null;
      persisted: boolean;
      recommendation: string;
      recommendation_zh: string;
      report_id?: number | null;
      schema_version?: string;
      stages?: Array<components["schemas"]["V2TwelveStageItem"]>;
      strategy_id: string;
      strategy_title: string;
      stress_1x_return_pct?: number | null;
      stress_2x_return_pct?: number | null;
      stress_3x_return_pct?: number | null;
      symbol_breakdown?: Array<components["schemas"]["V2TwelveStageSymbolSummary"]>;
      symbol_or_universe: string;
      symbols_evaluated?: Array<string>;
      timeframe?: string;
      total_stages?: number;
      total_trades_n?: number;
      wf_folds_passed?: number;
      wf_folds_total?: number;
      [key: string]: unknown;
    };
    V2ValidateSpecResponse: {
      compiled_ir?: components["schemas"]["V2CompiledStrategyIR"] | null;
      effective_lifecycle_stage: string;
      formal_eligible: boolean;
      nl_ai_locked_to_draft?: boolean;
      snapshot_hash?: string | null;
      valid: boolean;
      violations?: Array<components["schemas"]["V2SpecAuditIssue"]>;
      warnings?: Array<components["schemas"]["V2SpecAuditIssue"]>;
      [key: string]: unknown;
    };
    V2VarianceRatio: {
      horizon: number;
      ratio: number | null;
      z_stat: number | null;
    };
    V2VifFilter: {
      dropped: Array<string>;
      observations: number;
      status: "ok" | "insufficient_data";
      vif: Record<string, number>;
    };
    V2VolatilityCone: {
      status: "ok" | "insufficient_data";
      trading_days: number;
      windows: Array<components["schemas"]["V2VolatilityWindow"]>;
    };
    V2VolatilityWindow: {
      count: number;
      current: number | null;
      current_percentile: number | null;
      max: number | null;
      min: number | null;
      p25: number | null;
      p50: number | null;
      p75: number | null;
      status: "ok" | "insufficient_data";
      window: number;
    };
    V2VpsAdmissionResponse: {
      admitted?: boolean;
      available_ram_mb?: number | null;
      dispatch_paused?: boolean;
      estimated_peak_rss_mb: number;
      job_type: string;
      live_execution_locked_off?: boolean;
      lookback_years: number;
      quota_limits: components["schemas"]["V2VpsQuotaLimits"];
      symbol_count: number;
      target?: string;
      trial_count: number;
      vps_state?: components["schemas"]["VpsHeartbeatState"];
      [key: string]: unknown;
    };
    V2VpsQuotaLimits: {
      api_memory_max_mb?: number;
      disallowed_job_types?: Array<string>;
      max_estimated_peak_rss_mb?: number;
      max_symbols?: number;
      max_trials?: number;
      min_available_ram_mb?: number;
      total_ram_mb?: number;
      worker_memory_max_mb?: number;
      [key: string]: unknown;
    };
    V2VpsStatusResponse: {
      active_job_id?: string | null;
      available_ram_mb?: number | null;
      bidirectional_sqlite_sync_allowed?: boolean;
      can_dispatch?: boolean;
      checked_at_utc: string;
      configured?: boolean;
      dispatch_paused?: boolean;
      endpoint_configured?: boolean;
      heartbeat_age_seconds?: number | null;
      label_zh?: string;
      last_heartbeat_utc?: string | null;
      live_execution_locked_off?: boolean;
      message?: string;
      queue_depth?: number;
      quota_limits: components["schemas"]["V2VpsQuotaLimits"];
      ram_total_mb?: number;
      rss_mb?: number | null;
      state?: components["schemas"]["VpsHeartbeatState"];
      ui_noise_suppressed?: boolean;
      [key: string]: unknown;
    };
    V2VpsWorkloadAdmitRequest: {
      available_ram_mb?: number | null;
      job_type: string;
      lookback_years?: number;
      symbol_count: number;
      trial_count?: number;
    };
    V2WalkForwardSplitMetrics: {
      bars_count: number;
      closed_trade_count: number;
      date_range: string;
      max_drawdown_pct: number;
      net_return_pct: number;
      sharpe_ratio?: number | null;
      split: "IS" | "OOS";
      win_rate_pct?: number | null;
      [key: string]: unknown;
    };
    ValidationError: {
      ctx?: Record<string, unknown>;
      input?: unknown;
      loc: Array<string | number>;
      msg: string;
      type: string;
    };
    ValidationReportResponse: {
      core_10_passed: boolean;
      failure_reasons?: Array<string> | null;
      id?: number | null;
      market: string;
      overall_status: string;
      passed_stages_count: number;
      recommendation?: string | null;
      recommendation_zh?: string | null;
      stages?: Array<Record<string, unknown>>;
      strategy_id: string;
      strategy_version_id?: number | null;
      symbol: string;
      [key: string]: unknown;
    };
    ValidationReportsListResponse: {
      count: number;
      items?: Array<components["schemas"]["ValidationReportResponse"]>;
      [key: string]: unknown;
    };
    VixTermStructureResponse: {
      as_of_date?: string | null;
      available?: boolean;
      dates?: Record<string, string | null>;
      errors?: Array<string>;
      source?: string;
      structure?: string;
      structure_zh?: string;
      updated_at?: string | null;
      vix?: number | null;
      vix1y?: number | null;
      vix3m?: number | null;
      vix3m_minus_vix?: number | null;
      vix6m?: number | null;
      vix9d?: number | null;
      vix9d_to_vix_ratio?: number | null;
      [key: string]: unknown;
    };
    VpsHeartbeatState: "UNCONFIGURED" | "HEALTHY" | "STALE" | "DEGRADED_MEMORY_PRESSURE" | "SYNC_CONFLICT" | "AUTH_FAILED" | "OFFLINE";
    WalkForwardResponse: {
      completed_at: string;
      folds?: Array<Record<string, unknown>>;
      period: string;
      strategy_id: string;
      success: boolean;
      summary?: Record<string, unknown>;
      symbol: string;
      verdict: string;
      verdict_label?: string | null;
      [key: string]: unknown;
    };
    WatchlistCatalogImportResponse: {
      added_groups: number;
      added_symbols: number;
      groups: components["schemas"]["WatchlistGroupsResponse"];
      status: string;
      watchlist: components["schemas"]["WatchlistResponse"];
      [key: string]: unknown;
    };
    WatchlistGroupMutationResponse: {
      count: number;
      group?: Record<string, unknown> | null;
      groups?: Array<Record<string, unknown>>;
      persisted?: boolean | null;
      status: string;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    WatchlistGroupsResponse: {
      count: number;
      groups?: Array<Record<string, unknown>>;
      persisted: boolean;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    WatchlistImportPreviewResponse: {
      batch_count: number;
      batch_size: number;
      batches?: Array<Record<string, unknown>>;
      counts?: Record<string, number>;
      declared_source_sha256?: string | null;
      dry_run: boolean;
      generated_at: string;
      groups?: Record<string, unknown>;
      hash_mode?: string | null;
      issues?: Array<Record<string, unknown>>;
      items?: Array<Record<string, unknown>>;
      limits?: Record<string, unknown>;
      persisted: boolean;
      source_content_sha256?: string | null;
      source_filename?: string | null;
      source_metadata?: Record<string, unknown>;
      source_sha256: string;
      status: string;
      warnings?: Array<string>;
      watchlist?: Record<string, unknown>;
      will_add: number;
      [key: string]: unknown;
    };
    WatchlistImportRunDetailResponse: {
      persisted: boolean;
      record: Record<string, unknown>;
      run_id: string;
      [key: string]: unknown;
    };
    WatchlistImportRunResponse: {
      actor?: string | null;
      applied: boolean;
      batch_count: number;
      batch_size: number;
      batches?: Array<Record<string, unknown>>;
      counts?: Record<string, number>;
      data_changed?: boolean | null;
      declared_source_sha256?: string | null;
      duration_ms: number;
      finished_at: string;
      groups?: Record<string, unknown>;
      hash_mode?: string | null;
      issues?: Array<Record<string, unknown>>;
      persisted: boolean;
      record_key?: string | null;
      run_id: string;
      runs_index_key?: string | null;
      source_content_sha256?: string | null;
      source_filename?: string | null;
      source_metadata?: Record<string, unknown>;
      source_sha256: string;
      started_at: string;
      status: string;
      warnings?: Array<string>;
      watchlist?: Record<string, unknown>;
      will_add: number;
      [key: string]: unknown;
    };
    WatchlistImportRunsResponse: {
      count: number;
      limit: number;
      max_recorded: number;
      runs?: Array<Record<string, unknown>>;
      total_recorded: number;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    WatchlistItemMutationResponse: {
      item: Record<string, unknown>;
      status: string;
      watchlist: components["schemas"]["WatchlistResponse"];
      [key: string]: unknown;
    };
    WatchlistRemoveItemResponse: {
      status: string;
      watchlist: components["schemas"]["WatchlistResponse"];
      [key: string]: unknown;
    };
    WatchlistResponse: {
      count: number;
      has_more?: boolean | null;
      items?: Array<Record<string, unknown>>;
      limit?: number | null;
      loaded_count?: number | null;
      offset?: number | null;
      persisted: boolean;
      total_count?: number | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    WatchlistTrendSummaryResponse: {
      count: number;
      items?: Array<Record<string, unknown>>;
      new_alerts?: Array<Record<string, unknown>>;
      new_alerts_count?: number;
      scanned_at: string;
      unread_alerts_count?: number;
      [key: string]: unknown;
    };
    WebhookEventsListResponse: {
      bridge: Record<string, unknown>;
      items?: Array<Record<string, unknown>>;
      summary: Record<string, unknown>;
      [key: string]: unknown;
    };
    WebhookIngestResponse: {
      auto_executed?: boolean;
      blocking_reasons?: Array<string>;
      duplicate?: boolean;
      event: Record<string, unknown>;
      human_confirm_required?: boolean;
      research_only?: boolean;
      [key: string]: unknown;
    };
    WebhookPushTestResponse: {
      message?: string | null;
      ok: boolean;
      provider?: string | null;
      [key: string]: unknown;
    };
    WebhookSecretStatusResponse: {
      configured?: boolean | null;
      secret_masked?: string | null;
      status?: string | null;
      updated_at?: string | null;
      [key: string]: unknown;
    };
    WebhookSettingsPublicResponse: {
      configured: boolean;
      enabled: boolean;
      provider: string;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      supported_providers?: Array<string>;
      telegram_chat_id?: string | null;
      updated_at?: string | null;
      url_masked: string;
      [key: string]: unknown;
    };
    WebhookSettingsUpdateResponse: {
      message: string;
      scope?: "LOCAL_AUTHORITATIVE" | "CLOUD_AUTHORITATIVE" | "SYNCABLE" | (string & {}) | null;
      status: string;
      webhook: components["schemas"]["WebhookSettingsPublicResponse"];
      [key: string]: unknown;
    };
    WeeklyDigestPushResponse: {
      digest_status: string;
      dispatch: Record<string, unknown>;
      period_key: string;
      week_end: string;
      week_start: string;
      [key: string]: unknown;
    };
    WeeklyDigestResponse: {
      base_currency?: string | null;
      generated_at?: string | null;
      markdown?: string | null;
      period_key?: string | null;
      sections?: Record<string, unknown> | null;
      status: string;
      week_end?: string | null;
      week_start?: string | null;
      [key: string]: unknown;
    };
    WorkbenchBootstrapResponse: {
      as_of?: string | null;
      autopilot_status?: Record<string, unknown> | null;
      daily_brief_latest?: Record<string, unknown> | null;
      edge_snapshot?: boolean | null;
      formal_signals?: Record<string, unknown> | null;
      generated_at?: string | null;
      market_overview?: Record<string, unknown> | null;
      source_mode?: string | null;
      workbench_pulse?: Record<string, unknown> | null;
      [key: string]: unknown;
    };
    WorkbenchPulseResponse: {
      as_of?: string | null;
      earnings_radar?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      macro?: Record<string, unknown> | null;
      markets?: unknown;
      movers?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      sessions?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      watchlist?: Array<Record<string, unknown>> | Record<string, unknown> | null;
      [key: string]: unknown;
    };
  };
}

export type ActiveSignalsResponse = components["schemas"]["ActiveSignalsResponse"];
export type AggregatedPortfolioResponse = components["schemas"]["AggregatedPortfolioResponse"];
export type AnomalyRadarResponse = components["schemas"]["AnomalyRadarResponse"];
export type ApiErrorDetail = components["schemas"]["ApiErrorDetail"];
export type ApiErrorEnvelope = components["schemas"]["ApiErrorEnvelope"];
export type AppConfigEnvelopeResponse = components["schemas"]["AppConfigEnvelopeResponse"];
export type AppConfigUpdateResponse = components["schemas"]["AppConfigUpdateResponse"];
export type ArchiveDeleteResponse = components["schemas"]["ArchiveDeleteResponse"];
export type BacktestRunResponse = components["schemas"]["BacktestRunResponse"];
export type BacktestRuntimeHealthResponse = components["schemas"]["BacktestRuntimeHealthResponse"];
export type BarIdentity = components["schemas"]["BarIdentity"];
export type BarItem = components["schemas"]["BarItem"];
export type BatchRunSummaryResponse = components["schemas"]["BatchRunSummaryResponse"];
export type BatchValidateResponse = components["schemas"]["BatchValidateResponse"];
export type BlsMacroSnapshotResponse = components["schemas"]["BlsMacroSnapshotResponse"];
export type BrokerAccountDeleteResponse = components["schemas"]["BrokerAccountDeleteResponse"];
export type BrokerAccountMutationResponse = components["schemas"]["BrokerAccountMutationResponse"];
export type BrokerAccountSyncResponse = components["schemas"]["BrokerAccountSyncResponse"];
export type BrokerAccountTestResponse = components["schemas"]["BrokerAccountTestResponse"];
export type BrokerAccountsListResponse = components["schemas"]["BrokerAccountsListResponse"];
export type CashParkingResponse = components["schemas"]["CashParkingResponse"];
export type CnConvertibleBondsResponse = components["schemas"]["CnConvertibleBondsResponse"];
export type CnDragonTigerResponse = components["schemas"]["CnDragonTigerResponse"];
export type CnFuturesSnapshotResponse = components["schemas"]["CnFuturesSnapshotResponse"];
export type CnInvestorQaResponse = components["schemas"]["CnInvestorQaResponse"];
export type CnLimitBoardResponse = components["schemas"]["CnLimitBoardResponse"];
export type CompactRegimeCell = components["schemas"]["CompactRegimeCell"];
export type CompanyEventsResponse = components["schemas"]["CompanyEventsResponse"];
export type CompareStrategiesRequest = components["schemas"]["CompareStrategiesRequest"];
export type CompareStrategiesResponse = components["schemas"]["CompareStrategiesResponse"];
export type ComparisonRegistryResponse = components["schemas"]["ComparisonRegistryResponse"];
export type ConsumerCapabilities = components["schemas"]["ConsumerCapabilities"];
export type CostPillar = components["schemas"]["CostPillar"];
export type CoverageLevelSummary = components["schemas"]["CoverageLevelSummary"];
export type CoverageMarketSection = components["schemas"]["CoverageMarketSection"];
export type DailyBriefResponse = components["schemas"]["DailyBriefResponse"];
export type DailyReportDeliveriesResponse = components["schemas"]["DailyReportDeliveriesResponse"];
export type DailyReportDetailResponse = components["schemas"]["DailyReportDetailResponse"];
export type DailyReportGenerateResponse = components["schemas"]["DailyReportGenerateResponse"];
export type DailyReportSendResponse = components["schemas"]["DailyReportSendResponse"];
export type DailyReportsListResponse = components["schemas"]["DailyReportsListResponse"];
export type DataBackfillRequest = components["schemas"]["DataBackfillRequest"];
export type DataQualityAuditResponse = components["schemas"]["DataQualityAuditResponse"];
export type DataSourceCatalogResponse = components["schemas"]["DataSourceCatalogResponse"];
export type DataSourceHealthItem = components["schemas"]["DataSourceHealthItem"];
export type DatasetImportResponse = components["schemas"]["DatasetImportResponse"];
export type DiagnosticsExportResponse = components["schemas"]["DiagnosticsExportResponse"];
export type EiaEnergySnapshotResponse = components["schemas"]["EiaEnergySnapshotResponse"];
export type EngineArenaAuditLogResponse = components["schemas"]["EngineArenaAuditLogResponse"];
export type EngineArenaGovernanceResponse = components["schemas"]["EngineArenaGovernanceResponse"];
export type EngineAutopilotCronTickResponse = components["schemas"]["EngineAutopilotCronTickResponse"];
export type EngineAutopilotDigestEmailResponse = components["schemas"]["EngineAutopilotDigestEmailResponse"];
export type EngineAutopilotRunResponse = components["schemas"]["EngineAutopilotRunResponse"];
export type EngineAutopilotStatusResponse = components["schemas"]["EngineAutopilotStatusResponse"];
export type EngineAutopilotTestEmailResponse = components["schemas"]["EngineAutopilotTestEmailResponse"];
export type EngineCompileResponse = components["schemas"]["EngineCompileResponse"];
export type EngineCopilotDeployShadowResponse = components["schemas"]["EngineCopilotDeployShadowResponse"];
export type EngineCopilotPresetsResponse = components["schemas"]["EngineCopilotPresetsResponse"];
export type EngineCopilotSynthesizeResponse = components["schemas"]["EngineCopilotSynthesizeResponse"];
export type EngineDeleteResponse = components["schemas"]["EngineDeleteResponse"];
export type EngineDeploymentItemResponse = components["schemas"]["EngineDeploymentItemResponse"];
export type EngineDeploymentListResponse = components["schemas"]["EngineDeploymentListResponse"];
export type EngineDeploymentStepResponse = components["schemas"]["EngineDeploymentStepResponse"];
export type EngineDeviationOwnershipAuditResponse = components["schemas"]["EngineDeviationOwnershipAuditResponse"];
export type EngineDslEvaluateResponse = components["schemas"]["EngineDslEvaluateResponse"];
export type EngineDslSpecResponse = components["schemas"]["EngineDslSpecResponse"];
export type EngineEvolutionRunResponse = components["schemas"]["EngineEvolutionRunResponse"];
export type EngineFactorCatalogResponse = components["schemas"]["EngineFactorCatalogResponse"];
export type EngineFactorEvaluateResponse = components["schemas"]["EngineFactorEvaluateResponse"];
export type EngineFactorStudyListResponse = components["schemas"]["EngineFactorStudyListResponse"];
export type EngineFormalSignalItemResponse = components["schemas"]["EngineFormalSignalItemResponse"];
export type EngineFormalSignalsListResponse = components["schemas"]["EngineFormalSignalsListResponse"];
export type EngineIndicatorPreviewResponse = components["schemas"]["EngineIndicatorPreviewResponse"];
export type EngineLibraryItemResponse = components["schemas"]["EngineLibraryItemResponse"];
export type EngineLibraryResponse = components["schemas"]["EngineLibraryResponse"];
export type EngineOrthogonalTemplatesResponse = components["schemas"]["EngineOrthogonalTemplatesResponse"];
export type EnginePatternCatalogResponse = components["schemas"]["EnginePatternCatalogResponse"];
export type EnginePatternScanResponse = components["schemas"]["EnginePatternScanResponse"];
export type EnginePortfolioBacktestResponse = components["schemas"]["EnginePortfolioBacktestResponse"];
export type EnginePortfolioTargetPreviewResponse = components["schemas"]["EnginePortfolioTargetPreviewResponse"];
export type EngineQuantAnalysisRadarResponse = components["schemas"]["EngineQuantAnalysisRadarResponse"];
export type EngineQuantLaunchShadowResponse = components["schemas"]["EngineQuantLaunchShadowResponse"];
export type EngineQuantSymbolAnalysisResponse = components["schemas"]["EngineQuantSymbolAnalysisResponse"];
export type EngineReplayParityResponse = components["schemas"]["EngineReplayParityResponse"];
export type EngineResearchTrialsListResponse = components["schemas"]["EngineResearchTrialsListResponse"];
export type EngineResendVaultStatusResponse = components["schemas"]["EngineResendVaultStatusResponse"];
export type EngineShadowArenaPruneResponse = components["schemas"]["EngineShadowArenaPruneResponse"];
export type EngineShadowArenaResponse = components["schemas"]["EngineShadowArenaResponse"];
export type EngineShadowDailyBriefResponse = components["schemas"]["EngineShadowDailyBriefResponse"];
export type EngineShadowMonitorFeedResponse = components["schemas"]["EngineShadowMonitorFeedResponse"];
export type EngineSignalBacktestResponse = components["schemas"]["EngineSignalBacktestResponse"];
export type EngineSignalCatalogResponse = components["schemas"]["EngineSignalCatalogResponse"];
export type EngineSignalConfigResponse = components["schemas"]["EngineSignalConfigResponse"];
export type EngineSignalMarkersResponse = components["schemas"]["EngineSignalMarkersResponse"];
export type EngineSignalOptimizeResponse = components["schemas"]["EngineSignalOptimizeResponse"];
export type EngineSignalScanResponse = components["schemas"]["EngineSignalScanResponse"];
export type EngineSourceItem = components["schemas"]["EngineSourceItem"];
export type EngineSourceListResponse = components["schemas"]["EngineSourceListResponse"];
export type EngineStrategyVersionItem = components["schemas"]["EngineStrategyVersionItem"];
export type EngineStrategyVersionListResponse = components["schemas"]["EngineStrategyVersionListResponse"];
export type EngineSubscriptionItemResponse = components["schemas"]["EngineSubscriptionItemResponse"];
export type EngineSubscriptionTestResponse = components["schemas"]["EngineSubscriptionTestResponse"];
export type EngineSubscriptionTriggersResponse = components["schemas"]["EngineSubscriptionTriggersResponse"];
export type EngineSubscriptionsListResponse = components["schemas"]["EngineSubscriptionsListResponse"];
export type EngineUniversesResponse = components["schemas"]["EngineUniversesResponse"];
export type EngineValidateMatrixResponse = components["schemas"]["EngineValidateMatrixResponse"];
export type EngineVirtualAccountResponse = components["schemas"]["EngineVirtualAccountResponse"];
export type EventAnalysisResponse = components["schemas"]["EventAnalysisResponse"];
export type ExecutionOrdersListResponse = components["schemas"]["ExecutionOrdersListResponse"];
export type ExperimentTrialsListResponse = components["schemas"]["ExperimentTrialsListResponse"];
export type FactorCatalogListResponse = components["schemas"]["FactorCatalogListResponse"];
export type FactorEvaluationResponse = components["schemas"]["FactorEvaluationResponse"];
export type FamilyArenaRunResponse = components["schemas"]["FamilyArenaRunResponse"];
export type ForwardPaperPillar = components["schemas"]["ForwardPaperPillar"];
export type FundamentalsProvenance = components["schemas"]["FundamentalsProvenance"];
export type FundamentalsResponse = components["schemas"]["FundamentalsResponse"];
export type FxRatesResponse = components["schemas"]["FxRatesResponse"];
export type GlobalCentralBankRatesResponse = components["schemas"]["GlobalCentralBankRatesResponse"];
export type HTTPValidationError = components["schemas"]["HTTPValidationError"];
export type IdeaCard = components["schemas"]["IdeaCard"];
export type IndicatorBinding = components["schemas"]["IndicatorBinding"];
export type IndustryKpiResponse = components["schemas"]["IndustryKpiResponse"];
export type IntelligenceCandidateFactorsResponse = components["schemas"]["IntelligenceCandidateFactorsResponse"];
export type InternalCronTickOut = components["schemas"]["InternalCronTickOut"];
export type InternalCronTickRequest = components["schemas"]["InternalCronTickRequest"];
export type JobCancelResponse = components["schemas"]["JobCancelResponse"];
export type JobCreateRequest = components["schemas"]["JobCreateRequest"];
export type JobListResponse = components["schemas"]["JobListResponse"];
export type JobRecordResponse = components["schemas"]["JobRecordResponse"];
export type JobSubmittedResponse = components["schemas"]["JobSubmittedResponse"];
export type KillSwitchResponse = components["schemas"]["KillSwitchResponse"];
export type LlmConnectionTestResponse = components["schemas"]["LlmConnectionTestResponse"];
export type LlmSettingsPublicResponse = components["schemas"]["LlmSettingsPublicResponse"];
export type LlmSettingsUpdateResponse = components["schemas"]["LlmSettingsUpdateResponse"];
export type MacroCalendarResponse = components["schemas"]["MacroCalendarResponse"];
export type MacroRatesResponse = components["schemas"]["MacroRatesResponse"];
export type ManualLedgerImportResponse = components["schemas"]["ManualLedgerImportResponse"];
export type ManualLedgerReconcileResponse = components["schemas"]["ManualLedgerReconcileResponse"];
export type MarketNewsResponse = components["schemas"]["MarketNewsResponse"];
export type MarketOverviewResponse = components["schemas"]["MarketOverviewResponse"];
export type MarketRegimeResponse = components["schemas"]["MarketRegimeResponse"];
export type MarketSnapshotResponse = components["schemas"]["MarketSnapshotResponse"];
export type MarketSyncItem = components["schemas"]["MarketSyncItem"];
export type MarketSyncResponse = components["schemas"]["MarketSyncResponse"];
export type MarketTemperatureResponse = components["schemas"]["MarketTemperatureResponse"];
export type MetricComparisonRow = components["schemas"]["MetricComparisonRow"];
export type ModelCard = components["schemas"]["ModelCard"];
export type ModelCardCalibration = components["schemas"]["ModelCardCalibration"];
export type ModelCardConfidenceInterval95 = components["schemas"]["ModelCardConfidenceInterval95"];
export type ModelCardMissingness = components["schemas"]["ModelCardMissingness"];
export type ModelCardNullBaseline = components["schemas"]["ModelCardNullBaseline"];
export type ModelCardSampleCounts = components["schemas"]["ModelCardSampleCounts"];
export type ModelCardWindow = components["schemas"]["ModelCardWindow"];
export type MonitorEventsListResponse = components["schemas"]["MonitorEventsListResponse"];
export type MonitorReliabilityStatusResponse = components["schemas"]["MonitorReliabilityStatusResponse"];
export type MonitorScanResponse = components["schemas"]["MonitorScanResponse"];
export type MonteCarloResponse = components["schemas"]["MonteCarloResponse"];
export type MortalityLogResponse = components["schemas"]["MortalityLogResponse"];
export type OosPillar = components["schemas"]["OosPillar"];
export type OptionsWallResponse = components["schemas"]["OptionsWallResponse"];
export type OrderCancelResponse = components["schemas"]["OrderCancelResponse"];
export type OrderExecutionOutcomeResponse = components["schemas"]["OrderExecutionOutcomeResponse"];
export type OrderflowAblationResponse = components["schemas"]["OrderflowAblationResponse"];
export type OrderflowAnalysisResponse = components["schemas"]["OrderflowAnalysisResponse"];
export type OrdersReconcileResponse = components["schemas"]["OrdersReconcileResponse"];
export type ParamHeatmapResponse = components["schemas"]["ParamHeatmapResponse"];
export type PineScriptExportResponse = components["schemas"]["PineScriptExportResponse"];
export type Po3LevelsResponse = components["schemas"]["Po3LevelsResponse"];
export type PortfolioDiagnosticsResponse = components["schemas"]["PortfolioDiagnosticsResponse"];
export type PredictionsRadarResponse = components["schemas"]["PredictionsRadarResponse"];
export type PredictionsTrainResponse = components["schemas"]["PredictionsTrainResponse"];
export type PriceAlertDeleteResponse = components["schemas"]["PriceAlertDeleteResponse"];
export type PriceAlertItem = components["schemas"]["PriceAlertItem"];
export type PriceAlertMutationResponse = components["schemas"]["PriceAlertMutationResponse"];
export type PriceAlertsCheckResponse = components["schemas"]["PriceAlertsCheckResponse"];
export type PriceAlertsListResponse = components["schemas"]["PriceAlertsListResponse"];
export type PromoteShadowResponse = components["schemas"]["PromoteShadowResponse"];
export type ProtectionsStatusResponse = components["schemas"]["ProtectionsStatusResponse"];
export type ProviderCatalogResponse = components["schemas"]["ProviderCatalogResponse"];
export type ProviderUsageOut = components["schemas"]["ProviderUsageOut"];
export type QuotaMeterOut = components["schemas"]["QuotaMeterOut"];
export type QuotaSummaryOut = components["schemas"]["QuotaSummaryOut"];
export type QuoteResponse = components["schemas"]["QuoteResponse"];
export type RdDiscoveryRunResponse = components["schemas"]["RdDiscoveryRunResponse"];
export type RdOverviewResponse = components["schemas"]["RdOverviewResponse"];
export type RdSandboxSpecResponse = components["schemas"]["RdSandboxSpecResponse"];
export type ReachabilityProbeResponse = components["schemas"]["ReachabilityProbeResponse"];
export type ReachabilityStageOkSchema = components["schemas"]["ReachabilityStageOkSchema"];
export type ReachabilityStageTimedSchema = components["schemas"]["ReachabilityStageTimedSchema"];
export type ReachabilityStagesMsSchema = components["schemas"]["ReachabilityStagesMsSchema"];
export type ReachabilityStagesSchema = components["schemas"]["ReachabilityStagesSchema"];
export type RegimeAdaptabilityPillar = components["schemas"]["RegimeAdaptabilityPillar"];
export type RegimeCell = components["schemas"]["RegimeCell"];
export type RegimeComparisonRow = components["schemas"]["RegimeComparisonRow"];
export type ReportSettingsPublicResponse = components["schemas"]["ReportSettingsPublicResponse"];
export type ReportSettingsUpdateResponse = components["schemas"]["ReportSettingsUpdateResponse"];
export type ResearchBriefResponse = components["schemas"]["ResearchBriefResponse"];
export type ResendWebhookOut = components["schemas"]["ResendWebhookOut"];
export type RiskConfig = components["schemas"]["RiskConfig"];
export type RiskPolicyMutationResponse = components["schemas"]["RiskPolicyMutationResponse"];
export type RiskPolicyResponse = components["schemas"]["RiskPolicyResponse"];
export type RootStatusResponse = components["schemas"]["RootStatusResponse"];
export type SamplePillar = components["schemas"]["SamplePillar"];
export type ScoreHistoryItem = components["schemas"]["ScoreHistoryItem"];
export type ScoreResultResponse = components["schemas"]["ScoreResultResponse"];
export type ScorecardEvaluateRequest = components["schemas"]["ScorecardEvaluateRequest"];
export type ScorecardEvaluateResponse = components["schemas"]["ScorecardEvaluateResponse"];
export type ScorecardFreezeRequest = components["schemas"]["ScorecardFreezeRequest"];
export type ScorecardFreezeResponse = components["schemas"]["ScorecardFreezeResponse"];
export type ScorecardJudgmentItem = components["schemas"]["ScorecardJudgmentItem"];
export type ScorecardListResponse = components["schemas"]["ScorecardListResponse"];
export type ScorecardSummary = components["schemas"]["ScorecardSummary"];
export type ScreenerItemSchema = components["schemas"]["ScreenerItemSchema"];
export type ScreenerNearMissSchema = components["schemas"]["ScreenerNearMissSchema"];
export type ScreenerScanResponse = components["schemas"]["ScreenerScanResponse"];
export type ScreenerUniverseResponse = components["schemas"]["ScreenerUniverseResponse"];
export type SecHoldings13FResponse = components["schemas"]["SecHoldings13FResponse"];
export type SecInsiderTradesResponse = components["schemas"]["SecInsiderTradesResponse"];
export type SectorHeatmapItem = components["schemas"]["SectorHeatmapItem"];
export type SectorHeatmapResponse = components["schemas"]["SectorHeatmapResponse"];
export type SecurityCoverageResponse = components["schemas"]["SecurityCoverageResponse"];
export type SecuritySearchItem = components["schemas"]["SecuritySearchItem"];
export type SecuritySearchResponse = components["schemas"]["SecuritySearchResponse"];
export type ServiceConnectionItemOut = components["schemas"]["ServiceConnectionItemOut"];
export type ServiceConnectionSaveRequest = components["schemas"]["ServiceConnectionSaveRequest"];
export type ServiceConnectionTestOut = components["schemas"]["ServiceConnectionTestOut"];
export type ServiceConnectionTestRequest = components["schemas"]["ServiceConnectionTestRequest"];
export type ServiceConnectionsListOut = components["schemas"]["ServiceConnectionsListOut"];
export type SettingItemSchema = components["schemas"]["SettingItemSchema"];
export type SettingMutationResponse = components["schemas"]["SettingMutationResponse"];
export type SettingsListResponse = components["schemas"]["SettingsListResponse"];
export type ShadowSessionDetailResponse = components["schemas"]["ShadowSessionDetailResponse"];
export type ShadowSessionMutationResponse = components["schemas"]["ShadowSessionMutationResponse"];
export type ShadowSessionStepResponse = components["schemas"]["ShadowSessionStepResponse"];
export type ShadowSessionsListResponse = components["schemas"]["ShadowSessionsListResponse"];
export type ShortOtcResponse = components["schemas"]["ShortOtcResponse"];
export type ShortVolumeResponse = components["schemas"]["ShortVolumeResponse"];
export type SignalCalibrationResponse = components["schemas"]["SignalCalibrationResponse"];
export type SignalItemSchema = components["schemas"]["SignalItemSchema"];
export type SignalLedgerBackfillResponse = components["schemas"]["SignalLedgerBackfillResponse"];
export type SignalLedgerResponse = components["schemas"]["SignalLedgerResponse"];
export type SimulatedOrderResultResponse = components["schemas"]["SimulatedOrderResultResponse"];
export type SimulatedPortfolioResponse = components["schemas"]["SimulatedPortfolioResponse"];
export type SrAnchorsResponse = components["schemas"]["SrAnchorsResponse"];
export type StrategyApprovalMutationResponse = components["schemas"]["StrategyApprovalMutationResponse"];
export type StrategyApprovalsListResponse = components["schemas"]["StrategyApprovalsListResponse"];
export type StrategyComparisonRecord = components["schemas"]["StrategyComparisonRecord"];
export type StrategyDriftCheckResponse = components["schemas"]["StrategyDriftCheckResponse"];
export type StrategyFamiliesListResponse = components["schemas"]["StrategyFamiliesListResponse"];
export type StrategyHorizonCompareResponse = components["schemas"]["StrategyHorizonCompareResponse"];
export type StrategyLabOverviewResponse = components["schemas"]["StrategyLabOverviewResponse"];
export type StrategyObituaryRecord = components["schemas"]["StrategyObituaryRecord"];
export type StrategyPositionsListResponse = components["schemas"]["StrategyPositionsListResponse"];
export type StrategySpecItem = components["schemas"]["StrategySpecItem"];
export type StrategySpecV2 = components["schemas"]["StrategySpecV2"];
export type StrategyTimeframeCompareResponse = components["schemas"]["StrategyTimeframeCompareResponse"];
export type StrategyVersionEnvelopeResponse = components["schemas"]["StrategyVersionEnvelopeResponse"];
export type StrategyVersionsListResponse = components["schemas"]["StrategyVersionsListResponse"];
export type SubsystemV2ItemSchema = components["schemas"]["SubsystemV2ItemSchema"];
export type SubsystemsV2MatrixSchema = components["schemas"]["SubsystemsV2MatrixSchema"];
export type SymbolGuardsResponse = components["schemas"]["SymbolGuardsResponse"];
export type SymbolPredictionResponse = components["schemas"]["SymbolPredictionResponse"];
export type SystemHealthResponse = components["schemas"]["SystemHealthResponse"];
export type ThemeMasterListResponse = components["schemas"]["ThemeMasterListResponse"];
export type ThemeRotationResponse = components["schemas"]["ThemeRotationResponse"];
export type ThesisStressTestResponse = components["schemas"]["ThesisStressTestResponse"];
export type TradeJournalNoteResponse = components["schemas"]["TradeJournalNoteResponse"];
export type TradeJournalResponse = components["schemas"]["TradeJournalResponse"];
export type TradeJournalReviewResponse = components["schemas"]["TradeJournalReviewResponse"];
export type TradeLawsEvaluationResponse = components["schemas"]["TradeLawsEvaluationResponse"];
export type TradePlanResponse = components["schemas"]["TradePlanResponse"];
export type TradeVetoEvaluationResponse = components["schemas"]["TradeVetoEvaluationResponse"];
export type TradingBotDetailResponse = components["schemas"]["TradingBotDetailResponse"];
export type TradingBotMutationResponse = components["schemas"]["TradingBotMutationResponse"];
export type TradingBotRunResponse = components["schemas"]["TradingBotRunResponse"];
export type TradingBotsListResponse = components["schemas"]["TradingBotsListResponse"];
export type TrainRadarRequest = components["schemas"]["TrainRadarRequest"];
export type TrendAlertsListResponse = components["schemas"]["TrendAlertsListResponse"];
export type TrendAlertsMarkReadResponse = components["schemas"]["TrendAlertsMarkReadResponse"];
export type TrendAnalysisResponse = components["schemas"]["TrendAnalysisResponse"];
export type TrendTimeframeItemSchema = components["schemas"]["TrendTimeframeItemSchema"];
export type TrendTimeframesResponse = components["schemas"]["TrendTimeframesResponse"];
export type TwStockOverviewResponse = components["schemas"]["TwStockOverviewResponse"];
export type UnifiedDeliveriesListResponse = components["schemas"]["UnifiedDeliveriesListResponse"];
export type UnifiedNotifyDispatchResponse = components["schemas"]["UnifiedNotifyDispatchResponse"];
export type UniverseScanCreateRequest = components["schemas"]["UniverseScanCreateRequest"];
export type UniverseScanItemResponse = components["schemas"]["UniverseScanItemResponse"];
export type UniverseScanRunListResponse = components["schemas"]["UniverseScanRunListResponse"];
export type UniverseScanRunResponse = components["schemas"]["UniverseScanRunResponse"];
export type V2A09OpportunityItem = components["schemas"]["V2A09OpportunityItem"];
export type V2A09OpportunityListResponse = components["schemas"]["V2A09OpportunityListResponse"];
export type V2A09SignalEmitRequest = components["schemas"]["V2A09SignalEmitRequest"];
export type V2A09SignalEmitResponse = components["schemas"]["V2A09SignalEmitResponse"];
export type V2AccountingAnomalies = components["schemas"]["V2AccountingAnomalies"];
export type V2AiPrivacyStatusResponse = components["schemas"]["V2AiPrivacyStatusResponse"];
export type V2AlphaRequest = components["schemas"]["V2AlphaRequest"];
export type V2AlphaResponse = components["schemas"]["V2AlphaResponse"];
export type V2AlphaScreen = components["schemas"]["V2AlphaScreen"];
export type V2AlphaSpec = components["schemas"]["V2AlphaSpec"];
export type V2Amihud = components["schemas"]["V2Amihud"];
export type V2BacktestEquityPoint = components["schemas"]["V2BacktestEquityPoint"];
export type V2BacktestHorizonRow = components["schemas"]["V2BacktestHorizonRow"];
export type V2BacktestMetrics = components["schemas"]["V2BacktestMetrics"];
export type V2BacktestRequest = components["schemas"]["V2BacktestRequest"];
export type V2BacktestResponse = components["schemas"]["V2BacktestResponse"];
export type V2BacktestStressLevel = components["schemas"]["V2BacktestStressLevel"];
export type V2BacktestStressTest = components["schemas"]["V2BacktestStressTest"];
export type V2BacktestTradeRecord = components["schemas"]["V2BacktestTradeRecord"];
export type V2BackupCreateRequest = components["schemas"]["V2BackupCreateRequest"];
export type V2BackupCreateResponse = components["schemas"]["V2BackupCreateResponse"];
export type V2BackupItem = components["schemas"]["V2BackupItem"];
export type V2BackupListResponse = components["schemas"]["V2BackupListResponse"];
export type V2BreadthRequest = components["schemas"]["V2BreadthRequest"];
export type V2BreadthResponse = components["schemas"]["V2BreadthResponse"];
export type V2CalendarGroup = components["schemas"]["V2CalendarGroup"];
export type V2CompiledStrategyIR = components["schemas"]["V2CompiledStrategyIR"];
export type V2ConcentrationWarning = components["schemas"]["V2ConcentrationWarning"];
export type V2CsvImportRowError = components["schemas"]["V2CsvImportRowError"];
export type V2DataBackfillJobResponse = components["schemas"]["V2DataBackfillJobResponse"];
export type V2DataHealthJobSummary = components["schemas"]["V2DataHealthJobSummary"];
export type V2DataHealthResponse = components["schemas"]["V2DataHealthResponse"];
export type V2DataHealthSummaryResponse = components["schemas"]["V2DataHealthSummaryResponse"];
export type V2DataManagerOverviewResponse = components["schemas"]["V2DataManagerOverviewResponse"];
export type V2DatasetHealth = components["schemas"]["V2DatasetHealth"];
export type V2DiscoveryInstrumentItem = components["schemas"]["V2DiscoveryInstrumentItem"];
export type V2DiscoveryStrategySignal = components["schemas"]["V2DiscoveryStrategySignal"];
export type V2Dispersion = components["schemas"]["V2Dispersion"];
export type V2Drawdown = components["schemas"]["V2Drawdown"];
export type V2DrawdownEpisode = components["schemas"]["V2DrawdownEpisode"];
export type V2DualTrackScorecardSummary = components["schemas"]["V2DualTrackScorecardSummary"];
export type V2DualTrackScorecardTrack = components["schemas"]["V2DualTrackScorecardTrack"];
export type V2DupontRequest = components["schemas"]["V2DupontRequest"];
export type V2DupontResponse = components["schemas"]["V2DupontResponse"];
export type V2DupontYear = components["schemas"]["V2DupontYear"];
export type V2EgressAuditEntry = components["schemas"]["V2EgressAuditEntry"];
export type V2EvidenceRef = components["schemas"]["V2EvidenceRef"];
export type V2FactorDraftSpecSummary = components["schemas"]["V2FactorDraftSpecSummary"];
export type V2FactorEvaluationItem = components["schemas"]["V2FactorEvaluationItem"];
export type V2FactorHorizonPoint = components["schemas"]["V2FactorHorizonPoint"];
export type V2FactorLabRequest = components["schemas"]["V2FactorLabRequest"];
export type V2FactorLabResponse = components["schemas"]["V2FactorLabResponse"];
export type V2FactorLongOnlyCostSummary = components["schemas"]["V2FactorLongOnlyCostSummary"];
export type V2FactorNetCurvePoint = components["schemas"]["V2FactorNetCurvePoint"];
export type V2FactorOlsNeutralizationSummary = components["schemas"]["V2FactorOlsNeutralizationSummary"];
export type V2FactorQuantileBucket = components["schemas"]["V2FactorQuantileBucket"];
export type V2FactorTest = components["schemas"]["V2FactorTest"];
export type V2FamaMacBethRequest = components["schemas"]["V2FamaMacBethRequest"];
export type V2FamaMacBethResponse = components["schemas"]["V2FamaMacBethResponse"];
export type V2FrontierThemeItem = components["schemas"]["V2FrontierThemeItem"];
export type V2FrozenBundleBuildRequest = components["schemas"]["V2FrozenBundleBuildRequest"];
export type V2FrozenBundleResponse = components["schemas"]["V2FrozenBundleResponse"];
export type V2HypothesisCheckRun = components["schemas"]["V2HypothesisCheckRun"];
export type V2HypothesisListResponse = components["schemas"]["V2HypothesisListResponse"];
export type V2HypothesisPostmortem = components["schemas"]["V2HypothesisPostmortem"];
export type V2HypothesisPostmortemResponse = components["schemas"]["V2HypothesisPostmortemResponse"];
export type V2HypothesisRecord = components["schemas"]["V2HypothesisRecord"];
export type V2JobCancelResponse = components["schemas"]["V2JobCancelResponse"];
export type V2JobListResponse = components["schemas"]["V2JobListResponse"];
export type V2JobPayloadSummary = components["schemas"]["V2JobPayloadSummary"];
export type V2JobRecord = components["schemas"]["V2JobRecord"];
export type V2LedgerAuditFinding = components["schemas"]["V2LedgerAuditFinding"];
export type V2LedgerBookBucket = components["schemas"]["V2LedgerBookBucket"];
export type V2LedgerSummary = components["schemas"]["V2LedgerSummary"];
export type V2MacroCompliancePolicy = components["schemas"]["V2MacroCompliancePolicy"];
export type V2MacroPulseItem = components["schemas"]["V2MacroPulseItem"];
export type V2ManualCsvImportResponse = components["schemas"]["V2ManualCsvImportResponse"];
export type V2MarketDiscoveryFilters = components["schemas"]["V2MarketDiscoveryFilters"];
export type V2MarketDiscoveryResponse = components["schemas"]["V2MarketDiscoveryResponse"];
export type V2MarketInternals = components["schemas"]["V2MarketInternals"];
export type V2MarketRegime = components["schemas"]["V2MarketRegime"];
export type V2MarketSectorItem = components["schemas"]["V2MarketSectorItem"];
export type V2MortalityCascadeRequest = components["schemas"]["V2MortalityCascadeRequest"];
export type V2MortalityCascadeResponse = components["schemas"]["V2MortalityCascadeResponse"];
export type V2NearProximityResult = components["schemas"]["V2NearProximityResult"];
export type V2NlDraftAuditIssue = components["schemas"]["V2NlDraftAuditIssue"];
export type V2NlDraftRequest = components["schemas"]["V2NlDraftRequest"];
export type V2NlDraftResponse = components["schemas"]["V2NlDraftResponse"];
export type V2OllamaGuardStatus = components["schemas"]["V2OllamaGuardStatus"];
export type V2OvernightIntraday = components["schemas"]["V2OvernightIntraday"];
export type V2ParquetPartitionItem = components["schemas"]["V2ParquetPartitionItem"];
export type V2ParquetStorageSummary = components["schemas"]["V2ParquetStorageSummary"];
export type V2Persistence = components["schemas"]["V2Persistence"];
export type V2PlateauCell = components["schemas"]["V2PlateauCell"];
export type V2PlateauRequest = components["schemas"]["V2PlateauRequest"];
export type V2PlateauResponse = components["schemas"]["V2PlateauResponse"];
export type V2PortfolioAccountMeta = components["schemas"]["V2PortfolioAccountMeta"];
export type V2PortfolioAllocateResponse = components["schemas"]["V2PortfolioAllocateResponse"];
export type V2PortfolioBookDetailResponse = components["schemas"]["V2PortfolioBookDetailResponse"];
export type V2PortfolioBookSummary = components["schemas"]["V2PortfolioBookSummary"];
export type V2PortfolioBooksResponse = components["schemas"]["V2PortfolioBooksResponse"];
export type V2PortfolioJournalResponse = components["schemas"]["V2PortfolioJournalResponse"];
export type V2PortfolioPositionItem = components["schemas"]["V2PortfolioPositionItem"];
export type V2PrewiredTier1Slot = components["schemas"]["V2PrewiredTier1Slot"];
export type V2ProviderCapabilityCard = components["schemas"]["V2ProviderCapabilityCard"];
export type V2ProviderContractsBundle = components["schemas"]["V2ProviderContractsBundle"];
export type V2ResearchAiStatus = components["schemas"]["V2ResearchAiStatus"];
export type V2ResearchDataQuality = components["schemas"]["V2ResearchDataQuality"];
export type V2ResearchIndicators = components["schemas"]["V2ResearchIndicators"];
export type V2ResearchRegime = components["schemas"]["V2ResearchRegime"];
export type V2ResearchStrategyMatch = components["schemas"]["V2ResearchStrategyMatch"];
export type V2ResonanceCell = components["schemas"]["V2ResonanceCell"];
export type V2RestoreDryRunRequest = components["schemas"]["V2RestoreDryRunRequest"];
export type V2RestoreDryRunResponse = components["schemas"]["V2RestoreDryRunResponse"];
export type V2RestoreGateResult = components["schemas"]["V2RestoreGateResult"];
export type V2RiskRequest = components["schemas"]["V2RiskRequest"];
export type V2RiskResponse = components["schemas"]["V2RiskResponse"];
export type V2RollingBeta = components["schemas"]["V2RollingBeta"];
export type V2ScorecardTrackHorizon = components["schemas"]["V2ScorecardTrackHorizon"];
export type V2SearchCommandHit = components["schemas"]["V2SearchCommandHit"];
export type V2SearchHypothesisHit = components["schemas"]["V2SearchHypothesisHit"];
export type V2SearchResponse = components["schemas"]["V2SearchResponse"];
export type V2SearchStrategyHit = components["schemas"]["V2SearchStrategyHit"];
export type V2SearchSymbolHit = components["schemas"]["V2SearchSymbolHit"];
export type V2SearchThemeHit = components["schemas"]["V2SearchThemeHit"];
export type V2Seasonality = components["schemas"]["V2Seasonality"];
export type V2SecFundamentalsSummary = components["schemas"]["V2SecFundamentalsSummary"];
export type V2SectorLeaderItem = components["schemas"]["V2SectorLeaderItem"];
export type V2SecurityAnalytics = components["schemas"]["V2SecurityAnalytics"];
export type V2SecurityResearchResponse = components["schemas"]["V2SecurityResearchResponse"];
export type V2SpecAuditIssue = components["schemas"]["V2SpecAuditIssue"];
export type V2SqlCatalog = components["schemas"]["V2SqlCatalog"];
export type V2SqlRequest = components["schemas"]["V2SqlRequest"];
export type V2SqlResult = components["schemas"]["V2SqlResult"];
export type V2SqliteStorageSummary = components["schemas"]["V2SqliteStorageSummary"];
export type V2StrategyHealthSummary = components["schemas"]["V2StrategyHealthSummary"];
export type V2TailRisk = components["schemas"]["V2TailRisk"];
export type V2TodayBriefResponse = components["schemas"]["V2TodayBriefResponse"];
export type V2TodayDeltaItem = components["schemas"]["V2TodayDeltaItem"];
export type V2TradeJournalEntry = components["schemas"]["V2TradeJournalEntry"];
export type V2TradeJournalNote = components["schemas"]["V2TradeJournalNote"];
export type V2TradeJournalNoteUpdateResponse = components["schemas"]["V2TradeJournalNoteUpdateResponse"];
export type V2TwelveStageItem = components["schemas"]["V2TwelveStageItem"];
export type V2TwelveStageLatestResponse = components["schemas"]["V2TwelveStageLatestResponse"];
export type V2TwelveStageSymbolSummary = components["schemas"]["V2TwelveStageSymbolSummary"];
export type V2TwelveStageVerifyRequest = components["schemas"]["V2TwelveStageVerifyRequest"];
export type V2TwelveStageVerifyResponse = components["schemas"]["V2TwelveStageVerifyResponse"];
export type V2ValidateSpecResponse = components["schemas"]["V2ValidateSpecResponse"];
export type V2VarianceRatio = components["schemas"]["V2VarianceRatio"];
export type V2VifFilter = components["schemas"]["V2VifFilter"];
export type V2VolatilityCone = components["schemas"]["V2VolatilityCone"];
export type V2VolatilityWindow = components["schemas"]["V2VolatilityWindow"];
export type V2VpsAdmissionResponse = components["schemas"]["V2VpsAdmissionResponse"];
export type V2VpsQuotaLimits = components["schemas"]["V2VpsQuotaLimits"];
export type V2VpsStatusResponse = components["schemas"]["V2VpsStatusResponse"];
export type V2VpsWorkloadAdmitRequest = components["schemas"]["V2VpsWorkloadAdmitRequest"];
export type V2WalkForwardSplitMetrics = components["schemas"]["V2WalkForwardSplitMetrics"];
export type ValidationError = components["schemas"]["ValidationError"];
export type ValidationReportResponse = components["schemas"]["ValidationReportResponse"];
export type ValidationReportsListResponse = components["schemas"]["ValidationReportsListResponse"];
export type VixTermStructureResponse = components["schemas"]["VixTermStructureResponse"];
export type VpsHeartbeatState = components["schemas"]["VpsHeartbeatState"];
export type WalkForwardResponse = components["schemas"]["WalkForwardResponse"];
export type WatchlistCatalogImportResponse = components["schemas"]["WatchlistCatalogImportResponse"];
export type WatchlistGroupMutationResponse = components["schemas"]["WatchlistGroupMutationResponse"];
export type WatchlistGroupsResponse = components["schemas"]["WatchlistGroupsResponse"];
export type WatchlistImportPreviewResponse = components["schemas"]["WatchlistImportPreviewResponse"];
export type WatchlistImportRunDetailResponse = components["schemas"]["WatchlistImportRunDetailResponse"];
export type WatchlistImportRunResponse = components["schemas"]["WatchlistImportRunResponse"];
export type WatchlistImportRunsResponse = components["schemas"]["WatchlistImportRunsResponse"];
export type WatchlistItemMutationResponse = components["schemas"]["WatchlistItemMutationResponse"];
export type WatchlistRemoveItemResponse = components["schemas"]["WatchlistRemoveItemResponse"];
export type WatchlistResponse = components["schemas"]["WatchlistResponse"];
export type WatchlistTrendSummaryResponse = components["schemas"]["WatchlistTrendSummaryResponse"];
export type WebhookEventsListResponse = components["schemas"]["WebhookEventsListResponse"];
export type WebhookIngestResponse = components["schemas"]["WebhookIngestResponse"];
export type WebhookPushTestResponse = components["schemas"]["WebhookPushTestResponse"];
export type WebhookSecretStatusResponse = components["schemas"]["WebhookSecretStatusResponse"];
export type WebhookSettingsPublicResponse = components["schemas"]["WebhookSettingsPublicResponse"];
export type WebhookSettingsUpdateResponse = components["schemas"]["WebhookSettingsUpdateResponse"];
export type WeeklyDigestPushResponse = components["schemas"]["WeeklyDigestPushResponse"];
export type WeeklyDigestResponse = components["schemas"]["WeeklyDigestResponse"];
export type WorkbenchBootstrapResponse = components["schemas"]["WorkbenchBootstrapResponse"];
export type WorkbenchPulseResponse = components["schemas"]["WorkbenchPulseResponse"];

export interface operations {
  admit_v2_vps_workload_api_v2_vps_workload_admit_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2VpsWorkloadAdmitRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2VpsAdmissionResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  allocate_v2_portfolio_api_v2_portfolio_allocate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2PortfolioAllocateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  alpha_catalog_api_v2_research_factors_alpha_catalog_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["V2AlphaRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2AlphaResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_approve_version_live_api_strategy_lab_versions__version_id__approve_live_post: {
    parameters: {
      path: {
        version_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyVersionEnvelopeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_backfill_signal_ledger_api_signals_ledger_backfill_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SignalLedgerBackfillResponse"];
        };
      };
    };
  };
  api_batch_validate_api_backtest_batch_validate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BatchValidateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_cancel_order_api_trading_orders__order_id__cancel_post: {
    parameters: {
      path: {
        order_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrderCancelResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_cash_parking_backtest_api_backtest_cash_parking_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CashParkingResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_check_alerts_api_alerts_check_post: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PriceAlertsCheckResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_compare_holding_horizons_api_strategy_lab_horizon_compare_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyHorizonCompareResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_compare_timeframes_api_strategy_lab_timeframe_compare_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyTimeframeCompareResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_confirm_order_api_trading_orders__order_id__confirm_post: {
    parameters: {
      path: {
        order_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrderExecutionOutcomeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_account_api_trading_accounts_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_alert_api_alerts_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PriceAlertMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_manual_account_api_trading_accounts_manual_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_shadow_session_api_trading_shadow_sessions_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShadowSessionMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_strategy_approval_api_trading_approvals_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyApprovalMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_create_trading_bot_api_trading_bots_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradingBotMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_custom_portfolio_diagnostics_api_trading_portfolio_diagnostics_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PortfolioDiagnosticsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_delete_account_api_trading_accounts__account_id__delete: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_delete_alert_api_alerts__alert_id__delete: {
    parameters: {
      path: {
        alert_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PriceAlertDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_delete_experiment_forbidden_api_strategy_lab_experiments__experiment_id__delete: {
    parameters: {
      path: {
        experiment_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "405": {
        content: {
          "application/json": components["schemas"]["ApiErrorEnvelope"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_delete_shadow_session_api_trading_shadow_sessions__session_id__delete: {
    parameters: {
      path: {
        session_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ArchiveDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_delete_trading_bot_api_trading_bots__bot_id__delete: {
    parameters: {
      path: {
        bot_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ArchiveDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_evaluate_causal_factors_api_strategy_lab_factors_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FactorEvaluationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_evaluate_trade_laws_api_trading_laws_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeLawsEvaluationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_evaluate_trade_veto_api_trading_veto_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeVetoEvaluationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_forbid_delete_rd_archive_api_strategy_lab_rd_hypotheses__hypothesis_id__delete: {
    parameters: {
      path: {
        hypothesis_id: number | null;
      };
      query?: {
        session_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "405": {
        content: {
          "application/json": components["schemas"]["ApiErrorEnvelope"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_forbid_delete_rd_archive_api_strategy_lab_rd_sessions__session_id__delete: {
    parameters: {
      path: {
        session_id: number | null;
      };
      query?: {
        hypothesis_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "405": {
        content: {
          "application/json": components["schemas"]["ApiErrorEnvelope"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_generate_daily_report_api_reports_daily_generate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportGenerateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_generate_journal_review_api_trading_journal_review_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeJournalReviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_daily_report_api_reports_daily__date_str__get: {
    parameters: {
      path: {
        date_str: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportDetailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_risk_policy_api_trading_risk_policy_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RiskPolicyResponse"];
        };
      };
    };
  };
  api_get_shadow_session_api_trading_shadow_sessions__session_id__get: {
    parameters: {
      path: {
        session_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShadowSessionDetailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_signal_calibration_api_signals_calibration_get: {
    parameters: {
      path?: never;
      query?: {
        days?: number;
        min_resolved?: number;
        signal_type?: string | null;
        source?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SignalCalibrationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_signal_ledger_api_signals_ledger_get: {
    parameters: {
      path?: never;
      query?: {
        days?: number;
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SignalLedgerResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_system_reliability_status_api_monitor_status_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MonitorReliabilityStatusResponse"];
        };
      };
    };
  };
  api_get_trade_journal_api_trading_journal_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
        base_currency?: string | null;
        book?: string | null;
        include_virtual?: boolean;
        limit?: number;
        strategy_id?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeJournalResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_trading_bot_api_trading_bots__bot_id__get: {
    parameters: {
      path: {
        bot_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradingBotDetailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_validation_report_api_strategy_lab_validations__report_id__get: {
    parameters: {
      path: {
        report_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ValidationReportResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_get_weekly_digest_api_signals_weekly_digest_get: {
    parameters: {
      path?: never;
      query?: {
        base_currency?: string;
        force_regenerate?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WeeklyDigestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_import_manual_csv_api_trading_accounts__account_id__import_csv_post: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ManualLedgerImportResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_ingest_tradingview_webhook_api_signals_webhook_tradingview_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookIngestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_kill_switch_api_trading_kill_switch_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["KillSwitchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_accounts_api_trading_accounts_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountsListResponse"];
        };
      };
    };
  };
  api_list_alerts_api_alerts_get: {
    parameters: {
      path?: never;
      query?: {
        active_only?: boolean;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PriceAlertsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_causal_factors_api_strategy_lab_factors_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FactorCatalogListResponse"];
        };
      };
    };
  };
  api_list_daily_deliveries_api_reports_daily_deliveries_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportDeliveriesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_daily_reports_api_reports_daily_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        offset?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_experiments_api_strategy_lab_experiments_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        status?: string | null;
        strategy_id?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ExperimentTrialsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_monitor_events_api_monitor_events_get: {
    parameters: {
      path?: never;
      query?: {
        level?: string | null;
        limit?: number;
        market?: string | null;
        signal_tier?: string | null;
        state?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MonitorEventsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_orders_api_trading_orders_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
        limit?: number;
        status?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ExecutionOrdersListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_shadow_sessions_api_trading_shadow_sessions_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShadowSessionsListResponse"];
        };
      };
    };
  };
  api_list_strategy_approvals_api_trading_approvals_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
        active_only?: boolean;
        strategy_version_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyApprovalsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_strategy_families_api_strategy_lab_families_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyFamiliesListResponse"];
        };
      };
    };
  };
  api_list_strategy_positions_api_trading_strategy_positions_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyPositionsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_strategy_versions_api_strategy_lab_versions_get: {
    parameters: {
      path?: never;
      query?: {
        lifecycle_state?: string | null;
        strategy_id?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyVersionsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_trading_bots_api_trading_bots_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradingBotsListResponse"];
        };
      };
    };
  };
  api_list_unified_deliveries_api_monitor_deliveries_get: {
    parameters: {
      path?: never;
      query?: {
        category?: string | null;
        channel?: string | null;
        limit?: number;
        status?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UnifiedDeliveriesListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_validation_reports_api_strategy_lab_validations_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        strategy_id?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ValidationReportsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_list_webhook_events_api_signals_webhook_events_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookEventsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_monte_carlo_api_backtest_monte_carlo_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MonteCarloResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_param_heatmap_api_backtest_param_heatmap_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ParamHeatmapResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_patch_journal_note_api_trading_journal_notes__order_id__patch: {
    parameters: {
      path: {
        order_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeJournalNoteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_portfolio_diagnostics_api_trading_portfolio_diagnostics_get: {
    parameters: {
      path?: never;
      query?: {
        base_currency?: string;
        target_vol_pct?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PortfolioDiagnosticsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_portfolio_overview_api_trading_portfolio_overview_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["AggregatedPortfolioResponse"];
        };
      };
    };
  };
  api_post_journal_note_api_trading_journal_notes_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradeJournalNoteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_promote_version_shadow_api_strategy_lab_versions__version_id__promote_shadow_post: {
    parameters: {
      path: {
        version_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PromoteShadowResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_protections_status_api_trading_protections_status_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ProtectionsStatusResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_push_weekly_digest_api_signals_weekly_digest_push_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WeeklyDigestPushResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_rd_evaluate_expression_api_strategy_lab_rd_evaluate_expression_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RdDiscoveryRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_rd_overview_api_strategy_lab_rd_overview_get: {
    parameters: {
      path?: never;
      query?: {
        limit_hypotheses?: number;
        limit_sessions?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RdOverviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_rd_run_discovery_api_strategy_lab_rd_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RdDiscoveryRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_rd_sandbox_spec_api_strategy_lab_rd_sandbox_spec_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RdSandboxSpecResponse"];
        };
      };
    };
  };
  api_reconcile_account_orders_api_trading_accounts__account_id__reconcile_post: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: {
        expire_pending?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrdersReconcileResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_reconcile_manual_account_get_api_trading_accounts__account_id__reconcile_get: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: {
        fetch_market_prices?: boolean;
        mark_prices_json?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ManualLedgerReconcileResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_reconcile_orders_api_trading_orders_reconcile_post: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
        expire_pending?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrdersReconcileResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_register_strategy_version_api_strategy_lab_versions_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyVersionEnvelopeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_retire_version_api_strategy_lab_versions__version_id__retire_post: {
    parameters: {
      path: {
        version_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyVersionEnvelopeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_revoke_strategy_approval_api_trading_approvals__approval_id__revoke_post: {
    parameters: {
      path: {
        approval_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyApprovalMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_run_12_stage_verification_api_strategy_lab_verify_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ValidationReportResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_run_6_core_family_arena_api_strategy_lab_core_arena_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FamilyArenaRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_run_8_family_arena_api_strategy_lab_arena_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FamilyArenaRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_run_all_trading_bots_api_trading_bots_run_all_post: {
    parameters: {
      path?: never;
      query?: {
        force_refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BatchRunSummaryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_run_trading_bot_api_trading_bots__bot_id__run_post: {
    parameters: {
      path: {
        bot_id: number;
      };
      query?: {
        dry_run?: boolean;
        force_refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradingBotRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_save_webhook_secret_api_signals_webhook_secret_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookSecretStatusResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_send_daily_report_api_reports_daily__date_str__send_post: {
    parameters: {
      path: {
        date_str: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportSendResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_simulate_tradingview_webhook_api_signals_webhook_test_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookIngestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_step_all_shadow_sessions_api_trading_shadow_sessions_step_all_post: {
    parameters: {
      path?: never;
      query?: {
        force_refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BatchRunSummaryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_step_shadow_session_api_trading_shadow_sessions__session_id__step_post: {
    parameters: {
      path: {
        session_id: number;
      };
      query?: {
        force_refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShadowSessionStepResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_strategy_lab_overview_api_strategy_lab_overview_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyLabOverviewResponse"];
        };
      };
    };
  };
  api_submit_order_intent_api_trading_orders_intent_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrderExecutionOutcomeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_sync_account_api_trading_accounts__account_id__sync_post: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountSyncResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_test_account_api_trading_accounts__account_id__test_post: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountTestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_test_send_daily_report_api_reports_daily_test_send_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyReportSendResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_test_unified_notification_api_monitor_notify_test_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UnifiedNotifyDispatchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_trigger_drift_check_api_strategy_lab_drift_check_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["StrategyDriftCheckResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_trigger_monitor_scan_api_monitor_scan_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MonitorScanResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_unlock_live_api_trading_unlock_live_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RiskPolicyMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_update_account_api_trading_accounts__account_id__patch: {
    parameters: {
      path: {
        account_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BrokerAccountMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_update_alert_api_alerts__alert_id__patch: {
    parameters: {
      path: {
        alert_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PriceAlertMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_update_risk_policy_api_trading_risk_policy_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RiskPolicyMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_update_shadow_session_api_trading_shadow_sessions__session_id__patch: {
    parameters: {
      path: {
        session_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShadowSessionMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_update_trading_bot_api_trading_bots__bot_id__patch: {
    parameters: {
      path: {
        bot_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradingBotMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  api_walk_forward_api_backtest_walk_forward_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WalkForwardResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  backtest_engine_signal_api_engine_signals_backtest_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalBacktestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  backtest_runtime_health_api_backtest_runtime_health_get: {
    parameters: {
      path?: never;
      query?: {
        force?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BacktestRuntimeHealthResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  breadth_analytics_api_v2_analytics_breadth_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2BreadthRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2BreadthResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  build_v2_vps_frozen_bundle_api_v2_vps_bundle_build_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2FrozenBundleBuildRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2FrozenBundleResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  cancel_local_research_job_api_jobs__job_id__cancel_post: {
    parameters: {
      path: {
        job_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["JobCancelResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  cancel_universe_scan_api_jobs_universe_scans__run_id__cancel_post: {
    parameters: {
      path: {
        run_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UniverseScanRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  cancel_v2_job_api_v2_jobs__job_id__cancel_post: {
    parameters: {
      path: {
        job_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2JobCancelResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  clear_service_connection_api_settings_connections__provider__delete: {
    parameters: {
      path: {
        provider: string;
      };
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ServiceConnectionItemOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  compare_strategies_api_v2_strategies_compare_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["CompareStrategiesRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CompareStrategiesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  compile_engine_source_api_engine_compile_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineCompileResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  confirm_order_api_signals_confirm_order_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SimulatedOrderResultResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  create_engine_source_api_engine_sources_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSourceItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  create_universe_scan_api_jobs_universe_scans_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["UniverseScanCreateRequest"];
      };
    };
    responses: {
      "202": {
        content: {
          "application/json": components["schemas"]["UniverseScanRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  create_v2_hypothesis_api_v2_hypotheses_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "201": {
        content: {
          "application/json": components["schemas"]["V2HypothesisRecord"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  create_v2_nl_strategy_draft_api_v2_strategies_nl_draft_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2NlDraftRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2NlDraftResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  create_v2_portfolio_backup_api_v2_portfolio_backup_create_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["V2BackupCreateRequest"] | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2BackupCreateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  custom_evaluate_api_scoring_custom_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScoreResultResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  delete_engine_factor_study_api_engine_factors_studies__study_id__delete: {
    parameters: {
      path: {
        study_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  delete_engine_source_api_engine_sources__source_id__delete: {
    parameters: {
      path: {
        source_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  emit_v2_a09_signal_api_v2_strategies_signals_emit_a09_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2A09SignalEmitRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2A09SignalEmitResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  enqueue_data_backfill_api_v2_data_manager_backfill_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["DataBackfillRequest"];
      };
    };
    responses: {
      "202": {
        content: {
          "application/json": components["schemas"]["V2DataBackfillJobResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  evaluate_dsl_live_api_engine_dsl_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDslEvaluateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  evaluate_scorecard_judgments_api_trend_scorecard_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["ScorecardEvaluateRequest"] | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScorecardEvaluateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  evaluate_symbol_api_scoring_evaluate__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        as_of_utc?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScoreResultResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  evaluate_v2_factor_lab_api_v2_strategies_factor_lab_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2FactorLabRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2FactorLabResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  export_market_dataset_api_market_datasets_export_get: {
    parameters: {
      path?: never;
      query: {
        adjustment?: string;
        dataset_version?: string | null;
        end?: string | null;
        format?: string;
        interval?: string;
        source_id?: string;
        start?: string | null;
        symbol: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/octet-stream": string;
          "text/csv": string;
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  export_redacted_diagnostics_api_settings_diagnostics_export_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DiagnosticsExportResponse"];
        };
      };
    };
  };
  fama_macbeth_api_v2_analytics_attribution_fama_macbeth_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2FamaMacBethRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2FamaMacBethResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  financial_quality_api_v2_research_financial_quality_dupont_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2DupontRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2DupontResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  freeze_engine_strategy_version_api_engine_versions_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineStrategyVersionItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  freeze_scorecard_judgment_api_trend_scorecard_freeze_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["ScorecardFreezeRequest"];
      };
    };
    responses: {
      "201": {
        content: {
          "application/json": components["schemas"]["ScorecardFreezeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  generate_trade_plan_api_signals_generate_plan__symbol__post: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        risk_budget_pct?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TradePlanResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_active_signals_api_signals_active_get: {
    parameters: {
      path?: never;
      query?: {
        nonblocking?: boolean;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ActiveSignalsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_app_config_api_settings_config_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["AppConfigEnvelopeResponse"];
        };
      };
    };
  };
  get_autopilot_email_vault_status_api_engine_autopilot_email_vault_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineResendVaultStatusResponse"];
        };
      };
    };
  };
  get_autopilot_public_daily_brief_api_engine_autopilot_daily_brief_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineShadowDailyBriefResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_autopilot_public_monitor_feed_api_engine_autopilot_monitor_feed_get: {
    parameters: {
      path?: never;
      query?: {
        include_anomalies?: boolean;
        level?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineShadowMonitorFeedResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_bars_api_market_bars__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        interval?: string;
        period?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": Array<components["schemas"]["BarItem"]>;
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_batch_quotes_api_market_quotes_get: {
    parameters: {
      path?: never;
      query?: {
        symbols?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": Array<components["schemas"]["QuoteResponse"]>;
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_bls_macro_snapshot_api_market_macro_bls_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BlsMacroSnapshotResponse"];
        };
      };
    };
  };
  get_cn_convertible_bonds_api_market_cn_convertible_bonds_get: {
    parameters: {
      path?: never;
      query?: {
        code?: string | null;
        include_delisted?: boolean;
        limit?: number;
        stock_code?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CnConvertibleBondsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_cn_dragon_tiger_api_market_cn_dragon_tiger_get: {
    parameters: {
      path?: never;
      query?: {
        date?: string | null;
        lookback_days?: number;
        min_net_buy_wan?: number | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CnDragonTigerResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_cn_futures_snapshot_api_market_cn_futures_get: {
    parameters: {
      path?: never;
      query?: {
        include_a50?: boolean;
        kline_symbol?: string | null;
        sge_instrument?: string | null;
        symbols?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CnFuturesSnapshotResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_cn_investor_qa_api_market_cn_investor_qa__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CnInvestorQaResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_cn_limit_board_api_market_cn_limit_board_get: {
    parameters: {
      path?: never;
      query?: {
        date?: string | null;
        include_pools?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CnLimitBoardResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_comparison_registry_api_v2_strategies_comparison_registry_get: {
    parameters: {
      path?: never;
      query?: {
        family?: string | null;
        include_h1?: boolean;
        verdict?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ComparisonRegistryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_daily_brief_api_signals_daily_brief_get: {
    parameters: {
      path?: never;
      query?: {
        force_regenerate?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DailyBriefResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_daily_report_settings_api_settings_report_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ReportSettingsPublicResponse"];
        };
      };
    };
  };
  get_data_health_api_market_status_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": Array<components["schemas"]["DataSourceHealthItem"]>;
        };
      };
    };
  };
  get_data_health_api_v2_data_health_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2DataHealthResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_data_health_summary_api_v2_data_health_summary_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2DataHealthSummaryResponse"];
        };
      };
    };
  };
  get_data_manager_overview_api_v2_data_manager_overview_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2DataManagerOverviewResponse"];
        };
      };
    };
  };
  get_dsl_spec_api_engine_dsl_spec_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDslSpecResponse"];
        };
      };
    };
  };
  get_eia_energy_snapshot_api_market_macro_eia_energy_get: {
    parameters: {
      path?: never;
      query?: {
        spot_series?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EiaEnergySnapshotResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_autopilot_status_api_engine_autopilot_status_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineAutopilotStatusResponse"];
        };
      };
    };
  };
  get_engine_copilot_presets_api_engine_copilot_presets_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineCopilotPresetsResponse"];
        };
      };
    };
  };
  get_engine_deployments_api_engine_deployments_get: {
    parameters: {
      path?: never;
      query?: {
        include_archived?: boolean;
        status?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeploymentListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_deviation_and_ownership_audit_api_engine_deployments_deviation_audit_get: {
    parameters: {
      path?: never;
      query?: {
        account_id?: number | null;
        deployment_id?: number | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeviationOwnershipAuditResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_factors_catalog_api_engine_factors_catalog_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineFactorCatalogResponse"];
        };
      };
    };
  };
  get_engine_formal_signals_api_engine_formal_signals_get: {
    parameters: {
      path?: never;
      query?: {
        action?: string | null;
        as_of?: string | null;
        before_or_on_date?: string | null;
        classification?: string | null;
        deployment_id?: number | null;
        limit?: number;
        market?: string | null;
        offset?: number;
        opportunity_status?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineFormalSignalsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_library_api_engine_library_get: {
    parameters: {
      path?: never;
      query?: {
        kind?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineLibraryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_library_item_api_engine_library__kind___template_id__get: {
    parameters: {
      path: {
        kind: string;
        template_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineLibraryItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_orthogonal_portfolio_templates_api_engine_portfolio_templates_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineOrthogonalTemplatesResponse"];
        };
      };
    };
  };
  get_engine_quant_analysis_radar_api_engine_quant_analysis_radar_get: {
    parameters: {
      path?: never;
      query?: {
        max_symbols?: number;
        period?: string;
        universe_ref?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineQuantAnalysisRadarResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_research_trials_api_engine_research_trials_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        run_kind?: string | null;
        universe_ref?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineResearchTrialsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_shadow_arena_api_engine_autopilot_arena_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineShadowArenaResponse"];
        };
      };
    };
  };
  get_engine_shadow_arena_audit_log_api_engine_shadow_arena_audit_log_get: {
    parameters: {
      path?: never;
      query?: {
        event_type?: string | null;
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineArenaAuditLogResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_signal_markers_api_engine_signals__signal_id__markers_get: {
    parameters: {
      path: {
        signal_id: string;
      };
      query: {
        interval?: string;
        limit?: number;
        period?: string;
        symbol: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalMarkersResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_signals_catalog_api_engine_signals_catalog_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalCatalogResponse"];
        };
      };
    };
  };
  get_engine_strategy_version_api_engine_versions__version_id__get: {
    parameters: {
      path: {
        version_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineStrategyVersionItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_subscription_triggers_api_engine_subscriptions__sub_id__triggers_get: {
    parameters: {
      path: {
        sub_id: number;
      };
      query?: {
        end?: string | null;
        limit?: number;
        offset?: number;
        start?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSubscriptionTriggersResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_subscriptions_api_engine_subscriptions_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSubscriptionsListResponse"];
        };
      };
    };
  };
  get_engine_symbol_quant_analysis_api_engine_quant_analysis__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        period?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineQuantSymbolAnalysisResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_engine_universes_api_engine_universes_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineUniversesResponse"];
        };
      };
    };
  };
  get_engine_virtual_account_api_engine_deployments__deployment_id__virtual_account_get: {
    parameters: {
      path: {
        deployment_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineVirtualAccountResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_finra_short_volume_api_market_short_volume__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShortVolumeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_fundamentals_api_market_fundamentals__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        as_of_utc?: string | null;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FundamentalsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_global_central_bank_rates_api_market_macro_global_rates_get: {
    parameters: {
      path?: never;
      query?: {
        areas?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["GlobalCentralBankRatesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_latest_v2_12stage_report_api_v2_strategies_verify_12stage_latest_get: {
    parameters: {
      path?: never;
      query: {
        strategy_id: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2TwelveStageLatestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_llm_settings_api_settings_llm_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["LlmSettingsPublicResponse"];
        };
      };
    };
  };
  get_local_research_job_api_jobs__job_id__get: {
    parameters: {
      path: {
        job_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["JobRecordResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_macro_rates_api_market_macro_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MacroRatesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_market_discovery_api_v2_market_discovery_get: {
    parameters: {
      path?: never;
      query?: {
        market?: string | null;
        q?: string | null;
        theme?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2MarketDiscoveryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_market_fx_rates_api_market_fx_rates_get: {
    parameters: {
      path?: never;
      query?: {
        base?: string;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["FxRatesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_market_overview_api_market_overview_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketOverviewResponse"];
        };
      };
    };
  };
  get_market_providers_catalog_api_market_providers_catalog_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ProviderCatalogResponse"];
        };
      };
    };
  };
  get_market_regime_api_market_regime_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketRegimeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_market_snapshot_api_market_snapshots__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        adjustment?: string;
        dataset_version?: string | null;
        end?: string | null;
        interval?: string;
        period?: string | null;
        quote_currency?: string | null;
        refresh?: boolean;
        snapshot_id?: string | null;
        source_id?: string | null;
        start?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketSnapshotResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_market_temperature_api_market_temperature_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketTemperatureResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_orderflow_ml_ablation_api_predictions_ablation_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrderflowAblationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_patterns_api_engine_patterns_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EnginePatternCatalogResponse"];
        };
      };
    };
  };
  get_portfolio_api_signals_portfolio_get: {
    parameters: {
      path?: never;
      query?: {
        base_currency?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SimulatedPortfolioResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_predictions_radar_api_predictions_radar_get: {
    parameters: {
      path?: never;
      query?: {
        reanchor_live?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PredictionsRadarResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_quote_api_market_quote__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["QuoteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_reachability_probe_api_settings_reachability_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ReachabilityProbeResponse"];
        };
      };
    };
  };
  get_research_brief_api_research__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        as_of_utc?: string | null;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ResearchBriefResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_saved_engine_factor_studies_api_engine_factors_studies_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineFactorStudyListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_score_history_api_scoring_history__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": Array<components["schemas"]["ScoreHistoryItem"]>;
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_scorecard_judgment_detail_api_trend_scorecard__judgment_id__get: {
    parameters: {
      path: {
        judgment_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScorecardJudgmentItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_sec_holdings_13f_api_market_sec_holdings_13f__cik__get: {
    parameters: {
      path: {
        cik: string;
      };
      query?: {
        period?: string | null;
        top?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SecHoldings13FResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_sec_insider_trades_api_market_sec_insider_trades__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        days?: number;
        max_filings?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SecInsiderTradesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_sector_heatmap_api_market_sectors_get: {
    parameters: {
      path?: never;
      query?: {
        market?: string;
        period?: string;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SectorHeatmapResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_service_connections_api_settings_connections_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ServiceConnectionsListOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_service_quota_api_settings_quota_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["QuotaSummaryOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_strategy_mortality_log_api_v2_strategies_mortality_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MortalityLogResponse"];
        };
      };
    };
  };
  get_symbol_data_quality_api_market_data_quality__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        interval?: string;
        period?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DataQualityAuditResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_guards_api_market_guards__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SymbolGuardsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_options_wall_api_market_options__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OptionsWallResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_orderflow_api_orderflow__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        anchor?: string;
        interval?: string;
        lookback?: number;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["OrderflowAnalysisResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_pine_script_api_trend__symbol__pine_get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        allow_short?: boolean;
        entry?: number | null;
        ev_r?: number | null;
        interval?: string;
        p_win?: number | null;
        preset?: string;
        refresh?: boolean;
        stop_loss?: number | null;
        target_1?: number | null;
        target_2?: number | null;
        verdict?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PineScriptExportResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_po3_levels_api_market_po3_levels__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        interval?: string;
        period?: string;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["Po3LevelsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_prediction_api_predictions__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        reanchor_live?: boolean;
        refresh_live?: boolean | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SymbolPredictionResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_sr_anchors_api_market_sr_anchors__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SrAnchorsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_timeframes_api_trend_timeframes__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        intervals?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TrendTimeframesResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_symbol_trend_analysis_api_trend_analyze__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        allow_short?: boolean;
        cutoff_index?: number | null;
        interval?: string;
        ma_filter?: boolean;
        period?: string | null;
        preset?: string;
        refresh?: boolean;
        reveal_outcome?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TrendAnalysisResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_system_health_api_settings_health_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SystemHealthResponse"];
        };
      };
    };
  };
  get_today_brief_api_v2_today_brief_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2TodayBriefResponse"];
        };
      };
    };
  };
  get_trend_alerts_api_trend_alerts_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        unread_only?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TrendAlertsListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_tw_stock_quote_api_market_tw_quote__code__get: {
    parameters: {
      path: {
        code: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TwStockOverviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_universe_api_screener_universe_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScreenerUniverseResponse"];
        };
      };
    };
  };
  get_universe_scan_api_jobs_universe_scans__run_id__get: {
    parameters: {
      path: {
        run_id: string;
      };
      query?: {
        include_items?: boolean;
        item_limit?: number;
        item_offset?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UniverseScanRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_us_macro_calendar_api_market_macro_calendar_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MacroCalendarResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_v2_ai_privacy_status_api_v2_ai_privacy_status_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2AiPrivacyStatusResponse"];
        };
      };
    };
  };
  get_v2_portfolio_book_detail_api_v2_portfolio_books__book_type__get: {
    parameters: {
      path: {
        book_type: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2PortfolioBookDetailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_v2_portfolio_books_api_v2_portfolio_books_get: {
    parameters: {
      path?: never;
      query?: {
        aggregate_books?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2PortfolioBooksResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_v2_portfolio_journal_api_v2_portfolio_journal_get: {
    parameters: {
      path?: never;
      query?: {
        book_type?: string | null;
        limit?: number;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2PortfolioJournalResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_v2_security_research_api_v2_research__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        replay_cutoff_utc?: string | null;
        split?: boolean;
        tf?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2SecurityResearchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_v2_vps_status_api_v2_vps_status_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2VpsStatusResponse"];
        };
      };
    };
  };
  get_vix_term_structure_api_market_vix_term_structure_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["VixTermStructureResponse"];
        };
      };
    };
  };
  get_watchlist_trend_summary_api_trend_watchlist_summary_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistTrendSummaryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_webhook_settings_api_settings_webhook_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookSettingsPublicResponse"];
        };
      };
    };
  };
  import_market_dataset_api_market_datasets_import_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": {
          adjustment?: string;
          content?: string;
          content_base64?: string;
          exchange_timezone?: string;
          format?: "csv" | "parquet";
          interval?: string;
          market?: string;
          quote_currency?: string;
          symbol: string;
        };
        "multipart/form-data": {
          adjustment?: string;
          exchange_timezone?: string;
          file: string;
          format?: "csv" | "parquet";
          interval?: string;
          market?: string;
          quote_currency?: string;
          symbol: string;
        };
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DatasetImportResponse"];
        };
      };
    };
  };
  import_v2_manual_csv_api_v2_portfolio_books_manual_import_csv_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2ManualCsvImportResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_analyze_event_api_intelligence_analyze_event_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EventAnalysisResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_anomaly_radar_api_intelligence_anomalies_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        only_notable?: boolean;
        symbols?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["AnomalyRadarResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_candidate_factors_api_intelligence_candidate_factors_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["IntelligenceCandidateFactorsResponse"];
        };
      };
    };
  };
  intelligence_company_events_api_intelligence_company_events__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["CompanyEventsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_data_catalog_api_intelligence_data_catalog_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["DataSourceCatalogResponse"];
        };
      };
    };
  };
  intelligence_industry_kpis_api_intelligence_industry_kpis_get: {
    parameters: {
      path?: never;
      query?: {
        symbol?: string | null;
        theme_id?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["IndustryKpiResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_market_news_api_intelligence_news_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        refresh?: boolean;
        scope?: string;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketNewsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_short_otc_api_intelligence_short_otc__symbol__get: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ShortOtcResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_theme_rotation_api_intelligence_rotation_get: {
    parameters: {
      path?: never;
      query?: {
        horizon?: string;
        include_sectors?: boolean;
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ThemeRotationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  intelligence_themes_api_intelligence_themes_get: {
    parameters: {
      path?: never;
      query?: {
        symbols?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ThemeMasterListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_engine_sources_api_engine_sources_get: {
    parameters: {
      path?: never;
      query?: {
        kind?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSourceListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_engine_strategy_versions_api_engine_versions_get: {
    parameters: {
      path?: never;
      query?: {
        include_archived?: boolean;
        kind?: string | null;
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineStrategyVersionListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_local_research_jobs_api_jobs_get: {
    parameters: {
      path?: never;
      query?: {
        job_type?: string | null;
        limit?: number;
        status?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["JobListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_scoped_settings_api_settings_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SettingsListResponse"];
        };
      };
    };
  };
  list_scorecard_judgments_api_trend_scorecard_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        status?: string | null;
        symbol?: string | null;
        timeframe?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScorecardListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_strategies_api_backtest_strategies_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": Array<components["schemas"]["StrategySpecItem"]>;
        };
      };
    };
  };
  list_universe_scans_api_jobs_universe_scans_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UniverseScanRunListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_v2_a09_opportunities_api_v2_strategies_signals_a09_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        stage?: string | null;
        symbols?: string | null;
        timeframe?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2A09OpportunityListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_v2_hypotheses_api_v2_hypotheses_get: {
    parameters: {
      path?: never;
      query?: {
        book_type?: string | null;
        status?: string | null;
        symbol?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2HypothesisListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_v2_jobs_api_v2_jobs_get: {
    parameters: {
      path?: never;
      query?: {
        job_type?: string | null;
        limit?: number;
        status?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2JobListResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_v2_portfolio_backups_api_v2_portfolio_backups_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2BackupListResponse"];
        };
      };
    };
  };
  mark_alerts_read_api_trend_alerts_mark_read_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["TrendAlertsMarkReadResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  optimize_engine_signal_api_engine_signals_optimize_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalOptimizeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  patch_engine_deployment_api_engine_deployments__deployment_id__patch: {
    parameters: {
      path: {
        deployment_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeploymentItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  patch_engine_strategy_version_api_engine_versions__version_id__patch: {
    parameters: {
      path: {
        version_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineStrategyVersionItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  patch_engine_subscription_api_engine_subscriptions__sub_id__patch: {
    parameters: {
      path: {
        sub_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSubscriptionItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  patch_v2_hypothesis_api_v2_hypotheses__hypothesis_id__patch: {
    parameters: {
      path: {
        hypothesis_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2HypothesisRecord"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  patch_v2_portfolio_journal_note_api_v2_portfolio_journal__entry_id__note_patch: {
    parameters: {
      path: {
        entry_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2TradeJournalNoteUpdateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_auto_prune_shadow_arena_api_engine_autopilot_arena_auto_prune_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineShadowArenaPruneResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_autopilot_cron_tick_api_engine_autopilot_cron_tick_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineAutopilotCronTickResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_autopilot_email_vault_config_api_engine_autopilot_email_vault_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineResendVaultStatusResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_autopilot_public_daily_brief_api_engine_autopilot_daily_brief_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineShadowDailyBriefResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_deploy_copilot_strategy_to_shadow_api_engine_copilot_deploy_shadow_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineCopilotDeployShadowResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_deployment_api_engine_deployments_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeploymentItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_deployment_replay_parity_api_engine_deployments__deployment_id__replay_parity_post: {
    parameters: {
      path: {
        deployment_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineReplayParityResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_portfolio_target_preview_api_engine_portfolio_target_preview_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EnginePortfolioTargetPreviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_shadow_arena_governance_cycle_api_engine_shadow_arena_governance_cycle_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineArenaGovernanceResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_subscription_api_engine_subscriptions_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSubscriptionItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_engine_validate_orthogonal_matrix_api_engine_portfolio_validate_matrix_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineValidateMatrixResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_evaluate_engine_factors_api_engine_factors_evaluate_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineFactorEvaluateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_launch_quant_analysis_to_shadow_api_engine_quant_analysis__symbol__launch_shadow_post: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineQuantLaunchShadowResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_research_stress_test_api_research__symbol__stress_test_post: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ThesisStressTestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_run_engine_autopilot_api_engine_autopilot_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineAutopilotRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_save_engine_factor_study_api_engine_factors_studies_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineFactorEvaluateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_send_shadow_arena_digest_email_api_engine_autopilot_send_digest_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineAutopilotDigestEmailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_step_engine_deployment_api_engine_deployments__deployment_id__step_post: {
    parameters: {
      path: {
        deployment_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeploymentStepResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_synthesize_engine_copilot_strategy_api_engine_copilot_synthesize_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineCopilotSynthesizeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  post_test_engine_opportunity_email_api_engine_autopilot_test_email_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineAutopilotTestEmailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  preview_indicator_v2_api_engine_indicators_preview_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineIndicatorPreviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_service_connection_api_settings_connections__provider__put: {
    parameters: {
      path: {
        provider: string;
      };
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["ServiceConnectionSaveRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ServiceConnectionItemOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  receive_resend_delivery_webhook_api_webhooks_resend_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ResendWebhookOut"];
        };
      };
    };
  };
  receive_tradingview_webhook_alias_api_webhooks_tradingview_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookIngestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  remove_engine_subscription_api_engine_subscriptions__sub_id__delete: {
    parameters: {
      path: {
        sub_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineDeleteResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  reset_engine_signal_config_api_engine_signals__signal_id__config_delete: {
    parameters: {
      path: {
        signal_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalConfigResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  restore_v2_portfolio_dry_run_api_v2_portfolio_backup_restore_dry_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2RestoreDryRunRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2RestoreDryRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  retire_v2_strategy_mortality_cascade_api_v2_strategies_mortality_retire_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2MortalityCascadeRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2MortalityCascadeResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  retry_universe_scan_api_jobs_universe_scans__run_id__retry_post: {
    parameters: {
      path: {
        run_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["UniverseScanRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  risk_analytics_api_v2_analytics_risk_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2RiskRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2RiskResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  root__get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["RootStatusResponse"];
        };
      };
    };
  };
  run_backtest_api_backtest_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["BacktestRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_engine_portfolio_backtest_api_engine_backtest_portfolio_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EnginePortfolioBacktestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_engine_portfolio_backtest_api_engine_portfolio_backtest_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EnginePortfolioBacktestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_engine_strategy_evolution_api_engine_evolution_run_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineEvolutionRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_internal_cron_tick_api_internal_cron_tick_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["InternalCronTickRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["InternalCronTickOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_service_connection_test_api_settings_connections__provider__test_post: {
    parameters: {
      path: {
        provider: string;
      };
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["ServiceConnectionTestRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ServiceConnectionTestOut"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_v2_causal_backtest_api_v2_strategies_backtest_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2BacktestRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2BacktestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  run_v2_parameter_plateau_api_v2_strategies_plateau_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2PlateauRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2PlateauResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  scan_engine_signals_api_engine_signals_scan_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalScanResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  scan_patterns_api_engine_patterns_scan_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EnginePatternScanResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  scan_stocks_api_screener_scan_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown> | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ScreenerScanResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  search_securities_api_search_get: {
    parameters: {
      path?: never;
      query: {
        include_unsupported?: boolean;
        limit?: number;
        market?: string | null;
        q: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SecuritySearchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  search_securities_api_securities_search_get: {
    parameters: {
      path?: never;
      query: {
        include_unsupported?: boolean;
        limit?: number;
        market?: string | null;
        q: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SecuritySearchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  search_v2_local_api_v2_search_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
        q?: string;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2SearchResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  securities_coverage_api_securities_coverage_get: {
    parameters: {
      path?: never;
      query?: {
        include_items?: boolean;
        limit?: number;
        market?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SecurityCoverageResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  sql_catalog_api_v2_research_sql_catalog_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2SqlCatalog"];
        };
      };
    };
  };
  sql_query_api_v2_research_sql_query_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2SqlRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2SqlResult"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  stream_market_quotes_api_market_stream_get: {
    parameters: {
      path?: never;
      query?: {
        interval?: number;
        max_events?: number;
        symbols?: string | null;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "text/event-stream": string;
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  submit_local_research_job_api_jobs_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["JobCreateRequest"];
      };
    };
    responses: {
      "202": {
        content: {
          "application/json": components["schemas"]["JobSubmittedResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  test_engine_subscription_api_engine_subscriptions__sub_id__test_post: {
    parameters: {
      path: {
        sub_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSubscriptionTestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  test_llm_connection_api_settings_llm_test_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["LlmConnectionTestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  test_webhook_push_api_settings_webhook_test_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookPushTestResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  trigger_market_incremental_sync_api_market_sync_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["MarketSyncResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  trigger_predictions_training_api_predictions_train_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: {
        "X-QuantPilot-Service-Secret"?: string | null;
        "X-QuantPilot-User-Role"?: string | null;
      };
    };
    requestBody?: {
      content: {
        "application/json": components["schemas"]["TrainRadarRequest"] | null;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["PredictionsTrainResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  trigger_watchlist_delta_scan_api_trend_watchlist_scan_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistTrendSummaryResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_app_config_api_settings_config_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["AppConfigUpdateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_daily_report_settings_api_settings_report_put: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["ReportSettingsUpdateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_engine_signal_config_api_engine_signals__signal_id__config_put: {
    parameters: {
      path: {
        signal_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSignalConfigResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_engine_source_api_engine_sources__source_id__put: {
    parameters: {
      path: {
        source_id: number;
      };
      query?: never;
      header?: never;
    };
    requestBody?: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["EngineSourceItem"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_llm_settings_api_settings_llm_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["LlmSettingsUpdateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  update_webhook_settings_api_settings_webhook_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WebhookSettingsUpdateResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  upsert_scoped_setting_api_settings__key__put: {
    parameters: {
      path: {
        key: string;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["SettingMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  upsert_v2_hypothesis_postmortem_api_v2_hypotheses__hypothesis_id__postmortem_post: {
    parameters: {
      path: {
        hypothesis_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2HypothesisPostmortemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  validate_strategy_spec_api_v2_strategies_validate_spec_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2ValidateSpecResponse"];
        };
      };
    };
  };
  verify_v2_strategy_12stage_api_v2_strategies_verify_12stage_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["V2TwelveStageVerifyRequest"];
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["V2TwelveStageVerifyResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_add_symbol_to_group_api_workbench_watchlist_groups__group_id__items_post: {
    parameters: {
      path: {
        group_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistGroupMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_add_watchlist_item_api_workbench_watchlist_items_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistItemMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_bootstrap_api_workbench_bootstrap_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WorkbenchBootstrapResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_create_watchlist_group_api_workbench_watchlist_groups_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistGroupMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_delete_watchlist_group_api_workbench_watchlist_groups__group_id__delete: {
    parameters: {
      path: {
        group_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistGroupMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_get_watchlist_api_workbench_watchlist_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number | null;
        offset?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_get_watchlist_import_run_api_workbench_watchlist_import_runs__run_id__get: {
    parameters: {
      path: {
        run_id: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistImportRunDetailResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_import_watchlist_catalog_api_workbench_watchlist_import_catalog_post: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistCatalogImportResponse"];
        };
      };
    };
  };
  workbench_import_watchlist_source_api_workbench_watchlist_import_post: {
    parameters: {
      path?: never;
      query?: {
        batch_size?: number;
      };
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistImportRunResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_list_watchlist_groups_api_workbench_watchlist_groups_get: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistGroupsResponse"];
        };
      };
    };
  };
  workbench_list_watchlist_import_runs_api_workbench_watchlist_import_runs_get: {
    parameters: {
      path?: never;
      query?: {
        limit?: number;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistImportRunsResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_preview_watchlist_import_api_workbench_watchlist_import_preview_post: {
    parameters: {
      path?: never;
      query?: {
        batch_size?: number;
      };
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistImportPreviewResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_pulse_api_workbench_pulse_get: {
    parameters: {
      path?: never;
      query?: {
        refresh?: boolean;
      };
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WorkbenchPulseResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_remove_symbol_from_group_api_workbench_watchlist_groups__group_id__items__symbol__delete: {
    parameters: {
      path: {
        group_id: string;
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistGroupMutationResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_remove_watchlist_item_api_workbench_watchlist_items__symbol__delete: {
    parameters: {
      path: {
        symbol: string;
      };
      query?: never;
      header?: never;
    };
    requestBody?: never;
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistRemoveItemResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  workbench_replace_watchlist_api_workbench_watchlist_put: {
    parameters: {
      path?: never;
      query?: never;
      header?: never;
    };
    requestBody: {
      content: {
        "application/json": Record<string, unknown>;
      };
    };
    responses: {
      "200": {
        content: {
          "application/json": components["schemas"]["WatchlistResponse"];
        };
      };
      "422": {
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
}

export interface paths {
  "/": {
    get: operations["root__get"];
  };
  "/api/alerts": {
    get: operations["api_list_alerts_api_alerts_get"];
    post: operations["api_create_alert_api_alerts_post"];
  };
  "/api/alerts/check": {
    post: operations["api_check_alerts_api_alerts_check_post"];
  };
  "/api/alerts/{alert_id}": {
    delete: operations["api_delete_alert_api_alerts__alert_id__delete"];
    patch: operations["api_update_alert_api_alerts__alert_id__patch"];
  };
  "/api/backtest/batch-validate": {
    post: operations["api_batch_validate_api_backtest_batch_validate_post"];
  };
  "/api/backtest/cash-parking": {
    post: operations["api_cash_parking_backtest_api_backtest_cash_parking_post"];
  };
  "/api/backtest/monte-carlo": {
    post: operations["api_monte_carlo_api_backtest_monte_carlo_post"];
  };
  "/api/backtest/param-heatmap": {
    post: operations["api_param_heatmap_api_backtest_param_heatmap_post"];
  };
  "/api/backtest/run": {
    post: operations["run_backtest_api_backtest_run_post"];
  };
  "/api/backtest/runtime-health": {
    get: operations["backtest_runtime_health_api_backtest_runtime_health_get"];
  };
  "/api/backtest/strategies": {
    get: operations["list_strategies_api_backtest_strategies_get"];
  };
  "/api/backtest/walk-forward": {
    post: operations["api_walk_forward_api_backtest_walk_forward_post"];
  };
  "/api/engine/autopilot/arena": {
    get: operations["get_engine_shadow_arena_api_engine_autopilot_arena_get"];
  };
  "/api/engine/autopilot/arena/auto-prune": {
    post: operations["post_auto_prune_shadow_arena_api_engine_autopilot_arena_auto_prune_post"];
  };
  "/api/engine/autopilot/cron-tick": {
    post: operations["post_autopilot_cron_tick_api_engine_autopilot_cron_tick_post"];
  };
  "/api/engine/autopilot/daily-brief": {
    get: operations["get_autopilot_public_daily_brief_api_engine_autopilot_daily_brief_get"];
    post: operations["post_autopilot_public_daily_brief_api_engine_autopilot_daily_brief_post"];
  };
  "/api/engine/autopilot/email-vault": {
    get: operations["get_autopilot_email_vault_status_api_engine_autopilot_email_vault_get"];
    post: operations["post_autopilot_email_vault_config_api_engine_autopilot_email_vault_post"];
  };
  "/api/engine/autopilot/monitor-feed": {
    get: operations["get_autopilot_public_monitor_feed_api_engine_autopilot_monitor_feed_get"];
  };
  "/api/engine/autopilot/run": {
    post: operations["post_run_engine_autopilot_api_engine_autopilot_run_post"];
  };
  "/api/engine/autopilot/send-digest": {
    post: operations["post_send_shadow_arena_digest_email_api_engine_autopilot_send_digest_post"];
  };
  "/api/engine/autopilot/status": {
    get: operations["get_engine_autopilot_status_api_engine_autopilot_status_get"];
  };
  "/api/engine/autopilot/test-email": {
    post: operations["post_test_engine_opportunity_email_api_engine_autopilot_test_email_post"];
  };
  "/api/engine/backtest/portfolio": {
    post: operations["run_engine_portfolio_backtest_api_engine_backtest_portfolio_post"];
  };
  "/api/engine/compile": {
    post: operations["compile_engine_source_api_engine_compile_post"];
  };
  "/api/engine/copilot/deploy-shadow": {
    post: operations["post_deploy_copilot_strategy_to_shadow_api_engine_copilot_deploy_shadow_post"];
  };
  "/api/engine/copilot/presets": {
    get: operations["get_engine_copilot_presets_api_engine_copilot_presets_get"];
  };
  "/api/engine/copilot/synthesize": {
    post: operations["post_synthesize_engine_copilot_strategy_api_engine_copilot_synthesize_post"];
  };
  "/api/engine/deployments": {
    get: operations["get_engine_deployments_api_engine_deployments_get"];
    post: operations["post_engine_deployment_api_engine_deployments_post"];
  };
  "/api/engine/deployments/deviation-audit": {
    get: operations["get_engine_deviation_and_ownership_audit_api_engine_deployments_deviation_audit_get"];
  };
  "/api/engine/deployments/{deployment_id}": {
    patch: operations["patch_engine_deployment_api_engine_deployments__deployment_id__patch"];
  };
  "/api/engine/deployments/{deployment_id}/replay-parity": {
    post: operations["post_engine_deployment_replay_parity_api_engine_deployments__deployment_id__replay_parity_post"];
  };
  "/api/engine/deployments/{deployment_id}/step": {
    post: operations["post_step_engine_deployment_api_engine_deployments__deployment_id__step_post"];
  };
  "/api/engine/deployments/{deployment_id}/virtual-account": {
    get: operations["get_engine_virtual_account_api_engine_deployments__deployment_id__virtual_account_get"];
  };
  "/api/engine/dsl/evaluate": {
    post: operations["evaluate_dsl_live_api_engine_dsl_evaluate_post"];
  };
  "/api/engine/dsl/spec": {
    get: operations["get_dsl_spec_api_engine_dsl_spec_get"];
  };
  "/api/engine/evolution/run": {
    post: operations["run_engine_strategy_evolution_api_engine_evolution_run_post"];
  };
  "/api/engine/factors/catalog": {
    get: operations["get_engine_factors_catalog_api_engine_factors_catalog_get"];
  };
  "/api/engine/factors/evaluate": {
    post: operations["post_evaluate_engine_factors_api_engine_factors_evaluate_post"];
  };
  "/api/engine/factors/studies": {
    get: operations["get_saved_engine_factor_studies_api_engine_factors_studies_get"];
    post: operations["post_save_engine_factor_study_api_engine_factors_studies_post"];
  };
  "/api/engine/factors/studies/{study_id}": {
    delete: operations["delete_engine_factor_study_api_engine_factors_studies__study_id__delete"];
  };
  "/api/engine/formal-signals": {
    get: operations["get_engine_formal_signals_api_engine_formal_signals_get"];
  };
  "/api/engine/indicators/preview": {
    post: operations["preview_indicator_v2_api_engine_indicators_preview_post"];
  };
  "/api/engine/library": {
    get: operations["get_engine_library_api_engine_library_get"];
  };
  "/api/engine/library/{kind}/{template_id}": {
    get: operations["get_engine_library_item_api_engine_library__kind___template_id__get"];
  };
  "/api/engine/patterns": {
    get: operations["get_patterns_api_engine_patterns_get"];
  };
  "/api/engine/patterns/scan": {
    post: operations["scan_patterns_api_engine_patterns_scan_post"];
  };
  "/api/engine/portfolio/backtest": {
    post: operations["run_engine_portfolio_backtest_api_engine_portfolio_backtest_post"];
  };
  "/api/engine/portfolio/target-preview": {
    post: operations["post_engine_portfolio_target_preview_api_engine_portfolio_target_preview_post"];
  };
  "/api/engine/portfolio/templates": {
    get: operations["get_engine_orthogonal_portfolio_templates_api_engine_portfolio_templates_get"];
  };
  "/api/engine/portfolio/validate-matrix": {
    post: operations["post_engine_validate_orthogonal_matrix_api_engine_portfolio_validate_matrix_post"];
  };
  "/api/engine/quant-analysis/radar": {
    get: operations["get_engine_quant_analysis_radar_api_engine_quant_analysis_radar_get"];
  };
  "/api/engine/quant-analysis/{symbol}": {
    get: operations["get_engine_symbol_quant_analysis_api_engine_quant_analysis__symbol__get"];
  };
  "/api/engine/quant-analysis/{symbol}/launch-shadow": {
    post: operations["post_launch_quant_analysis_to_shadow_api_engine_quant_analysis__symbol__launch_shadow_post"];
  };
  "/api/engine/research/trials": {
    get: operations["get_engine_research_trials_api_engine_research_trials_get"];
  };
  "/api/engine/shadow-arena/audit-log": {
    get: operations["get_engine_shadow_arena_audit_log_api_engine_shadow_arena_audit_log_get"];
  };
  "/api/engine/shadow-arena/governance-cycle": {
    post: operations["post_engine_shadow_arena_governance_cycle_api_engine_shadow_arena_governance_cycle_post"];
  };
  "/api/engine/signals/backtest": {
    post: operations["backtest_engine_signal_api_engine_signals_backtest_post"];
  };
  "/api/engine/signals/catalog": {
    get: operations["get_engine_signals_catalog_api_engine_signals_catalog_get"];
  };
  "/api/engine/signals/optimize": {
    post: operations["optimize_engine_signal_api_engine_signals_optimize_post"];
  };
  "/api/engine/signals/scan": {
    post: operations["scan_engine_signals_api_engine_signals_scan_post"];
  };
  "/api/engine/signals/{signal_id}/config": {
    put: operations["update_engine_signal_config_api_engine_signals__signal_id__config_put"];
    delete: operations["reset_engine_signal_config_api_engine_signals__signal_id__config_delete"];
  };
  "/api/engine/signals/{signal_id}/markers": {
    get: operations["get_engine_signal_markers_api_engine_signals__signal_id__markers_get"];
  };
  "/api/engine/sources": {
    get: operations["list_engine_sources_api_engine_sources_get"];
    post: operations["create_engine_source_api_engine_sources_post"];
  };
  "/api/engine/sources/{source_id}": {
    put: operations["update_engine_source_api_engine_sources__source_id__put"];
    delete: operations["delete_engine_source_api_engine_sources__source_id__delete"];
  };
  "/api/engine/subscriptions": {
    get: operations["get_engine_subscriptions_api_engine_subscriptions_get"];
    post: operations["post_engine_subscription_api_engine_subscriptions_post"];
  };
  "/api/engine/subscriptions/{sub_id}": {
    delete: operations["remove_engine_subscription_api_engine_subscriptions__sub_id__delete"];
    patch: operations["patch_engine_subscription_api_engine_subscriptions__sub_id__patch"];
  };
  "/api/engine/subscriptions/{sub_id}/test": {
    post: operations["test_engine_subscription_api_engine_subscriptions__sub_id__test_post"];
  };
  "/api/engine/subscriptions/{sub_id}/triggers": {
    get: operations["get_engine_subscription_triggers_api_engine_subscriptions__sub_id__triggers_get"];
  };
  "/api/engine/universes": {
    get: operations["get_engine_universes_api_engine_universes_get"];
  };
  "/api/engine/versions": {
    get: operations["list_engine_strategy_versions_api_engine_versions_get"];
    post: operations["freeze_engine_strategy_version_api_engine_versions_post"];
  };
  "/api/engine/versions/{version_id}": {
    get: operations["get_engine_strategy_version_api_engine_versions__version_id__get"];
    patch: operations["patch_engine_strategy_version_api_engine_versions__version_id__patch"];
  };
  "/api/intelligence/analyze-event": {
    post: operations["intelligence_analyze_event_api_intelligence_analyze_event_post"];
  };
  "/api/intelligence/anomalies": {
    get: operations["intelligence_anomaly_radar_api_intelligence_anomalies_get"];
  };
  "/api/intelligence/candidate-factors": {
    get: operations["intelligence_candidate_factors_api_intelligence_candidate_factors_get"];
  };
  "/api/intelligence/company-events/{symbol}": {
    get: operations["intelligence_company_events_api_intelligence_company_events__symbol__get"];
  };
  "/api/intelligence/data-catalog": {
    get: operations["intelligence_data_catalog_api_intelligence_data_catalog_get"];
  };
  "/api/intelligence/industry-kpis": {
    get: operations["intelligence_industry_kpis_api_intelligence_industry_kpis_get"];
  };
  "/api/intelligence/news": {
    get: operations["intelligence_market_news_api_intelligence_news_get"];
  };
  "/api/intelligence/rotation": {
    get: operations["intelligence_theme_rotation_api_intelligence_rotation_get"];
  };
  "/api/intelligence/short-otc/{symbol}": {
    get: operations["intelligence_short_otc_api_intelligence_short_otc__symbol__get"];
  };
  "/api/intelligence/themes": {
    get: operations["intelligence_themes_api_intelligence_themes_get"];
  };
  "/api/internal/cron/tick": {
    post: operations["run_internal_cron_tick_api_internal_cron_tick_post"];
  };
  "/api/jobs": {
    get: operations["list_local_research_jobs_api_jobs_get"];
    post: operations["submit_local_research_job_api_jobs_post"];
  };
  "/api/jobs/universe-scans": {
    get: operations["list_universe_scans_api_jobs_universe_scans_get"];
    post: operations["create_universe_scan_api_jobs_universe_scans_post"];
  };
  "/api/jobs/universe-scans/{run_id}": {
    get: operations["get_universe_scan_api_jobs_universe_scans__run_id__get"];
  };
  "/api/jobs/universe-scans/{run_id}/cancel": {
    post: operations["cancel_universe_scan_api_jobs_universe_scans__run_id__cancel_post"];
  };
  "/api/jobs/universe-scans/{run_id}/retry": {
    post: operations["retry_universe_scan_api_jobs_universe_scans__run_id__retry_post"];
  };
  "/api/jobs/{job_id}": {
    get: operations["get_local_research_job_api_jobs__job_id__get"];
  };
  "/api/jobs/{job_id}/cancel": {
    post: operations["cancel_local_research_job_api_jobs__job_id__cancel_post"];
  };
  "/api/market/bars/{symbol}": {
    get: operations["get_bars_api_market_bars__symbol__get"];
  };
  "/api/market/cn/convertible-bonds": {
    get: operations["get_cn_convertible_bonds_api_market_cn_convertible_bonds_get"];
  };
  "/api/market/cn/dragon-tiger": {
    get: operations["get_cn_dragon_tiger_api_market_cn_dragon_tiger_get"];
  };
  "/api/market/cn/futures": {
    get: operations["get_cn_futures_snapshot_api_market_cn_futures_get"];
  };
  "/api/market/cn/investor-qa/{symbol}": {
    get: operations["get_cn_investor_qa_api_market_cn_investor_qa__symbol__get"];
  };
  "/api/market/cn/limit-board": {
    get: operations["get_cn_limit_board_api_market_cn_limit_board_get"];
  };
  "/api/market/data-quality/{symbol}": {
    get: operations["get_symbol_data_quality_api_market_data_quality__symbol__get"];
  };
  "/api/market/datasets/export": {
    get: operations["export_market_dataset_api_market_datasets_export_get"];
  };
  "/api/market/datasets/import": {
    post: operations["import_market_dataset_api_market_datasets_import_post"];
  };
  "/api/market/fundamentals/{symbol}": {
    get: operations["get_fundamentals_api_market_fundamentals__symbol__get"];
  };
  "/api/market/fx-rates": {
    get: operations["get_market_fx_rates_api_market_fx_rates_get"];
  };
  "/api/market/guards/{symbol}": {
    get: operations["get_symbol_guards_api_market_guards__symbol__get"];
  };
  "/api/market/macro": {
    get: operations["get_macro_rates_api_market_macro_get"];
  };
  "/api/market/macro-calendar": {
    get: operations["get_us_macro_calendar_api_market_macro_calendar_get"];
  };
  "/api/market/macro/bls": {
    get: operations["get_bls_macro_snapshot_api_market_macro_bls_get"];
  };
  "/api/market/macro/eia-energy": {
    get: operations["get_eia_energy_snapshot_api_market_macro_eia_energy_get"];
  };
  "/api/market/macro/global-rates": {
    get: operations["get_global_central_bank_rates_api_market_macro_global_rates_get"];
  };
  "/api/market/options/{symbol}": {
    get: operations["get_symbol_options_wall_api_market_options__symbol__get"];
  };
  "/api/market/overview": {
    get: operations["get_market_overview_api_market_overview_get"];
  };
  "/api/market/po3-levels/{symbol}": {
    get: operations["get_symbol_po3_levels_api_market_po3_levels__symbol__get"];
  };
  "/api/market/providers/catalog": {
    get: operations["get_market_providers_catalog_api_market_providers_catalog_get"];
  };
  "/api/market/quote/{symbol}": {
    get: operations["get_quote_api_market_quote__symbol__get"];
  };
  "/api/market/quotes": {
    get: operations["get_batch_quotes_api_market_quotes_get"];
  };
  "/api/market/regime": {
    get: operations["get_market_regime_api_market_regime_get"];
  };
  "/api/market/sec/holdings-13f/{cik}": {
    get: operations["get_sec_holdings_13f_api_market_sec_holdings_13f__cik__get"];
  };
  "/api/market/sec/insider-trades/{symbol}": {
    get: operations["get_sec_insider_trades_api_market_sec_insider_trades__symbol__get"];
  };
  "/api/market/sectors": {
    get: operations["get_sector_heatmap_api_market_sectors_get"];
  };
  "/api/market/short-volume/{symbol}": {
    get: operations["get_finra_short_volume_api_market_short_volume__symbol__get"];
  };
  "/api/market/snapshots/{symbol}": {
    get: operations["get_market_snapshot_api_market_snapshots__symbol__get"];
  };
  "/api/market/sr-anchors/{symbol}": {
    get: operations["get_symbol_sr_anchors_api_market_sr_anchors__symbol__get"];
  };
  "/api/market/status": {
    get: operations["get_data_health_api_market_status_get"];
  };
  "/api/market/stream": {
    get: operations["stream_market_quotes_api_market_stream_get"];
  };
  "/api/market/sync": {
    post: operations["trigger_market_incremental_sync_api_market_sync_post"];
  };
  "/api/market/temperature": {
    get: operations["get_market_temperature_api_market_temperature_get"];
  };
  "/api/market/tw/quote/{code}": {
    get: operations["get_tw_stock_quote_api_market_tw_quote__code__get"];
  };
  "/api/market/vix-term-structure": {
    get: operations["get_vix_term_structure_api_market_vix_term_structure_get"];
  };
  "/api/monitor/deliveries": {
    get: operations["api_list_unified_deliveries_api_monitor_deliveries_get"];
  };
  "/api/monitor/events": {
    get: operations["api_list_monitor_events_api_monitor_events_get"];
  };
  "/api/monitor/notify/test": {
    post: operations["api_test_unified_notification_api_monitor_notify_test_post"];
  };
  "/api/monitor/scan": {
    post: operations["api_trigger_monitor_scan_api_monitor_scan_post"];
  };
  "/api/monitor/status": {
    get: operations["api_get_system_reliability_status_api_monitor_status_get"];
  };
  "/api/orderflow/{symbol}": {
    get: operations["get_symbol_orderflow_api_orderflow__symbol__get"];
  };
  "/api/predictions/ablation": {
    get: operations["get_orderflow_ml_ablation_api_predictions_ablation_get"];
  };
  "/api/predictions/radar": {
    get: operations["get_predictions_radar_api_predictions_radar_get"];
  };
  "/api/predictions/train": {
    post: operations["trigger_predictions_training_api_predictions_train_post"];
  };
  "/api/predictions/{symbol}": {
    get: operations["get_symbol_prediction_api_predictions__symbol__get"];
  };
  "/api/reports/daily": {
    get: operations["api_list_daily_reports_api_reports_daily_get"];
  };
  "/api/reports/daily/deliveries": {
    get: operations["api_list_daily_deliveries_api_reports_daily_deliveries_get"];
  };
  "/api/reports/daily/generate": {
    post: operations["api_generate_daily_report_api_reports_daily_generate_post"];
  };
  "/api/reports/daily/test-send": {
    post: operations["api_test_send_daily_report_api_reports_daily_test_send_post"];
  };
  "/api/reports/daily/{date_str}": {
    get: operations["api_get_daily_report_api_reports_daily__date_str__get"];
  };
  "/api/reports/daily/{date_str}/send": {
    post: operations["api_send_daily_report_api_reports_daily__date_str__send_post"];
  };
  "/api/research/{symbol}": {
    get: operations["get_research_brief_api_research__symbol__get"];
  };
  "/api/research/{symbol}/stress-test": {
    post: operations["post_research_stress_test_api_research__symbol__stress_test_post"];
  };
  "/api/scoring/custom-evaluate": {
    post: operations["custom_evaluate_api_scoring_custom_evaluate_post"];
  };
  "/api/scoring/evaluate/{symbol}": {
    get: operations["evaluate_symbol_api_scoring_evaluate__symbol__get"];
  };
  "/api/scoring/history/{symbol}": {
    get: operations["get_score_history_api_scoring_history__symbol__get"];
  };
  "/api/screener/scan": {
    post: operations["scan_stocks_api_screener_scan_post"];
  };
  "/api/screener/universe": {
    get: operations["get_universe_api_screener_universe_get"];
  };
  "/api/search": {
    get: operations["search_securities_api_search_get"];
  };
  "/api/securities/coverage": {
    get: operations["securities_coverage_api_securities_coverage_get"];
  };
  "/api/securities/search": {
    get: operations["search_securities_api_securities_search_get"];
  };
  "/api/settings": {
    get: operations["list_scoped_settings_api_settings_get"];
  };
  "/api/settings/config": {
    get: operations["get_app_config_api_settings_config_get"];
    post: operations["update_app_config_api_settings_config_post"];
  };
  "/api/settings/connections": {
    get: operations["get_service_connections_api_settings_connections_get"];
  };
  "/api/settings/connections/{provider}": {
    put: operations["put_service_connection_api_settings_connections__provider__put"];
    delete: operations["clear_service_connection_api_settings_connections__provider__delete"];
  };
  "/api/settings/connections/{provider}/test": {
    post: operations["run_service_connection_test_api_settings_connections__provider__test_post"];
  };
  "/api/settings/diagnostics/export": {
    get: operations["export_redacted_diagnostics_api_settings_diagnostics_export_get"];
  };
  "/api/settings/health": {
    get: operations["get_system_health_api_settings_health_get"];
  };
  "/api/settings/llm": {
    get: operations["get_llm_settings_api_settings_llm_get"];
    post: operations["update_llm_settings_api_settings_llm_post"];
  };
  "/api/settings/llm/test": {
    post: operations["test_llm_connection_api_settings_llm_test_post"];
  };
  "/api/settings/quota": {
    get: operations["get_service_quota_api_settings_quota_get"];
  };
  "/api/settings/reachability": {
    get: operations["get_reachability_probe_api_settings_reachability_get"];
  };
  "/api/settings/report": {
    get: operations["get_daily_report_settings_api_settings_report_get"];
    put: operations["update_daily_report_settings_api_settings_report_put"];
  };
  "/api/settings/webhook": {
    get: operations["get_webhook_settings_api_settings_webhook_get"];
    post: operations["update_webhook_settings_api_settings_webhook_post"];
  };
  "/api/settings/webhook/test": {
    post: operations["test_webhook_push_api_settings_webhook_test_post"];
  };
  "/api/settings/{key}": {
    put: operations["upsert_scoped_setting_api_settings__key__put"];
  };
  "/api/signals/active": {
    get: operations["get_active_signals_api_signals_active_get"];
  };
  "/api/signals/calibration": {
    get: operations["api_get_signal_calibration_api_signals_calibration_get"];
  };
  "/api/signals/confirm-order": {
    post: operations["confirm_order_api_signals_confirm_order_post"];
  };
  "/api/signals/daily-brief": {
    get: operations["get_daily_brief_api_signals_daily_brief_get"];
  };
  "/api/signals/generate-plan/{symbol}": {
    post: operations["generate_trade_plan_api_signals_generate_plan__symbol__post"];
  };
  "/api/signals/ledger": {
    get: operations["api_get_signal_ledger_api_signals_ledger_get"];
  };
  "/api/signals/ledger/backfill": {
    post: operations["api_backfill_signal_ledger_api_signals_ledger_backfill_post"];
  };
  "/api/signals/portfolio": {
    get: operations["get_portfolio_api_signals_portfolio_get"];
  };
  "/api/signals/webhook/events": {
    get: operations["api_list_webhook_events_api_signals_webhook_events_get"];
  };
  "/api/signals/webhook/secret": {
    post: operations["api_save_webhook_secret_api_signals_webhook_secret_post"];
  };
  "/api/signals/webhook/test": {
    post: operations["api_simulate_tradingview_webhook_api_signals_webhook_test_post"];
  };
  "/api/signals/webhook/tradingview": {
    post: operations["api_ingest_tradingview_webhook_api_signals_webhook_tradingview_post"];
  };
  "/api/signals/weekly-digest": {
    get: operations["api_get_weekly_digest_api_signals_weekly_digest_get"];
  };
  "/api/signals/weekly-digest/push": {
    post: operations["api_push_weekly_digest_api_signals_weekly_digest_push_post"];
  };
  "/api/strategy-lab/arena/run": {
    post: operations["api_run_8_family_arena_api_strategy_lab_arena_run_post"];
  };
  "/api/strategy-lab/core-arena/run": {
    post: operations["api_run_6_core_family_arena_api_strategy_lab_core_arena_run_post"];
  };
  "/api/strategy-lab/drift/check": {
    post: operations["api_trigger_drift_check_api_strategy_lab_drift_check_post"];
  };
  "/api/strategy-lab/experiments": {
    get: operations["api_list_experiments_api_strategy_lab_experiments_get"];
  };
  "/api/strategy-lab/experiments/{experiment_id}": {
    delete: operations["api_delete_experiment_forbidden_api_strategy_lab_experiments__experiment_id__delete"];
  };
  "/api/strategy-lab/factors": {
    get: operations["api_list_causal_factors_api_strategy_lab_factors_get"];
  };
  "/api/strategy-lab/factors/evaluate": {
    post: operations["api_evaluate_causal_factors_api_strategy_lab_factors_evaluate_post"];
  };
  "/api/strategy-lab/families": {
    get: operations["api_list_strategy_families_api_strategy_lab_families_get"];
  };
  "/api/strategy-lab/horizon-compare": {
    post: operations["api_compare_holding_horizons_api_strategy_lab_horizon_compare_post"];
  };
  "/api/strategy-lab/overview": {
    get: operations["api_strategy_lab_overview_api_strategy_lab_overview_get"];
  };
  "/api/strategy-lab/rd/evaluate-expression": {
    post: operations["api_rd_evaluate_expression_api_strategy_lab_rd_evaluate_expression_post"];
  };
  "/api/strategy-lab/rd/hypotheses/{hypothesis_id}": {
    delete: operations["api_forbid_delete_rd_archive_api_strategy_lab_rd_hypotheses__hypothesis_id__delete"];
  };
  "/api/strategy-lab/rd/overview": {
    get: operations["api_rd_overview_api_strategy_lab_rd_overview_get"];
  };
  "/api/strategy-lab/rd/run": {
    post: operations["api_rd_run_discovery_api_strategy_lab_rd_run_post"];
  };
  "/api/strategy-lab/rd/sandbox-spec": {
    get: operations["api_rd_sandbox_spec_api_strategy_lab_rd_sandbox_spec_get"];
  };
  "/api/strategy-lab/rd/sessions/{session_id}": {
    delete: operations["api_forbid_delete_rd_archive_api_strategy_lab_rd_sessions__session_id__delete"];
  };
  "/api/strategy-lab/timeframe-compare": {
    post: operations["api_compare_timeframes_api_strategy_lab_timeframe_compare_post"];
  };
  "/api/strategy-lab/validations": {
    get: operations["api_list_validation_reports_api_strategy_lab_validations_get"];
  };
  "/api/strategy-lab/validations/{report_id}": {
    get: operations["api_get_validation_report_api_strategy_lab_validations__report_id__get"];
  };
  "/api/strategy-lab/verify": {
    post: operations["api_run_12_stage_verification_api_strategy_lab_verify_post"];
  };
  "/api/strategy-lab/versions": {
    get: operations["api_list_strategy_versions_api_strategy_lab_versions_get"];
    post: operations["api_register_strategy_version_api_strategy_lab_versions_post"];
  };
  "/api/strategy-lab/versions/{version_id}/approve-live": {
    post: operations["api_approve_version_live_api_strategy_lab_versions__version_id__approve_live_post"];
  };
  "/api/strategy-lab/versions/{version_id}/promote-shadow": {
    post: operations["api_promote_version_shadow_api_strategy_lab_versions__version_id__promote_shadow_post"];
  };
  "/api/strategy-lab/versions/{version_id}/retire": {
    post: operations["api_retire_version_api_strategy_lab_versions__version_id__retire_post"];
  };
  "/api/trading/accounts": {
    get: operations["api_list_accounts_api_trading_accounts_get"];
    post: operations["api_create_account_api_trading_accounts_post"];
  };
  "/api/trading/accounts/manual": {
    post: operations["api_create_manual_account_api_trading_accounts_manual_post"];
  };
  "/api/trading/accounts/{account_id}": {
    delete: operations["api_delete_account_api_trading_accounts__account_id__delete"];
    patch: operations["api_update_account_api_trading_accounts__account_id__patch"];
  };
  "/api/trading/accounts/{account_id}/import-csv": {
    post: operations["api_import_manual_csv_api_trading_accounts__account_id__import_csv_post"];
  };
  "/api/trading/accounts/{account_id}/reconcile": {
    get: operations["api_reconcile_manual_account_get_api_trading_accounts__account_id__reconcile_get"];
    post: operations["api_reconcile_account_orders_api_trading_accounts__account_id__reconcile_post"];
  };
  "/api/trading/accounts/{account_id}/sync": {
    post: operations["api_sync_account_api_trading_accounts__account_id__sync_post"];
  };
  "/api/trading/accounts/{account_id}/test": {
    post: operations["api_test_account_api_trading_accounts__account_id__test_post"];
  };
  "/api/trading/approvals": {
    get: operations["api_list_strategy_approvals_api_trading_approvals_get"];
    post: operations["api_create_strategy_approval_api_trading_approvals_post"];
  };
  "/api/trading/approvals/{approval_id}/revoke": {
    post: operations["api_revoke_strategy_approval_api_trading_approvals__approval_id__revoke_post"];
  };
  "/api/trading/bots": {
    get: operations["api_list_trading_bots_api_trading_bots_get"];
    post: operations["api_create_trading_bot_api_trading_bots_post"];
  };
  "/api/trading/bots/run-all": {
    post: operations["api_run_all_trading_bots_api_trading_bots_run_all_post"];
  };
  "/api/trading/bots/{bot_id}": {
    get: operations["api_get_trading_bot_api_trading_bots__bot_id__get"];
    delete: operations["api_delete_trading_bot_api_trading_bots__bot_id__delete"];
    patch: operations["api_update_trading_bot_api_trading_bots__bot_id__patch"];
  };
  "/api/trading/bots/{bot_id}/run": {
    post: operations["api_run_trading_bot_api_trading_bots__bot_id__run_post"];
  };
  "/api/trading/journal": {
    get: operations["api_get_trade_journal_api_trading_journal_get"];
  };
  "/api/trading/journal/notes": {
    post: operations["api_post_journal_note_api_trading_journal_notes_post"];
  };
  "/api/trading/journal/notes/{order_id}": {
    patch: operations["api_patch_journal_note_api_trading_journal_notes__order_id__patch"];
  };
  "/api/trading/journal/review": {
    post: operations["api_generate_journal_review_api_trading_journal_review_post"];
  };
  "/api/trading/kill-switch": {
    post: operations["api_kill_switch_api_trading_kill_switch_post"];
  };
  "/api/trading/laws/evaluate": {
    post: operations["api_evaluate_trade_laws_api_trading_laws_evaluate_post"];
  };
  "/api/trading/orders": {
    get: operations["api_list_orders_api_trading_orders_get"];
  };
  "/api/trading/orders/intent": {
    post: operations["api_submit_order_intent_api_trading_orders_intent_post"];
  };
  "/api/trading/orders/reconcile": {
    post: operations["api_reconcile_orders_api_trading_orders_reconcile_post"];
  };
  "/api/trading/orders/{order_id}/cancel": {
    post: operations["api_cancel_order_api_trading_orders__order_id__cancel_post"];
  };
  "/api/trading/orders/{order_id}/confirm": {
    post: operations["api_confirm_order_api_trading_orders__order_id__confirm_post"];
  };
  "/api/trading/portfolio/diagnostics": {
    get: operations["api_portfolio_diagnostics_api_trading_portfolio_diagnostics_get"];
    post: operations["api_custom_portfolio_diagnostics_api_trading_portfolio_diagnostics_post"];
  };
  "/api/trading/portfolio/overview": {
    get: operations["api_portfolio_overview_api_trading_portfolio_overview_get"];
  };
  "/api/trading/protections/status": {
    get: operations["api_protections_status_api_trading_protections_status_get"];
  };
  "/api/trading/risk-policy": {
    get: operations["api_get_risk_policy_api_trading_risk_policy_get"];
    post: operations["api_update_risk_policy_api_trading_risk_policy_post"];
  };
  "/api/trading/shadow/sessions": {
    get: operations["api_list_shadow_sessions_api_trading_shadow_sessions_get"];
    post: operations["api_create_shadow_session_api_trading_shadow_sessions_post"];
  };
  "/api/trading/shadow/sessions/step-all": {
    post: operations["api_step_all_shadow_sessions_api_trading_shadow_sessions_step_all_post"];
  };
  "/api/trading/shadow/sessions/{session_id}": {
    get: operations["api_get_shadow_session_api_trading_shadow_sessions__session_id__get"];
    delete: operations["api_delete_shadow_session_api_trading_shadow_sessions__session_id__delete"];
    patch: operations["api_update_shadow_session_api_trading_shadow_sessions__session_id__patch"];
  };
  "/api/trading/shadow/sessions/{session_id}/step": {
    post: operations["api_step_shadow_session_api_trading_shadow_sessions__session_id__step_post"];
  };
  "/api/trading/strategy-positions": {
    get: operations["api_list_strategy_positions_api_trading_strategy_positions_get"];
  };
  "/api/trading/unlock-live": {
    post: operations["api_unlock_live_api_trading_unlock_live_post"];
  };
  "/api/trading/veto/evaluate": {
    post: operations["api_evaluate_trade_veto_api_trading_veto_evaluate_post"];
  };
  "/api/trend/alerts": {
    get: operations["get_trend_alerts_api_trend_alerts_get"];
  };
  "/api/trend/alerts/mark-read": {
    post: operations["mark_alerts_read_api_trend_alerts_mark_read_post"];
  };
  "/api/trend/analyze/{symbol}": {
    get: operations["get_symbol_trend_analysis_api_trend_analyze__symbol__get"];
  };
  "/api/trend/scorecard": {
    get: operations["list_scorecard_judgments_api_trend_scorecard_get"];
  };
  "/api/trend/scorecard/evaluate": {
    post: operations["evaluate_scorecard_judgments_api_trend_scorecard_evaluate_post"];
  };
  "/api/trend/scorecard/freeze": {
    post: operations["freeze_scorecard_judgment_api_trend_scorecard_freeze_post"];
  };
  "/api/trend/scorecard/{judgment_id}": {
    get: operations["get_scorecard_judgment_detail_api_trend_scorecard__judgment_id__get"];
  };
  "/api/trend/timeframes/{symbol}": {
    get: operations["get_symbol_timeframes_api_trend_timeframes__symbol__get"];
  };
  "/api/trend/watchlist/scan": {
    post: operations["trigger_watchlist_delta_scan_api_trend_watchlist_scan_post"];
  };
  "/api/trend/watchlist/summary": {
    get: operations["get_watchlist_trend_summary_api_trend_watchlist_summary_get"];
  };
  "/api/trend/{symbol}/pine": {
    get: operations["get_symbol_pine_script_api_trend__symbol__pine_get"];
  };
  "/api/v2/ai/privacy-status": {
    get: operations["get_v2_ai_privacy_status_api_v2_ai_privacy_status_get"];
  };
  "/api/v2/analytics/attribution/fama-macbeth": {
    post: operations["fama_macbeth_api_v2_analytics_attribution_fama_macbeth_post"];
  };
  "/api/v2/analytics/breadth": {
    post: operations["breadth_analytics_api_v2_analytics_breadth_post"];
  };
  "/api/v2/analytics/risk": {
    post: operations["risk_analytics_api_v2_analytics_risk_post"];
  };
  "/api/v2/data-health": {
    get: operations["get_data_health_api_v2_data_health_get"];
  };
  "/api/v2/data-health/summary": {
    get: operations["get_data_health_summary_api_v2_data_health_summary_get"];
  };
  "/api/v2/data-manager/backfill": {
    post: operations["enqueue_data_backfill_api_v2_data_manager_backfill_post"];
  };
  "/api/v2/data-manager/overview": {
    get: operations["get_data_manager_overview_api_v2_data_manager_overview_get"];
  };
  "/api/v2/hypotheses": {
    get: operations["list_v2_hypotheses_api_v2_hypotheses_get"];
    post: operations["create_v2_hypothesis_api_v2_hypotheses_post"];
  };
  "/api/v2/hypotheses/{hypothesis_id}": {
    patch: operations["patch_v2_hypothesis_api_v2_hypotheses__hypothesis_id__patch"];
  };
  "/api/v2/hypotheses/{hypothesis_id}/postmortem": {
    post: operations["upsert_v2_hypothesis_postmortem_api_v2_hypotheses__hypothesis_id__postmortem_post"];
  };
  "/api/v2/jobs": {
    get: operations["list_v2_jobs_api_v2_jobs_get"];
  };
  "/api/v2/jobs/{job_id}/cancel": {
    post: operations["cancel_v2_job_api_v2_jobs__job_id__cancel_post"];
  };
  "/api/v2/market/discovery": {
    get: operations["get_market_discovery_api_v2_market_discovery_get"];
  };
  "/api/v2/portfolio/allocate": {
    post: operations["allocate_v2_portfolio_api_v2_portfolio_allocate_post"];
  };
  "/api/v2/portfolio/backup/create": {
    post: operations["create_v2_portfolio_backup_api_v2_portfolio_backup_create_post"];
  };
  "/api/v2/portfolio/backup/restore-dry-run": {
    post: operations["restore_v2_portfolio_dry_run_api_v2_portfolio_backup_restore_dry_run_post"];
  };
  "/api/v2/portfolio/backups": {
    get: operations["list_v2_portfolio_backups_api_v2_portfolio_backups_get"];
  };
  "/api/v2/portfolio/books": {
    get: operations["get_v2_portfolio_books_api_v2_portfolio_books_get"];
  };
  "/api/v2/portfolio/books/manual/import-csv": {
    post: operations["import_v2_manual_csv_api_v2_portfolio_books_manual_import_csv_post"];
  };
  "/api/v2/portfolio/books/{book_type}": {
    get: operations["get_v2_portfolio_book_detail_api_v2_portfolio_books__book_type__get"];
  };
  "/api/v2/portfolio/journal": {
    get: operations["get_v2_portfolio_journal_api_v2_portfolio_journal_get"];
  };
  "/api/v2/portfolio/journal/{entry_id}/note": {
    patch: operations["patch_v2_portfolio_journal_note_api_v2_portfolio_journal__entry_id__note_patch"];
  };
  "/api/v2/research/factors/alpha-catalog": {
    post: operations["alpha_catalog_api_v2_research_factors_alpha_catalog_post"];
  };
  "/api/v2/research/financial-quality/dupont": {
    post: operations["financial_quality_api_v2_research_financial_quality_dupont_post"];
  };
  "/api/v2/research/sql/catalog": {
    get: operations["sql_catalog_api_v2_research_sql_catalog_get"];
  };
  "/api/v2/research/sql/query": {
    post: operations["sql_query_api_v2_research_sql_query_post"];
  };
  "/api/v2/research/{symbol}": {
    get: operations["get_v2_security_research_api_v2_research__symbol__get"];
  };
  "/api/v2/search": {
    get: operations["search_v2_local_api_v2_search_get"];
  };
  "/api/v2/strategies/backtest": {
    post: operations["run_v2_causal_backtest_api_v2_strategies_backtest_post"];
  };
  "/api/v2/strategies/compare": {
    post: operations["compare_strategies_api_v2_strategies_compare_post"];
  };
  "/api/v2/strategies/comparison-registry": {
    get: operations["get_comparison_registry_api_v2_strategies_comparison_registry_get"];
  };
  "/api/v2/strategies/factor-lab/evaluate": {
    post: operations["evaluate_v2_factor_lab_api_v2_strategies_factor_lab_evaluate_post"];
  };
  "/api/v2/strategies/mortality": {
    get: operations["get_strategy_mortality_log_api_v2_strategies_mortality_get"];
  };
  "/api/v2/strategies/mortality/retire": {
    post: operations["retire_v2_strategy_mortality_cascade_api_v2_strategies_mortality_retire_post"];
  };
  "/api/v2/strategies/nl-draft": {
    post: operations["create_v2_nl_strategy_draft_api_v2_strategies_nl_draft_post"];
  };
  "/api/v2/strategies/plateau": {
    post: operations["run_v2_parameter_plateau_api_v2_strategies_plateau_post"];
  };
  "/api/v2/strategies/signals/a09": {
    get: operations["list_v2_a09_opportunities_api_v2_strategies_signals_a09_get"];
  };
  "/api/v2/strategies/signals/emit-a09": {
    post: operations["emit_v2_a09_signal_api_v2_strategies_signals_emit_a09_post"];
  };
  "/api/v2/strategies/validate-spec": {
    post: operations["validate_strategy_spec_api_v2_strategies_validate_spec_post"];
  };
  "/api/v2/strategies/verify-12stage": {
    post: operations["verify_v2_strategy_12stage_api_v2_strategies_verify_12stage_post"];
  };
  "/api/v2/strategies/verify-12stage/latest": {
    get: operations["get_latest_v2_12stage_report_api_v2_strategies_verify_12stage_latest_get"];
  };
  "/api/v2/today/brief": {
    get: operations["get_today_brief_api_v2_today_brief_get"];
  };
  "/api/v2/vps/bundle/build": {
    post: operations["build_v2_vps_frozen_bundle_api_v2_vps_bundle_build_post"];
  };
  "/api/v2/vps/status": {
    get: operations["get_v2_vps_status_api_v2_vps_status_get"];
  };
  "/api/v2/vps/workload/admit": {
    post: operations["admit_v2_vps_workload_api_v2_vps_workload_admit_post"];
  };
  "/api/webhooks/resend": {
    post: operations["receive_resend_delivery_webhook_api_webhooks_resend_post"];
  };
  "/api/webhooks/tradingview": {
    post: operations["receive_tradingview_webhook_alias_api_webhooks_tradingview_post"];
  };
  "/api/workbench/bootstrap": {
    get: operations["workbench_bootstrap_api_workbench_bootstrap_get"];
  };
  "/api/workbench/pulse": {
    get: operations["workbench_pulse_api_workbench_pulse_get"];
  };
  "/api/workbench/watchlist": {
    get: operations["workbench_get_watchlist_api_workbench_watchlist_get"];
    put: operations["workbench_replace_watchlist_api_workbench_watchlist_put"];
  };
  "/api/workbench/watchlist/groups": {
    get: operations["workbench_list_watchlist_groups_api_workbench_watchlist_groups_get"];
    post: operations["workbench_create_watchlist_group_api_workbench_watchlist_groups_post"];
  };
  "/api/workbench/watchlist/groups/{group_id}": {
    delete: operations["workbench_delete_watchlist_group_api_workbench_watchlist_groups__group_id__delete"];
  };
  "/api/workbench/watchlist/groups/{group_id}/items": {
    post: operations["workbench_add_symbol_to_group_api_workbench_watchlist_groups__group_id__items_post"];
  };
  "/api/workbench/watchlist/groups/{group_id}/items/{symbol}": {
    delete: operations["workbench_remove_symbol_from_group_api_workbench_watchlist_groups__group_id__items__symbol__delete"];
  };
  "/api/workbench/watchlist/import": {
    post: operations["workbench_import_watchlist_source_api_workbench_watchlist_import_post"];
  };
  "/api/workbench/watchlist/import-catalog": {
    post: operations["workbench_import_watchlist_catalog_api_workbench_watchlist_import_catalog_post"];
  };
  "/api/workbench/watchlist/import/preview": {
    post: operations["workbench_preview_watchlist_import_api_workbench_watchlist_import_preview_post"];
  };
  "/api/workbench/watchlist/import/runs": {
    get: operations["workbench_list_watchlist_import_runs_api_workbench_watchlist_import_runs_get"];
  };
  "/api/workbench/watchlist/import/runs/{run_id}": {
    get: operations["workbench_get_watchlist_import_run_api_workbench_watchlist_import_runs__run_id__get"];
  };
  "/api/workbench/watchlist/items": {
    post: operations["workbench_add_watchlist_item_api_workbench_watchlist_items_post"];
  };
  "/api/workbench/watchlist/items/{symbol}": {
    delete: operations["workbench_remove_watchlist_item_api_workbench_watchlist_items__symbol__delete"];
  };
}

export type Schema<K extends keyof components["schemas"]> = components["schemas"][K];

type JsonResponseOf<Op> = Op extends { responses: infer R }
  ? "200" extends keyof R
    ? R["200"] extends { content: { "application/json": infer J } }
      ? J
      : unknown
    : "201" extends keyof R
      ? R["201"] extends { content: { "application/json": infer J2 } }
        ? J2
        : unknown
      : unknown
  : unknown;

export type ApiJsonResponse<
  P extends keyof paths,
  M extends keyof paths[P],
> = JsonResponseOf<paths[P][M]>;

/**
 * Safely narrow or degrade unknown enum values in UI rendering without throwing (A39).
 * Formal execution callers should still reject `UNKNOWN` explicitly.
 */
export function coerceKnownEnum<const T extends readonly string[]>(
  value: string | null | undefined,
  allowed: T,
  fallback: T[number] | "UNKNOWN" = "UNKNOWN",
): T[number] | "UNKNOWN" {
  if (typeof value === "string" && (allowed as readonly string[]).includes(value)) {
    return value as T[number];
  }
  return fallback;
}

/**
 * Preserve nullable numbers strictly (`null` stays `null`, never coerced to `0` — A39).
 */
export function preserveNullableNumber(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  return null;
}

export class OpenApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: unknown;
  readonly payload: unknown;

  constructor(status: number, code: string, message: string, detail?: unknown, payload?: unknown) {
    super(message);
    this.name = "OpenApiClientError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.payload = payload;
  }
}

export function buildOpenApiPath(
  pathTemplate: string,
  pathParams?: Record<string, string | number>,
  query?: Record<string, string | number | boolean | null | undefined>,
): string {
  let resolved = pathTemplate;
  if (pathParams) {
    for (const [k, v] of Object.entries(pathParams)) {
      resolved = resolved.replace(`{${k}}`, encodeURIComponent(String(v)));
    }
  }
  if (query) {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null) {
        sp.set(k, String(v));
      }
    }
    const qs = sp.toString();
    if (qs) resolved = `${resolved}?${qs}`;
  }
  return resolved;
}

export interface OpenApiRequestOptions {
  baseUrl?: string;
  mapToBffGateway?: boolean;
  pathParams?: Record<string, string | number>;
  query?: Record<string, string | number | boolean | null | undefined>;
  body?: unknown;
  headers?: HeadersInit;
  signal?: AbortSignal;
  fetchImpl?: typeof fetch;
}

export async function openapiFetch<
  P extends keyof paths & string,
  M extends keyof paths[P] & string,
>(
  path: P,
  method: M,
  options: OpenApiRequestOptions = {},
): Promise<ApiJsonResponse<P, M>> {
  const fetchFn = options.fetchImpl ?? fetch;
  const rawPath = buildOpenApiPath(path, options.pathParams, options.query);
  const useBff = options.mapToBffGateway ?? !options.baseUrl;
  const finalUrl = useBff && rawPath.startsWith("/api/")
    ? `/api/qp/${rawPath.slice(5)}`
    : `${(options.baseUrl ?? "").replace(/\/+$/, "")}${rawPath}`;

  const headers = new Headers(options.headers);
  let serializedBody: BodyInit | undefined;
  if (options.body !== undefined) {
    if (!headers.has("content-type")) {
      headers.set("content-type", "application/json");
    }
    serializedBody = JSON.stringify(options.body);
  }

  const resp = await fetchFn(finalUrl, {
    method: method.toUpperCase(),
    headers,
    body: serializedBody,
    cache: "no-store",
    signal: options.signal,
  });

  const contentType = resp.headers.get("content-type") || "";
  const data: unknown = contentType.includes("application/json")
    ? await resp.json()
    : await resp.text();

  if (!resp.ok) {
    const obj = typeof data === "object" && data !== null ? (data as Record<string, unknown>) : {};
    const detail = obj.detail;
    const detailObj =
      typeof detail === "object" && detail !== null ? (detail as Record<string, unknown>) : null;
    const code =
      (typeof obj.code === "string" && obj.code) ||
      (detailObj && typeof detailObj.code === "string" ? detailObj.code : "HTTP_ERROR");
    const msg =
      (detailObj && typeof detailObj.message === "string" && detailObj.message) ||
      (typeof detail === "string" && detail) ||
      `HTTP ${resp.status}`;
    throw new OpenApiClientError(resp.status, code, msg, detail, data);
  }

  return data as ApiJsonResponse<P, M>;
}

export function createQuantPilotOpenApiClient(defaults: Omit<OpenApiRequestOptions, "pathParams" | "query" | "body" | "signal"> = {}) {
  return {
    request<P extends keyof paths & string, M extends keyof paths[P] & string>(
      path: P,
      method: M,
      options: OpenApiRequestOptions = {},
    ): Promise<ApiJsonResponse<P, M>> {
      return openapiFetch(path, method, { ...defaults, ...options });
    },
  };
}
