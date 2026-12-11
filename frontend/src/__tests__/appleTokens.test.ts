import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import tailwindConfig from "../../tailwind.config";

/**
 * Apple 风格基础令牌守卫（S4-1）
 *
 * 目的：把「方案里写的规则」变成会失败的测试，防止后续页面精修时把令牌改回去。
 * 依据：docs/design/approved/Apple改版方案.md §4（令牌）、§6（玻璃白名单）、§10（评审检查表）。
 *
 * 守卫四类事实：
 *  1. 令牌值本身（浅/深）与「单一真源」（旧别名必须与新令牌同值）；
 *  2. 对比度阈值（WCAG 1.4.3 文本 ≥4.5，1.4.11 控件边界 ≥3）；
 *  3. 旧值残留（旧品牌蓝 / 旧底色 / 旧暗面 ink / 已退役的青绿强调色）；
 *  4. 玻璃白名单（`backdrop-filter` 只允许顶栏、弹层/popover、彩色 CTA）。
 */

const ROOT = process.cwd();
const CSS_PATH = path.resolve(ROOT, "src/styles/globals.css");
const UI_PATH = path.resolve(ROOT, "src/components/ui.tsx");
const COMPONENTS_DIR = path.resolve(ROOT, "src/components");

const css = readFileSync(CSS_PATH, "utf8");
const uiSource = readFileSync(UI_PATH, "utf8");

/* ──────────────────────────── 解析工具 ──────────────────────────── */

/** 抽出某个顶层选择器块的声明文本（令牌块内部无嵌套规则，按最近的 `}` 收尾即可）。 */
function cssBlock(source: string, selector: string): string {
  const start = source.indexOf(selector);
  expect(start, `未找到选择器块：${selector}`).toBeGreaterThanOrEqual(0);
  const open = source.indexOf("{", start);
  const close = source.indexOf("}", open);
  return source.slice(open + 1, close);
}

/** 抽出可能含嵌套规则（媒体查询）的块，按花括号配平，避免被第一条内层规则截断。 */
function nestedBlock(source: string, selector: string): string {
  const start = source.indexOf(selector);
  expect(start, `未找到块：${selector}`).toBeGreaterThanOrEqual(0);
  const open = source.indexOf("{", start);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === "{") depth += 1;
    else if (source[i] === "}") {
      depth -= 1;
      if (depth === 0) return source.slice(open + 1, i);
    }
  }
  throw new Error(`块未闭合：${selector}`);
}

/** 把 `--a: #fff; --b: 1 2 3;` 解析成 Map。 */
function declarations(block: string): Map<string, string> {
  const map = new Map<string, string>();
  for (const match of block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) {
    map.set(match[1], match[2].trim());
  }
  return map;
}

const lightTokens = declarations(cssBlock(css, ":root {"));
const darkTokens = declarations(cssBlock(css, 'html.dark,\nhtml[data-theme="dark"] {'));

/** rgb 三段 → 归一化 hex（测试里只比对不透明令牌）。 */
function tripleToHex(value: string | undefined, name: string): string {
  expect(value, `令牌缺失：${name}`).toBeTruthy();
  const parts = (value as string).split(/\s+/).map(Number);
  expect(parts, `令牌不是 rgb 三段：${name}=${value}`).toHaveLength(3);
  return `#${parts.map((n) => n.toString(16).padStart(2, "0")).join("")}`;
}

function token(tokens: Map<string, string>, name: string): string {
  return tripleToHex(tokens.get(name), name);
}

