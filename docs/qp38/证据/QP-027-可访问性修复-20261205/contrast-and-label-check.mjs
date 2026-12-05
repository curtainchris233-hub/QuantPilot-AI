import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const repoRoot = process.env.QP_REPO_ROOT || process.cwd();
const baseUrl = process.env.A11Y_BASE_URL || "http://127.0.0.1:3110";
const outputDir =
  process.env.A11Y_OUTPUT_DIR ||
  path.join(repoRoot, "docs/qp38/证据/QP-027-可访问性修复-20261205");
const require = createRequire(path.join(repoRoot, "frontend/package.json"));
const { chromium } = require("playwright");

function measured(element) {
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
  const backgroundFor = (node) => {
    const chain = [];
    for (let current = node; current; current = current.parentElement) chain.unshift(current);
    let color = [255, 255, 255, 1];
    for (const current of chain) {
      const parsed = parse(getComputedStyle(current).backgroundColor);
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
  const contrast = (foreground, background) => {
    const a = luminance(foreground);
    const b = luminance(background);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  };

  const style = getComputedStyle(element);
  const foreground = parse(style.color) || [0, 0, 0, 1];
  const background = backgroundFor(element);
  const effectiveForeground = blend(foreground, background);
  const ratio = Math.round(contrast(effectiveForeground, background) * 100) / 100;
  return {
    text: (element.textContent || "").trim().slice(0, 160),
    className: typeof element.className === "string" ? element.className : "",
    color: style.color,
    backgroundColor: background.map((value) => Math.round(value * 100) / 100),
    fontSize: style.fontSize,
    fontWeight: style.fontWeight,
    ratio,
    passesAA: ratio >= 4.5,
  };
}

async function sampleLeaf(page, phrase, rootSelector = "body") {
  const handle = await page.evaluateHandle(
    ({ needle, rootSelector: selector }) => {
      const root = document.querySelector(selector);
      if (!root) return null;
      const elements = Array.from(root.querySelectorAll("span,div,p,button,strong,small,label"));
      return (
        elements.find(
        (element) =>
          (element.textContent || "").includes(needle) &&
          !Array.from(element.children).some((child) =>
            (child.textContent || "").includes(needle),
          ),
        ) || null
      );
    },
    { needle: phrase, rootSelector },
  );
  const element = handle.asElement();
  if (!element) {
    await handle.dispose();
    return { phrase, found: false };
  }
  const data = await element.evaluate(measured);
  await element.dispose();
  return { phrase, found: true, ...data };
}

async function sampleRole(page, role, name) {
  const locator = page.getByRole(role, { name }).first();
  const label = name instanceof RegExp ? name.source : String(name);
  if ((await locator.count()) === 0) return { name: label, found: false };
  const target = locator.locator("span").first();
  const element = (await target.count()) > 0 ? target : locator;
  return {
    name: label,
    found: true,
    ...(await element.evaluate(measured)),
  };
}

async function sampleActiveTab(page, name) {
  const locator = page.getByRole("tab", { name }).first();
  const label = name instanceof RegExp ? name.source : String(name);
  if ((await locator.count()) === 0) return { name: label, found: false };
  return locator.evaluate((tab) => {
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
    const luminance = ([r, g, b]) => {
      const linear = [r, g, b].map((channel) => {
        const value = channel / 255;
        return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
    };
    const contrast = (a, b) => {
      const x = luminance(a);
      const y = luminance(b);
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    };
    const span = tab.querySelector("span") || tab;
    const foreground = parse(getComputedStyle(span).color) || [0, 0, 0, 1];
    const tablist = tab.closest('[role="tablist"]');
    const indicator = tablist
      ? Array.from(tablist.children).find(
          (child) => child !== tab && child.getAttribute("aria-hidden") === "true",
        ) || null
      : null;
    const indicatorStyle = indicator ? getComputedStyle(indicator) : null;
    const candidateColors = [];
    if (indicatorStyle) {
      const ownColor = parse(indicatorStyle.backgroundColor);
      if (ownColor && ownColor[3] > 0) candidateColors.push(ownColor);
      for (const match of indicatorStyle.backgroundImage.matchAll(/rgba?\(([^)]+)\)/g)) {
        const color = parse(match[0]);
        if (color) candidateColors.push(color);
      }
    }
    if (candidateColors.length === 0) candidateColors.push([234, 243, 252, 1]);
    const ratios = candidateColors.map((background) => contrast(foreground, background));
    const ratio = Math.round(Math.min(...ratios) * 100) / 100;
    return {
      name: tab.textContent?.trim() || "",
      found: true,
      text: (span.textContent || "").trim(),
      color: getComputedStyle(span).color,
      indicatorBackground: indicatorStyle
        ? {
            backgroundColor: indicatorStyle.backgroundColor,
            backgroundImage: indicatorStyle.backgroundImage,
          }
        : null,
      ratio,
      passesAA: ratio >= 4.5,
    };
  });
}

await fs.mkdir(outputDir, { recursive: true });
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  colorScheme: "light",
  locale: "zh-CN",
});
await context.addInitScript(() => {
  window.localStorage.setItem("qp.recentSymbols", JSON.stringify(["NVDA", "AAPL"]));
});

const result = {
  capturedAt: new Date().toISOString(),
  baseUrl,
  viewport: { width: 1440, height: 900 },
  colorScheme: "light",
  standard: "WCAG 2 AA normal text: >= 4.5:1",
  routes: {},
};

{
  const page = await context.newPage();
  await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  await page.locator("h1").first().waitFor({ state: "visible" });
  await page
    .getByText(/美股 SPDR 行业 ETF (?:等权矩阵|等权重)/)
    .first()
    .waitFor({ state: "visible", timeout: 8_000 })
    .catch(() => undefined);
  await page.waitForTimeout(600);
  result.routes.home = {
    sectorMatrixNote: await sampleLeaf(page, "美股 SPDR 行业 ETF 等权矩阵"),
    dataUpdatedAt: await sampleLeaf(page, "数据更新 12-"),
  };
  await page.close();
}

for (const route of ["trend", "predictions?view=report"]) {
  const page = await context.newPage();
  await page.goto(`${baseUrl}/${route}`, { waitUntil: "domcontentloaded" });
  await page.locator("h1").first().waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  const input = page.locator("#glacier-global-search");
  await input.focus();
  await page.waitForTimeout(450);
  const samples = [];
  for (const phrase of [
    "最近查看",
    "常用跨市场快捷项",
    "不是后端搜索结果",
    "英伟达",
    "苹果",
    "微软",
    "超威半导体",
  ]) {
    samples.push(
      await sampleLeaf(page, phrase, "#glacier-global-search-listbox-panel"),
    );
  }
  result.routes[route] = { searchSamples: samples };
  await page.close();
}

{
  const page = await context.newPage();
  await page.goto(`${baseUrl}/signals`, { waitUntil: "domcontentloaded" });
  await page.locator("h1").first().waitFor({ state: "visible" });
  await page.waitForTimeout(1_000);
  const emptyDetail = await sampleLeaf(page, "点击左侧列表中的任意一条信号");
  await page.getByRole("tab", { name: /实战早晚报/ }).first().click();
  await page.waitForTimeout(700);
  result.routes.signals = {
    dailyTab: await sampleActiveTab(page, /每日 08:00 实战早晚报/),
    weeklyTab: await sampleRole(page, "tab", /每周复盘归因周报/),
    statusNote: await sampleLeaf(page, "弱势市况明确提示"),
    emptyDetail,
  };
  await page.close();
}

{
  const page = await context.newPage();
  await page.goto(`${baseUrl}/settings`, { waitUntil: "domcontentloaded" });
  await page.locator("h1").first().waitFor({ state: "visible" });
  await page.locator("#settings-cat-data").click();
  const fileInput = page.locator('input[type="file"]');
  await fileInput.waitFor({ state: "visible" });
  await page.waitForTimeout(300);
  result.routes.settings = {
    fileInput: await fileInput.evaluate((element) => {
      const input = /** @type {HTMLInputElement} */ (element);
      const labelledBy = input.getAttribute("aria-labelledby");
      const describedBy = input.getAttribute("aria-describedby");
      return {
        ariaLabel: input.getAttribute("aria-label"),
        labelledBy,
        labelledByText: labelledBy
          ? (document.getElementById(labelledBy)?.textContent || "").trim()
          : null,
        labels: Array.from(input.labels || []).map((label) => (label.textContent || "").trim()),
        describedBy,
        describedByText: describedBy
          ? (document.getElementById(describedBy)?.textContent || "").trim()
          : null,
      };
    }),
  };
  await page.close();
}

const allSamples = [
  ...Object.values(result.routes.home),
  ...result.routes["trend"].searchSamples,
  ...result.routes["predictions?view=report"].searchSamples,
  result.routes.signals.dailyTab,
  result.routes.signals.weeklyTab,
  result.routes.signals.statusNote,
  result.routes.signals.emptyDetail,
].filter((sample) => sample?.found);
result.summary = {
  textSamples: allSamples.length,
  failing: allSamples.filter((sample) => !sample.passesAA).map((sample) => ({
    text: sample.text || sample.name,
    ratio: sample.ratio,
  })),
  minimumRatio: allSamples.length
    ? Math.min(...allSamples.map((sample) => sample.ratio))
    : null,
  fileInputAccessible:
    result.routes.settings.fileInput.labels.length > 0 ||
    Boolean(result.routes.settings.fileInput.ariaLabel) ||
    Boolean(result.routes.settings.fileInput.labelledByText),
};

const reportPath = path.join(outputDir, "after-contrast-and-label-check.json");
await fs.writeFile(reportPath, `${JSON.stringify(result, null, 2)}\n`, "utf8");
await browser.close();
console.log(JSON.stringify({ reportPath, summary: result.summary }, null, 2));
