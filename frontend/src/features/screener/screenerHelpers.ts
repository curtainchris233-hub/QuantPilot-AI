import type {
  ScreenerFilters,
  ScreenerItem,
  ScreenerNearMissItem,
  ScreenerPoolSpec,
  ScreenerResult,
} from "@/lib/api";
import { scoreToneOf } from "@/lib/scoreBands";

export type LoadState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: ScreenerResult }
  | { state: "error"; error: string; code?: string };

export const ASYNC_SCAN_THRESHOLD = 35;

export type ScreenerScanProgress = {
  jobId: string;
  status: "QUEUED" | "RUNNING";
  stage: string;
  done: number;
  total: number;
};

export function estimateScreenerSymbolCount(input: {
  poolId: string;
  localWatchlistSymbols?: readonly string[] | null;
  watchlistTotal?: number | null;
  pools: readonly Pick<ScreenerPoolSpec, "id" | "symbols" | "count">[];
}): number {
  if (input.localWatchlistSymbols) {
    return input.localWatchlistSymbols.length;
  }
  if (input.poolId === "watchlist:all" && typeof input.watchlistTotal === "number") {
    return Math.max(0, input.watchlistTotal);
  }
  const spec = input.pools.find(
    (pool) => pool.id.toLowerCase() === input.poolId.toLowerCase(),
  );
  return Math.max(0, spec?.count ?? spec?.symbols.length ?? 0);
}

export function scanStageLabel(stage: string): string {
  if (stage === "PREPARING_DATA") return "准备行情与共享基准";
  if (stage === "SCANNING_UNIVERSE") return "计算全池评分";
  return "后台扫描";
}

export function isScreenerResult(value: unknown): value is ScreenerResult {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<ScreenerResult>;
  return (
    typeof row.total_scanned === "number" &&
    typeof row.evaluated_count === "number" &&
    Array.isArray(row.items) &&
    Array.isArray(row.all_items)
  );
}

/** 自选池为空时的结果：完成扫描但 0 只，明确说明未用其他股票池代替。 */
export function buildEmptyWatchlistResult(input: {
  filters: ScreenerFilters;
  poolId: string;
  labelZh: string;
}): ScreenerResult {
  const poolLabel = input.labelZh.trim() || "我的自选";
  return {
    status: "OK",
    coverage_status: "COMPLETE",
    pool: { id: input.poolId, label_zh: poolLabel, total_symbols: 0 },
    total_scanned: 0,
    evaluated_count: 0,
    failed_count: 0,
    matches_count: 0,
    excluded: {},
    filters_applied: input.filters,
    errors: [],
    items: [],
    all_items: [],
    near_misses: [],
    score_note: "当前市场没有自选标的：本次扫描 0 只，未使用其他股票池或系统目录代替。请先到行情页添加自选。",
    as_of: new Date().toISOString(),
  };
}

export const SAVED_PRESETS_KEY = "qp.screener.savedPresets.v1";

export const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "composite_score", label: "综合评分" },
  { value: "investment_score", label: "投资价值评分" },
  { value: "timing_score", label: "交易时机评分" },
  { value: "risk_score", label: "风险评分（越低越安全）" },
  { value: "change_percent", label: "当日涨跌幅" },
  { value: "price", label: "最新价" },
  { value: "market_cap", label: "总市值" },
  { value: "pe_ratio", label: "市盈率 PE" },
  { value: "pb_ratio", label: "市净率 PB" },
];

/** 未命中原因（后端 excluded 字典的 key → 人话解释）。 */
export const EXCLUDED_LABEL: Record<string, string> = {
  investment: "投资价值评分未达标",
  timing: "交易时机评分未达标",
  risk: "风险评分过高",
  composite: "综合评分未达标",
  pe: "市盈率超出上限或缺失",
  pb: "市净率超出上限或缺失",
  no_price: "缺少有效价格数据",
  incomplete_data: "分析输入不完整",
};

