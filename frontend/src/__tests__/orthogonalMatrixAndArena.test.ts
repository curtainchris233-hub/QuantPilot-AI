import { describe, expect, it } from "vitest";
import { labelUniversePoolZh } from "../lib/copy";
import {
  auditEventTone,
  buildOverlayPills,
  corrCellClass,
  honestVerdictPill,
} from "../features/strategy/orthogonalHelpers";

describe("V7.2 Orthogonal Strategy Matrix & Shadow Governance Helpers", () => {
  it("translates expanded US_BROAD and US_ETF universe pools into plain Chinese", () => {
    expect(labelUniversePoolZh("pool:US_BROAD")).toBe("美股跨行业均衡池");
    expect(labelUniversePoolZh("pool:US_ETF")).toBe("美股股债金 ETF 池");
  });

  it("maps empirical validation verdicts honestly without masking WARN or REJECT as PASS", () => {
    expect(honestVerdictPill("PASS")).toEqual({ label: "实证通过", tone: "positive" });
    expect(honestVerdictPill("WARN")).toEqual({ label: "谨慎观察", tone: "caution" });
    expect(honestVerdictPill("REJECT")).toEqual({ label: "暂不启用", tone: "negative" });
    expect(honestVerdictPill("UNKNOWN")).toEqual({ label: "待校验", tone: "neutral" });
  });

  it("formats shared RiskOverlay configuration into investor-readable pills", () => {
    const pills = buildOverlayPills({
      regime_cash_shield: true,
      target_vol_pct: 0.16,
      cash_parking_symbol: "SGOV",
      daily_atr_stop_enabled: true,
      max_stop_loss_pct: 0.08,
      breakeven_activate_pct: 0.06,
    });
    expect(pills).toEqual([
      "大盘弱势保护伞",
      "目标波动 16%",
      "闲置资金停泊 SGOV",
      "动态止损 -8%",
      "保本棘轮 +6%",
    ]);
  });

  it("highlights high pairwise correlation (>= 0.75) as negative warning and low (<= 0.20) as positive", () => {
    expect(corrCellClass(1.0, true)).toContain("bg-surfaceMuted");
    expect(corrCellClass(0.81, false)).toContain("text-negative");
    expect(corrCellClass(-0.78, false)).toContain("text-negative");
    expect(corrCellClass(0.52, false)).toContain("text-caution");
    expect(corrCellClass(0.14, false)).toContain("text-positive");
    expect(corrCellClass(null, false)).toContain("text-muted");
  });

  it("maps arena governance audit event types to distinct semantic tones", () => {
    expect(auditEventTone("AUTO_PROMOTE")).toBe("positive");
    expect(auditEventTone("AUTO_ELIMINATE")).toBe("negative");
    expect(auditEventTone("MANUAL_PRUNE")).toBe("negative");
    expect(auditEventTone("COOLDOWN_TICK")).toBe("caution");
    expect(auditEventTone("GUARDRAIL_BLOCKED")).toBe("accent");
    expect(auditEventTone("OTHER")).toBe("neutral");
  });
});
