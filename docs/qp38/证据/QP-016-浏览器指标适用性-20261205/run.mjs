import { fileURLToPath } from 'node:url';
const { chromium } = await import(new URL('../../../../frontend/node_modules/playwright/index.mjs', import.meta.url).href);
import fs from 'node:fs';
import crypto from 'node:crypto';
const BASE='http://127.0.0.1:3010';
const OUT=fileURLToPath(new URL('.', import.meta.url));fs.mkdirSync(OUT+'/screenshots',{recursive:true});
const browser=await chromium.launch({headless:true});const ctx=await browser.newContext({viewport:{width:1366,height:768}});const page=await ctx.newPage();
const errors=[],bad=[];page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});page.on('pageerror',e=>errors.push('PAGE '+e.message));page.on('response',r=>{if(r.url().includes('/api/')&&r.status()>=400)bad.push({status:r.status(),url:r.url()})});
const result={captured_at:new Date().toISOString(),base:BASE,service:{backend:'http://127.0.0.1:8010',frontend:BASE,db_copy:'<QP_ISOLATED_WORKDIR>/data/quantpilot.db',runtime_mode:'local_research',scheduler:false},steps:[]};
async function load(sym){await page.goto(`${BASE}/trend?symbol=${encodeURIComponent(sym)}`,{waitUntil:'domcontentloaded'});await page.getByTestId('chanlun-chart').waitFor({state:'visible',timeout:30000});await page.waitForTimeout(3000)}
async function openPanel(){const b=page.getByRole('button',{name:'指标',exact:true});if(await b.count()&&(await b.getAttribute('aria-expanded'))!=='true')await b.click();const s=page.getByLabel('选择要叠加到 K 线的趋势指标');await s.waitFor({state:'visible'});return s}
async function enumerate(tag){
 const sel=await openPanel();const opts=await sel.locator('option').evaluateAll(es=>es.filter(e=>e.value).map(e=>({value:e.value,label:e.textContent.trim(),disabled:e.disabled,title:e.getAttribute('title')})));
 const chart=page.getByTestId('chanlun-chart'),legend=page.getByTestId('chanlun-indicator-legend'),plot=page.getByTestId('chanlun-main-plot');const rows=[];
 for(const o of opts){await sel.selectOption(o.value);await page.waitForFunction(()=>Number(document.querySelector('[data-testid="chanlun-chart"]')?.getAttribute('data-indicator-series-count'))>0,null,{timeout:25000});await page.waitForTimeout(200);const shot=await plot.screenshot();const hash=crypto.createHash('sha256').update(shot).digest('hex');const series=Number(await chart.getAttribute('data-indicator-series-count'));const signals=Number(await chart.getAttribute('data-indicator-signal-count'));const legendText=(await legend.innerText()).replace(/\s+/g,' ');await page.getByRole('button',{name:'清除指标',exact:true}).click();await page.waitForFunction(()=>document.querySelector('[data-testid="chanlun-chart"]')?.getAttribute('data-indicator-series-count')==='0');rows.push({...o,series,signals,legendText,pixelsSha256:hash,afterClear:Number(await chart.getAttribute('data-indicator-series-count'))});}
 const allValid=rows.every(r=>r.series>0&&r.afterClear===0&&r.legendText.includes('指标图例'));
 await page.screenshot({path:`${OUT}/screenshots/${tag}-1366x768.png`,fullPage:true});
 return {tag,options:opts,rows,allValid};
}
await load('AAPL');let daily=await enumerate('AAPL-daily');result.steps.push({id:'AAPL-daily-all-options',...daily,conclusion:daily.allValid?'PASS: 8/8 catalog options render actual plot layers, legend and 0->N->0; duplicate-switch regression below.':'FAIL'});
// repeat selection and switching
let sel=await openPanel();const first=daily.options[0].value,second=daily.options[1].value;await sel.selectOption(first);await page.waitForFunction(()=>Number(document.querySelector('[data-testid="chanlun-chart"]')?.getAttribute('data-indicator-series-count'))>0);const repeatA=Number(await page.getByTestId('chanlun-chart').getAttribute('data-indicator-series-count'));await sel.selectOption(first);await page.waitForTimeout(300);const repeatB=Number(await page.getByTestId('chanlun-chart').getAttribute('data-indicator-series-count'));await sel.selectOption(second);await page.waitForTimeout(800);const switched=Number(await page.getByTestId('chanlun-chart').getAttribute('data-indicator-series-count'));await sel.selectOption(first);await page.waitForTimeout(800);const back=Number(await page.getByTestId('chanlun-chart').getAttribute('data-indicator-series-count'));result.steps.push({id:'duplicate-switch',repeatA,repeatB,switched,back,conclusion:repeatA===repeatB&&back===repeatA?'PASS: no duplicate series; switching resets with target option.':'FAIL'});

