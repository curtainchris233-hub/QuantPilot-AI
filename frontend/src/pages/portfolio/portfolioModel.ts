import type { V2A09OpportunityItem, V2PortfolioBookDetailResponse } from "@/lib/apiV2";

export type BookSwitcherKey = "local_paper" | "manual_imported" | "broker_readonly";
export type A09StageFilter = "ALL" | "TRIGGERED" | "NEAR" | "WATCH" | "EXPIRED";
export type ScorecardTrackId = "v2_multi_h" | "v1_legacy_12bar";
export type AllocMethod = "equal_weight" | "inv_vol" | "risk_parity" | "hrp" | "min_cvar";

export const ALLOCATION_METHOD_OPTIONS: ReadonlyArray<{
  readonly value: AllocMethod;
  readonly label: string;
  readonly desc: string;
}> = [
  { value: "equal_weight", label: "等权 1/N", desc: "纯等权基准配置（无协方差估计误差）" },
  { value: "inv_vol", label: "反波动率", desc: "按历史日度波动率倒数加权" },
  { value: "risk_parity", label: "风险平价", desc: "凸优化等风险贡献 (ERC)" },
  { value: "hrp", label: "层次风险平价 HRP", desc: "层次聚类 + 树状二分风险配权" },
  { value: "min_cvar", label: "最小 CVaR", desc: "95% 条件在险价值尾部最小化" },
];

export function formatAllocMethodLabelZh(method: string): string {
  const found = ALLOCATION_METHOD_OPTIONS.find((opt) => opt.value === method);
  return found ? found.label : method;
}

export function formatAllocEngineZh(engine: string | undefined): string {
  const e = String(engine || "").toLowerCase();
  if (e.includes("skfolio")) return "凸优化求解引擎";
  if (e.includes("numpy") || e.includes("scipy")) return "数值优化引擎";
  return "本地组合优化引擎";
}

export const POSTMORTEM_ATTRIBUTION_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "THESIS_RIGHT_TIMING_RIGHT", label: "逻辑与择时均吻合" },
  { value: "THESIS_RIGHT_TIMING_WRONG", label: "逻辑正确但择时偏早/晚" },
  { value: "THESIS_WRONG_FUNDAMENTAL", label: "基本面或核心假设证伪" },
  { value: "VALUATION_COMPRESSION", label: "估值倍数压缩" },
  { value: "REGIME_SHIFT", label: "宏观或市场体制切换" },
  { value: "UNFORESEEN_BLACK_SWAN", label: "不可预见黑天鹅冲击" },
  { value: "EXECUTION_DISCIPLINE", label: "执行纪律与仓位偏差" },
  { value: "UNATTRIBUTED", label: "待归因" },
];

export const INVALIDATION_RULE_OPTIONS: ReadonlyArray<{ value: string; label: string; needsThreshold: boolean }> = [
  { value: "PRICE_BELOW", label: "收盘价跌破阈值", needsThreshold: true },
  { value: "PRICE_ABOVE", label: "收盘价突破阈值（做空失效）", needsThreshold: true },
  { value: "EMA_LOSS", label: "收盘失守 Wilder EMA20", needsThreshold: false },
  { value: "STRUCTURE_BREAK", label: "关键波段结构破坏", needsThreshold: false },
  { value: "REGIME_SHIFT", label: "市场体制切换至下行高波", needsThreshold: false },
  { value: "GROSS_MARGIN_BELOW", label: "财报毛利率低于阈值", needsThreshold: true },
  { value: "EVENT_RISK", label: "重大事件/监管风险触发", needsThreshold: false },
];

export const SAMPLE_MANUAL_CSV = `date,symbol,side,shares,price,fee,currency,note
2026-12-08,NVDA,BUY,5,138.40,1.25,USD,手工账本示例买入
2026-12-10,SPY,BUY,2,601.50,1.00,USD,大盘底仓示例`;

