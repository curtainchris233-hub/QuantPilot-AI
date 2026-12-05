'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const sharp = require('sharp');

const ROOT = process.env.OUT_DIR || path.join(os.tmpdir(), 'qp013-evidence', 'QP-013-real-viewport-matrix-20261205');
const SOURCE_LABEL = process.env.QP013_OUT_LABEL || '<QP013_OUT>';
const REVIEW = path.join(ROOT, 'review');
const SHOTS = path.join(ROOT, 'screenshots');
const BOTTOM = path.join(ROOT, 'bottom');
fs.mkdirSync(REVIEW, { recursive: true });

const PAGES = [
  ['00-home', '投资工作台'],
  ['01-screener', '选股雷达'],
  ['02-trend', 'K线趋势'],
  ['03-research', '投研分析'],
  ['04-strategy', '策略中心'],
  ['05-signals', '信号中心'],
  ['06-trading', '模拟交易'],
  ['07-settings', '系统设置'],
];
const VIEWPORTS = [
  ['1280x800', 1280, 800],
  ['1440x900', 1440, 900],
  ['1920x1080', 1920, 1080],
  ['768x1024', 768, 1024],
  ['390x844', 390, 844],
];
const THEMES = ['light', 'dark'];
const REQUIRED_FULL_PAGE = new Set(['1280x800', '1920x1080', '768x1024']);

function esc(text) {
  return String(text)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function labelSvg(width, height, title, subtitle, theme) {
  const light = theme === 'light';
  const bg = light ? '#eef3fa' : '#0b1524';
  const fg = light ? '#142033' : '#e9f2fc';
  const muted = light ? '#53627a' : '#9fb1c8';
  return Buffer.from(`<svg width="${width}" height="${height}" xmlns="http://www.w3.org/2000/svg">
    <rect width="100%" height="100%" fill="${bg}"/>
    <text x="10" y="20" font-family="PingFang SC, Hiragino Sans GB, Noto Sans CJK SC, Arial, sans-serif" font-size="13" font-weight="600" fill="${fg}">${esc(title)}</text>
    <text x="${width - 10}" y="20" text-anchor="end" font-family="PingFang SC, Arial, sans-serif" font-size="10" fill="${muted}">${esc(subtitle)}</text>
  </svg>`);
}

async function makeViewportSheet(kind, viewport, width, height, theme) {
  const cols = 4;
  const gap = 12;
  const labelH = 30;
  const tileW = 328;
  const imageH = Math.round(tileW * height / width);
  const cellH = labelH + imageH;
  const rows = 2;
  const sheetW = cols * tileW + (cols - 1) * gap + gap * 2;
  const sheetH = rows * cellH + (rows - 1) * gap + gap * 2;
  const composites = [];

  for (let i = 0; i < PAGES.length; i += 1) {
    const [page, name] = PAGES[i];
    const col = i % cols;
    const row = Math.floor(i / cols);
    const left = gap + col * (tileW + gap);
    const top = gap + row * (cellH + gap);
    const file = kind === 'top'
      ? path.join(SHOTS, `${page}__${theme}__${viewport}.png`)
      : path.join(BOTTOM, `${page}__${theme}__${viewport}__bottom.png`);
    const image = await sharp(file)
      .resize({ width: tileW, height: imageH, fit: 'fill', kernel: sharp.kernel.lanczos3 })
      .png()
      .toBuffer();
    composites.push({ input: image, left, top: top + labelH });
    composites.push({
      input: labelSvg(tileW, labelH, `${page} ${name}`, `${viewport} · ${theme} · ${kind}`, theme),
      left,
      top,
    });
  }

  const out = path.join(REVIEW, `${kind}__${viewport}__${theme}.jpg`);
  await sharp({
    create: {
      width: sheetW,
      height: sheetH,
      channels: 3,
      background: theme === 'light' ? '#dbe5f0' : '#06101d',
    },
  })
    .composite(composites)
    .jpeg({ quality: 84, chromaSubsampling: '4:4:4', mozjpeg: true })
    .toFile(out);
  return { file: path.basename(out), width: sheetW, height: sheetH, bytes: fs.statSync(out).size };
}

async function makeFullPageSheet(viewport, width, height, theme) {
  const gap = 14;
  const labelH = 32;
  const maxTileW = 270;
  const maxTileH = 2450;
  const tiles = [];

  for (let i = 0; i < PAGES.length; i += 1) {
    const [page, name] = PAGES[i];
    const file = path.join(SHOTS, `${page}__${theme}__${viewport}.png`);
    const meta = await sharp(file).metadata();
    const scale = Math.min(maxTileW / meta.width, maxTileH / meta.height);
    const tileW = Math.max(1, Math.round(meta.width * scale));
    const tileH = Math.max(1, Math.round(meta.height * scale));
    const tileLeft = gap + i * (maxTileW + gap) + Math.round((maxTileW - tileW) / 2);
    const image = await sharp(file)
      .resize({ width: tileW, height: tileH, fit: 'fill', kernel: sharp.kernel.lanczos3 })
      .sharpen({ sigma: 0.35 })
      .png()
      .toBuffer();
    tiles.push({ page, name, meta, image, tileLeft, tileH });
  }

  const contentMaxH = Math.max(...tiles.map((t) => t.tileH));
  const sheetW = PAGES.length * maxTileW + (PAGES.length - 1) * gap + gap * 2;
  const sheetH = labelH + contentMaxH + gap * 2;
  const composites = [];
  for (let i = 0; i < tiles.length; i += 1) {
    const tile = tiles[i];
    composites.push({ input: tile.image, left: tile.tileLeft, top: gap + labelH });
    composites.push({
      input: labelSvg(maxTileW, labelH, `${tile.page} ${tile.name}`, `${tile.meta.width}×${tile.meta.height}`, theme),
      left: gap + i * (maxTileW + gap),
      top: gap,
    });
  }

  const out = path.join(REVIEW, `fullpage-overview__${viewport}__${theme}.jpg`);
  await sharp({
    create: {
      width: sheetW,
      height: sheetH,
      channels: 3,
      background: theme === 'light' ? '#dbe5f0' : '#06101d',
    },
  })
    .composite(composites)
    .jpeg({ quality: 80, chromaSubsampling: '4:4:4', mozjpeg: true })
    .toFile(out);
  return { file: path.basename(out), width: sheetW, height: sheetH, bytes: fs.statSync(out).size };
}

(async () => {
  const outputs = [];
  for (const [viewport, width, height] of VIEWPORTS) {
    for (const theme of THEMES) {
      outputs.push(await makeViewportSheet('top', viewport, width, height, theme));
      outputs.push(await makeViewportSheet('bottom', viewport, width, height, theme));
      if (REQUIRED_FULL_PAGE.has(viewport)) {
        outputs.push(await makeFullPageSheet(viewport, width, height, theme));
      }
    }
  }
  const manifest = {
    generatedAt: new Date().toISOString(),
    source: SOURCE_LABEL,
    note: 'Top/bottom sheets cover all five viewports. Full-page overview strips cover 1280, 1920 and 768 in both themes.',
    files: outputs,
  };
  fs.writeFileSync(path.join(REVIEW, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
  console.log(JSON.stringify({ count: outputs.length, bytes: outputs.reduce((n, o) => n + o.bytes, 0), outputs }, null, 2));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
