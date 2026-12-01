const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { randomUUID } = require('node:crypto');

// A small DOM double exercises the app's actual send/restore logic without a
// network, browser, API key, or generated model reply.
class Element {
  constructor(tag='div') { this.tagName=tag;this.children=[];this.dataset={};this.style={};this.hidden=false;this.value='';this.options=[];this.className='';this.attributes={};this.parts=new Map();this.listeners=new Map();this.isConnected=true;this.classList={add:()=>{},remove:()=>{},contains:()=>false,toggle:()=>{}}; }
  set innerHTML(value) { this.html=value;this.children=[];this.parts.clear(); }
  get innerHTML() { return this.html || ''; }
  append(...nodes) { for(const node of nodes){node.parent=this;this.children.push(node);} }
  appendChild(node) {this.append(node);return node;}
  replaceChildren(...nodes) {this.children=[];this.append(...nodes);}
  querySelector(selector) { if(!this.parts.has(selector))this.parts.set(selector,new Element());return this.parts.get(selector); }
  querySelectorAll() { return []; }
  setAttribute(key,value) {this.attributes[key]=value;}
  removeAttribute(key) {delete this.attributes[key];}
  addEventListener(type,listener) {if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(listener);}
  removeEventListener(type,listener) {this.listeners.get(type)?.delete(listener);}
  scrollIntoView() {}
  focus() {}
  remove() {if(this.parent)this.parent.children=this.parent.children.filter(node=>node!==this);this.isConnected=false;}
}
function app() {
  const elements=new Map(),storage=new Map();
  const context=vm.createContext({console,crypto:{randomUUID},setInterval:()=>1,clearInterval(){},setTimeout,clearTimeout,confirm:()=>true,
    requestAnimationFrame:()=>1,cancelAnimationFrame(){},TextDecoder,Uint8Array,
    document:{body:new Element('body'),getElementById(id){if(!elements.has(id))elements.set(id,new Element());return elements.get(id);},createElement:tag=>new Element(tag),querySelector:()=>new Element(),querySelectorAll:()=>[],addEventListener(){}},
    localStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)}});
  const html=fs.readFileSync('index.html','utf8'),script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
  vm.runInContext(script.slice(0,script.lastIndexOf('  renderPendingScores(); renderSessionList();')),context);
  vm.runInContext('poll=async()=>{};pollAnalysis=async()=>{};',context);
  const run=code=>vm.runInContext(code,context);
  return {run,elements,storage};
}
const prediction={status:'completed',task:'classification',user_id:635,movie_id:1,movie_title:'Toy Story',results:[{algorithm:'logistic_regression',positive_probability:.924,predicted_high_rating:true,decision_threshold:.3,test_metrics:{f1:.745}}]};
const preparedFixture={version:'prepared-fixture-v2',graphVersion:'fixture-graph',projectionVersion:'fixture-projection',session:{id:'prepared-fixture',title:'项目问答',taskId:'111111111111',analysisTaskId:'222222222222',graphTaskId:'333333333333',schemaVersion:3,preparedVersion:'prepared-fixture-v2',messages:[{id:'q1',role:'user',content:'问题',questionLabel:'来源'},{id:'a1',role:'assistant',content:'基于实际结果的答复'}]}};
test('published conversation restores upstream status and actual artifact links without changing its messages',async()=>{
  const a=app();a.run(`sessions=[${JSON.stringify(preparedFixture.session)}];getJson=async url=>url.endsWith('/artifacts')?{artifacts:[{name:'report.json'},{name:'profiles.json'}]}:url.endsWith('/report')?{unresolved_ties:{total_retained:2}}:{status:'complete',engine:'hadoop-streaming'};`);
  await a.run("restoreSession('prepared-fixture')");
  assert.equal(a.elements.get('taskId').textContent,'111111111111');assert.equal(a.elements.get('analysisTaskId').textContent,'222222222222');
  assert.equal(a.elements.get('statusPill').textContent,'已完成');assert.equal(a.elements.get('analysisState').textContent,'已完成');
  assert.equal(a.elements.get('evidenceState').textContent,'已生成');assert.equal(a.elements.get('analysisFilesState').textContent,'已生成');
  assert.match(a.elements.get('evidenceLinks').innerHTML,/111111111111\/manifest/);assert.match(a.elements.get('analysisLinks').innerHTML,/222222222222\/artifacts\/profiles.json/);
  assert.equal(a.elements.get('inspector').attributes['aria-busy'],'false');assert.equal(a.run('sessions[0].messages.length'),2);
});
test('late published-context response cannot overwrite a subsequently selected conversation',async()=>{
  const a=app();let finish;const pending=new Promise(resolve=>{finish=resolve;});
  a.run(`sessions=[${JSON.stringify(preparedFixture.session)},{id:'next',taskId:null,analysisTaskId:null,messages:[]}];`);
  a.run('getJson=async()=>null;');a.run('getJson');
  const previous=a.run('globalThis');previous.getJson=()=>pending;
  const restored=a.run("restoreSession('prepared-fixture')");await a.run("restoreSession('next')");finish({status:'complete',engine:'stale-engine'});await restored;
  assert.equal(a.elements.get('taskId').textContent,'—');assert.equal(a.elements.get('analysisTaskId').textContent,'—');
  assert.equal(a.elements.get('evidenceState').textContent,'未生成');assert.equal(a.elements.get('taskEngine').textContent,'—');
});
test('failed artifact read is visible while completed task and saved answer remain intact',async()=>{
  const a=app();a.run(`sessions=[${JSON.stringify(preparedFixture.session)}];getJson=async url=>{if(url.endsWith('/report')||url.endsWith('/artifacts'))throw Error('fixture connection failure');return {status:'complete'};};`);
  await a.run("restoreSession('prepared-fixture')");
  assert.equal(a.elements.get('statusPill').textContent,'已完成');assert.equal(a.elements.get('evidenceState').textContent,'读取失败');
  assert.equal(a.elements.get('analysisFilesState').textContent,'读取失败');assert.equal(a.run('sessions[0].messages.length'),2);
});
test('reduced motion keeps navigation immediate and skips content animations',()=>{
  const a=app();a.run("matchMedia=()=>({matches:true});$('motionTarget');");
  const element=a.elements.get('motionTarget');let animationCalls=0,scrollOptions;
  element.animate=()=>{animationCalls++;throw Error('animation should be skipped');};
  element.scrollIntoView=options=>{scrollOptions=options;};
  a.run("UIMotion.reveal($('motionTarget'));UIMotion.navigate($('motionTarget'),{highlight:true});UIMotion.toggleDetails($('motionTarget'),true);UIMotion.show($('motionTarget'),false);");
  assert.equal(element.hidden,true);assert.equal(element.inert,true);
  a.run("UIMotion.show($('motionTarget'),true);UIMotion.swap(()=>{$('motionTarget').textContent='latest';},()=>$('motionTarget'));");
  assert.equal(animationCalls,0);assert.equal(scrollOptions.behavior,'auto');assert.equal(element.open,true);assert.equal(element.hidden,false);assert.equal(element.textContent,'latest');
});
test('rapid panel open-close-open keeps the last request visible and interactive',async()=>{
  const a=app();a.run("$('motionPanel').hidden=true;getComputedStyle=()=>({opacity:'.5',translate:'0px 4px'});");
  const element=a.elements.get('motionPanel'),records=[];
  element.animate=()=>{let finish;const record={finished:new Promise(resolve=>{finish=resolve;}),cancelled:false,cancel(){this.cancelled=true;},finish:()=>finish()};records.push(record);return record;};
  a.run("UIMotion.show($('motionPanel'),true);UIMotion.show($('motionPanel'),false);UIMotion.show($('motionPanel'),true);");
  records.forEach(r=>r.finish());await new Promise(resolve=>setImmediate(resolve));
  assert.equal(records[0].cancelled,true);assert.equal(records[1].cancelled,true);
  assert.equal(element.hidden,false);assert.equal(element.inert,false);assert.equal(a.run("UIMotion.isShown($('motionPanel'))"),true);
  a.run("UIMotion.show($('motionPanel'),false);");assert.equal(element.inert,true);
  records.at(-1).finish();await new Promise(resolve=>setImmediate(resolve));assert.equal(element.hidden,true);
});
test('rapid view changes cannot commit an older deferred view update',()=>{
  const a=app(),updates=[];let skipped=0;
  a.run("document.documentElement={style:{setProperty(){}}};");
  a.run('document').startViewTransition=callback=>{updates.push(callback);return {skipTransition(){skipped++;},ready:Promise.resolve(),finished:Promise.resolve()};};
  a.run("UIMotion.swap(()=>{$('view').textContent='presentation';},()=>$('view'));UIMotion.swap(()=>{$('view').textContent='conversation';},()=>$('view'),{direction:-1});");
  updates.forEach(update=>update());assert.equal(skipped,1);assert.equal(a.elements.get('view').textContent,'conversation');
});
test('directory clicks wait for the conversation view and only navigate to the latest question',async()=>{
  const a=app();a.run("Presentation={open:()=>{}};$('messages');");let finish;const pending=new Promise(resolve=>{finish=resolve;});
  a.run('Presentation').open=()=>pending;
  const scrolls=[],messages=a.elements.get('messages');messages.querySelector=selector=>({scrollIntoView:()=>scrolls.push(selector),querySelector:()=>null});
  const click=[...a.elements.get('preparedQuestions').listeners.get('click')][0];
  const first=click({target:{closest:()=>({dataset:{question:'q1'}})}});
  const second=click({target:{closest:()=>({dataset:{question:'q2'}})}});
  assert.equal(scrolls.length,0);finish();await Promise.all([first,second]);
  assert.deepEqual(scrolls,['[data-message-id="q2"]']);
});
function directoryFixture() {
  const a=app();
  a.run(`sessions=[{id:'directory',preparedVersion:'fixture',messages:${JSON.stringify(['q1','q2','q3'].map(id=>({id,role:'user',questionLabel:id,content:id})))}}];activeSessionId='directory';selectedQuestionId='q1';$('conversationBody');$('messages');`);
  const container=a.elements.get('conversationBody'),messages=a.elements.get('messages'),directory=a.elements.get('preparedQuestions');
  Object.assign(container,{clientHeight:500,scrollHeight:2600,scrollTop:0,getBoundingClientRect:()=>({top:100,bottom:600})});
  const rows=['q1','q2','q3'].map((id,i)=>{
    const row=new Element('button');row.dataset.question=id;row.getBoundingClientRect=()=>({top:120+i*40,bottom:152+i*40});return row;
  });
  directory.querySelectorAll=()=>rows;
  const links=directory.querySelector('.question-links'),railScrolls=[];
  Object.assign(links,{clientHeight:100,scrollTop:0,getBoundingClientRect:()=>({top:100,bottom:200}),scrollTo:options=>railScrolls.push(options)});
  messages.querySelector=selector=>{
    const i=['q1','q2','q3'].findIndex(id=>selector==='[data-message-id="'+id+'"]');
    return i<0?null:{getBoundingClientRect:()=>({top:140+[0,900,2100][i]-container.scrollTop})};
  };
  return {...a,container,rows,railScrolls};
}
test('manual conversation scrolling tracks the question throughout a long answer and when scrolling back',()=>{
  const a=directoryFixture();
  a.container.scrollTop=700;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q1');
  a.container.scrollTop=900;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q2');
  assert.equal(a.rows[1].attributes['aria-current'],'location');assert.equal(a.rows[0].attributes['aria-current'],undefined);
  a.container.scrollTop=1800;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q2');
  a.container.scrollTop=2100;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q3');
  assert.equal(a.railScrolls.length,1);assert.equal(a.railScrolls[0].behavior,'smooth');
  a.container.scrollTop=900;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q2');
  assert.equal(a.rows[2].attributes['aria-current'],undefined);
});
test('directory endpoints handle a short last answer and ignore a hidden or unrelated conversation',()=>{
  const a=directoryFixture();
  a.container.scrollHeight=2200;a.container.scrollTop=1700;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q3');
  a.container.scrollTop=0;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q1');
  a.container.scrollHeight=500;a.run('syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q1');
  a.container.scrollHeight=2600;a.container.scrollTop=2100;a.run('Presentation={isOpen:()=>true};syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q1');
  a.run('Presentation.isOpen=()=>false;sessions[0].preparedVersion=null;syncDirectoryToScroll()');assert.equal(a.run('selectedQuestionId'),'q1');
});
test('directory scroll work is batched and a queued frame uses the latest conversation only',()=>{
  const a=directoryFixture(),frames=[];
  a.run('requestAnimationFrame');a.run('globalThis').requestAnimationFrame=callback=>{frames.push(callback);return frames.length;};
  const scroll=[...a.container.listeners.get('scroll')][0];
  a.container.scrollTop=900;scroll();scroll();assert.equal(frames.length,1);
  frames.shift()();assert.equal(a.run('selectedQuestionId'),'q2');
  a.container.scrollTop=2100;scroll();a.run("activeSessionId='another-session'");frames.shift()();
  assert.equal(a.run('selectedQuestionId'),'q2');
});
test('rapid disclosure toggles finish at the latest state without leaving clipped content',async()=>{
  const a=app();a.run("$('motionDetails');getComputedStyle=()=>({borderTopWidth:'1',borderBottomWidth:'1',paddingTop:'0',paddingBottom:'0'});");
  const element=a.elements.get('motionDetails');element.open=false;element.scrollHeight=220;element.style.overflow='';
  element.getBoundingClientRect=()=>({height:element.open?220:32});
  element.querySelector=()=>({getBoundingClientRect:()=>({height:30})});
  const records=[];element.animate=()=>{const record={cancelled:false,finished:Promise.resolve(),cancel(){this.cancelled=true;}};records.push(record);return record;};
  a.run("UIMotion.toggleDetails($('motionDetails'));UIMotion.toggleDetails($('motionDetails'));");
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(records[0].cancelled,true);assert.equal(element.open,false);assert.equal(element.style.overflow,'');
});
test('conversation labels are removed while source snapshots remain intact',()=>{
  const a=app();const session=JSON.parse(JSON.stringify(preparedFixture.session));
  session.messages[1].time='预置问答 · 已核验结果';session.messages[1].graphResults=[{taskId:'333333333333',queryId:'registered-query'}];
  const actual=JSON.parse(a.run(`JSON.stringify(normalizeSession(${JSON.stringify(session)}))`));
  assert.equal(actual.messages[1].time,'');assert.deepEqual(actual.messages[1].graphResults,session.messages[1].graphResults);
});
test('model display uses the verified version and preserves unknown model identities',()=>{
  const a=app();a.run("renderModelStatus({configured:true,model:'deepseek-flash'});");
  assert.equal(a.elements.get('modelLabel').textContent,'DeepSeek-V4.1-Flash-1017');
  a.run("renderModelStatus({configured:true,model:'custom-model'});");assert.equal(a.elements.get('modelLabel').textContent,'custom-model');
});
test('iteration-two entry returns with its own source and survives opening the project chat',async()=>{
  const a=app();a.run(`sessions=[${JSON.stringify(preparedFixture.session)}];activeSessionId='prepared-fixture';`);
  a.run("retainIterationTwoConversation({latest_analysis_task_id:'222222222222',latest_analysis_source_task_id:'111111111111'});");
  let saved=JSON.parse(a.storage.get('movielensAgentSessionsV2'));const second=saved.find(s=>s.iteration===2);
  assert.ok(second);assert.equal(second.taskId,'111111111111');assert.equal(second.analysisTaskId,'222222222222');assert.equal(second.graphTaskId,null);
  a.run("$('preparedConversation');");a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.run("getJson=async()=>({status:'complete',graph_version:'fixture-graph',projection_version:'fixture-projection'});");
  assert.equal(await a.run('installPreparedConversation()'),true);
  saved=JSON.parse(a.storage.get('movielensAgentSessionsV2'));assert.equal(saved.length,2);assert.ok(saved.some(s=>s.iteration===2));
});
test('unavailable prepared sources leave existing conversations untouched',async()=>{
  const a=app();a.run("createSession('existing');");
  const before=a.storage.get('movielensAgentSessionsV2');
  a.run("$('preparedConversation');");a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.run("getJson=async()=>({status:'unavailable'});");
  assert.equal(await a.run('installPreparedConversation()'),false);
  assert.equal(a.storage.get('movielensAgentSessionsV2'),before);
  assert.equal(a.storage.get('movielensArchivedSessionsV1'),undefined);
});
test('confirmed cleanup retains one iteration-two demo and removes other conversations and archives',async()=>{
  const a=app();a.run(`sessions=[${JSON.stringify(preparedFixture.session)},{id:'old-two',iteration:2,analysisTaskId:'old-analysis',messages:[]},{id:'matching-two',iteration:2,analysisTaskId:'222222222222',messages:[{id:'note',role:'assistant',content:'retained followup'}]},{id:'old-three',title:'old project chat',messages:[]}];activeSessionId='prepared-fixture';$('preparedConversation');`);
  a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.run("getJson=async()=>({status:'complete',graph_version:'fixture-graph',projection_version:'fixture-projection'});");
  assert.equal(await a.run('installPreparedConversation()'),true);
  const saved=JSON.parse(a.storage.get('movielensAgentSessionsV2'));
  assert.deepEqual(saved.map(s=>s.id),['prepared-fixture','matching-two']);assert.equal(saved[1].messages[0].content,'retained followup');
  assert.equal(a.storage.get('movielensArchivedSessionsV1'),undefined);
});
test('repeated cleanup preserves followups on the retained project conversation',async()=>{
  const a=app();a.run("createSession('existing');");
  a.run("$('preparedConversation');");a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.run("getJson=async()=>({status:'complete',graph_version:'fixture-graph',projection_version:'fixture-projection'});");
  assert.equal(await a.run('installPreparedConversation()'),true);
  assert.equal(JSON.parse(a.storage.get('movielensAgentSessionsV2')).length,1);
  assert.equal(a.storage.get('movielensArchivedSessionsV1'),undefined);
  a.run("currentSession().messages.push({id:'followup',role:'user',content:'继续追问'});saveSessions();createSession('extra');");
  assert.equal(JSON.parse(a.storage.get('movielensAgentSessionsV2')).length,2);
  assert.equal(await a.run('installPreparedConversation()'),true);
  const saved=JSON.parse(a.storage.get('movielensAgentSessionsV2'));
  assert.equal(saved.length,1);assert.ok(saved[0].messages.some(m=>m.id==='followup'));
});
test('cancelled cleanup preserves both active and archived conversations',async()=>{
  const a=app();a.run("createSession('existing');$('preparedConversation');confirm=()=>false;getJson=async()=>({status:'complete',graph_version:'fixture-graph',projection_version:'fixture-projection'});");
  a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.storage.set('movielensArchivedSessionsV1',JSON.stringify({sessions:[{id:'archived',messages:[]}]}));
  const saved=a.storage.get('movielensAgentSessionsV2'),archive=a.storage.get('movielensArchivedSessionsV1');
  assert.equal(await a.run('installPreparedConversation()'),false);
  assert.equal(a.storage.get('movielensAgentSessionsV2'),saved);assert.equal(a.storage.get('movielensArchivedSessionsV1'),archive);
});
test('cleanup recovers the matching iteration-two demo before clearing its old archive',async()=>{
  const a=app();a.run(`sessions=[${JSON.stringify(preparedFixture.session)}];activeSessionId='prepared-fixture';$('preparedConversation');getJson=async()=>({status:'complete',graph_version:'fixture-graph',projection_version:'fixture-projection'});`);
  a.elements.get('preparedConversation').textContent=JSON.stringify(preparedFixture);
  a.storage.set('movielensArchivedSessionsV1',JSON.stringify({sessions:[{id:'saved-two',title:'迭代二',analysisTaskId:'222222222222',messages:[{id:'answer',role:'assistant',content:'saved result'}]}]}));
  assert.equal(await a.run('installPreparedConversation()'),true);
  const saved=JSON.parse(a.storage.get('movielensAgentSessionsV2'));
  assert.equal(saved.length,2);assert.equal(saved[1].iteration,2);assert.equal(saved[1].messages[0].content,'saved result');assert.equal(a.storage.get('movielensArchivedSessionsV1'),undefined);
});
test('copy cleanup removes prepared interaction hints and preserves metrics, sources, and later messages',()=>{
  const a=app();const result=JSON.parse(a.run(`JSON.stringify(normalizeSession({preparedVersion:'copy-v1',messages:[{id:'original',prepared:true,role:'assistant',content:'NDCG=0.2225。点击电影可回查真实图谱路径，分数用于各自排序。',graphResults:[{queryId:'kept-query'}]},{id:'followup',role:'assistant',content:'点击电影可回查真实图谱路径，保留这次回复'}]}))`));
  assert.equal(result.messages[0].content,'NDCG=0.2225。分数用于各自排序。');assert.equal(result.messages[0].graphResults[0].queryId,'kept-query');
  assert.equal(result.messages[1].content,'点击电影可回查真实图谱路径，保留这次回复');
});
const clusters={status:'completed',task:'clustering',user_id:635,profile:{train_ratings:31,high_rate:.935,top_genres:[]},results:[{algorithm:'kmeans',cluster_id:0,metrics:{silhouette:.148},segment:{size:2515,top_genres:['Drama'],summary:'Drama',representative_movies:[]}}]};
async function send(app,result,question) {
  app.run(`streamAgent=async()=>(${JSON.stringify({reply:question+' answer',result})});$('prompt').value=${JSON.stringify(question)};`);
  await app.run('send()');
}

