import { describe, expect, it } from "vitest";
import type {
  EngineAutopilotStatusResponse,
  EngineDeploymentItem,
  EngineShadowMonitorFeedResponse,
} from "../lib/api";
import {
  buildFleet,
  buildFleetAggregate,
  buildRiskAlerts,
  deploymentsInScope,
  money,
  pct,
  priceNative,
  resolveLiveLock,
  strategyTypeLabel,
  type FleetAccountState,
} from "../features/trading/paperTradingHelpers";

/**
 * 06 模拟交易 · 数据聚合契约测试
 *
 * 只锁定「真实口径」与「缺失不伪造」两条硬约束：
 * - 折算率只用后端字段推出，推不出就是 null（不猜汇率）。
 * - 合并净值按各账本真实逐日净值求和；账本首日之前按初始资金计；无流水账本按当前净值常量计。
 * - 净值点不足时风险指标必须为 null，UI 显示「不可用」。
 */

function deployment(overrides: Partial<EngineDeploymentItem>): EngineDeploymentItem {
  return {
    id: 1,
    name_zh: "测试策略",
    version_id: 1,
    version_tag: "v1",
    mode: "VIRTUAL_PAPER",
    classification: "FORMAL",
    universe_ref: "pool:US",
    benchmark_symbol: "QQQ",
    timeframe: "1d",
    initial_capital: 100_000,
    cash: 100_000,
    current_equity: 100_000,
    total_return_pct: 0,
    peak_equity: 100_000,
    max_drawdown_pct: 0,
    max_allowed_dd_pct: 20,
    realistic_costs: true,
    status: "RUNNING",
    guardian_state: "HEALTHY",
    total_evaluations: 0,
    total_signals: 0,
    total_virtual_trades: 0,
    is_archived: false,
    ...overrides,
  };
}

function point(date: string, equity: number, cash = equity, holdings = 0) {
  return {
    date,
    cash,
    holdings_value: holdings,
    equity,
    benchmark: equity,
    drawdown_pct: 0,
    holdings_count: holdings > 0 ? 1 : 0,
  };
}

function status(deployments: EngineDeploymentItem[], overrides: Partial<EngineAutopilotStatusResponse> = {}): EngineAutopilotStatusResponse {
  return {
    autopilot_enabled: true,
    default_execution_mode: "VIRTUAL_PAPER",
    live_trading_locked: true,
    live_trading_note_zh: "",
    fleet_count: deployments.length,
    running_count: deployments.length,
    paused_count: 0,
    guardian_alert_count: 0,
    usd_cny_rate: 7.2,
    total_initial_capital: 0,
    total_equity: 0,
    total_pnl: 0,
    total_return_pct: 0,
    worst_drawdown_pct: 0,
    total_virtual_trades: 0,
    active_opportunities_count: 0,
    posterior_stats: {},
    email_status: {
      provider: null,
      configured: false,
      ready_to_send: false,
      resend_priority: false,
      recipients_masked: [],
      recipient_count: 0,
      status_plain_zh: "",
    },
    headline_plain_zh: "",
    deployments,
    recent_signals: [],
    recent_orders: [],
    ...overrides,
  };
}

function account(
  deploymentId: number,
  curve: FleetAccountState["curve"],
  overrides: Partial<FleetAccountState> = {},
): FleetAccountState {
  return {
    deploymentId,
    curve,
    positions: [],
    orders: [],
    disclosures: [],
    constantLedger: curve.length === 0,
    ...overrides,
  };
}

describe("buildFleet：只从后端字段推折算率", () => {
  it("用 equity_usd / current_equity 推出非美元账本折算率", () => {
    const { deployments, cnyRate } = buildFleet(
      status([
        deployment({ id: 35, account_currency: "HKD", initial_capital: 585_000, current_equity: 578_601.61, equity_usd: 74_179.62 }),
      ]),
    );
    expect(cnyRate).toBe(7.2);
    expect(deployments[0].toUsd).toBeCloseTo(74_179.62 / 578_601.61, 6);
    expect(deployments[0].initialUsd).toBeCloseTo(585_000 * (74_179.62 / 578_601.61), 2);
  });

  it("缺 equity_usd 且非美元时返回 null，不猜汇率", () => {
    const { deployments } = buildFleet(
      status([deployment({ id: 36, account_currency: "CNY" })]),
    );
    expect(deployments[0].toUsd).toBeNull();
  });

  it("美元账本缺 equity_usd 时按 1 处理", () => {
    const { deployments } = buildFleet(status([deployment({ id: 1, account_currency: "USD" })]));
    expect(deployments[0].toUsd).toBe(1);
  });

  it("没有 usd_cny_rate 时可从 total_equity_cny / total_equity 反推", () => {
    const { cnyRate } = buildFleet(
      status([deployment({ id: 1 })], {
        usd_cny_rate: undefined as unknown as number,
        total_equity: 100,
        total_equity_cny: 700,
      }),
    );
    expect(cnyRate).toBe(7);
  });
});

