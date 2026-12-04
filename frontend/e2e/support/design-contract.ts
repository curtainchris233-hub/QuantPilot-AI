/**
 * 设计布局合同校验 · 共享工具
 *
 * 设计基准的唯一来源是 docs/design/approved/pages.json；本文件不复制任何页面内部实现，
 * 只做三件事：读取合同、在真实浏览器里量取几何/文本/控制台事实、把事实变成可读的断言材料。
 *
 * 约定（与 docs/design/approved/自动化校验说明.md 一致）：
 * - 区域标记：页面区域根节点加 `data-design-region="<中文区域名>"`（pages.json 原文）。
 * - 骨架标记：顶栏 `data-design-shell="topbar"`、侧栏 `data-design-shell="sidebar"`。
 * - 必需区域和公共骨架都要有对应标记；可见文字仅用于报告缺失位置。
 */
import fs from "node:fs";
import path from "node:path";
import type { Page, TestInfo } from "@playwright/test";

/* ============================ 合同与常量 ============================ */

export interface PageContract {
  id: string;
  name: string;
  route_entry: string;
  route_note?: string;
  required_regions: string[];
  desktop_structure?: string;
  reference?: string;
  sha256?: string;
  size?: number[];
}

const SUPPORT_DIR = typeof __dirname === "string" ? __dirname : process.cwd();
const REPO_ROOT = path.resolve(SUPPORT_DIR, "../../..");

export const PAGES_JSON_PATH =
  process.env.DESIGN_CONTRACT_PAGES_JSON || path.join(REPO_ROOT, "docs/design/approved/pages.json");

export const FIXTURES_PATH = path.join(SUPPORT_DIR, "../fixtures/design-api.fixtures.json");

/** 真实后端优先用环境变量切换；默认走确定性测试数据（CI 与本地同一像素前提）。 */
export function isLiveApiMode(): boolean {
  return /^(1|true|live|real)$/i.test(process.env.DESIGN_CONTRACT_LIVE_API || "");
}

export function loadPagesContract(): PageContract[] {
  const raw = fs.readFileSync(PAGES_JSON_PATH, "utf8");
  const parsed = JSON.parse(raw) as { pages?: PageContract[] };
  if (!parsed.pages || !Array.isArray(parsed.pages) || parsed.pages.length === 0) {
    throw new Error(`无法从 ${PAGES_JSON_PATH} 读到 pages 数组；设计合同文件可能被移动或改名。`);
  }
  for (const page of parsed.pages) {
    if (!page.id || !page.route_entry || !Array.isArray(page.required_regions)) {
      throw new Error(`pages.json 中页面 ${JSON.stringify(page.id)} 缺少 id / route_entry / required_regions。`);
    }
  }
  return parsed.pages;
}

/** 布局合同 1. 公共骨架：顶部 56–64px；左侧栏 152–180px。 */
export const SHELL_RANGE = {
  topbarHeight: { min: 56, max: 64 },
  sidebarWidth: { min: 152, max: 180 },
} as const;

/** 布局合同 3. 响应式：四个验收视口。 */
export const VIEWPORTS = [
  { id: "1536x864", width: 1536, height: 864 },
  { id: "1366x768", width: 1366, height: 768 },
  { id: "1024x768", width: 1024, height: 768 },
  { id: "390x844", width: 390, height: 844 },
] as const;

export const THEMES = ["light", "dark"] as const;
export type ThemeName = (typeof THEMES)[number];

/** 布局合同 1. 公共骨架：侧栏恰好八项，顺序即合同顺序。 */
export const EXPECTED_NAV_ITEMS = [
  "投资工作台",
  "选股雷达",
  "K线趋势",
  "投研分析",
  "策略中心",
  "信号中心",
  "模拟交易",
  "系统设置",
] as const;

