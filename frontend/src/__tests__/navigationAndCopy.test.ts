import { describe, expect, it } from "vitest";
import {
  INVESTOR_GLOSSARY,
  PRIMARY_NAV_ITEMS,
  RESEARCH_HUB_TABS,
  SETTINGS_NAV_ITEM,
  WORKSPACE_NAV_ITEMS,
  isNavItemActive,
  resolvePageContext,
} from "../lib/navigation";
import { MARKET_SWITCH_ITEMS, MARKET_INDEX_SPECS, marketIndexSymbols } from "../lib/markets";
import { resolveMarketColorPalette } from "../lib/marketColors";
import {
  ALERT_TIER_COPY,
  labelAblationDecisionZh,
  labelAllocationMethodZh,
  labelDeliveryStageZh,
  labelExecutionFillZh,
  labelExecutionStatusZh,
  labelMetricKeyZh,
  labelModelGateZh,
  labelThemeZh,
  labelUniversePoolZh,
} from "../lib/copy";
import { RESOURCE_STALE_MS } from "../hooks/useResource";

describe("Flat 5+1 IA Navigation & Unified Stock Research", () => {
  it("exposes exactly 5 daily workspace items + 1 pinned Settings item in approved order", () => {
    expect(PRIMARY_NAV_ITEMS).toHaveLength(6);
    expect(PRIMARY_NAV_ITEMS.map((item) => item.label)).toEqual([
      "首页",
      "行情与选股",
      "策略与回测",
      "信号与提醒",
      "模拟交易",
      "系统设置",
    ]);
    expect(PRIMARY_NAV_ITEMS.map((item) => item.href)).toEqual([
      "/",
      "/screener",
      "/strategy",
      "/signals",
      "/trading",
      "/settings",
    ]);
    expect(WORKSPACE_NAV_ITEMS).toHaveLength(5);
    expect(SETTINGS_NAV_ITEM.href).toBe("/settings");
    expect(SETTINGS_NAV_ITEM.label).toBe("系统设置");
    const trading = PRIMARY_NAV_ITEMS.find((item) => item.href === "/trading");
    expect(trading?.label).toBe("模拟交易");
    expect(isNavItemActive("/trading", trading!)).toBe(true);
  });

  it("keeps the four-market switch and six index cards per market in one source", () => {
    expect(MARKET_SWITCH_ITEMS.map((m) => m.label)).toEqual(["美股", "港股", "A股", "加密"]);
    for (const tab of ["us", "hk", "cn", "crypto"] as const) {
      expect(MARKET_INDEX_SPECS[tab]).toHaveLength(6);
      expect(marketIndexSymbols(tab)).toHaveLength(6);
    }
    expect(MARKET_INDEX_SPECS.us.map((s) => s.symbol)).toEqual([
      "^IXIC",
      "^GSPC",
      "^DJI",
      "^HSI",
      "000001.SS",
      "BTC-USDT",
    ]);
  });

  it("highlights 行情与选股 on /screener, /stock/*, and legacy /trend, /predictions, /research routes", () => {
    const marketNav = PRIMARY_NAV_ITEMS.find((item) => item.href === "/screener");
    expect(marketNav).toBeDefined();
    expect(marketNav?.label).toBe("行情与选股");
    expect(isNavItemActive("/screener", marketNav!)).toBe(true);
    expect(isNavItemActive("/stock/SOXL", marketNav!)).toBe(true);
    expect(isNavItemActive("/predictions", marketNav!)).toBe(true);
    expect(isNavItemActive("/research", marketNav!)).toBe(true);
    expect(isNavItemActive("/trend", marketNav!)).toBe(true);
    // ml_5y 面板没有挂载点，已从可点击入口移除，避免"点进去落错页"的死链
    expect(RESEARCH_HUB_TABS.map((t) => t.id)).toEqual(["quant", "research"]);
  });

  it("resolves accurate page contexts across all routes including /stock/[symbol]", () => {
    expect(resolvePageContext("/").title).toBe("首页");
    expect(resolvePageContext("/screener").title).toBe("行情与选股");
    expect(resolvePageContext("/strategy").title).toBe("策略与回测");
    expect(resolvePageContext("/signals").title).toBe("信号与提醒");
    expect(resolvePageContext("/trading").title).toBe("模拟交易");
    expect(resolvePageContext("/settings").title).toBe("系统设置");
    expect(resolvePageContext("/stock/0700.hk").title).toBe("个股研究 · 0700.HK");
    expect(INVESTOR_GLOSSARY.length).toBeGreaterThanOrEqual(6);
  });
});

