'use strict';
const { chromium } = require('playwright');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:3100';
const OUT = process.env.OUT_DIR || path.join(os.tmpdir(), 'qp013-evidence', 'QP-013-real-viewport-matrix-20261205');
const SHOTS = path.join(OUT, 'screenshots');
const BOTTOM = path.join(OUT, 'bottom');
const PARTIAL = path.join(OUT, 'partials');
for (const d of [OUT, SHOTS, BOTTOM, PARTIAL]) fs.mkdirSync(d, { recursive: true });

const ALL_PAGES = [
  { id: '00-home', name: '投资工作台', route: '/', required: ['市场概览','今日要闻与智能预警','自选股','行业表现','策略表现','风险概览'] },
  { id: '01-screener', name: '选股雷达', route: '/screener', required: ['筛选条件','筛选结果','标的预览'] },
  { id: '02-trend', name: 'K线趋势', route: '/trend', required: ['自选股','K线图与成交量','趋势与动量','交易信号'] },
  { id: '03-research', name: '投研分析', route: '/predictions?view=report&symbol=NVDA', required: ['核心结论','投资论证','五维量化体检','证据与来源','情景分析'] },
  { id: '04-strategy', name: '策略中心', route: '/strategy', required: ['策略入口','回测配置','回测结果','净值曲线','回撤走势','成交记录'] },
  { id: '05-signals', name: '信号中心', route: '/signals', required: ['正式交易信号','研究观察','风险提醒','模拟成交','信号列表','信号详情'] },
  { id: '06-trading', name: '模拟交易', route: '/trading', required: ['模拟账户','组合净值','市场配置','风险指标','运行中策略','模拟持仓','模拟成交'] },
  { id: '07-settings', name: '系统设置', route: '/settings', required: ['设置分类','外观与显示','数据服务状态','账户与权限'] },
];
const VIEWPORTS = [
  { id: '1280x800', width: 1280, height: 800, mobile: false },
  { id: '1440x900', width: 1440, height: 900, mobile: false },
  { id: '1920x1080', width: 1920, height: 1080, mobile: false },
  { id: '768x1024', width: 768, height: 1024, mobile: false },
  { id: '390x844', width: 390, height: 844, mobile: true },
];
const THEMES = ['light','dark'];
const FILTER = (process.env.ONLY_PAGES || '').split(',').map(s=>s.trim()).filter(Boolean);
const PAGES = FILTER.length ? ALL_PAGES.filter(p=>FILTER.includes(p.id)) : ALL_PAGES;
const VFILTER = (process.env.ONLY_VIEWPORTS || '').split(',').map(s=>s.trim()).filter(Boolean);
const VPS = VFILTER.length ? VIEWPORTS.filter(v=>VFILTER.includes(v.id)) : VIEWPORTS;
const CONCURRENCY = Math.max(1, Number(process.env.CONCURRENCY || 2));
const FORCE = process.env.FORCE === '1';
const SETTLE_MS = Number(process.env.SETTLE_MS || 8000);
const WAIT_TIMEOUT = Number(process.env.WAIT_TIMEOUT || 180000);
const SOURCE_COMMIT = (process.env.QP013_SOURCE_COMMIT || '').trim() || null;
const SOURCE_FINGERPRINT = (process.env.QP013_SOURCE_FINGERPRINT || '').trim() || null;
const SOURCE_DIRTY_RAW = (process.env.QP013_SOURCE_DIRTY || '').trim().toLowerCase();
const SOURCE_DIRTY = ['1','true','yes'].includes(SOURCE_DIRTY_RAW)
  ? true
  : (['0','false','no'].includes(SOURCE_DIRTY_RAW) ? false : null);

