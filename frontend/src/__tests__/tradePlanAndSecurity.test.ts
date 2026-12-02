import { describe, expect, it } from "vitest";
import { resolveTradePlanOrderMeta } from "../lib/tradePlanOrder";

describe("TradePlanModal dynamic BUY/SELL side resolution (UX-01)", () => {
  it("resolves BUY plans with cash check enabled", () => {
    const buy = resolveTradePlanOrderMeta("BUY");
    expect(buy.side).toBe("BUY");
    expect(buy.isSell).toBe(false);
    expect(buy.confirmLabel).toBe("确认模拟买入");
    expect(buy.requiresCashCheck).toBe(true);
  });

  it("resolves SELL / REDUCE / EXIT plans as SELL without blocking on cash", () => {
    for (const raw of ["SELL", "sell", "REDUCE", "EXIT"]) {
      const meta = resolveTradePlanOrderMeta(raw);
      expect(meta.side).toBe("SELL");
      expect(meta.isSell).toBe(true);
      expect(meta.confirmLabel).toBe("确认模拟卖出");
      expect(meta.requiresCashCheck).toBe(false);
    }
  });

  it("falls back safely to BUY when side is missing", () => {
    expect(resolveTradePlanOrderMeta(undefined).side).toBe("BUY");
    expect(resolveTradePlanOrderMeta(null).side).toBe("BUY");
  });
});
