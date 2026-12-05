import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const repoRoot = process.env.QP_REPO_ROOT || process.cwd();
const baseUrl = process.env.A11Y_BASE_URL || "http://127.0.0.1:3110";
const outputDir = path.join(
  repoRoot,
  "docs/qp38/证据/QP-027-可访问性修复-20261205",
);
const require = createRequire(path.join(repoRoot, "frontend/package.json"));
const { chromium } = require("playwright");

const inputState = async (page) =>
  page.locator("#glacier-global-search").evaluate((element) => {
    const input = /** @type {HTMLInputElement} */ (element);
    const controls = input.getAttribute("aria-controls");
    const activeDescendant = input.getAttribute("aria-activedescendant");
    return {
      expanded: input.getAttribute("aria-expanded"),
      controls,
      controlsTargetExists: controls ? Boolean(document.getElementById(controls)) : false,
      activeDescendant,
      activeDescendantExists: activeDescendant
        ? Boolean(document.getElementById(activeDescendant))
        : false,
      activeOptionText: activeDescendant
        ? (document.getElementById(activeDescendant)?.textContent || "").trim()
        : null,
      optionCount: document.querySelectorAll(
        '#glacier-global-search-listbox [role="option"]',
      ).length,
      focused: document.activeElement === input,
    };
  });

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const result = { baseUrl, route: "/trend", checks: {} };

await page.goto(`${baseUrl}/trend`, { waitUntil: "domcontentloaded" });
await page.locator("h1").first().waitFor({ state: "visible" });
await page.waitForTimeout(1_000);
const input = page.locator("#glacier-global-search");

await input.focus();
await page.waitForTimeout(350);
result.checks.empty = {
  beforeQuery: await inputState(page),
};

await input.fill("NV");
await page.waitForTimeout(1_500);
const beforeArrow = await inputState(page);
await input.press("ArrowDown");
await page.waitForTimeout(150);
const afterArrowDown = await inputState(page);
await input.press("ArrowUp");
await page.waitForTimeout(150);
const afterArrowUp = await inputState(page);
result.checks.keyboard = {
  beforeArrow,
  afterArrowDown,
  afterArrowUp,
  arrowDownChanged:
    Boolean(beforeArrow.activeDescendant) &&
    beforeArrow.activeDescendant !== afterArrowDown.activeDescendant,
  arrowUpRestored:
    beforeArrow.activeDescendant === afterArrowUp.activeDescendant,
};

await input.press("Enter");
await page.waitForTimeout(1_500);
result.checks.enter = {
  url: await page.evaluate(() => window.location.href),
  pathname: await page.evaluate(() => window.location.pathname),
  search: await page.evaluate(() => window.location.search),
  searchValue: await page
    .locator("#glacier-global-search")
    .inputValue()
    .catch(() => null),
};

await page.goto(`${baseUrl}/trend`, { waitUntil: "domcontentloaded" });
await page.locator("h1").first().waitFor({ state: "visible" });
await page.waitForTimeout(800);
const escapeInput = page.locator("#glacier-global-search");
await escapeInput.focus();
await page.waitForTimeout(300);
await escapeInput.fill("NV");
await page.waitForTimeout(800);
await escapeInput.press("Escape");
await page.waitForTimeout(350);
result.checks.escape = await inputState(page);

await fs.writeFile(
  path.join(outputDir, "keyboard-check.json"),
  `${JSON.stringify(result, null, 2)}\n`,
  "utf8",
);
await browser.close();
console.log(JSON.stringify(result, null, 2));
