import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

/**
 * QuantPilot AI 2.0 Visual Regression Baselines (Playwright `toHaveScreenshot`)
 *
 * - Evaluates all 6+1 canonical 2.0 routes from `docs/design/approved/pages.json`
 *   in both Light and Dark themes at 1536×960 (deviceScaleFactor: 1).
 * - Preserves layout geometry by only hiding volatile numeric/date/canvas content via
 *   `visibility: hidden` (never `display: none`).
 * - Never copies concept art from `docs/design/approved/reference_v2/` into `__screenshots__/`.
 *
 * Run comparison (fails on missing baselines):
 *   npm run test:visual
 * Update baselines (only after design contract passes and human approval):
 *   npm run test:design:update
 */

type ThemeName = "light" | "dark";

interface PageManifestEntry {
  readonly id: string;
  readonly name: string;
  readonly route_entry: string;
}

const THIS_DIR = path.dirname(fileURLToPath(import.meta.url));
const PAGES_JSON_PATH = path.resolve(THIS_DIR, "../../docs/design/approved/pages.json");
const SCREENSHOTS_DIR = path.join(THIS_DIR, "__screenshots__");

const THEMES: readonly ThemeName[] = ["light", "dark"];
const THEME_LABEL: Readonly<Record<ThemeName, string>> = { light: "浅色", dark: "深色" };
const VIEWPORT = { width: 1536, height: 960 };

function loadCanonicalPages(): PageManifestEntry[] {
  const raw = fs.readFileSync(PAGES_JSON_PATH, "utf8");
  const parsed = JSON.parse(raw) as { pages?: PageManifestEntry[] };
  if (!parsed.pages || !Array.isArray(parsed.pages) || parsed.pages.length === 0) {
    throw new Error(`Unable to read pages array from ${PAGES_JSON_PATH}`);
  }
  return parsed.pages;
}

const PAGES = loadCanonicalPages();

function baselineKey(entry: PageManifestEntry): string {
  const route = entry.route_entry.split("?")[0].replace(/\/+$/, "");
  const slug =
    route === "" || route === "/"
      ? "home"
      : route
          .replace(/^\//, "")
          .replace(/\/+/g, "-")
          .replace(/[^a-zA-Z0-9-]/g, "-")
          .toLowerCase();
  return `${entry.id}-${slug}`;
}

function snapshotName(entry: PageManifestEntry, theme: ThemeName): string {
  return `${baselineKey(entry)}-${theme}.png`;
}

function platformSnapshotName(entry: PageManifestEntry, theme: ThemeName): string {
  return snapshotName(entry, theme).replace(/\.png$/, `-${process.platform}.png`);
}

function readPngSize(filePath: string): { width: number; height: number } {
  const buffer = fs.readFileSync(filePath);
  if (buffer.toString("ascii", 1, 4) !== "PNG") {
    throw new Error(`${filePath} is not a valid PNG file`);
  }
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
}

async function primeVisualPrefs(page: Page, theme: ThemeName): Promise<void> {
  const payload = {
    theme,
    marketColors: "us",
    density: "standard",
    offlineMode: false,
    sidebarCollapsed: false,
    activeSymbol: "NVDA",
    customPresets: [],
    openTabs: [{ symbol: "NVDA", pinned: false }],
    closedTabsStack: [],
  };
  await page.addInitScript((serialized: string) => {
    try {
      window.localStorage.setItem("qp_workbench_prefs_v2", serialized);
    } catch {
      // Ignore storage errors
    }
  }, JSON.stringify(payload));
}

async function freezeDeterministicClock(page: Page, isoNow = "2026-12-13T04:45:00.000Z"): Promise<void> {
  const fixed = Date.parse(isoNow);
  await page.addInitScript((fixedNow: number) => {
    const NativeDate = Date;
    class FixedDate extends NativeDate {
      constructor(...args: unknown[]) {
        if (args.length === 0) super(fixedNow);
        else if (args.length === 1) super(args[0] as number | string | Date);
        else
          super(
            args[0] as number,
            args[1] as number,
            args[2] as number | undefined,
            args[3] as number | undefined,
            args[4] as number | undefined,
            args[5] as number | undefined,
            args[6] as number | undefined,
          );
      }
      static now(): number {
        return fixedNow;
      }
    }
    Object.setPrototypeOf(FixedDate, NativeDate);
    window.Date = FixedDate as DateConstructor;
  }, fixed);
}

const VOLATILE_TEXT_SOURCES: readonly string[] = [
  "^[¥$€]?\\s?[-+−]?[\\d,]*\\.?\\d+([eE][-+]?\\d+)?\\s?(%|‰|bp|BP|倍|万|亿|万亿|USD|CNY|HKD|美元|人民币|元|股|手|天|日|分钟|小时|秒|年|月|周)?$",
  "^[-+−]?[\\d,]*\\.?\\d+$",
  "^[\\d,]*\\.?\\d+\\s*\\/\\s*[\\d,]*\\.?\\d+$",
  "^\\d{4}[-/.]\\d{1,2}([-/.]\\d{1,2})?$",
  "^\\d{4}[-/.]\\d{1,2}[-/.]\\d{1,2}[ T]\\d{1,2}:\\d{2}(:\\d{2})?(\\s*UTC)?$",
  "^\\d{1,2}:\\d{2}(:\\d{2})?$",
  "^(刚刚|今天|昨天|前天|\\d+\\s?(秒|分钟|小时|天|周|个月|月|年)前)(更新|前|·)?$",
];

async function suppressVolatileContent(page: Page): Promise<{ hiddenNodes: number; hiddenCharts: number }> {
  await page.addStyleTag({
    content: `
      *, *::before, *::after {
        animation: none !important;
        transition: none !important;
        caret-color: transparent !important;
      }
      html { scroll-behavior: auto !important; }
      canvas, .lwc-mount, .sparkline, .wl-spark, time, [aria-live="polite"] {
        visibility: hidden !important;
      }
    `,
  });

  return page.evaluate((sources: readonly string[]) => {
    const regexps = sources.map((s) => new RegExp(s));
    let hiddenNodes = 0;
    let hiddenCharts = 0;

    for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      if (el.children.length > 0) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) continue;
      const style = getComputedStyle(el);
      if (style.visibility === "hidden" || style.display === "none") continue;
      const text = (el.textContent || "").replace(/[\s\u3000]+/g, " ").trim();
      if (!text || text.length > 36) continue;
      if (regexps.some((re) => re.test(text))) {
        el.style.setProperty("visibility", "hidden", "important");
        hiddenNodes += 1;
      }
    }

    for (const svg of Array.from(document.querySelectorAll<SVGSVGElement>("svg"))) {
      const rect = svg.getBoundingClientRect();
      if (rect.width >= 60 || rect.height >= 48) {
        svg.style.setProperty("visibility", "hidden", "important");
        hiddenCharts += 1;
      }
    }

    return { hiddenNodes, hiddenCharts };
  }, VOLATILE_TEXT_SOURCES);
}

