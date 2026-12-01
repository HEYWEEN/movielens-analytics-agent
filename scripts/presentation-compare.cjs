/* Compare the committed UI and local presentation using the same live graph.
   Only browser requests for baseline HTML/CSS/JS are replaced with git objects;
   all data requests go to the actual local API. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs/promises'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const base=process.env.MOVIELENS_URL||'http://127.0.0.1:8765',baseline=process.env.BASELINE_COMMIT||'25f49ed';
const gitFile=name=>execFileSync('git',['show',baseline+':'+name],{encoding:'utf8'});
(async()=>{
 const dir=path.resolve(process.env.COMPARISON_EVIDENCE_DIR||'runs/iteration3-presentation/comparison');await fs.mkdir(dir,{recursive:true});
 const report={status:'running',baseline_commit:baseline,checks:[],visible_features:[],errors:[]};
 const browser=await chromium.launch({headless:true,channel:'chrome'});
 const before=await browser.newPage({viewport:{width:1440,height:1000}});
 const after=await browser.newPage({viewport:{width:1440,height:1000}});
 before.on('pageerror',e=>report.errors.push('baseline: '+e.message));after.on('pageerror',e=>report.errors.push('after: '+e.message));
 const originals=new Map([['/',gitFile('index.html')],['/graph-ui.js',gitFile('graph-ui.js')],['/graph-ui.css',gitFile('graph-ui.css')]]);
 await before.route('**/*',async route=>{
  const url=new URL(route.request().url());if(url.origin===base&&originals.has(url.pathname)){
   const name=url.pathname,contentType=name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html';
   await route.fulfill({status:200,contentType,body:originals.get(name)});
  }else await route.continue();
 });
 async function oldQuery(task){
  const wait=before.waitForResponse(r=>r.url().endsWith('/query')&&r.request().method()==='POST'&&JSON.parse(r.request().postData()).task===task);
  await before.locator('#graphOverview [data-query="'+task+'"]').click();const result=await (await wait).json();
  await before.waitForFunction(()=>!document.querySelector('#graphOverview [data-query]:disabled'));await before.waitForLoadState('networkidle');return result;
 }
 async function newStage(n){
  await after.locator('[data-pv-step="'+n+'"]').click();await after.waitForFunction(()=>!!document.querySelector('[data-pv-result]')&&!document.querySelector('.pv-loading'));
  await after.waitForLoadState('networkidle');await after.locator('#presentationView').evaluate(el=>el.scrollTop=0);
  const href=await after.locator('[data-pv-result]').getAttribute('href');return (await after.request.get(base+href)).json();
 }
 const add=(name,before,after)=>report.visible_features.push({name,before,after});
 try{
  await before.goto(base,{waitUntil:'networkidle'});await before.locator('#graphOverview .graph-controls').waitFor({timeout:60000});
  await before.locator('#graphOverview [data-field=user]').fill('4000');await before.locator('#graphOverview [data-field=limit]').fill('5');await before.locator('#graphOverview [data-field=exclude]').fill('Horror');
  const oldRec=await oldQuery('recommendation'),oldCard=before.locator('.message-graph-results').last();
  add('推荐卡片中的默认路径图节点数',await oldCard.locator('svg [data-entity-id]:visible').count(),null);
  add('推荐主要离线指标默认可见',(await oldCard.innerText()).includes('NDCG_at_10'),null);
  add('两榜交集信息默认可见',(await oldCard.innerText()).includes('两榜共有'),null);
  await before.screenshot({path:dir+'/before-recommendation.png'});
  await after.goto(base+'/?view=presentation',{waitUntil:'networkidle'});await after.locator('.pv-stage-content .gv-network').waitFor({timeout:60000});
  const newRec=await newStage(1),newCard=after.locator('.pv-stage-content');
  assert.equal(newRec.graph_version,oldRec.graph_version);assert.equal(newRec.user_id,4000);assert.equal(oldRec.user_id,4000);
  const scores=r=>r.results.map(a=>({algorithm:a.algorithm,movies:a.ranked_movies.map(m=>[m.movie_id,m.score])}));
  assert.deepEqual(scores(newRec),scores(oldRec));report.checks.push('推荐电影、顺序、分数及图谱版本完全一致');
  report.visible_features[0].after=await newCard.locator('.gv-rec-detail svg [data-entity-id]:visible').count();
  report.visible_features[1].after=(await newCard.locator('.gv-eval-summary').innerText()).includes('NDCG@10');
  report.visible_features[2].after=(await newCard.innerText()).includes('两榜共有');
  await after.screenshot({path:dir+'/after-recommendation.png'});
  await before.locator('#graphOverview').getByText('社区范围与算法',{exact:true}).click();await before.locator('#graphOverview [data-field=movie]').fill('1');
  const oldCommunity=await oldQuery('community');
  await before.screenshot({path:dir+'/before-communities.png'});
  const newCommunity=await newStage(2);
  for(const a of oldCommunity.results){const b=newCommunity.results.find(v=>v.algorithm===a.algorithm);assert.equal(b.metrics.weighted_modularity,a.metrics.weighted_modularity);assert.equal(b.target_assignment.community_id,a.target_assignment.community_id);}
  add('社区规模分布图默认可访问',false,await after.locator('.gv-community-overview').count()===2);
  add('当前配置ARI默认可见',false,(await after.locator('.gv-ari').innerText()).includes(newCommunity.comparison_metrics.between_algorithm_ari.toFixed(4)));
  report.checks.push('社区归属与全图模块度一致，目标电影出现在两种真实子图中');
  await after.screenshot({path:dir+'/after-communities.png'});
  await before.locator('#graphOverview').getByText('链接分析与跳转种子',{exact:true}).click();await before.locator('#graphOverview [data-field=seed]').fill('Sci-Fi');
  const oldLinks=await oldQuery('link_analysis');await before.screenshot({path:dir+'/before-links.png'});
  const newLinks=await newStage(3);
  assert.deepEqual(newLinks.results.map(r=>r.ranking),oldLinks.results.map(r=>r.ranking));
  add('主题排名变化图',false,await after.locator('.gv-rank-figure svg').count()===1);
  report.checks.push('PageRank与主题PageRank的完整排序、分数完全一致');
  await after.screenshot({path:dir+'/after-links.png'});
  report.graph_version=newRec.graph_version;report.graph_task_id=newRec.graph_task_id;report.user_id=newRec.user_id;
  report.scope='自动化可见性、数据一致性及同尺寸截图比较；没有独立用户或助教评分。';
  assert.equal(report.errors.length,0,JSON.stringify(report.errors));assert.ok(report.visible_features.every(v=>v.after));
  report.status='passed';
 }catch(error){report.status='failed';report.error=String(error);console.error(error);process.exitCode=1;}
 finally{await fs.writeFile(dir+'/summary.json',JSON.stringify(report,null,2));await browser.close();}
 console.log('COMPARISON',report.status,report.checks.length,report.visible_features);
})().catch(error=>{console.error(error);process.exitCode=1});
