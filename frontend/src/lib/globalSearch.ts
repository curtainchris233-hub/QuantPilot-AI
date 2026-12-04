/**
 * Defensive parser for the backend symbol-search endpoint.
 *
 * The search service is allowed to evolve independently from this UI. We accept
 * the common list envelopes, but never invent a supported status for a missing
 * or unknown field: unknown results are shown and cannot be opened.
 */

export type SearchSupportStatus =
  | "supported"
  | "needs_market_support"
  | "needs_option_support"
  | "unresolved"
  | "invalid"
  | "unsupported"
  | "unknown";

export type GlobalSearchResult = {
  key: string;
  symbol: string;
  canonicalSymbol: string;
  name: string;
  marketCode: string;
  marketLabel: string;
  currency: string | null;
  instrumentType: string;
  instrumentLabel: string;
  supportStatus: SearchSupportStatus;
  supportLabel: string;
  reasonZh: string | null;
  selectable: boolean;
};

export type ParsedSymbolSearchResponse = {
  items: GlobalSearchResult[];
  total: number | null;
  partial: boolean;
  warnings: string[];
  recognized: boolean;
};

const MARKET_LABELS: Record<string, string> = {
  US: "美股",
  US_EQUITY: "美股",
  NASDAQ: "美股",
  NYSE: "美股",
  ARCA: "美股",
  HK: "港股",
  HK_EQUITY: "港股",
  SEHK: "港股",
  CN: "A 股",
  CN_EQUITY: "A 股",
  A_SHARE: "A 股",
  SH: "A 股",
  SZ: "A 股",
  BJ: "A 股",
  CRYPTO: "加密",
  CRYPTO_SPOT: "加密",
  HAS: "加密",
  UK: "英国市场",
  LSE: "英国市场",
  DE: "德国市场",
  AU: "澳大利亚市场",
  JP: "日本市场",
  SG: "新加坡市场",
  INDEX: "指数",
};

const INSTRUMENT_LABELS: Record<string, string> = {
  EQUITY: "股票",
  STOCK: "股票",
  ETF: "ETF",
  INDEX: "指数",
  OPTION: "期权",
  FUTURES: "期货",
  CRYPTO: "加密现货",
  FUND: "基金",
  UNKNOWN: "类型未知",
};

const SUPPORT_LABELS: Record<SearchSupportStatus, string> = {
  supported: "支持",
  needs_market_support: "待支持市场",
  needs_option_support: "待支持期权",
  unresolved: "待识别",
  invalid: "无效代码",
  unsupported: "不支持",
  unknown: "支持状态未知",
};

