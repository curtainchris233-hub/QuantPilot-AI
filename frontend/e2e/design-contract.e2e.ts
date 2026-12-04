import { expect, test, type Page } from "@playwright/test";
import {
  EXPECTED_NAV_ITEMS,
  NAV_ROUTE_EXPECTATIONS,
  SHELL_RANGE,
  THEMES,
  VIEWPORTS,
  attachGapChecklist,
  classifyConsoleError,
  compareNavLabels,
  countRegionMarkers,
  describeOverlap,
  findRegionOverlaps,
  fixHintForRegion,
  installDeterministicApi,
  isAllTransientFatal,
  loadPagesContract,
  measureHorizontalOverflow,
  normalizeLabel,
  primeDeterministicPrefs,
  readShellMetrics,
  readSidebarNav,
  resolveRequiredRegions,
  watchPageHealth,
  type PageHealthWatch,
  type ThemeName,
} from "./support/design-contract";

/**
 * 布局合同自动化校验（数据驱动自 docs/design/approved/pages.json）
 *
 * 只测「合同要求的外部事实」：路由可达、区域可见、骨架尺寸、区域不重叠、整页不溢出、
 * 导航八项与选中态。不碰页面内部组件、不 mock 组件结构，页面改实现不会误伤本套测试。
 *
 * 运行：npm run test:design
 * 真实数据：DESIGN_CONTRACT_LIVE_API=1 npm run test:design
 */

const PAGES = loadPagesContract();
const DESKTOP = { width: 1536, height: 864 };

const THEME_LABEL: Record<ThemeName, string> = { light: "浅色", dark: "深色" };

async function openPage(
  page: Page,
  route: string,
  options: { theme?: ThemeName; viewport?: { width: number; height: number } } = {},
) {
  const viewport = options.viewport ?? DESKTOP;
  await page.setViewportSize(viewport);
  await primeDeterministicPrefs(page, { theme: options.theme ?? "light" });
  await installDeterministicApi(page);
  const response = await page.goto(route, { waitUntil: "domcontentloaded", timeout: 45_000 });
  await page.waitForLoadState("networkidle", { timeout: 6_000 }).catch(() => undefined);
  await page.waitForTimeout(350);
  return response;
}

/** 本地开发服务器热更新使脚本失效时可重载一次，保留原始错误。CI 直接检查首次加载。 */
async function openPageWithTransientRetry(
  page: Page,
  route: string,
  options: { theme?: ThemeName; viewport?: { width: number; height: number } },
  health: PageHealthWatch,
): Promise<{
  retried: boolean;
  response: Awaited<ReturnType<typeof openPage>>;
  firstAttemptFatal: string[];
}> {
  let response = await openPage(page, route, options);
  const firstAttemptFatal = [...health.fatal];
  const retried = !process.env.CI && isAllTransientFatal(firstAttemptFatal);
  if (retried) {
    health.reset();
    response = await page.reload({ waitUntil: "domcontentloaded", timeout: 45_000 });
    await page.waitForLoadState("networkidle", { timeout: 6_000 }).catch(() => undefined);
    await page.waitForTimeout(500);
  }
  return { retried, response, firstAttemptFatal };
}

test.describe("① 路由可访问、无整页横向溢出、无致命控制台错误（1536×864）", () => {
  for (const pageContract of PAGES) {
    test(`${pageContract.id} ${pageContract.name} ${pageContract.route_entry}`, async ({ page }) => {
      const health = watchPageHealth(page);
      const { response, retried, firstAttemptFatal } = await openPageWithTransientRetry(
        page,
        pageContract.route_entry,
        {},
        health,
      );
      if (retried) {
        test.info().annotations.push({
          type: "首屏一次性异常（已重载复核）",
          description: `开发服务器热更新脚本失效：${firstAttemptFatal
            .map((item) => item.replace(/\s+/g, " ").slice(0, 160))
            .join(" | ")}`,
        });
      }

      expect(
        response?.status() ?? 0,
        `路由 ${pageContract.route_entry} 返回异常状态码：页面不可达。`,
      ).toBeLessThan(400);

      const h1 = page.locator("h1").first();
      await expect(h1, `页面 ${pageContract.route_entry} 缺失一级标题，可能落到错误页或空壳。`).toBeVisible({
        timeout: 15_000,
      });

      const overflow = await measureHorizontalOverflow(page);
      expect(
        overflow.overflowPx,
        `页面 ${pageContract.route_entry} 出现整页横向溢出 ${overflow.overflowPx}px（scrollWidth ${overflow.scrollWidth} > clientWidth ${overflow.clientWidth}）。` +
          `表格/图表请放进各自的横向滚动容器，不要撑破 body。疑似元素：${overflow.offenders.join("；") || "未定位到"}`,
      ).toBeLessThanOrEqual(1);

      expect(
        health.fatal,
        `页面 ${pageContract.route_entry} 出现致命控制台错误（未捕获异常会直接白屏）：${health.fatal.join(" | ")}`,
      ).toEqual([]);
      expect(
        health.http5xx,
        `页面 ${pageContract.route_entry} 有接口 5xx，页面会掉进错误态：${health.http5xx.join(" | ")}`,
      ).toEqual([]);

      if (health.benign.length > 0) {
        test.info().annotations.push({
          type: "已知无害控制台噪音",
          description: `${health.benign.length} 条记录，见页面健康检查分类。`,
        });
      }
    });
  }
});

