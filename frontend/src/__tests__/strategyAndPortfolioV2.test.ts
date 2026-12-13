import { describe, expect, it } from "vitest";
import {
  normalizeEquitySeriesPoints,
  prepareMultiSeriesChartData,
} from "@/components/EquityCurveChart";
import {
  buildStrategySpecYaml,
  CANONICAL_FACTOR_OPTIONS,
  classifyPlateauCellTone,
  computeAnnualizedCagrPct,
  formatFactorDecaySummary,
  formatPlateauVerdictZh,
  formatTwelveStageStatusZh,
  formatVerdictMeta,
  isSurvivorshipBiased,
  isVifCollinearityBlocked,
  MORTALITY_REASON_CODE_OPTIONS,
  NL_STRATEGY_PRESETS,
  summarizeTwelveStageBadge,
  toggleCompareSelection,
  toggleFactorSelection,
  VALIDATION_BADGE_LABELS,
  type WorkshopDraft,
} from "@/pages/StrategyPage";
import {
  classifyHeatTier,
  formatInstrumentPrice,
  sortDiscoveryInstruments,
} from "@/pages/MarketPage";
import {
  ALLOCATION_METHOD_OPTIONS,
  buildResearchPlanLinkQuery,
  computeSectorConcentration,
  formatA09ProximityLabel,
  formatA09StageMeta,
  formatAttributionZh,
  formatCurrencyValue,
  formatScorecardWinRate,
} from "@/pages/PortfolioPage";
import {
  buildVpsQuotaProbePayload,
  classifyTier0ProviderStatus,
  classifyVpsStateTone,
  formatBackupSize,
  formatBytesMb,
  formatRestoreGateTitleZh,
  getTier1ProtocolContract,
  sanitizeBackupFilename,
} from "@/pages/SettingsPage";
import {
  ApiV2Error,
  extractRestoreDryRunRejection,
  extractVpsQuotaRejection,
  fetchLatestTwelveStageReport,
  runTwelveStageVerification,
  type V2DiscoveryInstrumentItem,
} from "@/lib/apiV2";

describe("EquityCurveChart — lightweight-charts v5 data preparation", () => {
  it("deduplicates, filters non-finite points, and sorts daily points strictly ascending", () => {
    const out = normalizeEquitySeriesPoints([
      { date: "2026-01-05", value: 103.5 },
      { date: "2026-01-02", value: 100.0 },
      { date: "2026-01-03", value: Number.NaN },
      { date: "2026-01-02", value: 100.4 },
      { date: "2026-01-04", value: 102.1 },
    ]);

    expect(out).toEqual([
      { time: "2026-01-02", value: 100.4 },
      { time: "2026-01-04", value: 102.1 },
      { time: "2026-01-05", value: 103.5 },
    ]);
  });

  it("aligns mixed 1d + 4h series onto UTCTimestamp seconds when intraday timestamps exist", () => {
    const prepared = prepareMultiSeriesChartData(
      [
        { date: "2026-06-01", value: 100.0 },
        { date: "2026-06-02", value: 102.2 },
      ],
      [
        { date: "2026-06-01", value: 100.0 },
        { date: "2026-06-02", value: 101.0 },
      ],
      [
        { date: "2026-06-01T14:00:00Z", value: 100.0 },
        { date: "2026-06-01T18:00:00Z", value: 100.8 },
        { date: "2026-06-02T14:00:00Z", value: 101.5 },
      ],
    );

    expect(prepared.useTimestamps).toBe(true);
    expect(prepared.primary).toHaveLength(2);
    expect(prepared.secondary4h).toHaveLength(3);
    expect(typeof prepared.primary[0].time).toBe("number");
    expect(typeof prepared.secondary4h[0].time).toBe("number");
    expect(Number(prepared.secondary4h[0].time)).toBeLessThan(Number(prepared.secondary4h[1].time));
  });
});