/**
 * 后端可识别的市场股票池 ID（含美股细分池）。
 * 这些 ID 必须走 `market` 参数，否则后端会当成主题名并回落到默认池。
 */
export const MARKET_POOL_IDS = new Set([
  "US",
  "US_BROAD",
  "US_CANDIDATE",
  "US_ETF",
  "CN",
  "HK",
  "CRYPTO",
  "ALL",
]);

export const FALLBACK_MARKETS: ScreenerPoolSpec[] = [
  { id: "US", label_zh: "美股核心池", market: "us_equity", symbols: [], description_zh: "美股高流动性核心资产" },
  { id: "US_BROAD", label_zh: "美股跨行业均衡池", market: "us_equity", symbols: [], description_zh: "跨行业均衡美股池" },
  { id: "CN", label_zh: "A 股核心池", market: "a_share", symbols: [], description_zh: "沪深龙头代表资产" },
  { id: "HK", label_zh: "港股重点池", market: "hk_equity", symbols: [], description_zh: "港股科技与高股息核心标的" },
  { id: "CRYPTO", label_zh: "加密现货池", market: "crypto", symbols: [], description_zh: "主流加密现货资产" },
  { id: "ALL", label_zh: "跨市场综合池", market: "ALL", symbols: [], description_zh: "美/A/港/加密综合横截面" },
];

export const FALLBACK_THEMES: ScreenerPoolSpec[] = [
  { id: "semiconductor", label_zh: "半导体与晶圆设备", symbols: [], description_zh: "GPU / 先进制程 / EDA" },
  { id: "ai_infra", label_zh: "AI 算力基础设施", symbols: [], description_zh: "云基础设施与大模型算力底座" },
  { id: "optical", label_zh: "光通信与高速互联", symbols: [], description_zh: "800G/1.6T 光模块与交换芯片" },
  { id: "liquid_cooling", label_zh: "液冷与数据中心温控", symbols: [], description_zh: "数据中心热管理与配电设备" },
  { id: "power", label_zh: "电力电网与核能基荷", symbols: [], description_zh: "AI 数据中心电力与清洁基荷能源" },
  { id: "storage", label_zh: "HBM 与企业级存储", symbols: [], description_zh: "HBM / DRAM / 企业级存储" },
];

/** 市场分组：一组市场股票池归在一个「市场」下，供左栏与工具条联合选择。 */
export type MarketGroupId = "us" | "hk" | "cn" | "crypto" | "all";

export type MarketGroup = {
  id: MarketGroupId;
  label: string;
  defaultPool: string;
  /** 匹配后端 pool.market 前缀（用于把任意股票池归组）。 */
  marketPrefixes: string[];
};

export const MARKET_GROUPS: MarketGroup[] = [
  { id: "us", label: "美股", defaultPool: "US", marketPrefixes: ["us_equity", "us"] },
  { id: "hk", label: "港股", defaultPool: "HK", marketPrefixes: ["hk_equity", "hk"] },
  { id: "cn", label: "A 股", defaultPool: "CN", marketPrefixes: ["a_share", "cn"] },
  { id: "crypto", label: "加密资产", defaultPool: "CRYPTO", marketPrefixes: ["crypto"] },
  { id: "all", label: "跨市场", defaultPool: "ALL", marketPrefixes: ["all"] },
];

export type PoolKind = "market" | "theme" | "watchlist";

export function isWatchlistPool(poolId: string): boolean {
  return poolId.startsWith("group:") || poolId === "watchlist:all";
}

export function poolKind(poolId: string): PoolKind {
  if (isWatchlistPool(poolId)) return "watchlist";
  if (MARKET_POOL_IDS.has(poolId.toUpperCase())) return "market";
  return "theme";
}

