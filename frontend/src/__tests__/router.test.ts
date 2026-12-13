import { describe, expect, it } from "vitest";
import {
  DEFAULT_SYMBOL,
  LEGACY_REDIRECT_MAP,
  resolveRoute,
  sanitizeSymbolParam,
  workspaceToPath,
} from "@/lib/router";

describe("router — 6+1 canonical routes & lossless legacy redirects", () => {
  it("resolves all 6+1 canonical 2.0 routes accurately", () => {
    expect(resolveRoute("/")).toMatchObject({
      canonicalPath: "/",
      workspace: "today",
      redirectedFrom: null,
    });
    expect(resolveRoute("/market")).toMatchObject({
      canonicalPath: "/market",
      workspace: "market",
      redirectedFrom: null,
    });
    expect(resolveRoute("/stock/0700.HK?tf=4h")).toMatchObject({
      canonicalPath: "/stock/0700.HK",
      workspace: "research",
      symbol: "0700.HK",
      redirectedFrom: null,
      query: { tf: "4h" },
    });
    expect(resolveRoute("/strategy")).toMatchObject({
      canonicalPath: "/strategy",
      workspace: "strategy",
      redirectedFrom: null,
    });
    expect(resolveRoute("/opportunities")).toMatchObject({
      canonicalPath: "/opportunities",
      workspace: "portfolio",
      portfolioTab: "opportunities",
      redirectedFrom: null,
    });
    expect(resolveRoute("/portfolio")).toMatchObject({
      canonicalPath: "/portfolio",
      workspace: "portfolio",
      portfolioTab: "books",
      redirectedFrom: null,
    });
    expect(resolveRoute("/settings")).toMatchObject({
      canonicalPath: "/settings",
      workspace: "settings",
      redirectedFrom: null,
    });
  });

  it("performs lossless redirects for all retired 1.x routes while preserving query params", () => {
    expect(Object.keys(LEGACY_REDIRECT_MAP).sort()).toEqual([
      "/predictions",
      "/research",
      "/screener",
      "/signals",
      "/trading",
      "/trend",
    ]);

    expect(resolveRoute("/screener?market=US")).toMatchObject({
      canonicalPath: "/market",
      workspace: "market",
      redirectedFrom: "/screener",
      query: { market: "US" },
    });
    expect(resolveRoute("/signals")).toMatchObject({
      canonicalPath: "/opportunities",
      workspace: "portfolio",
      portfolioTab: "opportunities",
      redirectedFrom: "/signals",
    });
    expect(resolveRoute("/trading")).toMatchObject({
      canonicalPath: "/portfolio",
      workspace: "portfolio",
      portfolioTab: "books",
      redirectedFrom: "/trading",
    });
    expect(resolveRoute("/trend?tf=1d")).toMatchObject({
      canonicalPath: `/stock/${DEFAULT_SYMBOL}`,
      workspace: "research",
      symbol: DEFAULT_SYMBOL,
      redirectedFrom: "/trend",
      query: { tf: "1d" },
    });
    expect(resolveRoute("/research")).toMatchObject({
      canonicalPath: `/stock/${DEFAULT_SYMBOL}`,
      workspace: "research",
      symbol: DEFAULT_SYMBOL,
      redirectedFrom: "/research",
    });
    expect(resolveRoute("/research/aapl?replay_cutoff_utc=2026-10-01T00:00:00Z")).toMatchObject({
      canonicalPath: "/stock/AAPL",
      workspace: "research",
      symbol: "AAPL",
      redirectedFrom: "/research/aapl",
      query: { replay_cutoff_utc: "2026-10-01T00:00:00Z" },
    });
    expect(resolveRoute("/predictions")).toMatchObject({
      canonicalPath: "/opportunities",
      workspace: "portfolio",
      portfolioTab: "opportunities",
      redirectedFrom: "/predictions",
    });
  });

  it("sanitizes symbols and constructs canonical paths cleanly", () => {
    expect(sanitizeSymbolParam("nvda")).toBe("NVDA");
    expect(sanitizeSymbolParam("  0700.hk ")).toBe("0700.HK");
    expect(sanitizeSymbolParam("   ")).toBe(DEFAULT_SYMBOL);

    expect(workspaceToPath("today")).toBe("/");
    expect(workspaceToPath("market", { query: { theme: "ai_infra" } })).toBe("/market?theme=ai_infra");
    expect(workspaceToPath("research", { symbol: "MSFT", query: { tf: "4h" } })).toBe("/stock/MSFT?tf=4h");
    expect(workspaceToPath("strategy")).toBe("/strategy");
    expect(workspaceToPath("portfolio", { portfolioTab: "opportunities" })).toBe("/opportunities");
    expect(workspaceToPath("portfolio", { portfolioTab: "books" })).toBe("/portfolio");
    expect(workspaceToPath("portfolio", { portfolioTab: "journal" })).toBe("/portfolio?tab=journal");
    expect(workspaceToPath("settings")).toBe("/settings");
  });
});