async function waitForVisualStable(page: Page): Promise<void> {
  await page.waitForSelector("#appFrame", { state: "visible", timeout: 15_000 });
  await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined);
  await page
    .waitForFunction(() => document.fonts?.status === "loaded", null, { timeout: 5_000 })
    .catch(() => undefined);
  await page.waitForTimeout(350);
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
  );
}

test.describe("QuantPilot AI 2.0 视觉回归基线（6+1 规范路由 × 深浅主题）", () => {
  test.beforeAll(() => {
    console.log(
      "[视觉回归] 基线只能来自已批准的真实实现截图；docs/design/approved/reference*/ 的设计概念图永不作为像素基线。",
    );
  });

  for (const theme of THEMES) {
    for (const entry of PAGES) {
      test(`${entry.id} ${entry.name} (${entry.route_entry}) · ${THEME_LABEL[theme]}主题`, async ({
        page,
      }, testInfo) => {
        await page.setViewportSize(VIEWPORT);
        await primeVisualPrefs(page, theme);
        await freezeDeterministicClock(page);

        const response = await page.goto(entry.route_entry, {
          waitUntil: "domcontentloaded",
          timeout: 45_000,
        });
        expect(response?.status() ?? 0).toBeLessThan(400);

        await waitForVisualStable(page);
        const appliedTheme = await page.evaluate(() =>
          document.documentElement.getAttribute("data-theme"),
        );
        expect(appliedTheme).toBe(theme);

        const suppression = await suppressVolatileContent(page);
        testInfo.annotations.push({
          type: "动态内容屏蔽",
          description: `隐藏易变数值节点 ${suppression.hiddenNodes} 处、图表 ${suppression.hiddenCharts} 处（仅 visibility:hidden，保留布局占位）`,
        });

        await expect(page).toHaveScreenshot(snapshotName(entry, theme), {
          fullPage: false,
          animations: "disabled",
          caret: "hide",
          scale: "css",
          maxDiffPixelRatio: 0.02,
        });
      });
    }
  }
});

test.describe("QuantPilot AI 2.0 基线文件检查", () => {
  test("6+1 规范页面的深浅两套基线齐全且为 1536×960", async ({}, testInfo) => {
    const updateMode = testInfo.config.updateSnapshots;
    test.skip(
      updateMode !== "none",
      `当前处于更新基线模式（updateSnapshots=${updateMode}），跳过存证自检。`,
    );

    expect(
      fs.existsSync(SCREENSHOTS_DIR),
      `基线目录不存在：${SCREENSHOTS_DIR}。请先执行 npm run test:design:update 生成基线。`,
    ).toBe(true);

    const problems: string[] = [];
    for (const entry of PAGES) {
      for (const theme of THEMES) {
        const name = platformSnapshotName(entry, theme);
        const filePath = path.join(SCREENSHOTS_DIR, name);
        if (!fs.existsSync(filePath)) {
          problems.push(`缺少基线 ${name}`);
          continue;
        }
        const size = readPngSize(filePath);
        if (size.width !== VIEWPORT.width || size.height !== VIEWPORT.height) {
          problems.push(`${name} 尺寸 ${size.width}×${size.height}，应为 ${VIEWPORT.width}×${VIEWPORT.height}`);
        }
      }
    }

    expect(
      problems,
      `本平台（${process.platform}）的 2.0 视觉基线检查未通过：\n${problems.join("\n")}`,
    ).toEqual([]);
  });
});