test.describe("② 必需区域可见 + 首屏区域互不重叠（数据驱动自 pages.json）", () => {
  for (const pageContract of PAGES) {
    test(`${pageContract.id} ${pageContract.name} · 必需区域与重叠`, async ({ page }) => {
      await openPage(page, pageContract.route_entry);
      const markerCount = await countRegionMarkers(page);
      const resolutions = await resolveRequiredRegions(page, pageContract.required_regions);

      const missing = resolutions.filter((item) => item.source !== "marker").map((item) => item.region);
      attachGapChecklist(test.info(), `${pageContract.id} ${pageContract.name}`, [
        `data-design-region 区域标记（当前本页共 ${markerCount} 处）`,
        ...resolutions.map((item) => `${item.region}：${item.source}`),
      ]);

      expect(
        missing,
        `页面 ${pageContract.route_entry} 缺少可见的必需区域标记：${missing.join("、")}。` +
          `修复方式：${missing.map(fixHintForRegion).join(" ")}` +
          `（合同来源：docs/design/approved/pages.json 的 required_regions）`,
      ).toEqual([]);

      const overlaps = findRegionOverlaps(resolutions);
      expect(
        overlaps,
        `页面 ${pageContract.route_entry} 首屏区域互相遮挡：${describeOverlap(overlaps)}。` +
          `修复方式：调整网格/列宽让区域各自占位，不要用绝对定位叠放。`,
      ).toEqual([]);
    });
  }
});

test.describe("③ 桌面骨架尺寸（data-design-shell 标记，合同 56–64px / 152–180px）", () => {
  for (const viewport of [VIEWPORTS[0], VIEWPORTS[1]]) {
    test(`${viewport.id} 顶栏与侧栏尺寸`, async ({ page }) => {
      await openPage(page, "/", { viewport: { width: viewport.width, height: viewport.height } });
      const metrics = await readShellMetrics(page);

      const gapChecklist: string[] = [];
      if (!metrics.topbar.hasMarker) {
        gapChecklist.push(
          `顶栏未标 data-design-shell="topbar"（实测 header 高 ${metrics.topbar.fallbackHeight ?? "?"}px）`,
        );
      }
      if (!metrics.sidebar.hasMarker) {
        gapChecklist.push(
          `侧栏未标 data-design-shell="sidebar"（实测 aside 宽 ${metrics.sidebar.fallbackWidth ?? "?"}px）`,
        );
      }
      expect(
        gapChecklist,
        `骨架标记缺失：${gapChecklist.join("；")}。请核对顶栏 header 和侧栏 aside 的 data-design-shell。`,
      ).toEqual([]);

      expect(
        metrics.topbar.height,
        `顶栏高度 ${metrics.topbar.height}px 超出合同范围 ${SHELL_RANGE.topbarHeight.min}–${SHELL_RANGE.topbarHeight.max}px。` +
          `修复方式：改顶栏高度类，不要用 margin 凑高度。`,
      ).toBeGreaterThanOrEqual(SHELL_RANGE.topbarHeight.min);
      expect(metrics.topbar.height).toBeLessThanOrEqual(SHELL_RANGE.topbarHeight.max);

      expect(
        metrics.sidebar.width,
        `侧栏宽度 ${metrics.sidebar.width}px 超出合同范围 ${SHELL_RANGE.sidebarWidth.min}–${SHELL_RANGE.sidebarWidth.max}px。` +
          `修复方式：改侧栏宽度变量，并同步主区左内边距，避免压到内容。`,
      ).toBeGreaterThanOrEqual(SHELL_RANGE.sidebarWidth.min);
      expect(metrics.sidebar.width).toBeLessThanOrEqual(SHELL_RANGE.sidebarWidth.max);
    });
  }
});

