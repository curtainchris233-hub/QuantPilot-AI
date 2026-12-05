import { chromium } from "../frontend/node_modules/playwright/index.mjs";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const FRONTEND = (process.env.QP38_FRONTEND_URL || "http://127.0.0.1:3112").replace(/\/+$/, "");
const BACKEND = (process.env.QP38_BACKEND_URL || "http://127.0.0.1:8012").replace(/\/+$/, "");
const WATCHLIST_JSON = process.env.QP38_WATCHLIST_JSON || "";
const CONFIRM_IMPORT = process.env.QP38_CONFIRM_IMPORT === "1";
const LOCAL_SESSION_TOKEN = process.env.LOCAL_SESSION_TOKEN || "";
const OUT_DIR =
  process.env.QP38_BROWSER_OUT ||
  path.join(
    process.cwd(),
    "docs",
    "qp38",
    "证据",
    "QP-038-最终浏览器复验-20261205",
  );
const SCRATCH = fs.mkdtempSync(path.join(os.tmpdir(), "qp38-browser-"));

fs.mkdirSync(OUT_DIR, { recursive: true });
fs.mkdirSync(path.join(SCRATCH, "screenshots"), { recursive: true });

function normalize(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}

function redact(value) {
  let text = typeof value === "string" ? value : JSON.stringify(value);
  if (LOCAL_SESSION_TOKEN) text = text.split(LOCAL_SESSION_TOKEN).join("<REDACTED>");
  text = text
    .replace(/\/Users\/chris\/Downloads\/QuantPilot_38_private\/[^"'\s]+/g, "<PRIVATE_FILE>")
    .replace(/\/private\/tmp\/[^"'\s]+/g, "<ISOLATED_PATH>")
    .replace(/\/tmp\/[^"'\s]+/g, "<ISOLATED_PATH>")
    .replace(/\/Users\/[^"'\s]+/g, "<PRIVATE_PATH>");
  return typeof value === "string" ? text : JSON.parse(text);
}

async function preflight() {
  const response = await fetch(`${FRONTEND}/api/session`);
  if (!response.ok) throw new Error(`session preflight ${response.status}`);
  const session = await response.json();
  if (
    session.runtime_mode !== "local_research" ||
    session.role !== "local_owner" ||
    session.can_mutate_local_research !== true
  ) {
    throw new Error(
      `unexpected session runtime=${session.runtime_mode} role=${session.role}`,
    );
  }
  const health = await fetch(`${BACKEND}/healthz`);
  if (!health.ok) throw new Error(`backend health ${health.status}`);
  const body = await health.json();
  if (body.status !== "HEALTHY") throw new Error(`backend status ${body.status}`);
  return {
    runtime_mode: session.runtime_mode,
    role: session.role,
    backend_status: body.status,
  };
}

async function importChecks(page, report) {
  if (!WATCHLIST_JSON) {
    report.skipped = "QP38_WATCHLIST_JSON not provided";
    return;
  }
  await page.goto(`${FRONTEND}/settings?tab=data`, { waitUntil: "domcontentloaded" });
  const heading = page.getByText("导入完整个人自选清单", { exact: true });
  await heading.waitFor({ timeout: 60_000 });
  const card = heading.locator("xpath=ancestor::section[1]");
  const fileInput = card.locator("#watchlist-import-file");
  await fileInput.waitFor({ timeout: 15_000 });
  await fileInput.setInputFiles(WATCHLIST_JSON);
  await card.getByText("预检通过", { exact: true }).waitFor({ timeout: 120_000 });
  const previewText = normalize(await card.innerText());
  const planned = previewText.match(/计划新增\s+(\d+)\s+条/);
  const total = previewText.match(/共\s+(\d+)\s+条源记录\s+·\s+(\d+)\s+批/);
  report.preview = {
    planned_add: planned ? Number(planned[1]) : null,
    total: total ? Number(total[1]) : null,
    batches: total ? Number(total[2]) : null,
    has_confirm_checkbox: (await card.locator('input[type="checkbox"]').count()) === 1,
  };
  await page.screenshot({
    path: path.join(SCRATCH, "screenshots", "watchlist-import-preview.png"),
    fullPage: true,
  });

  if (!CONFIRM_IMPORT) return;
  const checkbox = card.locator('input[type="checkbox"]');
  await checkbox.check();
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/watchlist/import") &&
      response.request().method() === "POST",
    { timeout: 120_000 },
  );
  await card.getByRole("button", { name: "确认增量导入", exact: true }).click();
  const response = await responsePromise;
  const payload = await response.json();
  report.import = {
    http_status: response.status(),
    run_id: payload.run_id ?? null,
    status: payload.status ?? null,
    will_add: payload.will_add ?? null,
    will_skip: payload.will_skip ?? null,
  };
  await card.getByText(new RegExp(String(payload.run_id || "记录"))).waitFor({
    timeout: 30_000,
  });
  const recent = normalize(await card.innerText());
  report.import.visible_in_recent_runs = Boolean(
    payload.run_id && recent.includes(String(payload.run_id)),
  );
  await page.screenshot({
    path: path.join(SCRATCH, "screenshots", "watchlist-import-result.png"),
    fullPage: true,
  });
}

async function marketScopeChecks(page, report) {
  const requests = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (
      url.pathname.startsWith("/api/market/news") ||
      url.pathname.startsWith("/api/market/regime") ||
      url.pathname.startsWith("/api/market/temperature") ||
      url.pathname.startsWith("/api/market/theme-rotation") ||
      url.pathname.startsWith("/api/market/sectors")
    ) {
      requests.push({
        path: url.pathname,
        scope: url.searchParams.get("scope"),
      });
    }
  });

  await page.goto(`${FRONTEND}/`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "我的投资工作台" }).waitFor({
    timeout: 60_000,
  });

  const markets = [
    { id: "us", label: "美股", readEmpty: null },
    {
      id: "hk",
      label: "港股",
      readEmpty: "港股暂无独立的 VIX、市场温度与流动性解读数据",
    },
    {
      id: "cn",
      label: "A股",
      readEmpty: "A 股暂无独立的 VIX、市场温度与流动性解读数据",
    },
    {
      id: "crypto",
      label: "加密",
      readEmpty: "加密市场暂无可核验的市场解读数据",
    },
  ];
  report.markets = {};
  for (const market of markets) {
    const before = requests.length;
    await page.locator(`[data-market-switch="${market.id}"]`).first().click();
    await page.getByText(`${market.label}视角 · 指数/自选/行业随市场联动`, {
      exact: true,
    }).waitFor({ timeout: 30_000 });
    await page.waitForTimeout(1_200);
    const card = page.locator('section[aria-label="今日要闻与智能预警"]');
    await card.getByRole("tab", { name: "市场解读", exact: true }).click();
    await page.waitForTimeout(300);
    const readText = normalize(await card.innerText());
    await card.getByRole("tab", { name: "AI 观点", exact: true }).click();
    await page.waitForTimeout(300);
    const aiText = normalize(await card.innerText());
    const sector = page.locator('section[data-design-region="行业表现"]');
    const sectorText = normalize(await sector.innerText());
    const added = requests.slice(before);
    report.markets[market.id] = {
      requests: added,
      read_empty_expected: market.readEmpty,
      read_empty_visible: market.readEmpty ? readText.includes(market.readEmpty) : null,
      reading_us_market_read:
        market.id === "us"
          ? null
          : /纯美股四维温度计|跨市场流动性|VIX\s*[0-9]/.test(readText),
      ai_us_rotation_visible:
        market.id === "us" ? null : /主题轮动|美股 AI/.test(aiText),
      sector_non_us_explanation:
        market.id === "us"
          ? null
          : sectorText.includes("当前不套用美股 SPDR 行业口径"),
    };
  }
  await page.screenshot({
    path: path.join(SCRATCH, "screenshots", "home-market-scope.png"),
    fullPage: true,
  });
}

async function calendarChecks(page, report) {
  const pulseResponses = [];
  const handler = async (response) => {
    if (response.url().includes("/api/workbench/pulse")) {
      try {
        const body = await response.json();
        pulseResponses.push({
          status: response.status(),
          session_count: Array.isArray(body.sessions) ? body.sessions.length : 0,
          all_session_count: Array.isArray(body.all_sessions)
            ? body.all_sessions.length
            : 0,
        });
      } catch {
        pulseResponses.push({ status: response.status(), session_count: 0, all_session_count: 0 });
      }
    }
  };
  page.on("response", handler);
  async function waitForSettledStatus() {
    const status = page.locator("[data-market-status]").filter({ visible: true }).first();
    await status.waitFor({ timeout: 60_000 });
    await page.waitForFunction(
      () => {
        const nodes = Array.from(document.querySelectorAll("[data-market-status]")).filter(
          (element) => element.getBoundingClientRect().width > 0,
        );
        return nodes.some((node) => {
          const text = String(node.textContent || "");
          return (
            text.trim().length > 0 &&
            !text.includes("正在同步") &&
            !text.includes("同步中")
          );
        });
      },
      null,
      { timeout: 120_000 },
    );
    return normalize(await status.innerText());
  }

  const homePulse = page
    .waitForResponse((response) => response.url().includes("/api/workbench/pulse"), {
      timeout: 120_000,
    })
    .catch(() => null);
  await page.goto(`${FRONTEND}/`, { waitUntil: "domcontentloaded" });
  await homePulse;
  const home = await waitForSettledStatus();
  await page.goto(`${FRONTEND}/stock/NVDA`, { waitUntil: "domcontentloaded" });
  const stock = await waitForSettledStatus();
  await page.goto(`${FRONTEND}/trend?symbol=NVDA`, { waitUntil: "domcontentloaded" });
  const trend = await waitForSettledStatus();
  page.off("response", handler);
  report.calendar = {
    home_status: home,
    stock_status: stock,
    trend_status: trend,
    same_status: home === stock && stock === trend,
    degraded_or_unavailable:
      /不可用|未返回|缺失|尚未|同步中|正在同步/.test(home) ||
      /不可用|未返回|缺失|尚未|同步中|正在同步/.test(stock) ||
      /不可用|未返回|缺失|尚未|同步中|正在同步/.test(trend),
    pulse_responses: pulseResponses,
  };
}

async function factorAvailabilityChecks(page, report) {
  await page.goto(`${FRONTEND}/strategy?tab=single&symbol=AAPL`, {
    waitUntil: "domcontentloaded",
  });
  await page.getByLabel("策略引擎").waitFor({ timeout: 60_000 });
  const select = page.getByLabel("策略引擎");
  const option = select.locator('option[value="multi_factor_alpha_rotation"]');
  await option.waitFor({ state: "attached", timeout: 30_000 });
  await select.selectOption("multi_factor_alpha_rotation");
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/backtest/run") &&
      response.request().method() === "POST",
    { timeout: 120_000 },
  );
  await page.getByRole("button", { name: "运行单股深度回测", exact: true }).click();
  const response = await responsePromise;
  const payload = await response.json();
  const factors = Array.isArray(payload.factor_availability)
    ? payload.factor_availability
    : [];
  await page.getByText("因子可得性", { exact: true }).last().waitFor({
    timeout: 60_000,
  });
  const labels = await page
    .locator("text=因子可得性")
    .last()
    .locator("xpath=ancestor::div[contains(@class,'border-t')][1]")
    .innerText()
    .catch(() => "");
  report.factor_availability = {
    http_status: response.status(),
    result_id: payload.result_id ?? null,
    factor_count: factors.length,
    used_count: factors.filter((item) => item.used_in_result === true).length,
    unavailable_count: factors.filter((item) => item.available !== true).length,
    all_contract_fields_present: factors.every(
      (item) =>
        "available" in item &&
        "used_in_result" in item &&
        "reason_zh" in item &&
        "data_as_of" in item &&
        "coverage_pct" in item,
    ),
    visible_summary: normalize(labels).slice(0, 1200),
  };
  await page.screenshot({
    path: path.join(SCRATCH, "screenshots", "factor-availability.png"),
    fullPage: true,
  });
}

const report = {
  captured_at: new Date().toISOString(),
  frontend: FRONTEND,
  backend: BACKEND,
  environment: await preflight(),
  errors: [],
  conclusions: {},
};

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await context.newPage();
page.on("pageerror", (error) => report.errors.push(`PAGE ${error.message}`));
page.on("console", (message) => {
  if (message.type() === "error") report.errors.push(`CONSOLE ${message.text()}`);
});

try {
  await importChecks(page, report);
  await marketScopeChecks(page, report);
  await calendarChecks(page, report);
  await factorAvailabilityChecks(page, report);
} catch (error) {
  report.failure = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  throw error;
} finally {
  await browser.close();
  const screenshotSource = path.join(SCRATCH, "screenshots");
  const screenshotTarget = path.join(OUT_DIR, "screenshots");
  fs.mkdirSync(screenshotTarget, { recursive: true });
  const screenshotNames = fs
    .readdirSync(screenshotSource)
    .filter((name) => name.endsWith(".png"))
    .sort();
  for (const name of screenshotNames) {
    fs.copyFileSync(
      path.join(screenshotSource, name),
      path.join(screenshotTarget, name),
    );
  }
  report.screenshots = screenshotNames.map((name) => `screenshots/${name}`);
  if (report.markets) {
    const nonUs = ["hk", "cn", "crypto"].map((id) => report.markets[id]);
    report.conclusions.market_scope_isolated = nonUs.every(
      (entry) =>
        entry &&
        entry.reading_us_market_read === false &&
        entry.ai_us_rotation_visible === false &&
        entry.sector_non_us_explanation === true,
    );
    report.conclusions.market_empty_states_honest = nonUs.every(
      (entry) => entry?.read_empty_visible === true,
    );
  }
  if (report.calendar) {
    report.conclusions.calendar_is_authoritative = report.calendar.pulse_responses.some(
      (entry) => entry.all_session_count > 0,
    );
  }
  if (report.factor_availability) {
    report.conclusions.factor_contract_visible =
      report.factor_availability.factor_count > 0 &&
      report.factor_availability.all_contract_fields_present &&
      report.factor_availability.visible_summary.includes("因子可得性");
  }
  if (report.import) {
    report.conclusions.import_run_visible =
      report.import.http_status === 200 && report.import.visible_in_recent_runs === true;
  }
  report.scratch_dir = "<ISOLATED_PATH>";
  const serialized = JSON.stringify(redact(report), null, 2);
  for (const marker of ["/private/tmp", "/tmp/", "/Users/"]) {
    if (serialized.includes(marker)) {
      throw new Error(`evidence still contains path marker ${marker}`);
    }
  }
  if (LOCAL_SESSION_TOKEN && serialized.includes(LOCAL_SESSION_TOKEN)) {
    throw new Error("evidence contains the local session token");
  }
  const file = path.join(OUT_DIR, "browser-acceptance.json");
  fs.writeFileSync(file, serialized);
  console.log(file);
  console.log(JSON.stringify(report.conclusions, null, 2));
}
