'use strict';
const { chromium } = require('playwright');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const BASE=process.env.BASE_URL||'http://127.0.0.1:3100';
const OUT=path.join(process.env.OUT_DIR||path.join(os.tmpdir(),'qp013-evidence','QP-013-real-viewport-matrix-20261205'),'responsive');
fs.mkdirSync(OUT,{recursive:true});
const SOURCE={
  commit:(process.env.QP013_SOURCE_COMMIT||'').trim()||null,
  fingerprint:(process.env.QP013_SOURCE_FINGERPRINT||'').trim()||null,
  dirty:(['1','true','yes'].includes((process.env.QP013_SOURCE_DIRTY||'').trim().toLowerCase())
    ? true
    : (['0','false','no'].includes((process.env.QP013_SOURCE_DIRTY||'').trim().toLowerCase()) ? false : null)),
};
const VIEWPORTS=[{id:'768x1024',width:768,height:1024,mobile:false},{id:'390x844',width:390,height:844,mobile:true}];
const THEMES=['light','dark'];
const INTERACTION_TIMEOUT_MS=120000;
const ONLY=new Set((process.env.QP013_ONLY||'').split(',').map(v=>v.trim()).filter(Boolean));

async function ctx(browser, vp, theme){
  const c=await browser.newContext({viewport:{width:vp.width,height:vp.height},deviceScaleFactor:1,colorScheme:theme,isMobile:vp.mobile,hasTouch:vp.mobile,reducedMotion:'reduce'});
  await c.addInitScript(({theme})=>{localStorage.setItem('qp.quickStartDismissed','1');localStorage.setItem('qp.theme',theme);localStorage.setItem('qp.privacyMask','0');localStorage.setItem('qp.marketColors','cn')},{theme});
  return c;
}
async function settle(page){
  await page.waitForSelector('h1',{timeout:120000});
  await page.waitForLoadState('networkidle',{timeout:15000}).catch(()=>{});
  await page.evaluate(()=>document.fonts?.ready).catch(()=>{});
  await page.waitForTimeout(5000);
  const end=Date.now()+90000;
  while(Date.now()<end){
    const n=await page.evaluate(()=>[...document.querySelectorAll('[aria-busy="true"],.glacier-skeleton')].filter(el=>{const r=el.getBoundingClientRect();return r.width>1&&r.height>1}).length).catch(()=>0);
    if(n===0) break;
    await page.waitForTimeout(300);
  }
  await page.waitForTimeout(4000);
}
function watchBrowserHealth(page){
  const health={staticHttpErrors:[],apiResponses:[],apiHttpErrors:[],pageErrors:[]};
  page.on('pageerror',e=>health.pageErrors.push(String(e).slice(0,500)));
  page.on('response',async r=>{
    try{
      const u=new URL(r.url());
      if(u.pathname.startsWith('/_next/static/')&&r.status()>=400){
        health.staticHttpErrors.push({status:r.status(),path:u.pathname});
      }
      if(u.pathname.startsWith('/api/')||u.pathname.includes('/api/screener/')){
        const entry={status:r.status(),method:r.request().method(),path:u.pathname};
        health.apiResponses.push(entry);
        if(r.status()>=400){
          let body='';
          try{body=(await r.text()).slice(0,1200)}catch{}
          health.apiHttpErrors.push({...entry,body});
        }
      }
    }catch{}
  });
  return health;
}
async function clickUntilVisible(page,trigger,target){
  const deadline=Date.now()+INTERACTION_TIMEOUT_MS;
  let attempts=0;
  while(Date.now()<deadline){
    attempts++;
    await trigger.click({timeout:5000}).catch(()=>{});
    if(await target.isVisible().catch(()=>false)) return {visible:true,attempts};
    await page.waitForTimeout(500);
  }
  return {visible:false,attempts};
}
async function waitForScreenerReady(page,health){
  const deadline=Date.now()+INTERACTION_TIMEOUT_MS;
  let lastText='';
  while(Date.now()<deadline){
    lastText=await page.locator('[data-design-region="筛选结果"]').textContent().catch(()=> '');
    const rows=await page.locator('[data-design-region="筛选结果"] table tbody tr').count().catch(()=>0);
    const scan=health.apiResponses.filter(r=>r.path.includes('/api/screener/scan'));
    if(rows>0) return {rows,scan,lastText};
    if(scan.some(r=>r.status>=400)){
      return {rows,scan,lastText};
    }
    await page.waitForTimeout(500);
  }
  return {rows:await page.locator('[data-design-region="筛选结果"] table tbody tr').count().catch(()=>0),scan:health.apiResponses.filter(r=>r.path.includes('/api/screener/scan')),lastText};
}
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--disable-gpu']});
 const results=[];
 for(const vp of VIEWPORTS) for(const theme of THEMES){
   // Trend: narrow-screen analysis column must be reachable in the drawer.
   if(!ONLY.size||ONLY.has('trend')){
     const c=await ctx(browser,vp,theme); const p=await c.newPage();
     const health=watchBrowserHealth(p); const errors=health.pageErrors;
     await p.goto(BASE+'/trend',{waitUntil:'domcontentloaded',timeout:70000}); await settle(p);
     const trigger=p.getByRole('button',{name:'打开趋势与动量分析面板'});
     const triggerVisible=await trigger.isVisible().catch(()=>false);
     const before={url:p.url(),scrollHeight:await p.evaluate(()=>document.documentElement.scrollHeight),regionVisible:await p.locator('[data-design-region="趋势与动量"]:visible').count().catch(()=>0)};
     const dialog=p.getByRole('dialog',{name:'趋势与动量'});
     const interaction=triggerVisible?await clickUntilVisible(p,trigger,dialog):{visible:false,attempts:0};
     const dialogVisible=await dialog.isVisible().catch(()=>false);
     const heading=dialogVisible?await dialog.getByRole('heading',{name:'趋势与动量'}).first().textContent().catch(()=>null):null;
     const drawer=await p.evaluate(()=>{
       const d=document.querySelector('[role="dialog"][aria-label="趋势与动量"]');
       if(!d) return null;
       const r=d.getBoundingClientRect();
       const scrollables=[...d.querySelectorAll('*')].filter(el=>{const s=getComputedStyle(el);const rr=el.getBoundingClientRect();return rr.width>100&&rr.height>100&&['auto','scroll'].includes(s.overflowY)&&el.scrollHeight>el.clientHeight+4}).map(el=>({tag:el.tagName,clientHeight:el.clientHeight,scrollHeight:el.scrollHeight,class:(el.getAttribute('class')||'').slice(0,100)}));
       return {rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)},bodyOverflow:getComputedStyle(document.body).overflowY,scrollables,widthOK:r.width<=window.innerWidth,heightOK:Math.abs(r.height-window.innerHeight)<=2};
     });
     const file=`02-trend__drawer__${theme}__${vp.id}.png`;
     await p.screenshot({path:path.join(OUT,file),animations:'disabled',caret:'hide'});
     results.push({check:'trend-analysis-drawer',viewport:vp.id,theme,triggerVisible,interaction,before,dialogVisible,heading,drawer,errors,staticHttpErrors:health.staticHttpErrors,apiHttpErrors:health.apiHttpErrors,file,passed:Boolean(triggerVisible&&interaction.visible&&dialogVisible&&drawer&&drawer.widthOK&&drawer.heightOK&&health.staticHttpErrors.length===0)});
     await c.close();
   }
   // Screener: on 390 the preview column is not mounted; a row must open the standalone stock detail.
   if(vp.id==='390x844'&&(!ONLY.size||ONLY.has('screener'))){
     const c=await ctx(browser,vp,theme); const p=await c.newPage();
     const health=watchBrowserHealth(p); const errors=health.pageErrors; const consoleErrors=[]; p.on('console',m=>{if(m.type()==='error'&&!/ERR_ABORTED/.test(m.text()))consoleErrors.push(m.text().slice(0,300))});
     await p.goto(BASE+'/screener',{waitUntil:'domcontentloaded',timeout:70000});
     await p.waitForSelector('h1',{timeout:70000});
     const ready=await waitForScreenerReady(p,health);
     const previewVisible=await p.locator('[data-design-region="标的预览"]:visible').count().catch(()=>0);
     const row=p.locator('[data-design-region="筛选结果"] table tbody tr').first();
     const rowCount=ready.rows;
     let clicked=false, navigation=null, detailTitle=null;
     if(rowCount>0){
       clicked=true;
       await row.click({position:{x:120,y:20}}).catch(async()=>{await row.click().catch(()=>{clicked=false})});
       await p.waitForURL(/\/stock\//,{timeout:30000}).catch(()=>{});
       await p.waitForSelector('h1',{timeout:30000}).catch(()=>{});
       detailTitle=await p.locator('h1').first().textContent().catch(()=>null);
       navigation=new URL(p.url()).pathname;
     }
     const file=`01-screener__standalone-detail__${theme}__390x844.png`;
     await p.screenshot({path:path.join(OUT,file),animations:'disabled',caret:'hide'});
     results.push({check:'screener-standalone-detail',viewport:vp.id,theme,previewVisible,rowCount,scanResponses:ready.scan,clicked,navigation,detailTitle,errors,consoleErrors,staticHttpErrors:health.staticHttpErrors,apiHttpErrors:health.apiHttpErrors,file,passed:Boolean(previewVisible===0&&rowCount>0&&clicked&&navigation&&navigation.startsWith('/stock/')&&health.staticHttpErrors.length===0)});
     await c.close();
   }
 }
 await browser.close();
 fs.writeFileSync(path.join(OUT,'checks.json'),JSON.stringify({baseUrl:BASE,source:SOURCE,generatedAt:new Date().toISOString(),results},null,2));
 console.log(JSON.stringify({count:results.length,passed:results.filter(r=>r.passed).length,results},null,2));
})().catch(e=>{console.error(e);process.exit(1)});