/** 每条路由应选中的导航项；`null` 表示该路由不归属于任何侧栏项（只要求最多一项选中）。 */
export const NAV_ROUTE_EXPECTATIONS: { route: string; expectedLabel: string | null }[] = [
  { route: "/", expectedLabel: "投资工作台" },
  { route: "/screener", expectedLabel: "选股雷达" },
  { route: "/trend", expectedLabel: "K线趋势" },
  { route: "/predictions?view=report&symbol=NVDA", expectedLabel: "投研分析" },
  { route: "/strategy", expectedLabel: "策略中心" },
  { route: "/signals", expectedLabel: "信号中心" },
  { route: "/trading", expectedLabel: "模拟交易" },
  { route: "/stock/NVDA", expectedLabel: null },
  { route: "/settings", expectedLabel: "系统设置" },
];

/** 侧栏八项之外，aside 里允许出现的非导航动作链接（不参与导航项计数）。 */
const NON_NAV_HREFS = new Set(["/login", "/privacy", "/terms", "/logout"]);

/* ============================ 确定性数据层 ============================ */

type Fixtures = { endpoints: Record<string, unknown> };

let cachedFixtures: Fixtures | null = null;

function readFixtures(): Fixtures {
  if (cachedFixtures) return cachedFixtures;
  const raw = fs.readFileSync(FIXTURES_PATH, "utf8");
  cachedFixtures = JSON.parse(raw) as Fixtures;
  return cachedFixtures;
}

/**
 * 未知接口的兜底响应：只给空数据，页面应呈现真实空状态而不是崩溃。
 * 与 e2e/workstation.e2e.ts 的兜底形状保持一致，避免假数据被当成真实行情。
 */
export const EMPTY_API_ENVELOPE: Record<string, unknown> = {
  available: false,
  ok: false,
  count: 0,
  items: [],
  signals: [],
  strategies: [],
  entries: [],
  groups: [],
  holdings: [],
  positions: [],
  accounts: [],
  orders: [],
  alerts: [],
  events: [],
  articles: [],
  rates: [],
  sectors: [],
  benchmarks: [],
  drivers: [],
  protections: [],
  sources_used: [],
  source_errors: [],
};

/** 按 pathname 找确定性响应；找不到时尝试把末段换成已录制的 NVDA 样例。 */
function resolveFixtureBody(pathname: string): unknown | null {
  const endpoints = readFixtures().endpoints;
  const clean = pathname.replace(/\/+$/, "");
  if (clean in endpoints) return endpoints[clean];
  if (pathname in endpoints) return endpoints[pathname];
  const segments = clean.split("/");
  if (segments.length > 3) {
    const swapped = [...segments.slice(0, -1), "NVDA"].join("/");
    if (swapped in endpoints) return endpoints[swapped];
  }
  return null;
}

/**
 * 安装确定性 API 层：默认拦截全部 /api/** 请求并按录制夹具回放，保证本地与 CI 像素一致。
 * 设置 DESIGN_CONTRACT_LIVE_API=1 时不安装，直接打真实后端（人工核对真实数据时使用）。
 */
export async function installDeterministicApi(page: Page): Promise<void> {
  if (isLiveApiMode()) return;
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;

    // 行情推送是长连接，回放时给一条空流，既不让页面挂住，也不引入随机数据。
    if (pathname.endsWith("/market/stream")) {
      return route.fulfill({
        status: 200,
        headers: { "content-type": "text/event-stream", "cache-control": "no-store" },
        body: "",
      });
    }

    const body = resolveFixtureBody(pathname);
    if (body === null) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(EMPTY_API_ENVELOPE),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
}

/**
 * 固定浏览器偏好：展开侧栏、关闭新手引导条、指定主题、价格不遮罩。
 * 避免不同机器的 localStorage 影响布局与截图。
 */
export async function primeDeterministicPrefs(
  page: Page,
  options: { theme?: ThemeName } = {},
): Promise<void> {
  const theme = options.theme ?? "light";
  await page.addInitScript((value: string) => {
    try {
      window.localStorage.setItem("qp.quickStartDismissed", "1");
      window.localStorage.setItem("qp.sidebarCollapsed", "0");
      window.localStorage.setItem("qp.theme", value);
      window.localStorage.setItem("qp.privacyMask", "0");
      window.localStorage.setItem("qp.marketColors", "cn");
    } catch {
      /* 存储被禁用时保持默认 */
    }
  }, theme);
}

