import { describe, expect, it } from "vitest";
import type { BacktestRequest } from "@/lib/api";
import { backtestRequestSignature } from "@/features/strategy/strategyHelpers";

function request(overrides: Partial<BacktestRequest> = {}): BacktestRequest {
  return {
    symbol: "nvda",
    strategy_id: "chanlun_structure",
    params: { fast: 20, slow: 60 },
    initial_capital: 100000,
    period: "2y",
    commission: 1,
    slippage_pct: 0.0005,
    stop_loss_pct: 0.07,
    take_profit_pct: 0.2,
    cooldown_bars: 3,
    trailing_stop_pct: 0.06,
    partial_tp_pct: 0.1,
    closed_bars_only: true,
    ...overrides,
  };
}

describe("backtest result request snapshot", () => {
  it("recognizes parameter key reordering and symbol casing as the same submitted request", () => {
    const left = request();
    const right = request({
      symbol: "NVDA",
      params: { slow: 60, fast: 20 },
    });

    expect(backtestRequestSignature(left)).toBe(backtestRequestSignature(right));
  });

  it.each([
    ["symbol", { symbol: "AAPL" }],
    ["strategy", { strategy_id: "rsi_reversion" }],
    ["period", { period: "5y" }],
    ["strategy parameter", { params: { fast: 21, slow: 60 } }],
    ["risk parameter", { stop_loss_pct: 0.08 }],
    ["execution rule", { closed_bars_only: false }],
  ] satisfies Array<[string, Partial<BacktestRequest>]>)(
    "marks a changed %s as stale",
    (_label, change) => {
      expect(backtestRequestSignature(request(change))).not.toBe(
        backtestRequestSignature(request()),
      );
    },
  );
});
