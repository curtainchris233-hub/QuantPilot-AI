import type { BacktestResult, WalkForwardResponse } from "@/lib/api";
import type { StrategyForm } from "./strategyHelpers";
import {
  backtestMatchesStrategyForm,
  normalizeSnapshotSymbol,
  walkForwardMatchesStrategyForm,
} from "./strategyTaskIdentity";

const SNAPSHOT_KEY = "qp.strategy.task.v1";
const SNAPSHOT_VERSION = 4;
const MAX_AGE_MS = 24 * 60 * 60 * 1000;

type StorageLike = {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => void;
  removeItem: (key: string) => void;
};

type PersistedStrategyTaskSnapshot = {
  version: 4;
  savedAt: number;
  form: StrategyForm;
  wfSplits: string;
  backtestResultId: string;
  walkForwardResultId: string | null;
};

/**
 * Browser storage contains only a configuration draft and opaque server-side
 * result IDs. Metrics, trades, equity curves and walk-forward folds are never
 * trusted from user-writable sessionStorage.
 */
export type StrategyTaskDraft = {
  savedAt: number;
  form: StrategyForm;
  wfSplits: string;
  backtestResultId: string;
  walkForwardResultId: string | null;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isStrategyForm(value: unknown): value is StrategyForm {
  if (!isRecord(value)) return false;
  return (
    typeof value.symbol === "string" &&
    typeof value.strategy_id === "string" &&
    typeof value.period === "string" &&
    typeof value.initial_capital === "string" &&
    typeof value.commission === "string" &&
    typeof value.slippage_pct === "string" &&
    typeof value.stop_loss_pct === "string" &&
    typeof value.take_profit_pct === "string" &&
    typeof value.cooldown_bars === "string" &&
    typeof value.trailing_stop_pct === "string" &&
    typeof value.partial_tp_pct === "string" &&
    typeof value.closed_bars_only === "boolean"
  );
}

function isBacktestResultId(value: unknown): value is string {
  return typeof value === "string" && /^bt_[0-9a-f]{16}$/.test(value);
}

function isWalkForwardResultId(value: unknown): value is string {
  return typeof value === "string" && /^wf_[0-9a-f]{16}$/.test(value);
}

function readPersistedSnapshot(
  storage: StorageLike,
  now: number,
): PersistedStrategyTaskSnapshot | null {
  let parsed: unknown;
  try {
    const raw = storage.getItem(SNAPSHOT_KEY);
    if (!raw) return null;
    parsed = JSON.parse(raw);
  } catch {
    storage.removeItem(SNAPSHOT_KEY);
    return null;
  }
  if (
    !isRecord(parsed) ||
    parsed.version !== SNAPSHOT_VERSION ||
    typeof parsed.savedAt !== "number" ||
    !Number.isFinite(parsed.savedAt) ||
    now - parsed.savedAt < 0 ||
    now - parsed.savedAt > MAX_AGE_MS ||
    !isStrategyForm(parsed.form) ||
    typeof parsed.wfSplits !== "string" ||
    !isBacktestResultId(parsed.backtestResultId) ||
    !(
      parsed.walkForwardResultId === null ||
      isWalkForwardResultId(parsed.walkForwardResultId)
    )
  ) {
    storage.removeItem(SNAPSHOT_KEY);
    return null;
  }
  return {
    version: 4,
    savedAt: parsed.savedAt,
    form: parsed.form,
    wfSplits: parsed.wfSplits,
    backtestResultId: parsed.backtestResultId,
    walkForwardResultId: parsed.walkForwardResultId,
  };
}

export function readStrategyTaskDraft(
  storage: StorageLike,
  now = Date.now(),
): StrategyTaskDraft | null {
  const snapshot = readPersistedSnapshot(storage, now);
  if (!snapshot) return null;
  return {
    savedAt: snapshot.savedAt,
    form: snapshot.form,
    wfSplits: snapshot.wfSplits,
    backtestResultId: snapshot.backtestResultId,
    walkForwardResultId: snapshot.walkForwardResultId,
  };
}

export function writeStrategyTaskSnapshot(
  storage: StorageLike,
  snapshot: {
    form: StrategyForm;
    wfSplits: string;
    result: BacktestResult | null;
    wfResult: WalkForwardResponse | null;
  },
  now = Date.now(),
): void {
  if (
    !snapshot.result ||
    !isBacktestResultId(snapshot.result.result_id) ||
    !backtestMatchesStrategyForm(snapshot.form, snapshot.result) ||
    (snapshot.wfResult !== null &&
      !(
        isWalkForwardResultId(snapshot.wfResult.result_id) &&
        walkForwardMatchesStrategyForm(
          snapshot.form,
          snapshot.result,
          snapshot.wfResult,
          snapshot.wfSplits,
        )
      ))
  ) {
    storage.removeItem(SNAPSHOT_KEY);
    return;
  }
  storage.setItem(
    SNAPSHOT_KEY,
    JSON.stringify({
      version: SNAPSHOT_VERSION,
      savedAt: now,
      form: snapshot.form,
      wfSplits: snapshot.wfSplits,
      backtestResultId: snapshot.result.result_id,
      walkForwardResultId: snapshot.wfResult?.result_id ?? null,
    } satisfies PersistedStrategyTaskSnapshot),
  );
}

export function clearStrategyTaskSnapshot(storage: StorageLike): void {
  storage.removeItem(SNAPSHOT_KEY);
}

export function draftMatchesQuery(draft: StrategyTaskDraft, querySymbol: string): boolean {
  const wanted = normalizeSnapshotSymbol(querySymbol);
  if (!wanted) return true;
  return normalizeSnapshotSymbol(draft.form.symbol) === wanted;
}

export { SNAPSHOT_KEY, SNAPSHOT_VERSION };
