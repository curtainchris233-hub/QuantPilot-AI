/**
 * 视觉回归 · 动态内容抑制
 *
 * 目标：让「真实实现」的布局成为像素基线，同时不把随时会变的行情数值、时间、走势图算进差异。
 *
 * 铁律（与 docs/design/approved/自动化校验说明.md 一致）：
 * - 只允许隐藏动态内容，禁止隐藏布局：一律用 `visibility: hidden`（占位尺寸保留），
 *   不用 `display: none` 抹掉结构；唯一例外是开发态浮层（不属于产品界面）。
 * - 设计概念图永远不能作为像素基线；基线只能来自已批准的真实实现截图。
 */
import type { Page } from "@playwright/test";

/** 数字、日期、时间、相对时间等易变文本的判定规则。 */
const VOLATILE_TEXT_PATTERNS: RegExp[] = [
  /^[¥$€]?\s?[-+−]?[\d,]*\.?\d+([eE][-+]?\d+)?\s?(%|‰|bp|BP|倍|万|亿|万亿|USD|CNY|HKD|美元|人民币|元|股|手|天|日|分钟|小时|秒|年|月|周)?$/,
  /^[-+−]?[\d,]*\.?\d+$/,
  // 比例类计数，例如「11 / 100」
  /^[\d,]*\.?\d+\s*\/\s*[\d,]*\.?\d+$/,
  /^\d{4}[-/.]\d{1,2}([-/.]\d{1,2})?$/,
  /^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2})?$/,
  /^\d{1,2}:\d{2}(:\d{2})?$/,
  // 省略年份的日期时间，例如「12-04 12:19」
  /^\d{1,2}[-/.]\d{1,2}([-/.]\d{1,2})?(\s?\d{1,2}:\d{2}(:\d{2})?)?$/,
  /^(刚刚|今天|昨天|前天|\d+\s?(秒|分钟|小时|天|周|个月|月|年)前)(更新|前|·)?$/,
  /^更新于?\s?\d/,
  /^第\s?\d+\s?(个交易日|次|期|页)$/,
];

/** 去掉包裹标点后再匹配，兼容「(33.3%)」「· 12-04 12:19 ·」这类写法。 */
const WRAPPER_PUNCTUATION = /^[\s()（）[\]【】·:：|,，。、~～]+|[\s()（）[\]【】·:：|,，。、~～]+$/g;

/**
 * 混排文本里的易变片段（放在中文标签中间的日期/时间/金额/百分比/相对时间）。
 * 只替换成不可见的 span，占位与换行完全不变；避免把「同步于 3 小时前」整段隐藏掉。
 */
const INLINE_VOLATILE_PATTERNS: string[] = [
  "\\d{4}[-/.]\\d{1,2}[-/.]\\d{1,2}[ T]\\d{1,2}:\\d{2}(?::\\d{2})?",
  "\\d{1,2}[-/.]\\d{1,2}\\s?\\d{1,2}:\\d{2}(?::\\d{2})?",
  "\\d{1,2}:\\d{2}(?::\\d{2})?",
  "\\d+\\s?(?:秒|分钟|小时|天|周|个月|月|年)前",
  "(?:[¥$€]\\s?)?[-+−]?\\d[\\d,]*(?:\\.\\d+)?\\s?(?:%|‰|bps|bp|倍|万亿|万|亿)",
  "[¥$€]\\s?[\\d,]+(?:\\.\\d+)?",
];

/**
 * 把混排文本里的易变片段包进 `visibility:hidden` 的 span。
 * 文本内容不变、字体不变，因此换行与占位尺寸不变，布局依旧参与像素比对。
 */
async function maskInlineVolatileTokens(page: Page): Promise<number> {
  return page.evaluate((sources: string[]) => {
    const combined = new RegExp(sources.join("|"), "g");
    const isVisible = (el: HTMLElement): boolean => {
      const rect = el.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) return false;
      const style = getComputedStyle(el);
      return style.visibility !== "hidden" && style.display !== "none";
    };
    let masked = 0;
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      if (el.children.length > 0) continue;
      if (!isVisible(el)) continue;
      const text = el.textContent || "";
      if (!text || text.length > 120) continue;
      if (!combined.test(text)) continue;
      combined.lastIndex = 0;
      const fragment = document.createDocumentFragment();
      let cursor = 0;
      let matched = false;
      for (const match of text.matchAll(combined)) {
        const index = match.index ?? 0;
        if (index > cursor) fragment.appendChild(document.createTextNode(text.slice(cursor, index)));
        const span = document.createElement("span");
        span.style.setProperty("visibility", "hidden", "important");
        span.textContent = match[0];
        fragment.appendChild(span);
        cursor = index + match[0].length;
        matched = true;
      }
      if (!matched) continue;
      if (cursor < text.length) fragment.appendChild(document.createTextNode(text.slice(cursor)));
      el.replaceChildren(fragment);
      masked += 1;
    }
    return masked;
  }, INLINE_VOLATILE_PATTERNS);
}

/** 图表类容器：内容完全由行情决定，保留盒子尺寸但隐藏内容。 */
const VOLATILE_SELECTORS = [
  "canvas",
  ".recharts-wrapper",
  "[data-visual-noise='hide']",
  "[data-testid*='sparkline']",
  "[data-testid*='-chart']",
  ".sparkline",
];