function safeUrl(u){
  try { const x = new URL(u); return x.origin + x.pathname; } catch { return String(u).slice(0,300); }
}
function pngSize(file){
  const b = fs.readFileSync(file);
  if (b.toString('ascii',1,4) !== 'PNG') return null;
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
}
function sha256(file){ return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'); }

async function waitForStable(page, label){
  await page.waitForSelector('h1', { timeout: WAIT_TIMEOUT }).catch(()=>{});
  await page.evaluate(()=>document.fonts?.ready).catch(()=>{});
  // Let the first data requests and chart modules mount.
  await page.waitForTimeout(1500);
  const deadline = Date.now() + 120000;
  let quietSince = 0;
  while (Date.now() < deadline) {
    const pending = await page.evaluate(()=>{
      const visible = el => { const r=el.getBoundingClientRect(); const s=getComputedStyle(el); return r.width>1 && r.height>1 && s.display!=='none' && s.visibility!=='hidden'; };
      return [...document.querySelectorAll('[aria-busy="true"], .glacier-skeleton')].filter(visible).length;
    }).catch(()=>0);
    if (pending === 0) { if (!quietSince) quietSince = Date.now(); if (Date.now()-quietSince >= 1200) break; }
    else quietSince = 0;
    await page.waitForTimeout(250);
  }
  if (label.startsWith('01-screener')) {
    await page.waitForFunction(() => {
      const region = document.querySelector('[data-design-region="筛选结果"]');
      return !region || !/正在扫描/.test(region.textContent || '');
    }, { timeout: 120000 }).catch(()=>{});
  }
  // Trigger lazy/intersection-mounted sections with a full-page pass.
  await page.evaluate(async()=>{
    const step = Math.max(360, Math.floor(window.innerHeight * 0.8));
    const max = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
    for (let y=0; y<=max; y+=step) { window.scrollTo(0,y); await new Promise(r=>setTimeout(r,35)); }
    window.scrollTo(0,0);
  }).catch(()=>{});
  await page.waitForTimeout(700);
  const deadline2 = Date.now() + 60000;
  while (Date.now() < deadline2) {
    const pending = await page.evaluate(()=>{
      const visible = el => { const r=el.getBoundingClientRect(); const s=getComputedStyle(el); return r.width>1 && r.height>1 && s.display!=='none' && s.visibility!=='hidden'; };
      return [...document.querySelectorAll('[aria-busy="true"], .glacier-skeleton')].filter(visible).length;
    }).catch(()=>0);
    if (pending === 0) break;
    await page.waitForTimeout(300);
  }
  await page.waitForTimeout(SETTLE_MS);
  const onboarding = page.locator('[data-testid="onboarding-guide"]');
  if (await onboarding.count()) {
    const skip = onboarding.getByRole('button', { name: /跳过新手引导/ });
    if (await skip.isVisible().catch(()=>false)) await skip.click().catch(()=>{});
  }
}

async function measure(page, pageDef, vp, theme, health){
  const base = await page.evaluate(({required, theme, vp}) => {
    const round = n => Math.round(n);
    const rect = el => { if(!el) return null; const r=el.getBoundingClientRect(); return {x:round(r.x),y:round(r.y),width:round(r.width),height:round(r.height),right:round(r.right),bottom:round(r.bottom)}; };
    const visible = el => {
      if (!el) return false; const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
      return r.width>1 && r.height>1 && s.display!=='none' && s.visibility!=='hidden' && Number(s.opacity||'1')>0 && !el.closest('[aria-hidden="true"]');
    };
    const css = el => el ? getComputedStyle(el) : null;
    const main = document.querySelector('main#main');
    const de = document.documentElement;
    const body = document.body;
    const topbarMarker = document.querySelector('[data-design-shell="topbar"]');
    const topbar = (topbarMarker && visible(topbarMarker))
      ? topbarMarker
      : (Array.from(document.querySelectorAll('header')).find(visible) || null);
    const sidebar = document.querySelector('[data-design-shell="sidebar"]');
    const footer = document.querySelector('footer');
    const mainDirect = main ? Array.from(main.children).filter(visible) : [];

    // Visible required-region markers, including their DOM parent marker (to exclude parent/child false overlaps).
    const markers = Array.from(document.querySelectorAll('[data-design-region]')).filter(visible).map((el, idx) => {
      const name = (el.getAttribute('data-design-region')||'').trim();
      let parent = null;
      let p = el.parentElement;
      while (p) { const pn = p.getAttribute && p.getAttribute('data-design-region'); if (pn) { parent = pn.trim(); break; } p = p.parentElement; }
      el.__qpMarkerId = idx;
      return { idx, name, parent, ...rect(el) };
    });
    const markerCounts = {};
    for (const m of markers) markerCounts[m.name] = (markerCounts[m.name]||0)+1;
    const duplicateRegions = Object.entries(markerCounts).filter(([,n])=>n>1).map(([name,count])=>({name,count}));
    const regionResolved = required.map(name => {
      const list = markers.filter(m=>m.name===name);
      return { name, count: list.length, box: list[0] ? {x:list[0].x,y:list[0].y,width:list[0].width,height:list[0].height,right:list[0].right,bottom:list[0].bottom} : null };
    });
    const missingRegions = regionResolved.filter(r=>!r.box).map(r=>r.name);

    // Sibling/independent marker overlap. Parent-child containment is not a visual overlap.
    const overlaps = [];
    for (let i=0; i<markers.length; i++) for (let j=i+1; j<markers.length; j++) {
      const a=markers[i], b=markers[j];
      if (a.name===b.name) continue;
      if (a.parent===b.name || b.parent===a.name) continue;
      const w = Math.min(a.right,b.right)-Math.max(a.x,b.x);
      const h = Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y);
      if (w>1 && h>1) overlaps.push({a:a.name,b:b.name,overlapWidth:round(w),overlapHeight:round(h)});
    }

    // Horizontal overflow & offending visible elements.
    const clientWidth = de.clientWidth;
    const scrollWidth = de.scrollWidth;
    const offenders = [];
    if (scrollWidth > clientWidth+1) {
      for (const el of Array.from(document.querySelectorAll('body *'))) {
        if (!visible(el)) continue;
        const r=el.getBoundingClientRect();
        if (r.right <= clientWidth+1) continue;
        const s=getComputedStyle(el);
        // Allow intentional internal horizontal scrollers/tables, but still list them.
        const cls=(el.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,120);
        offenders.push({tag:el.tagName.toLowerCase(),class:cls,right:round(r.right),overflowX:s.overflowX});
        if (offenders.length>=8) break;
      }
    }

    // Major layout grids: same-row child top alignment and bottom imbalance.
    const mainW = main ? main.getBoundingClientRect().width : clientWidth;
    const majorGrids = [];
    for (const g of Array.from(main ? main.querySelectorAll('div') : [])) {
      if (!visible(g)) continue;
      const s = getComputedStyle(g);
      if (s.display !== 'grid') continue;
      const gr = g.getBoundingClientRect();
      if (gr.width < mainW*0.55) continue;
      const children = Array.from(g.children).filter(visible).map(el=>{
        const r=el.getBoundingClientRect();
        return {tag:el.tagName.toLowerCase(),class:(el.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,140),x:round(r.x),y:round(r.y),width:round(r.width),height:round(r.height),bottom:round(r.bottom)};
      }).filter(c=>c.height>=80 && c.width>=60);
      if (children.length < 2) continue;
      // Group children whose top edge is on the same visual row (allow subpixel/2px text differences).
      const rows = [];
      for (const c of children) {
        let row = rows.find(r=>Math.abs(r.top-c.y)<=2);
        if (!row) { row={top:c.y, children:[]}; rows.push(row); }
        row.children.push(c);
      }
      for (const row of rows) {
        if (row.children.length < 2) continue;
        const tops = row.children.map(c=>c.y);
        const bottoms = row.children.map(c=>c.bottom);
        const widths = row.children.map(c=>c.width);
        if (Math.max(...widths) < mainW*0.15) continue;
        majorGrids.push({
          gridClass:(g.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,160),
          top:round(gr.y), width:round(gr.width), columns:row.children.length,
          topDelta:Math.max(...tops)-Math.min(...tops),
          bottomDelta:Math.max(...bottoms)-Math.min(...bottoms),
          childWidths:widths,
          childHeights:row.children.map(c=>c.height),
        });
      }
    }
    const rowTopViolations = majorGrids.filter(g=>g.topDelta>2);
    const columnImbalances = majorGrids.filter(g=>g.bottomDelta>200);
    const maxGridBottomDelta = majorGrids.length ? Math.max(...majorGrids.map(g=>g.bottomDelta)) : 0;

    // Top-level rows and inter-row vertical gaps.
    let pageRoot = null;
    if (main) {
      const chain = [main, ...mainDirect];
      // Most pages: main > max-width wrapper > space-y root. Find the deepest single-child chain with >=2 visible children.
      let cur = main.firstElementChild;
      while (cur && cur.children.length === 1 && visible(cur)) cur = cur.firstElementChild;
      if (cur && Array.from(cur.children).filter(visible).length >= 2) pageRoot = cur;
      if (!pageRoot) pageRoot = mainDirect[0] || main;
    }
    const topRows = pageRoot ? Array.from(pageRoot.children).filter(visible).map(el=>{
      const r=el.getBoundingClientRect();
      return {tag:el.tagName.toLowerCase(),class:(el.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,140),x:round(r.x),y:round(r.y),width:round(r.width),height:round(r.height),bottom:round(r.bottom)};
    }).filter(r=>r.height>20 && r.width>30) : [];
    const rowGaps = [];
    for (let i=0;i<topRows.length-1;i++) {
      const a=topRows[i], b=topRows[i+1];
      const overlapX=Math.min(a.x+a.width,b.x+b.width)-Math.max(a.x,b.x);
      if (overlapX<=0) continue;
      if (b.y - a.bottom > 200) rowGaps.push({fromClass:a.class,toClass:b.class,gap:b.y-a.bottom});
    }

    // Scroll containers (vertical) and shell double-scroll diagnosis.
    const scrollables = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      if (!visible(el)) continue;
      const s=getComputedStyle(el);
      if (!['auto','scroll'].includes(s.overflowY)) continue;
      if (el.scrollHeight > el.clientHeight+4 && el.clientHeight>=120) {
        scrollables.push({tag:el.tagName.toLowerCase(),class:(el.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,140),clientHeight:el.clientHeight,scrollHeight:el.scrollHeight,overflowY:s.overflowY});
      }
      if (scrollables.length>=12) break;
    }
    const mainScrollable = main ? (['auto','scroll'].includes(getComputedStyle(main).overflowY) && main.scrollHeight>main.clientHeight+4) : false;
    const shellAncestors = [];
    let p = main;
    while (p && p !== body) {
      if (visible(p) && ['auto','scroll'].includes(getComputedStyle(p).overflowY) && p.scrollHeight>p.clientHeight+4) {
        shellAncestors.push({tag:p.tagName.toLowerCase(),id:p.id||'',class:(p.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,120),clientHeight:p.clientHeight,scrollHeight:p.scrollHeight});
      }
      p=p.parentElement;
    }
    const bodyScrollable = body.scrollHeight > window.innerHeight + 2;
    const doubleBodyScroll = bodyScrollable && (mainScrollable || shellAncestors.length>0) && vp.width < 1024;

    // Topbar internals (overflow / child overlap).
    const topbarRect=rect(topbar), topbarScroll = topbar ? {scrollWidth:topbar.scrollWidth,clientWidth:topbar.clientWidth} : null;
    const topbarChildren = topbar ? Array.from(topbar.querySelectorAll('a,button,input,[role="button"]')).filter(visible).map(el=>{
      const r=el.getBoundingClientRect();
      return {tag:el.tagName.toLowerCase(),x:round(r.x),y:round(r.y),width:round(r.width),height:round(r.height),text:(el.getAttribute('aria-label')||el.textContent||'').replace(/\s+/g,' ').trim().slice(0,40)};
    }) : [];

    // Light-theme palette sanity.
    const bodyBg = css(body)?.backgroundColor || '';
    const htmlBg = css(de)?.backgroundColor || '';

    return {
      title:document.title, h1:(document.querySelector('h1')?.textContent||'').replace(/\s+/g,' ').trim(), lang:de.lang,
      themeAttr:de.dataset.theme||'', colorScheme:theme,
      viewport:{innerWidth:window.innerWidth,innerHeight:window.innerHeight,dpr:window.devicePixelRatio,screenWidth:screen.width,screenHeight:screen.height},
      document:{scrollWidth,clientWidth,scrollHeight:de.scrollHeight,clientHeight:de.clientHeight,overflowPx:Math.max(0,scrollWidth-clientWidth)},
      body:{scrollWidth:body.scrollWidth,clientWidth:body.clientWidth,scrollHeight:body.scrollHeight,clientHeight:body.clientHeight},
      colors:{bodyBg,htmlBg,bodyColor:css(body)?.color||'',mainBg:css(main)?.backgroundColor||'',cardBg:css(document.querySelector('.glass-card'))?.backgroundColor||''},
      shell:{topbar:topbarRect,sidebar:sidebar?rect(sidebar):null,main:main?rect(main):null,footer:rect(footer),topbarScroll,topbarChildren,mainScrollable,shellAncestors},
      regions:markers.map(m=>({name:m.name,parent:m.parent,x:m.x,y:m.y,width:m.width,height:m.height,right:m.right,bottom:m.bottom})),
      requiredRegions:regionResolved, missingRegions, duplicateRegions,
      overlaps, overflowOffenders:offenders,
      majorGrids, rowTopViolations, columnImbalances, maxGridBottomDelta,
      pageRootClass:pageRoot?(pageRoot.getAttribute('class')||'').replace(/\s+/g,' ').slice(0,160):'',
      topRows, rowGapsOver200:rowGaps,
      scrollables, doubleBodyScroll,
      busyCount:Array.from(document.querySelectorAll('[aria-busy="true"]')).filter(visible).length,
      skeletonCount:Array.from(document.querySelectorAll('.glacier-skeleton')).filter(visible).length,
      onboardingVisible:!!(document.querySelector('[data-testid="onboarding-guide"]')),
    };
  }, {required: pageDef.required, theme, vp});

  // Bottom-state check: scroll to the absolute end and inspect footer / last content.
  await page.evaluate(()=>window.scrollTo(0, document.documentElement.scrollHeight));
  await page.waitForTimeout(500);
  const bottom = await page.evaluate(()=>{
    const round=n=>Math.round(n);
    const rect=el=>{if(!el)return null;const r=el.getBoundingClientRect();return{x:round(r.x),y:round(r.y),width:round(r.width),height:round(r.height),bottom:round(r.bottom)}};
    const footer=document.querySelector('footer');
    const main=document.querySelector('main#main');
    const topbar=document.querySelector('[data-design-shell="topbar"]');
    const last = main ? Array.from(main.querySelectorAll('*')).filter(el=>{const r=el.getBoundingClientRect();const s=getComputedStyle(el);return r.width>20&&r.height>10&&s.display!=='none'&&s.visibility!=='hidden'&&!el.matches('script,style')}).sort((a,b)=>b.getBoundingClientRect().bottom-a.getBoundingClientRect().bottom)[0] : null;
    const fr=rect(footer), tr=rect(topbar), lr=rect(last), mr=rect(main);
    const atBottom = Math.abs((window.scrollY+window.innerHeight)-document.documentElement.scrollHeight)<=2;
    return {scrollY:round(window.scrollY),atBottom,footer:fr,lastContent:lr,main:mr,viewport:{width:window.innerWidth,height:window.innerHeight},
      footerVisible:!!(fr && fr.y < window.innerHeight && fr.y+fr.height <= window.innerHeight+2 && fr.y+fr.height>0),
      footerBelowTopbar:!!(fr&&tr&&fr.y>=tr.y+tr.height-1),
      footerGapAfterContent: fr&&lr?fr.y-lr.bottom:null,
      footerWithinPage: fr?fr.y+fr.height<=document.documentElement.scrollHeight+2:null};
  });
  await page.screenshot({path: path.join(BOTTOM, `${pageDef.id}__${theme}__${vp.id}__bottom.png`), animations:'disabled', caret:'hide' });
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.waitForTimeout(300);

  let fullPath = path.join(SHOTS, `${pageDef.id}__${theme}__${vp.id}.png`);
  let beforeH = await page.evaluate(()=>document.documentElement.scrollHeight);
  await page.screenshot({path:fullPath, fullPage:true, animations:'disabled', caret:'hide'});
  let afterH = await page.evaluate(()=>document.documentElement.scrollHeight);
  let retries = 0;
  if (Math.abs(afterH-beforeH) > Math.max(30, beforeH*0.02)) {
    retries++;
    await page.waitForTimeout(1500);
    await page.screenshot({path:fullPath, fullPage:true, animations:'disabled', caret:'hide'});
    afterH = await page.evaluate(()=>document.documentElement.scrollHeight);
  }
  const size = pngSize(fullPath);
  return {
    page:pageDef.id, name:pageDef.name, route:pageDef.route, theme, viewport:vp.id, viewportPx:{width:vp.width,height:vp.height}, mobileEmulation:vp.mobile,
    url:page.url(), httpStatus:health.docStatus,
    screenshot:{file:`screenshots/${path.basename(fullPath)}`, width:size?.width??null, height:size?.height??null, bytes:fs.statSync(fullPath).size, sha256:sha256(fullPath), expectedWidth:vp.width, expectedFullPageHeight:afterH, heightMatches:size?Math.abs(size.height-afterH)<=2:false, retries},
    bottomScreenshot:{file:`bottom/${path.basename(fullPath).replace('.png','__bottom.png')}`, bytes:fs.statSync(path.join(BOTTOM, `${pageDef.id}__${theme}__${vp.id}__bottom.png`)).size},
    errors:{pageErrors:health.pageErrors, consoleErrors:health.consoleErrors, httpErrors:health.httpErrors, requestFailures:health.requestFailures, errorCount:health.pageErrors.length+health.consoleErrors.length+health.httpErrors.length+health.requestFailures.length},
    requests:{apiResponses:health.apiResponses, apiHttpErrors:health.apiHttpErrors, api5xx:health.api5xx},
    metrics:{...base,bottom,scrollHeightAfterScreenshot:afterH},
    generatedAt:new Date().toISOString(),
  };
}

