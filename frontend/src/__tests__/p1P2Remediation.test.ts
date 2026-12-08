import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { isLocalPaperAccountLike, resolveTradingWriteCapabilities } from "@/lib/tradingWritePolicy";
import { resolvePaperSummary } from "@/features/workbench/paperSummaryHelper";
import { buildDslSpecObject, parseSavedDslRuleSeed } from "@/features/strategy/dslRuleSeed";
import type { EngineAutopilotStatusResponse, EngineSourceItem, Portfolio } from "@/lib/api";

describe("P2-B tradingWritePolicy strict local_paper + PAPER scope", () => {
  it("allows ONLY local_paper + PAPER in local_research and blocks TESTNET / LIVE / external brokers / admin mutations", () => {
    const caps = resolveTradingWriteCapabilities("local_research");
    expect(caps.isLocalResearchMode).toBe(true);
    expect(caps.canTradeLocalPaper).toBe(true);
    expect(caps.canTradeExternalOrLive).toBe(false);
    expect(caps.canTriggerKillSwitch).toBe(true);
    expect(caps.killSwitchLocalPaperOnly).toBe(true);

    // Strictly local_paper + PAPER allowed
    expect(isLocalPaperAccountLike({ broker: "local_paper", environment: "PAPER" })).toBe(true);
    expect(caps.canTradeAccount({ broker: "local_paper", environment: "PAPER" })).toBe(true);
    expect(caps.canTradeOrder({ broker: "local_paper", environment: "paper" })).toBe(true);

    // local_paper + TESTNET MUST be disabled (matches backend is_local_paper_account strictly === "PAPER")
    expect(isLocalPaperAccountLike({ broker: "local_paper", environment: "TESTNET" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "local_paper", environment: "TESTNET" })).toBe(false);
    expect(caps.canTradeOrder({ broker: "local_paper", environment: "TESTNET" })).toBe(false);

    // LIVE, missing environment, and external brokers MUST be disabled
    expect(caps.canTradeAccount({ broker: "local_paper", environment: "LIVE" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "local_paper", environment: "" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "okx", environment: "PAPER" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "okx", environment: "TESTNET" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "okx", environment: "LIVE" })).toBe(false);
    expect(caps.canTradeAccount({ broker: "alpaca", environment: "PAPER" })).toBe(false);
    expect(caps.canTradeAccount(null)).toBe(false);

    // All cloud-admin / broker / bot / approval / risk-policy / onchain mutations frozen
    expect(caps.canMutateAccounts).toBe(false);
    expect(caps.canMutateRiskPolicy).toBe(false);
    expect(caps.canUnlockLive).toBe(false);
    expect(caps.canReconcileOrders).toBe(false);
    expect(caps.canMutateBots).toBe(false);
    expect(caps.canMutateApprovals).toBe(false);
    expect(caps.canMutateOnchainRegistry).toBe(false);
  });

  it("keeps development and cloud modes unaffected", () => {
    for (const mode of ["development", "cloud"] as const) {
      const caps = resolveTradingWriteCapabilities(mode);
      expect(caps.isLocalResearchMode).toBe(false);
      expect(caps.killSwitchLocalPaperOnly).toBe(false);
      expect(caps.canTradeAccount({ broker: "okx", environment: "LIVE" })).toBe(true);
      expect(caps.canTradeAccount({ broker: "local_paper", environment: "TESTNET" })).toBe(true);
      expect(caps.canMutateAccounts).toBe(true);
      expect(caps.canMutateRiskPolicy).toBe(true);
      expect(caps.canUnlockLive).toBe(true);
      expect(caps.canReconcileOrders).toBe(true);
      expect(caps.canMutateBots).toBe(true);
      expect(caps.canMutateApprovals).toBe(true);
      expect(caps.canMutateOnchainRegistry).toBe(true);
    }
  });
});