test.describe("④ 导航一致性：恰好八项 + 当前路由选中态正确", () => {
  test("侧栏恰好八项且文案与合同一致", async ({ page }) => {
    await openPage(page, "/");
    const snapshot = await readSidebarNav(page);
    const labels = snapshot.items.map((item) => item.label);
    const comparison = compareNavLabels(labels);

    expect(
      snapshot.items.length,
      `侧栏导航应为 ${EXPECTED_NAV_ITEMS.length} 项，实际 ${snapshot.items.length} 项：${labels.join(" / ")}。` +
        `修复方式：按布局合同八项扁平列表补齐/删除（含「系统设置」）。当前项：${snapshot.items
          .map((item) => `${item.label}→${item.href}`)
          .join(" | ")}`,
    ).toBe(EXPECTED_NAV_ITEMS.length);

    expect(
      comparison.missing,
      `侧栏缺少合同要求的导航项：${comparison.missing.join("、")}（文案须与合同完全一致，仅忽略空格）。`,
    ).toEqual([]);
    expect(
      comparison.extra,
      `侧栏出现合同之外的导航项：${comparison.extra.join("、")}。若为业务改名，需先更新布局合同再改测试。`,
    ).toEqual([]);
    expect(
      comparison.orderMismatch,
      `侧栏顺序与合同不一致，应为：${EXPECTED_NAV_ITEMS.join(" / ")}；实际：${labels.join(" / ")}`,
    ).toBe(false);
  });

  test("每个路由的当前项 aria-current 正确且只有一个", async ({ page }) => {
    const problems: string[] = [];
    for (const expectation of NAV_ROUTE_EXPECTATIONS) {
      await openPage(page, expectation.route);
      const snapshot = await readSidebarNav(page);
      const active = snapshot.items.filter((item) => item.current === "page");

      if (active.length > 1) {
        problems.push(
          `${expectation.route} 同时有 ${active.length} 项被标为当前项：${active.map((item) => item.label).join("、")}`,
        );
        continue;
      }

      if (expectation.expectedLabel === null) {
        continue; // 个股详情等路由不归属任何侧栏项，只要求不误标多项
      }

      const expected = normalizeLabel(expectation.expectedLabel);
      if (active.length === 0) {
        problems.push(
          `${expectation.route} 没有任何侧栏项带 aria-current="page"（应为「${expectation.expectedLabel}」）`,
        );
      } else if (normalizeLabel(active[0].label) !== expected) {
        problems.push(
          `${expectation.route} 当前项被标为「${active[0].label}」，应为「${expectation.expectedLabel}」`,
        );
      }
    }

    expect(
      problems,
      `导航选中态不符合合同：\n${problems.join("\n")}\n` +
        `修复方式：当前项必须带 aria-current="page"（唯一），且与所在路由的八项之一对应。`,
    ).toEqual([]);
  });
});

test.describe("⑤ 四视口 × 深浅主题：整页横向溢出守住（合同第 3 节）", () => {
  for (const theme of THEMES) {
    for (const viewport of VIEWPORTS) {
      test(`${viewport.id} · ${THEME_LABEL[theme]}主题`, async ({ browser }) => {
        const problems: string[] = [];
        const retriedRoutes: string[] = [];

        // 每条路由用独立上下文：视口/主题偏好干净，也避免 9 次连续导航在同一页面里累积状态。
        for (const pageContract of PAGES) {
          const context = await browser.newContext({
            viewport: { width: viewport.width, height: viewport.height },
          });
          const page = await context.newPage();
          const health = watchPageHealth(page);
          await primeDeterministicPrefs(page, { theme });
          await installDeterministicApi(page);

          try {
            const { retried, firstAttemptFatal } = await openPageWithTransientRetry(
              page,
              pageContract.route_entry,
              { theme, viewport: { width: viewport.width, height: viewport.height } },
              health,
            );
            if (retried) {
              retriedRoutes.push(
                `${pageContract.route_entry}（${firstAttemptFatal
                  .map((item) => item.replace(/\s+/g, " ").slice(0, 80))
                  .join(" | ")}）`,
              );
            }
            if (health.fatal.length > 0) {
              problems.push(
                `${pageContract.route_entry} 致命控制台错误：${health.fatal
                  .map((item) => item.replace(/\s+/g, " ").slice(0, 160))
                  .join(" | ")}`,
              );
            }

            const appliedTheme = await page.evaluate(() => {
              const root = document.documentElement;
              if (root.dataset.theme) return root.dataset.theme;
              return root.classList.contains("dark") ? "dark" : "light";
            });
            if (appliedTheme !== theme) {
              problems.push(
                `${pageContract.route_entry} 主题未生效：期望 ${theme}，实际 ${appliedTheme}（本地偏好未持久化到 html）`,
              );
            }

            const overflow = await measureHorizontalOverflow(page);
            if (overflow.overflowPx > 1) {
              problems.push(
                `${pageContract.route_entry} 整页横向溢出 ${overflow.overflowPx}px（疑似：${
                  overflow.offenders.join("；") || "未定位"
                }）`,
              );
            }
          } finally {
            // 关闭期可能和产物目录清理竞态（Playwright 偶发 ENOENT），这里不能让它变成用例失败。
            await context.close().catch(() => undefined);
          }
        }

        if (retriedRoutes.length > 0) {
          test.info().annotations.push({
            type: "首屏一次性异常（已重载复核）",
            description: retriedRoutes.join("；").slice(0, 800),
          });
        }

        expect(
          problems,
          `${viewport.id} · ${THEME_LABEL[theme]}主题不符合响应式合同：\n${problems.join(
            "\n",
          )}\n修复方式：整页不得横向溢出；宽表格/图表放进自带 overflow-x-auto 的容器。`,
        ).toEqual([]);
      });
    }
  }
});