/**
 * Freeze `Date` for screenshot runs so exchange-session badges and relative
 * timestamps do not change between a weekday, a weekend, or a CI run.
 * Timers are left untouched.
 */
export async function freezeDeterministicClock(
  page: Page,
  isoNow = "2026-12-04T04:45:00.000Z",
): Promise<void> {
  const fixed = Date.parse(isoNow);
  if (!Number.isFinite(fixed)) throw new Error(`Invalid deterministic clock: ${isoNow}`);
  await page.addInitScript((fixedNow: number) => {
    const NativeDate = Date;
    class FixedDate extends NativeDate {
      constructor();
      constructor(value: number | string | Date);
      constructor(
        year: number,
        monthIndex: number,
        date?: number,
        hours?: number,
        minutes?: number,
        seconds?: number,
        ms?: number,
      );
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

/* ============================ 页面健康度 ============================ */

const BENIGN_CONSOLE_PATTERNS: RegExp[] = [
  /hydrated but some attributes/i,
  /download the react devtools/i,
  /failed to load resource/i,
  /net::err_/i,
  /favicon/i,
  /resizeobserver loop/i,
  /preloaded using link preload/i,
  /blocked script execution/i,
  /third-party cookie/i,
  /\[fast refresh\]/i,
  /websocket connection/i,
];

const FATAL_CONSOLE_PATTERNS: RegExp[] = [
  /uncaught/i,
  /typeerror/i,
  /is not a function/i,
  /cannot read propert/i,
  /cannot destructure/i,
  /minified react error/i,
  /hydration failed|error while hydrating|text content does not match server-rendered/i,
  /maximum update depth/i,
  /objects are not valid as a react child/i,
  /referenceerror/i,
  /syntaxerror/i,
];

/** 控制台错误的分类：致命 / 已知无害 / 信息。纯函数，便于自检。 */
export function classifyConsoleError(text: string): "fatal" | "benign" | "info" {
  if (FATAL_CONSOLE_PATTERNS.some((re) => re.test(text))) return "fatal";
  if (BENIGN_CONSOLE_PATTERNS.some((re) => re.test(text))) return "benign";
  return "info";
}

/**
 * 开发服务器的瞬时噪音：热更新时旧 HTML 引用了刚被替换的 chunk，
 * 会出现 "Invalid or unexpected token" / ChunkLoadError 这类一次性异常。
 * 只对「全部致命错误都属于这类瞬时噪音」的情况允许重试一次，CI 生产构建不会触发。
 */
const TRANSIENT_NAVIGATION_PATTERNS: RegExp[] = [
  /invalid or unexpected token/i,
  /chunkloaderror/i,
  /loading chunk [\w.-]+ failed/i,
  /failed to fetch dynamically imported module/i,
  /importing a module script failed/i,
];

export function isTransientNavigationError(message: string): boolean {
  return TRANSIENT_NAVIGATION_PATTERNS.some((re) => re.test(message));
}

export function isAllTransientFatal(messages: string[]): boolean {
  return messages.length > 0 && messages.every(isTransientNavigationError);
}

export interface PageHealthWatch {
  fatal: string[];
  benign: string[];
  info: string[];
  http5xx: string[];
  reset(): void;
}

/** 收集页面健康证据：未捕获异常一定致命；控制台错误按已知模式分类。 */
export function watchPageHealth(page: Page): PageHealthWatch {
  const watch: PageHealthWatch = {
    fatal: [],
    benign: [],
    info: [],
    http5xx: [],
    reset() {
      watch.fatal.length = 0;
      watch.benign.length = 0;
      watch.info.length = 0;
      watch.http5xx.length = 0;
    },
  };

  page.on("pageerror", (error) => {
    watch.fatal.push(`未捕获异常：${error.message}`);
  });
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    const kind = classifyConsoleError(text);
    const short = text.replace(/\s+/g, " ").slice(0, 240);
    if (kind === "fatal") watch.fatal.push(`控制台致命错误：${short}`);
    else if (kind === "benign") watch.benign.push(short);
    else watch.info.push(short);
  });
  page.on("response", (response) => {
    if (response.status() >= 500) {
      watch.http5xx.push(`${response.status()} ${response.url()}`);
    }
  });

  return watch;
}

/* ============================ 几何量测 ============================ */

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface OverflowReport {
  scrollWidth: number;
  clientWidth: number;
  overflowPx: number;
  offenders: string[];
}

/** 整页横向溢出：合同要求 documentElement.scrollWidth <= clientWidth + 1。 */
export async function measureHorizontalOverflow(page: Page): Promise<OverflowReport> {
  return page.evaluate(() => {
    const de = document.documentElement;
    const clientWidth = de.clientWidth;
    const scrollWidth = de.scrollWidth;
    const offenders: string[] = [];
    if (scrollWidth > clientWidth + 1) {
      const all = Array.from(document.querySelectorAll<HTMLElement>("body *"));
      for (const el of all) {
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        if (rect.right <= clientWidth + 1) continue;
        const style = getComputedStyle(el);
        if (style.visibility === "hidden" || style.display === "none") continue;
        const cls = (el.getAttribute("class") || "").split(/\s+/).slice(0, 3).join(".");
        const desc = `${el.tagName.toLowerCase()}${cls ? `.${cls}` : ""} 右边界 ${Math.round(rect.right)}px`;
        offenders.push(desc);
        if (offenders.length >= 6) break;
      }
    }
    return { scrollWidth, clientWidth, overflowPx: scrollWidth - clientWidth, offenders };
  });
}

export interface RegionResolution {
  region: string;
  source: "marker" | "text-exact" | "text-contains" | "missing";
  box: Rect | null;
  sample?: string;
}

/**
 * 解析必需区域：优先 data-design-region 标记；没有标记时用可见文本兜底。
 * 兜底只作为过渡期的证据，最终要求补标记（见自动化校验说明.md）。
 */
export async function resolveRequiredRegions(
  page: Page,
  regions: string[],
): Promise<RegionResolution[]> {
  return page.evaluate((regionNames: string[]) => {
    const isVisible = (el: Element): boolean => {
      const rect = el.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) return false;
      const style = getComputedStyle(el);
      if (style.visibility === "hidden" || style.display === "none") return false;
      if (style.opacity && Number(style.opacity) === 0) return false;
      if (el.closest("[aria-hidden='true']")) return false;
      return true;
    };
    const toRect = (el: Element) => {
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height };
    };
    const normalize = (text: string | null | undefined) =>
      (text || "").replace(/[\s\u3000]+/g, "");
    const candidates = Array.from(document.querySelectorAll<HTMLElement>("body *"));

    return regionNames.map((region) => {
      const marker = Array.from(document.querySelectorAll<HTMLElement>("[data-design-region]")).find(
        (el) => (el.getAttribute("data-design-region") || "").trim() === region && isVisible(el),
      );
      if (marker) {
        return { region, source: "marker" as const, box: toRect(marker) };
      }

      const target = normalize(region);
      let exact: { el: HTMLElement; area: number } | null = null;
      let contains: { el: HTMLElement; area: number } | null = null;
      for (const el of candidates) {
        if (el.children.length > 0) continue; // 只看叶子文本节点，避免匹配到整页容器
        if (!isVisible(el)) continue;
        const text = normalize(el.textContent);
        if (!text || !text.includes(target)) continue;
        const rect = el.getBoundingClientRect();
        const area = rect.width * rect.height;
        if (text === target) {
          if (!exact || area < exact.area) exact = { el, area };
        } else if (text.length <= target.length + 12) {
          if (!contains || area < contains.area) contains = { el, area };
        }
      }
      if (exact) {
        return {
          region,
          source: "text-exact" as const,
          box: toRect(exact.el),
          sample: (exact.el.textContent || "").trim().slice(0, 60),
        };
      }
      if (contains) {
        return {
          region,
          source: "text-contains" as const,
          box: toRect(contains.el),
          sample: (contains.el.textContent || "").trim().slice(0, 60),
        };
      }
      return { region, source: "missing" as const, box: null };
    });
  }, regions);
}