test('a second question keeps the first structured result on its own assistant message',async()=>{
  const a=app();await send(a,prediction,'prediction');await send(a,clusters,'clusters');
  const messages=JSON.parse(a.storage.get('movielensAgentSessionsV2'))[0].messages.filter(m=>m.role==='assistant');
  assert.equal(messages[0].analysis?.results?.[0]?.task,'classification');
  assert.equal(messages[1].analysis?.results?.[0]?.task,'clustering');
  assert.notEqual(messages[0].id,messages[1].id);
  assert.equal(a.run('resultViews.size'),2);
});

test('refresh and session switching restore both per-message result snapshots',async()=>{
  const a=app();await send(a,prediction,'prediction');await send(a,clusters,'clusters');
  const saved=a.storage.get('movielensAgentSessionsV2');
  a.run(`sessions=JSON.parse(${JSON.stringify(saved)});restoreSession(sessions[0].id);`);
  assert.equal(a.run('resultViews.size'),2);
  assert.equal(a.run("[...resultViews.values()].filter(view=>view.root.innerHTML.includes('Toy Story')).length"),1);
  assert.equal(a.run("[...resultViews.values()].filter(view=>view.root.innerHTML.includes('2,515')).length"),1);
});

test('switching a result tab affects only its own message and persists the choice',async()=>{
  const a=app();const report={source:{task_id:'source',clean_data_version:'clean'},configuration:{n_clusters:3},split:{},classification:{algorithms:{}},clustering:{eligible_users:5301,algorithms:{kmeans:{segments:[{size:5301}]}}},reduction:{original_dimensions:37,algorithms:{pca:{actual_dimensions:2}}}};
  await send(a,{task:'analysis_report',report},'report one');
  await send(a,{task:'analysis_report',report},'report two');
  const before=a.run('[...resultViews.values()][1].root.innerHTML');
  a.run("[...resultViews.values()][0].selectTab('clustering')");
  assert.equal(a.run('[...resultViews.values()][1].root.innerHTML'),before);
  const messages=JSON.parse(a.storage.get('movielensAgentSessionsV2'))[0].messages.filter(m=>m.role==='assistant');
  assert.equal(messages[0].analysis.tab,'clustering');
  assert.equal(messages[1].analysis.tab,'overview');
  const ids=a.run("[...resultViews.values()].flatMap(view=>[...view.root.innerHTML.matchAll(/\\bid=\"([^\"]+)\"/g)].map(match=>match[1]))");
  assert.equal(new Set(ids).size,ids.length);
});