test.describe("⑥ 自检：检测器被抓到违规时必须报错（防止「永远通过」）", () => {
  test("溢出检测：比视口宽的元素必须被抓到", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.setContent(
      `<body style="margin:0"><div style="width:1200px;height:60px;background:#ddd">横向溢出</div></body>`,
    );
    const report = await measureHorizontalOverflow(page);
    expect(report.overflowPx, "合成页面明显溢出，检测器却没抓到").toBeGreaterThan(1);
    expect(report.offenders.length, "溢出时必须给出疑似元素，方便定位").toBeGreaterThan(0);
  });

  test("区域检测：标记能解析、文字能兜底、缺失必须报 missing", async ({ page }) => {
    await page.setViewportSize({ width: 1536, height: 864 });
    await page.setContent(`
      <body style="margin:0">
        <div data-design-region="市场概览" style="width:300px;height:120px">市场概览</div>
        <div style="width:300px;height:120px"><h2>行业表现</h2></div>
      </body>
    `);
    const resolutions = await resolveRequiredRegions(page, ["市场概览", "行业表现", "风险概览"]);
    expect(resolutions.map((item) => item.region)).toEqual(["市场概览", "行业表现", "风险概览"]);
    expect(resolutions[0].source).toBe("marker");
    expect(resolutions[1].source).toMatch(/^text-/);
    expect(resolutions[2].source).toBe("missing");
  });

  test("重叠检测：相交必须报重叠，贴边不算重叠", async ({ page }) => {
    await page.setViewportSize({ width: 1536, height: 864 });
    await page.setContent(`
      <body style="margin:0;position:relative">
        <div data-design-region="A" style="position:absolute;left:0;top:0;width:200px;height:100px"></div>
        <div data-design-region="B" style="position:absolute;left:150px;top:60px;width:200px;height:100px"></div>
      </body>
    `);
    const overlapping = await resolveRequiredRegions(page, ["A", "B"]);
    expect(findRegionOverlaps(overlapping)).toHaveLength(1);

    await page.setContent(`
      <body style="margin:0;position:relative">
        <div data-design-region="A" style="position:absolute;left:0;top:0;width:200px;height:100px"></div>
        <div data-design-region="B" style="position:absolute;left:200px;top:0;width:200px;height:100px"></div>
      </body>
    `);
    const adjacent = await resolveRequiredRegions(page, ["A", "B"]);
    expect(findRegionOverlaps(adjacent), "贴边排布不应被判成重叠").toHaveLength(0);
  });

  test("骨架读取：标记存在时读到真实尺寸", async ({ page }) => {
    await page.setViewportSize({ width: 1536, height: 864 });
    await page.setContent(`
      <body style="margin:0">
        <header data-design-shell="topbar" style="height:60px">顶栏</header>
        <aside data-design-shell="sidebar" style="width:168px;height:800px">侧栏</aside>
      </body>
    `);
    const metrics = await readShellMetrics(page);
    expect(metrics.topbar.hasMarker).toBe(true);
    expect(metrics.topbar.height).toBe(60);
    expect(metrics.sidebar.hasMarker).toBe(true);
    expect(metrics.sidebar.width).toBe(168);
  });

  test("导航比对：少一项、改名、顺序错必须各报各的", () => {
    const missingOne = compareNavLabels([
      "投资工作台",
      "选股雷达",
      "K线趋势",
      "投研分析",
      "策略中心",
      "信号中心",
      "自动影子盘",
    ]);
    expect(missingOne.missing, "少「模拟交易」必须被报出来").toContain("模拟交易");
    expect(missingOne.extra, "多出「自动影子盘」必须被报出来").toContain("自动影子盘");

    const wrongOrder = compareNavLabels([
      "选股雷达",
      "投资工作台",
      "K线趋势",
      "投研分析",
      "策略中心",
      "信号中心",
      "模拟交易",
      "系统设置",
    ]);
    expect(wrongOrder.orderMismatch, "顺序错必须被报出来").toBe(true);

    const spaced = compareNavLabels([
      "投资工作台",
      "选股雷达",
      "K 线趋势",
      "投研分析",
      "策略中心",
      "信号中心",
      "模拟交易",
      "系统 设置",
    ]);
    expect(spaced.missing, "中文排版空格不算偏差").toEqual([]);
    expect(spaced.orderMismatch).toBe(false);

    const withBadge = compareNavLabels([
      "投资工作台",
      "选股雷达",
      "K线趋势1",
      "投研分析",
      "策略中心",
      "信号中心2",
      "模拟交易",
      "系统设置",
    ]);
    expect(withBadge.missing, "未读/待办徽标数字不算文案偏差").toEqual([]);
    expect(withBadge.extra).toEqual([]);
    expect(withBadge.orderMismatch).toBe(false);
  });

  test("控制台分类：页面渲染失败与属性提示分别识别", () => {
    expect(classifyConsoleError("TypeError: router.push is not a function")).toBe("fatal");
    expect(classifyConsoleError("Uncaught (in promise) Error: boom")).toBe("fatal");
    expect(classifyConsoleError("Hydration failed because the server rendered text didn't match the client.")).toBe("fatal");
    expect(classifyConsoleError("Minified React error #418")).toBe("fatal");
    expect(
      classifyConsoleError(
        "A tree hydrated but some attributes of the server rendered HTML didn't match the client properties.",
      ),
    ).toBe("benign");
    expect(classifyConsoleError("Failed to load resource: the server responded with a status of 404")).toBe(
      "benign",
    );
  });
});

