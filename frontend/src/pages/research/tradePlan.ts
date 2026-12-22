export type ObjectiveRuleType =
  | "PRICE_BELOW"
  | "PRICE_ABOVE"
  | "EMA_LOSS"
  | "STRUCTURE_BREAK"
  | "GROSS_MARGIN_BELOW"
  | "REGIME_SHIFT"
  | "EVENT_RISK";

export interface TradePlanDraft {
  readonly entry: number;
  readonly stop: number;
  readonly target: number;
  readonly riskBudget: number;
  readonly accountEquity: number;
}

export interface ComputedPlanMetrics {
  readonly riskPerShare: number;
  readonly rewardPerShare: number;
  readonly rMultiple: number;
  readonly shares: number;
  readonly notional: number;
  readonly riskPct: number;
  readonly riskBarPct: number;
}

/**
 * Compute live Entry / Stop / Target / R-Multiple sizing metrics.
 */
export function computePlanMetrics(plan: TradePlanDraft): ComputedPlanMetrics {
  const entry = Number.isFinite(plan.entry) && plan.entry > 0 ? plan.entry : 0;
  const stop = Number.isFinite(plan.stop) && plan.stop > 0 ? plan.stop : 0;
  const target = Number.isFinite(plan.target) && plan.target > 0 ? plan.target : 0;
  const riskBudget = Number.isFinite(plan.riskBudget) && plan.riskBudget > 0 ? plan.riskBudget : 0;
  const equity = Number.isFinite(plan.accountEquity) && plan.accountEquity > 0 ? plan.accountEquity : 100_000;

  const riskPerShare = Math.max(0.01, Math.abs(entry - stop));
  const rewardPerShare = Math.max(0, Math.abs(target - entry));
  const rMultiple = rewardPerShare / riskPerShare;
  const shares = entry > 0 && riskBudget > 0 ? Math.max(1, Math.floor(riskBudget / riskPerShare)) : 0;
  const notional = shares * entry;
  const riskPct = (riskBudget / equity) * 100;
  const riskBarPct = Math.max(15, Math.min(75, (1 / (1 + Math.max(0.01, rMultiple))) * 100));

  return {
    riskPerShare,
    rewardPerShare,
    rMultiple,
    shares,
    notional,
    riskPct,
    riskBarPct,
  };
}

/**
 * Construct a canonical objective invalidation rule accepted by `POST /api/v2/hypotheses`.
 */
export function buildObjectiveInvalidationRule(
  ruleType: ObjectiveRuleType,
  params: {
    readonly stop: number;
    readonly grossMarginFloor?: number;
    readonly timeframe?: string;
    readonly note?: string;
  },
): Record<string, unknown> {
  const tf = params.timeframe || "1d";
  if (ruleType === "PRICE_BELOW" || ruleType === "PRICE_ABOVE") {
    return {
      type: ruleType,
      threshold: Number(Math.max(0.01, params.stop).toFixed(4)),
      timeframe: tf,
      description:
        params.note ||
        (ruleType === "PRICE_BELOW"
          ? `收盘跌破止损位 ${params.stop.toFixed(2)}`
          : `收盘突破失效位 ${params.stop.toFixed(2)}`),
    };
  }
  if (ruleType === "GROSS_MARGIN_BELOW") {
    const floor = Number.isFinite(params.grossMarginFloor) ? (params.grossMarginFloor as number) : 0.4;
    return {
      type: "GROSS_MARGIN_BELOW",
      threshold: Number(floor.toFixed(4)),
      description: params.note || `毛利率低于 ${(floor * 100).toFixed(1)}%`,
    };
  }
  return {
    type: ruleType,
    timeframe: tf,
    description: params.note || `触发客观失效条件 (${ruleType})`,
  };
}

/**
 * Parse optional Trade Plan deep-link query params (`?entry=...&stop=...&target=...`)
 * sent by WS05 A09 Opportunity Center 1-click "研究与计划线" links.
 */
export function parsePlanQueryParams(query: Readonly<Record<string, string>>): {
  readonly entry: number;
  readonly stop: number;
  readonly target: number;
} | null {
  const e = Number(query.entry);
  const s = Number(query.stop);
  const t = Number(query.target);
  if (
    Number.isFinite(e) &&
    e > 0 &&
    Number.isFinite(s) &&
    s > 0 &&
    Number.isFinite(t) &&
    t > 0
  ) {
    return {
      entry: Number(e.toFixed(2)),
      stop: Number(s.toFixed(2)),
      target: Number(t.toFixed(2)),
    };
  }
  return null;
}

export const OBJECTIVE_RULE_OPTIONS: ReadonlyArray<{ value: ObjectiveRuleType; label: string }> = [
  { value: "PRICE_BELOW", label: "收盘跌破止损位" },
  { value: "PRICE_ABOVE", label: "收盘高于失效位" },
  { value: "EMA_LOSS", label: "跌破 Wilder EMA20" },
  { value: "STRUCTURE_BREAK", label: "市场结构破坏" },
  { value: "REGIME_SHIFT", label: "市场体制切换" },
  { value: "GROSS_MARGIN_BELOW", label: "毛利率跌破阈值" },
  { value: "EVENT_RISK", label: "重大事件风险" },
];

const PLANS_STORAGE_KEY = "qp_trade_plans_v2";

export function loadSavedPlans(): Record<string, TradePlanDraft> {
  if (typeof window === "undefined" || !window.localStorage) return {};
  try {
    const raw = window.localStorage.getItem(PLANS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as Record<string, TradePlanDraft>) : {};
  } catch {
    return {};
  }
}

export function savePlanToStorage(symbol: string, plan: TradePlanDraft): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    const prev = loadSavedPlans();
    prev[symbol] = plan;
    window.localStorage.setItem(PLANS_STORAGE_KEY, JSON.stringify(prev));
  } catch {
    // Ignore storage quota errors
  }
}
