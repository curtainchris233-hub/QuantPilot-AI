import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

/**
 * QuantPilot AI 2.0 Design Contract Suite — ACC-01 .. ACC-06
 *
 * Strictly enforces against the live Vite 6 + React 19 SPA + FastAPI /api/v2 backend:
 * - ACC-01: Direction C Light/Dark tokens (`data-theme`), zero `--glacier-*` CSS vars
 * - ACC-02: All 6+1 canonical routes + all 5 legacy redirect aliases (zero flash, canonical URL)
 * - ACC-03: 6 viewports (`1536×960`, `1440×900`, `1366×768`, `1280×800`, `1024×768`, `390×844`)
 *           0px horizontal overflow, 44px desktop topbar (<=46px), 56px rail / 184px expanded
 *           desktop sidebar, Research `/stock/NVDA` center chart >=55% (>=85% in Focus Mode `F`)
 *           and top chrome <=112px
 * - ACC-04: Zero subjective 3D/6D composite score copy (`6D 综合分`, `3D 综合分`, `综合评分`)
 * - ACC-05: @axe-core/playwright accessibility audit across all 7 canonical routes × Light & Dark
 *           asserting 0 `critical` and 0 `serious` violations
 * - ACC-06: LWC v5 canvas mounted on `/stock/NVDA`, zero `recharts`/`echarts` artifacts,
 *           zero console errors, zero uncaught page errors, zero HTTP 5xx responses
 *
 * Run:
 *   npm run test:design
 */

type ThemeName = "light" | "dark";

interface ViewportSpec {
  readonly id: string;
  readonly width: number;
  readonly height: number;
  readonly isDesktop: boolean;
}

interface CanonicalRouteSpec {
  readonly id: string;
  readonly name: string;
  readonly route: string;
}

interface LegacyRedirectSpec {
  readonly from: string;
  readonly expectedPath: string | RegExp;
  readonly expectedLabel: string;
  readonly querySample?: string;
}

const THIS_DIR = path.dirname(fileURLToPath(import.meta.url));
const PAGES_JSON_PATH = path.resolve(THIS_DIR, "../../docs/design/approved/pages.json");

const VIEWPORTS: readonly ViewportSpec[] = [
  { id: "1536x960", width: 1536, height: 960, isDesktop: true },
  { id: "1440x900", width: 1440, height: 900, isDesktop: true },
  { id: "1366x768", width: 1366, height: 768, isDesktop: true },
  { id: "1280x800", width: 1280, height: 800, isDesktop: true },
  { id: "1024x768", width: 1024, height: 768, isDesktop: true },
  { id: "390x844", width: 390, height: 844, isDesktop: false },
];

const DESKTOP_VIEWPORTS = VIEWPORTS.filter((v) => v.isDesktop);
const THEMES: readonly ThemeName[] = ["light", "dark"];
const THEME_LABEL: Readonly<Record<ThemeName, string>> = { light: "Light", dark: "Dark" };

const CANONICAL_ROUTES: readonly CanonicalRouteSpec[] = [
  { id: "01", name: "今日简报", route: "/" },
  { id: "02", name: "市场发现", route: "/market" },
  { id: "03", name: "证券研究", route: "/stock/NVDA" },
  { id: "04", name: "策略库", route: "/strategy" },
  { id: "05", name: "机会中心", route: "/opportunities" },
  { id: "06", name: "组合与复盘", route: "/portfolio" },
  { id: "07", name: "设置与数据源", route: "/settings" },
];

const LEGACY_REDIRECTS: readonly LegacyRedirectSpec[] = [
  { from: "/screener", expectedPath: "/market", expectedLabel: "/market", querySample: "?market=US" },
  { from: "/signals", expectedPath: "/opportunities", expectedLabel: "/opportunities" },
  { from: "/trading", expectedPath: "/portfolio", expectedLabel: "/portfolio" },
  { from: "/trend", expectedPath: /^\/stock\/[A-Z0-9._-]+$/, expectedLabel: "/stock/..." },
  { from: "/research/NVDA", expectedPath: "/stock/NVDA", expectedLabel: "/stock/NVDA", querySample: "?tf=4h" },
];

const FORBIDDEN_SUBJECTIVE_PATTERNS: readonly { label: string; re: RegExp }[] = [
  { label: "6D 综合分", re: /6D\s*综合分/i },
  { label: "3D 综合分", re: /3D\s*综合分/i },
  { label: "综合评分", re: /综合评分/ },
];

const REDIRECT_FLASH_PATTERNS: readonly RegExp[] = [
  /正在跳转/,
  /\bredirecting\b/i,
  /页面已迁移/,
];