test.describe("⑦ QP-013 首页 768×1024 顶栏响应式与动作可达性", () => {
  for (const theme of THEMES) {
    test(`${THEME_LABEL[theme]}主题：整页不溢出，搜索、提醒和账户菜单均可操作`, async ({ page }) => {
      const viewport = { width: 768, height: 1024 };
      await openPage(page, "/", { theme, viewport });

      const appliedTheme = await page.evaluate(() => {
        const root = document.documentElement;
        if (root.dataset.theme) return root.dataset.theme;
        return root.classList.contains("dark") ? "dark" : "light";
      });
      expect(appliedTheme, `768×1024 的主题未生效：期望 ${theme}，实际 ${appliedTheme}`).toBe(
        theme,
      );

      const overflow = await measureHorizontalOverflow(page);
      expect(
        overflow.scrollWidth,
        `首页在 768×1024 · ${THEME_LABEL[theme]}主题出现整页横向溢出：` +
          `scrollWidth ${overflow.scrollWidth} > clientWidth ${overflow.clientWidth}。` +
          `疑似元素：${overflow.offenders.join("；") || "未定位到"}`,
      ).toBeLessThanOrEqual(overflow.clientWidth);

      const search = page.getByRole("combobox", {
        name: "搜索股票代码、名称、市场与管理命令",
      });
      await expect(search, "窄桌面顶栏的全局搜索必须可见且可输入").toBeVisible();
      await search.fill("NVDA");
      await expect(
        page.getByRole("dialog", { name: "全局搜索与快捷入口" }),
        "输入搜索词后应打开真实的搜索面板",
      ).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog", { name: "全局搜索与快捷入口" })).toBeHidden();

      const notification = page.getByRole("button", { name: /^查看提醒与待确认/ });
      await expect(notification, "窄桌面顶栏的提醒入口必须可见").toBeVisible();
      await notification.click();
      await expect(
        page.getByRole("dialog", { name: "提醒与待确认" }),
        "点击提醒入口后应打开提醒面板",
      ).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog", { name: "提醒与待确认" })).toBeHidden();

      const account = page.getByTestId("topbar-account-menu");
      await expect(account, "窄桌面顶栏的头像账户入口必须可见").toBeVisible();
      await account.click();
      const accountMenu = page.getByRole("menu", { name: "账户菜单" });
      await expect(accountMenu, "点击头像后应打开账户菜单").toBeVisible();
      await expect(
        accountMenu.getByRole("menuitem", { name: "系统设置与邮件配置" }),
        "账户菜单中的真实入口必须可访问",
      ).toBeVisible();
    });
  }
});