describe("StrategyPage — StrategySpec v2 YAML, compare selection & metrics", () => {
  it("generates valid StrategySpec v2 YAML with zero forbidden cost overrides", () => {
    const draft: WorkshopDraft = {
      strategyId: "A1_TSMOM_EMA_ADX",
      symbol: "SPY",
      tfMode: "1d+4h",
      emaFast: 12,
      emaSlow: 34,
      volRatioMin: 1.2,
      stopLossAtrMult: 2.0,
      takeProfitRMult: 3.0,
      maxHoldingBars: 20,
    };

    const yaml = buildStrategySpecYaml(draft);
    expect(yaml).toContain('api_version: "quantpilot.strategy/v2"');
    expect(yaml).toContain('execution_timing: "NEXT_OPEN"');
    expect(yaml).toContain('cost_profile: "MARKET_REALISTIC"');
    expect(yaml).not.toContain("slippage_bps");
    expect(yaml).not.toContain("commission_bps");
  });

  it("enforces 2..3 selected strategies for aligned side-by-side comparison", () => {
    const keepMin = toggleCompareSelection(["A1", "B1"], "A1");
    expect(keepMin.nextIds).toEqual(["A1", "B1"]);
    expect(keepMin.notice).toBeTruthy();

    const addThird = toggleCompareSelection(["A1", "B1"], "D1");
    expect(addThird.nextIds).toEqual(["A1", "B1", "D1"]);

    const rollFourth = toggleCompareSelection(["A1", "B1", "D1"], "C1");
    expect(rollFourth.nextIds).toEqual(["B1", "D1", "C1"]);
  });

  it("formats retention verdicts and computes honest CAGR only for >= 60 day windows", () => {
    expect(formatVerdictMeta("WATCH").shortLabel).toBe("观察");
    expect(formatVerdictMeta("DEMOTE").shortLabel).toBe("降权");
    expect(formatVerdictMeta("RETIRED").shortLabel).toBe("淘汰");
    expect(formatVerdictMeta("RETAIN").shortLabel).toBe("保留");

    expect(computeAnnualizedCagrPct(12, "2026-11-01..2026-12-01")).toBeNull();
    const cagr = computeAnnualizedCagrPct(21, "2024-01-01..2026-01-01");
    expect(cagr).not.toBeNull();
    expect(cagr!).toBeCloseTo(10.0, 0);
  });
});

describe("MarketPage — 4-tier heatmap & null-safe objective sorting", () => {
  it("classifies sector heatmap into 4 graduated tiers plus flat fallback", () => {
    expect(classifyHeatTier(2.1)).toBe("heat-tier-up2");
    expect(classifyHeatTier(0.4)).toBe("heat-tier-up1");
    expect(classifyHeatTier(-0.5)).toBe("heat-tier-dn1");
    expect(classifyHeatTier(-1.8)).toBe("heat-tier-dn2");
    expect(classifyHeatTier(null)).toBe("heat-tier-flat");
  });

  it("formats market currencies accurately and keeps warmup nulls at bottom when sorting", () => {
    expect(formatInstrumentPrice(204.1, "US", "NVDA")).toBe("$204.10");
    expect(formatInstrumentPrice(1532, "CN", "600519.SH")).toBe("¥1,532.00");
    expect(formatInstrumentPrice(418.2, "HK", "0700.HK")).toBe("HK$418.20");
    expect(formatInstrumentPrice(null, "US", "SPY")).toBe("—");

    const baseRegime = {
      code: "UP_NORMAL",
      trend: "UPTREND",
      volatility: "NORMAL_VOL",
      label_zh: "上行趋势 · 常态波",
      bars_used: 80,
      evidence: {},
    };
    const mk = (symbol: string, rsi14: number | null): V2DiscoveryInstrumentItem => ({
      symbol,
      name: symbol,
      name_zh: symbol,
      market: "US",
      sector: "Tech",
      sector_zh: "科技",
      themes: [],
      price: 100,
      change_pct: 1.0,
      volume_ratio: 1.1,
      rsi14,
      atr_pct: 2.0,
      regime: baseRegime,
      strategy_signals: [],
      sparkline: [99, 100],
      bars_count: 80,
      data_status: "LOCAL_CACHED",
    });

    const asc = sortDiscoveryInstruments([mk("AAA", null), mk("BBB", 58), mk("CCC", 32)], "rsi14", "asc");
    expect(asc.map((x) => x.symbol)).toEqual(["CCC", "BBB", "AAA"]);

    const desc = sortDiscoveryInstruments([mk("AAA", null), mk("BBB", 58), mk("CCC", 32)], "rsi14", "desc");
    expect(desc.map((x) => x.symbol)).toEqual(["BBB", "CCC", "AAA"]);
  });
});

