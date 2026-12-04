import type { ScreenerPoolSpec } from "@/lib/api";

export const PATTERN_SELECTION_LIMIT = 8;
export const PATTERN_SCAN_MAX_SYMBOLS = 40;
export const PATTERN_BACKTEST_MAX_SYMBOLS = 15;

export type PatternToggleResult = {
  keys: string[];
  added: boolean;
  limitReached: boolean;
};

export function togglePatternSelection(
  selected: readonly string[],
  key: string,
  limit = PATTERN_SELECTION_LIMIT,
): PatternToggleResult {
  if (selected.includes(key)) {
    return {
      keys: selected.filter((item) => item !== key),
      added: false,
      limitReached: false,
    };
  }
  if (selected.length >= limit) {
    return { keys: [...selected], added: false, limitReached: true };
  }
  return { keys: [...selected, key], added: true, limitReached: false };
}

export function patternSelectionSummary(
  selectedCount: number,
  totalPatterns: number | null,
  limit = PATTERN_SELECTION_LIMIT,
): string {
  return `已选 ${selectedCount} / 最多 ${limit} / 共 ${
    totalPatterns === null ? "未知" : totalPatterns
  } 个形态`;
}

export type PatternUniverseScope = {
  labelZh: string;
  knownTotal: number | null;
  groupCount: number | null;
  rangeText: string;
  scanLimitText: string;
};

const MARKET_POOL_LABELS: Record<string, string> = {
  "pool:US": "美股核心池",
  "pool:CN": "A 股核心池",
  "pool:HK": "港股重点池",
  "pool:CRYPTO": "加密现货池",
};

function positiveInteger(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? Math.floor(value)
    : null;
}

export function resolvePatternUniverseScope(input: {
  universeRef: string;
  watchlistGroups: readonly ScreenerPoolSpec[];
  watchlistTotal?: number | null;
  scanLimit?: number;
}): PatternUniverseScope {
  const groups = input.watchlistGroups;
  const normalizedRef = input.universeRef.trim().toLowerCase();
  const group = groups.find((item) => item.id.toLowerCase() === normalizedRef);

  if (input.universeRef === "watchlist:all") {
    const knownTotal = positiveInteger(input.watchlistTotal);
    return {
      labelZh: "全部自选池",
      knownTotal,
      groupCount: groups.length,
      rangeText: `全部自选池（共 ${knownTotal ?? "未返回"} 只，${groups.length} 个分组）`,
      scanLimitText: `单次扫描最多 ${input.scanLimit ?? PATTERN_SCAN_MAX_SYMBOLS} 只，超出的标的本次不读取`,
    };
  }

  if (group) {
    const knownTotal = positiveInteger(group.count) ?? group.symbols.length;
    const groupCount = groups.length;
    return {
      labelZh: group.label_zh,
      knownTotal,
      groupCount,
      rangeText: `${group.label_zh}（共 ${knownTotal} 只，来自 ${groupCount} 个分组中的此组）`,
      scanLimitText: `单次扫描最多 ${input.scanLimit ?? PATTERN_SCAN_MAX_SYMBOLS} 只，超出的标的本次不读取`,
    };
  }

  return {
    labelZh: MARKET_POOL_LABELS[input.universeRef] || input.universeRef || "未选择范围",
    knownTotal: null,
    groupCount: groups.length,
    rangeText: `${MARKET_POOL_LABELS[input.universeRef] || input.universeRef || "未选择范围"}（总数未返回）`,
    scanLimitText: `单次扫描最多 ${input.scanLimit ?? PATTERN_SCAN_MAX_SYMBOLS} 只，范围总数需以后端返回为准`,
  };
}

export type PatternScanCoverage = {
  labelZh: string;
  tone: "positive" | "caution" | "negative" | "neutral";
  partial: boolean;
  knownTotal: number | null;
  scannedCount: number;
  evaluatedCount: number | null;
  failedCount: number | null;
  matchedCount: number;
  itemCount: number;
  reasons: string[];
  summaryText: string;
};