describe("PM #1 Workbench paperSummary single-ledger consistency", () => {
  const samplePortfolio: Portfolio = {
    account_available: true,
    display_currency: "CNY",
    cash: 660000,
    starting_cash: 666554,
    holdings_value: 6553,
    total_nav: 666553,
    total_unrealized_pnl: -1.0,
    realized_return_pct: 0.0,
    holdings: [
      {
        symbol: "AAPL",
        quantity: 5,
        avg_cost: 200,
        current_price: 199.97,
        market_value: 999.85,
        unrealized_pnl: -0.15,
        pnl_percent: -0.02,
      },
    ],
    multi_fx_views: {
      CNY: {
        display_currency: "CNY",
        cash: 660000,
        starting_cash: 666554,
        holdings_value: 6553,
        total_nav: 666553,
        total_unrealized_pnl: -1.0,
        realized_return_pct: 0.0,
      },
      USD: {
        display_currency: "USD",
        cash: 99017.33,
        starting_cash: 100000,
        holdings_value: 983.12,
        total_nav: 100000.45,
        total_unrealized_pnl: -0.15,
        realized_return_pct: 0.0,
      },
    },
  } as unknown as Portfolio;

  const sampleAutopilot: EngineAutopilotStatusResponse = {
    autopilot_enabled: true,
    default_execution_mode: "VIRTUAL_PAPER",
    live_trading_locked: true,
    fleet_count: 3,
    running_count: 3,
    usd_cny_rate: 7.2,
    total_equity: 296190,
    total_equity_cny: 2132568,
    total_pnl: -3810,
    total_pnl_cny: -27432,
    total_return_pct: -1.27,
    deployments: [
      { id: 1, name_zh: "动量一号", total_return_pct: -1.27 },
      { id: 2, name_zh: "低波二号", total_return_pct: 0.42 },
    ],
  } as unknown as EngineAutopilotStatusResponse;

  it("never mixes manual paper NAV/PnL with shadow fleet return/deployments", () => {
    // Default with active shadow fleets -> 100% shadow ledger
    const shadow = resolvePaperSummary({
      preferredLedger: null,
      canAccessPrivate: true,
      baseCurrency: "CNY",
      portfolioState: { state: "ready", data: samplePortfolio },
      autopilotData: sampleAutopilot,
    });
    expect(shadow.ledger).toBe("shadow");
    expect(shadow.ccy).toBe("CNY");
    expect(shadow.nav).toBe(2132568);
    expect(shadow.pnl).toBe(-27432);
    expect(shadow.totalRet).toBe(-1.27);
    expect(shadow.fleets).toHaveLength(2);
    expect(shadow.cash).toBeNull();

    // Switching to manual -> 100% manual local_paper ledger
    const manual = resolvePaperSummary({
      preferredLedger: "manual",
      canAccessPrivate: true,
      baseCurrency: "CNY",
      portfolioState: { state: "ready", data: samplePortfolio },
      autopilotData: sampleAutopilot,
    });
    expect(manual.ledger).toBe("manual");
    expect(manual.ccy).toBe("CNY");
    expect(manual.nav).toBe(666553);
    expect(manual.pnl).toBe(-1.0);
    expect(manual.totalRet).toBe(0.0); // NOT -1.27 from autopilot!
    expect(manual.fleets).toEqual([]); // ZERO shadow strategies mixed in!
    expect(manual.cash).toBe(660000);
    expect(manual.holdingsValue).toBe(6553);
  });

  it("keeps currency conversion strictly within the active ledger and leaves missing fields null", () => {
    const manualUsd = resolvePaperSummary({
      preferredLedger: "manual",
      canAccessPrivate: true,
      baseCurrency: "USD",
      portfolioState: { state: "ready", data: samplePortfolio },
      autopilotData: sampleAutopilot,
    });
    expect(manualUsd.ccy).toBe("USD");
    expect(manualUsd.nav).toBe(100000.45);
    expect(manualUsd.pnl).toBe(-0.15);

    // HKD requested while shadow only exposes USD/CNY -> stays USD (no cross-endpoint FX rate!)
    const shadowHkd = resolvePaperSummary({
      preferredLedger: "shadow",
      canAccessPrivate: true,
      baseCurrency: "HKD",
      portfolioState: { state: "ready", data: samplePortfolio },
      autopilotData: sampleAutopilot,
    });
    expect(shadowHkd.ccy).toBe("USD");
    expect(shadowHkd.nav).toBe(296190);
    expect(shadowHkd.pnl).toBe(-3810);

    // Missing realized_return_pct on manual -> null (never borrows autopilot's -1.27!)
    const partialPortfolio = {
      ...samplePortfolio,
      realized_return_pct: null,
      multi_fx_views: undefined,
    } as unknown as Portfolio;
    const manualMissing = resolvePaperSummary({
      preferredLedger: "manual",
      canAccessPrivate: true,
      baseCurrency: "CNY",
      portfolioState: { state: "ready", data: partialPortfolio },
      autopilotData: sampleAutopilot,
    });
    expect(manualMissing.totalRet).toBeNull();
  });

  it("auto-selects manual ledger when shadow fleet has 0 deployments", () => {
    const emptyShadow = { ...sampleAutopilot, fleet_count: 0, running_count: 0, deployments: [] };
    const resolved = resolvePaperSummary({
      preferredLedger: null,
      canAccessPrivate: true,
      baseCurrency: "CNY",
      portfolioState: { state: "ready", data: samplePortfolio },
      autopilotData: emptyShadow,
    });
    expect(resolved.ledger).toBe("manual");
    expect(resolved.nav).toBe(666553);
    expect(resolved.totalRet).toBe(0.0);
  });
});