export function groupOfPool(
  poolId: string,
  markets: ScreenerPoolSpec[],
): MarketGroupId | null {
  if (poolKind(poolId) !== "market") return null;
  const upper = poolId.toUpperCase();
  const spec = markets.find((m) => m.id.toUpperCase() === upper);
  const marketKey = (spec?.market || upper).toLowerCase();
  const group = MARKET_GROUPS.find((g) =>
    g.marketPrefixes.some((prefix) => marketKey === prefix || marketKey.startsWith(`${prefix}_`)),
  );
  return group?.id ?? "us";
}

export function poolsOfGroup(markets: ScreenerPoolSpec[], group: MarketGroupId): ScreenerPoolSpec[] {
  return markets.filter((m) => groupOfPool(m.id, markets) === group);
}

export function groupLabel(group: MarketGroupId | "theme" | "watchlist"): string {
  if (group === "theme") return "主题池";
  if (group === "watchlist") return "自选池";
  return MARKET_GROUPS.find((g) => g.id === group)?.label || "股票池";
}

export type ThresholdState = {
  min_investment_score: string;
  min_timing_score: string;
  max_risk_score: string;
  min_composite_score: string;
  max_pe: string;
  complete_analysis_only: boolean;
  sort_by: string;
  sort_desc: boolean;
};

export type FormState = ThresholdState & {
  pool: string;
};

export type SavedPreset = {
  id: string;
  name: string;
  thresholds: ThresholdState;
};

/**
 * 默认展示全量横截面排序（不设门槛），用户可随时收紧：
 * 后端当前评分分布下，旧默认门槛（综合≥55 且 风险≤70）在美股核心池几乎全部被过滤，
 * 首屏直接给 0 条结果会让人误以为没有数据。真实分布与门槛完全由用户控制。
 */
export const DEFAULT_THRESHOLDS: ThresholdState = {
  min_investment_score: "",
  min_timing_score: "",
  max_risk_score: "",
  min_composite_score: "",
  max_pe: "",
  complete_analysis_only: false,
  sort_by: "composite_score",
  sort_desc: true,
};

export const DEFAULT_FORM: FormState = {
  pool: "US",
  ...DEFAULT_THRESHOLDS,
};

export function normalizeThresholds(
  raw: Partial<ThresholdState> | null | undefined,
): ThresholdState {
  return {
    ...DEFAULT_THRESHOLDS,
    ...(raw || {}),
    complete_analysis_only: Boolean(raw?.complete_analysis_only),
  };
}

export const PRESETS: { id: string; label: string; desc: string; thresholds: ThresholdState }[] = [
  {
    id: "all",
    label: "查看全部",
    desc: "不设门槛，瞬时展开当前股票池全量横截面评分榜",
    thresholds: {
      min_investment_score: "",
      min_timing_score: "",
      max_risk_score: "",
      min_composite_score: "",
      max_pe: "",
      complete_analysis_only: false,
      sort_by: "composite_score",
      sort_desc: true,
    },
  },
  {
    id: "value",
    label: "稳健价值",
    desc: "投资价值 ≥ 68 · 风险 ≤ 60 · PE ≤ 35",
    thresholds: {
      min_investment_score: "68",
      min_timing_score: "",
      max_risk_score: "60",
      min_composite_score: "55",
      max_pe: "35",
      complete_analysis_only: false,
      sort_by: "investment_score",
      sort_desc: true,
    },
  },
  {
    id: "momentum",
    label: "趋势强势",
    desc: "交易时机 ≥ 60 · 综合 ≥ 55",
    thresholds: {
      min_investment_score: "",
      min_timing_score: "60",
      max_risk_score: "75",
      min_composite_score: "55",
      max_pe: "",
      complete_analysis_only: false,
      sort_by: "timing_score",
      sort_desc: true,
    },
  },
  {
    id: "defensive",
    label: "低风险防守",
    desc: "风险 ≤ 50，按风险从低到高排序",
    thresholds: {
      min_investment_score: "50",
      min_timing_score: "",
      max_risk_score: "50",
      min_composite_score: "",
      max_pe: "",
      complete_analysis_only: false,
      sort_by: "risk_score",
      sort_desc: false,
    },
  },
  {
    id: "complete",
    label: "仅看完整分析",
    desc: "只保留适用财务输入与风险输入均无缺失的标的",
    thresholds: {
      min_investment_score: "",
      min_timing_score: "",
      max_risk_score: "",
      min_composite_score: "",
      max_pe: "",
      complete_analysis_only: true,
      sort_by: "composite_score",
      sort_desc: true,
    },
  },
];

