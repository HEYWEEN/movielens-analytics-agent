/* Real Chrome integration checks; set PLAYWRIGHT_MODULE to an installed runtime.
   --live also invokes the configured DeepSeek service (four stage explanations
   and one rank-seven follow-up). No dataset, model reply or score is stubbed. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs/promises'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.MOVIELENS_URL||'http://127.0.0.1:8765';
const live=process.argv.includes('--live');
(async()=>{
 const dir=path.resolve(process.env.PRESENTATION_EVIDENCE_DIR||(live?'runs/iteration3-presentation/final':'runs/iteration3-presentation/layout-final'));await fs.mkdir(dir,{recursive:true});
 const summary={status:'running',live,checks:[],errors:[],failed_requests:[],api_results:[],screenshots:[],model_responses:[]};
 const browser=await chromium.launch({headless:true,channel:process.env.CHROME_CHANNEL||'chrome'});
 const page=await browser.newPage({viewport:{width:1440,height:1000},acceptDownloads:true});
 page.on('pageerror',e=>summary.errors.push(e.message));
 page.on('requestfailed',r=>summary.failed_requests.push({url:r.url(),error:r.failure()?.errorText}));
 const save=()=>fs.writeFile(dir+'/summary.json',JSON.stringify(summary,null,2));
 async function check(name,action){await action();summary.checks.push({name,status:'passed'});console.log('PASS',name);await save();}
 async function ready(){await page.waitForFunction(()=>!!document.querySelector('#presentationView [data-pv-result]')&&!document.querySelector('#presentationView .pv-loading'),{timeout:90000});await page.waitForLoadState('networkidle');}
 async function stage(n){await page.locator('[data-pv-step="'+n+'"]').click();await ready();await page.locator('#presentationView').evaluate(el=>el.scrollTop=0);}
 async function result(){const url=await page.locator('[data-pv-result]').getAttribute('href');const response=await page.request.get(base+url);assert.equal(response.status(),200);const data=await response.json();summary.api_results.push(data);return data;}
 async function capture(name){await page.screenshot({path:dir+'/'+name+'.png'});summary.screenshots.push(name+'.png');}
 async function update(values){
  await page.locator('.pv-setup summary').click();
  for(const [name,value] of Object.entries(values)){
   const input=page.locator('#presentationControls [name="'+name+'"]');
   if(name==='topic')await input.selectOption(String(value));else await input.fill(String(value));
  }
  await page.locator('#presentationControls button[type=submit]').click();await ready();
 }
 try{
  const config=await (await page.request.get(base+'/api/config')).json();summary.config={graph_task_id:config.latest_graph_task_id,agent:config.agent};
  await page.goto(base+'/?view=presentation',{waitUntil:'networkidle'});await ready();
  await check('four-stage-view-uses-current-verified-graph',async()=>{
   assert.equal(await page.locator('.pv-tabs button').count(),4);
   assert.equal(await page.locator('#presentationToggle').getAttribute('aria-pressed'),'true');
   assert.ok((await page.locator('.pv-overview-metrics').innerText()).includes('800,168'));
   const r=await result();summary.graph_version=r.graph_version;summary.graph_task_id=r.graph_task_id;
   assert.equal(r.graph_task_id,config.latest_graph_task_id);assert.equal(r.user_id,635);assert.ok(r.exclusions.genres.includes('Horror'));
  });
  await check('overview-paths-contain-only-registered-relations',async()=>{
   const r=summary.api_results[0],allowed=new Set(r.results.flatMap(a=>a.ranked_movies.flatMap(m=>m.evidence.flatMap(e=>e.relation_ids))));
   const edges=await page.locator('.pv-stage-content svg .gv-edge').evaluateAll(items=>items.map(e=>e.dataset.relationId));
   assert.ok(edges.length>=6&&edges.every(id=>allowed.has(id)));
   const paths=JSON.parse(await page.locator('.pv-stage-content svg').getAttribute('data-proof-paths'));
   assert.equal(paths.length,2);assert.ok(paths.every(p=>p.nodes.length===4&&p.relations.length===3));
   await capture('01-relationships');
  });
  await check('candidate-click-highlights-entire-proof-and-opens-provenance',async()=>{
   const r=summary.api_results[0],movie=r.results.find(a=>a.algorithm==='item_item').ranked_movies[0];
   await page.locator('.pv-stage-content svg [data-entity-id="movie:'+movie.movie_id+'"]').click();
   await page.locator('.pv-stage-content .gv-node-profile').waitFor();
   assert.equal(await page.locator('.pv-stage-content svg .gv-edge.is-active').count(),3);
   assert.equal(await page.locator('.pv-stage-content svg .gv-node.is-active').count(),4);
   assert.ok((await page.locator('.gv-node-profile').innerText()).includes(movie.title));
   await capture('01-highlighted-path');
   await page.locator('[data-close-node]').click();
  });
  await check('graph-zoom-reset-and-real-svg-export',async()=>{
   const svg=page.locator('.pv-stage-content svg'),original=await svg.getAttribute('viewBox');
   await page.locator('.pv-stage-content [data-zoom=in]').click();assert.notEqual(await svg.getAttribute('viewBox'),original);
   await page.locator('.pv-stage-content [data-zoom=reset]').click();assert.equal(await svg.getAttribute('viewBox'),original);
   const wait=page.waitForEvent('download');await page.locator('.pv-stage-content [data-download-graph]').click();const download=await wait;
   await download.saveAs(dir+'/registered-path.svg');const xml=await fs.readFile(dir+'/registered-path.svg','utf8');
   assert.ok(xml.includes('data-relation-id=')&&xml.includes('rating:')&&xml.includes('data-entity-id='));
  });
  await stage(1);
  await check('recommendation-comparison-displays-actual-metrics-and-all-requested-movies',async()=>{
   const r=await result();assert.equal(r.graph_version,summary.graph_version);assert.equal(r.results.length,2);
   assert.equal(await page.locator('.gv-movie-list .gv-movie-row').count(),20);
   for(const a of r.results){assert.equal(a.ranked_movies.length,10);assert.ok(a.ranked_movies.every(m=>!m.genres.includes('Horror')));}
   const n=await page.locator('.gv-eval-summary').innerText();assert.ok(n.includes('0.0999')&&n.includes('0.2225'));
   assert.ok((await page.locator('.gv-comparison-line').innerText()).includes('2'));
   await capture('02-recommendation');
  });
  await check('switching-recommendation-changes-real-path-without-changing-query',async()=>{
   const before=await page.locator('[data-pv-result]').getAttribute('href');
   await page.locator('.gv-proof-choices [data-pick-recommendation^="content:"]').click();
   assert.ok((await page.locator('.gv-reason').innerText()).includes('共享'));
   const r=summary.api_results.at(-1),movie=r.results.find(a=>a.algorithm==='item_item').ranked_movies[1];
   await page.locator('.gv-movie-list [data-pick-recommendation="item_item:'+movie.movie_id+'"]').click();
   assert.ok((await page.locator('.gv-proof-head').innerText()).includes(movie.title));
   assert.equal(await page.locator('[data-pv-result]').getAttribute('href'),before);
  });
  await check('hybrid-score-decomposition-and-observed-hits-are-visible',async()=>{
   const r=await result(),content=r.results.find(a=>a.algorithm==='content');
   assert.equal(content.display_name,'内容主导混合推荐');assert.equal(content.params.support_prior,.15);
   for(const item of r.results){
    assert.equal(item.validation_case.hit_count,3);assert.equal(item.validation_case.precision_at_requested,.3);
    assert.equal(item.ranked_movies.filter(m=>m.validation_feedback?.rating>=4).length,3);
   }
   assert.equal(await page.locator('.gv-hit').count(),6);
   await page.locator('.gv-proof-choices [data-pick-recommendation^="content:"]').click();
   assert.equal(await page.locator('.gv-score-components .gv-metric').count(),4);
   const c=content.ranked_movies[0].score_components;
   assert.ok(Math.abs(c.final_rank_score-c.relevance_term-c.diversity_bonus)<1e-6);
   assert.ok((await page.locator('.gv-case-feedback').first().innerText()).includes('3 / 10'));
   await capture('02c-hybrid-components-and-validation-hits');
  });
  await check('six-algorithm-quality-table-shows-heldout-tradeoffs',async()=>{
   await page.locator('.gv-quality-comparison summary').click();
   assert.equal(await page.locator('.gv-quality-comparison tbody tr').count(),6);
   const text=await page.locator('.gv-quality-comparison').innerText();
   assert.ok(text.includes('0.0999')&&text.includes('0.2225')&&text.includes('0.8799'));
   assert.ok(text.includes('Ward测试行为指标仍为负')&&text.includes('新颖性下降'));
   await page.locator('.gv-quality-comparison').screenshot({path:dir+'/six-algorithm-quality-table.png'});
   await page.locator('.gv-quality-comparison summary').click();
  });
  await check('user-without-validation-data-has-no-invented-accuracy',async()=>{
   await update({user:4000});const r=await result();
   assert.ok(r.results.every(a=>a.validation_case.status==='unavailable'&&a.validation_case.hit_count===null));
   assert.equal(await page.locator('.gv-hit').count(),0);assert.equal(await page.locator('.gv-case-note').count(),2);
   await update({user:635});
  });
  await check('user-preset-keeps-request-conditions-and-changes-real-recommendations',async()=>{
   const original=await result();await page.locator('[data-pv-user="639"]').click();await ready();const next=await result();
   assert.equal(original.user_id,635);assert.equal(next.user_id,639);assert.equal(next.requested_count,original.requested_count);
   assert.deepEqual(next.exclusions,original.exclusions);assert.equal(next.graph_version,original.graph_version);
   assert.notDeepEqual(next.results.map(r=>r.ranked_movies.map(m=>m.movie_id)),original.results.map(r=>r.ranked_movies.map(m=>m.movie_id)));
   assert.ok(next.results.every(r=>r.ranked_movies.every(m=>m.evidence.length)));
   await capture('02b-user-639');await page.locator('[data-pv-user="635"]').click();await ready();
  });
  await stage(2);
  await check('community-bars-membership-and-ari-match-registered-output',async()=>{
   const r=await result();assert.equal(r.graph_version,summary.graph_version);assert.equal(r.comparison_metrics.n_communities,6);
   assert.ok((await page.locator('.gv-ari').innerText()).includes(r.comparison_metrics.between_algorithm_ari.toFixed(4)));
   for(const a of r.results){
    assert.equal(a.communities.reduce((n,g)=>n+g.size,0),a.metrics.assigned_nodes);
    const panel=page.locator('[data-community-algorithm="'+a.algorithm+'"]');
    assert.equal(await panel.locator('[data-pick-community]').count(),6);
    const group=a.communities.find(g=>g.member_movie_ids.includes(260));assert.ok(group);
    assert.ok((await panel.locator('.gv-target-assignment').innerText()).includes('社区 '+group.community_id));
    assert.equal(await panel.locator('.gv-community-detail svg [data-entity-id="movie:260"]').count(),1);
   }
   await capture('03-communities');
  });
  await check('community-structure-metrics-describe-entire-recorded-community',async()=>{
   const r=await result();
   for(const item of r.results){
    const group=item.communities.find(g=>g.member_movie_ids.includes(260));
    const panel=page.locator('[data-community-algorithm="'+item.algorithm+'"] .gv-group-stats');
    const values=await panel.locator('strong').allTextContents();
    assert.deepEqual(values,[String(group.structure.internal_edges),group.structure.density.toFixed(4),String(group.structure.boundary_edges)]);
    assert.ok(group.structure.internal_edges>group.subgraph.edges.length,'whole community counts must not be confused with the shown sample');
   }
  });
  await check('community-subgraph-labels-do-not-overlap',async()=>{
   const overlap=await page.locator('.gv-community-detail svg').evaluateAll(svgs=>svgs.flatMap(svg=>{
    const boxes=[...svg.querySelectorAll('.gv-node rect')].map(r=>r.getBoundingClientRect());const hits=[];
    for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++)if(Math.min(boxes[i].right,boxes[j].right)-Math.max(boxes[i].left,boxes[j].left)>1&&Math.min(boxes[i].bottom,boxes[j].bottom)-Math.max(boxes[i].top,boxes[j].top)>1)hits.push([i,j]);
    return hits;
   }));assert.equal(overlap.length,0);
   await page.locator('[data-community-algorithm=kmeans] .gv-community-overview summary').click();
   const first=page.locator('[data-community-algorithm=kmeans] [data-pick-community]').first();await first.click();
   assert.ok((await page.locator('[data-community-algorithm=kmeans] .gv-group-heading').innerText()).includes('社区 0'));
  });
  await check('parameter-change-uses-current-four-community-comparison',async()=>{
   await update({communities:4});const r=await result();assert.equal(r.graph_version,summary.graph_version);
   assert.equal(r.comparison_metrics.n_communities,4);assert.ok(r.comparison_metrics.between_algorithm_ari>=0&&r.comparison_metrics.between_algorithm_ari<=1);
   assert.ok((await page.locator('.gv-ari').innerText()).includes(r.comparison_metrics.between_algorithm_ari.toFixed(4)));
   await update({communities:6});
  });
  await check('community-parameter-experiment-compares-three-registered-queries-and-drills-down',async()=>{
   await page.locator('[data-pv-compare]').click();await ready();
   assert.equal(await page.locator('[data-pv-experiment-k]').count(),3);
   const rows=[];
   for(const k of [4,6,8]){
    const card=page.locator('[data-pv-experiment-k="'+k+'"]'),id=await card.getAttribute('data-query-id');
    const r=await (await page.request.get(base+'/api/graph/tasks/'+summary.graph_task_id+'/queries/'+id)).json();
    assert.equal(r.graph_version,summary.graph_version);assert.equal(r.comparison_metrics.n_communities,k);rows.push(r);
   }
   const baseline=rows.find(r=>r.comparison_metrics.n_communities===6);
   for(const r of rows){
    const card=page.locator('[data-pv-experiment-k="'+r.comparison_metrics.n_communities+'"]');
    for(const item of r.results){
     const group=item.communities.find(g=>g.member_movie_ids.includes(260)),reference=baseline.results.find(a=>a.algorithm===item.algorithm).communities.find(g=>g.member_movie_ids.includes(260));
     const a=new Set(group.member_movie_ids),b=new Set(reference.member_movie_ids),j=[...a].filter(id=>b.has(id)).length/new Set([...a,...b]).size;
     const cell=card.locator('[data-experiment-algorithm="'+item.algorithm+'"]');
     assert.equal(await cell.locator('[data-target-size]').innerText(),group.size+' 部');
     assert.equal(await cell.locator('[data-modularity]').innerText(),item.metrics.weighted_modularity.toFixed(4));
     assert.equal(await cell.locator('[data-jaccard]').innerText(),j.toFixed(3));
    }
   }
   summary.parameter_comparison_queries=rows.map(r=>({query_id:r.query_id,graph_version:r.graph_version,k:r.comparison_metrics.n_communities}));
   await capture('03b-community-parameter-comparison');
   await page.locator('[data-pv-use-k="8"]').click();await ready();const selected=await result();
   assert.equal(selected.comparison_metrics.n_communities,8);assert.equal(await page.locator('[data-pv-experiment-k]').count(),0);
   assert.ok((await page.locator('.gv-ari').innerText()).includes(selected.comparison_metrics.between_algorithm_ari.toFixed(4)));
   await page.locator('[data-pv-k="6"]').click();await ready();
  });
  await check('shared-representation-control-is-labeled-and-registered-separately',async()=>{
   const chosen=await result();assert.ok(chosen.results.every(r=>r.params.representation_mode==='validation_selected'));
   assert.notDeepEqual(chosen.results[0].params.view,chosen.results[1].params.view);
   await page.locator('[data-pv-representation="shared"]').click();await ready();const shared=await result();
   assert.notEqual(chosen.query_id,shared.query_id);
   assert.deepEqual(shared.results[0].params.view,shared.results[1].params.view);
   assert.ok(shared.results.every(r=>r.params.representation_mode==='shared_graph_svd32'));
   assert.ok((await page.locator('.gv-method').innerText()).includes('同一图表示'));
   await capture('03c-shared-representation-control');
   await page.locator('[data-pv-representation="selected"]').click();await ready();
  });
  await check('unknown-community-with-overview-is-explicitly-rejected',async()=>{
   const response=await page.request.post(base+'/api/graph/tasks/'+summary.graph_task_id+'/query',{data:{task:'community',community_id:999,include_all_communities:true}});
   const r=await response.json();assert.equal(r.status,'unknown_community');assert.ok(r.results.every(a=>!a.communities.length));
  });
  await stage(3);
  await check('link-rank-movement-and-overlap-are-computed-from-real-rankings',async()=>{
   const r=await result();assert.equal(r.graph_version,summary.graph_version);
   const left=r.results.find(a=>a.algorithm==='pagerank'),right=r.results.find(a=>a.algorithm==='topic_pagerank');
   const common=left.ranking.filter(m=>right.ranking.some(v=>v.movie_id===m.movie_id));
   assert.ok((await page.locator('.gv-link-summary').innerText()).includes(common.length+' / '+left.ranking.length));
   assert.ok((await page.locator('.gv-rank-figure').innerText()).includes(right.ranking[0].title));
   assert.equal(right.params.seed.topic,'Sci-Fi');
   assert.ok(r.results.every(a=>a.metrics.converged&&Math.abs(a.metrics.score_sum-1)<1e-8));
   await capture('04-topic-ranking');
  });
  await check('unverified-movie-metadata-remains-marked-and-source-backed',async()=>{
   const r=await result(),flagged=r.results.flatMap(a=>a.ranking).filter(m=>m.metadata_unverified);
   assert.ok(flagged.length>0);assert.ok(flagged.some(m=>m.movie_id===296));
   assert.ok((await page.locator('.gv-rank-figure').innerText()).includes('元数据待核验'));
   assert.ok(await page.locator('.gv-score-bars .gv-unverified').count()>0);
  });
  await check('selected-alpha-values-and-independent-topic-probe-scope-are-visible',async()=>{
   const r=await result();assert.deepEqual(r.results.map(a=>a.params.alpha),[.85,.65]);
   const text=await page.locator('.gv-link-summary').innerText();assert.ok(text.includes('0.85')&&text.includes('0.65'));
   const topic=r.results[1].published_default_evaluation.test;
   assert.equal(topic.topics.length,6);assert.ok(topic.scope.includes('excluded from the teleport vector'));
   assert.ok((await page.locator('.gv-link-quality').last().innerText()).includes('0.8799'));
  });
  await check('changing-topic-retains-global-ranking-and-updates-personalized-ranking',async()=>{
   const first=summary.api_results.at(-1);await update({topic:'Drama'});const next=await result();
   assert.deepEqual(next.results.find(a=>a.algorithm==='pagerank').ranking,first.results.find(a=>a.algorithm==='pagerank').ranking);
   assert.notDeepEqual(next.results.find(a=>a.algorithm==='topic_pagerank').ranking,first.results.find(a=>a.algorithm==='topic_pagerank').ranking);
   await update({topic:'Sci-Fi'});
  });
  await check('topic-preset-shows-actual-animation-ranking-with-global-control',async()=>{
   const first=await result();await page.locator('[data-pv-topic="Animation"]').click();await ready();const next=await result();
   assert.equal(next.results[1].params.seed.topic,'Animation');assert.deepEqual(next.results[0].ranking,first.results[0].ranking);
   assert.notDeepEqual(next.results[1].ranking,first.results[1].ranking);await capture('04b-animation-topic');
   await page.locator('[data-pv-topic="Sci-Fi"]').click();await ready();
  });
  await check('alpha-preset-changes-both-recorded-score-vectors-and-retains-topic',async()=>{
   const rows=[];
   for(const alpha of [.65,.95]){
    await page.locator('[data-pv-alpha="'+alpha+'"]').click();await ready();const r=await result();rows.push(r);
    assert.ok(r.results.every(a=>a.params.alpha===alpha&&a.metrics.converged));assert.equal(r.results[1].params.seed.topic,'Sci-Fi');
    assert.ok((await page.locator('.pv-link-controls').innerText()).includes(alpha.toFixed(2)));
   }
   for(let i=0;i<2;i++)assert.notDeepEqual(rows[0].results[i].ranking,rows[1].results[i].ranking);
   assert.notEqual(rows[0].query_id,rows[1].query_id);await capture('04c-alpha-095');
   await page.locator('[data-pv-alpha="selected"]').click();await ready();
  });
  if(live){
   assert.ok(config.agent.configured,'--live requires a configured provider');
   for(let i=0;i<4;i++)await check('deepseek-stage-'+i+'-reads-named-query',async()=>{
    await stage(i);const selected=await result();
    const wait=page.waitForResponse(r=>r.url().endsWith('/api/agent/chat')&&r.request().method()==='POST',{timeout:120000});
    await page.locator('[data-pv-explain]').click();const response=await wait,data=await response.json();summary.model_responses.push({stage:i,query_id:selected.query_id,data});
    assert.ok(!data.error,JSON.stringify(data));
    const call=data.results.find(v=>v.tool==='read_graph_result'&&v.result.status==='completed');assert.ok(call,JSON.stringify(data));
    assert.equal(call.result.query_id,selected.query_id);assert.equal(call.result.graph_version,summary.graph_version);
    await page.locator('.pv-explain-text[data-tool-verified=true]').waitFor();
    await page.locator('.pv-explain').screenshot({path:dir+'/deepseek-'+i+'.png'});
   });
   await check('rank-seven-followup-reads-original-registered-item',async()=>{
    await stage(1);await update({count:10});const original=await result(),expected=original.results.find(a=>a.algorithm==='item_item').ranked_movies[6];
    await page.locator('#presentationToggle').click();await page.locator('#prompt').fill('解释刚才为'+original.user_id+'号用户生成的Item-Item推荐中第7部电影，读取原查询第7名及其真实图谱依据，不要重新推荐。');
    const wait=page.waitForResponse(r=>r.url().endsWith('/api/agent/stream')&&r.request().method()==='POST',{timeout:120000});await page.locator('#send').click();
    const response=await wait,events=(await response.text()).trim().split('\n').map(row=>JSON.parse(row)),answer=events.find(e=>e.type==='answer');summary.followup=answer;
    assert.ok(answer&&!answer.error);const selected=answer.results.find(r=>r.tool==='read_graph_result');assert.ok(selected,JSON.stringify(answer));
    assert.equal(selected.result.query_id,original.query_id);assert.equal(selected.result.selection.rank,7);
    const item=selected.result.evidence.results.find(a=>a.algorithm==='item_item').ranked_movies[0];assert.equal(item.movie_id,expected.movie_id);
    assert.ok(answer.reply.includes(expected.title));
    await page.locator('#presentationToggle').click();await ready();await update({count:10});
   });
   await check('deepseek-scoped-community-explanation-keeps-western-data-range',async()=>{
    const response=await page.request.post(base+'/api/agent/chat',{timeout:120000,data:{
     message:'只分析Western西部片的诱导子图，用两种社区算法，社区数4，解释这次计算范围和实际模块度。',
     source_task_id:config.latest_source_task_id,analysis_task_id:config.latest_analysis_task_id,graph_task_id:summary.graph_task_id,history:[]}});
    const data=await response.json();summary.scoped_explanation=data;assert.ok(!data.error,JSON.stringify(data));
    const entry=data.results.find(r=>r.result.task==='community'&&r.result.status==='completed');assert.ok(entry,JSON.stringify(data));
    assert.ok(entry.result.results.every(r=>r.scope.genre==='Western'&&r.params.n_clusters===4));
    assert.ok(data.reply.includes('Western 类型诱导子图（67 部电影）'));assert.ok(!data.reply.includes('全图'));
   });
  }
  await check('desktop-and-projector-layouts-have-no-horizontal-overflow',async()=>{
   await stage(0);await page.setViewportSize({width:1280,height:900});await capture('05-projector-1280');
   const width=await page.evaluate(()=>({page:document.documentElement.scrollWidth,screen:innerWidth,panel:document.getElementById('presentationView').scrollWidth,client:document.getElementById('presentationView').clientWidth}));
   assert.ok(width.page<=width.screen&&width.panel<=width.client,width);
   const previousFocus=await page.evaluate(()=>document.body.classList.contains('presentation-focus'));
   await page.locator('[data-pv-focus]').click();assert.notEqual(await page.evaluate(()=>document.body.classList.contains('presentation-focus')),previousFocus);
   await capture('06-focus-view');await page.locator('[data-pv-focus]').click();
   for(const i of [1,2,3]){
    await stage(i);if(i===2){await page.locator('[data-pv-compare]').click();await ready();}
    const w=await page.evaluate(()=>({width:document.documentElement.scrollWidth,screen:innerWidth,panel:document.getElementById('presentationView').scrollWidth,client:document.getElementById('presentationView').clientWidth}));
    assert.ok(w.width<=w.screen&&w.panel<=w.client,JSON.stringify(w));
    if(i===2){await capture('07-parameter-projector-1280');await page.locator('[data-pv-compare]').click();await ready();}
   }
  });
  assert.equal(summary.errors.length,0,JSON.stringify(summary.errors));
  assert.equal(summary.failed_requests.length,0,JSON.stringify(summary.failed_requests));
  summary.status='passed';
 }catch(error){summary.status='failed';summary.error=String(error);console.error(error);await page.screenshot({path:dir+'/failure.png'});process.exitCode=1;}
 finally{await save();await browser.close();}
 console.log('PRESENTATION',summary.status,summary.checks.length,'live='+live);
})().catch(error=>{console.error(error);process.exitCode=1});