// Hard geometric constants from ACC-03
const TOPBAR_TARGET_PX = 44;
const TOPBAR_MIN_PX = 42;
const TOPBAR_MAX_PX = 46; // <=46px tolerance for subpixel border

const SIDEBAR_RAIL_TARGET_PX = 56;
const SIDEBAR_RAIL_MIN_PX = 54;
const SIDEBAR_RAIL_MAX_PX = 58;

const SIDEBAR_EXPANDED_TARGET_PX = 184;
const SIDEBAR_EXPANDED_MIN_PX = 182;
const SIDEBAR_EXPANDED_MAX_PX = 186;

const RESEARCH_CENTER_MIN_RATIO = 0.55;
const RESEARCH_FOCUS_MIN_RATIO = 0.85;
const RESEARCH_TOP_CHROME_MAX_PX = 112;

interface HealthCollector {
  readonly consoleErrors: string[];
  readonly pageErrors: string[];
  readonly http5xx: string[];
  reset(): void;
}

function attachHealthWatch(page: Page): HealthCollector {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const http5xx: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text().replace(/\s+/g, " ").slice(0, 300));
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(`${err.name}: ${err.message}`);
  });
  page.on("response", (res) => {
    if (res.status() >= 500) {
      http5xx.push(`${res.status()} ${res.request().method()} ${res.url()}`);
    }
  });

  return {
    consoleErrors,
    pageErrors,
    http5xx,
    reset() {
      consoleErrors.length = 0;
      pageErrors.length = 0;
      http5xx.length = 0;
    },
  };
}

async function primeWorkbenchPrefs(
  page: Page,
  options: { theme: ThemeName; sidebarCollapsed?: boolean },
): Promise<void> {
  const payload = {
    theme: options.theme,
    marketColors: "us",
    density: "standard",
    offlineMode: false,
    sidebarCollapsed: options.sidebarCollapsed ?? false,
    activeSymbol: "NVDA",
    customPresets: [],
    openTabs: [{ symbol: "NVDA", pinned: false }],
    closedTabsStack: [],
  };
  await page.addInitScript((serialized: string) => {
    try {
      window.localStorage.setItem("qp_workbench_prefs_v2", serialized);
    } catch {
      // Ignore storage failures in restricted frames
    }
  }, JSON.stringify(payload));
}

async function gotoRouteAndSettle(page: Page, route: string): Promise<number> {
  const response = await page.goto(route, { waitUntil: "domcontentloaded", timeout: 45_000 });
  await page.waitForSelector("#appFrame", { state: "visible", timeout: 15_000 });
  await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
  await page.waitForTimeout(300);
  return response?.status() ?? 0;
}

interface OverflowMetrics {
  readonly scrollWidth: number;
  readonly clientWidth: number;
  readonly bodyScrollWidth: number;
  readonly innerWidth: number;
  readonly overflowPx: number;
  readonly offenders: string[];
}

async function measureHorizontalOverflow(page: Page): Promise<OverflowMetrics> {
  return page.evaluate(() => {
    const de = document.documentElement;
    const clientWidth = de.clientWidth;
    const scrollWidth = de.scrollWidth;
    const bodyScrollWidth = document.body?.scrollWidth ?? scrollWidth;
    const innerWidth = window.innerWidth;
    const maxScroll = Math.max(scrollWidth, bodyScrollWidth);
    const overflowPx = Math.max(0, maxScroll - clientWidth);
    const offenders: string[] = [];

    if (overflowPx > 1) {
      const nodes = Array.from(document.querySelectorAll<HTMLElement>("body *"));
      for (const el of nodes) {
        const style = getComputedStyle(el);
        if (style.display === "none" || style.visibility === "hidden") continue;
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        if (rect.right <= clientWidth + 1) continue;
        // Skip elements intentionally clipped inside an overflow-x hidden/auto ancestor
        let clipped = false;
        let p = el.parentElement;
        while (p && p !== document.body) {
          const ps = getComputedStyle(p);
          if (
            ps.overflowX === "hidden" ||
            ps.overflowX === "auto" ||
            ps.overflowX === "scroll" ||
            ps.overflowX === "clip"
          ) {
            const pr = p.getBoundingClientRect();
            if (pr.right <= clientWidth + 1) {
              clipped = true;
              break;
            }
          }
          p = p.parentElement;
        }
        if (clipped) continue;
        const id = el.id ? `#${el.id}` : "";
        const cls = (el.getAttribute("class") || "")
          .trim()
          .split(/\s+/)
          .filter(Boolean)
          .slice(0, 3)
          .join(".");
        offenders.push(
          `${el.tagName.toLowerCase()}${id}${cls ? `.${cls}` : ""} (right=${Math.round(rect.right)}px > ${clientWidth}px)`,
        );
        if (offenders.length >= 6) break;
      }
    }

    return {
      scrollWidth,
      clientWidth,
      bodyScrollWidth,
      innerWidth,
      overflowPx,
      offenders,
    };
  });
}