export const INPUT_CLS =
  "num w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function num(raw: string): number | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

export function compact(filters: ScreenerFilters): ScreenerFilters {
  const out: ScreenerFilters = {};
  (Object.keys(filters) as (keyof ScreenerFilters)[]).forEach((k) => {
    const v = filters[k];
    if (v !== undefined) {
      // @ts-expect-error narrow assignment
      out[k] = v;
    }
  });
  return out;
}

/** 把界面状态翻译成后端筛选参数（保留原有全部查询参数）。 */
export function buildFilters(form: FormState): ScreenerFilters {
  const kind = poolKind(form.pool);
  const upperPool = form.pool.toUpperCase();
  return compact({
    market: kind === "market" ? upperPool : undefined,
    theme: kind === "theme" ? form.pool : undefined,
    watchlist_group: kind === "watchlist" ? form.pool : undefined,
    min_investment_score: num(form.min_investment_score),
    min_timing_score: num(form.min_timing_score),
    max_risk_score: num(form.max_risk_score),
    min_composite_score: num(form.min_composite_score),
    max_pe: num(form.max_pe),
    complete_analysis_only: form.complete_analysis_only,
    sort_by: form.sort_by,
    sort_desc: form.sort_desc,
  });
}

const SCORE_KEYS = new Set(["investment_score", "timing_score", "risk_score", "composite_score"]);

export function sortKeyValue(item: ScreenerItem, key: string): number | null {
  if (SCORE_KEYS.has(key) && item.score_status === "UNAVAILABLE") return null;
  switch (key) {
    case "price":
      return typeof item.price === "number" && item.price > 0 ? item.price : null;
    case "change_percent":
      return typeof item.change_percent === "number" && Number.isFinite(item.change_percent)
        ? item.change_percent
        : null;
    case "investment_score":
      return item.investment_score ?? null;
    case "timing_score":
      return item.timing_score ?? null;
    case "risk_score":
      return item.risk_score ?? null;
    case "market_cap":
      return item.market_cap && item.market_cap > 0 ? item.market_cap : null;
    case "pe_ratio":
      return item.valuation_applicable !== false && item.pe_ratio && item.pe_ratio > 0 ? item.pe_ratio : null;
    case "pb_ratio":
      return item.valuation_applicable !== false && item.pb_ratio && item.pb_ratio > 0 ? item.pb_ratio : null;
    default:
      return item.composite_score ?? null;
  }
}

export function sortItems(items: ScreenerItem[], sortBy: string, sortDesc: boolean): ScreenerItem[] {
  const next = [...items];
  next.sort((a, b) => {
    const va = sortKeyValue(a, sortBy);
    const vb = sortKeyValue(b, sortBy);
    const aMissing = va === null || !Number.isFinite(va);
    const bMissing = vb === null || !Number.isFinite(vb);
    if (aMissing && bMissing) return a.symbol.localeCompare(b.symbol);
    if (aMissing) return 1;
    if (bMissing) return -1;
    if (va === vb) return a.symbol.localeCompare(b.symbol);
    return sortDesc ? vb - va : va - vb;
  });
  return next;
}