describe("Market Color Scheme (CN Red-Up Default vs US Green-Up)", () => {
  it("defaults cn scheme to Red-Up / Green-Down in both light and dark modes", () => {
    const lightCn = resolveMarketColorPalette("light", "cn");
    const lightUs = resolveMarketColorPalette("light", "us");
    expect(lightCn.up).toBe("#CF304A");
    expect(lightCn.down).toBe("#13834F");
    expect(lightUs.up).toBe("#13834F");
    expect(lightUs.down).toBe("#CF304A");

    const darkCn = resolveMarketColorPalette("dark", "cn");
    const darkUs = resolveMarketColorPalette("dark", "us");
    expect(darkCn.up).toBe("#F45C70");
    expect(darkCn.down).toBe("#2CD488");
    expect(darkUs.up).toBe("#2CD488");
    expect(darkUs.down).toBe("#F45C70");
  });
});

describe("Plain-Chinese Copy Translators & Resource Freshness Presets", () => {
  it("translates backend enum codes without exposing raw codenames", () => {
    expect(labelModelGateZh("WEAK_EDGE").label).not.toContain("WEAK_EDGE");
    expect(labelModelGateZh("FAILED_VALIDATION").tone).toBe("negative");
    expect(labelModelGateZh("PASS").tone).toBe("positive");

    expect(labelAblationDecisionZh("PROMOTE_28F").label).not.toContain("28F");
    expect(labelAblationDecisionZh("KEEP_24F").label).not.toContain("24F");

    expect(labelAllocationMethodZh("hrp")).toContain("风险分散");
    expect(labelAllocationMethodZh("min_cvar")).toContain("防大跌");
    expect(labelExecutionFillZh("NEXT_OPEN")).toContain("次日开盘价");
    expect(ALERT_TIER_COPY.L1.label).toBe("风控退出提醒");

    expect(labelExecutionStatusZh("VIRTUAL_REJECTED").label).toBe("风控拦截，未模拟下单");
    expect(labelExecutionStatusZh("VIRTUAL_FILLED").label).toBe("模拟已成交");
    expect(labelUniversePoolZh("pool:US")).toBe("美股核心池");
    expect(labelUniversePoolZh("theme:semiconductor")).toBe("半导体主线");
    expect(labelThemeZh("theme:ai_infra")).toBe("AI 算力主线");
    expect(labelMetricKeyZh("revenue_growth_yoy")).toBe("营收同比增长");
    expect(labelMetricKeyZh("fcf_to_revenue")).toBe("自由现金流占比");
    expect(labelMetricKeyZh("max_adv_pct")).toBe("单日成交额占比上限");
    expect(labelDeliveryStageZh("NOT_CONFIGURED").label).toContain("未配置");
    expect(labelDeliveryStageZh("DELIVERED").tone).toBe("positive");
    expect(labelDeliveryStageZh("BOUNCED").tone).toBe("negative");
  });

  it("orders resource cache freshness tiers strictly realtime < standard < slow", () => {
    expect(RESOURCE_STALE_MS.realtime).toBeLessThan(RESOURCE_STALE_MS.standard);
    expect(RESOURCE_STALE_MS.standard).toBeLessThan(RESOURCE_STALE_MS.slow);
  });
});
