import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const repoRoot = process.env.QP_REPO_ROOT || process.cwd();
const baseUrl = process.env.A11Y_BASE_URL || "http://127.0.0.1:3108";
const runLabel = process.env.A11Y_RUN_LABEL || "local";
const outputDir =
  process.env.A11Y_OUTPUT_DIR ||
  path.join(repoRoot, "docs/qp38/证据/QP-027-可访问性修复-20261205");
const require = createRequire(path.join(repoRoot, "frontend/package.json"));
const { chromium } = require("playwright");
const AxeBuilder = require("@axe-core/playwright").default;

const routes = [
  { name: "home", label: "首页", path: "/" },
  { name: "screener", label: "选股雷达", path: "/screener" },
  { name: "trend", label: "K线趋势", path: "/trend" },
  { name: "predictions", label: "投研分析", path: "/predictions?view=report" },
  { name: "strategy", label: "策略中心", path: "/strategy" },
  { name: "signals", label: "信号中心", path: "/signals" },
  { name: "trading", label: "模拟交易", path: "/trading" },
  { name: "settings", label: "系统设置", path: "/settings" },
];

const CONTRAST_PROBES = {
  home: [
    "美股 SPDR 行业 ETF 等权矩阵",
    "美股 SPDR 行业 ETF 等权重",
    "更新 12-",
  ],
  search: [
    "最近查看",
    "常用跨市场快捷项",
    "不是后端搜索结果",
    "英伟达",
    "苹果",
    "微软",
    "超威半导体",
  ],
  signals: [
    "每周复盘归因周报",
    "弱势市况明确提示",
    "点击左侧列表中的任意一条信号",
  ],
};

function compactViolations(results) {
  return results.violations.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    help: violation.help,
    nodes: violation.nodes.map((node) => ({
      target: node.target,
      html: node.html,
      summary: node.failureSummary,
    })),
  }));
}

function blocking(results) {
  return results.violations.filter(
    (violation) => violation.impact === "critical" || violation.impact === "serious",
  );
}

async function analyze(page) {
  return new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
}

async function searchState(page) {
  const input = page.locator("#glacier-global-search");
  if ((await input.count()) === 0) return null;
  return input.evaluate((element) => {
    const inputEl = /** @type {HTMLInputElement} */ (element);
    const controls = inputEl.getAttribute("aria-controls");
    const activeDescendant = inputEl.getAttribute("aria-activedescendant");
    return {
      expanded: inputEl.getAttribute("aria-expanded"),
      controls,
      controlsTargetExists: controls ? Boolean(document.getElementById(controls)) : false,
      activeDescendant,
      activeDescendantExists: activeDescendant
        ? Boolean(document.getElementById(activeDescendant))
        : false,
      listboxCount: document.querySelectorAll('[role="listbox"]').length,
      optionCount: document.querySelectorAll('[role="option"]').length,
    };
  });
}

