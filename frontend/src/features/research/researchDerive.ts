import type {
  FundamentalSnapshot,
  ResearchBrief,
  ResearchDimension,
  ScoreResult,
  SymbolPredictionResponse,
} from "@/lib/api";
import { classifyPe } from "@/lib/financialSemantics";
import { scoreBandOf } from "@/lib/scoreBands";

/* ----------------------------------------------------------------------------
 * 03 投研分析 · 纯函数派生口径
 *
 * 设计约束（布局合同 §2「03 投研分析」+ 验收清单门槛二）：
 * 1. 每个数字都能指回后端真实字段或可复算的两字段运算，不引入任何常量假数据；
 * 2. 字段缺失返回 null，由组件渲染「不可用」并说明原因，禁止填 0；
 * 3. 未通过数据质量门槛的概率/点位情景一律不展示，只说明原因。
 * ------------------------------------------------------------------------- */

export type DimensionStatus = "strong" | "mid" | "weak";

export type FiveDimensionRow = {
  key: string;
  /** 参考图的两字短标签（趋势/动量/量价/波动/估值）。 */
  label: string;
  /** 0-100 分，缺失为 null。 */
  value: number | null;
  status: DimensionStatus | null;
  /** 口径说明：后端字段与取法。 */
  basis: string;
};

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function clamp100(value: number): number {
  return Math.max(0, Math.min(100, value));
}

/** 单维分数 → 档位（阈值来自 lib/scoreBands，与其余页面同一张表）。 */
export function dimensionStatusOf(score: number | null): DimensionStatus | null {
  const band = scoreBandOf(score);
  if (band === null) return null;
  if (band === "strong") return "strong";
  if (band === "weak") return "weak";
  return "mid";
}

/** 单因子取值：缺失即 null（不补 0）。 */
function factor(score: ScoreResult | null, group: "investment" | "timing" | "risk", key: string): number | null {
  const bucket = score?.breakdown?.[group];
  if (!bucket) return null;
  return num(bucket[key]);
}

/** 风险类因子在界面上统一转成「越高越安全」。 */
function invertRisk(value: number | null): number | null {
  return value === null ? null : clamp100(100 - value);
}

/**
 * 五维量化体检口径（全部来自 /api/scoring/evaluate 的因子分）：
 * 趋势 = timing.trend，动量 = timing.momentum，量价 = timing.volume_surge，
 * 波动 = 100 − risk.volatility（越高越稳），估值 = 100 − risk.valuation_risk（越高越安全）。
 */
export function deriveFiveDimensions(
  score: ScoreResult | null,
  opts?: { valuationApplicable?: boolean },
): FiveDimensionRow[] {
  const rows: FiveDimensionRow[] = [
    { key: "trend", label: "趋势", value: factor(score, "timing", "trend"), basis: "交易时机 · 多周期趋势因子", status: null },
    { key: "momentum", label: "动量", value: factor(score, "timing", "momentum"), basis: "交易时机 · 相对强弱动量因子", status: null },
    { key: "volume", label: "量价", value: factor(score, "timing", "volume_surge"), basis: "交易时机 · 量能配合因子", status: null },
    { key: "volatility", label: "波动", value: invertRisk(factor(score, "risk", "volatility")), basis: "100 − 风险 · 波动率因子", status: null },
    { key: "valuation", label: "估值", value: invertRisk(factor(score, "risk", "valuation_risk")), basis: "100 − 风险 · 估值风险因子", status: null },
  ];
  return rows.map((row) => {
    // 加密现货资产没有公司财报估值口径：估值维度按「不适用」处理，绝不把中性 50 当成真实估值评分
    if (row.key === "valuation" && opts?.valuationApplicable === false) {
      return { ...row, value: null, basis: "加密现货资产不适用公司财报估值口径" };
    }
    return row.value === null
      ? row
      : { ...row, value: Math.round(row.value * 10) / 10, status: dimensionStatusOf(row.value) };
  });
}

export const DIMENSION_STATUS_LABEL: Record<DimensionStatus, { text: string; arrow: string }> = {
  strong: { text: "强", arrow: "↑" },
  mid: { text: "中", arrow: "→" },
  weak: { text: "弱", arrow: "↓" },
};

/** 综合评分：优先用后端 3D 融合分，缺失再用研究简报自带的综合分；都没有则 null。 */
export function deriveCompositeScore(score: ScoreResult | null, brief: ResearchBrief | null): number | null {
  const fromScore = num(score?.composite_score);
  if (fromScore !== null) return fromScore;
  return num(brief?.scores?.composite_score);
}

/* ------------------------------ 估值与盈利 ------------------------------ */

export type SnapshotRow = { label: string; value: number | null; kind: "ratio" | "times"; unitNote?: string };