const L = {
  canvas: token(lightTokens, "qp-canvas-rgb"),
  panel: token(lightTokens, "qp-panel-rgb"),
  panelAlt: token(lightTokens, "qp-panel-alt-rgb"),
  track: token(lightTokens, "qp-track-rgb"),
  line: token(lightTokens, "qp-line-rgb"),
  lineControl: token(lightTokens, "qp-line-control-rgb"),
  faint: token(lightTokens, "qp-faint-rgb"),
  ink: token(lightTokens, "qp-ink-rgb"),
  inkSoft: token(lightTokens, "qp-ink-soft-rgb"),
  muted: token(lightTokens, "qp-muted-rgb"),
  mutedSoft: token(lightTokens, "qp-muted-soft-rgb"),
  accent: token(lightTokens, "qp-accent-rgb"),
  accentStrong: token(lightTokens, "qp-accent-strong-rgb"),
  accentSoft: token(lightTokens, "qp-accent-soft-rgb"),
  focus: token(lightTokens, "qp-focus-rgb"),
  up: token(lightTokens, "qp-up-rgb"),
  upSoft: token(lightTokens, "qp-up-soft-rgb"),
  upInk: token(lightTokens, "qp-up-ink-rgb"),
  down: token(lightTokens, "qp-down-rgb"),
  downSoft: token(lightTokens, "qp-down-soft-rgb"),
  downInk: token(lightTokens, "qp-down-ink-rgb"),
  positive: token(lightTokens, "qp-positive-rgb"),
  negative: token(lightTokens, "qp-negative-rgb"),
  caution: token(lightTokens, "qp-caution-rgb"),
  onSolid: token(lightTokens, "qp-on-solid-rgb"),
  onAccent: token(lightTokens, "qp-on-accent-rgb"),
  chartAmber: token(lightTokens, "qp-chart-amber-rgb"),
  chartBlue: token(lightTokens, "qp-chart-blue-rgb"),
  chartViolet: token(lightTokens, "qp-chart-violet-rgb"),
  chartGreen: token(lightTokens, "qp-chart-green-rgb"),
};

const D = {
  canvas: token(darkTokens, "qp-canvas-rgb"),
  panel: token(darkTokens, "qp-panel-rgb"),
  panelAlt: token(darkTokens, "qp-panel-alt-rgb"),
  track: token(darkTokens, "qp-track-rgb"),
  line: token(darkTokens, "qp-line-rgb"),
  lineControl: token(darkTokens, "qp-line-control-rgb"),
  ink: token(darkTokens, "qp-ink-rgb"),
  inkSoft: token(darkTokens, "qp-ink-soft-rgb"),
  muted: token(darkTokens, "qp-muted-rgb"),
  mutedSoft: token(darkTokens, "qp-muted-soft-rgb"),
  accent: token(darkTokens, "qp-accent-rgb"),
  accentStrong: token(darkTokens, "qp-accent-strong-rgb"),
  accentSoft: token(darkTokens, "qp-accent-soft-rgb"),
  focus: token(darkTokens, "qp-focus-rgb"),
  up: token(darkTokens, "qp-up-rgb"),
  upSoft: token(darkTokens, "qp-up-soft-rgb"),
  upInk: token(darkTokens, "qp-up-ink-rgb"),
  down: token(darkTokens, "qp-down-rgb"),
  downSoft: token(darkTokens, "qp-down-soft-rgb"),
  downInk: token(darkTokens, "qp-down-ink-rgb"),
  onSolid: token(darkTokens, "qp-on-solid-rgb"),
  onAccent: token(darkTokens, "qp-on-accent-rgb"),
  chartAmber: token(darkTokens, "qp-chart-amber-rgb"),
  chartBlue: token(darkTokens, "qp-chart-blue-rgb"),
  chartViolet: token(darkTokens, "qp-chart-violet-rgb"),
  chartGreen: token(darkTokens, "qp-chart-green-rgb"),
};

/* ──────────────────────────── 对比度 ──────────────────────────── */

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(fg: string, bg: string): number {
  const a = luminance(fg);
  const b = luminance(bg);
  const [hi, lo] = a > b ? [a, b] : [b, a];
  return (hi + 0.05) / (lo + 0.05);
}

/** 文本对：四舍五入到两位后断言，避免浮点噪声。 */
function expectTextContrast(fg: string, bg: string, label: string) {
  const ratio = Math.round(contrast(fg, bg) * 100) / 100;
  expect(ratio, `文本对比度不足 4.5:1 —— ${label}（${fg} on ${bg} = ${ratio}:1）`).toBeGreaterThanOrEqual(4.5);
}

function expectUiContrast(fg: string, bg: string, label: string) {
  const ratio = Math.round(contrast(fg, bg) * 100) / 100;
  expect(ratio, `非文本对比度不足 3:1 —— ${label}（${fg} on ${bg} = ${ratio}:1）`).toBeGreaterThanOrEqual(3);
}

/* ──────────────────────────── 源码遍历 ──────────────────────────── */

function walk(dir: string, files: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, files);
    else if (/\.(tsx?|css)$/.test(full)) files.push(full);
  }
  return files;
}

