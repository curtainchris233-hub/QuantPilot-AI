import type {
  ScreenerFilters,
  ScreenerItem,
  ScreenerNearMissItem,
  ScreenerPoolSpec,
  ScreenerResult,
} from "@/lib/api";

export const DENSE_TABLE = "[&_th]:py-1.5";
export const SAVED_PRESETS_KEY = "qp.screener.savedPresets.v1";

export type LoadState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: ScreenerResult }
  | { state: "error"; error: string; code?: string };

export const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "composite_score", label: "综合评分" },
  { value: "investment_score", label: "投资价值评分" },
  { value: "timing_score", label: "交易时机评分" },
  { value: "risk_score", label: "风险评分（越低越安全）" },
  { value: "market_cap", label: "总市值" },
  { value: "pe_ratio", label: "市盈率 PE" },
  { value: "pb_ratio", label: "市净率 PB" },
];

export const EXCLUDED_LABEL: Record<string, string> = {
  investment: "投资评分未达标",
  timing: "时机评分未达标",
  risk: "风险评分过高",
  composite: "综合评分未达标",
  pe: "市盈率（PE）超出上限或缺失",
  pb: "市净率（PB）超出上限或缺失",
  no_price: "缺少有效价格数据",
};

export const MARKET_POOL_IDS = new Set(["US", "CN", "HK", "CRYPTO", "ALL"]);

export const FALLBACK_MARKETS: ScreenerPoolSpec[] = [
  { id: "US", label_zh: "美股核心池", market: "US", symbols: [], description_zh: "美股高流动性核心资产" },
  { id: "CN", label_zh: "A 股核心池", market: "CN", symbols: [], description_zh: "沪深龙头代表资产" },
  { id: "HK", label_zh: "港股重点池", market: "HK", symbols: [], description_zh: "港股科技与高股息核心标的" },
  { id: "CRYPTO", label_zh: "加密现货池", market: "CRYPTO", symbols: [], description_zh: "主流加密现货资产" },
  { id: "ALL", label_zh: "跨市场综合池", market: "ALL", symbols: [], description_zh: "美/A/港/加密综合横截面" },
];

export const FALLBACK_THEMES: ScreenerPoolSpec[] = [
  { id: "semiconductor", label_zh: "半导体与算力芯片", symbols: [], description_zh: "GPU / 先进制程 / EDA" },
  { id: "ai_infra", label_zh: "AI 基础设施", symbols: [], description_zh: "云基础设施与大模型算力底座" },
  { id: "optical", label_zh: "光通信与高速互联", symbols: [], description_zh: "800G/1.6T 光模块与交换芯片" },
  { id: "liquid_cooling", label_zh: "液冷与温控基建", symbols: [], description_zh: "数据中心热管理与配电设备" },
  { id: "power", label_zh: "电力与核能基建", symbols: [], description_zh: "AI 数据中心电力与清洁基荷能源" },
  { id: "storage", label_zh: "高带宽存储与闪存", symbols: [], description_zh: "HBM / DRAM / 企业级存储" },
];

export type ThresholdState = {
  min_investment_score: string;
  min_timing_score: string;
  max_risk_score: string;
  min_composite_score: string;
  max_pe: string;
  max_pb: string;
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

export const DEFAULT_THRESHOLDS: ThresholdState = {
  min_investment_score: "55",
  min_timing_score: "45",
  max_risk_score: "70",
  min_composite_score: "55",
  max_pe: "",
  max_pb: "",
  sort_by: "composite_score",
  sort_desc: true,
};

export const DEFAULT_FORM: FormState = {
  pool: "US",
  ...DEFAULT_THRESHOLDS,
};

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
      max_pb: "",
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
      max_pb: "",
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
      max_pb: "",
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
      max_pb: "",
      sort_by: "risk_score",
      sort_desc: false,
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

export function sortKeyValue(item: ScreenerItem, key: string): number | null {
  if (
    item.score_status === "UNAVAILABLE" &&
    key !== "market_cap" &&
    key !== "pe_ratio" &&
    key !== "pb_ratio"
  ) {
    return null;
  }
  switch (key) {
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
  const maxPb = num(f.max_pb);

  const matched: ScreenerItem[] = [];
  const excluded: Record<string, number> = {};
  const candidates: ScreenerNearMissItem[] = [];

  for (const item of allItems) {
    if (!item.price || item.price <= 0 || item.score_status === "UNAVAILABLE") {
      excluded.no_price = (excluded.no_price || 0) + 1;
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
    if (maxPb !== undefined) {
      if (item.valuation_applicable === false) {
        gap += 20;
        reasons.push("加密资产不适用 PB 门槛");
        excluded.pb = (excluded.pb || 0) + 1;
      } else if (item.pb_ratio == null || item.pb_ratio <= 0 || item.pb_ratio > maxPb) {
        const diff = item.pb_ratio && item.pb_ratio > maxPb ? item.pb_ratio - maxPb : 8;
        gap += diff;
        reasons.push(item.pb_ratio && item.pb_ratio > maxPb ? `PB 超上限 ${diff.toFixed(1)}` : "缺少正数 PB");
        excluded.pb = (excluded.pb || 0) + 1;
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