/** 页面里是否存在任意 data-design-region 标记（决定该页是否进入严格模式）。 */
export async function countRegionMarkers(page: Page): Promise<number> {
  return page.evaluate(() => document.querySelectorAll("[data-design-region]").length);
}

export interface OverlapFinding {
  a: string;
  b: string;
  overlapWidth: number;
  overlapHeight: number;
}

/** 两两相交检测：只有宽高同时超过 1px 才算重叠（贴边不算）。 */
export function findRegionOverlaps(
  regions: { region: string; box: Rect | null }[],
): OverlapFinding[] {
  const boxes = regions.filter(
    (item): item is { region: string; box: Rect } => item.box !== null && item.box.width > 0 && item.box.height > 0,
  );
  const findings: OverlapFinding[] = [];
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      const a = boxes[i];
      const b = boxes[j];
      const overlapWidth =
        Math.min(a.box.x + a.box.width, b.box.x + b.box.width) - Math.max(a.box.x, b.box.x);
      const overlapHeight =
        Math.min(a.box.y + a.box.height, b.box.y + b.box.height) - Math.max(a.box.y, b.box.y);
      if (overlapWidth > 1 && overlapHeight > 1) {
        findings.push({
          a: a.region,
          b: b.region,
          overlapWidth: Math.round(overlapWidth),
          overlapHeight: Math.round(overlapHeight),
        });
      }
    }
  }
  return findings;
}