const FEATURES_DIR = path.resolve(ROOT, "src/features");
const componentFiles = walk(COMPONENTS_DIR).filter((f) => f.endsWith(".tsx"));
const featureFiles = walk(FEATURES_DIR).filter((f) => f.endsWith(".tsx"));
const relative = (file: string) => path.relative(ROOT, file).split(path.sep).join("/");

/* ═══════════════════════════════ 断言 ═══════════════════════════════ */

describe("Apple 令牌 — 浅色骨架与文字", () => {
  it("地面/表面/细线/控件边界使用 Apple 中性值", () => {
    expect(L.canvas).toBe("#f5f5f7");
    expect(L.panel).toBe("#ffffff");
    expect(L.panelAlt).toBe("#fafafc");
    expect(L.track).toBe("#e8e8ed");
    expect(L.line).toBe("#e8e8ed");
    expect(L.lineControl).toBe("#8a8a8f");
    expect(L.faint).toBe("#d2d2d7");
  });

  it("四级文字灰度按方案取值", () => {
    expect(L.ink).toBe("#1d1d1f");
    expect(L.inkSoft).toBe("#424245");
    expect(L.muted).toBe("#5f5f63");
    expect(L.mutedSoft).toBe("#68686d");
  });

  it("强调色拆成填充与文字两个令牌（后者才满足文字对比度）", () => {
    expect(L.accent).toBe("#0071e3");
    expect(L.accentStrong).toBe("#0066cc");
    expect(L.accentSoft).toBe("#ebf2fd");
    expect(L.focus).toBe("#0071e3");
  });
});

describe("Apple 令牌 — 深色中性暗面", () => {
  it("地面与表面不再是透明蓝，而是中性近黑", () => {
    expect(D.canvas).toBe("#0a0a0c");
    expect(D.panel).toBe("#1c1c1e");
    expect(D.panelAlt).toBe("#2c2c2e");
    expect(D.track).toBe("#3a3a3c");
    expect(D.line).toBe("#333334");
    expect(D.lineControl).toBe("#8a8a8c");
  });

  it("深色文字与强调色按方案取值", () => {
    expect(D.ink).toBe("#f5f5f7");
    expect(D.inkSoft).toBe("#a1a1a6");
    expect(D.muted).toBe("#98989d");
    expect(D.mutedSoft).toBe("#86868b");
    expect(D.accent).toBe("#0a84ff");
    expect(D.accentStrong).toBe("#64a8ff");
    expect(D.onAccent).toBe("#08111f");
  });

  it("表面 alpha 为 1（取消 0.88 半透明面板），且普通表面不再模糊", () => {
    expect(lightTokens.get("qp-panel-rgb-alpha")).toBe("1");
    expect(darkTokens.get("qp-panel-rgb-alpha")).toBe("1");
    expect(lightTokens.get("qp-panel-alt-rgb-alpha")).toBe("1");
    expect(darkTokens.get("qp-panel-alt-rgb-alpha")).toBe("1");
    expect(lightTokens.get("glacier-blur")).toBe("none");
    expect(darkTokens.get("glacier-blur")).toBe("none");
  });
});

describe("业务语义色 — 刻意保持原值（改它等于改语义）", () => {
  it("涨跌与系统语义色与改造前一致", () => {
    expect(L.up).toBe("#c62a44");
    expect(L.upSoft).toBe("#fdecef");
    expect(L.upInk).toBe("#c02a42");
    expect(L.down).toBe("#0f7647");
    expect(L.downSoft).toBe("#dff5ea");
    expect(L.downInk).toBe("#0f7647");
    expect(L.positive).toBe("#0f7647");
    expect(L.negative).toBe("#c02a42");
    expect(L.caution).toBe("#8c4a08");
    expect(D.up).toBe("#f45c70");
    expect(D.down).toBe("#2cd488");
    expect(D.upInk).toBe("#f45c70");
    expect(D.downInk).toBe("#2cd488");
  });

  it("图表图例色与实心底前景色与改造前一致", () => {
    expect(L.chartAmber).toBe("#b45309");
    expect(L.chartBlue).toBe("#2449d8");
    expect(L.chartViolet).toBe("#6d28d9");
    expect(L.chartGreen).toBe("#0f7647");
    expect(D.chartAmber).toBe("#fbbf24");
    expect(D.chartBlue).toBe("#7db0ff");
    expect(D.chartViolet).toBe("#c4a7ff");
    expect(D.chartGreen).toBe("#34d399");
    expect(L.onSolid).toBe("#ffffff");
    expect(L.onAccent).toBe("#ffffff");
    expect(D.onSolid).toBe("#08111e");
  });
});

