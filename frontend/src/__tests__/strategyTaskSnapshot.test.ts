import { describe, expect, it } from "vitest";
import type { BacktestResult, WalkForwardResponse } from "@/lib/api";
import type { StrategyForm } from "@/features/strategy/strategyHelpers";
import {
  SNAPSHOT_KEY,
  clearStrategyTaskSnapshot,
  draftMatchesQuery,
  readStrategyTaskDraft,
  writeStrategyTaskSnapshot,
} from "@/features/strategy/strategyTaskSnapshot";

class MemoryStorage {
  private values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

const form: StrategyForm = {
  symbol: "AAPL",
  strategy_id: "chanlun_structure",
  period: "2y",
  initial_capital: "100000",
  commission: "1",
  slippage_pct: "0.05",
  stop_loss_pct: "7",
  take_profit_pct: "20",
  cooldown_bars: "3",
  trailing_stop_pct: "6",
  partial_tp_pct: "10",
  closed_bars_only: true,
};

const result = {
  success: true,
  result_id: "bt_0123456789abcdef",
  execution_stage: "HISTORICAL_BACKTEST",
  workflow: {
    result_id: "bt_0123456789abcdef",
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
    params: { lookback: 30 },
  },
  request: {
    symbol: "AAPL",
    strategy_id: "chanlun_structure",
    period: "2y",
    interval: "1d",
    params: { lookback: 30 },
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
  metrics: { total_return_pct: 9999 },
  equity_curve: [],
  trades: [],
  completed_at: "2026-12-05T00:00:10Z",
} as unknown as BacktestResult;

const walkForward = {
  success: true,
  result_id: "wf_0123456789abcdef",
  symbol: "AAPL",
  strategy_id: "chanlun_structure",
  period: "2y",
  verdict: "EXPECTANCY_PASS",
  verdict_label: "通过",
  request: {
    symbol: "AAPL",
    strategy_id: "chanlun_structure",
    period: "2y",
    interval: "1d",
    params: { lookback: 30 },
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
      is_range: "2024-01-02 ~ 2024-03-29",
      oos_range: "2024-04-01 ~ 2024-06-28",
    },
    {
      fold: 2,
      is_range: "2024-07-01 ~ 2024-09-30",
      oos_range: "2024-10-01 ~ 2024-12-31",
    },
    {
      fold: 3,
      is_range: "2025-01-02 ~ 2025-03-31",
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

describe("strategy task refresh draft", () => {
  it("stores configuration and opaque result IDs only, never metrics", () => {
    const storage = new MemoryStorage();
    const now = 1_800_000_000_000;
    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );

    const restored = readStrategyTaskDraft(storage, now + 60_000);

    expect(restored).toMatchObject({
      form,
      wfSplits: "3",
      backtestResultId: "bt_0123456789abcdef",
      walkForwardResultId: "wf_0123456789abcdef",
    });
    expect(restored && "result" in restored).toBe(false);
    expect(storage.getItem(SNAPSHOT_KEY)).not.toContain("total_return_pct");
    expect(storage.getItem(SNAPSHOT_KEY)).not.toContain("9999");
    expect(storage.getItem(SNAPSHOT_KEY)).not.toContain("equity_curve");
    expect(storage.getItem(SNAPSHOT_KEY)).not.toContain("EXPECTANCY_PASS");
  });

  it("drops expired, cross-query, mixed, or mismatched tasks", () => {
    const storage = new MemoryStorage();
    const now = 1_800_000_000_000;
    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );
    expect(readStrategyTaskDraft(storage, now + 25 * 60 * 60 * 1000)).toBeNull();
    expect(storage.getItem(SNAPSHOT_KEY)).toBeNull();

    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );
    const restored = readStrategyTaskDraft(storage, now + 1_000)!;
    expect(draftMatchesQuery(restored, "MSFT")).toBe(false);

    writeStrategyTaskSnapshot(
      storage,
      {
        form,
        wfSplits: "3",
        result,
        wfResult: { ...walkForward, symbol: "MSFT" },
      },
      now,
    );
    expect(readStrategyTaskDraft(storage, now + 1_000)).toBeNull();
  });

  it("refuses stale costs, periods, and fold counts at write/read time", () => {
    const storage = new MemoryStorage();
    const now = 1_800_000_000_000;

    writeStrategyTaskSnapshot(
      storage,
      {
        form: { ...form, commission: "3" },
        wfSplits: "3",
        result,
        wfResult: walkForward,
      },
      now,
    );
    expect(storage.getItem(SNAPSHOT_KEY)).toBeNull();

    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );
    const changedFolds = JSON.parse(storage.getItem(SNAPSHOT_KEY)!) as {
      walkForwardResultId: unknown;
    };
    changedFolds.walkForwardResultId = "../../api/private";
    storage.setItem(SNAPSHOT_KEY, JSON.stringify(changedFolds));
    expect(readStrategyTaskDraft(storage, now + 1_000)).toBeNull();
  });

  it("rejects tampered execution, strategy identity, and task versions", () => {
    const storage = new MemoryStorage();
    const now = 1_800_000_000_000;
    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );

    const tampered = JSON.parse(storage.getItem(SNAPSHOT_KEY)!) as {
      version: number;
      form: { commission: string };
      backtestResultId: string;
    };
    tampered.form.commission = "99";
    tampered.backtestResultId = "bt_ffffffffffffffff";
    tampered.version = 3;
    storage.setItem(SNAPSHOT_KEY, JSON.stringify(tampered));

    expect(readStrategyTaskDraft(storage, now + 1_000)).toBeNull();
    expect(storage.getItem(SNAPSHOT_KEY)).toBeNull();
  });

  it("drops legacy or empty snapshots without throwing", () => {
    const storage = new MemoryStorage();
    storage.setItem(
      SNAPSHOT_KEY,
      JSON.stringify({
        version: 1,
        savedAt: Date.now(),
        form,
        wfSplits: "3",
        result,
        wfResult: walkForward,
      }),
    );
    expect(readStrategyTaskDraft(storage)).toBeNull();
    expect(storage.getItem(SNAPSHOT_KEY)).toBeNull();

    writeStrategyTaskSnapshot(storage, {
      form,
      wfSplits: "3",
      result: null,
      wfResult: null,
    });
    clearStrategyTaskSnapshot(storage);
    expect(storage.getItem(SNAPSHOT_KEY)).toBeNull();
  });

  it("rejects malformed task fields without throwing", () => {
    const storage = new MemoryStorage();
    const now = 1_800_000_000_000;
    writeStrategyTaskSnapshot(
      storage,
      { form, wfSplits: "3", result, wfResult: walkForward },
      now,
    );
    const malformed = JSON.parse(storage.getItem(SNAPSHOT_KEY)!) as {
      form: { symbol: unknown };
      backtestResultId: unknown;
    };
    malformed.form.symbol = 42;
    malformed.backtestResultId = { forged: true };
    storage.setItem(SNAPSHOT_KEY, JSON.stringify(malformed));

    expect(() => readStrategyTaskDraft(storage, now + 1_000)).not.toThrow();
    expect(readStrategyTaskDraft(storage, now + 1_000)).toBeNull();
  });
});