/** 估值概览（TTM）：只放后端确实返回的字段，缺失即 null。 */
export function deriveValuationRows(fundamentals: FundamentalSnapshot | null): SnapshotRow[] {
  const pe = classifyPe(fundamentals?.pe_ttm, fundamentals?.net_income, fundamentals?.asset_class);
  return [
    {
      label: "市盈率 (P/E)",
      value: pe.comparable,
      kind: "times",
      unitNote: pe.applicable ? undefined : pe.label,
    },
    { label: "市销率 (P/S)", value: num(fundamentals?.ps_ttm), kind: "times" },
    { label: "企业价值 / EBITDA", value: num(fundamentals?.ev_ebitda), kind: "times" },
  ];
}

/** 净利率：后端未直接给出净利率，用「净利润 ÷ 总营收」在两字段可复算时才算。 */
export function deriveNetMargin(fundamentals: FundamentalSnapshot | null): number | null {
  const netIncome = num((fundamentals as (FundamentalSnapshot & { net_income?: number | null }) | null)?.net_income);
  const revenue = num(fundamentals?.total_revenue);
  if (netIncome === null || revenue === null || revenue === 0) return null;
  return netIncome / revenue;
}

/** 盈利能力（TTM）：毛利率 / 营业利润率 / 净利率 / ROE。 */
export function deriveProfitabilityRows(fundamentals: FundamentalSnapshot | null): SnapshotRow[] {
  return [
    { label: "毛利率", value: num(fundamentals?.gross_margin), kind: "ratio" },
    { label: "营业利润率", value: num(fundamentals?.operating_margin), kind: "ratio" },
    { label: "净利率", value: deriveNetMargin(fundamentals), kind: "ratio", unitNote: "净利润 ÷ 总营收" },
    { label: "ROE", value: num(fundamentals?.roe), kind: "ratio" },
  ];
}

/* ------------------------------ 证据与来源 ------------------------------ */

/** 后端证据分类为英文枚举，展示层翻译成人话；未知分类原样保留，不猜。 */
const EVIDENCE_CATEGORY_ZH: Record<string, string> = {
  "Market Quote & Technicals": "行情与技术面",
  "Profitability & Cash Flow": "盈利与现金流",
  "Growth, Valuation & Digestion": "成长与估值",
  "Financial Health & Profile": "财务健康与概况",
  "Risk, Drawdown, Earnings & VIX": "风险、回撤与事件",
  "3D Quant Scores & Multi-School Consensus": "三维量化评分与共识",
  "Company Filings & Events": "公司公告与事件",
  "Industry KPIs": "行业指标",
};

export function evidenceCategoryZh(raw?: string | null): string {
  const key = (raw || "").trim();
  if (!key) return "未标注分类";
  return EVIDENCE_CATEGORY_ZH[key] || key;
}

/** 证据来源：后端可能给出 "a / b" 多源，拆开分别展示。 */
export function splitSources(raw?: string | null): string[] {
  return (raw || "")
    .split("/")
    .map((part) => part.trim())
    .filter(Boolean);
}

/* ------------------------------ 投资论证 ------------------------------ */

export type ArgumentGroupId = "fundamental" | "technical" | "flow_event" | "risk";

export type ArgumentGroup = {
  id: ArgumentGroupId;
  title: string;
  /** 组内论据（来自后端 ten_dimensions / facts，原文不改写）。 */
  points: string[];
  /** 组内证据编号，便于跳转到证据表。 */
  evidenceIds: string[];
  /** 判定徽标：由后端真实评分/条件派生，缺失则不显示。 */
  verdict: { text: string; tone: "positive" | "neutral" | "negative"; basis: string } | null;
  /** 该组在本次拉取中确实没有数据时的原因。 */
  emptyReason: string | null;
  /** 组内论据总数（首屏只放 3 条，其余可展开）。 */
  total: number;
};

const TECH_PATTERN = /技术|趋势|价位|形态|均线|支撑|阻力/;
const FLOW_PATTERN = /资金流|资金面|事件|波动|回撤|评审|共识|决策矩阵|情绪|订单流/;

function collectEvidenceIds(dims: ResearchDimension[]): string[] {
  const ids: string[] = [];
  dims.forEach((dim) => {
    (dim.evidence_refs || []).forEach((id) => {
      if (!ids.includes(id)) ids.push(id);
    });
  });
  return ids;
}

function verdictOf(
  value: number | null,
  rules: { positive: number; negative: number },
  labels: { positive: string; neutral: string; negative: string },
  basis: string,
): ArgumentGroup["verdict"] {
  if (value === null) return null;
  if (value >= rules.positive) return { text: labels.positive, tone: "positive", basis };
  if (value <= rules.negative) return { text: labels.negative, tone: "negative", basis };
  return { text: labels.neutral, tone: "neutral", basis };
}

