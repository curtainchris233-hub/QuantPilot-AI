/**
 * Shared smart symbol inference, cross-market formatting, and unified Chinese
 * business labels so the system infers everything it can and speaks one clear
 * language across all 9 routes.
 */

export const RECENT_SYMBOLS_KEY = "qp.recentSymbols";
export const BASE_CURRENCY_KEY = "qp.baseCurrency";

export type DisplayCurrency = "CNY" | "USD" | "HKD";

export function readSavedBaseCurrency(fallback: DisplayCurrency = "CNY"): DisplayCurrency {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = (window.localStorage.getItem(BASE_CURRENCY_KEY) || "").trim().toUpperCase();
    if (raw === "CNY" || raw === "USD" || raw === "HKD") return raw;
  } catch {
    /* ignore */
  }
  return fallback;
}

export function saveBaseCurrency(ccy: DisplayCurrency): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(BASE_CURRENCY_KEY, ccy);
  } catch {
    /* ignore */
  }
}

export function convertViaUsdRates(
  amount: number | null | undefined,
  fromCurrency?: string | null,
  toCurrency?: string | null,
  ratesPerUsd?: Record<string, number> | null,
): number | null {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return null;
  const src = (fromCurrency || "USD").trim().toUpperCase();
  const dst = (toCurrency || "USD").trim().toUpperCase();
  if (src === dst) return amount;
  const fallback: Record<string, number> = { USD: 1, USDT: 1, USDC: 1, CNY: 7.22, HKD: 7.78 };
  const table = ratesPerUsd && Object.keys(ratesPerUsd).length > 0 ? ratesPerUsd : fallback;
  const rSrc = table[src] ?? fallback[src] ?? 1;
  const rDst = table[dst] ?? fallback[dst] ?? 1;
  if (rSrc <= 0 || rDst <= 0) return amount;
  return (amount / rSrc) * rDst;
}

export type PopularSymbolOption = {
  symbol: string;
  name: string;
  market: "美股" | "港股" | "A 股" | "加密";
  aliases: string[];
};

export const POPULAR_SYMBOLS: PopularSymbolOption[] = [
  { symbol: "NVDA", name: "英伟达 NVIDIA", market: "美股", aliases: ["nvidia", "英伟达", "芯片", "ai"] },
  { symbol: "AAPL", name: "苹果 Apple", market: "美股", aliases: ["apple", "苹果"] },
  { symbol: "MSFT", name: "微软 Microsoft", market: "美股", aliases: ["microsoft", "微软"] },
  { symbol: "TSLA", name: "特斯拉 Tesla", market: "美股", aliases: ["tesla", "特斯拉"] },
  { symbol: "AVGO", name: "博通 Broadcom", market: "美股", aliases: ["broadcom", "博通", "光通信"] },
  { symbol: "AMD", name: "超威半导体 AMD", market: "美股", aliases: ["amd", "超威"] },
  { symbol: "META", name: "Meta Platforms", market: "美股", aliases: ["meta", "facebook", "脸书"] },
  { symbol: "GOOGL", name: "谷歌 Alphabet", market: "美股", aliases: ["google", "alphabet", "谷歌"] },
  { symbol: "AMZN", name: "亚马逊 Amazon", market: "美股", aliases: ["amazon", "亚马逊"] },
  { symbol: "SPY", name: "标普 500 ETF", market: "美股", aliases: ["标普", "sp500", "s&p"] },
  { symbol: "QQQ", name: "纳指 100 ETF", market: "美股", aliases: ["纳指", "nasdaq"] },
  { symbol: "0700.HK", name: "腾讯控股", market: "港股", aliases: ["tencent", "腾讯", "0700", "700"] },
  { symbol: "9988.HK", name: "阿里巴巴-W", market: "港股", aliases: ["alibaba", "阿里", "巴巴", "9988"] },
  { symbol: "3690.HK", name: "美团-W", market: "港股", aliases: ["meituan", "美团", "3690"] },
  { symbol: "1810.HK", name: "小米集团-W", market: "港股", aliases: ["xiaomi", "小米", "1810"] },
  { symbol: "600519.SH", name: "贵州茅台", market: "A 股", aliases: ["moutai", "茅台", "600519"] },
  { symbol: "300750.SZ", name: "宁德时代", market: "A 股", aliases: ["catl", "宁德", "300750"] },
  { symbol: "000858.SZ", name: "五粮液", market: "A 股", aliases: ["五粮液", "000858"] },
  { symbol: "510300.SH", name: "沪深 300 ETF", market: "A 股", aliases: ["沪深300", "hs300", "510300"] },
  { symbol: "BTC-USDT", name: "比特币 Bitcoin", market: "加密", aliases: ["btc", "bitcoin", "比特币"] },
  { symbol: "ETH-USDT", name: "以太坊 Ethereum", market: "加密", aliases: ["eth", "ethereum", "以太坊"] },
  { symbol: "SOL-USDT", name: "Solana", market: "加密", aliases: ["sol", "solana"] },
];