async function contrastProbes(page, routeName, searchOpen = false) {
  const needles = [
    ...(CONTRAST_PROBES[routeName] || []),
    ...(searchOpen ? CONTRAST_PROBES.search : []),
  ];
  if (needles.length === 0) return [];
  return page.evaluate((phrases) => {
    const parse = (value) => {
      const match = value.match(/rgba?\(([^)]+)\)/);
      if (!match) return null;
      const parts = match[1]
        .split(/[,/\s]+/)
        .map((part) => part.trim())
        .filter(Boolean)
        .map(Number);
      if (parts.length < 3 || parts.some((part) => !Number.isFinite(part))) return null;
      return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
    };
    const blend = (top, bottom) => {
      const alpha = top[3] + bottom[3] * (1 - top[3]);
      if (alpha <= 0) return [255, 255, 255, 0];
      return [
        (top[0] * top[3] + bottom[0] * bottom[3] * (1 - top[3])) / alpha,
        (top[1] * top[3] + bottom[1] * bottom[3] * (1 - top[3])) / alpha,
        (top[2] * top[3] + bottom[2] * bottom[3] * (1 - top[3])) / alpha,
        alpha,
      ];
    };
    const backgroundFor = (element) => {
      const chain = [];
      for (let node = element; node; node = node.parentElement) chain.unshift(node);
      let color = [255, 255, 255, 1];
      for (const node of chain) {
        const style = getComputedStyle(node);
        const parsed = parse(style.backgroundColor);
        if (parsed && parsed[3] > 0) color = blend(parsed, color);
      }
      return color;
    };
    const luminance = ([r, g, b]) => {
      const linear = [r, g, b].map((channel) => {
        const value = channel / 255;
        return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
    };
    const ratio = (foreground, background) => {
      const a = luminance(foreground);
      const b = luminance(background);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    };
    const results = [];
    const elements = Array.from(
      document.querySelectorAll("span,div,p,button,strong,small,label"),
    );
    for (const phrase of phrases) {
      const match = elements.find(
        (element) =>
          (element.textContent || "").includes(phrase) &&
          !Array.from(element.children).some((child) =>
            (child.textContent || "").includes(phrase),
          ),
      );
      if (!match) {
        results.push({ phrase, found: false });
        continue;
      }
      const style = getComputedStyle(match);
      const foreground = parse(style.color) || [0, 0, 0, 1];
      const background = backgroundFor(match);
      const effectiveForeground = blend(foreground, background);
      results.push({
        phrase,
        found: true,
        text: (match.textContent || "").trim().slice(0, 120),
        color: style.color,
        backgroundColor: background.map((value) => Math.round(value * 100) / 100),
        fontSize: style.fontSize,
        fontWeight: style.fontWeight,
        ratio: Math.round(ratio(effectiveForeground, background) * 100) / 100,
      });
    }
    return results;
  }, needles);
}

await fs.mkdir(outputDir, { recursive: true });
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  colorScheme: "light",
  locale: "zh-CN",
});
const report = {
  capturedAt: new Date().toISOString(),
  runLabel,
  baseUrl,
  viewport: { width: 1440, height: 900 },
  colorScheme: "light",
  axeTags: ["wcag2a", "wcag2aa"],
  routes: [],
};