/**
 * 把后端 10 维度结构化简报拆成参考图的四行论证：
 * 基本面 / 技术面 / 资金与事件 / 主要风险。
 * 只搬运原文与证据编号，不新增结论；主要风险由证伪维度 + 证伪条件 + 关键风险合成。
 */
export function deriveArgumentGroups(
  brief: ResearchBrief | null,
  score: ScoreResult | null,
): ArgumentGroup[] {
  const dims = Array.isArray(brief?.ten_dimensions) ? brief.ten_dimensions : [];
  const falsificationDims = dims.filter((dim) => dim.type === "falsification");
  const narrativeDims = dims.filter((dim) => dim.type !== "falsification");

  const fundamental: ResearchDimension[] = [];
  const technical: ResearchDimension[] = [];
  const flowEvent: ResearchDimension[] = [];
  narrativeDims.forEach((dim) => {
    const title = dim.title || "";
    if (TECH_PATTERN.test(title)) technical.push(dim);
    else if (FLOW_PATTERN.test(title)) flowEvent.push(dim);
    else fundamental.push(dim);
  });

  const investmentScore = num(score?.investment_score) ?? num(brief?.scores?.investment_score);
  const timingScore = num(score?.timing_score) ?? num(brief?.scores?.timing_score);
  const volumeFactor = factor(score, "timing", "volume_surge");
  const breakoutFactor = factor(score, "timing", "breakout");
  const flowFactor =
    volumeFactor !== null && breakoutFactor !== null
      ? (volumeFactor + breakoutFactor) / 2
      : volumeFactor ?? breakoutFactor;

  const riskPoints: string[] = [];
  const riskEvidence: string[] = [];
  const pushRisk = (text: string) => {
    const clean = (text || "").trim();
    if (clean && !riskPoints.includes(clean)) riskPoints.push(clean);
  };
  (brief?.executive_summary?.key_risks || []).forEach(pushRisk);
  (brief?.falsification_conditions || []).forEach(pushRisk);
  falsificationDims.forEach((dim) => {
    pushRisk(dim.content);
    (dim.evidence_refs || []).forEach((id) => {
      if (!riskEvidence.includes(id)) riskEvidence.push(id);
    });
  });
  (brief?.risk_lock?.reasons || []).forEach((reason) => pushRisk(`硬风控锁定：${reason}`));

  return [
    {
      id: "fundamental",
      title: "基本面",
      points: fundamental.slice(0, 3).map((dim) => dim.content),
      evidenceIds: collectEvidenceIds(fundamental),
      verdict: verdictOf(
        investmentScore,
        { positive: 75, negative: 55 },
        { positive: "正面", neutral: "中性", negative: "偏弱" },
        `投资价值评分 ${investmentScore?.toFixed(1) ?? "—"}（≥75 正面 / ≤55 偏弱）`,
      ),
      emptyReason: fundamental.length
        ? null
        : "本次拉取未返回基本面维度（上游财报或研报源不可用），不补写结论。",
      total: fundamental.length,
    },
    {
      id: "technical",
      title: "技术面",
      points: technical.slice(0, 3).map((dim) => dim.content),
      evidenceIds: collectEvidenceIds(technical),
      verdict: verdictOf(
        timingScore,
        { positive: 68, negative: 45 },
        { positive: "偏多", neutral: "中性", negative: "偏空" },
        `交易时机评分 ${timingScore?.toFixed(1) ?? "—"}（≥68 偏多 / ≤45 偏空）`,
      ),
      emptyReason: technical.length ? null : "本次拉取未返回技术面维度（历史K线不足或接口未返回）。",
      total: technical.length,
    },
    {
      id: "flow_event",
      title: "资金与事件",
      points: flowEvent.slice(0, 3).map((dim) => dim.content),
      evidenceIds: collectEvidenceIds(flowEvent),
      verdict: verdictOf(
        flowFactor,
        { positive: 65, negative: 45 },
        { positive: "积极", neutral: "中性", negative: "偏弱" },
        `量能/突破因子 ${flowFactor?.toFixed(1) ?? "—"}（≥65 积极 / ≤45 偏弱）`,
      ),
      emptyReason: flowEvent.length
        ? null
        : "本次拉取未返回资金与事件维度（资金流/事件接口未返回），不以 0 或推测填充。",
      total: flowEvent.length,
    },
    {
      id: "risk",
      title: "主要风险",
      points: riskPoints.slice(0, 3),
      evidenceIds: riskEvidence,
      verdict: null,
      emptyReason: riskPoints.length ? null : "本次拉取未返回风险与证伪条件，风险面按未评估处理。",
      total: riskPoints.length,
    },
  ];
}