describe("buildFleetAggregate：真实合并净值", () => {
  const depA = deployment({
    id: 1,
    current_equity: 102_000,
    total_return_pct: 2,
    total_virtual_trades: 2,
    total_evaluations: 3,
  });
  const depB = deployment({
    id: 2,
    initial_capital: 50_000,
    current_equity: 49_000,
    total_return_pct: -2,
    total_evaluations: 3,
  });
  const accounts: Record<number, FleetAccountState | null> = {
    1: account(1, [point("2026-01-01", 100_000), point("2026-01-02", 101_000, 1_000, 100_000), point("2026-01-03", 102_000, 2_000, 100_000)], {
      positions: [
        {
          symbol: "AAA",
          market: "US",
          currency: "USD",
          quantity: 10,
          avg_entry_price: 90,
          last_price: 100,
          market_value: 1_000,
          actual_weight_pct: 0.98,
          target_weight_pct: 1,
          realized_pnl: 0,
          unrealized_pnl: 100,
        },
      ],
      orders: [
        {
          id: 1,
          order_uid: "o1",
          symbol: "AAA",
          market: "US",
          side: "BUY",
          signal_bar_date: "2026-01-02",
          filled_bar_date: "2026-01-02",
          desired_qty: 10,
          filled_qty: 10,
          reference_close_price: 100,
          fill_price: 100,
          notional: 1_000,
          fee: 1,
          slippage_cost: 0,
          status: "FILLED",
        },
      ],
    }),
    // B 的账本从 01-02 才开始：01-01 应按初始资金 50,000 计入
    2: account(2, [point("2026-01-02", 50_000), point("2026-01-03", 49_000)]),
  };

  const aggregate = buildFleetAggregate({
    deployments: buildFleet(status([depA, depB])).deployments,
    accounts,
    cnyRate: 7.2,
    status: status([depA, depB], { guardian_alert_count: 0, rejected_orders_count: 1 }),
    arena: null,
    scope: "all",
    failedLedgerIds: [],
  });

  it("账本首日之前按初始资金计入，合并净值从 150,000 起", () => {
    expect(aggregate.curve.map((p) => p.date)).toEqual(["2026-01-01", "2026-01-02", "2026-01-03"]);
    expect(aggregate.curve[0].equityUsd).toBeCloseTo(150_000, 2);
    expect(aggregate.curve[2].equityUsd).toBeCloseTo(102_000 + 49_000, 2);
  });

  it("初始资金/总资产/折算人民币与真实字段一致", () => {
    expect(aggregate.initialDisplay).toBeCloseTo(150_000 * 7.2, 2);
    expect(aggregate.equityDisplay).toBeCloseTo(151_000 * 7.2, 2);
    expect(aggregate.displayCurrency).toBe("CNY");
    expect(aggregate.cumulativePnlPct).toBeCloseTo((151_000 / 150_000 - 1) * 100, 6);
  });

  it("持仓与成交按真实字段汇总，权重以总资产为分母", () => {
    expect(aggregate.holdings).toHaveLength(1);
    expect(aggregate.holdings[0].weightPct).toBeCloseTo((1_000 / 151_000) * 100, 6);
    expect(aggregate.trades).toHaveLength(1);
    expect(aggregate.trades[0].priceNative).toBe(100);
    expect(aggregate.totalFilledTrades).toBe(1);
  });

  it("单账本缺失时只标记缺失，不影响可用账本合计", () => {
    const partial = buildFleetAggregate({
      deployments: buildFleet(status([depA, depB])).deployments,
      accounts: { 1: accounts[1], 2: null },
      cnyRate: 7.2,
      status: status([depA, depB]),
      arena: null,
      scope: "all",
      failedLedgerIds: [2],
    });
    expect(partial.failedLedgerIds).toEqual([2]);
    expect(partial.equityUsd).toBeCloseTo(102_000 + 49_000, 2);
    expect(partial.curve.every((p) => p.equityUsd >= 102_000)).toBe(true);
  });

  it("净值点不足 2 个时不给出波动率/VaR（显示不可用）", () => {
    const one = buildFleetAggregate({
      deployments: buildFleet(status([deployment({ id: 9, total_evaluations: 1 })])).deployments,
      accounts: { 9: account(9, [point("2026-01-01", 100_000)]) },
      cnyRate: 7.2,
      status: status([deployment({ id: 9 })]),
      arena: null,
      scope: "all",
      failedLedgerIds: [],
    });
    expect(one.annualizedVolPct).toBeNull();
    expect(one.var95Pct).toBeNull();
    expect(one.dayPnlDisplay).toBeNull();
  });

  it("traded 范围只统计已有评估/交易的账本", () => {
    const deployments = buildFleet(
      status([
        deployment({ id: 1, total_evaluations: 3, total_virtual_trades: 1 }),
        deployment({ id: 2, total_evaluations: 0, total_virtual_trades: 0 }),
      ]),
    ).deployments;
    expect(deploymentsInScope(deployments, "all")).toHaveLength(2);
    expect(deploymentsInScope(deployments, "traded").map((d) => d.id)).toEqual([1]);
  });
});