async function detectGlacierCssProperties(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found = new Set<string>();

    // 1. Inspect all loaded stylesheets for any `--glacier-*` custom property definition or usage
    const scanRules = (rules: CSSRuleList | null | undefined) => {
      if (!rules) return;
      for (const rule of Array.from(rules)) {
        if ("cssText" in rule && typeof rule.cssText === "string" && rule.cssText.includes("--glacier-")) {
          const matches = rule.cssText.match(/--glacier-[a-zA-Z0-9_-]+/g);
          if (matches) {
            for (const m of matches) found.add(`stylesheet:${m}`);
          }
        }
        if ("cssRules" in rule) {
          try {
            scanRules((rule as CSSGroupingRule).cssRules);
          } catch {
            // Ignore cross-origin / unreadable nested rules
          }
        }
      }
    };

    for (const sheet of Array.from(document.styleSheets)) {
      try {
        scanRules(sheet.cssRules);
      } catch {
        // Ignore non-same-origin sheets if any
      }
    }

    // 2. Inspect computed style declarations on core shell elements
    const targets = [
      document.documentElement,
      document.body,
      document.querySelector("#appFrame"),
      document.querySelector("header.topbar"),
      document.querySelector("aside.sidebar"),
      document.querySelector("main.main-stage"),
    ].filter((el): el is Element => Boolean(el));

    for (const el of targets) {
      const cs = getComputedStyle(el);
      for (let i = 0; i < cs.length; i += 1) {
        const prop = cs[i];
        if (prop.startsWith("--glacier-")) {
          found.add(`computed:${prop}=${cs.getPropertyValue(prop).trim()}`);
        }
      }
    }

    return Array.from(found);
  });
}

async function detectForbiddenSubjectiveText(page: Page): Promise<string[]> {
  const bodyText = await page.evaluate(() => document.body?.innerText || "");
  const hits: string[] = [];
  for (const { label, re } of FORBIDDEN_SUBJECTIVE_PATTERNS) {
    const match = re.exec(bodyText);
    if (match) {
      const idx = match.index;
      const snippet = bodyText
        .slice(Math.max(0, idx - 24), Math.min(bodyText.length, idx + 40))
        .replace(/\s+/g, " ");
      hits.push(`${label} ("...${snippet}...")`);
    }
  }
  return hits;
}

async function detectLegacyChartEngines(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const hits: string[] = [];
    const recharts = document.querySelectorAll(".recharts-wrapper, .recharts-surface");
    if (recharts.length > 0) hits.push(`recharts(${recharts.length})`);
    const echarts = document.querySelectorAll("[_echarts_instance_], .echarts");
    if (echarts.length > 0) hits.push(`echarts(${echarts.length})`);
    return hits;
  });
}

async function readShellGeometry(page: Page): Promise<{
  topbarFound: boolean;
  topbarHeight: number | null;
  topbarCssVar: string;
  sidebarFound: boolean;
  sidebarWidth: number | null;
  sidebarCssVar: string;
  appFrameClasses: string;
}> {
  return page.evaluate(() => {
    const topbar =
      document.querySelector<HTMLElement>('[data-design-shell="topbar"]') ||
      document.querySelector<HTMLElement>("header.topbar") ||
      document.querySelector<HTMLElement>('header[role="banner"]');
    const sidebar =
      document.querySelector<HTMLElement>('[data-design-shell="sidebar"]') ||
      document.querySelector<HTMLElement>("aside.sidebar") ||
      document.querySelector<HTMLElement>('aside[aria-label="主导航"]');
    const appFrame = document.querySelector<HTMLElement>("#appFrame");
    const frameStyle = appFrame ? getComputedStyle(appFrame) : getComputedStyle(document.documentElement);

    return {
      topbarFound: Boolean(topbar),
      topbarHeight: topbar ? Number(topbar.getBoundingClientRect().height.toFixed(2)) : null,
      topbarCssVar: frameStyle.getPropertyValue("--topbar-h").trim(),
      sidebarFound: Boolean(sidebar),
      sidebarWidth: sidebar ? Number(sidebar.getBoundingClientRect().width.toFixed(2)) : null,
      sidebarCssVar: frameStyle.getPropertyValue("--sidebar-w").trim(),
      appFrameClasses: appFrame?.className || "",
    };
  });
}