/* ------------------------------ 情景分析 ------------------------------ */

export type ScenarioStatus =
  | { state: "available" }
  | { state: "loading" }
  | { state: "unavailable"; reason: string; detail: string[] };

/**
 * 情景推演可用性判定：只有质量门槛通过且允许点位外推时才允许展示概率/区间，
 * 否则一律显示「不可用 + 原因」，禁止生成看似精确的假概率。
 */
export function resolveScenarioStatus(
  prediction: SymbolPredictionResponse | null,
  loading: boolean,
  errorMessage: string | null,
): ScenarioStatus {
  if (loading && !prediction) return { state: "loading" };
  if (!prediction) {
    return {
      state: "unavailable",
      reason: errorMessage || "概率模型接口未返回该标的的结果。",
      detail: [],
    };
  }
  if (!prediction.available) {
    return {
      state: "unavailable",
      reason: prediction.reason || "该标的历史样本不足，后端未生成概率推演。",
      detail: [],
    };
  }
  const gate = prediction.quality_gate;
  const card = prediction.oos_scorecard;
  const detail: string[] = [];
  if (gate) {
    detail.push(`质量门槛状态：${gate.label_zh || gate.status}`);
    if (gate.reason_zh) detail.push(gate.reason_zh);
  }
  if (card) {
    if (num(card.oos_samples) !== null) detail.push(`样本外样本数：${card.oos_samples}`);
    if (num(card.long_roc_auc) !== null) detail.push(`样本外区分度（ROC-AUC）：${card.long_roc_auc}`);
    if (num(card.long_brier_score) !== null) detail.push(`概率偏差（Brier）：${card.long_brier_score}`);
  }
  if (!gate) {
    return {
      state: "unavailable",
      reason: "后端未返回概率模型的质量门槛信息，无法确认可信度，按不可用处理。",
      detail,
    };
  }
  // 后端实际返回 allow_point_extrapolation（当前类型声明未覆盖），按可选字段安全读取
  const allowPointExtrapolation = (gate as unknown as { allow_point_extrapolation?: boolean })
    .allow_point_extrapolation;
  if (gate.passed !== true || allowPointExtrapolation === false) {
    return {
      state: "unavailable",
      reason: gate.reason_zh || gate.label_zh || "模型未通过样本外验证，按数据质量门槛不展示概率与点位情景。",
      detail,
    };
  }
  if (!prediction.spacetime_15d?.available || !prediction.spacetime_15d.points?.length) {
    return {
      state: "unavailable",
      reason: prediction.spacetime_15d?.reason || "通过质量门槛，但历史相似情景点不足，未生成 15 日情景带。",
      detail,
    };
  }
  return { state: "available" };
}

export type ScenarioBand = {
  horizonLabel: string;
  anchorDate: string | null;
  optimistic: { label: string; text: string; value: number | null; percentile: string };
  base: { label: string; text: string; value: number | null; percentile: string };
  cautious: { label: string; text: string; value: number | null; percentile: string };
};

/**
 * 情景价位：直接取后端 spacetime_15d 末点的 p75/p50/p25 价格与收益，
 * 不做任何平滑、放大或包络合成——不制造后端并未给出的「区间上下限」。
 */
export function deriveScenarioBand(prediction: SymbolPredictionResponse | null): ScenarioBand | null {
  const projection = prediction?.spacetime_15d;
  if (!projection?.available || !projection.points?.length) return null;
  const last = projection.points[projection.points.length - 1];
  const p75 = num(last?.p75_price);
  const p50 = num(last?.p50_price);
  const p25 = num(last?.p25_price);
  const ret75 = num(last?.p75_ret_pct);
  const ret50 = num(last?.p50_ret_pct);
  const ret25 = num(last?.p25_ret_pct);
  const withRet = (price: number | null, ret: number | null): number | null =>
    price === null ? null : Math.round(price * 100) / 100;
  const retText = (ret: number | null): string =>
    ret === null ? "收益未返回" : `较基准价 ${ret > 0 ? "+" : ""}${ret.toFixed(2)}%`;
  return {
    horizonLabel: `${projection.horizon_days || 15} 个交易日`,
    anchorDate: projection.anchor_date || null,
    optimistic: {
      label: "乐观情景",
      text: `历史相似形态上四分位走势，${retText(ret75)}`,
      value: withRet(p75, ret75),
      percentile: "P75",
    },
    base: {
      label: "基准情景",
      text: `历史相似形态中位走势，${retText(ret50)}`,
      value: withRet(p50, ret50),
      percentile: "P50 中位",
    },
    cautious: {
      label: "谨慎情景",
      text: `历史相似形态下四分位走势，${retText(ret25)}`,
      value: withRet(p25, ret25),
      percentile: "P25",
    },
  };
}