async function captureOne(browser, pageDef, vp, theme){
  const key = `${pageDef.id}__${theme}__${vp.id}`;
  const partial = path.join(PARTIAL, `${key}.json`);
  if (!FORCE && fs.existsSync(partial)) {
    try { const j=JSON.parse(fs.readFileSync(partial,'utf8')); if (j && j.page===pageDef.id && fs.existsSync(path.join(OUT,j.screenshot.file))) return j; } catch {}
  }
  const context = await browser.newContext({
    viewport:{width:vp.width,height:vp.height}, deviceScaleFactor:1, colorScheme:theme,
    isMobile:vp.mobile, hasTouch:vp.mobile, reducedMotion:'reduce'
  });
  await context.addInitScript(({theme})=>{
    try {
      localStorage.setItem('qp.quickStartDismissed','1');
      localStorage.setItem('qp.theme',theme);
      localStorage.setItem('qp.privacyMask','0');
      localStorage.setItem('qp.marketColors','cn');
    } catch {}
  }, {theme});
  const page = await context.newPage();
  const health={docStatus:0,pageErrors:[],consoleErrors:[],httpErrors:[],requestFailures:[],apiResponses:0,apiHttpErrors:[],api5xx:[]};
  page.on('pageerror', e=>health.pageErrors.push(String(e).replace(/\s+/g,' ').slice(0,500)));
  page.on('console', m=>{
    if (m.type()!=='error') return;
    const t=m.text().replace(/\s+/g,' ').trim();
    if (!t) return;
    if (/ERR_ABORTED|favicon\.ico|Failed to load resource: the server responded with a status of 404/i.test(t)) return;
    health.consoleErrors.push(t.slice(0,500));
  });
  page.on('response', r=>{
    try {
      const u=new URL(r.url());
      if (u.pathname.startsWith('/api/')) { health.apiResponses++; if (r.status()>=400) { health.apiHttpErrors.push({status:r.status(),path:u.pathname}); health.httpErrors.push({status:r.status(),path:u.pathname}); } if (r.status()>=500) health.api5xx.push({status:r.status(),path:u.pathname}); }
      if (r.request().resourceType()==='document') { health.docStatus=r.status(); if (r.status()>=400) health.httpErrors.push({status:r.status(),path:u.pathname}); }
    } catch {}
  });
  page.on('requestfailed', r=>{
    const err=r.failure()?.errorText||'';
    if (/ERR_ABORTED|NS_BINDING_ABORTED/i.test(err)) return;
    try { const u=new URL(r.url()); if (u.pathname.startsWith('/api/') || r.resourceType()==='document') health.requestFailures.push({error:err,path:u.pathname}); } catch {}
  });
  let result;
  try {
    const resp = await page.goto(BASE+pageDef.route, {waitUntil:'domcontentloaded',timeout:WAIT_TIMEOUT});
    health.docStatus = resp?.status() ?? 0;
    await waitForStable(page, key);
    result = await measure(page, pageDef, vp, theme, health);
    fs.writeFileSync(partial, JSON.stringify(result,null,2));
    console.log(`OK ${key} ${result.screenshot.width}x${result.screenshot.height} errors=${result.errors.errorCount} busy=${result.metrics.busyCount} overflow=${result.metrics.document.overflowPx}`);
  } catch (e) {
    const message=String(e?.stack||e).slice(0,3000);
    result={page:pageDef.id,name:pageDef.name,route:pageDef.route,theme,viewport:vp.id,viewportPx:{width:vp.width,height:vp.height},mobileEmulation:vp.mobile,url:page.url(),httpStatus:health.docStatus,screenshot:null,bottomScreenshot:null,errors:{...health,errorCount:health.pageErrors.length+health.consoleErrors.length+health.httpErrors.length+health.requestFailures.length},fatalError:message,generatedAt:new Date().toISOString()};
    fs.writeFileSync(partial, JSON.stringify(result,null,2));
    console.error(`FAIL ${key}: ${message.split('\n')[0]}`);
  } finally { await context.close(); }
  return result;
}