function recordOf(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function firstString(raw: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = raw[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
}

function optionalString(raw: Record<string, unknown>, keys: string[]): string | null {
  const value = firstString(raw, keys);
  return value || null;
}

function firstNumber(raw: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const value = raw[key];
    if (typeof value === "number" && Number.isFinite(value)) return value;
  }
  return null;
}

function normalizeMarketLabel(raw: Record<string, unknown>): {
  marketCode: string;
  marketLabel: string;
} {
  const marketCode = firstString(raw, ["market", "market_code", "marketCode"]).toUpperCase();
  const exchange = firstString(raw, ["exchange", "venue", "exchange_code"]).toUpperCase();
  const labelSource = marketCode || exchange;
  const label =
    firstString(raw, ["market_label_zh", "marketLabelZh", "market_label"]) ||
    MARKET_LABELS[labelSource];
  return {
    marketCode: labelSource || "UNKNOWN",
    marketLabel: label || "市场未知",
  };
}

function normalizeInstrument(raw: Record<string, unknown>): {
  instrumentType: string;
  instrumentLabel: string;
} {
  const instrumentType = firstString(raw, [
    "instrument_type",
    "instrumentType",
    "asset_type",
    "security_type",
    "type",
  ]).toUpperCase();
  if (!instrumentType) {
    return { instrumentType: "UNKNOWN", instrumentLabel: "类型未知" };
  }
  return {
    instrumentType,
    instrumentLabel: INSTRUMENT_LABELS[instrumentType] || "类型未知",
  };
}

function normalizeSupport(raw: Record<string, unknown>):
  | { status: SearchSupportStatus; label: string }
{
  let status = firstString(raw, [
    "support_status",
    "supportStatus",
    "coverage_status",
    "status",
  ]).toLowerCase();
  if (!status) {
    const supported = raw.supported;
    if (supported === true) status = "supported";
    else if (supported === false) status = "unsupported";
  }
  if (
    status === "supported" ||
    status === "needs_market_support" ||
    status === "needs_option_support" ||
    status === "unresolved" ||
    status === "invalid" ||
    status === "unsupported"
  ) {
    return { status, label: SUPPORT_LABELS[status] };
  }
  return { status: "unknown", label: SUPPORT_LABELS.unknown };
}

export function normalizeSearchResult(rawValue: unknown, index = 0): GlobalSearchResult | null {
  const raw = recordOf(rawValue);
  if (Object.keys(raw).length === 0) return null;

  const symbol = firstString(raw, [
    "symbol",
    "ticker",
    "display_symbol",
    "displaySymbol",
    "code",
    "canonical_symbol",
    "canonicalSymbol",
  ]);
  if (!symbol) return null;
  const canonicalSymbol =
    firstString(raw, ["canonical_symbol", "canonicalSymbol", "normalized_symbol"]) || symbol;
  const name =
    firstString(raw, [
      "name",
      "name_zh",
      "nameZh",
      "display_name",
      "displayName",
      "label",
      "security_name",
    ]) || symbol;
  const market = normalizeMarketLabel(raw);
  const instrument = normalizeInstrument(raw);
  const support = normalizeSupport(raw);
  const reasonZh = optionalString(raw, [
    "reason_zh",
    "reasonZh",
    "reason",
    "support_reason_zh",
    "unsupported_reason_zh",
    "message_zh",
  ]);

  return {
    key: `${market.marketCode}:${canonicalSymbol}:${index}`,
    symbol,
    canonicalSymbol,
    name,
    marketCode: market.marketCode,
    marketLabel: market.marketLabel,
    currency: optionalString(raw, ["currency", "currency_code"]),
    instrumentType: instrument.instrumentType,
    instrumentLabel: instrument.instrumentLabel,
    supportStatus: support.status,
    supportLabel: support.label,
    reasonZh,
    selectable: support.status === "supported",
  };
}

function listFromEnvelope(raw: unknown): { items: unknown[]; recognized: boolean } {
  if (Array.isArray(raw)) return { items: raw, recognized: true };
  const record = recordOf(raw);
  for (const key of ["items", "results", "matches", "symbols"]) {
    if (Array.isArray(record[key])) {
      return { items: record[key] as unknown[], recognized: true };
    }
  }
  const data = record.data;
  if (Array.isArray(data)) return { items: data, recognized: true };
  const nested = recordOf(data);
  for (const key of ["items", "results", "matches", "symbols"]) {
    if (Array.isArray(nested[key])) {
      return { items: nested[key] as unknown[], recognized: true };
    }
  }
  return { items: [], recognized: false };
}

function warningsFrom(raw: unknown): string[] {
  const record = recordOf(raw);
  const nested = recordOf(record.data);
  const out: string[] = [];
  for (const source of [record, nested]) {
    for (const key of ["warnings", "warning", "errors", "partial_reasons"]) {
      const value = source[key];
      if (typeof value === "string" && value.trim()) out.push(value.trim());
      if (Array.isArray(value)) {
        for (const item of value) {
          if (typeof item === "string" && item.trim()) out.push(item.trim());
          else {
            const reason = firstString(recordOf(item), ["message", "message_zh", "reason"]);
            if (reason) out.push(reason);
          }
        }
      }
    }
  }
  return Array.from(new Set(out));
}

export function parseSymbolSearchResponse(raw: unknown): ParsedSymbolSearchResponse {
  const record = recordOf(raw);
  const nested = recordOf(record.data);
  const envelope = listFromEnvelope(raw);
  const items = envelope.items
    .map((item, index) => normalizeSearchResult(item, index))
    .filter((item): item is GlobalSearchResult => item !== null);
  const droppedCount = envelope.items.length - items.length;
  const total =
    firstNumber(record, ["total", "count", "total_count", "matched_count"]) ??
    firstNumber(nested, ["total", "count", "total_count", "matched_count"]);
  const warnings = warningsFrom(raw);
  if (droppedCount > 0) {
    warnings.push(`${droppedCount} 条搜索结果缺少可用代码，已忽略。`);
  }
  const explicitPartial = [record.partial, record.is_partial, nested.partial, nested.is_partial].some(
    (value) => value === true,
  );
  return {
    items,
    total,
    partial:
      explicitPartial ||
      droppedCount > 0 ||
      (total !== null && items.length < total),
    warnings,
    recognized:
      envelope.recognized &&
      (envelope.items.length === 0 || items.length > 0),
  };
}

export function nextSearchIndex(current: number, delta: 1 | -1, length: number): number {
  if (length <= 0) return 0;
  const safe = Math.max(0, Math.min(current, length - 1));
  return (safe + delta + length) % length;
}

export function clampSearchIndex(current: number, length: number): number {
  if (length <= 0) return 0;
  return Math.max(0, Math.min(current, length - 1));
}

export type SearchSubmissionChoice =
  | { kind: "result"; match: GlobalSearchResult }
  | { kind: "disambiguate"; count: number }
  | { kind: "empty" };

/**
 * Choose what Enter should do using only backend results. Company-name queries
 * with a single result can open directly; multiple fuzzy matches must be
 * disambiguated instead of silently choosing the first one.
 */
export function chooseSearchSubmission(
  query: string,
  results: readonly GlobalSearchResult[],
): SearchSubmissionChoice {
  if (results.length === 0) return { kind: "empty" };
  const normalized = query.trim().toUpperCase();
  const exactMatches = results.filter(
    (item) =>
      item.symbol.toUpperCase() === normalized ||
      item.canonicalSymbol.toUpperCase() === normalized,
  );
  if (exactMatches.length === 1) {
    return { kind: "result", match: exactMatches[0] };
  }
  if (exactMatches.length > 1) {
    return { kind: "disambiguate", count: exactMatches.length };
  }
  if (results.length === 1) {
    return { kind: "result", match: results[0] };
  }
  return { kind: "disambiguate", count: results.length };
}
