import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import {
  freezeDeterministicClock,
  installDeterministicApi,
  isLiveApiMode,
  loadPagesContract,
  primeDeterministicPrefs,
  type PageContract,
  type ThemeName,
} from "./support/design-contract";
import { suppressDynamicContent, waitForVisualStable } from "./support/visual-noise";

/**
 * 视觉回归基线（Playwright toHaveScreenshot）
 *
 * 基线 = 已批准的真实实现截图（本地真实运行页面渲染出来的像素），数据用确定性夹具回放，
 * 只隐藏随时间变化的数值/时间/走势图并保留占位尺寸。
 *
 * 铁律：docs/design/approved/reference/ 下的设计概念图永远不作为像素基线，
 *      也不允许把概念图复制成 __screenshots__ 里的基线来「让测试通过」。
 *
 * 生成/更新基线（必须在实现稳定后、并有批准理由）：
 *   npm run test:design:update
 * 常规校验（CI 同款，缺失基线会失败而不是偷偷写文件）：
 *   npm run test:visual
 */

const PAGES = loadPagesContract();
const THEMES: ThemeName[] = ["light", "dark"];
const THEME_LABEL: Record<ThemeName, string> = { light: "浅色", dark: "深色" };
const VIEWPORT = { width: 1536, height: 864 };

/** 页面 id + 路由的可读标识，例如 00-home / 07-stock-nvda。 */
function baselineKey(pageContract: PageContract): string {
  const route = pageContract.route_entry.split("?")[0].replace(/\/+$/, "");
  const slug =
    route === "" || route === "/"
      ? "home"
      : route
          .replace(/^\//, "")
          .replace(/\/+/g, "-")
          .replace(/[^a-zA-Z0-9-]/g, "-")
          .toLowerCase();
  return `${pageContract.id}-${slug}`;
}

/** 基线文件名（含主题；平台后缀由 playwright.config.ts 的 snapshotPathTemplate 追加）。 */
function snapshotName(pageContract: PageContract, theme: ThemeName): string {
  return `${baselineKey(pageContract)}-${theme}.png`;
}

/** Playwright 会按 snapshotPathTemplate 加平台后缀（darwin/linux/win32）。 */
function platformSnapshotName(pageContract: PageContract, theme: ThemeName): string {
  return snapshotName(pageContract, theme).replace(/\.png$/, `-${process.platform}.png`);
}

/** 读 PNG 头里的宽高，用来确认基线真的是本视口的真实截图，而不是概念图。 */
function readPngSize(filePath: string): { width: number; height: number } {
  const buffer = fs.readFileSync(filePath);
  const isPng = buffer.toString("ascii", 1, 4) === "PNG";
  if (!isPng) throw new Error(`${filePath} 不是 PNG 文件`);
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
}

test.describe("视觉回归基线（真实实现 × 确定性数据）", () => {
  test.beforeAll(() => {
    // 这句必须出现在每次运行里，避免有人把设计概念图当成像素基线。
    console.log(
      "[视觉回归] 基线只能来自已批准的真实实现截图；docs/design/approved/reference/ 的设计概念图永不作为像素基线。",
    );
    if (isLiveApiMode()) {
      throw new Error("视觉回归需要固定测试数据。请取消 DESIGN_CONTRACT_LIVE_API 后重试。");
    }
  });

  for (const theme of THEMES) {
    for (const pageContract of PAGES) {
      test(`${pageContract.id} ${pageContract.name} · ${THEME_LABEL[theme]}主题`, async ({ page }, testInfo) => {
        await page.setViewportSize(VIEWPORT);
        await primeDeterministicPrefs(page, { theme });
        await freezeDeterministicClock(page);
        await installDeterministicApi(page);
        await page.goto(pageContract.route_entry, { waitUntil: "domcontentloaded", timeout: 45_000 });
        if (pageContract.route_entry === "/strategy") {
          // 策略页会先显示空态，再回放确定性回测结果。必须等真实回测面板完成挂载，
          // 否则不同平台的字体和调度时序会让截图落在加载前后两个不同状态。
          await page.locator('[data-visual-ready="strategy-backtest"]').waitFor({
            state: "attached",
            timeout: 15_000,
          });
        }
        await waitForVisualStable(page);

        const suppression = await suppressDynamicContent(page);
        testInfo.annotations.push({
          type: "动态内容屏蔽",
          description: `隐藏易变文本 ${suppression.hiddenVolatileTextNodes} 处、混排片段 ${suppression.maskedInlineTokens} 处、图表 ${suppression.hiddenCharts} 处（仅 visibility:hidden，占位尺寸保留，布局仍参与比对）`,
        });

        await expect(page).toHaveScreenshot(snapshotName(pageContract, theme), {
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

test.describe("基线文件检查", () => {
  test("合同页面的两套基线齐全且尺寸正确", async ({}, testInfo) => {
    const updateMode = testInfo.config.updateSnapshots;
    test.skip(
      updateMode !== "none",
      `当前处于更新基线模式（updateSnapshots=${updateMode}），基线可能正在写入，跳过存证自检。`,
    );

    const screenshotsDir = path.join(__dirname, "__screenshots__");
    expect(
      fs.existsSync(screenshotsDir),
      `基线目录不存在：${screenshotsDir}。请先执行 npm run test:design:update 生成基线。`,
    ).toBe(true);

    const problems: string[] = [];

    for (const pageContract of PAGES) {
      for (const theme of THEMES) {
        const name = platformSnapshotName(pageContract, theme);
        const filePath = path.join(screenshotsDir, name);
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
      `本平台（${process.platform}）的视觉基线不合法：\n${problems.join("\n")}\n` +
        "请核对此次布局检查和逐页审查记录，提交经批准的候选截图。",
    ).toEqual([]);
  });
});