/** Infer display currency from symbol suffix when backend payload omits currency. */
export function inferCurrencyFromSymbol(symbol?: string | null, explicit?: string | null): string {
  if (explicit && explicit.trim()) return explicit.trim().toUpperCase();
  const s = (symbol || "").trim().toUpperCase();
  if (!s) return "USD";
  if (s.endsWith(".HK")) return "HKD";
  if (s.endsWith(".SH") || s.endsWith(".SS") || s.endsWith(".SZ") || s.endsWith(".BJ")) return "CNY";
  if (/^\d{6}$/.test(s)) return "CNY";
  if (s.endsWith("-USDT") || s.endsWith("/USDT") || s.endsWith("-USDC")) return "USD";
  return "USD";
}

/** Infer human-readable market label from symbol or market code. */
export function inferMarketLabel(symbolOrMarket?: string | null): string {
  const s = (symbolOrMarket || "").trim().toUpperCase();
  if (!s) return "美股";
  if (s === "US" || s === "US_EQUITY") return "美股";
  if (s === "HK" || s === "HK_EQUITY" || s.endsWith(".HK")) return "港股";
  if (s === "CN" || s === "A_SHARE" || s === "CN_EQUITY" || /\.(SH|SS|SZ|BJ)$/.test(s) || /^\d{6}$/.test(s)) {
    return "A 股";
  }
  if (s === "CRYPTO" || s === "CRYPTO_SPOT" || s.includes("-USDT") || s.includes("-USD")) return "加密";
  return "美股";
}

/**
 * Smart symbol normalizer: turns bare Chinese / HK numeric codes or aliases into
 * canonical ticker symbols so users don't have to memorize suffixes.
 */
export function normalizeSymbolInput(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";

  const lower = trimmed.toLowerCase();
  const byAlias = POPULAR_SYMBOLS.find(
    (p) =>
      p.symbol.toLowerCase() === lower ||
      p.name.toLowerCase() === lower ||
      p.aliases.some((a) => a === lower),
  );
  if (byAlias) return byAlias.symbol;

  const upper = trimmed.toUpperCase();
  if (upper === "BTC" || upper === "BTCUSD") return "BTC-USDT";
  if (upper === "ETH" || upper === "ETHUSD") return "ETH-USDT";
  if (upper === "SOL" || upper === "SOLUSD") return "SOL-USDT";
  // 6-digit Mainland China A-share code
  if (/^\d{6}$/.test(upper)) {
    if (upper.startsWith("6") || upper.startsWith("5")) return `${upper}.SH`;
    if (upper.startsWith("8") || upper.startsWith("4") || upper.startsWith("92")) return `${upper}.BJ`;
    return `${upper}.SZ`;
  }
  // 4- or 5-digit Hong Kong stock code (e.g. 0700 -> 0700.HK, 700 -> 0700.HK)
  if (/^\d{3,5}$/.test(upper)) {
    return `${upper.padStart(4, "0")}.HK`;
  }
  return upper;
}

/**
 * Validate whether user input corresponds to a plausible cross-market ticker symbol
 * before navigating or persisting to recentSymbols (blocks invalid strings like ZZZZ999).
 */
export function isValidNavigableSymbol(raw: string): {
  valid: boolean;
  normalized: string;
  reason?: string;
} {
  const normalized = normalizeSymbolInput(raw);
  if (!normalized) {
    return { valid: false, normalized: "", reason: "请输入股票代码或名称" };
  }
  if (POPULAR_SYMBOLS.some((p) => p.symbol === normalized)) {
    return { valid: true, normalized };
  }
  const isUsTicker = /^[A-Z]{1,5}([.-][A-Z]{1,2})?$/.test(normalized);
  const isIndex = /^\^[A-Z0-9]{1,8}$/.test(normalized);
  const isHkTicker = /^\d{4,5}\.HK$/.test(normalized);
  const isCnTicker = /^\d{6}\.(SH|SS|SZ|BJ)$/.test(normalized);
  const isCryptoPair = /^[A-Z0-9]{2,10}-(USD|USDT|USDC)$/.test(normalized);
  if (isUsTicker || isIndex || isHkTicker || isCnTicker || isCryptoPair) {
    return { valid: true, normalized };
  }
  return {
    valid: false,
    normalized,
    reason: `未识别标的代码「${raw.trim()}」，支持美股（NVDA）、港股（0700.HK）、A股（600519.SH）或加密（BTC-USDT）。`,
  };
}

