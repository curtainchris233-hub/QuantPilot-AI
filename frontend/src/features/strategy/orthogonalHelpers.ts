export type SemanticPillTone = "positive" | "negative" | "caution" | "accent" | "neutral";

export function honestVerdictPill(verdict: string): { label: string; tone: SemanticPillTone } {
  switch ((verdict || "").toUpperCase()) {
    case "PASS":
      return { label: "实证通过", tone: "positive" };
    case "WARN":
      return { label: "谨慎观察", tone: "caution" };
    case "REJECT":
      return { label: "暂不启用", tone: "negative" };
    default:
      return { label: "待校验", tone: "neutral" };
  }
}

export function buildOverlayPills(overlay: Record<string, unknown>): string[] {
  const tags: string[] = [];
  if (overlay.regime_cash_shield) {
    tags.push("大盘弱势保护伞");
  }
  const tv = Number(overlay.target_vol_pct);
  if (Number.isFinite(tv) && tv > 0) {
    tags.push(`目标波动 ${Math.round(tv * 100)}%`);
  }
  const park = typeof overlay.cash_parking_symbol === "string" ? overlay.cash_parking_symbol.trim() : "";
  if (park) {
    tags.push(`闲置资金停泊 ${park}`);
  }
  if (overlay.daily_atr_stop_enabled) {
    const maxSl = Number(overlay.max_stop_loss_pct);
    const slPct = Number.isFinite(maxSl) && maxSl > 0 ? `-${Math.round(maxSl * 100)}%` : "-8%";
    tags.push(`动态止损 ${slPct}`);
  }
  const be = Number(overlay.breakeven_activate_pct);
  if (Number.isFinite(be) && be > 0) {
    tags.push(`保本棘轮 +${Math.round(be * 100)}%`);
  }
  return tags;
}

export function corrCellClass(val: number | null, isDiag: boolean): string {
  if (isDiag) return "bg-surfaceMuted text-muted font-medium";
  if (val == null || !Number.isFinite(val)) return "bg-surface text-muted";
  const absVal = Math.abs(val);
  if (absVal >= 0.75) return "bg-negativeSoft text-negative font-semibold";
  if (absVal >= 0.45) return "bg-cautionSoft text-caution font-medium";
  if (absVal <= 0.20) return "bg-positiveSoft/70 text-positive font-medium";
  return "bg-surface text-inkSoft";
}

export function auditEventTone(eventType: string): SemanticPillTone {
  switch ((eventType || "").toUpperCase()) {
    case "AUTO_PROMOTE":
      return "positive";
    case "AUTO_ELIMINATE":
    case "MANUAL_PRUNE":
      return "negative";
    case "COOLDOWN_TICK":
      return "caution";
    case "GUARDRAIL_BLOCKED":
      return "accent";
    default:
      return "neutral";
  }
}