export function evaluateClientFilters(
  allItems: ScreenerItem[],
  f: FormState,
): {
  matched: ScreenerItem[];
  excluded: Record<string, number>;
  nearMisses: ScreenerNearMissItem[];
} {
  const minInv = num(f.min_investment_score);
  const minTim = num(f.min_timing_score);
  const maxRisk = num(f.max_risk_score);
  const minComp = num(f.min_composite_score);
  const maxPe = num(f.max_pe);
  // PB 上限暂时没有后端参数（api/screener.py 的 scan 只读 max_pe），
  // 控件已禁用并标注"暂不支持"；这里不再做本地 PB 过滤，避免"以为筛了其实只在本页筛"。
  const matched: ScreenerItem[] = [];
  const excluded: Record<string, number> = {};
  const candidates: ScreenerNearMissItem[] = [];

  for (const item of allItems) {
    if (!item.price || item.price <= 0 || item.score_status === "UNAVAILABLE") {
      excluded.no_price = (excluded.no_price || 0) + 1;
      continue;
    }
    if (f.complete_analysis_only && item.analysis_status !== "COMPLETE") {
      excluded.incomplete_data = (excluded.incomplete_data || 0) + 1;
      continue;
    }
    const reasons: string[] = [];
    let gap = 0;

    if (minInv !== undefined && item.investment_score < minInv) {
      const diff = minInv - item.investment_score;
      gap += diff;
      reasons.push(`投资评分差 ${diff.toFixed(1)} 分`);
      excluded.investment = (excluded.investment || 0) + 1;
    }
    if (minTim !== undefined && item.timing_score < minTim) {
      const diff = minTim - item.timing_score;
      gap += diff;
      reasons.push(`时机评分差 ${diff.toFixed(1)} 分`);
      excluded.timing = (excluded.timing || 0) + 1;
    }
    if (maxRisk !== undefined && item.risk_score > maxRisk) {
      const diff = item.risk_score - maxRisk;
      gap += diff;
      reasons.push(`风险评分超 ${diff.toFixed(1)} 分`);
      excluded.risk = (excluded.risk || 0) + 1;
    }
    if (minComp !== undefined && item.composite_score < minComp) {
      const diff = minComp - item.composite_score;
      gap += diff;
      reasons.push(`综合评分差 ${diff.toFixed(1)} 分`);
      excluded.composite = (excluded.composite || 0) + 1;
    }
    if (maxPe !== undefined) {
      if (item.valuation_applicable === false) {
        gap += 20;
        reasons.push("加密资产不适用 PE 门槛");
        excluded.pe = (excluded.pe || 0) + 1;
      } else if (item.pe_ratio == null || item.pe_ratio <= 0 || item.pe_ratio > maxPe) {
        const diff = item.pe_ratio && item.pe_ratio > maxPe ? item.pe_ratio - maxPe : 15;
        gap += diff;
        reasons.push(item.pe_ratio && item.pe_ratio > maxPe ? `PE 超上限 ${diff.toFixed(1)}` : "缺少正数 PE");
        excluded.pe = (excluded.pe || 0) + 1;
      }
    }

    if (reasons.length === 0) {
      matched.push(item);
    } else {
      candidates.push({
        ...item,
        gap_score: Number(gap.toFixed(2)),
        miss_reasons: reasons,
      });
    }
  }

  candidates.sort((a, b) => a.gap_score - b.gap_score || b.composite_score - a.composite_score);
  return { matched, excluded, nearMisses: candidates.slice(0, 5) };
}

/** 有效数值的算术平均；没有任何有效值时返回 null（不填 0）。 */
export function averageOf(values: (number | null | undefined)[]): number | null {
  const usable = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (usable.length === 0) return null;
  return usable.reduce((sum, v) => sum + v, 0) / usable.length;
}

/** 评分分档（只用于配色，不改变展示数值）。 */
export function scoreTone(score: number | null | undefined): "positive" | "accent" | "caution" | "neutral" {
  const tone = scoreToneOf(score);
  return tone === "negative" ? "caution" : tone;
}