describe("格式化与标签", () => {
  it("金额与百分比：缺失显示不可用，正数带 + 号", () => {
    expect(money(null, "CNY")).toBe("不可用");
    expect(money(1234.5, "CNY")).toBe("¥1,234.50");
    expect(money(-1234.5, "USD")).toBe("-$1,234.50");
    expect(pct(1.234)).toBe("+1.23%");
    expect(pct(-1.234)).toBe("-1.23%");
    expect(pct(null)).toBe("不可用");
  });

  it("原币价格带原币符号，不做人民币折算", () => {
    expect(priceNative(100.44, "USD")).toBe("$100.44");
    expect(priceNative(365.1, "HKD")).toBe("HK$365.10");
    expect(priceNative(1687, "CNY")).toBe("¥1,687.00");
    expect(priceNative(null, "USD")).toBe("不可用");
  });

  it("策略类型使用真实标的池字段并覆盖 watchlist/custom", () => {
    expect(strategyTypeLabel("pool:US")).toBe("美股核心池");
    expect(strategyTypeLabel("watchlist:all")).toBe("当前观察池");
    expect(strategyTypeLabel("custom")).toBe("自定义标的");
    expect(strategyTypeLabel("pool:CN", "RESEARCH_OBSERVE")).toBe("A 股核心池 · 研究观察");
  });
});

describe("实盘锁定与风险预警", () => {
  it("默认风控策略 + 总览锁定 = 实盘未开启", () => {
    const lock = resolveLiveLock(
      {
        execution_mode: "READ_ONLY_PAPER",
        kill_switch_active: false,
        live_unlocked: false,
      } as never,
      status([deployment({ id: 1 })]),
    );
    expect(lock.liveLocked).toBe(true);
    expect(lock.killSwitchActive).toBe(false);
    expect(lock.modeLabel).toContain("模拟盘");
  });

  it("任一来源显示已解锁时不得声称实盘关闭", () => {
    const lock = resolveLiveLock(
      { execution_mode: "LIVE_AUTO", kill_switch_active: false, live_unlocked: true } as never,
      status([deployment({ id: 1 })], { live_trading_locked: false, default_execution_mode: "LIVE_AUTO" }),
    );
    expect(lock.liveLocked).toBe(false);
    expect(lock.modeLabel).toContain("实盘");
  });

  it("风险预警不把 L2 调仓机会混进风险条目", () => {
    const feed: EngineShadowMonitorFeedResponse = {
      available: true,
      generated_at: "2026-01-03T00:00:00Z",
      active_counts: { L1: 1, L2: 2, L3: 1 },
      total_count: 4,
      email_channel: { configured: false, recipients_masked: [] },
      headline_plain_zh: "",
      items: [
        {
          event_id: "a",
          symbol: "AAA",
          market: "US",
          level: "L1",
          direction: "EXIT",
          category_zh: "风控离场",
          title_zh: "AAA 触发风控止损（策略甲）",
          reason_zh: "跌破止损",
          is_formal_signal: true,
        },
        {
          event_id: "b",
          symbol: "BBB",
          market: "US",
          level: "L2",
          direction: "LONG",
          category_zh: "调仓机会",
          title_zh: "BBB 新开仓买入",
          reason_zh: "轮动入选",
          is_formal_signal: true,
        },
        {
          event_id: "c",
          symbol: "CCC",
          market: "US",
          level: "L3",
          direction: "WATCH",
          category_zh: "异动观察",
          title_zh: "CCC 向上跳空",
          reason_zh: "量价异动",
          is_formal_signal: false,
        },
      ],
    };
    const alerts = buildRiskAlerts(feed, null);
    expect(alerts.map((a) => a.severity)).toEqual(["高", "低"]);
    expect(alerts[0].title).toBe("AAA 触发风控止损");
    expect(alerts.some((a) => a.title.includes("BBB"))).toBe(false);
  });
});