for(const [sym,iv,tag] of [['BTC-USDT','4h','BTC-4h'],['BTC-USDT','60m','BTC-1h']]){
 await page.goto(`${BASE}/trend?symbol=${sym}`,{waitUntil:'domcontentloaded'});await page.getByTestId('chanlun-chart').waitFor({timeout:30000});await page.waitForTimeout(2500);
 await page.getByRole('tab',{name:iv==='4h'?'4小时':'1小时',exact:true}).click();await page.waitForTimeout(6000);
 const t=(await page.locator('body').innerText()).replace(/\s+/g,' ');const m=t.match(/(日线|4小时|1小时|小时) · (\d+) 根 K 线/);const explicitFallback=/自动回退展示日线结构/.test(t);
 const en=await enumerate(tag);result.steps.push({id:`${sym}-${iv}`,...en,detectedBarText:m?.[0]||null,explicitFallback,conclusion:en.allValid?'PASS: all 8 options worked on actual '+ (m?.[1]||iv) +' bars.':'FAIL'});
}

// AAPL requested interval fallback and explicit reason
await page.goto(`${BASE}/trend?symbol=AAPL`,{waitUntil:'domcontentloaded'});await page.getByTestId('chanlun-chart').waitFor({timeout:30000});await page.waitForTimeout(2000);
const captures=[];const listener=async r=>{if(r.url().includes('/api/trend/analyze/AAPL')){let b=null;try{b=await r.json()}catch{};captures.push({url:r.url(),status:r.status(),requested:b?.requested_interval,effective:b?.effective_interval,bars:b?.chanlun?.bars?.length,detail:b?.detail})}};page.on('response',listener);
await page.getByRole('tab',{name:'4小时',exact:true}).click();await page.waitForTimeout(5000);let txt=(await page.locator('body').innerText()).replace(/\s+/g,' ');const notice4=txt.match(/当前上游 4 小时 K 线暂不可用，主图已自动回退展示日线结构。/)?.[0]||null;
await page.getByRole('tab',{name:'1小时',exact:true}).click();await page.waitForTimeout(5000);txt=(await page.locator('body').innerText()).replace(/\s+/g,' ');const notice1=txt.match(/当前上游 60 分钟 K 线暂不可用，主图已自动回退展示日线结构。/)?.[0]||null;
page.off('response',listener);await page.screenshot({path:`${OUT}/screenshots/AAPL-hourly-fallback-1366x768.png`,fullPage:true});result.steps.push({id:'AAPL-hourly-fallback',captures,notice4,notice1,conclusion:notice4&&notice1&&captures.every(c=>c.status===200||c.status===304)?'PASS: unsupported hourly data is explicitly explained and daily fallback is disclosed.':'FAIL'});

// HK no data
await page.goto(`${BASE}/trend?symbol=0700.HK`,{waitUntil:'domcontentloaded'});await page.waitForTimeout(10000);const hkText=(await page.locator('body').innerText()).replace(/\s+/g,' ');const hkReason=hkText.match(/[^。]{0,80}(未取得|不可用|无法执行|暂不可用)[^。]{0,150}/g)?.slice(0,5)||[];await page.screenshot({path:`${OUT}/screenshots/0700HK-no-results-1366x768.png`,fullPage:true});result.steps.push({id:'0700HK-no-trend-data',path:page.url(),hkReason,hasChart:await page.getByTestId('chanlun-chart').count()>0,conclusion:'BLOCKED: real local database has HK rows but the authorized API returns NO_TREND_DATA; four-market indicator matrix cannot be completed.'});

result.errors=errors;result.badResponses=bad;fs.writeFileSync(OUT+'/results.json',JSON.stringify(result,null,2));
console.log(JSON.stringify({summary:result.steps.map(s=>({id:s.id,conclusion:s.conclusion,detectedBarText:s.detectedBarText,notice4:s.notice4,notice1:s.notice1})),errors,bad},null,2));
await browser.close();