(async()=>{
  const browser = await chromium.launch({headless:true,args:['--disable-gpu','--disable-dev-shm-usage']});
  const browserVersion=browser.version();
  const tasks=[];
  for (const vp of VPS) for (const theme of THEMES) for (const p of PAGES) tasks.push({p,vp,theme});
  let cursor=0; const results=new Array(tasks.length); let done=0;
  async function worker(id){
    while (true) {
      const i=cursor++; if (i>=tasks.length) break;
      const t=tasks[i];
      results[i]=await captureOne(browser,t.p,t.vp,t.theme);
      done++; if (done%4===0) console.log(`PROGRESS ${done}/${tasks.length}`);
    }
  }
  await Promise.all(Array.from({length:Math.min(CONCURRENCY,tasks.length)},(_,i)=>worker(i)));
  await browser.close();
  fs.writeFileSync(path.join(OUT,'run-meta.json'), JSON.stringify({
    baseUrl:BASE,
    browserVersion,
    generatedAt:new Date().toISOString(),
    source:{commit:SOURCE_COMMIT,fingerprint:SOURCE_FINGERPRINT,dirty:SOURCE_DIRTY},
    backendUrl:(process.env.QP013_BACKEND_URL||'').trim()||null,
    pages:PAGES,
    viewports:VPS,
    themes:THEMES,
    concurrency:CONCURRENCY,
    total:tasks.length,
  },null,2));
  console.log(`DONE ${results.filter(Boolean).length}/${tasks.length}; partials in ${PARTIAL}`);
})().catch(e=>{console.error(e);process.exit(1)});
