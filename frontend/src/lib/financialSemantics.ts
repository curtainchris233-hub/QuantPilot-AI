export type PeStatus =
  | "applicable"
  | "missing"
  | "not_applicable_loss"
  | "not_applicable_zero_profit"
  | "not_applicable_asset"
  | "not_applicable_inconsistent";

export type PeSemantics = {
  status: PeStatus;
  applicable: boolean;
  comparable: number | null;
  label: string;
};

function finite(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/**
 * A negative PE is not a valuation multiple. Keep that meaning identical in
 * charts, stock details, research copy and score explanations.
 */
export function classifyPe(
  peTtm: number | null | undefined,
  netIncome?: number | null,
  assetClass?: string | null,
): PeSemantics {
  const normalizedAssetClass = (assetClass || "").toLowerCase();
  if (["crypto", "index", "etf", "fund"].includes(normalizedAssetClass)) {
    return {
      status: "not_applicable_asset",
      applicable: false,
      comparable: null,
      label: "不适用（非公司资产）",
    };
  }

  const pe = finite(peTtm);
  const income = finite(netIncome);
  if ((income !== null && income < 0) || (pe !== null && pe < 0)) {
    return {
      status: "not_applicable_loss",
      applicable: false,
      comparable: null,
      label: "不适用（亏损）",
    };
  }
  if ((income !== null && income === 0) || (pe !== null && pe === 0)) {
    return {
      status: "not_applicable_zero_profit",
      applicable: false,
      comparable: null,
      label: "不适用（利润为零）",
    };
  }
  if (pe === null) {
    return { status: "missing", applicable: false, comparable: null, label: "数据暂缺" };
  }
  if (income !== null && income > 0 && pe <= 0) {
    return {
      status: "not_applicable_inconsistent",
      applicable: false,
      comparable: null,
      label: "不适用（利润与估值矛盾）",
    };
  }
  return { status: "applicable", applicable: true, comparable: pe, label: "适用" };
}

export function formatPe(
  peTtm: number | null | undefined,
  netIncome?: number | null,
  assetClass?: string | null,
): string {
  const semantics = classifyPe(peTtm, netIncome, assetClass);
  if (!semantics.applicable || semantics.comparable === null) return semantics.label;
  return `${semantics.comparable.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} 倍`;
}