async function readResearchGeometry(page: Page): Promise<{
  viewportWidth: number;
  viewportHeight: number;
  layoutWidth: number | null;
  centerWidth: number | null;
  centerHeight: number | null;
  centerRatioOfViewport: number | null;
  centerRatioOfLayout: number | null;
  isFullscreen: boolean;
  topbarHeight: number | null;
  tabStripHeight: number | null;
  chartHeaderHeight: number | null;
  chartViewportTop: number | null;
  topChromeSum: number | null;
  canvasCount: number;
  canvasWidth: number | null;
  canvasHeight: number | null;
}> {
  return page.evaluate(() => {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const layout = document.querySelector<HTMLElement>("#researchLayout, .research-layout");
    const center = document.querySelector<HTMLElement>("#researchCenter, .research-center");
    const topbar = document.querySelector<HTMLElement>("header.topbar, [data-design-shell='topbar']");
    const tabStrip = document.querySelector<HTMLElement>(".research-tab-strip");
    const chartHeader = document.querySelector<HTMLElement>(".chart-header");
    const chartViewport = document.querySelector<HTMLElement>(".chart-viewport");
    const canvases = Array.from(
      document.querySelectorAll<HTMLCanvasElement>(".chart-viewport canvas, .lwc-mount canvas"),
    );
    const primaryCanvas = canvases.find((c) => {
      const r = c.getBoundingClientRect();
      return r.width > 100 && r.height > 80;
    });

    const layoutRect = layout?.getBoundingClientRect();
    const centerRect = center?.getBoundingClientRect();
    const topbarH = topbar ? Number(topbar.getBoundingClientRect().height.toFixed(2)) : null;
    const tabStripH = tabStrip ? Number(tabStrip.getBoundingClientRect().height.toFixed(2)) : null;
    const chartHeaderH = chartHeader ? Number(chartHeader.getBoundingClientRect().height.toFixed(2)) : null;
    const chartViewportTop = chartViewport ? Number(chartViewport.getBoundingClientRect().top.toFixed(2)) : null;

    const topChromeSum =
      topbarH !== null && chartHeaderH !== null
        ? Number((topbarH + (tabStripH ?? 0) + chartHeaderH).toFixed(2))
        : null;

    return {
      viewportWidth: vw,
      viewportHeight: vh,
      layoutWidth: layoutRect ? Number(layoutRect.width.toFixed(2)) : null,
      centerWidth: centerRect ? Number(centerRect.width.toFixed(2)) : null,
      centerHeight: centerRect ? Number(centerRect.height.toFixed(2)) : null,
      centerRatioOfViewport: centerRect && vw > 0 ? Number((centerRect.width / vw).toFixed(4)) : null,
      centerRatioOfLayout:
        centerRect && layoutRect && layoutRect.width > 0
          ? Number((centerRect.width / layoutRect.width).toFixed(4))
          : null,
      isFullscreen: Boolean(layout?.classList.contains("is-fullscreen")),
      topbarHeight: topbarH,
      tabStripHeight: tabStripH,
      chartHeaderHeight: chartHeaderH,
      chartViewportTop,
      topChromeSum,
      canvasCount: canvases.length,
      canvasWidth: primaryCanvas ? Math.round(primaryCanvas.getBoundingClientRect().width) : null,
      canvasHeight: primaryCanvas ? Math.round(primaryCanvas.getBoundingClientRect().height) : null,
    };
  });
}

// ============================================================================
// Suite 0: pages.json Manifest Parity Sanity Check
// ============================================================================

test.describe("ACC-02 · Manifest Parity (docs/design/approved/pages.json)", () => {
  test("pages.json contains exact 6+1 canonical 2.0 routes", () => {
    const raw = fs.readFileSync(PAGES_JSON_PATH, "utf8");
    const parsed = JSON.parse(raw) as { pages?: Array<{ route_entry: string }> };
    const manifestRoutes = (parsed.pages || []).map((p) => p.route_entry);
    expect(manifestRoutes).toEqual(CANONICAL_ROUTES.map((r) => r.route));
  });
});

// ============================================================================
// Suite 1: ACC-02 — All 5 Legacy Redirect Aliases (Zero Flash & Canonical URL)
// ============================================================================