export function formatCurrencyValue(
  amount: number | null | undefined,
  currency = "USD",
  symbol?: string,
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return "—";
  const ccy = String(currency || "USD").toUpperCase();
  const sym = String(symbol || "").toUpperCase();
  const prefix =
    ccy === "CNY" || ccy === "RMB" || sym.endsWith(".SH") || sym.endsWith(".SZ")
      ? "¥"
      : ccy === "HKD" || sym.endsWith(".HK")
        ? "HK$"
        : "$";
  const sign = amount < 0 ? "-" : "";
  const absFormatted = Math.abs(amount).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${sign}${prefix}${absFormatted}`;
}

export function formatAttributionZh(tag: string): string {
  const code = String(tag || "").toUpperCase();
  if (code === "ATTRIBUTED_STRICT") return "严格归因";
  if (code === "ATTRIBUTED_DEVIATED") return "偏离计划";
  if (code === "UNATTRIBUTED") return "未归因";
  return tag || "未归因";
}

export interface SectorConcentrationRow {
  readonly sector: string;
  readonly weightPct: number;
  readonly marketValue: number;
  readonly exceedsThreshold: boolean;
}

export function computeSectorConcentration(
  positions: V2PortfolioBookDetailResponse["positions"],
  thresholdRatio = 0.45,
): SectorConcentrationRow[] {
  const totalMv = positions.reduce((sum, p) => sum + Math.max(0, p.market_value || 0), 0);
  if (totalMv <= 0) return [];
  const bySector = new Map<string, number>();
  for (const pos of positions) {
    const sec = (pos.sector || "Unknown").trim() || "Unknown";
    bySector.set(sec, (bySector.get(sec) || 0) + Math.max(0, pos.market_value || 0));
  }
  return Array.from(bySector.entries())
    .map(([sector, mv]) => {
      const ratio = mv / totalMv;
      return {
        sector,
        weightPct: Number((ratio * 100).toFixed(1)),
        marketValue: mv,
        exceedsThreshold: ratio >= thresholdRatio - 1e-9,
      };
    })
    .sort((a, b) => b.weightPct - a.weightPct);
}

export function formatA09StageMeta(stage: string): { label: string; pillClass: string } {
  const s = String(stage || "").toUpperCase();
  if (s === "TRIGGERED") return { label: "已触发 Triggered", pillClass: "status-pill-ok" };
  if (s === "NEAR") return { label: "接近触发 Near", pillClass: "status-pill-warn" };
  if (s === "PLAN") return { label: "已转计划 Plan", pillClass: "diff-tag" };
  if (s === "EXECUTED") return { label: "已执行 Executed", pillClass: "status-pill-ok" };
  if (s === "EXPIRED") return { label: "已过期 Expired", pillClass: "status-pill-err" };
  return { label: "观察 Watch", pillClass: "delta-pill delta-neutral" };
}

export function formatA09ProximityLabel(
  item: Pick<V2A09OpportunityItem, "stage" | "proximity_state" | "atr_distance" | "proximity_label_zh">,
): string {
  if (item.proximity_label_zh && item.proximity_label_zh.trim()) {
    return item.proximity_label_zh;
  }
  const st = String(item.stage || "").toUpperCase();
  if (st === "EXPIRED") return "已过期";
  if (st === "TRIGGERED" || item.proximity_state === "TRIGGERED") return "已满足触发条件";
  if (typeof item.atr_distance === "number" && Number.isFinite(item.atr_distance)) {
    return st === "NEAR"
      ? `${item.atr_distance.toFixed(2)}× ATR 距突破`
      : `${item.atr_distance.toFixed(2)}× ATR 观察中`;
  }
  return "预热中";
}

export function formatScorecardWinRate(
  sampleCount: number,
  winRatePct: number | null | undefined,
  minSamples = 10,
): string {
  if (sampleCount < minSamples || typeof winRatePct !== "number" || !Number.isFinite(winRatePct)) {
    return `样本不足 (N<${minSamples})`;
  }
  return `${winRatePct.toFixed(1)}%`;
}

export function buildResearchPlanLinkQuery(
  item: Pick<V2A09OpportunityItem, "entry_price" | "stop_loss_price" | "take_profit_price">,
): Record<string, string | null | undefined> {
  return {
    entry: typeof item.entry_price === "number" && item.entry_price > 0 ? item.entry_price.toFixed(2) : undefined,
    stop:
      typeof item.stop_loss_price === "number" && item.stop_loss_price > 0
        ? item.stop_loss_price.toFixed(2)
        : undefined,
    target:
      typeof item.take_profit_price === "number" && item.take_profit_price > 0
        ? item.take_profit_price.toFixed(2)
        : undefined,
    rightTab: "plan",
  };
}

export function currencyForMarket(market: string, symbol: string): string {
  const m = market.toUpperCase();
  const s = symbol.toUpperCase();
  if (m === "CN" || s.endsWith(".SH") || s.endsWith(".SZ")) return "CNY";
  if (m === "HK" || s.endsWith(".HK")) return "HKD";
  return "USD";
}

export function directionLabelZh(dir: string): string {
  const d = String(dir || "").toUpperCase();
  if (d === "BULL" || d === "LONG") return "看多 (BULL)";
  if (d === "BEAR" || d === "SHORT") return "看空 (BEAR)";
  return "中性观察 (WATCH)";
}

export function hypothesisStatusZh(status: string): { label: string; pillClass: string } {
  const s = String(status || "").toUpperCase();
  if (s === "ACTIVE") return { label: "追踪中", pillClass: "delta-accent" };
  if (s === "WARNING") return { label: "触发预警", pillClass: "delta-warn" };
  if (s === "INVALIDATED") return { label: "已证伪失效", pillClass: "delta-down" };
  if (s === "REALIZED") return { label: "已兑现", pillClass: "delta-up" };
  if (s === "CLOSED_POSTMORTEM") return { label: "已结案复盘", pillClass: "delta-neutral" };
  return { label: s || "归档", pillClass: "delta-neutral" };
}
