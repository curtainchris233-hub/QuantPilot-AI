/**
 * 录制/补齐确定性 API 夹具：frontend/e2e/fixtures/design-api.fixtures.json
 *
 * 为什么需要它：布局合同与像素基线必须在「数据不变」的前提下跑，否则真实行情会让基线天天漂。
 * 做法：用真实运行中的页面把每个 /api/** 请求录下来，裁剪（数组最多 6 项、长文本截断），
 * 随后由 fixture-privacy.mjs 将所有行情、新闻、账户金额和上游来源替换为显式 SAMPLE/FIXTURE
 * 合成值；测试只回放脱敏后的数据，公开仓库不保存原始响应。
 *
 * 用法（在 frontend/ 目录，先确保真实后端 + 前端页面可访问）：
 *   node e2e/support/record-api-fixtures.mjs
 * 环境变量：
 *   PLAYWRIGHT_BASE_URL  默认 http://127.0.0.1:3000
 *   DESIGN_RECORD_ROUNDS 默认 3（回放已有夹具后再补录漏掉的接口，直到收敛）
 *
 * 收敛原理：第 2 轮起，页面已经跑在回放数据上，凡是被回放命中而「真实响应」仍需要的接口
 * （例如只在某个竞态下才会请求的行情序列）都会被写进夹具，避免 CI 里出现空数据兜底导致页面崩。
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
import { sanitizeFixturePayload } from "./fixture-privacy.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, "../../..");
const FIXTURES_PATH = path.join(HERE, "../fixtures/design-api.fixtures.json");
const BASE_URL = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000";
const ROUNDS = Number(process.env.DESIGN_RECORD_ROUNDS || 3);

const ARRAY_CAP = 6;
const STR_CAP = 140;

const pagesJson = JSON.parse(
  fs.readFileSync(path.join(REPO_ROOT, "docs/design/approved/pages.json"), "utf8"),
);
const routes = pagesJson.pages.map((page) => page.route_entry);

function readExisting() {
  if (!fs.existsSync(FIXTURES_PATH)) return {};
  try {
    return JSON.parse(fs.readFileSync(FIXTURES_PATH, "utf8")).endpoints || {};
  } catch {
    return {};
  }
}

function trim(value) {
  if (Array.isArray(value)) return value.slice(0, ARRAY_CAP).map(trim);
  if (value && typeof value === "object") {
    const out = {};
    for (const [key, val] of Object.entries(value)) {
      if (/^(api_key|api_secret|token|password|secret|access_token|refresh_token)$/i.test(key)) {
        out[key] = typeof val === "string" && val ? "REDACTED" : val ?? "";
        continue;
      }
      out[key] = trim(val);
    }
    return out;
  }
  if (typeof value === "string") {
    const redacted = value.replace(
      /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g,
      "user@example.com",
    );
    return redacted.length > STR_CAP ? `${redacted.slice(0, STR_CAP)}…` : redacted;
  }
  return value;
}

function write(endpoints) {
  const payload = sanitizeFixturePayload({
    __comment__:
      "确定性合成测试数据（录制后立即由脱敏脚本替换全部行情、新闻、账户与来源字段）。仅用于布局合同与像素基线，不代表生产数据；不得回填真实行情或成交。",
    generated_from: "local backend + next dev via playwright route.fetch",
    endpoints,
  });
  fs.writeFileSync(FIXTURES_PATH, `${JSON.stringify(payload)}\n`);
}

const endpoints = readExisting();
const browser = await chromium.launch();

for (let round = 1; round <= ROUNDS; round += 1) {
  let added = 0;
  for (const route of routes) {
    const context = await browser.newContext({ viewport: { width: 1536, height: 864 } });
    const page = await context.newPage();
    await page.addInitScript(() => {
      try {
        window.localStorage.setItem("qp.quickStartDismissed", "1");
        window.localStorage.setItem("qp.sidebarCollapsed", "0");
        window.localStorage.setItem("qp.privacyMask", "0");
        window.localStorage.setItem("qp.marketColors", "cn");
      } catch {
        /* ignore */
      }
    });
    await page.route("**/api/**", async (routeHandler) => {
      try {
        await handleApiRoute(routeHandler);
      } catch {
        // 页面关闭/请求取消时的竞态：直接放过，不影响录制结果
        await routeHandler.fulfill({ status: 200, contentType: "application/json", body: "{}" }).catch(() => undefined);
      }
    });

    async function handleApiRoute(routeHandler) {
      const request = routeHandler.request();
      const pathname = new URL(request.url()).pathname;
      if (pathname.endsWith("/market/stream")) {
        return routeHandler.fulfill({
          status: 200,
          headers: { "content-type": "text/event-stream", "cache-control": "no-store" },
          body: "",
        });
      }
      if (pathname in endpoints) {
        return routeHandler.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(endpoints[pathname]),
        });
      }
      // 夹具里没有：打真实后端，把响应录下来并同时回给页面。
      const response = await routeHandler.fetch();
      const raw = await response.text();
      const contentType = response.headers()["content-type"] || "";
      if (contentType.includes("json")) {
        try {
          endpoints[pathname] = trim(JSON.parse(raw));
          added += 1;
          console.log(`  + ${pathname}`);
        } catch {
          /* 非 JSON，保持不录 */
        }
      }
      return routeHandler.fulfill({ response });
    }

    await page.goto(`${BASE_URL}${route}`, { waitUntil: "domcontentloaded", timeout: 45_000 });
    await page.waitForTimeout(5000);
    await page.unrouteAll({ behavior: "ignoreErrors" }).catch(() => undefined);
    await context.close();
  }
  console.log(`第 ${round} 轮结束：新增 ${added} 个接口，当前共 ${Object.keys(endpoints).length} 个`);
  if (added === 0) break;
}

await browser.close();
const sorted = {};
for (const key of Object.keys(endpoints).sort()) sorted[key] = endpoints[key];
write(sorted);
const bytes = fs.statSync(FIXTURES_PATH).size;
console.log(`已写入 ${FIXTURES_PATH}（${Object.keys(sorted).length} 个接口，${Math.round(bytes / 1024)} KB）`);
