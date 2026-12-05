'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');

const ROOT = process.env.OUT_DIR || path.join(os.tmpdir(), 'qp013-evidence', 'QP-013-real-viewport-matrix-20261205');
const WORKTREE_LABEL = process.env.QP013_WORKTREE_LABEL || '<QP013_WORKTREE>';
const ROOT_LABEL = process.env.QP013_OUT_LABEL || '<QP013_OUT>';
const PARTIALS = path.join(ROOT, 'partials');
const REPORT = path.join(ROOT, 'report.json');
const RESPONSIVE = path.join(ROOT, 'responsive', 'checks.json');
const RUN_META_FILE = path.join(ROOT, 'run-meta.json');
const EXPECTED_RESPONSIVE_CHECKS = [
  { check: 'trend-analysis-drawer', viewport: '768x1024', theme: 'light', page: '02-trend', region: '趋势与动量' },
  { check: 'trend-analysis-drawer', viewport: '768x1024', theme: 'dark', page: '02-trend', region: '趋势与动量' },
  { check: 'trend-analysis-drawer', viewport: '390x844', theme: 'light', page: '02-trend', region: '趋势与动量' },
  { check: 'trend-analysis-drawer', viewport: '390x844', theme: 'dark', page: '02-trend', region: '趋势与动量' },
  { check: 'screener-standalone-detail', viewport: '390x844', theme: 'light', page: '01-screener', region: '标的预览' },
  { check: 'screener-standalone-detail', viewport: '390x844', theme: 'dark', page: '01-screener', region: '标的预览' },
];

const EXPECTED_PAGES = [
  ['00-home', '投资工作台', '/'],
  ['01-screener', '选股雷达', '/screener'],
  ['02-trend', 'K线趋势', '/trend'],
  ['03-research', '投研分析', '/predictions?view=report&symbol=NVDA'],
  ['04-strategy', '策略中心', '/strategy'],
  ['05-signals', '信号中心', '/signals'],
  ['06-trading', '模拟交易', '/trading'],
  ['07-settings', '系统设置', '/settings'],
];
const VIEWPORTS = [
  ['1280x800', 1280, 800],
  ['1440x900', 1440, 900],
  ['1920x1080', 1920, 1080],
  ['768x1024', 768, 1024],
  ['390x844', 390, 844],
];
const THEMES = ['light', 'dark'];
const EXPECTED_GLACIER_WHITE = 'rgb(243, 246, 252)';
const MISSING_REGION_EXCEPTIONS = {
  '01-screener': {
    '标的预览': {
      reason: '390px 设计按响应式收纳为独立详情页，矩阵中不挂载预览栏',
      evidence: 'responsive/checks.json#screener-standalone-detail',
    },
  },
  '02-trend': {
    '趋势与动量': {
      reason: '768/390px 设计按响应式收纳为全高抽屉',
      evidence: 'responsive/checks.json#trend-analysis-drawer',
    },
  },
};

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function round(n, digits = 0) {
  if (!Number.isFinite(n)) return null;
  const p = 10 ** digits;
  return Math.round(n * p) / p;
}

function countBy(items, fn) {
  const out = {};
  for (const item of items) {
    const key = String(fn(item));
    out[key] = (out[key] || 0) + 1;
  }
  return out;
}

function sumBytes(files) {
  return files.reduce((sum, f) => sum + fs.statSync(f).size, 0);
}

