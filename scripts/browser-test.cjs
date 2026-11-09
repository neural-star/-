/* End-to-end tests run against an isolated SQLite directory, never your real DB. */
const {createRequire}=require('module');
const requireFrontend=createRequire(require('path').resolve(__dirname,'../frontend/package.json'));
const {chromium,expect}=requireFrontend('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');const os=require('node:os');const path=require('node:path');const {spawn}=require('node:child_process');
const root=path.resolve(__dirname,'..'),dir=fs.mkdtempSync(path.join(os.tmpdir(),'ni-e2e-')),base='http://127.0.0.1:8011';
const env={...process.env,NI_DATA_DIR:dir,UV_CACHE_DIR:process.env.UV_CACHE_DIR||path.join(root,".data/uv-cache")};delete env.GROQ_API_KEY;delete env.ALPHAVANTAGE_API_KEY;delete env.NI_EMBEDDING_MODEL;
const server=spawn('uv',['run','--project',root,'--locked','--no-sync','python','-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8011'],{cwd:root,env,stdio:['ignore','pipe','pipe']});
let serverLog='';server.stderr.on('data',d=>serverLog+=d);
let browser;
(async()=>{
 for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok)break}catch{}if(i===99)throw new Error(serverLog);await new Promise(r=>setTimeout(r,100))}
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:1000}});const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const wait=async()=>{await page.waitForLoadState('networkidle');await page.locator('.content[aria-busy="false"]').waitFor()};
 const nav=async(id)=>{await page.goto(base+'/#'+id);await wait()};
 const shot=async(name)=>page.screenshot({path:path.join(root,'artifacts',name+'.png'),fullPage:true});
 fs.mkdirSync(path.join(root,'artifacts'),{recursive:true});
 await page.goto(base);await wait();assert((await page.locator('body').innerText()).includes('保存ニュース'));assert.equal(await page.locator('.story').count(),0);
 await shot('desktop-real-empty');
 await page.getByRole('button',{name:'ニュース入力',exact:true}).click();await wait();
 await page.getByLabel('ニュースタイトル',{exact:true}).fill('ブラウザテスト：半導体受注の変化');
 await page.getByLabel('本文・要約',{exact:true}).fill('手入力と永続化、API未設定時の動作を確認するテスト記事です。');
 await page.getByRole('button',{name:'ニュースを登録',exact:true}).click();await wait();
 await page.getByRole('heading',{name:'ブラウザテスト：半導体受注の変化',exact:true}).waitFor();
 await page.getByRole('button',{name:'Groqで分析',exact:true}).click();await wait();
 assert((await page.getByRole('alert').innerText()).includes('未設定'));
 await page.getByRole('button',{name:'ウォッチに保存',exact:true}).click();await wait();
 await nav('watch');assert.equal(await page.locator('.story').count(),1);
 await page.reload();await wait();assert.equal(await page.locator('.story').count(),1);
 await page.getByLabel('データモード').selectOption('demo');await wait();
 await nav('dashboard');assert((await page.locator('.banner').innerText()).includes('架空'));assert((await page.locator('.story').count())>0);
 await shot('desktop-demo-dashboard');
 await nav('training');await page.getByRole('combobox',{name:'対象銘柄',exact:true}).selectOption('DEMO');
 await page.getByRole('button',{name:'CPUで学習・比較評価',exact:true}).click();await wait();
 await page.getByRole('button',{name:'改善を確認して採用',exact:true}).click();await wait();
 assert((await page.locator('.model-card').innerText()).includes('使用中'));
 await nav('local');const state=await(await context.request.get(base+'/api/state',{headers:{'X-Workspace':'demo'}})).json();
 await page.getByLabel('対象ニュース',{exact:true}).selectOption(state.news[0].id);await page.getByLabel('分析銘柄',{exact:false}).selectOption('DEMO');
 await page.getByRole('button',{name:'ローカルで分析',exact:true}).click();await wait();
 assert.equal(await page.locator('.chart').count(),1);
 await shot('desktop-local-analysis');
 await page.getByRole('button',{name:'予測を固定して保存',exact:true}).click();await wait();
 assert.equal(new URL(page.url()).hash,'#compare');assert((await page.locator('body').innerText()).includes('結果待ち'));
 await nav('history');await page.getByLabel('対象ニュース',{exact:true}).selectOption(state.news.at(-2).id);await page.getByLabel('分析銘柄',{exact:false}).selectOption('DEMO');
 await page.getByRole('button',{name:'類似事例・実績を検索',exact:true}).click();await wait();
 page.once('dialog',dialog=>dialog.accept());await page.getByRole('button',{name:'品質を確認して学習候補に登録',exact:true}).click();await wait();
 assert((await page.locator('[role="status"]').innerText()).includes('学習候補'));
 await nav('timeline');await page.getByRole('combobox',{name:'対象銘柄',exact:true}).selectOption('DEMO');await page.getByRole('button',{name:'期間を比較',exact:true}).click();await wait();assert.equal(await page.locator('.chart').count(),1);
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  for(const id of ['dashboard','global','summary','history','local','timeline','compare','training','coverage','watch','settings','stock/DEMO','news/'+state.news[0].id]){
   await nav(id);assert.equal(await page.locator('h1').count(),1);
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);assert(!overflow,`${id} overflows at ${width}`);
  }
  await nav('dashboard');await shot(width===390?'mobile-demo-dashboard':'desktop-demo-dashboard');
 }
 await page.getByRole('button',{name:'メニューを開く'}).click();await page.locator('.nav-link[href="#settings"]').click();await wait();assert.equal(new URL(page.url()).hash,'#settings');await page.locator('.sidebar.open').waitFor({state:'detached'});
 await shot('mobile-settings');
 await page.getByLabel('データモード').selectOption('real');await wait();await nav('global');assert.equal(await page.locator('.story').count(),1);assert(!(await page.locator('body').innerText()).includes('DEMO DATA'));
 await page.route('**/api/sync/bbc',route=>route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:'テスト用の外部取得失敗'})}));
 await page.getByRole('button',{name:'BBCを取得',exact:true}).click();await wait();assert((await page.getByRole('alert').innerText()).includes('外部取得失敗'));
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(root,'artifacts/browser-results.json'),JSON.stringify({passed:true,widths:[1440,390],pages:13,scenarios:['manual news','missing API key','watch persistence','isolated demo','CPU training and adoption','prediction save','pending actuals','history and learning approval','timeline','mobile navigation','external fetch failure'],consoleErrors:errors},null,2));
 console.log('PASS: 13 screens at 1440px/390px; input, watch, local training, adoption, prediction, pending results, history, learning, timeline, failure states.');
})().catch(async e=>{console.error(e);if(browser){const p=browser.contexts()[0]?.pages()[0];if(p){console.error('URL',p.url());await p.screenshot({path:path.join(root,'artifacts/failure.png')});fs.writeFileSync(path.join(root,'artifacts/failure.html'),await p.content())}}process.exitCode=1}).finally(async()=>{if(browser)await browser.close();server.kill('SIGTERM')});