export interface ShellMetrics {
  topbar: { hasMarker: boolean; height: number | null; fallbackHeight: number | null };
  sidebar: { hasMarker: boolean; width: number | null; fallbackWidth: number | null };
}

/**
 * 骨架尺寸：合同要求用 data-design-shell 标记读取。
 * 未标记时仍记录 header/aside 实测值，只用于报告，不用于判定。
 */
export async function readShellMetrics(page: Page): Promise<ShellMetrics> {
  return page.evaluate(() => {
    const pick = (selector: string): HTMLElement | null => {
      const nodes = Array.from(document.querySelectorAll<HTMLElement>(selector));
      return nodes.find((el) => el.getBoundingClientRect().width > 0) || null;
    };
    const topbarMarker = document.querySelector<HTMLElement>('[data-design-shell="topbar"]');
    const sidebarMarker = document.querySelector<HTMLElement>('[data-design-shell="sidebar"]');
    const headerFallback = pick("header");
    const asideFallback = pick('aside[aria-label="侧边栏"]');
    return {
      topbar: {
        hasMarker: Boolean(topbarMarker),
        height: topbarMarker ? Math.round(topbarMarker.getBoundingClientRect().height) : null,
        fallbackHeight: headerFallback ? Math.round(headerFallback.getBoundingClientRect().height) : null,
      },
      sidebar: {
        hasMarker: Boolean(sidebarMarker),
        width: sidebarMarker ? Math.round(sidebarMarker.getBoundingClientRect().width) : null,
        fallbackWidth: asideFallback ? Math.round(asideFallback.getBoundingClientRect().width) : null,
      },
    };
  });
}

/* ============================ 导航一致性 ============================ */

export interface NavItem {
  href: string;
  label: string;
  current: string | null;
}

export interface NavSnapshot {
  items: NavItem[];
  /** 侧栏里出现的非导航动作链接（登录、条款等），用于排除误判。 */
  extras: string[];
}

/**
 * 文案归一：去掉全角/半角空白，让「K 线趋势」与「K线趋势」等价；
 * 同时去掉尾部纯数字徽标（如「K线趋势1」里的未读计数），徽标不算文案。
 */
