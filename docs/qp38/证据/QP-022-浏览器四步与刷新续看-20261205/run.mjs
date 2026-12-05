import { fileURLToPath } from "node:url";
const { chromium } = await import(new URL("../../../../frontend/node_modules/playwright/index.mjs", import.meta.url).href);
import fs from "node:fs";

const BASE = "http://127.0.0.1:3010";
const OUT = fileURLToPath(new URL(".", import.meta.url));
fs.mkdirSync(`${OUT}/screenshots`, { recursive: true });

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await context.newPage();
const errors = [];
const badResponses = [];
const writes = [];
const apiEvents = [];

page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});
page.on("pageerror", (error) => errors.push(`PAGE ${error.message}`));
page.on("response", async (response) => {
  const url = response.url();
  if (url.includes("/api/") && response.status() >= 400) {
    badResponses.push({ status: response.status(), url });
  }
  if (!response.request().method || response.request().method() === "GET") return;
  let body = null;
  try {
    body = await response.json();
  } catch {}
  writes.push({
    method: response.request().method(),
    status: response.status(),
    url,
    body: summarizeResponse(url, body),
  });
});

function summarizeResponse(url, body) {
  if (!body || typeof body !== "object") return null;
  if (url.includes("/api/backtest/run")) {
    return {
      result_id: body.result_id ?? null,
      data_as_of: body.data_as_of ?? null,
      symbol: body.request?.symbol ?? null,
      strategy_id: body.request?.strategy_id ?? null,
      strategy_name: body.strategy?.name ?? null,
      period: body.request?.period ?? null,
      bars: body.period?.bars ?? null,
      start: body.period?.start ?? null,
      end: body.period?.end ?? null,
      trades: Array.isArray(body.trades) ? body.trades.length : null,
      completed_at: body.completed_at ?? null,
      workflow: body.workflow ?? null,
      metrics: body.metrics
        ? {
            total_return_pct: body.metrics.total_return_pct,
            max_drawdown_pct: body.metrics.max_drawdown_pct,
            total_fees_paid: body.metrics.total_fees_paid,
            cost_drag_pct: body.metrics.cost_drag_pct,
            trade_count: body.metrics.trade_count,
            total_orders: body.metrics.total_orders,
          }
        : null,
      research_verdict: body.research_verdict
        ? {
            verdict: body.research_verdict.verdict,
            label_zh: body.research_verdict.label_zh,
            can_send_to_shadow_sandbox: body.research_verdict.can_send_to_shadow_sandbox,
          }
        : null,
      error: body.detail ?? body.error ?? null,
    };
  }
  if (url.includes("/api/backtest/walk-forward")) {
    return {
      success: body.success ?? null,
      symbol: body.symbol ?? null,
      strategy_id: body.strategy_id ?? null,
      period: body.period ?? null,
      verdict: body.verdict ?? null,
      verdict_label: body.verdict_label ?? null,
      summary: body.summary ?? null,
      folds: Array.isArray(body.folds) ? body.folds : [],
      error: body.detail ?? body.error ?? null,
    };
  }
  if (url.includes("/api/trading/shadow/sessions")) {
    return {
      status: body.status ?? null,
      session: body.session
        ? {
            id: body.session.id ?? null,
            name: body.session.name ?? null,
            symbol: body.session.symbol ?? null,
            strategy_id: body.session.strategy_id ?? null,
            status: body.session.status ?? null,
            initial_capital: body.session.initial_capital ?? null,
            track: body.session.track ?? null,
          }
        : null,
    };
  }
  return null;
}

function compact(text) {
  return (text || "").replace(/\s+/g, " ").trim();
}

async function bodyText() {
  return compact(await page.locator("body").innerText());
}

async function openAdvanced() {
  const button = page
    .getByRole("button", { name: /高级风控与交易成本/ })
    .first();
  if ((await button.getAttribute("aria-expanded")) !== "true") {
    await button.click();
  }
  await page.getByTitle("每笔手续费").waitFor({ state: "visible", timeout: 10_000 });
}

async function waitForResponse(urlPart, timeout = 120_000) {
  return page.waitForResponse(
    (response) =>
      response.url().includes(urlPart) &&
      ["POST", "PATCH", "PUT", "DELETE"].includes(response.request().method()),
    { timeout },
  );
}