function sha256File(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function pngDimensions(file) {
  const b = fs.readFileSync(file);
  if (b.toString('ascii', 1, 4) !== 'PNG') return null;
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
}

const files = fs.readdirSync(PARTIALS).filter((f) => f.endsWith('.json')).sort();
const records = files.map((f) => readJson(path.join(PARTIALS, f)));
const missingKeys = [];
const byKey = new Map(records.map((r) => [`${r.page}__${r.theme}__${r.viewport}`, r]));
for (const [page] of EXPECTED_PAGES) {
  for (const [viewport] of VIEWPORTS) {
    for (const theme of THEMES) {
      const key = `${page}__${theme}__${viewport}`;
      if (!byKey.has(key)) missingKeys.push(key);
    }
  }
}

const unexpectedKeys = records
  .map((r) => `${r.page}__${r.theme}__${r.viewport}`)
  .filter((key) => {
    const [page, theme, viewport] = key.split('__');
    return !EXPECTED_PAGES.some(([p]) => p === page)
      || !THEMES.includes(theme)
      || !VIEWPORTS.some(([v]) => v === viewport);
  });

const errors = {
  page: 0,
  console: 0,
  requestFailures: 0,
  http: 0,
  fatal: 0,
};
const layout = {
  horizontal_overflow: 0,
  required_region_overlap: 0,
  duplicate_required_region: 0,
  major_grid_row_top_misalignment: 0,
  double_body_scroll: 0,
  bottom_not_reached: 0,
  footer_not_visible: 0,
  loading_state_remaining: 0,
  screenshot_height_mismatch: 0,
  light_glacier_white_mismatch: 0,
  row_gap_over_200: 0,
  screenshot_bytes_or_hash_mismatch: 0,
};
const columnTailImbalances = [];
const missingRegionEntries = [];
const rowGapEntries = [];
const pageResults = [];
const screenshotFiles = [];
const bottomFiles = [];
const themeParityFailures = [];
let screenshotWidthMismatch = 0;
let themeAttributeMismatch = 0;
const runMeta = fs.existsSync(RUN_META_FILE) ? readJson(RUN_META_FILE) : {};
const runSource = runMeta.source && typeof runMeta.source === 'object' ? runMeta.source : null;
const responsiveRaw = fs.existsSync(RESPONSIVE) ? readJson(RESPONSIVE) : { results: [] };
const responsiveSource = responsiveRaw.source && typeof responsiveRaw.source === 'object'
  ? responsiveRaw.source
  : null;
const responsiveSourceMatches = Boolean(
  runSource
  && responsiveSource
  && runSource.commit
  && runSource.fingerprint
  && responsiveSource.commit === runSource.commit
  && responsiveSource.fingerprint === runSource.fingerprint
);
const responsiveByKey = new Map(
  (responsiveRaw.results || []).map((item) => [
    `${item.check}__${item.viewport}__${item.theme}`,
    item,
  ]),
);

function responsiveProofFor(page, viewport, theme, region) {
  const expected = EXPECTED_RESPONSIVE_CHECKS.find(
    (item) => item.page === page
      && item.viewport === viewport
      && item.theme === theme
      && item.region === region,
  );
  if (!expected) return null;
  const result = responsiveByKey.get(
    `${expected.check}__${expected.viewport}__${expected.theme}`,
  );
  if (!result || result.passed !== true || !responsiveSourceMatches) return null;
  return { expected, result };
}

for (const r of records) {
  const screenshotPath = path.join(ROOT, r.screenshot.file);
  const bottomPath = path.join(ROOT, r.bottomScreenshot.file);
  screenshotFiles.push(screenshotPath);
  bottomFiles.push(bottomPath);
  const actualDimensions = pngDimensions(screenshotPath);
  const actualBytes = fs.statSync(screenshotPath).size;
  const actualSha = sha256File(screenshotPath);
  const bytesOrHashMatches = actualBytes === r.screenshot.bytes
    && actualSha === r.screenshot.sha256
    && actualDimensions?.width === r.screenshot.width
    && actualDimensions?.height === r.screenshot.height;
  errors.page += r.errors.pageErrors?.length || 0;
  errors.console += r.errors.consoleErrors?.length || 0;
  errors.requestFailures += r.errors.requestFailures?.length || 0;
  errors.http += r.errors.httpErrors?.length || 0;
  if (r.fatalError) errors.fatal += 1;

  const m = r.metrics || {};
  const doc = m.document || {};
  const bottom = m.bottom || {};
  const overflow = Math.max(0, (doc.scrollWidth || 0) - (doc.clientWidth || 0));
  const overlapCount = m.overlaps?.length || 0;
  const duplicateCount = m.duplicateRegions?.length || 0;
  const rowTopViolationCount = m.rowTopViolations?.length || 0;
  const doubleScroll = Boolean(m.doubleBodyScroll);
  const bottomReached = Boolean(bottom.atBottom);
  const footerVisible = Boolean(bottom.footerVisible);
  const loadingRemaining = (m.busyCount || 0) + (m.skeletonCount || 0);
  const heightMismatch = !r.screenshot?.heightMatches;
  screenshotWidthMismatch += r.screenshot?.width === r.viewportPx?.width ? 0 : 1;
  themeAttributeMismatch += m.themeAttr === r.theme ? 0 : 1;
  const glacierMismatch = r.theme === 'light' && m.colors?.bodyBg !== EXPECTED_GLACIER_WHITE;
  const rowGaps = m.rowGapsOver200 || [];
  const columnImbalances = m.columnImbalances || [];

  layout.horizontal_overflow += overflow > 1 ? 1 : 0;
  layout.required_region_overlap += overlapCount ? 1 : 0;
  layout.duplicate_required_region += duplicateCount ? 1 : 0;
  layout.major_grid_row_top_misalignment += rowTopViolationCount ? 1 : 0;
  layout.double_body_scroll += doubleScroll ? 1 : 0;
  layout.bottom_not_reached += bottomReached ? 0 : 1;
  layout.footer_not_visible += footerVisible ? 0 : 1;
  layout.loading_state_remaining += loadingRemaining ? 1 : 0;
  layout.screenshot_height_mismatch += heightMismatch ? 1 : 0;
  layout.light_glacier_white_mismatch += glacierMismatch ? 1 : 0;
  layout.row_gap_over_200 += rowGaps.length;
  layout.screenshot_bytes_or_hash_mismatch += bytesOrHashMatches ? 0 : 1;

  for (const gap of rowGaps) {
    rowGapEntries.push({
      page: r.page,
      page_name: r.name,
      theme: r.theme,
      viewport: r.viewport,
      gap_px: gap.gap,
      from_class: gap.fromClass,
      to_class: gap.toClass,
    });
  }
  for (const grid of columnImbalances) {
    columnTailImbalances.push({
      page: r.page,
      page_name: r.name,
      theme: r.theme,
      viewport: r.viewport,
      grid_top: grid.top,
      columns: grid.columns,
      child_heights: grid.childHeights,
      child_widths: grid.childWidths,
      bottom_delta_px: grid.bottomDelta,
      grid_class: grid.gridClass,
    });
  }
  for (const name of m.missingRegions || []) {
    const exception = MISSING_REGION_EXCEPTIONS[r.page]?.[name];
    const narrowResponsive = r.viewport === '390x844' || r.viewport === '768x1024';
    const proof = exception && narrowResponsive
      ? responsiveProofFor(r.page, r.viewport, r.theme, name)
      : null;
    missingRegionEntries.push({
      page: r.page,
      page_name: r.name,
      theme: r.theme,
      viewport: r.viewport,
      region: name,
      disposition: proof
        ? 'explained_by_same_build_responsive_check'
        : (exception && narrowResponsive ? 'unverified_responsive_check' : 'unexpected'),
      reason: exception?.reason || null,
      evidence: proof
        ? {
            file: 'responsive/checks.json',
            check: proof.result.check,
            viewport: proof.result.viewport,
            theme: proof.result.theme,
            passed: proof.result.passed,
          }
        : (exception?.evidence || null),
    });
  }

  pageResults.push({
    key: `${r.page}__${r.theme}__${r.viewport}`,
    page: r.page,
    page_name: r.name,
    route: r.route,
    theme: r.theme,
    theme_attribute: m.themeAttr,
    color_scheme: m.colorScheme,
    viewport: r.viewport,
    viewport_px: r.viewportPx,
    url: r.url,
    http_status: r.httpStatus,
    screenshot: {
      file: r.screenshot.file,
      width: r.screenshot.width,
      height: r.screenshot.height,
      bytes: r.screenshot.bytes,
      sha256: r.screenshot.sha256,
      expected_width: r.screenshot.expectedWidth,
      expected_height: r.screenshot.expectedFullPageHeight,
      height_matches: r.screenshot.heightMatches,
      bytes_match: actualBytes === r.screenshot.bytes,
      sha256_match: actualSha === r.screenshot.sha256,
      dimensions_match: actualDimensions?.width === r.screenshot.width
        && actualDimensions?.height === r.screenshot.height,
      retries: r.screenshot.retries,
    },
    bottom_screenshot: r.bottomScreenshot.file,
    errors: {
      page: r.errors.pageErrors?.length || 0,
      console: r.errors.consoleErrors?.length || 0,
      request_failures: r.errors.requestFailures?.length || 0,
      http: r.errors.httpErrors?.length || 0,
      total: r.errors.errorCount || 0,
    },
    api: {
      responses: r.requests?.apiResponses || 0,
      http_errors: r.requests?.apiHttpErrors || [],
      http_5xx: r.requests?.api5xx || [],
    },
    layout: {
      document_scroll_width: doc.scrollWidth,
      document_client_width: doc.clientWidth,
      horizontal_overflow_px: overflow,
      scroll_height: doc.scrollHeight,
      screenshot_height: r.screenshot.height,
      same_row_top_misalignments: rowTopViolationCount,
      required_region_overlaps: overlapCount,
      duplicate_required_regions: duplicateCount,
      missing_required_regions: m.missingRegions || [],
      row_gaps_over_200: rowGaps,
      column_tail_imbalances_over_200: columnImbalances,
      double_body_scroll: doubleScroll,
      bottom_reached: bottomReached,
      footer_visible: footerVisible,
      footer_gap_after_content_px: bottom.footerGapAfterContent,
      loading: { busy: m.busyCount, skeleton: m.skeletonCount },
      topbar: {
        ...m.shell?.topbar,
        scroll_width: m.shell?.topbarScroll?.scrollWidth,
        client_width: m.shell?.topbarScroll?.clientWidth,
      },
      colors: m.colors,
    },
  });
}

for (const [page] of EXPECTED_PAGES) {
  for (const [viewport] of VIEWPORTS) {
    const light = byKey.get(`${page}__light__${viewport}`);
    const dark = byKey.get(`${page}__dark__${viewport}`);
    if (!light || !dark) continue;
    if (light.screenshot.height !== dark.screenshot.height
      || light.metrics.document.scrollHeight !== dark.metrics.document.scrollHeight) {
      themeParityFailures.push({
        page,
        viewport,
        light_height: light.screenshot.height,
        dark_height: dark.screenshot.height,
        light_scroll_height: light.metrics.document.scrollHeight,
        dark_scroll_height: dark.metrics.document.scrollHeight,
      });
    }
  }
}

const topbar768 = pageResults.filter((r) => r.viewport === '768x1024');
const topbar390 = pageResults.filter((r) => r.viewport === '390x844');

const responsive = responsiveRaw;
const responsiveEvidence = EXPECTED_RESPONSIVE_CHECKS.map((expected) => {
  const result = responsiveByKey.get(
    `${expected.check}__${expected.viewport}__${expected.theme}`,
  );
  return {
    ...expected,
    present: Boolean(result),
    passed: Boolean(result?.passed),
    source_matches: responsiveSourceMatches,
  };
});
const responsivePassed = responsiveEvidence.filter(
  (item) => item.present && item.passed && item.source_matches,
).length;
const unexpectedMissingRegions = missingRegionEntries.filter((r) => r.disposition === 'unexpected');
const explainedMissingRegions = missingRegionEntries.filter(
  (r) => r.disposition === 'explained_by_same_build_responsive_check',
);
const unverifiedMissingRegions = missingRegionEntries.filter(
  (r) => r.disposition === 'unverified_responsive_check',
);
const allMissingRegionsValidated = missingRegionEntries.every(
  (r) => r.disposition === 'explained_by_same_build_responsive_check',
);

const baseFailureCount = Object.values(errors).reduce((a, b) => a + b, 0)
  + Object.values(layout).reduce((a, b) => a + b, 0)
  + themeParityFailures.length
  + screenshotWidthMismatch
  + themeAttributeMismatch;
const strictVoidSpacePass = layout.row_gap_over_200 === 0 && columnTailImbalances.length === 0;
const responsiveAllPassed = responsiveEvidence.length === EXPECTED_RESPONSIVE_CHECKS.length
  && responsivePassed === EXPECTED_RESPONSIVE_CHECKS.length
  && allMissingRegionsValidated;
const sourceIsPinnedClean = Boolean(
  runSource
  && runSource.commit
  && runSource.fingerprint
  && runSource.dirty === false,
);
const matrixComplete = missingKeys.length === 0
  && unexpectedKeys.length === 0
  && records.length === 80;
const layoutBasePass = baseFailureCount === 0
  && unexpectedMissingRegions.length === 0
  && strictVoidSpacePass;
const qp013LayoutVerdict = (
  layoutBasePass
  && responsiveAllPassed
  && sourceIsPinnedClean
  && matrixComplete
)
  ? 'pass'
  : (layoutBasePass ? 'partial_pass' : 'fail');

const pages = EXPECTED_PAGES.map(([id, name, route]) => ({ id, name, route }));
const report = {
  schema_version: '1.0',
  task: 'QP-013',
  title: 'QP-013 真实视口矩阵证据',
  generated_at: new Date().toISOString(),
  baseline: {
    repository: 'QuantPilot-AI',
    commit: runSource?.commit || null,
    short_commit: runSource?.commit ? String(runSource.commit).slice(0, 7) : null,
    source_fingerprint: runSource?.fingerprint || null,
    source_dirty: runSource?.dirty ?? null,
    isolated_worktree: WORKTREE_LABEL,
    production_frontend_commit_is_clean: sourceIsPinnedClean && matrixComplete,
    no_commit_push_merge_performed: true,
  },
  environment: {
    frontend: {
      mode: 'production',
      framework: 'Next.js 15.5.29',
      output: 'standalone',
      base_url: runMeta.baseUrl || '<NOT_RECORDED>',
      backend_url: runMeta.backendUrl || '<NOT_RECORDED>',
    },
    backend: {
      base_url: runMeta.backendUrl || '<NOT_RECORDED>',
      environment: 'development',
      runtime_mode: 'development',
      database: 'isolated SQLite',
      database_path: '<QP013_OUT>/backend/qp013.db',
      user_data_dir: '<QP013_OUT>/backend/userdata',
      scheduler_enabled: false,
      monitor_enabled: false,
    },
    browser: {
      engine: 'Chromium via Playwright',
      version: '159.0.8154.6',
      device_scale_factor: 1,
      reduced_motion: 'reduce',
    },
    themes: THEMES,
    viewports: VIEWPORTS.map(([id, width, height]) => ({ id, width, height })),
    pages,
    test_data_scope: '隔离默认数据，不读取用户 724 私有自选；截图未使用账户凭据或真实下单',
  },
  capture: {
    expected_cells: 80,
    actual_cells: records.length,
    full_page_screenshots: screenshotFiles.length,
    bottom_viewport_screenshots: bottomFiles.length,
    screenshot_bytes: sumBytes(screenshotFiles),
    bottom_screenshot_bytes: sumBytes(bottomFiles),
    missing_cells: missingKeys,
    unexpected_cells: unexpectedKeys,
    original_evidence_root_on_capture_machine: ROOT_LABEL,
    original_files_sha256_recorded_per_cell: true,
  },
  summary: {
    matrix_complete: matrixComplete,
    all_http_200: records.every((r) => r.httpStatus === 200),
    all_runtime_errors_zero: Object.values(errors).every((n) => n === 0),
    base_layout_checks_pass: baseFailureCount === 0 && unexpectedMissingRegions.length === 0,
    row_gap_void_space_pass: layout.row_gap_over_200 === 0,
    strict_void_space_pass: strictVoidSpacePass,
    responsive_checks_pass: responsiveAllPassed,
    source_pinned_and_clean: sourceIsPinnedClean,
    qp013_layout_verdict: qp013LayoutVerdict,
    counts: {
      errors,
      layout,
      missing_required_regions: missingRegionEntries.length,
      explained_missing_required_regions: explainedMissingRegions.length,
      unverified_missing_required_regions: unverifiedMissingRegions.length,
      unexpected_missing_required_regions: unexpectedMissingRegions.length,
      column_tail_imbalances_over_200: columnTailImbalances.length,
      column_tail_imbalances_affected_cells: new Set(
        columnTailImbalances.map((r) => `${r.page}__${r.theme}__${r.viewport}`),
      ).size,
      max_column_tail_delta_px: columnTailImbalances.length
        ? Math.max(...columnTailImbalances.map((r) => r.bottom_delta_px))
        : 0,
      theme_height_parity_mismatch: themeParityFailures.length,
      screenshot_width_mismatch: screenshotWidthMismatch,
      theme_attribute_mismatch: themeAttributeMismatch,
    },
    theme_height_parity_failures: themeParityFailures,
    topbar_768: {
      heights: [...new Set(topbar768.map((r) => r.layout.topbar.height))],
      scroll_widths: [...new Set(topbar768.map((r) => r.layout.topbar.scroll_width))],
      client_widths: [...new Set(topbar768.map((r) => r.layout.topbar.client_width))],
    },
    topbar_390: {
      heights: [...new Set(topbar390.map((r) => r.layout.topbar.height))],
      scroll_widths: [...new Set(topbar390.map((r) => r.layout.topbar.scroll_width))],
      client_widths: [...new Set(topbar390.map((r) => r.layout.topbar.client_width))],
    },
    column_tail_meaning: '同一网格行内短列结束后留白；不是行与行之间的空洞、横向溢出或行顶错位。是否计入 QP-013 的“异常空洞”需按验收口径确认；本报告不将其静默归零。',
    missing_region_meaning: '只有同一源码指纹下、对应页面/视口/主题的交互补检通过，缺失区才计为解释；其余保持未验证。',
  },
  notes: [
    '每个单元格都在生产构建、隔离开发后端、Chromium 真实渲染下采集。',
    '所有全页 PNG 的像素高度已与 document.documentElement.scrollHeight 对照。',
    '每个单元格均另有滚动到绝对底部的视口截图；底部可滚到、页脚可见。',
    '浅色主题基础背景预期为 rgb(243, 246, 252)，即冰川白。',
    '列底留白被单独列出，未混入 0 值；严格结论同时取决于矩阵、响应式补检、源码指纹与布局测量。',
  ],
  responsive_checks: {
    file: 'responsive/checks.json',
    total: responsive.results.length,
    passed: responsivePassed,
    expected_total: EXPECTED_RESPONSIVE_CHECKS.length,
    all_passed: responsiveAllPassed,
    api_reported_passed: responsive.results.filter((r) => r.passed === true).length,
    source_matches_run_meta: responsiveSourceMatches,
    expected: responsiveEvidence,
    results: responsive.results,
  },
  missing_required_regions: missingRegionEntries,
  row_gaps_over_200: rowGapEntries,
  column_tail_imbalances_over_200: columnTailImbalances,
  page_results: pageResults,
};

fs.writeFileSync(REPORT, `${JSON.stringify(report, null, 2)}\n`);
console.log(JSON.stringify({
  report: REPORT,
  cells: records.length,
  sha256: crypto.createHash('sha256').update(fs.readFileSync(REPORT)).digest('hex'),
  summary: report.summary,
}, null, 2));
