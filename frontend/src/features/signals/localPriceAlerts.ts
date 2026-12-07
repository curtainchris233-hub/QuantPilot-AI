import { fmtMoney, inferCurrencyFromSymbol } from "@/components/ui";

export type LocalAlertRuleKind =
  | "PRICE_ABOVE"
  | "PRICE_BELOW"
  | "MA20_CROSS_ABOVE"
  | "MA20_CROSS_BELOW"
  | "MA60_CROSS_ABOVE"
  | "MA60_CROSS_BELOW";

export type LocalPriceAlertRule = {
  id: string;
  symbol: string;
  kind: LocalAlertRuleKind;
  target_price: number | null;
  note: string;
  active: boolean;
  triggered: boolean;
  last_price: number | null;
  last_ma_value: number | null;
  last_checked_at: string | null;
  trigger_detail_zh: string | null;
  created_at: string;
};

export type LocalAlertMarketSnapshot = {
  price: number | null;
  prevClose?: number | null;
  ma20?: number | null;
  prevMa20?: number | null;
  ma60?: number | null;
  prevMa60?: number | null;
  checkedAt?: string;
};

export const LOCAL_PRICE_ALERTS_STORAGE_KEY = "qp.localPriceAlerts.v1";

export const LOCAL_ALERT_KIND_META: Record<
  LocalAlertRuleKind,
  {
    label: string;
    shortLabel: string;
    group: "PRICE" | "MA";
    maPeriod?: 20 | 60;
    direction: "ABOVE" | "BELOW";
  }
> = {
  PRICE_ABOVE: {
    label: "价格向上突破目标价",
    shortLabel: "向上突破",
    group: "PRICE",
    direction: "ABOVE",
  },
  PRICE_BELOW: {
    label: "价格向下跌破目标价",
    shortLabel: "向下跌破",
    group: "PRICE",
    direction: "BELOW",
  },
  MA20_CROSS_ABOVE: {
    label: "收盘/现价上穿 MA20 均线",
    shortLabel: "上穿 MA20",
    group: "MA",
    maPeriod: 20,
    direction: "ABOVE",
  },
  MA20_CROSS_BELOW: {
    label: "收盘/现价下穿 MA20 均线",
    shortLabel: "下穿 MA20",
    group: "MA",
    maPeriod: 20,
    direction: "BELOW",
  },
  MA60_CROSS_ABOVE: {
    label: "收盘/现价上穿 MA60 均线",
    shortLabel: "上穿 MA60",
    group: "MA",
    maPeriod: 60,
    direction: "ABOVE",
  },
  MA60_CROSS_BELOW: {
    label: "收盘/现价下穿 MA60 均线",
    shortLabel: "下穿 MA60",
    group: "MA",
    maPeriod: 60,
    direction: "BELOW",
  },
};

export function formatLocalAlertSummary(rule: Pick<LocalPriceAlertRule, "symbol" | "kind" | "target_price">): string {
  const ccy = inferCurrencyFromSymbol(rule.symbol);
  switch (rule.kind) {
    case "PRICE_ABOVE":
      return `${rule.symbol} 突破 ${rule.target_price != null ? fmtMoney(rule.target_price, 2, ccy) : "目标价"}`;
    case "PRICE_BELOW":
      return `${rule.symbol} 跌破 ${rule.target_price != null ? fmtMoney(rule.target_price, 2, ccy) : "目标价"}`;
    case "MA20_CROSS_ABOVE":
      return `${rule.symbol} 上穿 MA20 均线`;
    case "MA20_CROSS_BELOW":
      return `${rule.symbol} 下穿 MA20 均线`;
    case "MA60_CROSS_ABOVE":
      return `${rule.symbol} 上穿 MA60 均线`;
    case "MA60_CROSS_BELOW":
      return `${rule.symbol} 下穿 MA60 均线`;
    default:
      return rule.symbol;
  }
}

export function computeMovingAveragePair(
  closes: number[],
  period: number,
): { current: number | null; previous: number | null } {
  const valid = closes.filter((v) => typeof v === "number" && Number.isFinite(v) && v > 0);
  if (valid.length < period) {
    return { current: null, previous: null };
  }
  const tail = valid.slice(-period);
  const current = tail.reduce((acc, v) => acc + v, 0) / period;
  if (valid.length < period + 1) {
    return { current, previous: null };
  }
  const prevTail = valid.slice(-(period + 1), -1);
  const previous = prevTail.reduce((acc, v) => acc + v, 0) / period;
  return { current, previous };
}

