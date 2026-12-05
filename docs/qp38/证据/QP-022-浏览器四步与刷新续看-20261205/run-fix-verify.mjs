import { chromium } from "../../../../frontend/node_modules/playwright/index.mjs";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const BASE = (
  process.env.QP022_FRONTEND_URL || "http://127.0.0.1:3010"
).replace(/\/+$/, "");
const BACKEND = (
  process.env.QP022_BACKEND_URL ||
  process.env.BACKEND_URL ||
  "http://127.0.0.1:8010"
).replace(/\/+$/, "");
const LOCAL_SESSION_TOKEN = process.env.LOCAL_SESSION_TOKEN || "";
const ISOLATED_DB = "<ISOLATED_DB>";
const EVIDENCE = path.dirname(fileURLToPath(import.meta.url));
const OUT = fs.mkdtempSync(path.join(os.tmpdir(), "qp38-qp022-fix-"));
fs.mkdirSync(`${OUT}/screenshots`, { recursive: true });

function compact(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}

async function steps(page) {
  return page.locator('section[aria-label="验证流程"] li').evaluateAll((items) =>
    items.map((item) => {
      const button = item.querySelector("button");
      return {
        text: (item.textContent || "").replace(/\s+/g, " ").trim(),
        title: button?.getAttribute("title") || null,
        disabled: button ? button.disabled : null,
      };
    }),
  );
}

function stepNamed(items, label) {
  const item = items.find((entry) => entry.text.startsWith(label));
  if (!item) throw new Error(`Missing validation step: ${label}`);
  return item;
}

