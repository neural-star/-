/* End-to-end tests run against an isolated SQLite directory, never your real DB. */
const {createRequire}=require('module');
const requireFrontend=createRequire(require('path').resolve(__dirname,'../frontend/package.json'));
const {chromium,expect}=requireFrontend('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');const os=require('node:os');const path=require('node:path');const {spawn,spawnSync}=require('node:child_process');
const root=path.resolve(__dirname,'..'),dir=fs.mkdtempSync(path.join(os.tmpdir(),'ni-e2e-')),base='http://127.0.0.1:8011';
const env={...process.env,NI_DATA_DIR:dir,UV_CACHE_DIR:process.env.UV_CACHE_DIR||path.join(root,".data/uv-cache")};delete env.GROQ_API_KEY;delete env.ALPHAVANTAGE_API_KEY;delete env.NI_EMBEDDING_MODEL;
const artifactDir=path.join(root,'artifacts');
fs.mkdirSync(artifactDir,{recursive:true});
for(const name of ['browser-results.json','failure.png','failure.html','browser-server.log']) fs.rmSync(path.join(artifactDir,name),{force:true});
const server=spawn('uv',['run','--project',root,'--locked','--no-sync','python','-m','uvicorn','backend.app.main:app','--no-proxy-headers','--no-access-log','--host','127.0.0.1','--port','8011'],{cwd:root,env,detached:process.platform!=='win32',stdio:['ignore','pipe','pipe']});
let serverLog='',spawnError;
const collect=d=>{serverLog=(serverLog+d.toString()).slice(-100000)};
server.stdout.on('data',collect);server.stderr.on('data',collect);
server.on('error',error=>{spawnError=error});
const serverStopped=new Promise(resolve=>server.once('close',resolve));
async function stopServer(){
 const signal=kind=>{try{if(process.platform!=='win32'&&server.pid)process.kill(-server.pid,kind);else server.kill(kind)}catch(e){if(e.code!=='ESRCH')throw e}};
 signal('SIGTERM');
 let timer;
 const stopped=await Promise.race([serverStopped.then(()=>true),new Promise(resolve=>{timer=setTimeout(()=>resolve(false),5000)})]);
 clearTimeout(timer);
 if(!stopped){signal('SIGKILL');await serverStopped}
 fs.writeFileSync(path.join(artifactDir,'browser-server.log'),serverLog);
}
let browser;
(async()=>{
 const deadline=Date.now()+30000;
 let ready=false;
 while(Date.now()<deadline){
  if(spawnError)throw new Error('Could not launch the API server: '+spawnError.message);
  if(server.exitCode!==null||server.signalCode!==null)throw new Error('API server exited during startup: '+serverLog);
  try{const response=await fetch(base+'/api/health',{signal:AbortSignal.timeout(1000)});if(response.ok){ready=true;break}}catch{}
  await new Promise(r=>setTimeout(r,100));
 }
 if(!ready)throw new Error('API server was not ready within 30 seconds: '+serverLog);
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
 await page.getByRole('heading',{name:'記事の入手時刻と版',exact:true}).waitFor();
 await page.getByRole('button',{name:'Groqで分析',exact:true}).click();await wait();
 assert((await page.getByRole('alert').innerText()).includes('未設定'));
 await page.getByRole('button',{name:'ウォッチに保存',exact:true}).click();await wait();
 await nav('watch');assert.equal(await page.locator('.story').count(),1);
 await page.reload();await wait();assert.equal(await page.locator('.story').count(),1);
 await nav('settings');
 await page.getByRole('checkbox',{name:'BBC',exact:true}).uncheck();
 await page.getByRole('checkbox',{name:'NHK',exact:true}).uncheck();
 await page.getByRole('spinbutton',{name:'取得間隔（分・最低5分）',exact:true}).fill('15');
 await page.getByRole('button',{name:'定期取得の設定を保存',exact:true}).click();await wait();
 await page.getByRole('button',{name:'今すぐ取得・照合',exact:true}).click();await wait();
 const ops=await(await context.request.get(base+'/api/operations/status')).json();
 assert.equal(ops.enabled,false);assert.equal(ops.settings.interval_minutes,15);assert.equal(ops.jobs[0].status,'success');
 await page.getByRole('button',{name:'DBバックアップを作成',exact:true}).click();await wait();
 await page.getByText(/real-\d{8}T/).first().waitFor();
 const backed=await(await context.request.get(base+'/api/operations/status')).json();assert.equal(backed.backups.length,1);

 await page.getByLabel('データモード').selectOption('demo');await wait();
 await nav('dashboard');assert((await page.locator('.banner').innerText()).includes('架空'));assert((await page.locator('.story').count())>0);
 await shot('desktop-demo-dashboard');
 await nav('global');await page.locator('.story').first().waitFor();assert.equal(await page.locator('.story').count(),25);
 const firstStory=await page.locator('.story h3 a').first().getAttribute('href');
 await page.getByRole('button',{name:'次へ',exact:true}).click();
 await page.waitForFunction(old=>document.querySelector('.story h3 a')?.getAttribute('href')!==old,firstStory);await wait();
 assert.notEqual(await page.locator('.story h3 a').first().getAttribute('href'),firstStory);
 await page.getByRole('textbox',{name:'キーワード',exact:true}).fill('存在しない検証語句');await wait();
 await page.getByText('一致するニュースはありません。',{exact:false}).waitFor();
 await page.getByRole('textbox',{name:'キーワード',exact:true}).fill('');await wait();
 await nav('training');await page.getByRole('combobox',{name:'対象銘柄',exact:true}).selectOption('DEMO');
 await page.getByRole('button',{name:'CPUで学習・比較評価',exact:true}).click();await wait();
 // The built-in small demo must fail the actual conservative gate honestly.
 assert((await page.locator('body').innerText()).match(/不足|最低|必要/));
 assert(await page.getByRole('button',{name:'改善を確認して採用',exact:true}).isDisabled());
 const fixture=spawnSync('uv',['run','--project',root,'--locked','--no-sync','python','scripts/browser-fixture.py','--data-dir',dir],{cwd:root,env,encoding:'utf8'});
 assert.equal(fixture.status,0,fixture.stderr+fixture.stdout);
 await page.reload();await wait();await page.getByRole('combobox',{name:'対象銘柄',exact:true}).selectOption('DEMO');
 await page.getByRole('button',{name:'改善を確認して採用',exact:true}).and(page.locator(':enabled')).click();await wait();
 assert(((await page.locator('.model-card').allInnerTexts()).join(' ')).includes('使用中'));
 await page.getByText('時間順の評価・期間別・カテゴリー別の内訳',{exact:true}).first().click();
 await page.getByRole('heading',{name:'ウォークフォワード診断',exact:true}).waitFor();
 assert((await page.locator('.model-diagnostics').first().innerText()).includes('本文の利用可能時刻'));
 await nav('local');const state=await(await context.request.get(base+'/api/state',{headers:{'X-Workspace':'demo'}})).json();
 await page.getByLabel('対象ニュース',{exact:true}).selectOption(state.news[0].id);await page.getByLabel('分析銘柄',{exact:false}).selectOption('DEMO');
 await page.getByRole('button',{name:'ローカルで分析',exact:true}).click();await wait();
 assert.equal(await page.locator('.chart').count(),1);
 await shot('desktop-local-analysis');
 await page.getByRole('button',{name:'予測を固定して保存',exact:true}).click();await wait();
 assert.equal(new URL(page.url()).hash,'#compare');await page.getByText('結果待ち',{exact:true}).first().waitFor();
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
 fs.writeFileSync(path.join(root,'artifacts/browser-results.json'),JSON.stringify({passed:true,widths:[1440,390],pages:13,scenarios:['manual news','missing API key','watch persistence','isolated demo','small-demo data insufficiency','synthetic fixture genuine training and adoption','prediction save','pending actuals','history and learning approval','timeline','mobile navigation','external fetch failure','article provenance','server search pagination','opt-in operations','SQLite backup','walk-forward diagnostics'],consoleErrors:errors},null,2));
 console.log('PASS: 13 screens at 1440px/390px; input, watch, local training, adoption, prediction, pending results, history, learning, timeline, failure states.');
})().catch(async e=>{console.error(e);if(browser){const p=browser.contexts()[0]?.pages()[0];if(p){console.error('URL',p.url());await p.screenshot({path:path.join(root,'artifacts/failure.png')});fs.writeFileSync(path.join(root,'artifacts/failure.html'),await p.content())}}process.exitCode=1}).finally(async()=>{try{if(browser)await browser.close()}finally{await stopServer()}});