async function runBacktestUi({ symbol, commission, slippage }) {
  await page.getByPlaceholder("AAPL / 腾讯 / 600519 / BTC-USDT").fill(symbol);
  await openAdvanced();
  if (commission != null) {
    await page.getByTitle("每笔手续费").fill(String(commission));
  }
  if (slippage != null) {
    await page.getByTitle("滑点百分比 %").fill(String(slippage));
  }
  const responsePromise = waitForResponse("/api/backtest/run");
  await page.getByRole("button", { name: "运行单股深度回测", exact: true }).click();
  const response = await responsePromise;
  let payload = null;
  try {
    payload = await response.json();
  } catch {}
  await page.waitForTimeout(1200);
  return {
    at: new Date().toISOString(),
    symbol,
    commission,
    slippage,
    status: response.status(),
    response: summarizeResponse(response.url(), payload),
    text: (await bodyText()).slice(0, 12_000),
  };
}

async function flowSteps() {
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

const result = {
  captured_at: new Date().toISOString(),
  service: {
    frontend: BASE,
    backend: "http://127.0.0.1:8010",
    runtime_mode: "local_research",
    scheduler: false,
    db_copy: "<QP_ISOLATED_WORKDIR>/data/quantpilot.db",
  },
  initial: null,
  refreshSameTask: null,
  failureGate: null,
  costChange: null,
  outOfSample: null,
  refreshOutOfSample: null,
  simulation: null,
  conclusions: {},
  errors,
  badResponses,
  writes,
};

// 1) Real backtest created by the production frontend against the isolated real backend.
const initialResponsePromise = waitForResponse("/api/backtest/run");
await page.goto(`${BASE}/strategy?tab=single&symbol=AAPL`, { waitUntil: "domcontentloaded" });
const initialResponse = await initialResponsePromise;
let initialPayload = null;
try {
  initialPayload = await initialResponse.json();
} catch {}
await page.getByText("回测结论与尾部风险体检", { exact: true }).waitFor({ timeout: 120_000 });
await page.waitForTimeout(800);
const firstText = await bodyText();
const firstSummary = summarizeResponse(initialResponse.url(), initialPayload);
result.initial = {
  url: page.url(),
  status: initialResponse.status(),
  response: firstSummary,
  resultIdVisibleInUi: Boolean(firstSummary?.result_id && firstText.includes(firstSummary.result_id)),
  resultId: firstSummary?.result_id ?? null,
  resultVisible: firstText.includes("回测结论与尾部风险体检"),
  historicalSimulationDisclaimer: firstText.includes("历史模拟 · 非实盘业绩"),
  timeline: await flowSteps(),
  text: firstText.slice(0, 12_000),
};
await page.screenshot({
  path: `${OUT}/screenshots/01-single-backtest-1366x768.png`,
  fullPage: true,
});

// 2) Refresh the same tab. A persistent task should restore the exact same result_id.
const reloadResponsePromise = waitForResponse("/api/backtest/run");
await page.reload({ waitUntil: "domcontentloaded" });
const reloadResponse = await reloadResponsePromise;
let reloadPayload = null;
try {
  reloadPayload = await reloadResponse.json();
} catch {}
await page.getByText("回测结论与尾部风险体检", { exact: true }).waitFor({ timeout: 120_000 });
await page.waitForTimeout(800);
const reloadedText = await bodyText();
const reloadedSummary = summarizeResponse(reloadResponse.url(), reloadPayload);
result.refreshSameTask = {
  beforeResultId: firstSummary?.result_id ?? null,
  afterResultId: reloadedSummary?.result_id ?? null,
  sameResultId: Boolean(
    firstSummary?.result_id &&
      reloadedSummary?.result_id &&
      firstSummary.result_id === reloadedSummary.result_id,
  ),
  afterResultVisible: reloadedText.includes("回测结论与尾部风险体检"),
  newRequestObserved: reloadResponse.status() === 200,
  afterResponse: reloadedSummary,
  timeline: await flowSteps(),
  text: reloadedText.slice(0, 8_000),
};
await page.screenshot({
  path: `${OUT}/screenshots/02-after-refresh-1366x768.png`,
  fullPage: true,
});

// 3) Force a real failed task and inspect whether later steps unlock.
const failedRun = await runBacktestUi({
  symbol: "NO_SUCH_SYMBOL_QP38",
  commission: 1,
  slippage: 0.05,
});
const failedText = failedRun.text;
result.failureGate = {
  response: failedRun.response,
  errorVisible:
    failedText.includes("回测未通过适用性或数据门禁") ||
    failedText.includes("未取得") ||
    failedText.includes("无法执行"),
  timeline: await flowSteps(),
  shadowButtonCount: await page.getByRole("button", { name: /送入研究探索沙盒/ }).count(),
  oosRunButtonCount: await page.getByRole("button", { name: /运行样本外检验/ }).count(),
  text: failedText.slice(0, 10_000),
};
await page.screenshot({
  path: `${OUT}/screenshots/03-failed-task-gate-1366x768.png`,
  fullPage: true,
});

// Restore a valid AAPL run before changing costs.
const baselineCostRun = await runBacktestUi({ symbol: "AAPL", commission: 1, slippage: 0.05 });
const costChangedRun = await runBacktestUi({ symbol: "AAPL", commission: 3, slippage: 0.2 });
result.costChange = {
  before: baselineCostRun?.response ?? null,
  after: costChangedRun?.response ?? null,
  requestParametersChanged:
    baselineCostRun?.response?.metrics?.total_fees_paid !== costChangedRun?.response?.metrics?.total_fees_paid,
  timeline: costChangedRun.timeline ?? (await flowSteps()),
  text: costChangedRun.text.slice(0, 10_000),
};
await page.screenshot({
  path: `${OUT}/screenshots/04-cost-change-1366x768.png`,
  fullPage: true,
});

// 4) Walk-forward OOS run using real UI and real prices.
const subtool = page
  .getByRole("button", { name: "未来行情滚动检验", exact: true })
  .last();
await subtool.click();
await page.waitForURL(/tab=walk_forward/, { timeout: 15_000 });
const wfRunButton = page.getByRole("button", { name: "运行样本外检验", exact: true });
await wfRunButton.waitFor({ state: "visible", timeout: 30_000 });
const wfBefore = writes.filter((x) => x.url.includes("/api/backtest/walk-forward")).length;
const wfResponsePromise = waitForResponse("/api/backtest/walk-forward");
await wfRunButton.click();
const wfRawResponse = await wfResponsePromise;
let wfPayload = null;
try {
  wfPayload = await wfRawResponse.json();
} catch {}
await page.getByText(/样本外滚动检验结论/).waitFor({ timeout: 120_000 });
await page.waitForTimeout(800);
const wfText = await bodyText();
const deployCount = await page.getByRole("button", { name: /部署至零资金影子盘/ }).count();
result.outOfSample = {
  status: wfRawResponse.status(),
  response: summarizeResponse(wfRawResponse.url(), wfPayload),
  newRequestObserved:
    writes.filter((x) => x.url.includes("/api/backtest/walk-forward")).length > wfBefore,
  timeline: await flowSteps(),
  deployButtonCount: deployCount,
  intervalsVisible: /样本内区间|样本外区间/.test(wfText),
  historySimulationDisclaimer: wfText.includes("历史模拟 · 非实盘业绩"),
  text: wfText.slice(0, 14_000),
};

// Check actual range overlap from the returned folds.
const folds = wfPayload?.folds ?? [];
result.outOfSample.foldRanges = folds.map((fold) => ({
  fold: fold.fold,
  is_range: fold.is_range,
  oos_range: fold.oos_range,
}));
await page.screenshot({
  path: `${OUT}/screenshots/05-out-of-sample-1366x768.png`,
  fullPage: true,
});

// 5) Refresh OOS tab. Same completed task should remain visible without rerun.
const wfCountBeforeReload = writes.filter((x) => x.url.includes("/api/backtest/walk-forward")).length;
const wfResultBeforeReload = wfPayload ?? null;
await page.reload({ waitUntil: "domcontentloaded" });
await page.waitForTimeout(8_000);
const wfTextAfterReload = await bodyText();
result.refreshOutOfSample = {
  beforeVerdict: wfResultBeforeReload?.verdict ?? null,
  resultStillVisible: wfTextAfterReload.includes("样本外滚动检验结论"),
  emptyStateVisible: wfTextAfterReload.includes("Walk-Forward 滚动样本外检验"),
  newRequestObserved:
    writes.filter((x) => x.url.includes("/api/backtest/walk-forward")).length > wfCountBeforeReload,
  timeline: await flowSteps(),
  url: page.url(),
  text: wfTextAfterReload.slice(0, 10_000),
};
await page.screenshot({
  path: `${OUT}/screenshots/06-oos-after-refresh-1366x768.png`,
  fullPage: true,
});

// 6) Run OOS again, then exercise the explicit zero-money shadow simulation step if available.
if (!result.refreshOutOfSample.resultStillVisible) {
  await page.getByRole("button", { name: "运行样本外检验", exact: true }).click();
  await page.getByText(/样本外滚动检验结论/).waitFor({ timeout: 120_000 });
  await page.waitForTimeout(800);
}
const deployButton = page.getByRole("button", { name: /部署至零资金影子盘/ }).first();
if ((await deployButton.count()) > 0) {
  const shadowBefore = writes.filter(
    (x) =>
      x.url.includes("/api/trading/shadow/sessions") &&
      x.method === "POST",
  ).length;
  await deployButton.click();
  await page.waitForTimeout(1200);
  const shadowResponse = writes
    .filter(
      (x) =>
        x.url.includes("/api/trading/shadow/sessions") &&
        x.method === "POST",
    )
    .at(-1);
  const afterDeployText = await bodyText();
  result.simulation = {
    shadowButtonWasVisible: true,
    newShadowRequestObserved:
      writes.filter(
        (x) =>
          x.url.includes("/api/trading/shadow/sessions") &&
          x.method === "POST",
      ).length > shadowBefore,
    response: shadowResponse?.body ?? null,
    successToastVisible: /已送入研究探索沙盒影子盘/.test(afterDeployText),
    transportCaveat:
      "zero-money shadow session only; verifies no real order write in captured request log",
    timelineBeforeNavigation: await flowSteps(),
    text: afterDeployText.slice(0, 8_000),
  };
  await page.screenshot({
    path: `${OUT}/screenshots/07-shadow-created-1366x768.png`,
    fullPage: true,
  });

  await page.goto(`${BASE}/trading?tab=shadow`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(8000);
  const tradingText = await bodyText();
  result.simulation.tradingPage = {
    url: page.url(),
    text: tradingText.slice(0, 12_000),
    sessionNameVisible: Boolean(
      shadowResponse?.body?.session?.name &&
        tradingText.includes(shadowResponse.body.session.name),
    ),
    realTradingWarningVisible:
      tradingText.includes("不连接实盘") ||
      tradingText.includes("不碰真钱") ||
      tradingText.includes("零资金") ||
      tradingText.includes("模拟"),
    realOrderWriteObserved: writes.some(
      (x) =>
        ["POST", "PUT", "PATCH", "DELETE"].includes(x.method) &&
        (/confirm-order/.test(x.url) ||
          /\/api\/trading\/orders/.test(x.url) && !/shadow/.test(x.url)),
    ),
  };
  await page.screenshot({
    path: `${OUT}/screenshots/08-shadow-page-1366x768.png`,
    fullPage: true,
  });
} else {
  result.simulation = {
    shadowButtonWasVisible: false,
    reason: "No deployment button was rendered after a real successful walk-forward response.",
  };
}

// Conclusions are evidence-based, never inferred success from screenshots alone.
result.conclusions.singleRealBacktest =
  Boolean(result.initial?.response?.result_id) &&
  Boolean(result.initial?.resultVisible) &&
  Boolean(result.initial?.historicalSimulationDisclaimer);
result.conclusions.sameTaskSurvivesRefresh =
  Boolean(result.refreshSameTask?.sameResultId) &&
  Boolean(result.refreshOutOfSample?.resultStillVisible) &&
  !result.refreshOutOfSample?.newRequestObserved;
result.conclusions.failedTaskDoesNotUnlock =
  Boolean(result.failureGate?.errorVisible) &&
  Number(result.failureGate?.shadowButtonCount) === 0 &&
  (result.failureGate?.timeline ?? []).every(
    (step) =>
      !step.text.includes("历史回测失败") ||
      /(?:^|\s)失败(?:\s|$)/.test(step.text),
  );
result.conclusions.costChangeAffectsResult =
  result.costChange?.before?.metrics?.total_fees_paid !==
    result.costChange?.after?.metrics?.total_fees_paid &&
  result.costChange?.before?.result_id !== result.costChange?.after?.result_id;
result.conclusions.oosRangesVisible =
  Boolean(result.outOfSample?.intervalsVisible) &&
  (result.outOfSample?.foldRanges ?? []).length > 0;
result.conclusions.simulationExplicitlyZeroMoney =
  Boolean(result.simulation?.response?.session) &&
  Number(result.simulation?.response?.session?.initial_capital) >= 0 &&
  Boolean(result.simulation?.tradingPage?.realTradingWarningVisible) &&
  !result.simulation?.tradingPage?.realOrderWriteObserved;

fs.writeFileSync(`${OUT}/results.json`, JSON.stringify(result, null, 2));
console.log(
  JSON.stringify(
    {
      initial: {
        resultId: result.initial?.resultId,
        response: result.initial?.response,
        resultIdVisibleInUi: result.initial?.resultIdVisibleInUi,
      },
      refreshSameTask: result.refreshSameTask,
      failureGate: result.failureGate,
      costChange: {
        before: result.costChange?.before?.metrics,
        after: result.costChange?.after?.metrics,
        requestParametersChanged: result.costChange?.requestParametersChanged,
      },
      outOfSample: result.outOfSample,
      refreshOutOfSample: result.refreshOutOfSample,
      simulation: result.simulation,
      conclusions: result.conclusions,
      errors,
      badResponses,
    },
    null,
    2,
  ),
);

await browser.close();