/** Preserve current research/trend/predictions context when clicking recent symbols (P1-09). */
export function contextualSymbolHref(symbol: string, pathname: string): string {
  const enc = encodeURIComponent(symbol.trim().toUpperCase());
  if (pathname.startsWith("/research")) return `/predictions?view=report&symbol=${enc}`;
  if (pathname.startsWith("/trend")) return `/trend?symbol=${enc}`;
  if (pathname.startsWith("/predictions")) return `/predictions?symbol=${enc}`;
  return `/stock/${enc}`;
}

export function contextualSymbolModuleLabel(pathname: string): string {
  if (pathname.startsWith("/research")) return "AI 研报";
  if (pathname.startsWith("/trend")) return "K 线趋势";
  if (pathname.startsWith("/predictions")) return "量化分析";
  return "个股详情";
}

/** Collapse accidental double Chinese/ASCII periods (P2-02). */
export function sanitizeDoublePeriods(text?: string | null): string {
  if (!text) return "";
  return text.replace(/。{2,}/g, "。").replace(/\.。/g, "。");
}

export function ensureSentencePeriod(text?: string | null): string {
  const cleaned = sanitizeDoublePeriods(text).trim();
  if (!cleaned) return "";
  if (/[。！？.!?]$/.test(cleaned)) return cleaned;
  return `${cleaned}。`;
}

/** Read the user's most recently inspected symbol so subpages preserve context. */
export function getLastSymbol(fallback = "NVDA"): string {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(RECENT_SYMBOLS_KEY);
    if (!raw) return fallback;
    const arr = JSON.parse(raw);
    if (Array.isArray(arr)) {
      const validFirst = arr.find(
        (x) => typeof x === "string" && isValidNavigableSymbol(x).valid,
      );
      if (typeof validFirst === "string") {
        return isValidNavigableSymbol(validFirst).normalized;
      }
    }
  } catch {
    /* ignore */
  }
  return fallback;
}

/** Remember a valid symbol in localStorage (max 8) so navigation stays contextual. */
export function rememberSymbolGlobal(symbol: string): string[] {
  const check = isValidNavigableSymbol(symbol);
  if (!check.valid || typeof window === "undefined") return [];
  const clean = check.normalized;
  try {
    const prevRaw = window.localStorage.getItem(RECENT_SYMBOLS_KEY);
    const prev: string[] = prevRaw ? JSON.parse(prevRaw) : [];
    const sanitizedPrev = Array.isArray(prev)
      ? prev.filter((x) => typeof x === "string" && isValidNavigableSymbol(x).valid)
      : [];
    const next = [clean, ...sanitizedPrev.filter((x) => x !== clean)].slice(0, 8);
    window.localStorage.setItem(RECENT_SYMBOLS_KEY, JSON.stringify(next));
    return next;
  } catch {
    return [clean];
  }
}

/** Unsigned percentage formatter for rates (Win Rate, Volatility, Weights) — never adds "+". */
export function fmtRate(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

/** Unified Risk/Reward formatter across the entire platform: "2.50 : 1" (reward : risk). */
export function fmtRiskReward(ratio: number | null | undefined, digits = 2): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio) || ratio <= 0) return "—";
  return `${ratio.toFixed(digits)} : 1`;
}

/** Relative human-readable Chinese timestamp ("刚刚" / "12 分钟前" / "昨天 15:30"). */
export function relativeTimeZh(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
  if (diffSec < 60) return "刚刚";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} 小时前`;
  const diffDay = Math.floor(diffHr / 24);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (diffDay === 1) return `昨天 ${hh}:${mm}`;
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${mo}-${dd} ${hh}:${mm}`;
}

/** Unified Chinese dictionaries replacing raw backend English enums. */
export const ORDER_STATUS_ZH: Record<string, string> = {
  FILLED: "已成交",
  PARTIALLY_FILLED: "部分成交",
  SUBMITTED: "已报单",
  PENDING_CONFIRM: "待人工确认",
  PENDING: "待复核",
  REJECTED: "风控拒单",
  RISK_REJECTED: "风控拒单",
  VETO_BLOCKED: "黑天鹅拦截",
  LAWS_BLOCKED: "交易法则拦截",
  CANCELLED: "已撤销",
  CANCELED: "已撤销",
  EXPIRED: "超时作废",
  FAILED: "执行失败",
  DRY_RUN: "模拟试跑",
};