describe("PortfolioPage — isolated 3-book formatting, 45% concentration & allocator methods", () => {
  it("formats comma-separated currencies and tri-state attributions cleanly", () => {
    expect(formatCurrencyValue(10642.5, "USD")).toBe("$10,642.50");
    expect(formatCurrencyValue(1532, "CNY", "600519.SH")).toBe("¥1,532.00");
    expect(formatCurrencyValue(-250.5, "USD")).toBe("-$250.50");
    expect(formatAttributionZh("ATTRIBUTED_STRICT")).toBe("严格归因");
    expect(formatAttributionZh("ATTRIBUTED_DEVIATED")).toBe("偏离计划");
    expect(formatAttributionZh("UNATTRIBUTED")).toBe("未归因");
  });

  it("computes sector concentration and flags >= 45% single-sector breaches", () => {
    const rows = computeSectorConcentration(
      [
        {
          symbol: "NVDA",
          quantity: 10,
          avg_entry_price: 130,
          mark_price: 140,
          market_value: 5200,
          currency: "USD",
          sector: "Technology",
          strategy_id: "A1_TSMOM_EMA_ADX",
          attribution_state: "ATTRIBUTED_STRICT",
          weight: 0.52,
        },
        {
          symbol: "SPY",
          quantity: 8,
          avg_entry_price: 590,
          mark_price: 600,
          market_value: 4800,
          currency: "USD",
          sector: "Broad Index ETF",
          strategy_id: "A1_TSMOM_EMA_ADX",
          attribution_state: "ATTRIBUTED_STRICT",
          weight: 0.48,
        },
      ],
      0.45,
    );

    expect(rows).toHaveLength(2);
    expect(rows[0].sector).toBe("Technology");
    expect(rows[0].weightPct).toBe(52.0);
    expect(rows[0].exceedsThreshold).toBe(true);
    expect(rows[1].exceedsThreshold).toBe(true);
  });

  it("exposes all 5 canonical backend skfolio/numpy optimization methods", () => {
    expect(ALLOCATION_METHOD_OPTIONS.map((o) => o.value)).toEqual([
      "equal_weight",
      "inv_vol",
      "risk_parity",
      "hrp",
      "min_cvar",
    ]);
  });
});

describe("SettingsPage — Tier 1 Python Protocol contracts & Tier 0 status", () => {
  it("provides exact typed Python Protocol & capability gates for all 3 pre-wired Tier 1 slots", () => {
    const sip = getTier1ProtocolContract("us_sip_realtime");
    expect(sip.protocolName).toBe("RealtimeEquityStreamAdapter");
    expect(sip.pythonCode).toContain("require_capabilities(");
    expect(sip.pythonCode).toContain("subscribe_ticks");

    const opra = getTier1ProtocolContract("opra_options_ticks");
    expect(opra.protocolName).toBe("OptionsChainAndTickAdapter");
    expect(opra.pythonCode).toContain("fetch_option_chain");

    const itch = getTier1ProtocolContract("nasdaq_itch_l2_orderflow");
    expect(itch.protocolName).toBe("OrderflowDepthAdapter");
    expect(itch.pythonCode).toContain("fetch_book_snapshot");
  });

  it("formats storage bytes in MB and classifies Tier 0 status pills accurately", () => {
    expect(formatBytesMb(0)).toBe("0.0 MB");
    expect(formatBytesMb(5 * 1024 * 1024)).toBe("5.0 MB");

    expect(
      classifyTier0ProviderStatus({
        provider_id: "sec_edgar_pit",
        display_name: "SEC EDGAR",
        tape_scope: "PROXY",
        options_coverage: "NONE",
        orderflow_fidelity: "BAR_PROXY",
        status: "ACTIVE_TIER0",
        ai_training_allowed: true,
      }).label,
    ).toBe("正常");

    expect(
      classifyTier0ProviderStatus({
        provider_id: "fred_research_only",
        display_name: "FRED",
        tape_scope: "PROXY",
        options_coverage: "NONE",
        orderflow_fidelity: "BAR_PROXY",
        status: "ACTIVE_TIER0",
        ai_training_allowed: false,
      }).label,
    ).toBe("阻塞云端 AI");
  });

  it("sanitizes backup filenames, formats sizes, and parses HTTP 422 restore dry-run & VPS quota details", () => {
    expect(sanitizeBackupFilename("/var/data/backups/manual_20261213.db")).toBe(
      "manual_20261213.db",
    );
    expect(sanitizeBackupFilename("C:\\private\\ledger.db")).toBe("ledger.db");
    expect(formatBackupSize(512 * 1024)).toBe("512.0 KB");
    expect(formatBackupSize(2.5 * 1024 * 1024)).toBe("2.50 MB");
    expect(formatRestoreGateTitleZh("ledger_conservation", "fallback")).toContain("五重账本守恒");

    const restoreErr = new ApiV2Error("Conservation failed", 422, "LEDGER_CONSERVATION_FAILED", {
      code: "LEDGER_CONSERVATION_FAILED",
      message: "Ledger conservation failed with 1 violation(s)",
      report: {
        ok: false,
        can_hot_swap: false,
        failure_code: "LEDGER_CONSERVATION_FAILED",
        source_kind: "backup_file",
        candidate_name: "corrupt.db",
        size_bytes: 1024,
        detected_tables: ["v2_orders"],
        gates: [],
        failures: [
          {
            level: "FAIL",
            invariant: "1_cash_conservation",
            code: "CASH_MISMATCH",
            message: "Cash conservation violated",
          },
        ],
        warnings: [],
        audit_summary: { fail_count: 1 },
        checked_at_utc: "2026-12-13T08:00:00Z",
        live_db_touched: false,
        live_execution_locked_off: true,
      },
    });
    const parsedRestore = extractRestoreDryRunRejection(restoreErr);
    expect(parsedRestore?.code).toBe("LEDGER_CONSERVATION_FAILED");
    expect(parsedRestore?.report?.can_hot_swap).toBe(false);
    expect(parsedRestore?.report?.failures).toHaveLength(1);

    const probe = buildVpsQuotaProbePayload();
    expect(probe.symbol_count).toBe(500);
    expect(classifyVpsStateTone("UNCONFIGURED").dotClass).toBe("status-dot-muted");
    expect(classifyVpsStateTone("HEALTHY").dotClass).toBe("status-dot-ok");
    expect(classifyVpsStateTone("DEGRADED_MEMORY_PRESSURE").dotClass).toBe("status-dot-warn");

    const vpsErr = new ApiV2Error("Exceeds VPS quota", 422, "WORKLOAD_EXCEEDS_VPS_QUOTA", {
      code: "WORKLOAD_EXCEEDS_VPS_QUOTA",
      message: "Workload exceeds 2c / 2.5 GB VPS quota",
      suggested_target: "LOCAL_DESKTOP_WORKSTATION",
      symbol_count: 500,
      estimated_peak_rss_mb: 4570,
      reasons: ["symbol_count 500 exceeds hard cap 100"],
    });
    const parsedVps = extractVpsQuotaRejection(vpsErr);
    expect(parsedVps?.code).toBe("WORKLOAD_EXCEEDS_VPS_QUOTA");
    expect(parsedVps?.symbol_count).toBe(500);
    expect(parsedVps?.reasons).toHaveLength(1);
  });
});

