import { defineConfig } from "@playwright/test";

const BASE_URL = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000";

/**
 * 布局合同与视觉回归是独立项目：
 * - design-desktop：设计布局合同校验（pages.json 数据驱动），固定 1536×864，多视口在用例内切换。
 * - visual-desktop：像素基线，固定 1536×864 + deviceScaleFactor 1，基线存 e2e/__screenshots__/。
 * 原有两条冒烟项目用 testIgnore 排除这两套文件，避免同一用例跑两遍或读错视口。
 */
const DESIGN_CONTRACT_FILES = /design-contract\.e2e\.ts$/;
const VISUAL_REGRESSION_FILES = /visual-regression\.e2e\.ts$/;

export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.(e2e|spec)\.ts$/,
  // 基线截图只放在 e2e/__screenshots__/，不散落在各测试文件旁边。
  // 带 {platform}：字体与抗锯齿跨平台不同，macOS 基线不能在 Linux 上直接比对（也不允许互相顶替）。
  snapshotPathTemplate: "{testDir}/__screenshots__/{arg}-{platform}{ext}",
  timeout: 45_000,
  expect: {
    timeout: 10_000,
  },
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: {
      args: ["--disable-dev-shm-usage", "--disable-gpu"],
      ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH
        ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH }
        : {}),
    },
  },
  projects: [
    {
      name: "desktop-1366x768",
      testIgnore: [DESIGN_CONTRACT_FILES, VISUAL_REGRESSION_FILES],
      use: {
        viewport: { width: 1366, height: 768 },
      },
    },
    {
      name: "mobile-390x844",
      testIgnore: [DESIGN_CONTRACT_FILES, VISUAL_REGRESSION_FILES],
      use: {
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "design-desktop",
      testMatch: DESIGN_CONTRACT_FILES,
      // 布局合同的失败信息自带「怎么修」，截图足够定位；trace 在长时间批量跑时会拖慢并产生
      // 大量中间产物，这里关掉，只保留失败截图。
      use: {
        viewport: { width: 1536, height: 864 },
        deviceScaleFactor: 1,
        trace: "off",
      },
    },
    {
      name: "visual-desktop",
      testMatch: VISUAL_REGRESSION_FILES,
      use: {
        viewport: { width: 1536, height: 864 },
        deviceScaleFactor: 1,
        colorScheme: "light",
        trace: "off",
      },
    },
  ],
  webServer: process.env.PLAYWRIGHT_SKIP_WEBSERVER
    ? undefined
    : {
        command:
          "node -e \"const fs=require('fs'); if(fs.existsSync('.next/static')) fs.cpSync('.next/static','.next/standalone/.next/static',{recursive:true}); if(fs.existsSync('public')) fs.cpSync('public','.next/standalone/public',{recursive:true});\" && HOSTNAME=127.0.0.1 PORT=3000 node .next/standalone/server.js",
        url: `${BASE_URL}/login`,
        reuseExistingServer: !process.env.CI,
        timeout: 60_000,
      },
});