export function labelOrderStatus(status?: string | null): string {
  if (!status) return "未知状态";
  return ORDER_STATUS_ZH[status.toUpperCase()] || status;
}

export function labelOrderSide(side?: string | null): string {
  const s = (side || "").toUpperCase();
  if (s === "BUY" || s === "LONG") return "买入";
  if (s === "SELL" || s === "SHORT") return "卖出";
  return side || "—";
}

export const TREND_CHANGE_ZH: Record<string, string> = {
  NEW_SIGNAL: "新买卖点",
  NEW_BUY_POINT: "缠论新买点",
  NEW_SELL_POINT: "缠论新卖点",
  SIGNAL_CHANGED: "买卖点变更",
  RESONANCE_FLIP: "多周期共振切换",
  ZHONGSHU_BREAKOUT: "中枢突破",
  ZHONGSHU_BREAKDOWN: "中枢跌破",
  HUB_BREAKOUT: "中枢突破",
  HUB_BREAKDOWN: "中枢跌破",
  PLAN_SHIFT: "交易计划变更",
  PENDING_TRIGGER_NEAR: "临近结构触发",
  TREND_REVERSAL: "趋势阶段反转",
  STRUCTURE_SHIFT: "结构状态变化",
  INITIAL_SNAPSHOT: "首次建档",
};

export function labelTrendChange(changeType?: string | null): string {
  if (!changeType) return "结构异动";
  return TREND_CHANGE_ZH[changeType.toUpperCase()] || changeType;
}

export const HEALTH_STATUS_ZH: Record<string, string> = {
  OK: "正常",
  HEALTHY: "正常",
  DEGRADED: "降级",
  ERROR: "异常",
  UNAVAILABLE: "不可用",
  UNCONFIGURED: "未配置",
};

export function labelHealthStatus(status?: string | null): string {
  if (!status) return "未知";
  return HEALTH_STATUS_ZH[status.toUpperCase()] || status;
}

export const PROVIDER_ZH: Record<string, string> = {
  feishu: "飞书群机器人",
  dingtalk: "钉钉群机器人",
  wecom: "企业微信机器人",
  telegram: "Telegram 机器人",
  bark: "Bark iOS 推送",
  generic: "自定义 Webhook",
  deepseek: "DeepSeek",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
  openai_compatible: "自定义兼容接口",
};

export function labelProvider(provider?: string | null): string {
  if (!provider) return "未配置";
  return PROVIDER_ZH[provider.toLowerCase()] || provider;
}

export const VETO_ACTION_ZH: Record<string, string> = {
  ALLOW: "放行",
  HALF: "半仓通过",
  REDUCE_HALF: "半仓通过",
  BLOCK: "黑天鹅拦截",
  VETO_BLOCK: "黑天鹅拦截",
};

export const METRIC_LABEL_ZH: Record<string, string> = {
  pe_ttm: "市盈率 PE(TTM)",
  forward_pe: "预期市盈率",
  peg_ratio: "PEG 估值",
  pb_ratio: "市净率 PB",
  market_cap: "总市值",
  gross_margin: "毛利率",
  operating_margin: "营业利润率",
  net_margin: "净利率",
  roe: "净资产收益率 ROE",
  roa: "总资产收益率 ROA",
  revenue_growth: "营收同比增速",
  earnings_growth: "净利同比增速",
  fcf_margin: "自由现金流率",
  debt_to_equity: "资产负债比 D/E",
  current_ratio: "流动比率",
  beta: "Beta 系数",
  volatility_60d: "60 日年化波动率",
  max_drawdown_252d: "近一年最大回撤",
  rsi_14: "RSI(14)",
  vix: "市场恐慌指数 VIX",
  digestion_years: "估值消化年限",
};

export function labelMetricKey(key: string): string {
  const k = key.toLowerCase();
  if (METRIC_LABEL_ZH[k]) return METRIC_LABEL_ZH[k];
  const extra: Record<string, string> = {
    revenue_growth_yoy: "营收同比增长",
    earnings_growth_yoy: "盈利同比增长",
    net_income_growth_yoy: "净利润同比增长",
    fcf_to_revenue: "自由现金流占比",
    free_cash_flow_margin: "自由现金流利润率",
    max_adv_pct: "单日成交额占比上限",
    measured_v2: "内置综合评分体系",
  };
  if (extra[k]) return extra[k];
  if (/^[a-z0-9_]+$/.test(k) && k.includes("_")) return "财务与量化指标";
  return key;
}
