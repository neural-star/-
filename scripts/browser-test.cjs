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
 const experienceSelect=()=>page.getByRole('combobox',{name:'表示モード',exact:true}).first();
 const setExperience=async(value)=>{
  await experienceSelect().selectOption(value);
  await page.waitForFunction(expected=>document.documentElement.dataset.experience===expected,value);
  assert.equal(await experienceSelect().inputValue(),value);
 };
 const assertFits=async(label,target=page)=>{
  const overflow=await target.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);
  const geometry=overflow?await target.evaluate(()=>[...document.querySelectorAll('div,section,article,details')].map(e=>({tag:e.tagName,className:e.className,right:e.getBoundingClientRect().right,width:e.getBoundingClientRect().width})).filter(e=>e.right>innerWidth+1).slice(0,8)):[];
  assert(!overflow,label+' has horizontal overflow: '+JSON.stringify(geometry));
 };
 fs.mkdirSync(path.join(root,'artifacts'),{recursive:true});
 const initialDocument=await page.goto(base);assert.equal(initialDocument.headers()['cache-control'],'no-store');await wait();assert((await page.locator('body').innerText()).includes('保存ニュース'));assert.equal(await page.locator('.story').count(),0);
 assert.equal(await experienceSelect().inputValue(),'standard');
 // A clipped offscreen skip link must still appear through keyboard navigation.
 const skipLink=page.getByRole('link',{name:'本文へ移動',exact:true});
 assert.equal(await skipLink.evaluate(element=>element===document.activeElement),false);
 assert.equal(await skipLink.evaluate(element=>getComputedStyle(element).clipPath),'inset(100%)');
 let reachedSkip=false;
 for(let index=0;index<40;index++){
  await page.keyboard.press('Shift+Tab');
  if(await skipLink.evaluate(element=>element===document.activeElement)){reachedSkip=true;break}
 }
 assert(reachedSkip,'skip link must remain reachable with keyboard Tab navigation');
 assert.equal(await skipLink.evaluate(element=>getComputedStyle(element).clipPath),'none');
 assert((await skipLink.boundingBox()).y>=0);
 await page.keyboard.press('Enter');
 assert(await page.locator('#main-content').evaluate(element=>element===document.activeElement));
 assert.equal(await skipLink.evaluate(element=>getComputedStyle(element).clipPath),'inset(100%)');
 await shot('desktop-real-empty');
 await page.getByRole('button',{name:'ニュース入力',exact:true}).click();await wait();
 await page.getByLabel('ニュースタイトル',{exact:true}).fill('ブラウザテスト：半導体受注の変化');
 await page.getByLabel('本文・要約',{exact:true}).fill('手入力と永続化、API未設定時の動作を確認するテスト記事です。');
 await page.getByRole('button',{name:'ニュースを登録',exact:true}).click();await wait();
 await page.getByRole('heading',{name:'ブラウザテスト：半導体受注の変化',exact:true}).waitFor();
 await page.getByRole('heading',{name:'記事の入手時刻と版',exact:true}).waitFor();
 assert(await page.getByRole('button',{name:'Groqで分析',exact:true}).isDisabled());
 await page.getByText('先にGroq APIキーを設定してください。',{exact:true}).waitFor();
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
 // Read-only readiness must expose the real gate without spending evaluation budget.
 const demoHeaders={'X-Workspace':'demo'};
 const demoGet=async endpoint=>{const response=await context.request.get(base+'/api'+endpoint,{headers:demoHeaders});assert.equal(response.status(),200,await response.text());return response.json()};
 const readinessPanel=page.getByRole('heading',{name:'採用までの準備状況',exact:true}).locator('../..');
 await readinessPanel.getByText('データ・評価期間を蓄積中',{exact:true}).waitFor();
 assert.equal(await readinessPanel.getByRole('progressbar').count(),7);
 assert((await readinessPanel.innerText()).includes('760'));
 const readinessBefore=await demoGet('/training/readiness/DEMO');
 const modelsBeforePreflight=await demoGet('/models?limit=100');
 const learningBeforeReview=await demoGet('/export');
 assert.equal(readinessBefore.status,'data_accumulating');assert.equal(readinessBefore.adoption_eta,null);
 assert(readinessBefore.checks.some(check=>check.code==='blocks'&&!check.passed));
 await readinessPanel.getByRole('button',{name:'準備状況を再確認',exact:true}).click();await wait();
 let readinessAttempts=0;
 await page.route('**/api/training/readiness/DEMO',async route=>{
  readinessAttempts++;
  if(readinessAttempts===1)await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'準備状況の取得失敗・ブラウザテスト専用'})});
  else await route.continue();
 });
 await readinessPanel.getByRole('button',{name:'準備状況を再確認',exact:true}).click();await wait();
 await readinessPanel.getByText('準備状況を取得できませんでした。',{exact:false}).waitFor();
 assert((await page.getByRole('alert').innerText()).includes('ブラウザテスト専用'));
 await readinessPanel.getByRole('button',{name:'準備状況を再確認',exact:true}).click();await wait();
 await readinessPanel.getByText('データ・評価期間を蓄積中',{exact:true}).waitFor();
 assert.equal(readinessAttempts,2);await page.unroute('**/api/training/readiness/DEMO');
 const readinessAfter=await demoGet('/training/readiness/DEMO');
 assert.deepEqual(readinessAfter.campaign,readinessBefore.campaign);
 assert.deepEqual((await demoGet('/models?limit=100')).items,modelsBeforePreflight.items);
 assert.deepEqual((await demoGet('/export')).learning,learningBeforeReview.learning);
 // Add one explicitly synthetic historical attestation; never delete existing learning data.
 const historicalExample=learningBeforeReview.news.filter(article=>article.source==='合成デモ').sort((a,b)=>a.published_at.localeCompare(b.published_at))[5];
 const reviewTitle='【合成 E2E】学習レビューの手動品質確認用ニュース';
 const addedReviewNews=await context.request.post(base+'/api/news',{headers:demoHeaders,data:{title:reviewTitle,body:'DEMO 半導体 AI 受注増加。独立した実データではない合成ブラウザ検証記事。',source:'合成 E2E レビュー検証',published_at:historicalExample.published_at,historical_available_at:historicalExample.published_at,provenance_source:'隔離ブラウザテスト専用の合成入手根拠。実ニュースの来歴ではありません。',symbols:['DEMO'],category:'半導体・AI',country:'米国'}});
 assert.equal(addedReviewNews.status(),200,await addedReviewNews.text());
 const reviewNews=await addedReviewNews.json();
 const reviewPanel=page.getByRole('heading',{name:'学習事例のレビュー待ち一覧',exact:true}).locator('../..');
 const scanPage=async buttonName=>{
  const response=page.waitForResponse(result=>result.url().endsWith('/api/learning-review/scan')&&result.request().method()==='POST');
  await reviewPanel.getByRole('button',{name:buttonName,exact:true}).click();const result=await(await response).json();await wait();return result;
 };
 let scanned=await scanPage('レビュー候補を抽出');
 assert.equal(scanned.processed_news,100);assert.equal(scanned.has_more,true);
 let scannedPages=1;
 while(scanned.has_more&&scannedPages<10){scanned=await scanPage('次の100記事を確認');scannedPages++}
 assert(scannedPages>=2);assert.equal(scanned.has_more,false);
 assert.deepEqual((await demoGet('/export')).learning,learningBeforeReview.learning);
 assert.deepEqual((await demoGet('/training/readiness/DEMO')).campaign,readinessBefore.campaign);
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('blocked');await wait();
 assert(await reviewPanel.locator('article').count()>0);
 assert.equal(await reviewPanel.getByRole('button',{name:'品質を確認して登録',exact:true}).count(),0);
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('ready');await wait();
 const reviewCard=()=>reviewPanel.locator('article').filter({hasText:reviewTitle});
 await reviewCard().getByText('機械条件OK・人の確認待ち',{exact:true}).waitFor();
 const reviewQueue=await demoGet('/learning-review?status=ready&limit=100&symbol=DEMO');
 const readyCandidate=reviewQueue.items.find(candidate=>candidate.news_id===reviewNews.id);
 assert(readyCandidate);assert.equal(readyCandidate.outcomes_complete_count,6);
 assert(readyCandidate.checks.every(check=>check.passed));
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});await assertFits('training readiness and review at '+width);
  await readinessPanel.screenshot({path:path.join(root,'artifacts',(width===390?'mobile':'desktop')+'-training-readiness.png')});
  await reviewPanel.screenshot({path:path.join(root,'artifacts',(width===390?'mobile':'desktop')+'-learning-review.png')});
 }
 await page.setViewportSize({width:1440,height:1000});
 const missingAttestation=await context.request.post(base+'/api/learning-review/'+encodeURIComponent(readyCandidate.id)+'/decision',{headers:demoHeaders,data:{decision:'approve',quality:1}});
 assert.equal(missingAttestation.status(),400);
 const approveReview=()=>reviewCard().getByRole('button',{name:'品質を確認して登録',exact:true});
 assert(await approveReview().isDisabled());
 await reviewCard().getByRole('checkbox',{name:'この記事・価格・来歴の品質を自分で確認しました',exact:true}).check();
 assert(await approveReview().isDisabled());
 await reviewCard().getByRole('checkbox',{name:'この記事・価格・来歴の品質を自分で確認しました',exact:true}).uncheck();
 await reviewCard().getByRole('spinbutton',{name:'品質スコア（利用者の申告・自動採点ではありません）',exact:true}).fill('0.95');
 assert(await approveReview().isDisabled());
 await reviewCard().getByRole('button',{name:'候補から除外',exact:true}).click();await wait();
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('excluded');await wait();
 await reviewCard().getByText('除外中',{exact:true}).waitFor();
 await reviewCard().getByRole('button',{name:'再確認へ戻す',exact:true}).click();await wait();
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('ready');await wait();
 assert(await approveReview().isDisabled());
 await reviewCard().getByRole('checkbox',{name:'この記事・価格・来歴の品質を自分で確認しました',exact:true}).check();
 assert(await approveReview().isDisabled());
 await reviewCard().getByRole('spinbutton',{name:'品質スコア（利用者の申告・自動採点ではありません）',exact:true}).fill('0.95');
 assert(await approveReview().isEnabled());
 await approveReview().click();await wait();
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('approved');await wait();
 await reviewCard().getByText('学習登録済み',{exact:true}).waitFor();
 assert.equal(await reviewCard().getByRole('button',{name:'候補から除外',exact:true}).count(),0);
 const learningAfterReview=await demoGet('/export');
 assert.equal(learningAfterReview.learning.length,learningBeforeReview.learning.length+1);
 for(const previous of learningBeforeReview.learning){assert.deepEqual(learningAfterReview.learning.find(row=>row.news_id===previous.news_id&&row.symbol===previous.symbol),previous)}
 const approvedLearning=learningAfterReview.learning.find(row=>row.news_id===reviewNews.id&&row.symbol==='DEMO');
 assert.equal(approvedLearning.quality,0.95);assert.equal(approvedLearning.review_source,'explicit_human_review');
 assert.equal(approvedLearning.outcome_snapshot.outcomes.length,6);
 assert.deepEqual((await demoGet('/training/readiness/DEMO')).campaign,readinessBefore.campaign);
 await reviewPanel.getByRole('combobox',{name:'確認候補の状態',exact:true}).selectOption('');await wait();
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
 // Changing display level must not reset the chosen article, stock or result.
 const originalAnalysis=await page.locator('.content').innerText();
 for(const value of ['beginner','professional','standard']){
  await setExperience(value);
  assert.equal(await page.getByLabel('対象ニュース',{exact:true}).inputValue(),state.news[0].id);
  assert.equal(await page.getByLabel('分析銘柄',{exact:false}).inputValue(),'DEMO');
  assert(await page.getByRole('button',{name:'予測を固定して保存',exact:true}).isEnabled());
  if(value==='beginner'){
   const details=page.getByText('計算方法と詳しいデータ',{exact:true}).locator('..');
   assert.equal(await details.getAttribute('open'),null);
   assert((await page.locator('.content').innerText()).includes('確信度：数値化しません'));
  }
 }
 assert.equal(await page.locator('.content').innerText(),originalAnalysis);
 await page.getByRole('button',{name:'予測を固定して保存',exact:true}).click();await wait();
 assert.equal(new URL(page.url()).hash,'#compare');await page.getByText('結果待ち',{exact:true}).first().waitFor();
 await nav('history');await page.getByLabel('対象ニュース',{exact:true}).selectOption(state.news.at(-2).id);await page.getByLabel('分析銘柄',{exact:false}).selectOption('DEMO');
 await page.getByRole('button',{name:'類似事例・実績を検索',exact:true}).click();await wait();
 page.once('dialog',dialog=>dialog.accept());await page.getByRole('button',{name:'品質を確認して学習候補に登録',exact:true}).click();await wait();
 assert((await page.locator('[role="status"]').innerText()).includes('学習候補'));
 await nav('timeline');await page.getByRole('combobox',{name:'対象銘柄',exact:true}).selectOption('DEMO');await page.getByRole('button',{name:'期間を比較',exact:true}).click();await wait();assert.equal(await page.locator('.chart').count(),1);
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  for(const id of ['dashboard','global','summary','history','local','timeline','compare','training','coverage','watch','settings','docs','stock/DEMO','news/'+state.news[0].id]){
   await nav(id);assert.equal(await page.locator('h1').count(),1);
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);assert(!overflow,`${id} overflows at ${width}`);
  }
  await nav('dashboard');await shot(width===390?'mobile-demo-dashboard':'desktop-demo-dashboard');
 }
 // Each experience remains usable at both sizes, including direct research URLs.
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  for(const value of ['beginner','standard','professional']){
   await nav('dashboard');await setExperience(value);
   assert((await page.locator('.banner').innerText()).includes('架空'));
   if(value==='beginner')await page.getByRole('heading',{name:'はじめての方へ：ニュースを調べる4ステップ',exact:true}).waitFor();
   else assert.equal(await page.getByRole('heading',{name:'はじめての方へ：ニュースを調べる4ステップ',exact:true}).count(),0);
   if(value==='professional')await page.getByLabel('調査ワークスペース',{exact:true}).waitFor();
   await assertFits(value+' dashboard at '+width);
   await shot((width===390?'mobile':'desktop')+'-'+value+'-dashboard');
   for(const id of ['global','local','training','settings','docs','news/'+state.news[0].id]){
    await nav(id);assert.equal(await experienceSelect().inputValue(),value);
    assert.equal(await page.locator('h1').count(),1);await assertFits(value+' '+id+' at '+width);
    if(value==='professional'&&id==='training')assert.notEqual(await page.locator('.model-diagnostics').first().getAttribute('open'),null);
   }
  }
 }
 // A beginner can still reach a technical page and deliberately expand the menu.
 await setExperience('beginner');await nav('timeline');
 await page.getByRole('combobox',{name:'対象銘柄',exact:true}).waitFor();
 assert.equal(new URL(page.url()).hash,'#timeline');
 await page.getByRole('button',{name:'メニューを開く'}).click();
 const advancedMenu=page.locator('.sidebar summary').filter({hasText:'詳しい機能'});
 assert.notEqual(await advancedMenu.locator('..').getAttribute('open'),null);
 await advancedMenu.click();await advancedMenu.press('Enter');
 await page.locator('.nav-link[href="#training"]').click();await wait();
 assert.equal(new URL(page.url()).hash,'#training');await nav('timeline');
 const peer=await context.newPage();peer.on('pageerror',e=>errors.push(e.message));
 await peer.goto(base+'/#dashboard');await peer.locator('.content[aria-busy="false"]').waitFor();
 await peer.getByRole('combobox',{name:'表示モード',exact:true}).first().selectOption('professional');
 await page.waitForFunction(()=>document.documentElement.dataset.experience==='professional');
 await peer.close();await setExperience('beginner');
 await page.reload();await wait();assert.equal(await experienceSelect().inputValue(),'beginner');
 await page.getByLabel('データモード').selectOption('real');await wait();
 assert.equal(await experienceSelect().inputValue(),'beginner');
 await page.getByLabel('データモード').selectOption('demo');await wait();
 assert.equal(await experienceSelect().inputValue(),'beginner');
 await setExperience('standard');
 await page.getByRole('button',{name:'メニューを開く'}).click();await page.locator('.nav-link[href="#settings"]').click();await wait();assert.equal(new URL(page.url()).hash,'#settings');await page.locator('.sidebar.open').waitFor({state:'detached'});
 await shot('mobile-settings');
 await page.getByLabel('データモード').selectOption('real');await wait();await nav('global');assert.equal(await page.locator('.story').count(),1);assert(!(await page.locator('body').innerText()).includes('DEMO DATA'));
 await page.route('**/api/sync/bbc',route=>route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:'テスト用の外部取得失敗'})}));
 await page.getByRole('button',{name:'BBCを取得',exact:true}).click();await wait();assert((await page.getByRole('alert').innerText()).includes('外部取得失敗'));
 for(const value of ['beginner','professional','standard']){
  await setExperience(value);
  assert((await page.getByRole('alert').innerText()).includes('外部取得失敗'));
 }
 // Stock verification is a user action, independent of keyless Yahoo prices.
 await nav('coverage');
 await page.getByLabel('銘柄ID・ティッカー',{exact:true}).fill('SYNSET');
 await page.getByLabel('企業名',{exact:true}).fill('設定フォーム検証用の合成会社');
 await page.getByLabel('市場',{exact:true}).selectOption('XNYS');
 await page.getByLabel('ベンチマークのティッカー',{exact:true}).fill('^GSPC');
 await page.getByRole('button',{name:'銘柄の設定を保存',exact:true}).click();await wait();
 let configuredStock=await(await context.request.get(base+'/api/stocks/SYNSET')).json();
 assert.equal(configuredStock.status,'unverified');
 await page.getByLabel('登録・編集する銘柄',{exact:true}).selectOption('SYNSET');
 await page.getByLabel('SBI取扱確認状況',{exact:true}).selectOption('confirmed');
 await page.getByLabel('確認元URL・資料名',{exact:true}).fill('ブラウザテストの合成確認・実際のSBI取扱確認ではありません');
 await page.getByLabel('確認日時（この端末の時刻）',{exact:true}).fill('2026-01-01T10:00');
 await page.getByRole('button',{name:'銘柄の設定を保存',exact:true}).click();await wait();
 configuredStock=await(await context.request.get(base+'/api/stocks/SYNSET')).json();
 assert.equal(configuredStock.status,'confirmed');
 let priceRequests=0,benchmarkRequests=0;
 await page.route('**/api/stocks/SYNSET/prices',async route=>{priceRequests++;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({count:2,note:'合成応答：調整済み1件・未調整1件'})})});
 await page.route('**/api/stocks/SYNSET/benchmark/prices',async route=>{benchmarkRequests++;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({symbol:'^GSPC',count:2,note:'合成応答'})})});
 await nav('stock/SYNSET');
 assert(await page.getByRole('button',{name:'yfinanceで株価を取得',exact:true}).isEnabled());
 await page.getByRole('button',{name:'yfinanceで株価を取得',exact:true}).click();await wait();
 await page.getByText('合成応答：調整済み1件',{exact:false}).waitFor();
 await page.getByRole('button',{name:'ベンチマークをyfinanceで取得',exact:true}).click();await wait();
 await page.getByText('ベンチマーク ^GSPC',{exact:false}).first().waitFor();
 assert.equal(priceRequests,1);assert.equal(benchmarkRequests,1);
 await page.unroute('**/api/stocks/SYNSET/prices');await page.unroute('**/api/stocks/SYNSET/benchmark/prices');
 // A local key form is tested with an explicit fake and browser-side metadata mocks.
 // No real key or external inference request is sent by this scenario.
 const fakeKey='gsk_test_only_never_real_00000000000000000000';
 let credential={configured:true,source:'environment',persistence:'process',applies_to:'real',connection_verified:false};
 let saves=0,clears=0;
 await page.route('**/api/credentials/groq',async route=>{
  if(route.request().method()==='POST'){
   assert.deepEqual(route.request().postDataJSON(),{api_key:fakeKey});saves++;
   credential={...credential,source:'session'};
  }
  await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(credential)});
 });
 await page.route('**/api/credentials/groq/clear',async route=>{
  clears++;credential={...credential,source:'environment'};
  await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(credential)});
 });
 await nav('settings');
 const keyInput=page.getByLabel('新しいGroq APIキー',{exact:true});
 assert.equal(await keyInput.getAttribute('type'),'password');await keyInput.fill(fakeKey);
 await page.getByRole('button',{name:'この起動中だけ設定',exact:true}).click();await wait();
 await keyInput.waitFor();assert.equal(await keyInput.inputValue(),'');assert.equal(saves,1);
 const storedValues=await page.evaluate(()=>[...Object.values(localStorage),...Object.values(sessionStorage)]);
 assert(storedValues.every(value=>!value.includes('gsk_test_only_never_real_')));
 await page.reload();await wait();
 await page.getByRole('button',{name:'一時設定を解除',exact:true}).click();await wait();
 assert.equal(clears,1);assert.equal(credential.source,'environment');
 // Metadata-only connection diagnostics use browser mocks; no external AI request.
 let connectionChecks=0;
 await page.route('**/api/credentials/groq/check',async route=>{
  connectionChecks++;
  assert.equal(route.request().method(),'POST');
  await route.fulfill({status:connectionChecks===1?502:200,contentType:'application/json',body:JSON.stringify(connectionChecks===1?{detail:'Groq APIキーが認証されませんでした。',code:'groq_auth_failed'}:{status:'connected',model:'test-model',model_available:true,checked_at:new Date().toISOString(),scope:'models_only'})});
 });
 await page.getByRole('button',{name:'Groq接続を確認',exact:true}).click();await wait();
 assert((await page.getByRole('alert').innerText()).includes('認証'));
 await page.getByRole('button',{name:'Groq接続を確認',exact:true}).click();await wait();
 await page.getByText('接続を確認しました：test-model',{exact:false}).waitFor();
 assert.equal(connectionChecks,2);
 // The unavailable current model must not prevent selecting a replacement.
 let modelListing=0;
 await page.route('**/api/credentials/groq/models',async route=>{
  modelListing++;
  await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({models:['test-chat-model','org/other-chat-model']})});
 });
 await page.getByRole('button',{name:'モデル一覧を取得',exact:true}).click();await wait();
 assert.equal(modelListing,1);
 await page.getByRole('combobox',{name:'利用可能なGroqモデル',exact:true}).selectOption('test-chat-model');
 await page.getByRole('button',{name:'モデルを適用',exact:true}).click();await wait();
 assert.equal((await(await context.request.get(base+'/api/credentials/groq/model')).json()).model,'test-chat-model');
 assert.equal(await page.getByText('接続を確認しました：test-model',{exact:false}).count(),0);
 await page.reload();await wait();
 assert.equal(await page.getByRole('textbox',{name:'GroqモデルID',exact:true}).inputValue(),'test-chat-model');
 await page.getByRole('textbox',{name:'GroqモデルID',exact:true}).fill('org/other-chat-model');
 await page.getByRole('button',{name:'モデルを適用',exact:true}).click();await wait();
 assert.equal((await(await context.request.get(base+'/api/credentials/groq/model')).json()).model,'org/other-chat-model');
 await page.getByRole('button',{name:'起動時のモデルに戻す',exact:true}).click();await wait();
 assert.equal((await(await context.request.get(base+'/api/credentials/groq/model')).json()).source,'default');
 await page.unroute('**/api/credentials/groq/models');
 await page.unroute('**/api/credentials/groq/check');
 await page.unroute('**/api/credentials/groq');await page.unroute('**/api/credentials/groq/clear');
 // Groq analysis: explicit fake result, retry, duplicate prevention and candidate hand-off.
 const realState=await(await context.request.get(base+'/api/dashboard')).json();
 const realNews=realState.news[0];
 const fakeStock={symbol:'SYNTH',name:'合成テスト会社',market:'XNYS',country:'米国',currency:'USD',sector:'試験',status:'confirmed',benchmark:'TEST_BENCH',verification_source:'ブラウザテスト専用の合成確認',verified_at:new Date().toISOString()};
 await page.route('**/api/dashboard',async route=>{
  const original=await route.fetch();const dashboard=await original.json();
  await route.fulfill({response:original,json:{...dashboard,stocks:[...dashboard.stocks,fakeStock],providers:{...dashboard.providers,groq:true}}});
 });
 let analyses=0,release;
 await page.route('**/api/news/*/groq',async route=>{
  analyses++;
  if(analyses===1){
   await new Promise(resolve=>{release=resolve});
   await route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:'Groqの利用上限に達しました。時間をおいて再試行してください。',code:'groq_rate_limited'})});
  }else{
   await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({model:'mock-model',source:'合成テスト',analyzed_at:new Date().toISOString(),result:{summary:'合成テストの分析結果',facts:[],importance:'UIテストのみ',economy:'実市場の分析ではありません',related_stocks:[{symbol:'SYNTH',reason:'ブラウザ検証専用の仮説',direction:'不明',horizon:'不明'}],counter_factors:['未検証'],uncertainties:['合成応答']}})});
  }
 });
 await page.reload();await wait();await nav('news/'+realNews.id);
 const analyseButton=page.getByRole('button',{name:'Groqで分析',exact:true});
 await analyseButton.click();
 await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(button=>button.textContent==='Groqで分析中…'&&button.disabled));
 assert.equal(analyses,1);release();await wait();
 await page.getByText('Groq分析を完了できませんでした',{exact:true}).waitFor();
 assert((await page.locator('.content').innerText()).includes('利用上限'));
 await page.getByRole('button',{name:'Groqで再試行',exact:true}).click();await wait();
 await page.getByText('合成テストの分析結果',{exact:true}).waitFor();
 await page.getByText('保存済み分析を表示中・再送信なし',{exact:true}).waitFor();
 assert.equal(analyses,2);
 await page.getByRole('button',{name:'この銘柄をローカル分析',exact:true}).click();await wait();
 assert.equal(new URL(page.url()).hash,'#local');
 assert.equal(await page.getByLabel('対象ニュース',{exact:true}).inputValue(),realNews.id);
 assert.equal(await page.getByLabel('分析銘柄',{exact:true}).inputValue(),'SYNTH');
 await page.unroute('**/api/news/*/groq');await page.unroute('**/api/dashboard');
 // Searchable, bundled Docs and read-only API definitions work at mobile/desktop.
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});await nav('docs');
  const search=page.getByLabel('ドキュメントを検索',{exact:true});
  await search.fill('SBI');
  await page.getByRole('heading',{name:'SBI取扱銘柄と、株価データの用意',exact:true}).waitFor();
  assert.equal(await page.getByRole('heading',{name:'Groq分析ができないとき',exact:true}).count(),0);
  await page.getByRole('button',{name:'SBI取扱銘柄と、株価データの用意',exact:true}).click();
  assert(await page.getByRole('heading',{name:'SBI取扱銘柄と、株価データの用意',exact:true}).evaluate(e=>e===document.activeElement));
  await assertFits('Docs search '+width);
  await search.fill('見つからないテスト語句');
  await page.getByText('一致するガイドがありません。',{exact:false}).waitFor();
  await search.fill('');
  await page.getByRole('heading',{name:'学習の準備状況と候補の品質確認',exact:true}).waitFor();
  await page.getByRole('button',{name:'API定義を読み込む',exact:true}).click();
  await page.getByText('/api/credentials/groq/check',{exact:true}).waitFor();
  await assertFits('Docs API '+width);await shot(width===390?'mobile-docs':'desktop-docs');
 }
 // Old server/login HTML responses become actionable errors, never JSON parser errors.
 await page.unroute('**/api/sync/bbc');
 await page.route('**/api/sync/bbc',route=>route.fulfill({status:502,contentType:'text/html',body:'<html>test login gateway</html>'}));
 await nav('global');await page.getByRole('button',{name:'BBCを取得',exact:true}).click();await wait();
 assert((await page.getByRole('alert').innerText()).includes('HTTP 502'));
 await page.unroute('**/api/sync/bbc');
 // Switching workspace from an article must discard the other workspace's article URL.
 await page.getByLabel('データモード').selectOption('demo');await wait();
 await nav('news/'+state.news[0].id);
 assert(await page.getByRole('button',{name:'Groqで分析',exact:true}).isDisabled());
 await page.getByText('デモの記事はGroqへ送信しません。',{exact:true}).waitFor();
 await page.getByRole('button',{name:'実データに切り替える',exact:true}).click();await wait();
 assert.equal(new URL(page.url()).hash,'#dashboard');assert.equal(await page.getByLabel('データモード').inputValue(),'real');
 // Invalid preferences and blocked preference storage must not prevent startup.
 for(const storageCase of ['unsupported','preference-blocked','all-blocked']){
  const blocked=storageCase!=='unsupported';
  const isolated=await browser.newContext({viewport:{width:390,height:1000}});
  await isolated.addInitScript(({blocked,all})=>{
   if(blocked){
    const get=Storage.prototype.getItem,set=Storage.prototype.setItem;
    Storage.prototype.getItem=function(key){if(all||key==='ni-experience')throw new DOMException('Test storage blocked','SecurityError');return get.call(this,key)};
    Storage.prototype.setItem=function(key,value){if(all||key==='ni-experience')throw new DOMException('Test storage blocked','SecurityError');return set.call(this,key,value)};
   }else localStorage.setItem('ni-experience','unsupported-test-value');
  },{blocked,all:storageCase==='all-blocked'});
  const fallback=await isolated.newPage();fallback.on('pageerror',e=>errors.push(e.message));
  await fallback.goto(base+'/#settings');await fallback.locator('.content[aria-busy="false"]').waitFor();
  const select=fallback.getByRole('combobox',{name:'表示モード',exact:true}).first();
  assert.equal(await select.inputValue(),'standard');await select.selectOption('professional');
  await fallback.waitForFunction(()=>document.documentElement.dataset.experience==='professional');
  await assertFits(storageCase+' fallback at 390',fallback);
  if(storageCase==='all-blocked')await fallback.screenshot({path:path.join(root,'artifacts/mobile-professional-storage-blocked.png'),fullPage:true});
  if(blocked){
   await fallback.getByText('このブラウザでは表示設定を保存できません。',{exact:false}).waitFor();
   await fallback.reload();await fallback.locator('.content[aria-busy="false"]').waitFor();
   assert.equal(await select.inputValue(),'standard');
   if(storageCase==='all-blocked'){
    await fallback.getByLabel('データモード').selectOption('demo');
    await fallback.getByRole('alert').waitFor();
    assert.equal(await fallback.getByLabel('データモード').inputValue(),'real');
   }
  }
  await isolated.close();
 }
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(root,'artifacts/browser-results.json'),JSON.stringify({passed:true,widths:[1440,390],pages:14,experiences:['beginner','standard','professional'],scenarios:['manual news','missing API key','watch persistence','isolated demo','small-demo data insufficiency','keyboard skip link remains reachable when visually clipped','read-only training gate progress and evaluation budget','readiness failure and retry without spending budget','explicit paged review discovery without auto-registration','human attestation and score required for review approval','review exclusion and restoration','review approval preserves existing learning snapshots','synthetic fixture genuine training and adoption','prediction save','pending actuals','history and learning approval','timeline','mobile navigation','external fetch failure','article provenance','server search pagination','opt-in operations','SQLite backup','walk-forward diagnostics','experience selection and analysis preservation','experience reload and workspace persistence','experience cross-tab synchronization','three experiences at desktop/mobile','advanced beginner route access','invalid and unavailable preference storage','failure notices survive experience switch','masked runtime key form with fake metadata','runtime key form clears input and avoids browser storage','Groq metadata connection success and authentication failure','Groq retry and pending duplicate protection with fake results','related hypothesis candidate hand-off','searchable bundled Docs and read-only OpenAPI','Groq model listing selection manual ID and reset without restart','stock setup form and explicit SBI verification edit','keyless yfinance stock and benchmark actions with synthetic responses','HTML gateway error guidance','workspace change discards stale article URL'],consoleErrors:errors},null,2));
 console.log('PASS: 14 screens at 1440px/390px; 3 experiences, persisted display preference, preserved analysis, input, watch, local training, adoption, prediction, pending results and failure states.');
})().catch(async e=>{console.error(e);if(browser){const p=browser.contexts()[0]?.pages()[0];if(p){console.error('URL',p.url());await p.screenshot({path:path.join(root,'artifacts/failure.png')});fs.writeFileSync(path.join(root,'artifacts/failure.html'),await p.content())}}process.exitCode=1}).finally(async()=>{try{if(browser)await browser.close()}finally{await stopServer()}});