test.describe("ACC-02 · Legacy Redirect Aliases (Zero Flash & Canonical Resolution)", () => {
  for (const redirect of LEGACY_REDIRECTS) {
    test(`${redirect.from} -> ${redirect.expectedLabel}`, async ({ page }) => {
      const health = attachHealthWatch(page);
      await page.setViewportSize({ width: 1536, height: 960 });
      await primeWorkbenchPrefs(page, { theme: "light" });

      const targetInput = `${redirect.from}${redirect.querySample || ""}`;
      const status = await gotoRouteAndSettle(page, targetInput);
      expect(status, `Legacy route ${targetInput} returned HTTP >= 400`).toBeLessThan(400);

      const resolved = await page.evaluate(() => ({
        pathname: window.location.pathname,
        search: window.location.search,
        bodyText: (document.body?.innerText || "").slice(0, 600),
      }));

      if (typeof redirect.expectedPath === "string") {
        expect(
          resolved.pathname,
          `Expected ${redirect.from} to canonically resolve to ${redirect.expectedPath}, got ${resolved.pathname}`,
        ).toBe(redirect.expectedPath);
      } else {
        expect(
          resolved.pathname,
          `Expected ${redirect.from} to canonically resolve matching ${redirect.expectedPath}, got ${resolved.pathname}`,
        ).toMatch(redirect.expectedPath);
      }

      if (redirect.querySample) {
        expect(
          resolved.search,
          `Query string ${redirect.querySample} must be preserved across redirect from ${redirect.from}`,
        ).toBe(redirect.querySample);
      }

      for (const flashRe of REDIRECT_FLASH_PATTERNS) {
        expect(
          flashRe.test(resolved.bodyText),
          `Detected legacy redirect flash copy matching ${flashRe} on ${redirect.from}`,
        ).toBe(false);
      }

      expect(health.pageErrors, `Uncaught page errors on redirect ${redirect.from}`).toEqual([]);
      expect(health.consoleErrors, `Console errors on redirect ${redirect.from}`).toEqual([]);
      expect(health.http5xx, `HTTP 5xx responses on redirect ${redirect.from}`).toEqual([]);
    });
  }
});

// ============================================================================
// Suite 2: ACC-01, ACC-04, ACC-06 — Token Purity, Zero Subjective Scores,
//          Theme Toggle & LWC v5 Surface across All 7 Canonical Routes
// ============================================================================

test.describe("ACC-01 / ACC-04 / ACC-06 · Token Purity, Zero 3D/6D Scores & Chart Engine", () => {
  for (const theme of THEMES) {
    test(`All 7 canonical routes (${THEME_LABEL[theme]}): zero --glacier-*, zero 3D/6D score text, zero recharts/echarts, zero runtime errors`, async ({
      page,
    }) => {
      const health = attachHealthWatch(page);
      await page.setViewportSize({ width: 1536, height: 960 });
      await primeWorkbenchPrefs(page, { theme });

      const failures: string[] = [];

      for (const item of CANONICAL_ROUTES) {
        health.reset();
        const status = await gotoRouteAndSettle(page, item.route);
        if (status >= 400 || status === 0) {
          failures.push(`[${item.route}] HTTP status ${status}`);
        }

        const domTheme = await page.evaluate(() => ({
          dataTheme: document.documentElement.getAttribute("data-theme"),
          hasDarkClass: document.documentElement.classList.contains("dark"),
        }));
        if (domTheme.dataTheme !== theme) {
          failures.push(`[${item.route}] data-theme expected "${theme}", got "${domTheme.dataTheme}"`);
        }
        if (domTheme.hasDarkClass !== (theme === "dark")) {
          failures.push(
            `[${item.route}] html.dark expected ${theme === "dark"}, got ${domTheme.hasDarkClass}`,
          );
        }

        const glacierHits = await detectGlacierCssProperties(page);
        if (glacierHits.length > 0) {
          failures.push(`[${item.route}] --glacier-* CSS properties found: ${glacierHits.slice(0, 6).join(", ")}`);
        }

        const subjectiveHits = await detectForbiddenSubjectiveText(page);
        if (subjectiveHits.length > 0) {
          failures.push(`[${item.route}] Subjective score text found: ${subjectiveHits.join("; ")}`);
        }

        const legacyCharts = await detectLegacyChartEngines(page);
        if (legacyCharts.length > 0) {
          failures.push(`[${item.route}] Legacy chart engine DOM found: ${legacyCharts.join(", ")}`);
        }

        if (item.route === "/stock/NVDA") {
          const geom = await readResearchGeometry(page);
          if (geom.canvasCount < 1) {
            failures.push(`[${item.route}] Expected LWC v5 <canvas> inside .chart-viewport, found 0`);
          }
        }

        if (health.pageErrors.length > 0) {
          failures.push(`[${item.route}] pageErrors: ${health.pageErrors.join(" | ")}`);
        }
        if (health.consoleErrors.length > 0) {
          failures.push(`[${item.route}] consoleErrors: ${health.consoleErrors.join(" | ")}`);
        }
        if (health.http5xx.length > 0) {
          failures.push(`[${item.route}] HTTP 5xx: ${health.http5xx.join(" | ")}`);
        }
      }

      expect(
        failures,
        `ACC-01/04/06 violations in ${THEME_LABEL[theme]} mode:\n${failures.join("\n")}`,
      ).toEqual([]);
    });
  }

  test("Interactive theme switch (#btnTheme) toggles light <-> dark cleanly on documentElement", async ({
    page,
  }) => {
    const health = attachHealthWatch(page);
    await page.setViewportSize({ width: 1536, height: 960 });
    await primeWorkbenchPrefs(page, { theme: "light" });
    await gotoRouteAndSettle(page, "/");

    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("light");

    const themeBtn = page.locator("#btnTheme");
    await expect(themeBtn).toBeVisible();
    await themeBtn.click();
    await page.waitForTimeout(150);

    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("dark");
    expect(await page.evaluate(() => document.documentElement.classList.contains("dark"))).toBe(true);

    await themeBtn.click();
    await page.waitForTimeout(150);

    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("light");
    expect(await page.evaluate(() => document.documentElement.classList.contains("dark"))).toBe(false);

    expect(health.pageErrors).toEqual([]);
    expect(health.consoleErrors).toEqual([]);
    expect(health.http5xx).toEqual([]);
  });
});