describe("StrategyPage — Polars Factor Lab gates & Mortality Cascade helpers", () => {
  it("keeps at least 1 selected canonical factor and enforces survivorship / VIF gates honestly", () => {
    expect(CANONICAL_FACTOR_OPTIONS.length).toBe(7);
    expect(toggleFactorSelection(["momentum_5d"], "momentum_5d")).toEqual(["momentum_5d"]);
    expect(toggleFactorSelection(["momentum_5d", "wilder_rsi_14"], "momentum_5d")).toEqual([
      "wilder_rsi_14",
    ]);
    expect(toggleFactorSelection(["momentum_5d"], "wilder_rsi_14")).toEqual([
      "momentum_5d",
      "wilder_rsi_14",
    ]);

    expect(
      isSurvivorshipBiased({
        survivorship_coverage_ratio: 0.72,
        survivorship_warning: false,
        validity_tag: "EXPLORATORY_SURVIVORSHIP_BIASED",
      }),
    ).toBe(true);
    expect(
      isSurvivorshipBiased({
        survivorship_coverage_ratio: 0.97,
        survivorship_warning: false,
        validity_tag: "PIT_VERIFIED",
      }),
    ).toBe(false);

    expect(isVifCollinearityBlocked({ vif: 5.42, collinearity_blocked: false })).toBe(true);
    expect(isVifCollinearityBlocked({ vif: 2.1, collinearity_blocked: false })).toBe(false);

    expect(
      formatFactorDecaySummary([
        { horizon: 1, rank_ic: 0.014, icir: 0.2, hac_tstat: 1.1, p_value: 0.2, n_dates: 40 },
        { horizon: 3, rank_ic: -0.025, icir: -0.3, hac_tstat: -1.4, p_value: 0.16, n_dates: 40 },
        { horizon: 5, rank_ic: 0.041, icir: 0.5, hac_tstat: 2.3, p_value: 0.02, n_dates: 40 },
        { horizon: 10, rank_ic: null, icir: null, hac_tstat: null, p_value: null, n_dates: 0 },
      ]),
    ).toBe("+0.01 / -0.03 / +0.04 / —");

    expect(MORTALITY_REASON_CODE_OPTIONS.length).toBeGreaterThanOrEqual(4);
  });

  it("exposes 3 Chinese NL presets, plateau cell tones, and honest A09 proximity & scorecard helpers", () => {
    expect(NL_STRATEGY_PRESETS).toHaveLength(3);
    expect(classifyPlateauCellTone(8.5, 4)).toBe("plateau-pos-strong");
    expect(classifyPlateauCellTone(1.2, 3)).toBe("plateau-pos-mild");
    expect(classifyPlateauCellTone(-2.1, 3)).toBe("plateau-neg");
    expect(classifyPlateauCellTone(10.0, 0)).toBe("plateau-flat");
    expect(formatPlateauVerdictZh("ROBUST_PLATEAU").label).toBe("稳健高原");
    expect(formatPlateauVerdictZh("FRAGILE_PEAK").label).toBe("脆弱孤峰");

    expect(formatA09StageMeta("TRIGGERED").label).toContain("Triggered");
    expect(formatA09StageMeta("NEAR").label).toContain("Near");
    expect(formatA09StageMeta("EXPIRED").label).toContain("Expired");

    expect(
      formatA09ProximityLabel({
        stage: "NEAR",
        proximity_state: "NEAR",
        atr_distance: 0.34,
        proximity_label_zh: "",
      }),
    ).toBe("0.34× ATR 距突破");

    // Strictly hide win rate when N < 10
    expect(formatScorecardWinRate(9, 77.8, 10)).toBe("样本不足 (N<10)");
    expect(formatScorecardWinRate(0, null, 10)).toBe("样本不足 (N<10)");
    expect(formatScorecardWinRate(12, 66.67, 10)).toBe("66.7%");

    expect(
      buildResearchPlanLinkQuery({
        entry_price: 142.5,
        stop_loss_price: 135.2,
        take_profit_price: 164.4,
      }),
    ).toEqual({
      entry: "142.50",
      stop: "135.20",
      target: "164.40",
      rightTab: "plan",
    });
  });

  it("formats 12-stage statuses, summarizes sealed/preview badges, and exports typed apiV2 helpers", () => {
    expect(typeof runTwelveStageVerification).toBe("function");
    expect(typeof fetchLatestTwelveStageReport).toBe("function");
    expect(VALIDATION_BADGE_LABELS.CORE_10_PASSED_SHADOW_PENDING).toBe("S1-10 通过·待前向");

    expect(formatTwelveStageStatusZh("PASS")).toEqual({
      label: "通过",
      pillClass: "status-pill-ok",
    });
    expect(formatTwelveStageStatusZh("FAIL")).toEqual({
      label: "未通过",
      pillClass: "status-pill-err",
    });
    expect(formatTwelveStageStatusZh("WARN")).toEqual({
      label: "警告",
      pillClass: "status-pill-warn",
    });
    expect(formatTwelveStageStatusZh("PENDING")).toEqual({
      label: "待前向",
      pillClass: "status-pill-neutral",
    });

    expect(summarizeTwelveStageBadge(null)).toEqual({
      label: "尚未验证",
      pillClass: "status-pill-neutral",
      sealTag: "待运行 S1–S12",
    });

    expect(
      summarizeTwelveStageBadge({
        overall_status: "VALIDATED",
        core_10_passed: true,
        passed_stages_count: 10,
        total_stages: 12,
        persisted: true,
      }),
    ).toEqual({
      label: "S1-10 通过·待前向 (10/12)",
      pillClass: "status-pill-ok",
      sealTag: "已密封入库",
    });

    expect(
      summarizeTwelveStageBadge({
        overall_status: "REJECTED_PREVIEW",
        core_10_passed: false,
        passed_stages_count: 6,
        total_stages: 12,
        persisted: false,
      }),
    ).toEqual({
      label: "未过核心门禁 (6/12)",
      pillClass: "status-pill-err",
      sealTag: "预演未拆封",
    });

    expect(
      summarizeTwelveStageBadge({
        overall_status: "HOLDOUT_CONTAMINATED",
        core_10_passed: false,
        passed_stages_count: 8,
        total_stages: 12,
        persisted: true,
      }),
    ).toEqual({
      label: "保留集污染 (8/12)",
      pillClass: "status-pill-err",
      sealTag: "已密封入库",
    });
  });
});