test('legacy sessions retain all text and migrate the one existing result only once',()=>{
  const a=app();
  a.run(`sessions=[{id:'legacy',messages:[{role:'user',content:'first question'},{role:'assistant',content:'first answer'},{role:'user',content:'second question'},{role:'assistant',content:'second answer'}],lastResult:[${JSON.stringify(clusters)}]}];normalizeSession(sessions[0]);normalizeSession(sessions[0]);`);
  assert.equal(a.run('sessions[0].messages.length'),4);
  assert.equal(a.run('sessions[0].messages[1].content'),'first answer');
  assert.equal(a.run('sessions[0].messages.filter(message=>message.analysis).length'),1);
  assert.equal(a.run('sessions[0].messages[3].analysis.results[0].task'),'clustering');
  assert.equal(a.run('new Set(sessions[0].messages.map(message=>message.id)).size'),4);
});

test('a failed background task updates its own pending card and persists the reason',async()=>{
  const a=app();
  a.run("analysisTaskId='123456abcdef';lastAnalysisStatus='queued';streamAgent=async()=>({reply:'任务已提交',analysis_task_id:'123456abcdef'});$('prompt').value='start analysis';");
  await a.run('send()');
  a.run("renderAnalysisStatus({analysis_task_id:'123456abcdef',status:'failed',error:'fixture training failure'})");
  const message=JSON.parse(a.storage.get('movielensAgentSessionsV2'))[0].messages.at(-1);
  assert.equal(message.analysis.pending,false);
  assert.match(message.analysis.error,/fixture training failure/);
  assert.match(a.run('[...resultViews.values()][0].root.innerHTML'),/fixture training failure/);
  assert.match(a.run('[...resultViews.values()][0].root.innerHTML'),/未完成/);
});