// ============================================================================
// Suite 3: ACC-03a — 6 Viewports × Light & Dark · 0px Horizontal Overflow & Health
// ============================================================================

test.describe("ACC-03a · 6 Viewports × Light & Dark · 0px Horizontal Overflow (All 7 Routes)", () => {
  for (const theme of THEMES) {
    for (const vp of VIEWPORTS) {
      test(`${vp.id} · ${THEME_LABEL[theme]} · all 7 canonical routes`, async ({ browser }) => {
        const context = await browser.newContext({
          viewport: { width: vp.width, height: vp.height },
          deviceScaleFactor: 1,
          isMobile: !vp.isDesktop,
          hasTouch: !vp.isDesktop,
        });
        const page = await context.newPage();
        const health = attachHealthWatch(page);
        await primeWorkbenchPrefs(page, { theme });

        const problems: string[] = [];

        try {
          for (const item of CANONICAL_ROUTES) {
            health.reset();
            const status = await gotoRouteAndSettle(page, item.route);
            if (status >= 400 || status === 0) {
              problems.push(`${item.route}: HTTP ${status}`);
            }

            const appliedTheme = await page.evaluate(() =>
              document.documentElement.getAttribute("data-theme"),
            );
            if (appliedTheme !== theme) {
              problems.push(`${item.route}: data-theme="${appliedTheme}" (expected "${theme}")`);
            }

            const overflow = await measureHorizontalOverflow(page);
            if (overflow.overflowPx > 1) {
              problems.push(
                `${item.route}: horizontal overflow ${overflow.overflowPx}px ` +
                  `(scrollWidth=${overflow.scrollWidth}, bodyScrollWidth=${overflow.bodyScrollWidth}, clientWidth=${overflow.clientWidth})` +
                  (overflow.offenders.length > 0 ? ` offenders=[${overflow.offenders.join("; ")}]` : ""),
              );
            }

            if (health.pageErrors.length > 0) {
              problems.push(`${item.route}: pageerror=${health.pageErrors.join(" | ")}`);
            }
            if (health.consoleErrors.length > 0) {
              problems.push(`${item.route}: console.error=${health.consoleErrors.join(" | ")}`);
            }
            if (health.http5xx.length > 0) {
              problems.push(`${item.route}: http5xx=${health.http5xx.join(" | ")}`);
            }
          }
        } finally {
          await context.close().catch(() => undefined);
        }

        expect(
          problems,
          `Viewport ${vp.id} (${THEME_LABEL[theme]}) contract failures:\n${problems.join("\n")}`,
        ).toEqual([]);
      });
    }
  }
});

// ============================================================================
// Suite 4: ACC-03b — Desktop Shell Geometry (Topbar 44px, Sidebar 56px / 184px)
// ============================================================================

