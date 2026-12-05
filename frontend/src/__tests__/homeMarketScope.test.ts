import { describe, expect, it } from "vitest";
import {
  buildAiViewRows,
  buildMarketReadRows,
  homeMarketScope,
} from "../features/home/useHomeData";
import type {
  MarketNewsResponse,
  MarketRegimeResponse,
  MarketTemperatureResponse,
  ThemeRotationResponse,
} from "../lib/api";

const US_REGIME = {
  updated_at: "2026-12-05T01:30:00+00:00",
  vix_regime: {
    available: true,
    badge_zh: "波动率偏低",
    summary_zh: "VIX 期限结构处于平静区间。",
    tone: "positive",
  },
  cross_market_liquidity: {
    available: true,
    badge_zh: "流动性平稳",
    summary_zh: "信用与美元压力未触发警报。",
    stress_level: "normal",
  },
} as unknown as MarketRegimeResponse;

const US_TEMPERATURE = {
  updated_at: "2026-12-05T01:31:00+00:00",
  dimensions: [
    {
      key: "intraday_bubble_score",
      title_zh: "盘中过热",
      score: 72,
      status_zh: "短线拥挤度偏高",
    },
    {
      key: "macro_bottom_score",
      title_zh: "中期底部",
      score: 41,
      status_zh: "尚未形成右侧确认",
    },
  ],
} as unknown as MarketTemperatureResponse;

const US_ROTATION = {
  as_of: "2026-12-05T01:32:00+00:00",
  horizon_label_zh: "近 5 日",
  plain_takeaway_zh: "美股主题轮动由科技领先。",
  themes: [
    {
      theme_id: "us_ai",
      name_zh: "美股 AI",
      equal_weight_return_pct: 2.4,
      plain_summary_zh: "真实美股主题样本。",
      plain_desc_zh: "",
    },
  ],
} as unknown as ThemeRotationResponse;

function news(scope: string, asOf = "2026-12-05T01:33:00+00:00"): MarketNewsResponse {
  return {
    as_of: asOf,
    scope,
    count: 9,
    sentiment_summary: {
      bullish_count: 5,
      bearish_count: 2,
      neutral_count: 2,
      alignment: "BULLISH",
      alignment_label_zh: "偏多",
    },
  } as unknown as MarketNewsResponse;
}

describe("QP-014 首页市场上下文联动", () => {
  it("每个市场使用自己的真实数据范围与空态，并禁用美股专用来源", () => {
    expect(homeMarketScope("us")).toMatchObject({
      newsScope: "us",
      hasMarketRead: true,
      hasThemeRotation: true,
      hasSectors: true,
    });
    expect(homeMarketScope("hk")).toMatchObject({
      newsScope: "hk",
      hasMarketRead: false,
      hasThemeRotation: false,
      hasSectors: false,
    });
    expect(homeMarketScope("cn")).toMatchObject({
      newsScope: "cn",
      hasMarketRead: false,
      hasThemeRotation: false,
      hasSectors: false,
    });
    expect(homeMarketScope("crypto")).toMatchObject({
      newsScope: "all",
      hasMarketNews: false,
      hasMarketRead: false,
      hasThemeRotation: false,
      hasSectors: false,
    });
  });

  it("非美股即使收到美股 regime/temperature 也不会冒充市场解读", () => {
    const usRows = buildMarketReadRows("us", US_REGIME, US_TEMPERATURE);
    expect(usRows).toHaveLength(4);
    expect(usRows[0]).toMatchObject({
      title: "美股 VIX · 波动率偏低",
    });
    expect(usRows[0].desc).toContain("来源：美股 VIX 期限结构");

    expect(buildMarketReadRows("hk", US_REGIME, US_TEMPERATURE)).toEqual([]);
    expect(buildMarketReadRows("cn", US_REGIME, US_TEMPERATURE)).toEqual([]);
    expect(buildMarketReadRows("crypto", US_REGIME, US_TEMPERATURE)).toEqual([]);
  });

  it("港股/A 股 AI 观点只使用对应市场资讯情绪，不混入美股主题轮动", () => {
    const hkRows = buildAiViewRows("hk", US_ROTATION, news("hk"));
    expect(hkRows).toHaveLength(1);
    expect(hkRows[0].key).toBe("sentiment");
    expect(hkRows[0].title).toBe("港股资讯情绪：偏多");
    expect(hkRows[0].desc).toContain("来源：港股授权资讯");
    expect(hkRows.some((row) => row.key === "rotation" || row.key.startsWith("theme-"))).toBe(false);

    const cnRows = buildAiViewRows("cn", US_ROTATION, news("cn"));
    expect(cnRows).toHaveLength(1);
    expect(cnRows[0].title).toBe("A股资讯情绪：偏多");
  });

  it("加密没有专属资讯 scope 时不拿跨市场新闻冒充 AI 观点", () => {
    expect(buildAiViewRows("crypto", US_ROTATION, news("all"))).toEqual([]);
    expect(homeMarketScope("crypto").aiViewEmpty).toContain("跨市场新闻不会被当作加密观点");
    expect(homeMarketScope("crypto").sectorsEmpty).toContain("没有股票行业分类");
  });

  it("美股仍保留真实主题轮动与美股资讯情绪", () => {
    const rows = buildAiViewRows("us", US_ROTATION, news("us"));
    expect(rows.map((row) => row.key)).toContain("rotation");
    expect(rows.map((row) => row.key)).toContain("theme-us_ai");
    expect(rows.map((row) => row.key)).toContain("sentiment");
  });
});
