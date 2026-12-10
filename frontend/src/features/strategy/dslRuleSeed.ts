import type { EngineSourceItem } from "@/lib/api";

export type DslRebalance = "weekly" | "monthly" | "daily";
export type DslWeightScheme = "equal" | "inverse_vol" | "score_weighted";

export type DslRuleSeed = {
  sourceId?: number;
  nameZh?: string;
  universe?: string;
  filter?: string;
  orderBy?: string;
  topN?: number;
  rebalance?: DslRebalance;
  weightScheme?: DslWeightScheme;
  scopeMode?: "limited" | "full";
  scopeLimit?: number;
  rawSourceCode?: string;
  parseWarnings?: string[];
};

export type DeclaredDslScope =
  | { mode: "limited"; limit: number }
  | { mode: "full"; limit: null };

const VALID_REBALANCE = new Set<DslRebalance>(["weekly", "monthly", "daily"]);
const VALID_WEIGHT = new Set<DslWeightScheme>(["equal", "inverse_vol", "score_weighted"]);

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return Boolean(v) && typeof v === "object" && !Array.isArray(v);
}

export function parseDeclaredDslScope(sourceCode: string): DeclaredDslScope | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(sourceCode);
  } catch {
    return null;
  }
  if (!isPlainObject(parsed)) return null;

  const mode = String(parsed.scope_mode || "").trim().toLowerCase();
  if (mode === "full") return { mode: "full", limit: null };
  if (mode && mode !== "limited") return null;

  const rawLimit = Number(parsed.scope_limit ?? 35);
  if (!Number.isInteger(rawLimit) || rawLimit < 1) return null;
  return { mode: "limited", limit: rawLimit };
}

/**
 * Parse a saved `dsl_cross_section` EngineSourceItem into a full `DslRuleSeed`.
 *
 * Preserves every saved parameter (`universe`/`market_group`, `filter`, `order_by`,
 * `top_n`, `rebalance`, `weight_scheme`). If any legacy/malformed field cannot be
 * parsed cleanly, records explicit Chinese warnings in `parseWarnings` instead of
 * silently overwriting fields with defaults.
 */