function redactEvidence(value) {
  if (typeof value === "string") {
    let redacted = value;
    if (LOCAL_SESSION_TOKEN) {
      redacted = redacted.split(LOCAL_SESSION_TOKEN).join("<REDACTED>");
    }
    return redacted
      .replace(/\/private\/tmp\/[^\s"'<>]*/g, "<ISOLATED_PATH>")
      .replace(/\/tmp\/[^\s"'<>]*/g, "<ISOLATED_PATH>")
      .replace(/\/Users\/[^\s"'<>]*/g, "<PRIVATE_PATH>");
  }
  if (Array.isArray(value)) return value.map(redactEvidence);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([key, entry]) => [key, redactEvidence(entry)]),
    );
  }
  return value;
}

async function assertEnvironment() {
  const pageResponse = await fetch(
    `${BASE}/strategy?tab=single&symbol=AAPL`,
  );
  if (!pageResponse.ok) {
    throw new Error(
      `Frontend preflight failed: ${pageResponse.status} ${pageResponse.statusText}`,
    );
  }
  const sessionResponse = await fetch(`${BASE}/api/session`);
  if (!sessionResponse.ok) {
    throw new Error(
      `Frontend session preflight failed: ${sessionResponse.status} ${sessionResponse.statusText}`,
    );
  }
  const session = await sessionResponse.json();
  if (
    session.runtime_mode !== "local_research" ||
    session.role !== "local_owner" ||
    session.can_mutate_local_research !== true
  ) {
    throw new Error(
      `Frontend is not attached to the isolated local backend: runtime=${session.runtime_mode ?? "unknown"}, role=${session.role ?? "unknown"}`,
    );
  }
  const healthResponse = await fetch(`${BACKEND}/healthz`);
  if (!healthResponse.ok) {
    throw new Error(
      `Backend preflight failed: ${healthResponse.status} ${healthResponse.statusText}`,
    );
  }
  const health = await healthResponse.json();
  if (health.status !== "HEALTHY") {
    throw new Error(`Backend is not healthy: ${health.status ?? "unknown"}`);
  }
  return { runtime_mode: session.runtime_mode, role: session.role };
}

const environment = await assertEnvironment();

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await context.newPage();
const errors = [];
const writes = [];
let backtestRequests = 0;
let walkForwardRequests = 0;

page.on("pageerror", (error) => errors.push(`PAGE ${error.message}`));
page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});
page.on("request", (request) => {
  const url = request.url();
  if (request.method() !== "POST") return;
  if (url.includes("/api/backtest/run")) backtestRequests += 1;
  if (url.includes("/api/backtest/walk-forward")) walkForwardRequests += 1;
  writes.push(url);
});

const result = {
  captured_at: new Date().toISOString(),
  frontend: BASE,
  backend: BACKEND,
  environment,
  isolated_db: ISOLATED_DB,
  initial: null,
  refresh: null,
  warningGate: null,
  warningRefresh: null,
  failedGate: null,
  errors,
};

try {
  const firstResponse = page.waitForResponse(
    (response) =>
      response.url().includes("/api/backtest/run") &&
      response.request().method() === "POST",
    { timeout: 120_000 },
  );
  await page.goto(`${BASE}/strategy?tab=single&symbol=AAPL`, {
    waitUntil: "domcontentloaded",
  });
  const firstRaw = await firstResponse;
  const firstPayload = await firstRaw.json();
  const resultId = firstPayload?.result_id;
  if (!resultId) throw new Error("Backtest response did not contain result_id");
  await page.getByText("回测结论与尾部风险体检", { exact: true }).waitFor({
    timeout: 120_000,
  });
  await page.locator(`span[title="${resultId}"]`).waitFor({ timeout: 15_000 });
  const initialText = compact(await page.locator("body").innerText());
  const initialSteps = await steps(page);
  if (stepNamed(initialSteps, "样本外验证").disabled) {
    throw new Error("Successful backtest did not unlock out-of-sample validation");
  }
  if (!stepNamed(initialSteps, "模拟交易").disabled) {
    throw new Error("Paper trading must remain locked before out-of-sample validation");
  }
  result.initial = {
    result_id: resultId,
    data_as_of: firstPayload?.data_as_of ?? null,
    result_id_visible: initialText.includes(resultId.slice(0, 13)),
    data_as_of_visible: Boolean(
      firstPayload?.data_as_of && initialText.includes(firstPayload.data_as_of),
    ),
    backtest_requests: backtestRequests,
    steps: initialSteps,
  };
  await page.screenshot({
    path: `${OUT}/screenshots/01-backtest-result-id-1366x768.png`,
    fullPage: true,
  });

  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByText("回测结论与尾部风险体检", { exact: true }).waitFor({
    timeout: 30_000,
  });
  await page.locator(`span[title="${resultId}"]`).waitFor({ timeout: 15_000 });
  await page.waitForTimeout(1_500);
  const refreshText = compact(await page.locator("body").innerText());
  result.refresh = {
    same_result_id: refreshText.includes(resultId.slice(0, 13)),
    backtest_requests: backtestRequests,
    no_rerun: backtestRequests === 1,
    steps: await steps(page),
  };
  if (backtestRequests !== 1) {
    throw new Error(`Refresh reran the backtest ${backtestRequests} times`);
  }
  await page.screenshot({
    path: `${OUT}/screenshots/02-refresh-same-task-1366x768.png`,
    fullPage: true,
  });

  const oosButton = page
    .locator('section[aria-label="验证流程"] li')
    .filter({ has: page.locator('button[title^="样本外验证"]') })
    .locator("button");
  await oosButton.click();
  await page.waitForURL(/tab=walk_forward/, { timeout: 15_000 });
  const walkResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/backtest/walk-forward") &&
      response.request().method() === "POST",
    { timeout: 120_000 },
  );
  await page.getByRole("button", { name: "运行样本外检验", exact: true }).click();
  const walkRaw = await walkResponsePromise;
  const walkPayload = await walkRaw.json();
  await page.getByText(/样本外滚动检验结论/).waitFor({ timeout: 120_000 });
  await page.waitForTimeout(800);
  const warningSteps = await steps(page);
  const blockedDeploy = page.getByRole("button", {
    name: /样本外未通过，禁止部署/,
  });
  if ((await blockedDeploy.count()) !== 1) {
    throw new Error("Walk-forward warning did not show a blocked deployment control");
  }
  if (!(await blockedDeploy.isDisabled())) {
    throw new Error("Walk-forward warning deployment control is still enabled");
  }
  if (!stepNamed(warningSteps, "样本外验证").text.includes("未通过")) {
    throw new Error("Walk-forward warning was not marked as failed");
  }
  if (!stepNamed(warningSteps, "模拟交易").disabled) {
    throw new Error("Walk-forward warning still unlocked paper trading");
  }
  result.warningGate = {
    verdict: walkPayload?.verdict ?? null,
    walk_forward_requests: walkForwardRequests,
    deploy_control_disabled: await blockedDeploy.isDisabled(),
    steps: warningSteps,
  };
  await page.screenshot({
    path: `${OUT}/screenshots/03-warning-gate-1366x768.png`,
    fullPage: true,
  });

  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByText(/样本外滚动检验结论/).waitFor({ timeout: 30_000 });
  await page.waitForTimeout(1_500);
  const warningRefreshSteps = await steps(page);
  result.warningRefresh = {
    result_visible: true,
    walk_forward_requests: walkForwardRequests,
    no_rerun: walkForwardRequests === 1,
    steps: warningRefreshSteps,
  };
  if (walkForwardRequests !== 1) {
    throw new Error("Refreshing the OOS tab reran the walk-forward job");
  }
  await page.screenshot({
    path: `${OUT}/screenshots/04-refresh-oos-same-task-1366x768.png`,
    fullPage: true,
  });

  await page.getByRole("button", { name: "单股深度回测", exact: true }).click();
  await page.waitForURL(/tab=single/, { timeout: 15_000 });
  await page.getByPlaceholder("AAPL / 腾讯 / 600519 / BTC-USDT").fill("NO_SUCH_SYMBOL_QP38");
  const failedResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/backtest/run") &&
      response.request().method() === "POST",
    { timeout: 120_000 },
  );
  await page.getByRole("button", { name: "运行单股深度回测", exact: true }).click();
  const failedRaw = await failedResponsePromise;
  await page.getByText("回测未通过适用性或数据门禁", { exact: true }).waitFor({
    timeout: 30_000,
  });
  await page.waitForTimeout(500);
  const failedSteps = await steps(page);
  if (!stepNamed(failedSteps, "样本外验证").disabled) {
    throw new Error("Failed backtest unlocked out-of-sample validation");
  }
  if (!stepNamed(failedSteps, "模拟交易").disabled) {
    throw new Error("Failed backtest unlocked paper trading");
  }
  result.failedGate = {
    status: failedRaw.status(),
    steps: failedSteps,
    backtest_requests: backtestRequests,
  };
  await page.screenshot({
    path: `${OUT}/screenshots/05-failed-task-locked-1366x768.png`,
    fullPage: true,
  });

  result.conclusions = {
    refresh_same_task: result.refresh.no_rerun && result.refresh.same_result_id,
    warning_cannot_unlock_paper:
      result.warningGate.steps[3].disabled === true,
    warning_deployment_blocked: result.warningGate.deploy_control_disabled,
    failed_backtest_cannot_unlock_next:
      result.failedGate.steps[2].disabled === true &&
      result.failedGate.steps[3].disabled === true,
  };
  if (!Object.values(result.conclusions).every(Boolean)) {
    throw new Error("One or more QP-022 repair assertions failed");
  }
} catch (error) {
  result.failure = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  throw error;
} finally {
  await browser.close();
  const serialized = JSON.stringify(redactEvidence(result), null, 2);
  for (const forbidden of ["/private/tmp", "/tmp", "/Users"]) {
    if (serialized.includes(forbidden)) {
      throw new Error(`Evidence still contains forbidden path marker: ${forbidden}`);
    }
  }
  if (LOCAL_SESSION_TOKEN && serialized.includes(LOCAL_SESSION_TOKEN)) {
    throw new Error("Evidence contains the local session token");
  }
  fs.writeFileSync(`${OUT}/fix-verification-results.json`, serialized);
  fs.writeFileSync(
    `${EVIDENCE}/fix-verification-results.json`,
    serialized,
  );
  for (const name of fs.readdirSync(`${OUT}/screenshots`)) {
    fs.copyFileSync(
      `${OUT}/screenshots/${name}`,
      `${EVIDENCE}/screenshots/${name}`,
    );
  }
}