test.describe("ACC-03b · Desktop Shell Geometry (Topbar 44px & Sidebar 56px Rail / 184px Expanded)", () => {
  for (const vp of DESKTOP_VIEWPORTS) {
    test(`${vp.id} · desktop topbar height === 44px (<=46px) across canonical routes`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await primeWorkbenchPrefs(page, { theme: "light" });

      const violations: string[] = [];
      for (const item of CANONICAL_ROUTES) {
        await gotoRouteAndSettle(page, item.route);
        const metrics = await readShellGeometry(page);
        if (!metrics.topbarFound || metrics.topbarHeight === null) {
          violations.push(`${item.route}: topbar not found`);
          continue;
        }
        if (metrics.topbarHeight < TOPBAR_MIN_PX || metrics.topbarHeight > TOPBAR_MAX_PX) {
          violations.push(
            `${item.route}: topbar height=${metrics.topbarHeight}px (--topbar-h=${metrics.topbarCssVar || "unset"}), ` +
              `expected ${TOPBAR_TARGET_PX}px (${TOPBAR_MIN_PX}-${TOPBAR_MAX_PX}px)`,
          );
        }
      }

      expect(
        violations,
        `Desktop topbar height violations at ${vp.id}:\n${violations.join("\n")}`,
      ).toEqual([]);
    });

    test(`${vp.id} · desktop sidebar width === 184px (expanded) and 56px (rail)`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await primeWorkbenchPrefs(page, { theme: "light", sidebarCollapsed: false });

      const violations: string[] = [];

      // 1. Expanded state on /
      await gotoRouteAndSettle(page, "/");
      const expanded = await readShellGeometry(page);
      if (!expanded.sidebarFound || expanded.sidebarWidth === null) {
        violations.push(`/: expanded sidebar not found`);
      } else if (
        expanded.sidebarWidth < SIDEBAR_EXPANDED_MIN_PX ||
        expanded.sidebarWidth > SIDEBAR_EXPANDED_MAX_PX
      ) {
        violations.push(
          `/: expanded sidebar width=${expanded.sidebarWidth}px (--sidebar-w=${expanded.sidebarCssVar || "unset"}, ` +
            `classes="${expanded.appFrameClasses}"), expected ${SIDEBAR_EXPANDED_TARGET_PX}px (${SIDEBAR_EXPANDED_MIN_PX}-${SIDEBAR_EXPANDED_MAX_PX}px)`,
        );
      }

      // 2. Rail state toggled via sidebar collapse button on /
      const collapseBtn = page.locator(".sidebar-collapse-btn").first();
      if (await collapseBtn.isVisible()) {
        await collapseBtn.click();
        await page.waitForTimeout(200);
        const toggledRail = await readShellGeometry(page);
        if (
          toggledRail.sidebarWidth === null ||
          toggledRail.sidebarWidth < SIDEBAR_RAIL_MIN_PX ||
          toggledRail.sidebarWidth > SIDEBAR_RAIL_MAX_PX
        ) {
          violations.push(
            `/ (collapsed rail): sidebar width=${toggledRail.sidebarWidth}px ` +
              `(classes="${toggledRail.appFrameClasses}"), expected ${SIDEBAR_RAIL_TARGET_PX}px (${SIDEBAR_RAIL_MIN_PX}-${SIDEBAR_RAIL_MAX_PX}px)`,
          );
        }
      } else {
        violations.push(`/: .sidebar-collapse-btn not visible`);
      }

      // 3. Auto-rail state on /stock/NVDA
      await gotoRouteAndSettle(page, "/stock/NVDA");
      const researchRail = await readShellGeometry(page);
      if (!researchRail.sidebarFound || researchRail.sidebarWidth === null) {
        violations.push(`/stock/NVDA: rail sidebar not found`);
      } else if (
        researchRail.sidebarWidth < SIDEBAR_RAIL_MIN_PX ||
        researchRail.sidebarWidth > SIDEBAR_RAIL_MAX_PX
      ) {
        violations.push(
          `/stock/NVDA (auto rail): sidebar width=${researchRail.sidebarWidth}px ` +
            `(classes="${researchRail.appFrameClasses}"), expected ${SIDEBAR_RAIL_TARGET_PX}px (${SIDEBAR_RAIL_MIN_PX}-${SIDEBAR_RAIL_MAX_PX}px)`,
        );
      }

      expect(
        violations,
        `Desktop sidebar width violations at ${vp.id}:\n${violations.join("\n")}`,
      ).toEqual([]);
    });
  }
});

// ============================================================================
// Suite 5: ACC-03c — Research Workspace (/stock/NVDA) Chart Ratio & Top Chrome
// ============================================================================