describe("单一真源 — 旧变量必须与新令牌同值（无双源 --ink）", () => {
  it("--ink / --ink-soft / --ink-muted 指向新的文字令牌", () => {
    expect(lightTokens.get("ink")).toBe(L.ink);
    expect(lightTokens.get("ink-soft")).toBe(L.inkSoft);
    expect(lightTokens.get("ink-muted")).toBe(L.muted);
    expect(darkTokens.get("ink")).toBe(D.ink);
    expect(darkTokens.get("ink-soft")).toBe(D.inkSoft);
    expect(darkTokens.get("ink-muted")).toBe(D.muted);
  });

  it("--focus 与 --qp-focus-rgb 同值；--brand-blue 不再保留旧品牌蓝", () => {
    expect(lightTokens.get("focus")).toBe(L.focus);
    expect(lightTokens.get("brand-blue")).toBe(L.accent);
    expect(darkTokens.get("focus")).toBe(D.focus);
    expect(darkTokens.get("brand-blue")).toBe(D.accent);
  });
});

describe("无障碍对比度阈值（WCAG 1.4.3 / 1.4.11）", () => {
  it("浅色：文字在表面、地面、内嵌灰底上都 ≥4.5:1", () => {
    expectTextContrast(L.ink, L.panel, "ink / panel");
    expectTextContrast(L.ink, L.canvas, "ink / canvas");
    expectTextContrast(L.inkSoft, L.panel, "inkSoft / panel");
    expectTextContrast(L.muted, L.panel, "muted / panel");
    expectTextContrast(L.muted, L.canvas, "muted / canvas");
    expectTextContrast(L.muted, L.track, "muted / track");
    expectTextContrast(L.mutedSoft, L.panel, "mutedSoft / panel");
    expectTextContrast(L.mutedSoft, L.canvas, "mutedSoft / canvas");
  });

  it("浅色：强调文字与实心前景达标", () => {
    expectTextContrast(L.accentStrong, L.panel, "accentStrong / panel");
    expectTextContrast(L.accentStrong, L.canvas, "accentStrong / canvas");
    expectTextContrast(L.accentStrong, L.accentSoft, "accentStrong / accentSoft");
    expectTextContrast(L.onAccent, L.accent, "onAccent / accent");
  });

  it("浅色：涨跌语义文字在其浅底上达标", () => {
    expectTextContrast(L.upInk, L.upSoft, "upInk / upSoft");
    expectTextContrast(L.downInk, L.downSoft, "downInk / downSoft");
    expectTextContrast(L.negative, "#fdecef", "negative / negativeSoft");
  });

  it("浅色：图表图例文字在白面上达标", () => {
    for (const [name, color] of Object.entries({
      chartAmber: L.chartAmber,
      chartBlue: L.chartBlue,
      chartViolet: L.chartViolet,
      chartGreen: L.chartGreen,
    })) {
      expectTextContrast(color, L.panel, name);
    }
  });

  it("浅色：控件边界与焦点环 ≥3:1", () => {
    expectUiContrast(L.lineControl, L.panel, "lineControl / panel");
    expectUiContrast(L.focus, L.canvas, "focus / canvas");
  });

  it("深色：同样一套阈值全部达标", () => {
    expectTextContrast(D.ink, D.panel, "dark ink / panel");
    expectTextContrast(D.inkSoft, D.panel, "dark inkSoft / panel");
    expectTextContrast(D.muted, D.panel, "dark muted / panel");
    expectTextContrast(D.mutedSoft, D.panel, "dark mutedSoft / panel");
    expectTextContrast(D.accentStrong, D.panel, "dark accentStrong / panel");
    expectTextContrast(D.accentStrong, D.accentSoft, "dark accentStrong / accentSoft");
    expectTextContrast(D.onAccent, D.accent, "dark onAccent / accent");
    expectTextContrast(D.upInk, D.upSoft, "dark upInk / upSoft");
    expectTextContrast(D.downInk, D.downSoft, "dark downInk / downSoft");
    expectUiContrast(D.lineControl, D.panel, "dark lineControl / panel");
    expectUiContrast(D.focus, D.canvas, "dark focus / canvas");
  });

  it("faint 只用于图形：明确低于文本阈值（因此禁止用于文字）", () => {
    // 记录性质：若有人把 faint 用作文本色，这条会提醒它本就 < 4.5:1。
    expect(contrast(L.faint, L.panel)).toBeLessThan(4.5);
  });
});