export function normalizeLabel(text: string | null | undefined): string {
  return (text || "").replace(/[\s\u3000]+/g, "").replace(/\d+$/, "").trim();
}

export function compareNavLabels(actual: string[]): {
  missing: string[];
  extra: string[];
  orderMismatch: boolean;
} {
  const expected = EXPECTED_NAV_ITEMS.map(normalizeLabel);
  const normalizedActual = actual.map(normalizeLabel);
  const missing = expected.filter((label) => !normalizedActual.includes(label));
  const extra = normalizedActual.filter((label) => !expected.includes(label));
  const orderMismatch =
    missing.length === 0 &&
    extra.length === 0 &&
    expected.some((label, index) => normalizedActual[index] !== label);
  return { missing, extra, orderMismatch };
}

/** 读取侧栏导航：必须在带侧栏的桌面视口调用。 */
export async function readSidebarNav(page: Page): Promise<NavSnapshot> {
  return page.evaluate(() => {
    const normalize = (text: string | null | undefined) =>
      (text || "").replace(/[\s\u3000]+/g, "").trim();
    const aside = document.querySelector('aside[aria-label="侧边栏"]');
    const nav = document.querySelector('nav[aria-label="主导航"]');
    const scope: ParentNode = nav || aside || document.body;
    const anchors = Array.from(scope.querySelectorAll<HTMLAnchorElement>("a[href]"));

    const items: { href: string; label: string; current: string | null }[] = [];
    const seen = new Set<string>();
    for (const anchor of anchors) {
      const href = anchor.getAttribute("href") || "";
      if (!href || href.startsWith("http") || href.startsWith("#")) continue;
      const label = normalize(anchor.textContent);
      if (!label) continue;
      const key = href.split("?")[0];
      if (seen.has(key)) continue;
      const rect = anchor.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) continue;
      seen.add(key);
      items.push({ href, label, current: anchor.getAttribute("aria-current") });
    }

    // 系统设置可能是 aside 底部工具项而不是主导航项，单独补进来（按 aria-current 与 href 识别）。
    if (aside && !items.some((item) => item.href.split("?")[0] === "/settings")) {
      const settingsAnchor = aside.querySelector<HTMLAnchorElement>('a[href="/settings"]');
      if (settingsAnchor && settingsAnchor.getBoundingClientRect().width > 0) {
        items.push({
          href: "/settings",
          label: normalize(settingsAnchor.textContent),
          current: settingsAnchor.getAttribute("aria-current"),
        });
      }
    }

    const extras = aside
      ? Array.from(aside.querySelectorAll<HTMLAnchorElement>("a[href]"))
          .map((a) => a.getAttribute("href") || "")
          .filter((href) => href && !items.some((item) => item.href === href))
      : [];

    return { items, extras };
  });
}

/** 侧栏里除导航项外的动作链接（记录用，不算违规）。 */
export const ALLOWED_SIDEBAR_EXTRA_HREFS = NON_NAV_HREFS;

/* ============================ 断言材料 ============================ */

/** 把「待补标记清单」挂到测试报告上，保证缺口永远不会被静默吞掉。 */
export function attachGapChecklist(testInfo: TestInfo, title: string, gaps: string[]): void {
  testInfo.annotations.push({
    type: "待补标记",
    description: `${title}：${gaps.length > 0 ? gaps.join("、") : "无"}`,
  });
}

export function describeOverlap(findings: OverlapFinding[]): string {
  return findings
    .map(
      (item) =>
        `「${item.a}」与「${item.b}」重叠 ${item.overlapWidth}×${item.overlapHeight}px`,
    )
    .join("；");
}

/** 生成「怎么修」的人话提示，直接进失败信息。 */
export function fixHintForRegion(region: string): string {
  return `为该区域根节点补 data-design-region="${region}"（区域名必须与 pages.json 完全一致），或让区域标题出现且可见。`;
}