function recordOf(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function firstInteger(record: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const value = positiveInteger(record[key]);
    if (value !== null) return value;
  }
  return null;
}

function warningsOf(record: Record<string, unknown>): string[] {
  const out: string[] = [];
  for (const key of ["warnings", "errors", "partial_reasons"]) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) out.push(value.trim());
    if (Array.isArray(value)) {
      for (const item of value) {
        if (typeof item === "string" && item.trim()) out.push(item.trim());
        else {
          const message = recordOf(item).message;
          if (typeof message === "string" && message.trim()) out.push(message.trim());
        }
      }
    }
  }
  return Array.from(new Set(out));
}

export function analyzePatternScanCoverage(
  raw: unknown,
  knownScopeTotal: number | null,
  scanLimit = PATTERN_SCAN_MAX_SYMBOLS,
): PatternScanCoverage {
  const record = recordOf(raw);
  const items = Array.isArray(record.items) ? record.items : [];
  const knownTotal =
    firstInteger(record, [
      "total_symbols",
      "universe_total",
      "symbols_total",
      "total_count",
      "pool_total",
    ]) ?? positiveInteger(knownScopeTotal);
  const scannedCount =
    firstInteger(record, ["symbols_scanned", "scanned_count", "total_scanned"]) ?? 0;
  const evaluatedCount = firstInteger(record, [
    "symbols_evaluated",
    "evaluated_count",
    "evaluated_symbols",
  ]);
  const failedCount = firstInteger(record, ["failed_count", "failed_symbols_count"]);
  const matchedCount =
    firstInteger(record, ["matched_count", "matches_count", "hit_count"]) ?? items.length;
  const itemCount = items.length;
  const status = String(record.status || "").trim().toUpperCase();
  const explicitPartial =
    record.partial === true ||
    record.is_partial === true ||
    record.truncated === true ||
    record.capped === true ||
    ["PARTIAL", "PARTIAL_SCAN_ERRORS", "DEGRADED"].includes(status);
  const reasons = warningsOf(record);

  if (failedCount !== null && failedCount > 0) {
    reasons.push(`有 ${failedCount} 只标的读取或评估失败`);
  }
  if (knownTotal !== null && scannedCount < knownTotal) {
    reasons.push(
      `本次读取 ${scannedCount} / 范围 ${knownTotal} 只，受单次上限 ${scanLimit} 只或后端截取影响`,
    );
  }
  if (matchedCount > itemCount) {
    reasons.push(`命中 ${matchedCount} 只，但明细只返回 ${itemCount} 条`);
  }
  if (knownTotal === null) {
    reasons.push("后端未返回本次范围的标的总数");
  }

  const partial =
    explicitPartial ||
    reasons.length > 0 &&
      (knownTotal !== null || matchedCount > itemCount || failedCount !== null);
  const unknownCoverage = knownTotal === null || scannedCount === 0;
  return {
    labelZh:
      partial
        ? "部分覆盖"
        : unknownCoverage
          ? "覆盖总数未知"
          : "已返回范围完整覆盖",
    tone:
      failedCount !== null && failedCount > 0
        ? "negative"
        : partial || unknownCoverage
          ? "caution"
          : "positive",
    partial,
    knownTotal,
    scannedCount,
    evaluatedCount,
    failedCount,
    matchedCount,
    itemCount,
    reasons: Array.from(new Set(reasons)),
    summaryText: `扫描范围共 ${
      knownTotal === null ? "未知" : knownTotal
    } 只 · 本次读取 ${scannedCount} 只 · 命中 ${matchedCount} 只${
      evaluatedCount !== null ? ` · 完成评估 ${evaluatedCount} 只` : ""
    }${failedCount !== null ? ` · 失败 ${failedCount} 只` : ""}`,
  };
}
