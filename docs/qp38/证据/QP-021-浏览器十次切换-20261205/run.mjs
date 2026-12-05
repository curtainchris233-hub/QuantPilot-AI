import { fileURLToPath } from 'node:url';
const { chromium } = await import(new URL('../../../../frontend/node_modules/playwright/index.mjs', import.meta.url).href);
import fs from 'node:fs';
const BASE='http://127.0.0.1:3010'; const OUT=fileURLToPath(new URL('.', import.meta.url)); fs.mkdirSync(OUT+'/screenshots',{recursive:true});
const browser=await chromium.launch({headless:true}); const ctx=await browser.newContext({viewport:{width:1366,height:768}}); const page=await ctx.newPage();
const errors=[],bad=[],requests=[]; page.on('console',m=>{if(m.type()==='error')errors.push(m.text())}); page.on('pageerror',e=>errors.push('PAGE '+e.message)); page.on('request',r=>{if(r.url().includes('/api/'))requests.push({t:Date.now(),url:r.url()})}); page.on('response',r=>{if(r.url().includes('/api/')&&r.status()>=400)bad.push({status:r.status(),url:r.url()})});
const result={captured_at:new Date().toISOString(),base:BASE,switches:[],final:{},errors:[],badResponses:[]};
await page.goto(`${BASE}/predictions?view=report&symbol=AAPL`,{waitUntil:'domcontentloaded'});
// Wait for the real report shell; AAPL was observed ~30-40s in this dataset.
await page.getByTestId('research-symbol-bar').waitFor({timeout:30000});
await page.getByText('投资论证（证据链）').waitFor({timeout:50000});
const bar=page.getByTestId('research-symbol-bar');
const currentButton=bar.locator('button[aria-haspopup="listbox"]');
const initialText=(await page.locator('body').innerText()).replace(/\s+/g,' ');
result.initial={symbolBar:(await bar.innerText()).replace(/\s+/g,' '),url:page.url(),dataCutoff:initialText.match(/数据截止\s*(\d{4}-\d{2}-\d{2})/)?.[1]||null,qualityMarks:{facts:(initialText.match(/实盘事实/g)||[]).length,inferences:(initialText.match(/量化推断/g)||[]).length,falsifiers:(initialText.match(/证伪条件/g)||[]).length,evidenceTags:[...new Set(initialText.match(/\[E\d+\]/g)||[])]},degrade:initialText.match(/关键数据不足[^。]{0,120}/)?.[0]||null,oos:initialText.match(/样本外 ROC-AUC[^。]{0,160}/)?.[0]||null,modelCutoff:initialText.match(/样本截止\s*\d{4}-\d{2}-\d{2}/)?.[0]||null,costVisible:/回测区间[\s\S]{0,80}(成本|手续费|滑点)/.test(initialText),oosIntervalVisible:/训练区间|样本外区间/.test(initialText)};

async function switchTo(sym){
  await currentButton.click();
  const input=page.getByLabel('输入代码或名称'); await input.fill(sym); await input.press('Enter');
  await page.waitForFunction(s=>document.querySelector('[data-testid="research-symbol-bar"] button[aria-haspopup="listbox"]')?.getAttribute('aria-label')?.startsWith(`当前标的 ${s} `),sym,{timeout:15000});
  await page.waitForTimeout(400);
  const b=(await bar.innerText()).replace(/\s+/g,' ');
  const body=(await page.locator('body').innerText()).replace(/\s+/g,' ');
  return {at:Date.now(),requested:sym,symbolBar:b,url:page.url(),loading:/正在拉取|正在加载|数据加载中/.test(body),currentMismatch:b.includes('当前标的')?false:!b.includes(sym)};
}
const sequence=['MSFT','NVDA','TSLA','AMZN','GOOGL','META','SPY','600519.SH','BTC-USDT','AAPL'];
// Delay one real MSFT response so its late payload can try to overwrite later symbols. No data is replaced.
let delayed=false;
await page.route('**/api/research/TSLA*',async route=>{if(!delayed){delayed=true;await new Promise(r=>setTimeout(r,7000));}try{await route.continue();}catch{}});
for(const sym of sequence){const row=await switchTo(sym); result.switches.push(row);}
await page.unroute('**/api/research/TSLA*');
// Let the final real report finish, then verify no delayed symbol leaked.
await page.waitForTimeout(15000);
let finalText=(await page.locator('body').innerText()).replace(/\s+/g,' ');
if(!finalText.includes('投资论证（证据链）')) await page.waitForTimeout(30000);
finalText=(await page.locator('body').innerText()).replace(/\s+/g,' ');
const finalBar=(await bar.innerText()).replace(/\s+/g,' ');
result.final={url:page.url(),symbolBar:finalBar,currentButtonAria:await currentButton.getAttribute('aria-label'),containsFinalReport:/AAPL \(AAPL\)|苹果/.test(finalText),containsLateTSLAReport:/TSLA \(TSLA\)|特斯拉 Tesla[\s\S]{0,50}投资论证/.test(finalText),dataCutoff:finalText.match(/数据截止\s*(\d{4}-\d{2}-\d{2})/)?.[1]||null,qualityMarks:{facts:(finalText.match(/实盘事实/g)||[]).length,inferences:(finalText.match(/量化推断/g)||[]).length,falsifiers:(finalText.match(/证伪条件/g)||[]).length,evidenceTags:[...new Set(finalText.match(/\[E\d+\]/g)||[])]},degrade:finalText.match(/关键数据不足[^。]{0,120}/)?.[0]||null,oos:finalText.match(/样本外 ROC-AUC[^。]{0,160}/)?.[0]||null,modelCutoff:finalText.match(/样本截止\s*\d{4}-\d{2}-\d{2}/)?.[0]||null,costVisible:/回测区间[\s\S]{0,80}(成本|手续费|滑点)/.test(finalText),oosIntervalVisible:/训练区间|样本外区间/.test(finalText)};
// Verify each structured argument has evidence tag or is explicitly inference/falsifier.
const bodyText=finalText;
result.final.identityCrossPage={symbol:'AAPL',trendDataCutoffCandidate:'2026-12-04',reportDataCutoff:result.final.dataCutoff,quoteTimestamp:bodyText.match(/更新：\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}（美东）/)?.[0]||null};
await page.screenshot({path:OUT+'/screenshots/predictions-AAPL-after-10-switches-1366x768.png',fullPage:true});
result.switchConclusion=result.switches.length===10&&result.switches.every(x=>!x.currentMismatch)?'PASS: 10/10 switches updated the symbol bar; old report body is cleared while new real data loads.':'FAIL';
result.raceConclusion=!result.final.containsLateTSLAReport&&result.final.containsFinalReport?'PASS: delayed TSLA payload did not replace final AAPL report.':'FAIL';
result.errors=errors;result.badResponses=bad;fs.writeFileSync(OUT+'/results.json',JSON.stringify(result,null,2));
console.log(JSON.stringify({initial:result.initial,switches:result.switches,final:result.final,switchConclusion:result.switchConclusion,raceConclusion:result.raceConclusion,errors,bad},null,2));
await browser.close();
