export type StrategyStudioMode = "compare" | "workshop" | "factor-lab";

export const DEFAULT_COMPARE_IDS = [
  "A1_TSMOM_EMA_ADX",
  "B1_SWING_3_5D_ATR",
  "D1_TTM_SQUEEZE_ORB",
] as const;

export interface VerdictDisplayMeta {
  readonly shortLabel: string;
  readonly fullLabel: string;
  readonly dotClass: string;
}

export function formatVerdictMeta(verdict: string): VerdictDisplayMeta {
  const code = String(verdict || "").toUpperCase();
  if (code === "RETAIN") {
    return { shortLabel: "保留", fullLabel: "前向保留", dotClass: "status-dot-ok" };
  }
  if (code === "WATCH") {
    return { shortLabel: "观察", fullLabel: "前向观察", dotClass: "status-dot-accent" };
  }
  if (code === "DEMOTE") {
    return { shortLabel: "降权", fullLabel: "降权观察", dotClass: "status-dot-warn" };
  }
  return { shortLabel: "淘汰", fullLabel: "已淘汰", dotClass: "status-dot-err" };
}

export function formatStrategyFamilyZh(family: string | null | undefined): string {
  const code = String(family || "").toUpperCase();
  const map: Record<string, string> = {
    TREND_FOLLOWING: "趋势跟踪",
    SHORT_TERM_MOMENTUM: "短线动量",
    VOLATILITY_BREAKOUT: "波动突破",
    MEAN_REVERSION: "均值回归",
    MEAN_REVERSION_MULTI_TF: "多周期均值回归",
    MARKET_STRUCTURE: "市场结构",
    VOLUME_ORDERFLOW: "量价订单流",
    EVENT_DRIVEN_PEAD: "事件驱动",
    SHADOW_MORTALITY: "影子淘汰",
  };
  return map[code] || family || "系统策略";
}

export const VALIDATION_BADGE_LABELS: Readonly<Record<string, string>> = {
  VALIDATED_CHAMPION: "已过门禁",
  CORE_10_PASSED_SHADOW_PENDING: "S1-10 通过·待前向",
  UNVALIDATED_DEMOTED: "未过门禁 · 降权",
  UNVALIDATED_RESEARCH_CANDIDATE: "待验证",
  RETIRED: "已淘汰",
  REVOKED: "已吊销",
};

export function formatValidationBadgeZh(badge: string | null | undefined): string {
  const code = String(badge || "").toUpperCase();
  return VALIDATION_BADGE_LABELS[code] || badge || "待验证";
}

export function formatLifecycleStageZh(stage: string | null | undefined): string {
  const code = String(stage || "").toUpperCase();
  if (code === "RESEARCH_DRAFT") return "研究草稿";
  if (code === "SHADOW_PAPER") return "前向模拟";
  if (code === "VALIDATED") return "已验证";
  return stage || "研究草稿";
}

/**
 * Enforces 2..3 distinct strategy IDs for aligned side-by-side comparison.
 */
export function toggleCompareSelection(
  currentIds: ReadonlyArray<string>,
  targetId: string,
): { nextIds: string[]; notice?: string } {
  const exists = currentIds.includes(targetId);
  if (exists) {
    if (currentIds.length <= 2) {
      return { nextIds: [...currentIds], notice: "并排对比至少保留 2 个策略" };
    }
    return { nextIds: currentIds.filter((id) => id !== targetId) };
  }
  const next = [...currentIds];
  if (next.length >= 3) {
    next.shift();
  }
  next.push(targetId);
  return { nextIds: next };
}

export function fmtSignedPct(val: number | null | undefined, digits = 1): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(digits)}%`;
}

export function fmtNum(val: number | null | undefined, digits = 2): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return val.toFixed(digits);
}

export function fmtR(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}R`;
}

export function regimeCellToneClass(status: string): string {
  const s = String(status || "").toUpperCase();
  if (s === "VALID") return "regime-strong";
  if (s === "THROTTLE") return "regime-weak";
  return "regime-neutral";
}

export function shortRegimeLabel(cell: { key: string; label_zh: string }): string {
  const k = cell.key.toUpperCase();
  if (k.includes("UP_NORMAL") || k.includes("UP_LOW")) return "多稳";
  if (k.includes("UP_HIGH")) return "多波";
  if (k.includes("RANGE")) return "震荡";
  if (k.includes("DOWN")) return "下行";
  return cell.label_zh.slice(0, 2);
}

export function shortPitGrade(grade: string): string {
  if (grade === "PIT_VERIFIED") return "PIT 已验证";
  if (grade === "PARTIAL_SURVIVORSHIP_WARN") return "部分幸存者提示";
  return "非 PIT 探索";
}

export function shortRegimeZh(code: string | null | undefined): string {
  const map: Record<string, string> = {
    UP_LOW_VOL: "上行低波",
    UP_NORMAL: "上行常态",
    UP_HIGH_VOL: "上行高波",
    RANGE_LOW_VOL: "震荡低波",
    RANGE_HIGH_VOL: "震荡高波",
    DOWN_TREND: "下行趋势",
  };
  return (code && map[code]) || code || "—";
}