for (const route of routes) {
  const page = await context.newPage();
  const pageErrors = [];
  const consoleErrors = [];
  page.on("pageerror", (error) => pageErrors.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  const result = {
    ...route,
    url: `${baseUrl}${route.path}`,
    status: null,
    title: null,
    h1: null,
    overflowPx: null,
    pageErrors,
    consoleErrors,
    initial: null,
    searchEmpty: null,
    searchQuery: null,
    signalsBrief: null,
    settingsData: null,
    searchState: {},
    contrast: {},
  };

  try {
    const response = await page.goto(result.url, {
      waitUntil: "domcontentloaded",
      timeout: 30_000,
    });
    result.status = response?.status() ?? null;
    await page.locator("h1").first().waitFor({ state: "visible", timeout: 20_000 });
    await page.waitForTimeout(1_500);
    if (route.name === "home") {
      await page
        .getByText(/美股 SPDR 行业 ETF (?:等权矩阵|等权重)/)
        .first()
        .waitFor({ state: "visible", timeout: 5_000 })
        .catch(() => {});
      await page.waitForTimeout(250);
    }
    result.title = await page.title();
    result.h1 = (await page.locator("h1").first().innerText()).trim();
    result.overflowPx = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );

    const initial = await analyze(page);
    result.initial = {
      violations: compactViolations(initial),
      blockingIds: blocking(initial).map((violation) => violation.id),
    };
    result.contrast.initial = await contrastProbes(page, route.name);
    await page.screenshot({
      path: path.join(outputDir, `${runLabel}-${route.name}-full.png`),
      fullPage: true,
    });

    if (route.name === "settings") {
      await page.locator("#settings-cat-data").click();
      await page.locator('input[type="file"]').waitFor({ state: "visible", timeout: 10_000 });
      await page.waitForTimeout(400);
      const settingsData = await analyze(page);
      result.settingsData = {
        violations: compactViolations(settingsData),
        blockingIds: blocking(settingsData).map((violation) => violation.id),
      };
      result.fileInput = await page.locator('input[type="file"]').evaluate((element) => {
        const input = /** @type {HTMLInputElement} */ (element);
        const labelledBy = input.getAttribute("aria-labelledby");
        return {
          ariaLabel: input.getAttribute("aria-label"),
          labelledBy,
          labelledByText: labelledBy
            ? (document.getElementById(labelledBy)?.textContent || "").trim()
            : null,
          labels: Array.from(input.labels || []).map((label) => (label.textContent || "").trim()),
          describedBy: input.getAttribute("aria-describedby"),
          describedByText: input.getAttribute("aria-describedby")
            ? (
                document.getElementById(input.getAttribute("aria-describedby"))?.textContent || ""
              ).trim()
            : null,
        };
      });
      await page.screenshot({
        path: path.join(outputDir, `${runLabel}-settings-data-full.png`),
        fullPage: true,
      });
    }

    if (route.name === "signals") {
      await page.getByRole("tab", { name: /实战早晚报/ }).click();
      await page.waitForTimeout(500);
      const signalsBrief = await analyze(page);
      result.signalsBrief = {
        violations: compactViolations(signalsBrief),
        blockingIds: blocking(signalsBrief).map((violation) => violation.id),
        contrast: await contrastProbes(page, "signals"),
      };
      await page.screenshot({
        path: path.join(outputDir, `${runLabel}-signals-brief.png`),
        fullPage: false,
      });
    }

    const searchInput = page.locator("#glacier-global-search");
    if ((await searchInput.count()) > 0) {
      await searchInput.focus();
      await page.waitForTimeout(350);
      result.searchState.empty = await searchState(page);
      result.contrast.searchEmpty = await contrastProbes(page, route.name, true);
      const searchEmpty = await analyze(page);
      result.searchEmpty = {
        violations: compactViolations(searchEmpty),
        blockingIds: blocking(searchEmpty).map((violation) => violation.id),
      };
      await page.screenshot({
        path: path.join(outputDir, `${runLabel}-${route.name}-search-open.png`),
        fullPage: false,
      });

      await searchInput.fill("NVDA");
      await page.waitForTimeout(1_200);
      result.searchState.query = await searchState(page);
      result.contrast.searchQuery = await contrastProbes(page, route.name, true);
      const searchQuery = await analyze(page);
      result.searchQuery = {
        violations: compactViolations(searchQuery),
        blockingIds: blocking(searchQuery).map((violation) => violation.id),
      };
      await page.screenshot({
        path: path.join(outputDir, `${runLabel}-${route.name}-search-query.png`),
        fullPage: false,
      });
    }
  } catch (error) {
    result.scanError = String(error?.stack || error);
  } finally {
    report.routes.push(result);
    await page.close();
  }
}

report.summary = {
  routes: report.routes.length,
  routesWithBlockingInitial: report.routes.filter(
    (route) => route.initial?.blockingIds?.length,
  ).map((route) => route.name),
  routesWithBlockingSearchEmpty: report.routes.filter(
    (route) => route.searchEmpty?.blockingIds?.length,
  ).map((route) => route.name),
  routesWithBlockingSearchQuery: report.routes.filter(
    (route) => route.searchQuery?.blockingIds?.length,
  ).map((route) => route.name),
  routesWithBlockingSettingsData: report.routes.filter(
    (route) => route.settingsData?.blockingIds?.length,
  ).map((route) => route.name),
  routesWithBlockingSignalsBrief: report.routes.filter(
    (route) => route.signalsBrief?.blockingIds?.length,
  ).map((route) => route.name),
  pageErrors: report.routes.reduce((sum, route) => sum + route.pageErrors.length, 0),
  overflowRoutes: report.routes
    .filter((route) => (route.overflowPx ?? 0) > 0)
    .map((route) => route.name),
};

const reportPath = path.join(outputDir, `${runLabel}-axe-report.json`);
await fs.writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`, "utf8");
await browser.close();
console.log(
  JSON.stringify(
    {
      reportPath,
      summary: report.summary,
      scans: report.routes.map((route) => ({
        name: route.name,
        initial: route.initial?.blockingIds,
        searchEmpty: route.searchEmpty?.blockingIds,
        searchQuery: route.searchQuery?.blockingIds,
        searchState: route.searchState,
        scanError: route.scanError,
      })),
    },
    null,
    2,
  ),
);