export function evaluateLocalPriceAlert(
  rule: LocalPriceAlertRule,
  snapshot: LocalAlertMarketSnapshot,
): LocalPriceAlertRule {
  const checkedAt = snapshot.checkedAt || new Date().toISOString();
  const price =
    typeof snapshot.price === "number" && Number.isFinite(snapshot.price) && snapshot.price > 0
      ? snapshot.price
      : null;

  if (!rule.active) {
    return {
      ...rule,
      last_price: price ?? rule.last_price,
      last_checked_at: checkedAt,
    };
  }

  if (price == null) {
    return {
      ...rule,
      last_checked_at: checkedAt,
      trigger_detail_zh: "暂未获取到最新快照报价",
    };
  }

  const ccy = inferCurrencyFromSymbol(rule.symbol);

  if (rule.kind === "PRICE_ABOVE" || rule.kind === "PRICE_BELOW") {
    const target = rule.target_price;
    if (target == null || !Number.isFinite(target) || target <= 0) {
      return { ...rule, last_price: price, last_checked_at: checkedAt };
    }
    const hit = rule.kind === "PRICE_ABOVE" ? price >= target : price <= target;
    const diffPct = ((price - target) / target) * 100;
    return {
      ...rule,
      triggered: hit,
      last_price: price,
      last_ma_value: null,
      last_checked_at: checkedAt,
      trigger_detail_zh: hit
        ? `已触发：当前 ${fmtMoney(price, 2, ccy)} ${rule.kind === "PRICE_ABOVE" ? "≥" : "≤"} 目标 ${fmtMoney(target, 2, ccy)}`
        : `距目标 ${diffPct >= 0 ? "+" : ""}${diffPct.toFixed(2)}%`,
    };
  }

  const isMa20 = rule.kind === "MA20_CROSS_ABOVE" || rule.kind === "MA20_CROSS_BELOW";
  const maLabel = isMa20 ? "MA20" : "MA60";
  const maCurr = isMa20 ? snapshot.ma20 ?? null : snapshot.ma60 ?? null;
  const maPrev = isMa20 ? snapshot.prevMa20 ?? null : snapshot.prevMa60 ?? null;
  const prevClose = snapshot.prevClose ?? null;

  if (maCurr == null || !Number.isFinite(maCurr) || maCurr <= 0) {
    return {
      ...rule,
      last_price: price,
      last_ma_value: null,
      last_checked_at: checkedAt,
      trigger_detail_zh: `${maLabel} 均线历史样本不足，暂无法判定`,
    };
  }

  const isAbove = rule.kind === "MA20_CROSS_ABOVE" || rule.kind === "MA60_CROSS_ABOVE";
  const crossed =
    prevClose != null && maPrev != null
      ? isAbove
        ? prevClose <= maPrev && price > maCurr
        : prevClose >= maPrev && price < maCurr
      : isAbove
        ? price > maCurr
        : price < maCurr;

  const gapPct = ((price - maCurr) / maCurr) * 100;
  return {
    ...rule,
    triggered: crossed,
    last_price: price,
    last_ma_value: maCurr,
    last_checked_at: checkedAt,
    trigger_detail_zh: crossed
      ? `已触发：现价 ${fmtMoney(price, 2, ccy)} ${isAbove ? "上穿" : "下穿"} ${maLabel}（${fmtMoney(maCurr, 2, ccy)}）`
      : `当前相对 ${maLabel}（${fmtMoney(maCurr, 2, ccy)}）偏离 ${gapPct >= 0 ? "+" : ""}${gapPct.toFixed(2)}%`,
  };
}

export function readLocalPriceAlerts(): LocalPriceAlertRule[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(LOCAL_PRICE_ALERTS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is LocalPriceAlertRule =>
        Boolean(item) &&
        typeof item.id === "string" &&
        typeof item.symbol === "string" &&
        typeof item.kind === "string" &&
        item.kind in LOCAL_ALERT_KIND_META,
    );
  } catch {
    return [];
  }
}

export function saveLocalPriceAlerts(items: LocalPriceAlertRule[]): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(LOCAL_PRICE_ALERTS_STORAGE_KEY, JSON.stringify(items));
  } catch {
    /* quota or private mode */
  }
}