test('reusing the task overview disposes the previous tab handlers',()=>{
  const a=app();
  a.run("createAnalysisView($('analysisResults'),{taskId:null,results:[]});createAnalysisView($('analysisResults'),{taskId:null,results:[]});");
  assert.equal(a.run("$('analysisResults').listeners.get('click').size"),1);
  assert.equal(a.run("$('analysisResults').listeners.get('keydown').size"),1);
});

test('numbered reply paragraphs preserve their ordinal values across blank lines',()=>{
  const a=app();const html=a.run("formatMessage('1. 第一项\\n\\n2. 第二项\\n\\n3. 第三项')");
  assert.match(html,/<ol start="2">/);
  assert.match(html,/<ol start="3">/);
});

test('new governance selects its source immediately and releases the old analysis',async()=>{
  const a=app();await send(a,prediction,'first prediction');
  a.run("taskId='111111111111';analysisTaskId='aaaaaaaaaaaa';preferredSourceTaskId='111111111111';$('sourceTaskSelect').value='111111111111';streamAgent=async()=>({reply:'新任务已提交',task_id:'222222222222',reset_analysis:true});$('prompt').value='重新清洗';");
  await a.run('send()');
  // A running source is not yet an available dropdown option. It still must
  // override the old source before and after the dropdown refresh.
  a.run("$('sourceTaskSelect').value='111111111111'");
  assert.equal(a.run('selectedSourceTaskId()'),'222222222222');
  assert.equal(a.run('analysisTaskId'),null);
  assert.equal(a.run('resultViews.size'),1);
});

test('completed analysis does not hide an explicitly read governance report',()=>{
  const a=app();
  const counts={users:{rows:1},movies:{rows:1},ratings:{rows:1}};
  const report={raw:{scores:{Accurate:99},counts},clean:{scores:{Accurate:99},counts},
    interpretation:{},limitations:[],issues:{},examples:[],normalized_records:{users:0,movies:0,ratings:0},time_boundaries:{},quality_method:{}};
  a.run(`analysisTaskId='aaaaaaaaaaaa';lastAnalysisStatus='complete';getJson=async()=>({table:'users',sample:[]});renderReport(${JSON.stringify(report)})`);
  assert.equal(a.elements.get('results').hidden,false);
});