/** 后端状态码翻成人话：界面不出现裸状态码/英文缩写。 */
export function statusLabelZh(raw?: string | null): string {
  if (!raw) return "后端未返回";
  const map: Record<string, string> = {
    OK: "完整",
    COMPLETE: "完整",
    PARTIAL: "部分缺失（按中性 50 分）",
    PARTIAL_INPUTS: "部分输入缺失（按中性 50 分）",
    PARTIAL_SCAN_ERRORS: "部分标的评分失败",
    NOT_APPLICABLE_CRYPTO: "不适用（加密资产无公司财报）",
    UNAVAILABLE: "不可用",
  };
  return map[raw] || "未标注";
}

export function analysisStatusLabelZh(item: ScreenerItem): string {
  if (item.analysis_status === "COMPLETE") return "完整分析";
  if (item.analysis_status === "PARTIAL") return "部分分析";
  if (item.inputs_complete === true) return "完整分析";
  return "分析状态未标注";
}

export type FinancialCoverageDisplay = {
  summary: string;
  detail: string;
  tone: "positive" | "caution" | "neutral";
};

export function financialCoverageDisplay(item: ScreenerItem): FinancialCoverageDisplay {
  const expected = item.financial_inputs_expected;
  const measured = item.financial_inputs_measured;
  const pct = item.financial_coverage_pct;
  const naCount = item.not_applicable_inputs?.length ?? 0;

  if (item.financial_coverage_status === "NOT_APPLICABLE" || expected === 0) {
    return {
      summary: "财务输入 N/A",
      detail:
        naCount > 0
          ? `${naCount} 项公司财报输入因资产类型不适用`
          : "该资产没有适用的公司财报输入",
      tone: "neutral",
    };
  }

  if (
    typeof expected === "number" &&
    typeof measured === "number" &&
    typeof pct === "number" &&
    Number.isFinite(pct)
  ) {
    const complete = measured === expected;
    return {
      summary: `财务 ${measured}/${expected} · ${pct.toFixed(1)}%`,
      detail: complete
        ? "适用财务输入已齐全"
        : `适用财务输入缺 ${Math.max(0, expected - measured)} 项`,
      tone: complete ? "positive" : "caution",
    };
  }

  return {
    summary: "财务覆盖不可用",
    detail: "后端未返回可核实的适用财务分母",
    tone: "neutral",
  };
}

export function peTtmStatusLabelZh(item: ScreenerItem): string {
  if (item.pe_ttm_label_zh) return item.pe_ttm_label_zh;
  const map: Record<string, string> = {
    applicable: "适用",
    missing: "数据缺失",
    not_applicable_loss: "不适用（亏损）",
    not_applicable_zero_profit: "不适用（利润为零）",
    not_applicable_asset: "不适用（非公司资产）",
    not_applicable_inconsistent: "不适用（利润与估值矛盾）",
  };
  return map[item.pe_ttm_status || ""] || "状态未标注";
}

export function nextEarningsLabelZh(item: ScreenerItem): string {
  if (item.asset_class && ["etf", "fund", "index", "crypto"].includes(item.asset_class)) {
    return "不适用（非单一经营公司）";
  }
  if (typeof item.next_earnings_days === "number" && Number.isFinite(item.next_earnings_days)) {
    return item.next_earnings_days === 0
      ? "预计今天发布财报"
      : `未来 ${item.next_earnings_days} 天内有财报`;
  }
  return "未来财报日期不可用";
}

/** 风险分档（后端风险评分越高越危险），仅作为文字提示与配色依据。 */
export function riskLevel(score: number | null | undefined): { label: string; tone: "positive" | "caution" | "negative" | "neutral" } {
  if (typeof score !== "number" || !Number.isFinite(score)) return { label: "不可用", tone: "neutral" };
  if (score >= 70) return { label: "偏高", tone: "negative" };
  if (score >= 55) return { label: "中等", tone: "caution" };
  return { label: "偏低", tone: "positive" };
}