export function parseSavedDslRuleSeed(
  src: Pick<EngineSourceItem, "id" | "name_zh" | "universe_ref" | "source_code" | "params" | "manifest">,
): DslRuleSeed {
  const warnings: string[] = [];
  const rawCode = typeof src.source_code === "string" ? src.source_code : "";
  let spec: Record<string, unknown> | null = null;

  if (!rawCode.trim()) {
    warnings.push("策略源码为空，未能恢复筛选与排序参数，请手动核对后再保存。");
  } else {
    try {
      const parsed: unknown = JSON.parse(rawCode);
      if (isPlainObject(parsed)) {
        spec = parsed;
      } else {
        warnings.push("策略源码不是合法的 JSON 对象，未能自动解析字段，请核对原始源码后再保存。");
      }
    } catch {
      warnings.push("策略源码 JSON 解析失败，未能自动恢复参数（已阻止使用默认值静默覆盖）。");
    }
  }

  const fallbackParams = isPlainObject(src.params) ? src.params : {};
  const manifestObj = isPlainObject(src.manifest) ? src.manifest : {};

  if (!spec) {
    return {
      sourceId: src.id,
      nameZh: src.name_zh || "",
      universe: typeof src.universe_ref === "string" && src.universe_ref.trim() ? src.universe_ref.trim() : "",
      filter: "",
      orderBy: "",
      rawSourceCode: rawCode,
      parseWarnings: warnings,
    };
  }

  const rawUniverse =
    (typeof spec.universe === "string" && spec.universe.trim()) ||
    (typeof spec.market_group === "string" && spec.market_group.trim()) ||
    (typeof src.universe_ref === "string" && src.universe_ref.trim()) ||
    (typeof manifestObj.universe_ref === "string" && manifestObj.universe_ref.trim()) ||
    "";
  if (!rawUniverse) {
    warnings.push("未解析到目标股票池（universe），请手动选择后再保存。");
  }

  const hasFilter = typeof spec.filter === "string";
  const filter: string = hasFilter ? (spec.filter as string) : "";
  if (!hasFilter) {
    warnings.push("未解析到入池硬门槛（filter），已留空避免默认值误覆盖。");
  }

  const hasOrderBy = typeof spec.order_by === "string";
  const orderBy: string = hasOrderBy ? (spec.order_by as string) : "";
  if (!hasOrderBy) {
    warnings.push("未解析到综合排序打分公式（order_by），已留空避免默认值误覆盖。");
  }

  const rawTopN = spec.top_n ?? fallbackParams.top_n;
  let topN: number | undefined;
  if (rawTopN !== undefined && rawTopN !== null && rawTopN !== "") {
    const parsedN = Number(rawTopN);
    if (Number.isInteger(parsedN) && parsedN >= 1 && parsedN <= 100) {
      topN = parsedN;
    } else {
      warnings.push(`未识别的入选家数 top_n（${String(rawTopN)}），请手动确认。`);
    }
  } else {
    warnings.push("未解析到入选家数（top_n），请手动确认。");
  }

  const rawRebalance = String(spec.rebalance ?? fallbackParams.rebalance ?? "")
    .trim()
    .toLowerCase();
  let rebalance: DslRebalance | undefined;
  if (VALID_REBALANCE.has(rawRebalance as DslRebalance)) {
    rebalance = rawRebalance as DslRebalance;
  } else if (rawRebalance) {
    warnings.push(`未识别的调仓周期 rebalance（${rawRebalance}），请手动确认。`);
  } else {
    warnings.push("未解析到调仓周期（rebalance），请手动确认。");
  }

  const rawWeight = String(spec.weight_scheme ?? fallbackParams.weight_scheme ?? "")
    .trim()
    .toLowerCase();
  let weightScheme: DslWeightScheme | undefined;
  if (VALID_WEIGHT.has(rawWeight as DslWeightScheme)) {
    weightScheme = rawWeight as DslWeightScheme;
  } else if (rawWeight) {
    warnings.push(`未识别的权重方案 weight_scheme（${rawWeight}），请手动确认。`);
  } else {
    warnings.push("未解析到仓位权重方案（weight_scheme），请手动确认。");
  }

  const resolvedName =
    (typeof src.name_zh === "string" && src.name_zh.trim()) ||
    (typeof spec.name_zh === "string" && spec.name_zh.trim()) ||
    "";

  const rawScopeMode = String(spec.scope_mode ?? "").trim().toLowerCase();
  let scopeMode: "limited" | "full" | undefined;
  if (rawScopeMode === "full") {
    scopeMode = "full";
  } else if (rawScopeMode === "limited") {
    scopeMode = "limited";
  } else if (rawScopeMode) {
    warnings.push(`未识别的扫描范围模式 scope_mode（${rawScopeMode}），将按默认限定范围处理。`);
  }
  const rawScopeLimit = spec.scope_limit;
  let scopeLimit: number | undefined;
  if (rawScopeLimit !== undefined && rawScopeLimit !== null && rawScopeLimit !== "") {
    const parsedLimit = Number(rawScopeLimit);
    if (Number.isInteger(parsedLimit) && parsedLimit >= 1) {
      scopeLimit = parsedLimit;
    } else {
      warnings.push(`未识别的扫描范围上限 scope_limit（${String(rawScopeLimit)}），请手动确认。`);
    }
  }

  return {
    sourceId: src.id,
    nameZh: resolvedName,
    universe: rawUniverse,
    filter,
    orderBy,
    topN,
    rebalance,
    weightScheme,
    scopeMode,
    scopeLimit,
    rawSourceCode: rawCode,
    parseWarnings: warnings.length > 0 ? warnings : undefined,
  };
}

export function buildDslSpecObject(params: {
  nameZh: string;
  universe: string;
  filter: string;
  orderBy: string;
  topN: number;
  rebalance: DslRebalance;
  weightScheme: DslWeightScheme;
  scopeMode?: "limited" | "full";
  scopeLimit?: number;
}): Record<string, unknown> {
  const spec: Record<string, unknown> = {
    name_zh: params.nameZh,
    universe: params.universe,
    filter: params.filter,
    order_by: params.orderBy,
    top_n: params.topN,
    rebalance: params.rebalance,
    weight_scheme: params.weightScheme,
  };
  if (params.scopeMode) spec.scope_mode = params.scopeMode;
  if (params.scopeMode === "limited" && typeof params.scopeLimit === "number") {
    spec.scope_limit = params.scopeLimit;
  }
  return spec;
}