test.describe("ACC-03c · Research Workspace (/stock/NVDA) Geometry & Focus Mode (F)", () => {
  for (const vp of DESKTOP_VIEWPORTS) {
    test(`${vp.id} · center chart >=55% (>=85% Focus Mode F) & top chrome <=112px`, async ({ page }) => {
      const health = attachHealthWatch(page);
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await primeWorkbenchPrefs(page, { theme: "light", sidebarCollapsed: false });

      await gotoRouteAndSettle(page, "/stock/NVDA");

      const normal = await readResearchGeometry(page);
      expect(normal.centerWidth, `/stock/NVDA #researchCenter not rendered at ${vp.id}`).not.toBeNull();
      expect(normal.centerRatioOfViewport, `/stock/NVDA center chart ratio missing at ${vp.id}`).not.toBeNull();

      // Top chrome budget <= 112px
      expect(
        normal.chartViewportTop ?? 999,
        `${vp.id} /stock/NVDA top chrome height (.chart-viewport top=${normal.chartViewportTop}px; ` +
          `topbar=${normal.topbarHeight}px + tabStrip=${normal.tabStripHeight}px + chartHeader=${normal.chartHeaderHeight}px = ${normal.topChromeSum}px) ` +
          `exceeds ${RESEARCH_TOP_CHROME_MAX_PX}px budget`,
      ).toBeLessThanOrEqual(RESEARCH_TOP_CHROME_MAX_PX);

      // Default center chart width ratio >= 0.55 of viewport width
      expect(
        normal.centerRatioOfViewport ?? 0,
        `${vp.id} /stock/NVDA default center chart width=${normal.centerWidth}px / viewport=${normal.viewportWidth}px ` +
          `(ratio=${normal.centerRatioOfViewport}, layoutRatio=${normal.centerRatioOfLayout}) < ${RESEARCH_CENTER_MIN_RATIO}`,
      ).toBeGreaterThanOrEqual(RESEARCH_CENTER_MIN_RATIO);

      // Activate Focus Mode via keyboard shortcut `F`
      await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) {
          document.activeElement.blur();
        }
      });
      await page.keyboard.press("f");
      await page.waitForTimeout(250);

      const focused = await readResearchGeometry(page);
      expect(
        focused.isFullscreen,
        `${vp.id} /stock/NVDA pressing 'F' did not toggle Focus Mode (.is-fullscreen)`,
      ).toBe(true);
      expect(
        focused.centerRatioOfViewport ?? 0,
        `${vp.id} /stock/NVDA Focus Mode center chart width=${focused.centerWidth}px / viewport=${focused.viewportWidth}px ` +
          `(ratio=${focused.centerRatioOfViewport}) < ${RESEARCH_FOCUS_MIN_RATIO}`,
      ).toBeGreaterThanOrEqual(RESEARCH_FOCUS_MIN_RATIO);

      // Exit Focus Mode cleanly with Escape
      await page.keyboard.press("Escape");
      await page.waitForTimeout(200);
      const afterEsc = await readResearchGeometry(page);
      expect(afterEsc.isFullscreen, `${vp.id} /stock/NVDA pressing Escape did not exit Focus Mode`).toBe(
        false,
      );

      expect(health.pageErrors).toEqual([]);
      expect(health.consoleErrors).toEqual([]);
      expect(health.http5xx).toEqual([]);
    });
  }
});

// ============================================================================
// Suite 6: ACC-05 — @axe-core/playwright Accessibility Audit
//          All 7 Canonical Routes × Light & Dark -> 0 critical / 0 serious
// ============================================================================

test.describe("ACC-05 · @axe-core/playwright Accessibility Audit (7 Routes × Light & Dark)", () => {
  for (const theme of THEMES) {
    for (const item of CANONICAL_ROUTES) {
      test(`${item.id} ${item.name} (${item.route}) · ${THEME_LABEL[theme]} · 0 critical/serious axe violations`, async ({
        page,
      }) => {
        await page.setViewportSize({ width: 1536, height: 960 });
        await primeWorkbenchPrefs(page, { theme });

        await gotoRouteAndSettle(page, item.route);

        const appliedTheme = await page.evaluate(() =>
          document.documentElement.getAttribute("data-theme"),
        );
        expect(appliedTheme).toBe(theme);

        const axeResults = await new AxeBuilder({ page }).analyze();
        const blocking = axeResults.violations.filter(
          (v) => v.impact === "critical" || v.impact === "serious",
        );

        const formatted = blocking.map((v) => {
          const nodes = v.nodes.slice(0, 5).map((n) => {
            const target = n.target.join(" ");
            const html = n.html.replace(/\s+/g, " ").slice(0, 140);
            const summary = (n.failureSummary || "").replace(/\s+/g, " ").slice(0, 220);
            return `    - selector: ${target}\n      html: ${html}\n      detail: ${summary}`;
          });
          const more = v.nodes.length > 5 ? `\n    ... (+${v.nodes.length - 5} more nodes)` : "";
          return `[${v.impact?.toUpperCase()}] ${v.id}: ${v.help} (${v.nodes.length} node(s))\n${nodes.join("\n")}${more}`;
        });

        expect(
          blocking,
          `Axe critical/serious violations on ${item.route} (${THEME_LABEL[theme]}):\n${formatted.join("\n\n")}`,
        ).toEqual([]);
      });
    }
  }
});
