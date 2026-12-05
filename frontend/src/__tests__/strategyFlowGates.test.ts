import { describe, expect, it } from "vitest";
import type { BacktestResult, WalkForwardResponse } from "@/lib/api";
import {
  DEFAULT_FORM,
  isCurrentBacktestTask,
  isCurrentWalkForwardTask,
  walkForwardUnlocksPaper,
  type LoadState,
} from "@/features/strategy/strategyHelpers";

const result = {
  success: true,
  result_id: "bt_gate_123",
  execution_stage: "HISTORICAL_BACKTEST",
  workflow: {
    result_id: "bt_gate_123",
    completed_stage: "HISTORICAL_BACKTEST",
    next_stage: "OUT_OF_SAMPLE_VALIDATION",
    next_stage_allowed: true,
    basis: "TEST",
    data_as_of: "2026-12-04",
  },
  strategy: {
    id: "chanlun_structure",
    name: "缠论结构",
    description: "",
    params: {},
  },
  request: {
    symbol: "AAPL",
    strategy_id: "chanlun_structure",
    period: "2y",
    interval: "1d",
    params: {},
    initial_capital: 100000,
    commission: 1,
    slippage_pct: 0.0005,
    stop_loss_pct: 0.07,
    take_profit_pct: 0.2,
    cooldown_bars: 3,
    trailing_stop_pct: 0.06,
    partial_tp_pct: 0.1,
    partial_tp_ratio: 0.5,
    closed_bars_only: true,
    requested_at: "2026-12-05T00:00:00Z",
  },
  data_as_of: "2026-12-04",
  period: { start: "2024-01-02", end: "2026-12-04", bars: 504 },
  benchmark: {
    symbol: "QQQ",
    source: "INDEX_BARS",
    available: true,
    aligned_dates: 504,
    total_dates: 504,
    label: "QQQ",
  },
  metrics: {},
  equity_curve: [],
  trades: [],
  completed_at: "2026-12-05T00:00:10Z",
} as unknown as BacktestResult;

function walkForward(verdict: string): WalkForwardResponse {
  return {
    success: true,
    symbol: "AAPL",
    strategy_id: "chanlun_structure",
    period: "2y",
    verdict,
    verdict_label: verdict,
    request: {
      symbol: "AAPL",
      strategy_id: "chanlun_structure",
      period: "2y",
      interval: "1d",
      params: {},
      n_splits: 3,
      initial_capital: 100000,
      commission: 1,
      slippage_pct: 0.0005,
      stop_loss_pct: 0.07,
      take_profit_pct: 0.2,
      cooldown_bars: 3,
      trailing_stop_pct: 0.06,
      partial_tp_pct: 0.1,
      partial_tp_ratio: 0.5,
      closed_bars_only: true,
      data_as_of: "2026-12-04",
      bar_count: 504,
      engine_version: "test",
    },
    folds: [
      {
        fold: 1,
        is_range: "2024-01-01 ~ 2024-03-31",
        oos_range: "2024-04-01 ~ 2024-06-30",
      },
      {
        fold: 2,
        is_range: "2024-07-01 ~ 2024-09-30",
        oos_range: "2024-10-01 ~ 2024-12-31",
      },
      {
        fold: 3,
        is_range: "2025-01-01 ~ 2025-03-31",
        oos_range: "2025-04-01 ~ 2025-06-30",
      },
    ],
    summary: {
      folds_count: 3,
      requested_splits: 3,
      actual_folds: 3,
    },
    completed_at: "2026-12-05T00:10:00Z",
  } as unknown as WalkForwardResponse;
}

const readyResult: LoadState<BacktestResult> = { state: "ready", data: result };

describe("strategy four-step gates", () => {
  it("locks out-of-sample validation until the matching backtest succeeds", () => {
    expect(isCurrentBacktestTask(DEFAULT_FORM, { state: "error", error: "failed" })).toBe(false);
    expect(isCurrentBacktestTask(DEFAULT_FORM, readyResult)).toBe(true);
    expect(
      isCurrentBacktestTask(
        { ...DEFAULT_FORM, period: "1y" },
        readyResult,
      ),
    ).toBe(false);
    expect(
      isCurrentBacktestTask(
        { ...DEFAULT_FORM, symbol: "MSFT" },
        readyResult,
      ),
    ).toBe(false);
  });

  it("never unlocks paper trading from a failed or warning walk-forward", () => {
    for (const verdict of [
      "OVERFIT_WARN",
      "NEGATIVE_EXPECTANCY",
      "INSUFFICIENT_TRADES",
      "INSUFFICIENT_HISTORY",
    ]) {
      const wf: LoadState<WalkForwardResponse> = {
        state: "ready",
        data: walkForward(verdict),
      };
      expect(isCurrentWalkForwardTask(DEFAULT_FORM, readyResult, wf, "3")).toBe(true);
      expect(walkForwardUnlocksPaper(DEFAULT_FORM, readyResult, wf, "3")).toBe(false);
    }
  });

  it("unlocks paper trading only for the same task with EXPECTANCY_PASS", () => {
    const passed: LoadState<WalkForwardResponse> = {
      state: "ready",
      data: walkForward("EXPECTANCY_PASS"),
    };
    expect(walkForwardUnlocksPaper(DEFAULT_FORM, readyResult, passed, "3")).toBe(true);
    expect(
      isCurrentWalkForwardTask(DEFAULT_FORM, readyResult, {
        state: "ready",
        data: { ...walkForward("EXPECTANCY_PASS"), period: "1y" },
      }, "3"),
    ).toBe(false);
    expect(
      walkForwardUnlocksPaper(DEFAULT_FORM, readyResult, {
        state: "ready",
        data: { ...walkForward("EXPECTANCY_PASS"), period: "1y" },
      }, "3"),
    ).toBe(false);
    expect(
      walkForwardUnlocksPaper(
        { ...DEFAULT_FORM, strategy_id: "ma_trend_cross" },
        readyResult,
        passed,
        "3",
      ),
    ).toBe(false);
  });

  it("locks every downstream step when costs, risk parameters, or split count differ", () => {
    const passed: LoadState<WalkForwardResponse> = {
      state: "ready",
      data: walkForward("EXPECTANCY_PASS"),
    };
    expect(
      isCurrentBacktestTask({ ...DEFAULT_FORM, commission: "3" }, readyResult),
    ).toBe(false);
    expect(
      isCurrentBacktestTask({ ...DEFAULT_FORM, stop_loss_pct: "6" }, readyResult),
    ).toBe(false);
    expect(
      walkForwardUnlocksPaper(DEFAULT_FORM, readyResult, passed, "4"),
    ).toBe(false);
    expect(
      walkForwardUnlocksPaper(
        DEFAULT_FORM,
        readyResult,
        {
          state: "ready",
          data: {
            ...walkForward("EXPECTANCY_PASS"),
            summary: {
              ...(walkForward("EXPECTANCY_PASS").summary as NonNullable<
                WalkForwardResponse["summary"]
              >),
              folds_count: 2,
            },
          },
        },
        "3",
      ),
    ).toBe(false);
  });
});