/** 开发态浮层（Next 开发指示器、HMR 提示），不属于产品界面，直接移除。 */
const DEV_CHROME_SELECTORS = [
  "nextjs-portal",
  "[data-nextjs-toast]",
  "[data-nextjs-dialog-overlay]",
  "#__next-build-watcher",
];

export interface SuppressionReport {
  hiddenVolatileTextNodes: number;
  maskedInlineTokens: number;
  hiddenCharts: number;
  removedDevChrome: number;
}

/**
 * 注入基础样式：关闭动画/过渡（避免截图时还在动），隐藏开发态浮层，
 * 并把图表容器与时间元素改成不可见（占位保留）。
 */
async function injectBaseStyle(page: Page): Promise<void> {
  await page.addStyleTag({
    content: `
      /* 只消除运动，不改变布局 */
      *, *::before, *::after {
        animation: none !important;
        transition: none !important;
        caret-color: transparent !important;
      }
      html { scroll-behavior: auto !important; }
      /* 图表内容由行情决定，隐藏内容但保留占位尺寸 */
      ${VOLATILE_SELECTORS.map((selector) => `${selector}`).join(",\n      ")} {
        visibility: hidden !important;
      }
      time, [data-testid*='timestamp'], [data-testid*='updated-at'], [aria-live='polite'] {
        visibility: hidden !important;
      }
      /* 开发态浮层不是产品界面，直接从截图里移除 */
      ${DEV_CHROME_SELECTORS.join(",\n      ")} {
        display: none !important;
      }
    `,
  });
}

/**
 * 隐藏易变文本：逐叶子节点匹配数字/日期/时间规则后设 `visibility: hidden`。
 * 占位尺寸不变，所以布局与间距仍然参与像素比较。
 */
async function hideVolatileText(page: Page): Promise<number> {
  return page.evaluate(
    ({ patterns, wrapper }) => {
      const regexps = patterns.map((source) => new RegExp(source));
      const wrapperRe = new RegExp(wrapper, "g");
      const strip = (value: string) => value.replace(wrapperRe, "").trim();
      const isVisible = (el: HTMLElement): boolean => {
        const rect = el.getBoundingClientRect();
        if (rect.width < 1 || rect.height < 1) return false;
        const style = getComputedStyle(el);
        return style.visibility !== "hidden" && style.display !== "none";
      };
      let hidden = 0;
      const all = Array.from(document.querySelectorAll<HTMLElement>("body *"));
      for (const el of all) {
        if (el.children.length > 0) continue;
        if (!isVisible(el)) continue;
        const text = (el.textContent || "").replace(/[\s\u3000]+/g, " ").trim();
        if (!text || text.length > 32) continue;
        const core = strip(text);
        if (!core) continue;
        if (!regexps.some((re) => re.test(text) || re.test(core))) continue;
        el.style.setProperty("visibility", "hidden", "important");
        hidden += 1;
      }
      return hidden;
    },
    {
      patterns: VOLATILE_TEXT_PATTERNS.map((re) => re.source),
      wrapper: WRAPPER_PUNCTUATION.source,
    },
  );
}

/**
 * 隐藏内联 SVG 图表与迷你走势图：小图标（≤28px）保留，大尺寸图形按走势处理。
 * 用宽高启发式，不依赖具体页面实现。
 */
async function hideInlineCharts(page: Page): Promise<number> {
  return page.evaluate(() => {
    let hidden = 0;
    const svgs = Array.from(document.querySelectorAll<SVGSVGElement>("svg"));
    for (const svg of svgs) {
      const rect = svg.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) continue;
      const looksLikeChart = rect.width >= 60 || rect.height >= 48;
      if (!looksLikeChart) continue;
      const style = getComputedStyle(svg);
      if (style.visibility === "hidden") continue;
      svg.style.setProperty("visibility", "hidden", "important");
      hidden += 1;
    }
    return hidden;
  });
}

async function removeDevChrome(page: Page): Promise<number> {
  return page.evaluate((selectors: string[]) => {
    let removed = 0;
    for (const selector of selectors) {
      for (const el of Array.from(document.querySelectorAll<HTMLElement>(selector))) {
        el.remove();
        removed += 1;
      }
    }
    return removed;
  }, DEV_CHROME_SELECTORS);
}

/** 等字体、数据与两帧绘制都稳定，避免截图抖动。 */
export async function waitForVisualStable(page: Page): Promise<void> {
  await page.waitForLoadState("domcontentloaded").catch(() => undefined);
  await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => undefined);
  await page
    .waitForFunction(() => document.fonts?.status === "loaded", null, { timeout: 5000 })
    .catch(() => undefined);
  await page.waitForTimeout(350);
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
  );
}

/**
 * 一次完成：关动画 → 去开发浮层 → 隐藏易变文本与图表 → 稳定等待。
 * 返回隐藏数量，供测试报告与自检使用（隐藏 0 个不代表失败，只是该页没有易变文本）。
 */
export async function suppressDynamicContent(page: Page): Promise<SuppressionReport> {
  await injectBaseStyle(page);
  const removedDevChrome = await removeDevChrome(page);
  const hiddenVolatileTextNodes = await hideVolatileText(page);
  const maskedInlineTokens = await maskInlineVolatileTokens(page);
  const hiddenCharts = await hideInlineCharts(page);
  await page.waitForTimeout(120);
  return { hiddenVolatileTextNodes, maskedInlineTokens, hiddenCharts, removedDevChrome };
}