describe("PM #2 Saved DSL strategy parameter round-trip & warning protection", () => {
  const makeSource = (overrides: Partial<EngineSourceItem> = {}): EngineSourceItem => ({
    id: 42,
    name_zh: "半导体动量精选",
    kind: "dsl_cross_section",
    category: "custom",
    universe_ref: "pool:HK",
    benchmark_symbol: "QQQ",
    source_code: JSON.stringify(
      {
        name_zh: "半导体动量精选",
        universe: "pool:HK",
        filter: "close > sma_20 and adx_14 >= 22",
        order_by: "0.70 * rank(ret_60d) - 0.30 * rank(volatility_20d)",
        top_n: 9,
        rebalance: "monthly",
        weight_scheme: "score_weighted",
      },
      null,
      2,
    ),
    code_hash: "abc123456789",
    params: { top_n: 9, rebalance: "monthly", weight_scheme: "score_weighted" },
    lifecycle_status: "DRAFT",
    ...overrides,
  });

  it("restores ALL saved DSL parameters losslessly and round-trips identically when unchanged", () => {
    const src = makeSource();
    const seed = parseSavedDslRuleSeed(src);
    expect(seed.sourceId).toBe(42);
    expect(seed.nameZh).toBe("半导体动量精选");
    expect(seed.universe).toBe("pool:HK");
    expect(seed.filter).toBe("close > sma_20 and adx_14 >= 22");
    expect(seed.orderBy).toBe("0.70 * rank(ret_60d) - 0.30 * rank(volatility_20d)");
    expect(seed.topN).toBe(9);
    expect(seed.rebalance).toBe("monthly");
    expect(seed.weightScheme).toBe("score_weighted");
    expect(seed.parseWarnings).toBeUndefined();

    const rebuilt = buildDslSpecObject({
      nameZh: seed.nameZh!,
      universe: seed.universe!,
      filter: seed.filter!,
      orderBy: seed.orderBy!,
      topN: seed.topN!,
      rebalance: seed.rebalance!,
      weightScheme: seed.weightScheme!,
    });
    expect(JSON.stringify(rebuilt, null, 2)).toBe(src.source_code);
  });

  it("supports legacy market_group alias and warns explicitly on unparseable / malformed records without silent default overwrite", () => {
    const legacyGroupSrc = makeSource({
      universe_ref: "pool:US",
      source_code: JSON.stringify({
        name_zh: "旧版分组策略",
        market_group: "group:AI核心",
        filter: "close > sma_50",
        order_by: "rank(ret_20d)",
        top_n: 4,
        rebalance: "daily",
        weight_scheme: "equal",
      }),
    });
    const parsedLegacy = parseSavedDslRuleSeed(legacyGroupSrc);
    expect(parsedLegacy.universe).toBe("group:AI核心");
    expect(parsedLegacy.rebalance).toBe("daily");
    expect(parsedLegacy.weightScheme).toBe("equal");
    expect(parsedLegacy.parseWarnings).toBeUndefined();

    const brokenSrc = makeSource({ source_code: "{not valid json" });
    const parsedBroken = parseSavedDslRuleSeed(brokenSrc);
    expect(parsedBroken.sourceId).toBe(42);
    expect(parsedBroken.filter).toBe("");
    expect(parsedBroken.orderBy).toBe("");
    expect(parsedBroken.parseWarnings?.length).toBeGreaterThan(0);
  });
});

describe("P1-A & P0 frontend contract checks", () => {
  it("workbench 60s auto-refresh calls loadPulse(false) instead of forcing refresh=true", () => {
    const src = fs.readFileSync(
      path.resolve(__dirname, "../features/workbench/useWorkbenchState.ts"),
      "utf-8",
    );
    expect(src).toMatch(/handleAutoPulseTick[\s\S]{0,300}loadPulse\(false\)/);
    expect(src).not.toMatch(/handleAutoPulseTick[\s\S]{0,300}loadPulse\(true\)/);
  });

  it("trading order submission never sends limit_price as client reference_price", () => {
    const src = fs.readFileSync(
      path.resolve(__dirname, "../features/trading/useTradingHubState.ts"),
      "utf-8",
    );
    expect(src).toContain("reference_price: null");
    expect(src).not.toContain("reference_price: orderForm.limit_price");
  });

  it("watchlist pagination hydrates from next_offset and avoids false <50 import banner flash", () => {
    const apiSrc = fs.readFileSync(
      path.resolve(__dirname, "../lib/api/workbench.ts"),
      "utf-8",
    );
    const stateSrc = fs.readFileSync(
      path.resolve(__dirname, "../features/workbench/useWorkbenchState.ts"),
      "utf-8",
    );
    const colSrc = fs.readFileSync(
      path.resolve(__dirname, "../features/workbench/WorkbenchWatchlistColumn.tsx"),
      "utf-8",
    );
    expect(apiSrc).toContain("total_count?: number");
    expect(apiSrc).toContain("next_offset?: number");
    expect(apiSrc).toContain("params?.offset");
    expect(apiSrc).toContain("params?.limit");
    expect(stateSrc).toContain("pulseWatchNextOffset");
    expect(stateSrc).toContain("totalWatchCount");
    expect(stateSrc).toContain("fetchWatchlist({ offset, limit: pageSize })");
    expect(colSrc).toContain("totalWatchCount < 50");
  });
});
