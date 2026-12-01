/* Ordinary-workbench regression against real local graph queries. No model calls. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs/promises'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.MOVIELENS_URL||'http://127.0.0.1:8765';
(async()=>{
 const dir=path.resolve(process.env.WORKBENCH_EVIDENCE_DIR||'runs/iteration3-parameter-demo/workbench');await fs.mkdir(dir,{recursive:true});
 const summary={status:'running',checks:[],responses:[],errors:[],request_failures:[]};
 const browser=await chromium.launch({headless:true,channel:'chrome'}),page=await browser.newPage({viewport:{width:1440,height:1000}});
 page.on('pageerror',e=>summary.errors.push(e.message));page.on('requestfailed',r=>summary.request_failures.push({url:r.url(),error:r.failure()?.errorText}));
 async function save(){await fs.writeFile(dir+'/summary.json',JSON.stringify(summary,null,2));}
 async function check(name,fn){await fn();summary.checks.push({name,status:'passed'});console.log('PASS',name);await save();}
 async function clickQuery(family){
  const got=page.waitForResponse(r=>r.url().includes('/api/graph/tasks/')&&r.url().endsWith('/query')&&r.request().method()==='POST'&&JSON.parse(r.request().postData()).task===family,{timeout:60000});
  await page.locator('#graphOverview [data-query="'+family+'"]').click();
  const response=await got,result=await response.json();summary.responses.push({family,result});
  await page.waitForFunction(()=>!document.querySelector('#graphOverview [data-query]:disabled'));
  await page.waitForLoadState('networkidle');await save();return result;
 }
 try{
  const config=await (await page.request.get(base+'/api/config')).json();
  await page.goto(base+'/?preset=blank',{waitUntil:'networkidle',timeout:60000});
  await page.locator('#graphOverview .graph-controls').waitFor({state:'visible',timeout:90000});
  await check('knowledge-graph-status-and-node-provenance',async()=>{
   assert.ok((await page.locator('#graphOverview').innerText()).includes('800,168'));
   await page.locator('#graphOverview').getByText('浏览图谱与节点来源',{exact:true}).click();
   const first=page.locator('#graphOverview svg [data-entity-id]').first();await first.click();
   await page.waitForFunction(()=>document.querySelector('#graphOverview .graph-node-detail').textContent.includes('observed_dataset_record'));
   assert.ok(await page.locator('#graphOverview svg [data-entity-id]').count()>10);
   await page.locator('#graphOverview').screenshot({path:dir+'/knowledge-graph.png'});
  });
  await check('recommendation-filter-and-double-algorithm',async()=>{
   await page.locator('#graphOverview [data-field=user]').fill('635');await page.locator('#graphOverview [data-field=limit]').fill('5');await page.locator('#graphOverview [data-field=exclude]').fill('Horror');
   const r=await clickQuery('recommendation');assert.equal(r.status,'completed');assert.equal(r.results.length,2);
   assert.ok(r.results.every(item=>item.ranked_movies.length===5&&item.ranked_movies.every(movie=>!movie.genres.includes('Horror')&&movie.evidence.length)));
   await page.locator('.message-graph-results .graph-result').last().screenshot({path:dir+'/recommendation.png'});
  });
  const firstText=await page.locator('.message-graph-results').first().innerText();
  await check('community-comparison-and-real-subgraph',async()=>{
   await page.locator('#graphOverview').getByText('社区范围与算法',{exact:true}).click();await page.locator('#graphOverview [data-field=movie]').fill('1');
   const r=await clickQuery('community');assert.equal(r.status,'completed');assert.equal(r.results.length,2);
   const card=page.locator('.message-graph-results').last();
   await card.locator('.gv-community-detail svg').first().waitFor();
   assert.ok(await card.locator('svg [data-entity-id]').count()>0);
   await card.locator('svg [data-entity-id]').first().click();
   await page.waitForFunction(()=>Array.from(document.querySelectorAll('.message-graph-results')).at(-1).querySelector('.graph-node-detail').textContent.includes('observed_dataset_record'));
   assert.equal(await page.locator('.message-graph-results').first().innerText(),firstText);
   await card.screenshot({path:dir+'/communities.png'});
  });
  await check('link-rankings-and-resource-metrics',async()=>{
   await page.locator('#graphOverview').getByText('链接分析与跳转种子',{exact:true}).click();await page.locator('#graphOverview [data-field=seed]').fill('Sci-Fi');
   const r=await clickQuery('link_analysis');assert.equal(r.status,'completed');assert.equal(r.results.length,2);
   assert.ok(r.results.every(item=>item.ranking.length===10&&item.metrics.converged&&Math.abs(item.metrics.score_sum-1)<1e-8));
   await page.locator('.message-graph-results').last().screenshot({path:dir+'/links.png'});
  });
  await check('download-registered-real-query-results',async()=>{
   const urls=await page.locator('.message-graph-results .graph-downloads a').evaluateAll(items=>items.map(a=>a.href));
   assert.ok(urls.length>=6);summary.downloads=[];
   for(const url of urls){const response=await page.request.get(url);assert.equal(response.status(),200);const result=await response.json();assert.ok(result.graph_version);summary.downloads.push(url);}
  });
  const snapshots=await page.locator('.message-graph-results').allTextContents();
  const sessions=JSON.parse(await page.evaluate(()=>localStorage.getItem('movielensAgentSessionsV2')));const session=sessions.find(s=>s.messages.filter(m=>m.graphResults?.length).length>=3);assert.ok(session);
  await check('refresh-restores-all-graph-result-cards',async()=>{
   await page.reload({waitUntil:'networkidle'});await page.locator('.message-graph-results .graph-result').nth(2).waitFor({timeout:60000});await page.waitForLoadState('networkidle');
   assert.equal(await page.locator('.message-graph-results').count(),3);
   // Closed disclosures remain accessible; actual values and query IDs persist.
   for(const response of summary.responses){assert.ok((await page.locator('body').innerText()).includes(response.result.graph_version));}
  });
  await check('unknown-history-is-explicit-in-real-page',async()=>{
   await page.locator('#graphOverview .graph-controls').waitFor({state:'visible'});await page.locator('#graphOverview [data-field=user]').fill('1');
   const r=await clickQuery('recommendation');assert.equal(r.status,'insufficient_history');
   assert.ok((await page.locator('.message-graph-results').last().innerText()).includes('训练期历史不足'));
   assert.equal(await page.locator('.message-graph-results').count(),4);
  });
  await check('each-of-six-algorithms-can-be-selected-independently',async()=>{
   await page.locator('#graphOverview [data-field=user]').fill('635');
   for(const [family,field,algorithms] of [['recommendation','recAlgorithm',['content','item_item']],['community','communityAlgorithm',['kmeans','agglomerative']],['link_analysis','linkAlgorithm',['pagerank','topic_pagerank']]]){
    const select=page.locator('#graphOverview [data-field="'+field+'"]');
    if(!await select.isVisible())await page.locator('#graphOverview').getByText(family==='community'?'社区范围与算法':'链接分析与跳转种子',{exact:true}).click();
    for(const algorithm of algorithms){
     await select.selectOption(algorithm);const r=await clickQuery(family);
     assert.equal(r.status,'completed');assert.equal(r.results.length,1);assert.equal(r.results[0].algorithm,algorithm);
    }
    await select.selectOption('');
   }
  });
  await check('source-change-detaches-old-graph',async()=>{
   await page.locator('#inspectorToggle').click();
   const options=await page.locator('#sourceTaskSelect option').evaluateAll(items=>items.map(item=>item.value).filter(Boolean));
   const active=await page.locator('#sourceTaskSelect').inputValue();const other=options.find(id=>id!==active);assert.ok(other);
   await page.locator('#sourceTaskSelect').selectOption(other);
   assert.ok(!(await page.locator('#graphOverview').isVisible()));
   assert.equal(await page.evaluate(()=>GraphUI.id()),null);
   assert.equal(await page.locator('.message-graph-results').count(),10);
   await page.locator('#inspectorClose').click();
  });
  await check('quality-preset-loads-selected-recipe-and-preserves-prior-session',async()=>{
   const before=JSON.parse(await page.evaluate(()=>localStorage.getItem('movielensAgentSessionsV2')));
   await page.goto(base+'/?view=presentation&preset=quality',{waitUntil:'networkidle'});
   await page.locator('#presentationView [data-pv-result]').waitFor({state:'attached',timeout:60000});
   const link=await page.locator('#presentationView [data-pv-result]').getAttribute('href');
   const result=await (await page.request.get(base+link)).json();
   assert.equal(result.graph_task_id,config.latest_graph_task_id);assert.equal(result.user_id,635);assert.equal(result.requested_count,10);
   const after=JSON.parse(await page.evaluate(()=>localStorage.getItem('movielensAgentSessionsV2')));
   for(const original of before){const kept=after.find(s=>s.id===original.id);assert.ok(kept);assert.deepEqual(kept.messages,original.messages);}
   assert.equal(after.length,before.length+1);
  });
  assert.equal(summary.errors.length,0);assert.equal(summary.request_failures.length,0);summary.status='passed';
 }catch(error){summary.status='failed';summary.error=String(error);console.error(error);await page.screenshot({path:dir+'/failure.png',fullPage:true});process.exitCode=1;}
 finally{await save();await browser.close();}console.log('BROWSER FINISHED',summary.status,summary.checks.length);
})().catch(error=>{console.error(error);process.exitCode=1});
