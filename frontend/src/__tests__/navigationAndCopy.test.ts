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

describe("Flat 8-Item IA Navigation & Unified Research Hub", () => {
  it("exposes exactly 8 flat primary nav items in the approved order (no group captions)", () => {
    expect(PRIMARY_NAV_ITEMS).toHaveLength(8);
    expect(PRIMARY_NAV_ITEMS.map((item) => item.label)).toEqual([
      "投资工作台",
      "选股雷达",
      "K线趋势",
      "投研分析",
      "策略中心",
      "信号中心",
      "模拟交易",
      "系统设置",
    ]);
    expect(PRIMARY_NAV_ITEMS.map((item) => item.href)).toEqual([
      "/",
      "/screener",
      "/trend",
      "/predictions",
      "/strategy",
      "/signals",
      "/trading",
      "/settings",
    ]);
    // 系统设置 is the eighth item and stays available as the named export.
    expect(WORKSPACE_NAV_ITEMS).toHaveLength(7);
    expect(SETTINGS_NAV_ITEM.href).toBe("/settings");
    expect(SETTINGS_NAV_ITEM.label).toBe("系统设置");
    // 「自动影子盘」 was renamed to 「模拟交易」; the route and matchPrefixes are unchanged.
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
    // Default 美股 state must render exactly the six indices of the approved reference.
    expect(MARKET_INDEX_SPECS.us.map((s) => s.symbol)).toEqual([
      "^IXIC",
      "^GSPC",
      "^DJI",
      "^HSI",
      "000001.SS",
      "BTC-USDT",
    ]);
  });

  it("highlights 投研分析 on both /predictions and /research without broken links", () => {
    const hub = PRIMARY_NAV_ITEMS.find((item) => item.href === "/predictions");
    expect(hub).toBeDefined();
    expect(hub?.label).toBe("投研分析");
    expect(isNavItemActive("/predictions", hub!)).toBe(true);
    expect(isNavItemActive("/research", hub!)).toBe(true);
    expect(isNavItemActive("/trend", hub!)).toBe(false);
    expect(RESEARCH_HUB_TABS.map((t) => t.id)).toEqual(["quant", "research", "ml_5y"]);
    expect(RESEARCH_HUB_TABS[0]?.label).toContain("五维");
    expect(RESEARCH_HUB_TABS[1]?.href).toBe("/predictions?view=report");
  });

  it("resolves accurate page contexts across all routes including /stock/[symbol]", () => {
    expect(resolvePageContext("/").title).toBe("投资工作台");
    expect(resolvePageContext("/predictions").title).toBe("投研分析 · 量化体检");
    expect(resolvePageContext("/research").title).toBe("投研分析 · AI 研报");
    expect(resolvePageContext("/settings").title).toBe("系统设置");
    expect(resolvePageContext("/stock/0700.hk").title).toBe("个股详情 · 0700.HK");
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
    expect(labelDeliveryStageZh("SENT").label).toBe("投递状态未返回/未验证");
    expect(labelDeliveryStageZh("PROVIDER_ACCEPTED").label).toBe("服务商已受理");
    expect(labelDeliveryStageZh("DELIVERED").label).toBe("已送达");
    expect(labelDeliveryStageZh("DELIVERED").tone).toBe("positive");
    expect(labelDeliveryStageZh("BOUNCED").tone).toBe("negative");
    expect(labelDeliveryStageZh(undefined).label).toBe("投递状态未返回/未验证");
    expect(labelDeliveryStageZh("LEGACY_SENT_UNVERIFIED").label).toBe("投递状态未返回/未验证");
  });

  it("orders resource cache freshness tiers strictly realtime < standard < slow", () => {
    expect(RESOURCE_STALE_MS.realtime).toBeLessThan(RESOURCE_STALE_MS.standard);
    expect(RESOURCE_STALE_MS.standard).toBeLessThan(RESOURCE_STALE_MS.slow);
  });
});
