const SAFE_GROUPS = [
  { name: "示例主题 01", description: "确定性示例分组", members: ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META"] },
  { name: "示例主题 02", description: "确定性示例分组", members: ["SPY", "QQQ", "DIA", "GLD", "TLT", "IWM"] },
  { name: "示例主题 03", description: "确定性示例分组", members: ["AAPL", "COST", "WMT", "JPM", "V", "MA"] },
  { name: "示例主题 04", description: "确定性示例分组", members: ["MSFT", "NVDA", "AMZN", "GOOGL", "META", "PLTR"] },
  { name: "示例主题 05", description: "确定性示例分组", members: ["QQQ", "SPY", "IWM", "SMH", "SOXX", "XLK"] },
  { name: "示例主题 06", description: "确定性示例分组", members: ["BTC-USDT", "ETH-USDT", "SOL-USDT", "AAPL", "NVDA", "SPY"] },
];

const SAFE_WATCHLIST = [
  ["AAPL", "Apple Inc."],
  ["MSFT", "Microsoft Corporation"],
  ["NVDA", "NVIDIA Corporation"],
  ["AMZN", "Amazon.com, Inc."],
  ["GOOGL", "Alphabet Inc."],
  ["META", "Meta Platforms, Inc."],
];
const PUBLIC_WATCHLIST_TOTAL = 32;
const SAMPLE_TIME = "2026-01-05T00:00:00+00:00";
const SAMPLE_DATE = "2026-01-05";
const SAMPLE_EPOCH_UTC = Date.UTC(2026, 0, 2);
const SAMPLE_DAY_MS = 24 * 60 * 60 * 1000;
const SAMPLE_MARKET_ENDPOINT =
  /^\/api\/(market|signals|intelligence|orderflow|research|predictions|trend|scoring|screener|workbench|engine|trading\/portfolio\/diagnostics)(?:\/|$)/;
const SAMPLE_MARKET_TEXT_ENDPOINT = /^\/api\/(market|signals|intelligence|orderflow|research|predictions|trend|scoring|screener|workbench)\//;
const SAMPLE_NARRATIVE_NUMERIC_ENDPOINT =
  /^\/api\/(market|signals|intelligence|orderflow|research|predictions|trend|scoring|screener|workbench|trading\/portfolio\/diagnostics|engine\/(autopilot|formal-signals|shadow-arena|versions|deployments))(?:\/|$)/;
const SAMPLE_SOURCE_VALUE = "FIXTURE_SAMPLE";
const SAMPLE_SOURCE_NAME = "示例数据源（非真实来源）";
const SAMPLE_TEXT = "合成测试数据，仅用于界面布局与回归测试，不代表真实行情、新闻、交易或投资建议。";

const SAMPLE_SOURCE_KEYS = new Set([
  "source",
  "source_id",
  "provider_id",
  "quote_source",
  "bars_source",
  "fundamentals_source",
  "cash_source",
  "delta_source",
  "primary_source",
  "provider",
]);

const SAMPLE_SOURCE_NAME_KEYS = new Set([
  "source_name",
  "source_label_zh",
]);

const SAMPLE_SOURCE_LIST_KEYS = new Set([
  "sources_used",
  "source_errors",
  "fallback_chain_tried",
  "fallback_chains",
]);

const SAMPLE_QUALITY_KEYS = new Set([
  "quality_status",
  "quality_tier",
  "data_quality",
  "price_quality",
  "quote_quality",
  "fundamentals_quality",
  "fx_quality",
  "bars_quality",
  "data_status",
]);

const SAMPLE_TEXT_KEYS = new Set([
  "summary",
  "summary_zh",
  "content",
  "excerpt",
  "headline",
  "headline_zh",
  "markdown",
  "html",
  "plain_zh",
  "plain_summary_zh",
  "plain_note_zh",
  "plain_takeaway_zh",
  "plain_disclaimer_zh",
  "plain_warning_zh",
  "honesty_note_zh",
  "honesty_pledge_zh",
  "limitations",
  "limitations_zh",
  "delay_label_zh",
  "primary_driver_zh",
  "detail_zh",
  "evidence_zh",
  "fact",
  "one_line_conclusion",
  "score_note",
  "data_note",
  "macro_blackout_banner",
  "banner_zh",
  "reason",
  "reason_zh",
  "note",
  "note_zh",
  "notes_zh",
  "disclaimer",
]);

const SAMPLE_TITLE_KEYS = new Set(["title", "title_zh"]);
const SAMPLE_NARRATIVE_KEY_EXCLUSIONS = new Set([
  "version",
  "version_tag",
  "theme_version",
  "expression",
  "formula",
  "composite_formula",
  "score_formula",
  "code_hash",
  "snapshot_id",
  "id",
  "symbol",
  "canonical_symbol",
  "name",
  "name_zh",
  "label",
  "key",
  "group",
  "market",
  "exchange",
  "currency",
  "timeframe",
  "interval",
  "action",
  "status",
  "type",
  "category",
]);
const SAMPLE_URL_KEYS = new Set([
  "url",
  "source_url",
  "official_reference_url",
]);

const SAMPLE_PRICE_KEYS = new Set([
  "price",
  "open",
  "high",
  "low",
  "close",
  "current_price",
  "current_close",
  "last_close",
  "live_price",
  "market_price",
  "spot",
  "spot_price",
  "price_high",
  "price_low",
  "price_max",
  "price_mid",
  "price_min",
  "previous_close",
  "prev_close",
  "confirm_close",
  "reference_close",
  "reference_price",
  "entry_price",
  "exit_price",
  "end_price",
  "start_price",
  "pivot_price",
  "fractal_high",
  "fractal_low",
  "poc_price",
  "dpoc_price",
  "anchor_price",
  "stop_price",
  "stop_loss",
  "trigger_price",
  "strike",
  "avg_cost",
  "cost_basis_base",
  "invalidation_price",
  "fifty_two_week_high",
  "fifty_two_week_low",
  "high_52w",
  "low_52w",
  "support_20d",
  "resistance_20d",
  "ma5",
  "ma20",
  "ma50",
  "ma60",
  "ma120",
  "atr_14",
  "p25_price",
  "p50_price",
  "p75_price",
  "spot_fx_rate",
  "entry_fx_rate",
]);

const SAMPLE_ZERO_KEYS = new Set([
  "change",
  "change_pct",
  "change_pct_raw",
  "change_percent",
  "change_1d_pct",
  "change_5d_pct",
  "change_bps",
  "return_1d_pct",
  "return_5d",
  "return_20d",
  "return_60d",
  "return_120d",
  "ret_pct",
  "net_return_pct",
  "realized_return_pct",
  "total_return_pct",
  "weighted_return_pct",
  "equal_weight_return_pct",
  "benchmark_return_pct",
  "oos_return_pct",
  "gap_pct",
  "rvol",
  "gap_score",
  "total_unrealized_pnl",
  "unrealized_pnl",
  "native_unrealized_pnl",
  "asset_alpha_pnl",
  "fx_translation_pnl",
  "pnl_percent",
  "base_return_pct",
  "dividend_yield",
]);

const SAMPLE_MARKET_NUMBER_KEY =
  /(price|open|high|low|close|vol|turnover|amount|change|return|pct|yield|ratio|score|cap|pe|pb|ps_|ev_|peg|roe|margin|revenue|income|debt|growth|volatility|drawdown|beta|vix|atr|rsi|ma\d|support|resistance|spread|sofr|cpi|unemployment|payroll|nav|cash|equity|pnl|value|delta|gamma|theta|vega|iv_|cvd|shares|weight|conviction|premium|strike|spot|fx_|fitness|win_rate|slippage|sharpe|brier|roc_|ece|probability|activity|rvol|gap|distance|divergence|rank_ic|net_edge|exposure|cost|realized|expected|corr|shrinkage)/i;

const SAMPLE_STRUCTURAL_NUMBER_KEYS = new Set([
  "id",
  "idx",
  "index",
  "bar_idx",
  "raw_idx",
  "source_bar_idx",
  "confirm_idx",
  "confirm_raw_idx",
  "start_idx",
  "end_idx",
  "pivot_idx",
  "cutoff_index",
  "bin_index",
  "m_idx",
  "step",
  "rank",
  "count",
  "total",
  "total_count",
  "total_symbols",
  "total_scanned",
  "evaluated_count",
  "failed_count",
  "matches_count",
  "notable_count",
  "bars_count",
  "raw_bars_count",
  "merged_bars_count",
  "sample_count",
  "sample_sessions",
  "days",
  "horizon_days",
  "days_to_expiry",
  "prediction_horizon_days",
  "minutes_to_release",
  "seconds",
]);

const REAL_SOURCE_MENTION =
  /(yahoo|yfinance|tencent|okx|binance|bybit|coinbase|coingecko|kraken|forexfactory|faireconomy|cboe|nasdaq|sec_edgar|sec\s*edgar|federal_reserve|federal\s*reserve|finra|nyfed|fred|stooq|stocktwits|polygon|finnhub|alpha\s*vantage|twelve\s*data|tiingo|eodhd|quandl|tushare|akshare|eastmoney|sina|longbridge|interactive\s*brokers|openbb|fmp|腾讯|芝加哥期权|纳斯达克|美国证监会|证监会|美联储|纽约联储|富途|长桥|东方财富|新浪)/i;

const RECORDED_TIMESTAMP =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/;
const RECORDED_DATE = /^\d{4}-\d{2}-\d{2}$/;
const RECORDED_MARKET_TEXT =
  /(?:[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[+-]?\d+(?:\.\d+)?\s*%|\b\d+(?:\.\d+)?\s*(?:USD|HKD|CNY|USDT|bps|倍|x|点)|\b\d+\.\d{2,}\b)/i;

function sampleDate(index = 0) {
  return new Date(SAMPLE_EPOCH_UTC + (index % 6) * SAMPLE_DAY_MS)
    .toISOString()
    .slice(0, 10);
}

function sampleSeriesPrice(key, index = 0) {
  const base = 100 + (index % 6) * 2;
  if (key === "open") return Number((base - 1).toFixed(2));
  if (key === "high") return Number((base + 2).toFixed(2));
  if (key === "low") return Number((base - 2).toFixed(2));
  if (key === "close") return Number((base + 0.5).toFixed(2));
  if (key === "volume") return 1_000_000 + (index % 6) * 100_000;
  return 100;
}

function sampleCodeHash(index = 0) {
  return (index % 16).toString(16).repeat(64).slice(0, 64);
}

function sampleMarketNumber(key, index = 0, path = []) {
  const normalized = key.toLowerCase();
  if (path.includes("weights")) return 0.1;
  if (path.includes("breakdown") || path.includes("components")) return 50;
  if (path.includes("fx_rates_per_usd")) return 1;
  if (path.includes("value_by_fx")) return 1_600;
  if (path.includes("correlation_grid")) return 0.25;
  if (path.includes("correlation_matrix")) {
    const symbolPath = path.filter((part) => !part.includes("correlation_matrix")).slice(-2);
    return symbolPath.length === 2 && symbolPath[0] === symbolPath[1] ? 1 : 0.25;
  }
  if (path.includes("multi_fx_totals")) {
    if (normalized.includes("holdings")) return 100_000;
    if (normalized.includes("cvar")) return 1_000;
    if (normalized.includes("equity") || normalized.includes("nav")) return 100_000;
  }
  if (SAMPLE_PRICE_KEYS.has(key)) return sampleSeriesPrice(key, index);
  if (SAMPLE_ZERO_KEYS.has(key)) return 0;
  if (normalized === "volume") return sampleSeriesPrice("volume", index);
  if (["buy_vol", "sell_vol", "total_vol", "leg_total_vol"].includes(normalized)) {
    return sampleSeriesPrice("volume", index);
  }
  if (normalized.includes("pnl")) return 0;
  if (normalized.includes("nav")) return 100_000;
  if (normalized === "debt_to_equity") return 0.5;
  if (normalized === "current_ratio") return 1.5;
  if (normalized.includes("corr")) return 0.25;
  if (normalized.includes("shrinkage")) return 0.5;
  if (
    normalized === "forward_pe" ||
    normalized === "pe_ttm" ||
    normalized === "ev_ebitda"
  ) {
    return 15;
  }
  if (normalized === "pb" || normalized === "ps_ttm") return 2;
  if (normalized.includes("growth")) return 0.1;
  if (normalized === "fcf_to_revenue") return 0.2;
  if (normalized.includes("income") || normalized.includes("revenue")) return 1_000_000_000;
  if (
    normalized === "cash_flow" ||
    normalized === "free_cash_flow" ||
    normalized === "operating_cash_flow"
  ) {
    return 100_000_000;
  }
  if (normalized === "total_equity" || normalized === "total_initial_capital") return 200_000;
  if (normalized === "equity_cny") return 720_000;
  if (
    normalized === "initial_capital" ||
    normalized === "current_equity" ||
    normalized === "peak_equity" ||
    normalized === "starting_cash" ||
    normalized === "equity" ||
    normalized === "equity_usd" ||
    normalized === "benchmark" ||
    normalized === "nav" ||
    normalized === "total_nav"
  ) {
    return 100_000;
  }
  if (
    normalized === "cash" ||
    normalized === "available_cash" ||
    normalized === "cash_balance"
  ) {
    return 98_400;
  }
  if (normalized === "holdings_value") return 1_600;
  if (normalized === "market_value") return 1_600;
  if (normalized === "cost_basis_base") return 1_500;
  if (normalized.includes("market_cap")) return 1_000_000_000;
  if (normalized.includes("cash") || normalized.includes("equity") || normalized.includes("nav")) {
    return 100_000;
  }
  if (normalized.includes("market_value") || normalized.includes("holdings_value")) return 1_000;
  if (normalized.includes("shares")) return 10;
  if (/(^|_)pe($|_)/.test(normalized) || normalized.includes("peg")) return 15;
  if (normalized.includes("pb")) return 2;
  if (normalized.includes("roe") || normalized.includes("margin") || normalized.includes("growth")) {
    return 0.1;
  }
  if (normalized.includes("yield")) return 4;
  if (normalized.includes("vix")) return 20;
  if (normalized.includes("beta") || normalized.includes("volatility")) return 1;
  if (normalized.includes("score") || normalized.includes("confidence")) return 50;
  if (normalized.includes("pct") || normalized.includes("ratio") || normalized.includes("return")) {
    return 0;
  }
  return 1;
}

function syntheticTextFor(key, sourceText, endpoint) {
  if (!sourceText) return sourceText;
  if (SAMPLE_URL_KEYS.has(key) || /^https?:\/\//i.test(sourceText)) {
    return "https://example.com/sample-fixture";
  }
  if (key === "markdown") {
    return "# 示例晨报\n\n本页仅使用合成测试数据，不包含真实行情、新闻或交易记录。";
  }
  if (key === "html") {
    return "<html><body><h1>示例晨报</h1><p>本页仅使用合成测试数据，不包含真实行情、新闻或交易记录。</p></body></html>";
  }
  if (SAMPLE_TITLE_KEYS.has(key)) {
    if (endpoint.includes("/anomalies") || endpoint.includes("/news")) {
      return "示例研究提醒（合成数据）";
    }
    return sourceText;
  }
  if (SAMPLE_TEXT_KEYS.has(key)) return SAMPLE_TEXT;
  return sourceText;
}

function sanitizeSourceString(value) {
  if (typeof value !== "string") return value;
  if (REAL_SOURCE_MENTION.test(value)) return SAMPLE_SOURCE_NAME;
  if (/^https?:\/\//i.test(value)) return "https://example.com/sample-fixture";
  return value;
}

function sanitizeSyntheticMarketValue(value, endpoint, key = "", index = 0, path = []) {
  if (Array.isArray(value)) {
    return value.map((item, itemIndex) =>
      sanitizeSyntheticMarketValue(item, endpoint, key, index + itemIndex, path),
    );
  }
  if (!value || typeof value !== "object") {
    if (typeof value === "number") {
      if (/_count$/.test(key) || key.endsWith("_symbols")) return value;
      if (SAMPLE_STRUCTURAL_NUMBER_KEYS.has(key)) return value;
      if (
        path.includes("fx_rates_per_usd") ||
        path.includes("value_by_fx") ||
        path.includes("correlation_grid") ||
        path.includes("correlation_matrix") ||
        path.includes("multi_fx_totals")
      ) {
        return sampleMarketNumber(key, index, path);
      }
      if (SAMPLE_ZERO_KEYS.has(key) || SAMPLE_PRICE_KEYS.has(key)) {
        return sampleMarketNumber(key, index, path);
      }
      if (SAMPLE_MARKET_NUMBER_KEY.test(key)) return sampleMarketNumber(key, index, path);
      return value;
    }
    if (typeof value !== "string") return value;

    if (SAMPLE_SOURCE_KEYS.has(key)) return SAMPLE_SOURCE_VALUE;
    if (SAMPLE_SOURCE_NAME_KEYS.has(key)) return SAMPLE_SOURCE_NAME;
    if (key === "code_hash") return sampleCodeHash(index);
    if (SAMPLE_QUALITY_KEYS.has(key)) return "SAMPLE";
    if (key === "source_tier" || key === "tier") return "SAMPLE";
    if (
      SAMPLE_NARRATIVE_NUMERIC_ENDPOINT.test(endpoint) &&
      !SAMPLE_NARRATIVE_KEY_EXCLUSIONS.has(key) &&
      RECORDED_MARKET_TEXT.test(value)
    ) {
      return SAMPLE_TEXT;
    }
    if (SAMPLE_TITLE_KEYS.has(key) || SAMPLE_TEXT_KEYS.has(key) || SAMPLE_URL_KEYS.has(key)) {
      if (
        SAMPLE_MARKET_TEXT_ENDPOINT.test(endpoint) ||
        endpoint.includes("/daily-brief") ||
        endpoint.includes("/data-catalog") ||
        endpoint.includes("/providers/catalog") ||
        endpoint.includes("/company-events") ||
        endpoint.includes("/short-otc")
      ) {
        return syntheticTextFor(key, value, endpoint);
      }
    }
    if (RECORDED_TIMESTAMP.test(value)) return SAMPLE_TIME;
    if (RECORDED_DATE.test(value)) return sampleDate(index);
    return sanitizeSourceString(value);
  }

  const isBar = ["date", "open", "high", "low", "close"].every((name) => name in value);
  const inSourceCollection = path.includes("sources") || path.includes("providers");
  const out = {};
  for (const [childKey, childValue] of Object.entries(value)) {
    if (isBar && childKey === "date") {
      out[childKey] = sampleDate(index);
      continue;
    }
    if (
      inSourceCollection &&
      ["name", "name_zh", "source_name", "source_label_zh"].includes(childKey)
    ) {
      out[childKey] = SAMPLE_SOURCE_NAME;
      continue;
    }
    if (
      inSourceCollection &&
      ["description", "description_zh", "origin", "plain_summary_zh", "limitations_zh", "delay_label_zh"].includes(
        childKey,
      )
    ) {
      out[childKey] = SAMPLE_TEXT;
      continue;
    }
    if (SAMPLE_SOURCE_LIST_KEYS.has(childKey)) {
      out[childKey] = Array.isArray(childValue) && childValue.length
        ? [SAMPLE_SOURCE_VALUE]
        : childValue;
      continue;
    }
    if (
      childKey === "id" &&
      (path.includes("live_provider_health") || path.includes("providers"))
    ) {
      out[childKey] = SAMPLE_SOURCE_VALUE;
      continue;
    }
    if (childKey === "cache_hit") {
      out[childKey] = false;
      continue;
    }
    if (childKey === "latency_ms") {
      out[childKey] = 1;
      continue;
    }
    out[childKey] = sanitizeSyntheticMarketValue(
      childValue,
      endpoint,
      childKey,
      index,
      path.concat(childKey),
    );
  }
  return out;
}

function sanitizeEmbeddedRecordedTimes(value) {
  if (typeof value !== "string") return value;
  return value
    .replace(
      /\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?/g,
      SAMPLE_TIME,
    )
    .replace(/\d{4}-\d{2}-\d{2}/g, SAMPLE_DATE);
}

function sampleProviderKey(key) {
  if (!REAL_SOURCE_MENTION.test(key)) return key;
  let hash = 0;
  for (const char of key) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return `fixture_source_${hash.toString(16).padStart(8, "0")}`;
}

function sanitizeFixtureMetadataValue(value, key = "", index = 0, path = []) {
  if (Array.isArray(value)) {
    return value.map((item) => sanitizeFixtureMetadataValue(item, key, index, path));
  }
  if (!value || typeof value !== "object") {
    if (typeof value !== "string") return value;
    if (!value) return value;
    if (SAMPLE_SOURCE_KEYS.has(key)) return SAMPLE_SOURCE_VALUE;
    if (SAMPLE_SOURCE_NAME_KEYS.has(key)) return SAMPLE_SOURCE_NAME;
    if (SAMPLE_QUALITY_KEYS.has(key)) return "SAMPLE";
    if (SAMPLE_SOURCE_LIST_KEYS.has(key) && REAL_SOURCE_MENTION.test(value)) {
      return SAMPLE_SOURCE_VALUE;
    }
    return sanitizeEmbeddedRecordedTimes(sanitizeSourceString(value));
  }

  const out = {};
  for (const [childKey, childValue] of Object.entries(value)) {
    const safeKey = sampleProviderKey(childKey);
    if (
      childKey === "id" &&
      (path.includes("live_provider_health") || path.includes("providers"))
    ) {
      out[safeKey] = SAMPLE_SOURCE_VALUE;
      continue;
    }
    if (SAMPLE_SOURCE_LIST_KEYS.has(childKey) && Array.isArray(childValue)) {
      out[safeKey] = childValue.length ? [SAMPLE_SOURCE_VALUE] : childValue;
      continue;
    }
    out[safeKey] = sanitizeFixtureMetadataValue(
      childValue,
      childKey,
      index,
      path.concat(childKey),
    );
  }
  return out;
}

function normalizeSyntheticCounts(value) {
  if (Array.isArray(value)) return value.map(normalizeSyntheticCounts);
  if (!value || typeof value !== "object") return value;
  const out = {};
  for (const [key, child] of Object.entries(value)) {
    out[key] = normalizeSyntheticCounts(child);
  }
  if (Array.isArray(out.items) && typeof out.count === "number") out.count = out.items.length;
  if (Array.isArray(out.accounts) && typeof out.count === "number") out.count = out.accounts.length;
  if (Array.isArray(out.groups) && typeof out.count === "number") out.count = out.groups.length;
  if (Array.isArray(out.quotes) && typeof out.count === "number") out.count = out.quotes.length;
  if (Array.isArray(out.l1_risk_exits) && typeof out.l1_count === "number") {
    out.l1_count = out.l1_risk_exits.length;
  }
  if (Array.isArray(out.l2_trade_opportunities) && typeof out.l2_count === "number") {
    out.l2_count = out.l2_trade_opportunities.length;
  }
  if (Array.isArray(out.l3_watchlist) && typeof out.l3_count === "number") {
    out.l3_count = out.l3_watchlist.length;
  }
  return out;
}

function sanitizeSyntheticMarketEndpoints(endpoints) {
  const out = {};
  for (const [endpoint, payload] of Object.entries(endpoints)) {
    const metadataSafe = sanitizeFixtureMetadataValue(payload);
    if (!SAMPLE_MARKET_ENDPOINT.test(endpoint) || endpoint === "/api/backtest/strategies") {
      out[endpoint] = metadataSafe;
      continue;
    }
    out[endpoint] = normalizeSyntheticCounts(
      sanitizeSyntheticMarketValue(metadataSafe, endpoint),
    );
  }
  return out;
}

export function assertFixturePrivacy(payload) {
  const text = JSON.stringify(payload);
  const lower = text.toLowerCase();
  if (REAL_SOURCE_MENTION.test(text)) {
    throw new Error("fixture still contains a recorded upstream source name");
  }
  for (const sentinel of [
    "205874.7",
    "150.57",
    "262985282",
    "99,472.53",
    "59616.00",
    "1334166.58",
    "200160.02",
    "222361.1",
    "207039.17",
    "226256994304",
    "c8547cccf0f2eb1929ad6a4efae11d51cabdb44deed07e8ba91fbd59a960da74",
    "cdbc015db63fd0dd4c9b4ec40b8f69bb2344121346cb64efcb027bc68694a9e2",
  ]) {
    if (text.includes(sentinel)) {
      throw new Error(`fixture still contains recorded market value ${sentinel}`);
    }
  }
  if (/\b2026-12-0[1-9]T\d{2}:\d{2}/.test(text)) {
    throw new Error("fixture still contains a recorded live timestamp");
  }
  for (const match of text.matchAll(/[A-Z0-9._%+-]+@([A-Z0-9.-]+\.[A-Z]{2,})/gi)) {
    const domain = match[1].toLowerCase();
    if (
      domain !== "example.com" &&
      domain !== "example.invalid" &&
      !domain.endsWith(".example.com") &&
      !domain.endsWith(".example.invalid")
    ) {
      throw new Error("fixture still contains a non-placeholder email address");
    }
  }
  if (
    /(?:^|[\\"'\s])(?:\/Users\/|\/home\/|\/private\/tmp\/|\/var\/folders\/|[A-Za-z]:\\\\Users\\\\)/i.test(
      text,
    )
  ) {
    throw new Error("fixture still contains an absolute filesystem path");
  }
  if (
    /\b(?:sk-|re_|ghp_|github_pat_|xox[baprs]-|AKIA[0-9A-Z]{16})[\w.-]{12,}/.test(
      text,
    ) ||
    /Bearer\s+[\w._~+/=-]{16,}/i.test(text)
  ) {
    throw new Error("fixture still contains a credential-like token");
  }
  if (!lower.includes("fixture_sample") || !lower.includes("synthetic")) {
    throw new Error("fixture is missing explicit FIXTURE/SAMPLE markers");
  }
}

function sampleAccount() {
  const position = {
    symbol: "AAPL",
    market: "us_equity",
    currency: "USD",
    quantity: 10,
    avg_cost: 150,
    market_price: 160,
    market_value: 1600,
    unrealized_pnl: 100,
    pnl_percent: 6.67,
  };
  return {
    id: 9001,
    name: "示例模拟账户",
    broker: "local_paper",
    environment: "PAPER",
    access_mode: "READ_ONLY_PAPER",
    status: "ACTIVE",
    is_default: true,
    credentials_masked: {},
    has_credentials: false,
    config: {},
    last_sync_at: SAMPLE_TIME,
    last_error: null,
    latest_snapshot: {
      id: 9001,
      account_id: 9001,
      base_currency: "USD",
      total_equity: 100000,
      available_cash: 98400,
      holdings_value: 1600,
      unrealized_pnl: 100,
      balances: [
        {
          currency: "USD",
          total: 100000,
          available: 98400,
          frozen: 0,
          usd_equivalent: 100000,
        },
      ],
      positions: [position],
      synced_at: SAMPLE_TIME,
    },
    created_at: SAMPLE_TIME,
    updated_at: SAMPLE_TIME,
  };
}

function sampleRiskPolicy() {
  return {
    execution_mode: "READ_ONLY_PAPER",
    kill_switch_active: false,
    kill_switch_reason: null,
    max_daily_loss_pct: 4,
    max_gross_exposure_pct: 95,
    live_unlocked: false,
    kill_switch_triggered_at: null,
    max_risk_per_trade_pct: 1.5,
    max_position_pct: 40,
    halve_drawdown_pct: 5,
    max_total_drawdown_pct: 10,
    max_adv_pct: 2,
    max_daily_orders: 50,
    pending_order_ttl_minutes: 60,
    require_stop_loss: false,
    symbol_whitelist: [],
    live_unlocked_at: null,
    hard_limit_bounds: {
      max_risk_per_trade_pct: [0.1, 5],
      max_position_pct: [1, 50],
      max_gross_exposure_pct: [10, 100],
      max_daily_loss_pct: [0.5, 15],
      halve_drawdown_pct: [1, 25],
      max_total_drawdown_pct: [2, 30],
      max_adv_pct: [0.1, 20],
      max_daily_orders: [1, 100],
      pending_order_ttl_minutes: [5, 1440],
    },
    updated_at: SAMPLE_TIME,
  };
}

function sampleDeployment(index = 0) {
  const ordinal = index + 1;
  return {
    id: 9100 + ordinal,
    visibility: "PUBLIC",
    name_zh: `示例模拟策略 ${String(ordinal).padStart(2, "0")}`,
    version_id: 9200 + ordinal,
    version_tag: `sample-v${ordinal}`,
    version_verdict: "PASS",
    code_hash: `${String(ordinal).padStart(2, "0")}`.repeat(32).slice(0, 64),
    kind: "dsl_cross_section",
    mode: "VIRTUAL_PAPER",
    classification: "FORMAL",
    universe_ref: "pool:US",
    benchmark_symbol: "QQQ",
    timeframe: "1d",
    initial_capital: 100000,
    cash: 98400,
    current_equity: 100000,
    total_return_pct: 0,
    peak_equity: 100000,
    max_drawdown_pct: 0,
    max_allowed_dd_pct: 20,
    realistic_costs: true,
    status: "RUNNING",
    guardian_state: "HEALTHY",
    guardian_reason_zh: "确定性测试示例，不代表真实账户。",
    last_watermark_date: SAMPLE_DATE,
    total_evaluations: 10,
    total_signals: 0,
    total_virtual_trades: 0,
    last_evaluated_at: SAMPLE_TIME,
    last_summary_zh: "确定性测试示例，当前未使用私人账户数据。",
    is_archived: false,
    account_currency: "USD",
    equity_usd: 100000,
    equity_cny: 720000,
    created_at: SAMPLE_TIME,
    updated_at: SAMPLE_TIME,
    consecutive_elim_days: 0,
    last_elim_check_date: null,
  };
}

function sampleSignal(index = 0) {
  const ordinal = index + 1;
  const [symbol, symbolName] = SAFE_WATCHLIST[index % 3];
  const deployment = sampleDeployment(index % 2);
  return {
    id: 9300 + ordinal,
    signal_uid: `sample-signal-${String(ordinal).padStart(2, "0")}`,
    deployment_id: deployment.id,
    version_id: deployment.version_id,
    version_tag: deployment.version_tag,
    strategy_name_zh: deployment.name_zh,
    classification: index % 3 === 0 ? "RESEARCH_OBSERVE" : "FORMAL",
    symbol,
    symbol_name: symbolName,
    market: "US",
    timeframe: "1d",
    bar_date: SAMPLE_DATE,
    valid_until_date: "2026-01-09",
    action: index % 2 === 0 ? "ENTRY" : "HOLD",
    prev_weight_pct: 0,
    target_weight_pct: 10,
    reference_price: 100,
    price_kind: "CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
    invalidation_price: 95,
    data_quality: "SAMPLE",
    opportunity_status: "NEW",
    execution_status: "VIRTUAL_PENDING",
    delivery_status: "NOT_CONFIGURED",
    outcome_status: "PENDING_WINDOW",
    entry_eval_price: null,
    ret_1d_pct: null,
    ret_5d_pct: null,
    ret_20d_pct: null,
    mfe_20d_pct: null,
    mae_20d_pct: null,
    reason_zh: "确定性测试示例信号，不代表真实行情或成交。",
    detail_5part: {
      why_triggered_zh: "确定性测试示例信号。",
      reliability_zh: "示例数据，仅用于布局与像素回归。",
      how_to_observe_zh: "不连接真实账户，不执行真实下单。",
      account_plan_zh: "虚拟示例账户，实盘保持锁定。",
      posterior_outcome_zh: "等待示例窗口，不构成投资结论。",
    },
    created_at: SAMPLE_TIME,
    updated_at: SAMPLE_TIME,
  };
}

function sanitizeActiveSignalItem(item) {
  if (!item || typeof item !== "object" || Array.isArray(item)) return item;
  return {
    ...item,
    price: 100,
    change_percent: 0,
    price_as_of: SAMPLE_TIME,
  };
}

function sanitizeOperationalDomains(endpoints) {
  const out = { ...endpoints };
  const account = sampleAccount();

  if (out["/api/signals/active"]) {
    out["/api/signals/active"] = {
      ...out["/api/signals/active"],
      account_equity: 100000,
      as_of: SAMPLE_TIME,
      l1_risk_exits: (out["/api/signals/active"].l1_risk_exits || []).map(
        sanitizeActiveSignalItem,
      ),
      l2_trade_opportunities: (
        out["/api/signals/active"].l2_trade_opportunities || []
      ).map(sanitizeActiveSignalItem),
      l3_watchlist: (out["/api/signals/active"].l3_watchlist || []).map(
        sanitizeActiveSignalItem,
      ),
      failed_count: 0,
      errors: [],
    };
  }

  if (out["/api/trading/accounts"]) {
    out["/api/trading/accounts"] = {
      ...out["/api/trading/accounts"],
      count: 1,
      accounts: [account],
    };
  }
  if (out["/api/trading/portfolio/overview"]) {
    const snapshot = account.latest_snapshot;
    out["/api/trading/portfolio/overview"] = {
      ...out["/api/trading/portfolio/overview"],
      as_of: SAMPLE_TIME,
      accounts_count: 1,
      totals_by_currency: {
        USD: {
          total_equity: snapshot.total_equity,
          available_cash: snapshot.available_cash,
          holdings_value: snapshot.holdings_value,
          unrealized_pnl: snapshot.unrealized_pnl,
        },
      },
      positions: snapshot.positions.map((position) => ({
        ...position,
        account_id: account.id,
        account_name: account.name,
        broker: account.broker,
        environment: account.environment,
      })),
      accounts: [account],
      pending_confirm_count: 0,
      risk_policy: sampleRiskPolicy(),
    };
  }
  if (out["/api/engine/deployments"]) {
    const items = [sampleDeployment(0), sampleDeployment(1)];
    out["/api/engine/deployments"] = {
      ...out["/api/engine/deployments"],
      count: items.length,
      running_count: items.length,
      guardian_alert_count: 0,
      items,
    };
    for (const [index, deployment] of items.entries()) {
      out[`/api/engine/deployments/${deployment.id}/virtual-account`] = {
        deployment,
        positions: [],
        orders: [],
        equity_curve: [
          {
            date: "2026-01-02",
            cash: 100000,
            holdings_value: 0,
            equity: 100000,
            benchmark: 100000,
            drawdown_pct: 0,
            holdings_count: 0,
          },
          {
            date: SAMPLE_DATE,
            cash: 100000,
            holdings_value: 0,
            equity: 100000,
            benchmark: 100000,
            drawdown_pct: 0,
            holdings_count: 0,
          },
        ],
        signals: [sampleSignal(index)],
        disclosures_zh: [
          "确定性测试示例账户，仅用于布局与像素回归，不代表真实账户、行情或成交。",
        ],
      };
    }
  }
  if (out["/api/engine/formal-signals"]) {
    const items = [sampleSignal(0), sampleSignal(1), sampleSignal(2)];
    out["/api/engine/formal-signals"] = {
      ...out["/api/engine/formal-signals"],
      count: items.length,
      formal_active_count: 2,
      research_active_count: 1,
      posterior_stats: {
        evaluated_5d_count: 0,
        win_rate_5d_pct: null,
        avg_ret_5d_pct: null,
        evaluated_20d_count: 0,
        win_rate_20d_pct: null,
        avg_ret_20d_pct: null,
      },
      items,
    };
  }
  if (out["/api/engine/deployments/deviation-audit"]) {
    out["/api/engine/deployments/deviation-audit"] = {
      virtual_execution_audit: {
        total_orders: 0,
        filled_count: 0,
        rejected_count: 0,
        avg_open_slippage_bps: null,
        max_open_slippage_bps: null,
        avg_signal_to_fill_bps: null,
        rejection_breakdown: {},
      },
      oms_strategy_slippage: [],
      recent_oms_fills: [],
      position_ownership: [],
      guardian_alerts: [],
    };
  }
  if (out["/api/engine/autopilot/status"]) {
    const deployments = [sampleDeployment(0), sampleDeployment(1)];
    out["/api/engine/autopilot/status"] = {
      ...out["/api/engine/autopilot/status"],
      fleet_count: deployments.length,
      running_count: deployments.length,
      paused_count: 0,
      guardian_alert_count: 0,
      total_initial_capital: 200000,
      total_equity: 200000,
      total_pnl: 0,
      total_initial_capital_cny: 1440000,
      total_equity_cny: 1440000,
      total_pnl_cny: 0,
      total_return_pct: 0,
      worst_drawdown_pct: 0,
      portfolio_max_drawdown_pct: 0,
      total_virtual_trades: 0,
      active_opportunities_count: 3,
      formal_active_count: 2,
      research_active_count: 1,
      rejected_orders_count: 0,
      filled_orders_count: 0,
      latest_watermark_date: SAMPLE_DATE,
      last_evaluated_at: SAMPLE_TIME,
      deployments,
      recent_signals: [sampleSignal(0), sampleSignal(1), sampleSignal(2)],
      recent_orders: [],
      headline_plain_zh: "确定性测试示例舰队，不代表真实账户或成交。",
    };
  }
  if (out["/api/signals/portfolio"]) {
    const snapshot = account.latest_snapshot;
    out["/api/signals/portfolio"] = {
      ...out["/api/signals/portfolio"],
      account_available: true,
      cash: snapshot.available_cash,
      starting_cash: 100000,
      holdings_value: snapshot.holdings_value,
      total_nav: snapshot.total_equity,
      total_unrealized_pnl: snapshot.unrealized_pnl,
      asset_alpha_pnl: snapshot.unrealized_pnl,
      fx_translation_pnl: 0,
      realized_return_pct: 0,
      holdings: snapshot.positions.map((position) => ({
        symbol: position.symbol,
        currency: position.currency,
        display_currency: "USD",
        shares: position.quantity,
        avg_cost: position.avg_cost,
        current_price: position.market_price,
        native_market_value: position.market_value,
        native_unrealized_pnl: position.unrealized_pnl,
        market_value: position.market_value,
        cost_basis_base: position.quantity * position.avg_cost,
        unrealized_pnl: position.unrealized_pnl,
        asset_alpha_pnl: position.unrealized_pnl,
        fx_translation_pnl: 0,
        fx_basis: "SAMPLE",
        spot_fx_rate: 1,
        entry_fx_rate: 1,
        pnl_percent: position.pnl_percent,
        base_return_pct: position.pnl_percent,
        price_quality: "SAMPLE",
        price_as_of: SAMPLE_TIME,
      })),
      recent_orders: [],
      price_errors: [],
      as_of: SAMPLE_TIME,
    };
  }
  if (out["/api/qp/session"]) {
    out["/api/qp/session"] = {
      authenticated: true,
      gateway_auth_enabled: false,
      role: "local_owner",
      access_tier: "FIXTURE_READ_ONLY",
      runtime_mode: "development",
      can_access_private: true,
      can_mutate: false,
      can_mutate_local_research: false,
      can_execute_live: false,
      user: null,
    };
  }
  return out;
}

function sanitizeWatchlistItem(item, index) {
  if (!item || typeof item !== "object" || Array.isArray(item)) return item;
  const [symbol, name] = SAFE_WATCHLIST[index % SAFE_WATCHLIST.length];
  return {
    ...item,
    symbol,
    canonical_symbol: symbol,
    name,
    group: SAFE_GROUPS[index % SAFE_GROUPS.length].name,
    note: "",
    pinned: index < 2,
    in_portfolio: false,
    holding_quantity: 0,
  };
}

function sanitizeGroup(group, index) {
  const safe = SAFE_GROUPS[index % SAFE_GROUPS.length];
  const safeId = `sample-group-${String(index + 1).padStart(2, "0")}`;
  return {
    ...(group && typeof group === "object" && !Array.isArray(group) ? group : {}),
    id: safeId,
    group_id: safeId,
    name: safe.name,
    label_zh: safe.name,
    description: safe.description,
    description_zh: safe.description,
    symbols: [...safe.members],
    count: safe.members.length,
  };
}

function collectPrivateGroupNames(value, names = new Set()) {
  if (Array.isArray(value)) {
    for (const item of value) collectPrivateGroupNames(item, names);
    return names;
  }
  if (!value || typeof value !== "object") return names;
  for (const [key, child] of Object.entries(value)) {
    if (key === "groups" && Array.isArray(child)) {
      for (const group of child) {
        if (group && typeof group === "object" && typeof group.name === "string" && group.name.trim()) {
          names.add(group.name);
        }
      }
    }
    if (key === "group" && typeof child === "string" && child.trim()) names.add(child);
    collectPrivateGroupNames(child, names);
  }
  return names;
}

function rewrite(value, groupMapping) {
  if (Array.isArray(value)) return value.map((item) => rewrite(item, groupMapping));
  if (!value || typeof value !== "object") {
    if (typeof value === "string" && groupMapping.has(value)) return groupMapping.get(value);
    return value;
  }

  const out = {};
  for (const [key, child] of Object.entries(value)) {
    if (key === "groups" && Array.isArray(child)) {
      out[key] = child.map(sanitizeGroup);
      continue;
    }
    if (key === "watchlist_groups" && Array.isArray(child)) {
      out[key] = child.map(sanitizeGroup);
      continue;
    }
    if (key === "watchlist" && child && typeof child === "object" && Array.isArray(child.items)) {
      out[key] = {
        ...child,
        items: child.items.map(sanitizeWatchlistItem),
        count: child.items.length,
        persisted: false,
      };
      continue;
    }
    if (key === "items" && Array.isArray(child) && Array.isArray(value.items) && "persisted" in value) {
      out[key] = child.map(sanitizeWatchlistItem);
      continue;
    }
    if (key === "undisclosed_symbols" && Array.isArray(child)) {
      out[key] = SAFE_WATCHLIST.slice(0, Math.min(child.length, SAFE_WATCHLIST.length)).map(([symbol]) => symbol);
      continue;
    }
    if (key === "group" && typeof child === "string" && groupMapping.has(child)) {
      out[key] = groupMapping.get(child);
      continue;
    }
    out[key] = rewrite(child, groupMapping);
  }
  return out;
}

function normalizeDerivedCounts(value) {
  if (Array.isArray(value)) return value.map(normalizeDerivedCounts);
  if (!value || typeof value !== "object") return value;
  const out = {};
  for (const [key, child] of Object.entries(value)) {
    out[key] = normalizeDerivedCounts(child);
  }
  if (Array.isArray(out.groups) && typeof out.count === "number") out.count = out.groups.length;
  if (Array.isArray(out.watchlist_groups) && typeof out.watchlist_total === "number") {
    out.watchlist_total = PUBLIC_WATCHLIST_TOTAL;
  }
  if (Array.isArray(out.items) && typeof out.count === "number" && "persisted" in out) {
    out.count = out.items.length;
  }
  if (Array.isArray(out.undisclosed_symbols) && typeof out.undisclosed_count === "number") {
    out.undisclosed_count = out.undisclosed_symbols.length;
  }
  return out;
}

const READ_ONLY_FALSE_KEYS = new Set([
  "can_execute_live",
  "can_submit_live_order",
  "live_channel_enabled",
  "live_trading_unlocked",
  "live_unlocked",
]);

const READ_ONLY_TRUE_KEYS = new Set([
  "live_trading_locked",
  "requires_second_confirmation",
]);

function enforceReadOnlySafety(value) {
  if (Array.isArray(value)) return value.map(enforceReadOnlySafety);
  if (!value || typeof value !== "object") return value;

  const out = {};
  for (const [key, child] of Object.entries(value)) {
    if (READ_ONLY_FALSE_KEYS.has(key)) {
      out[key] = false;
      continue;
    }
    if (READ_ONLY_TRUE_KEYS.has(key)) {
      out[key] = true;
      continue;
    }
    if (key === "live_restriction_reason") {
      out[key] = child ? "VISUAL_FIXTURE_READ_ONLY" : child;
      continue;
    }
    if (key === "delivery_stage" || key === "latest_delivery_stage") {
      out[key] = child === "PROVIDER_ACCEPTED" ? "NOT_CONFIGURED" : child;
      continue;
    }
    if (key === "email_configured") {
      out[key] = false;
      continue;
    }
    out[key] = enforceReadOnlySafety(child);
  }
  return out;
}

export function sanitizeFixturePayload(payload) {
  const groupNames = [...collectPrivateGroupNames(payload.endpoints || {})].sort();
  const groupMapping = new Map(
    groupNames.map((name, index) => [name, SAFE_GROUPS[index % SAFE_GROUPS.length].name]),
  );
  const sanitized = {
    ...payload,
    __comment__:
      "确定性合成测试数据（由脱敏脚本生成，不包含录制行情、成交量、新闻原文、账户净值或真实上游来源标识）。价格、时间、来源和状态均显式标记为 FIXTURE/SAMPLE，仅用于布局合同与像素基线，不代表真实行情、成交、新闻或投资建议。重新生成：node e2e/support/sanitize-fixtures.mjs",
    generated_from: "deterministic synthetic fixture; no live or recorded market payload retained",
    endpoints: sanitizeSyntheticMarketEndpoints(
      sanitizeOperationalDomains(
        enforceReadOnlySafety(
          normalizeDerivedCounts(rewrite(payload.endpoints || {}, groupMapping)),
        ),
      ),
    ),
  };
  assertFixturePrivacy(sanitized);
  return sanitized;
}