describe("CSS 变量用法 — rgb 三段变量不能直接当颜色用", () => {
  it("globals.css 里 var(--qp-*-rgb) 出现在颜色属性时必须包在 rgb(...) 内", () => {
    // 典型事故：background: var(--qp-canvas-rgb) 里变量是「10 10 12」，
    // 不是合法颜色 → 计算值变 transparent，浅色下看不出来，深色下侧栏漏底。
    const offenders: string[] = [];
    for (const line of css.split("\n")) {
      const match = /^\s*(?:background|background-color|border|border-color|border-top|border-bottom|border-left|border-right|color|fill|stroke|outline|outline-color|box-shadow)\s*:\s*(.+);\s*$/.exec(
        line,
      );
      if (!match) continue;
      const value = match[1];
      if (/var\(--qp-[\w-]+-rgb\)/.test(value) && !/rgb\(\s*var\(/.test(value)) {
        offenders.push(line.trim());
      }
    }
    expect(offenders, `这些声明把 rgb 三段变量直接当颜色用了：\n${offenders.join("\n")}`).toEqual([]);
  });
});

describe("玻璃白名单 — 只有顶栏、弹层/popover、彩色 CTA", () => {
  /** globals.css 内允许出现 backdrop-filter 的选择器白名单。 */
  const ALLOWED_SELECTORS = [
    '.qp-topbar[data-scrolled="true"]',
    ".glass-topbar.qp-scrolled",
    ".qp-glass-overlay",
  ];

  /** 从 CSS 里逐个规则块扫描 backdrop-filter，并核对选择器。 */
  function backdropBlocks(source: string): { selector: string; value: string }[] {
    const found: { selector: string; value: string }[] = [];
    const ruleRe = /([^{}]+)\{([^{}]*)\}/g;
    for (const match of source.matchAll(ruleRe)) {
      const selector = match[1].trim();
      const body = match[2];
      const decl = /(?:-webkit-)?backdrop-filter\s*:\s*([^;]+);/.exec(body);
      if (decl) found.push({ selector, value: decl[1].trim() });
    }
    return found;
  }

  it("CSS 里的 backdrop-filter 只出现在三处白名单（或降级为 none）", () => {
    const blocks = backdropBlocks(css);
    expect(blocks.length).toBeGreaterThan(0);
    for (const { selector, value } of blocks) {
      if (value.startsWith("none")) continue; // 降级/打印/媒体查询关闭玻璃
      const allowed = ALLOWED_SELECTORS.some((allow) => selector.includes(allow));
      expect(allowed, `玻璃越界：选择器「${selector}」不允许 backdrop-filter`).toBe(true);
    }
  });

  it("Card / CardHeader 渲染的普通表面不含 backdrop-filter", () => {
    const cardBlock = cssBlock(css, ".card,\n  .glass-card,\n  .glacier-card {");
    expect(cardBlock).not.toContain("backdrop-filter");
    const denseBlock = cssBlock(css, ".glass-card-dense {");
    expect(denseBlock).not.toContain("backdrop-filter");
    const subBlock = cssBlock(css, ".glass-subcard {");
    expect(subBlock).not.toContain("backdrop-filter");
    // 卡片表面仍是实底 + 细线 + 双层阴影
    expect(cardBlock).toContain("box-shadow: var(--qp-shadow-card)");
    expect(cardBlock).toContain("border: 1px solid var(--glacier-rim)");
  });

  it("TSX 源码里 backdrop-blur 只允许出现在白名单玻璃位置（popover / 粘性工具条）", () => {
    // 白名单即「真重叠」的三类位置：popover（全局搜索下拉）、粘性工具条（策略页回测配置）。
    const allowed = [
      "src/components/shell/GlobalSymbolSearch.tsx",
      "src/features/strategy/PortfolioBacktestConfigPanel.tsx",
    ];
    const sources = [...componentFiles, ...featureFiles];
    const offenders = sources
      .filter((file) => /backdrop-blur|backdrop-filter/.test(readFileSync(file, "utf8")))
      .map(relative)
      .filter((file) => !allowed.includes(file));
    expect(offenders, `这些文件不应使用毛玻璃：${offenders.join(", ")}`).toEqual([]);
    // 白名单必须仍是真玻璃：过期的白名单会让守卫形同虚设
    for (const file of allowed) {
      expect(readFileSync(path.resolve(ROOT, file), "utf8"), `${file} 已不是玻璃，请从白名单移除`).toMatch(
        /backdrop-blur|backdrop-filter/,
      );
    }
  });

  it("弹层遮罩统一走中性 .qp-scrim（不再用旧墨色 / 不再模糊）", () => {
    expect(css).toContain(".qp-scrim");
    expect(css).toMatch(/--qp-scrim:\s*rgba\(0, 0, 0, 0\.4\)/);
    const offenders = componentFiles
      .filter((file) => /bg-\[#112440\]/.test(readFileSync(file, "utf8")))
      .map(relative);
    expect(offenders, `仍在使用旧墨色遮罩：${offenders.join(", ")}`).toEqual([]);
  });
});

describe("退役冰青 — 只允许留在图表/画刷豁免清单里", () => {
  const ICE_TEAL = "#26c9bf";
  /**
   * 允许保留冰青的文件：全部是「数据可视化系列色」（画刷、仪表环、热力条、K 线标注），
   * 按方案 §4.5 属图表豁免，不改色相（改它会影响指标辨识）。
   * 任何**新增**的冰青出现都必须在人工确认后显式加到这里，否则守卫失败。
   */
  const DATA_VIZ_EXEMPT = [
    "src/components/MarketThermometerCard.tsx",
    "src/components/OrderflowAblationCard.tsx",
    "src/components/PortfolioPerformanceCard.tsx",
    "src/components/QuantAnalysisWorkbenchPanel.tsx",
    "src/components/ShadowTradingPanel.tsx",
    "src/components/SpacetimeProjectionChart.tsx",
    "src/components/ui.tsx",
    "src/features/predictions/Ml5YearWorkbenchPanel.tsx",
    "src/features/strategy/StrategyDiagnosticsTabs.tsx",
    "src/features/workbench/WorkbenchWatchlistColumn.tsx",
  ];

  it("motion.tsx 的进度条与 GlacierArtwork 的品牌插画不再使用冰青", () => {
    const motion = readFileSync(path.resolve(ROOT, "src/components/motion.tsx"), "utf8");
    const artwork = readFileSync(path.resolve(ROOT, "src/components/GlacierArtwork.tsx"), "utf8");
    expect(motion.toLowerCase()).not.toContain(ICE_TEAL);
    expect(artwork.toLowerCase()).not.toContain(ICE_TEAL);
    // 进度条默认色已收敛为单一强调色 + 灰槽
    expect(motion).toContain("bg-accent");
    expect(motion).toContain("bg-track");
  });

  it("其余出现处必须全部在数据可视化豁免清单内（新增泄漏会失败）", () => {
    const sources = [...componentFiles, ...featureFiles];
    const offenders = sources
      .filter((file) => readFileSync(file, "utf8").toLowerCase().includes(ICE_TEAL))
      .map(relative)
      .filter((file) => !DATA_VIZ_EXEMPT.includes(file));
    expect(offenders, `这些文件仍在使用退役冰青（如属图表色请人工确认后加入豁免清单）：${offenders.join(", ")}`).toEqual([]);
    // 豁免清单不得有失效条目（文件已不含冰青时应及时清理）
    for (const file of DATA_VIZ_EXEMPT) {
      expect(
        readFileSync(path.resolve(ROOT, file), "utf8").toLowerCase(),
        `${file} 已不再使用冰青，请从豁免清单移除`,
      ).toContain(ICE_TEAL);
    }
  });
});

describe("prefers-reduced-transparency — 该媒体查询下玻璃必须为 0", () => {
  const reduced = nestedBlock(css, "@media (prefers-reduced-transparency: reduce)");

  it("全局关闭 backdrop-filter（含 Tailwind 的 backdrop-blur 工具类）", () => {
    expect(reduced).toMatch(/backdrop-filter:\s*none\s*!important/);
    expect(reduced).toContain("*::before");
    expect(reduced).toContain("*::after");
  });

  it("失去模糊的元素补回不透明底色（否则会变成「透明且无模糊」）", () => {
    expect(reduced).toContain('[class*="backdrop-blur"]');
    expect(reduced).toMatch(/background:\s*var\(--glacier-surface-solid\)\s*!important/);
  });

  it("顶栏与遮罩在减少透明模式下也有明确回落", () => {
    expect(reduced).toContain('.qp-topbar[data-scrolled="true"]');
    expect(reduced).toContain(".qp-scrim");
  });
});

describe("TrendDrawer 抽屉遮罩 — 走统一 .qp-scrim", () => {
  const drawer = readFileSync(path.resolve(ROOT, "src/features/trend/TrendDrawer.tsx"), "utf8");

  it("遮罩使用 .qp-scrim，不再用旧墨色 + 模糊", () => {
    expect(drawer).toContain("qp-scrim");
    expect(drawer).not.toMatch(/backdrop-blur/);
    expect(drawer).not.toContain("rgba(17,24,39");
    expect(drawer).not.toContain("rgba(17, 24, 39");
  });

  it("抽屉本体用双层 overlay 阴影，不用单一硬阴影", () => {
    expect(drawer).toContain("shadow-overlay");
    expect(drawer).not.toContain("shadow-2xl");
  });
});

describe("去除装饰 — 卡片标题渐变竖条", () => {
  it("globals.css 不再定义 .glacier-accent-bar", () => {
    expect(css).not.toContain("glacier-accent-bar");
  });

  it("ui.tsx 不再渲染该装饰，accentBar 仅作兼容参数保留", () => {
    expect(uiSource).not.toContain("glacier-accent-bar");
    expect(uiSource).toContain("accentBar?: boolean;");
    expect(uiSource).toContain("@deprecated");
  });
});

describe("对比度回归 — 底色与文字必须成对达标（t49 修复轮）", () => {
  /**
   * 真实事故（t35 验收发现，axe 全矩阵后被 t49 修复）：
   * - `Pill`/`Badge` 中性态曾经是 `bg-track text-inkSoft`，深色下 #A1A1A6 on #3A3A3C = **4.41:1**，差 0.09 不过 AA；
   * - 选中市场卡标题曾经是 `bg-accentSoft text-muted`，深色 #98989D on #1F3C5C = **3.93:1**；
   * - 来源标签曾经 `text-muted/80`，浅色 3.99 / 深色 4.27。
   * 这三处都靠「肉眼看着像灰字」逃过了旧的 5 路由浅色 axe 门禁，所以这里用源码守卫钉死。
   */
  it("track 底色不得承载文本：bg-track 只能做容器底（进度槽/开关关/内嵌块）", () => {
    const TEXT_CLASS = /text-(?:ink|inkSoft|muted|mutedSoft|body|label|micro|nano|lead|h[123]|metric)\b/;
    const offenders: string[] = [];
    for (const file of [...componentFiles, ...featureFiles, ...walk(path.resolve(ROOT, "src/app")).filter((f) => f.endsWith(".tsx"))]) {
      const source = readFileSync(file, "utf8");
      for (const line of source.split("\n")) {
        if (!/bg-track/.test(line)) continue;
        if (TEXT_CLASS.test(line)) offenders.push(`${relative(file)}: ${line.trim().slice(0, 90)}`);
      }
    }
    expect(
      offenders,
      `bg-track 上不允许出现文字色类（深色 inkSoft on track 只有 4.41:1）：\n${offenders.join("\n")}`,
    ).toEqual([]);
  });

  it("中性徽标/胶囊用 bg-panelAlt + text-inkSoft（浅 9.61 / 深 5.42）", () => {
    const ui = readFileSync(path.resolve(ROOT, "src/components/ui.tsx"), "utf8");
    expect(ui).not.toMatch(/neutral:\s*"bg-track/);
    expect(ui.match(/neutral:\s*"bg-panelAlt text-inkSoft/g)?.length ?? 0).toBeGreaterThanOrEqual(2);
  });

  it("选中市场卡标题用 text-ink（深色 10.37），来源标签不得用 /80 透明度", () => {
    const home = readFileSync(path.resolve(ROOT, "src/app/page.tsx"), "utf8");
    expect(home).toMatch(/active \? "text-ink" : "text-muted"/);
    expect(home).not.toMatch(/text-muted\/(?:80|75|70)/);
    expect(home).toContain("text-mutedSoft");
  });

  it("manifest 与 global-error 使用已批准令牌色，不是旧冰川色", () => {
    const manifest = readFileSync(path.resolve(ROOT, "src/app/manifest.ts"), "utf8");
    expect(manifest).toContain('background_color: "#F5F5F7"');
    expect(manifest).toContain('theme_color: "#0071E3"');
    expect(manifest.toLowerCase()).not.toContain("#eaf3fc");
    expect(manifest.toLowerCase()).not.toContain("#165ec4");
  });
});

describe("旧值残留 — 旧品牌蓝 / 旧底色 / 旧暗面 ink / 退役青绿", () => {
  const LEGACY = [
    "#315cf5",
    "#254ad6",
    "#165ec4",
    "#124fa8",
    "#eaf3fc",
    "#f3f6fc",
    "#e5eaf2",
    "#08111e",
    "#0e8078",
    "#26c9bf",
    "#dde9fe",
    "#0f4cd6",
    "#eaf2fb",
    "#b8cee5",
    "#92aecc",
  ];

  it("globals.css 与 tailwind.config.ts 不含旧色值", () => {
    const config = readFileSync(path.resolve(ROOT, "tailwind.config.ts"), "utf8");
    for (const color of LEGACY) {
      expect(css.toLowerCase(), `globals.css 残留旧色 ${color}`).not.toContain(color);
      expect(config.toLowerCase(), `tailwind.config.ts 残留旧色 ${color}`).not.toContain(color);
    }
  });

  it("共享组件不含旧品牌蓝 / 旧底色 / 旧暗面 ink", () => {
    const LEGACY_COMPONENT = ["#165EC4", "#124FA8", "#AE243A", "#EBF3FC", "#112440", "#DDE9FE", "#0F4CD6", "#1664FF"];
    const offenders: string[] = [];
    for (const file of componentFiles) {
      const source = readFileSync(file, "utf8");
      for (const color of LEGACY_COMPONENT) {
        if (source.includes(color)) offenders.push(`${relative(file)} → ${color}`);
      }
    }
    expect(offenders, `共享组件残留旧色：${offenders.join(", ")}`).toEqual([]);
  });
});

describe("字体栈 — 系统字优先，等宽栈必须真是等宽", () => {
  const extend = (tailwindConfig.theme?.extend ?? {}) as Record<string, unknown>;
  const fontFamily = extend.fontFamily as Record<string, string[]>;

  it("sans 首位是系统字体令牌，不含 Inter", () => {
    expect(fontFamily.sans[0]).toBe("var(--qp-font-sans)");
    expect(fontFamily.sans.join(",")).not.toMatch(/\bInter\b/);
    expect(lightTokens.get("qp-font-sans")?.startsWith("-apple-system")).toBe(true);
    expect(lightTokens.get("font-inter")).toBe("var(--qp-font-sans)");
  });

  it("mono 首位是等宽令牌，不再是 sans 变量（修复等宽失效）", () => {
    expect(fontFamily.mono[0]).toBe("var(--qp-font-mono)");
    expect(fontFamily.mono.join(",")).not.toContain("--font-inter");
    expect(lightTokens.get("qp-font-mono")?.startsWith("ui-monospace")).toBe(true);
  });
});

describe("圆角与阴影 — 借纪律不搬数字", () => {
  const extend = (tailwindConfig.theme?.extend ?? {}) as Record<string, unknown>;
  const radius = extend.borderRadius as Record<string, string>;
  const shadow = extend.boxShadow as Record<string, string>;

  it("卡片圆角保持 10–12px（不为 Apple 化放大）", () => {
    expect(radius.card).toBe("12px");
    expect(radius.subcard).toBe("10px");
    expect(radius.control).toBe("10px");
    expect(radius.sheet).toBe("16px");
    expect(radius.pill).toBe("9999px");
  });

  it("阴影全部来自令牌，且提供双层面板/弹层档位", () => {
    for (const key of ["card", "subcard", "raised", "panel", "overlay", "cta"] as const) {
      expect(shadow[key], `缺少阴影令牌 ${key}`).toContain("var(--qp-shadow-");
    }
    expect(lightTokens.get("qp-shadow-overlay")?.split(",").length).toBeGreaterThanOrEqual(2);
    expect(lightTokens.get("qp-shadow-card")?.split(",").length).toBeGreaterThanOrEqual(2);
  });
});
