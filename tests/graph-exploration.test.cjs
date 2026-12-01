const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function visuals(){const context=vm.createContext({console});vm.runInContext(fs.readFileSync('graph-visuals.js','utf8'),context);return vm.runInContext('GraphVisuals',context);}
function graph(size){return {nodes:Array.from({length:size},(_,i)=>({id:'movie:'+i,type:'movie',label:'Film '+i})),edges:Array.from({length:size-1},(_,i)=>({source:'movie:0',target:'movie:'+(i+1),weight:.5}))};}
function recommendationFixture(){
  const proof=(id,title,witness,markers)=>({kind:'training_shared_positive_users',nodes:['user:1','movie:'+id,'user:'+witness,'movie:99'],relation_ids:['history:'+id,'witness:'+id,'candidate:'+witness],historical_movie_title:title,historical_rating:5,witness_user_id:witness,common_training_users:14,metadata_unverified_entities:markers});
  return {user_id:1,requested_count:1,graph_version:'fixture',exclusions:{genres:[]},results:[{algorithm:'item_item',params:{},evaluation:{test:{}},ranked_movies:[{rank:1,movie_id:99,title:'Actual candidate',score:.125,genres:['Drama'],evidence:[proof(42,'Conflicted history',2,['movie:42']),proof(43,'Unconflicted history',3,[])]}]}]};
}
test('resolved movie labels and derived user groups are clearly named without changing the original metadata',()=>{
  const v=visuals(),input={nodes:[{id:'user:1',type:'user',label:'User',metadata_conflict:1},
    {id:'movie:296',type:'movie',label:'Conflicting title',display_label:'Verified title',metadata_conflict:1,display_metadata_conflict:false},
    {id:'user_group:kmeans:0',type:'user_group',label:'kmeans 群 0'},
    {id:'user_group:agglomerative:0',type:'user_group',label:'agglomerative 群 0'}],edges:[]};
  const before=JSON.stringify(input),html=v.network(input,'explorer');
  assert.match(html,/Verified title/);assert.match(html,/KMeans用户群 0/);assert.match(html,/Ward用户群 0/);
  assert.doesNotMatch(html,/待核验|电影 1|Conflicting title/);assert.equal(JSON.stringify(input),before);
});
test('recommendation uses reference-checked display names while preserving raw ranking fields',()=>{
  const v=visuals(),result=recommendationFixture(),movie=result.results[0].ranked_movies[0];
  movie.display_title='Reference candidate';movie.metadata_unverified=true;movie.metadata_resolution={version:'reference-v'};
  movie.evidence.forEach(p=>{p.historical_movie_display_title='Reference history';p.display_metadata_unresolved_entities=[];});
  const before=JSON.stringify(result),html=v.recommendation(result);
  assert.match(html,/Reference candidate/);assert.match(html,/Reference history/);
  assert.doesNotMatch(html,/元数据冲突待核验|路径中的电影元数据含未核验冲突/);
  assert.equal(JSON.stringify(result),before);
});
test('default recommendation path prefers an existing unconflicted path while retaining raw evidence and ranking',()=>{
  const v=visuals(),result=recommendationFixture(),before=JSON.stringify(result),movie=result.results[0].ranked_movies[0];
  assert.equal(v.preferredEvidence(movie.evidence),movie.evidence[1]);
  const html=v.recommendation(result),reason=html.match(/<p class="gv-reason">([\s\S]*?)<\/p>/)[1];
  assert.match(reason,/Unconflicted history/);assert.doesNotMatch(reason,/Conflicted history/);
  assert.match(html,/data-entity-id="movie:43"/);assert.doesNotMatch(html,/data-entity-id="movie:42"/);
  const record=html.match(/<details class="gv-evidence-record">([\s\S]*?)<\/details>/)[1];
  assert.match(record,/Conflicted history/);assert.match(record,/history:42/);assert.match(record,/history:43/);assert.match(record,/元数据待核验/);
  assert.equal(JSON.stringify(result),before);assert.equal(movie.rank,1);assert.equal(movie.score,.125);
});
test('legacy and fully flagged evidence retain their original order and uncertainty',()=>{
  const v=visuals(),result=recommendationFixture(),proofs=result.results[0].ranked_movies[0].evidence;
  proofs[1].metadata_unverified_entities=['movie:43'];assert.equal(v.preferredEvidence(proofs),proofs[0]);
  assert.match(v.recommendation(result),/路径中的电影元数据含未核验冲突/);
  delete proofs[1].metadata_unverified_entities;assert.equal(v.preferredEvidence(proofs),proofs[0]);
  delete proofs[0].metadata_unverified_entities;assert.equal(v.preferredEvidence(proofs),proofs[0]);assert.equal(v.preferredEvidence([]),undefined);
  proofs[1].metadata_unverified_entities=[];assert.equal(v.preferredEvidence(proofs),proofs[1]);
});
test('bounded graph views retain their center and only include supplied edges between displayed nodes',()=>{
  const v=visuals(),input=graph(40),before=JSON.stringify(input);
  input.edges.push({source:'movie:0',target:'movie:missing',weight:1});
  const expected=JSON.stringify(input),html=v.network(input,'neighborhood',{center:'movie:39'});
  const ids=[...html.matchAll(/data-entity-id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(ids.length,25);assert.equal(ids[0],'movie:39');assert.equal(new Set(ids).size,25);
  assert.doesNotMatch(html,/movie:missing/);
  for(const match of html.matchAll(/data-from="([^"]+)" data-to="([^"]+)"/g))assert.ok(ids.includes(match[1])&&ids.includes(match[2]));
  assert.equal(JSON.stringify(input),expected);assert.notEqual(before,expected);
  assert.equal([...v.network(input,'community').matchAll(/data-entity-id=/g)].length,20);
  assert.equal([...v.network(input,'community',{expanded:true}).matchAll(/data-entity-id=/g)].length,40);
  assert.match(html,/gv-edge-target/);
});
test('old saved link records distinguish user/movie seeds from six-topic benchmarks',()=>{
  const v=visuals();
  for(const [seed,kind,label] of [[{user_id:635},'user','当前用户种子未单独评测'],[{movie_id:260},'movie','当前电影种子未单独评测'],[{topic:'Drama'},'topic','六主题平均']]){
    const item={algorithm:'topic_pagerank',params:{seed,alpha:.65},evaluation_matches_current_alpha:true,published_default_evaluation:{test:{macro_ndcg_at_20:.8799}},metrics:{converged:true,fit_seconds:.01}};
    const actual=v.evaluationContext(item);assert.equal(actual.query_seed_type,kind);assert.equal(actual.current_query_evaluated,false);
    assert.match(v.links({results:[{...item,ranking:[]}]}),new RegExp(label));
    const table=v.taskDetails(item,'link_analysis');assert.match(table,new RegExp(label));assert.match(table,/本次结果已单独评测<\/th><td>否/);
  }
});
test('community edge click targets avoid the labels of intervening film nodes',()=>{
  const html=visuals().network(graph(6),'community');
  const nodes=[...html.matchAll(/class="gv-node [^"]*"[^>]*transform="translate\(([\d.]+),([\d.]+)\)"/g)].map(m=>[Number(m[1]),Number(m[2])]);
  const targets=[...html.matchAll(/class="gv-edge-target"[^>]*cx="([\d.]+)" cy="([\d.]+)"/g)].map(m=>[Number(m[1]),Number(m[2])]);
  assert.equal(targets.length,5);assert.equal(nodes.length,6);
  for(const [x,y] of targets)assert.ok(nodes.every(([nx,ny])=>Math.hypot(nx-x,ny-y)>20),'edge target must remain outside node circles');
  assert.match(fs.readFileSync('graph-browser.css','utf8'),/\.gv-node text\{pointer-events:none\}/);
});
test('explorer renders the complete supplied bounded graph without inventing or modifying entities',()=>{
  const v=visuals(),input=graph(65);input.edges.push({id:'rating-real',type:'rated',source:'movie:0',target:'movie:64',rating:5});
  const before=JSON.stringify(input),html=v.network(input,'explorer',{center:'movie:64'});
  assert.equal([...html.matchAll(/data-entity-id=/g)].length,65);
  assert.match(html,/65 个实际节点 · 65 条实际关系/);assert.match(html,/data-relation-id="rating-real"/);
  assert.match(html,/data-wheel-zoom="true"/);assert.match(html,/data-entity-id="movie:64"/);assert.equal(JSON.stringify(input),before);
  assert.doesNotMatch(v.network({nodes:[],edges:[]},'explorer'),/<svg/);
});
test('path buttons expose every registered path and leave original evidence intact',()=>{
  const v=visuals(),result=recommendationFixture(),before=JSON.stringify(result),html=v.recommendation(result);
  assert.match(html,/data-pick-proof="item_item:99:0" aria-pressed="false"/);
  assert.match(html,/data-pick-proof="item_item:99:1" aria-pressed="true"/);
  assert.equal(JSON.stringify(result),before);
});
test('relation details keep raw ratings separate from projection weights and escape source text',()=>{
  const v=visuals();
  const raw=v.edgeDetail({relation:{id:'r:1',type:'rated',source:'user:1',target:'movie:1',rating:5,timestamp:10,training_cutoff:20},endpoints:{source:{id:'user:1',label:'User'},target:{id:'movie:1',label:'<script>bad</script>'}}});
  assert.match(raw,/5 \/ 5/);assert.match(raw,/关系库主键/);assert.doesNotMatch(raw,/<script>/);
  const derived=v.edgeDetail({source:'movie:1',target:'movie:2',weight:.125},{graph_version:'graph-v',projection_version:'projection-v'});
  assert.match(derived,/0.125000/);assert.match(derived,/不是评分/);assert.match(derived,/projection-v/);assert.doesNotMatch(derived,/关系库主键/);
});
test('resource tables identify recorded work and avoid calling matrix storage peak memory',()=>{
  const v=visuals(),table=v.taskDetails({algorithm:'item_item',params:{neighbors:80},evaluation:{test:{evaluated_users:955}},resources:{query_compute_seconds:2,algorithm_array_bytes:1048576,shared_fit_and_evaluation_seconds:7}},'recommendation');
  assert.match(table,/电影近邻数<\/th><td>80/);assert.match(table,/算法数组 \/ MiB<\/th><td>1.000/);assert.match(table,/未测峰值内存/);assert.match(table,/不可按算法相加/);assert.match(table,/未按当前过滤条件重算/);
  assert.match(v.taskDetails({params:{},scope:{movie_ids:[]}},'community'),/完整电影投影/);
});

function element(){const classes=new Set();return {dataset:{},listeners:new Map(),isConnected:true,innerHTML:'',textContent:'',classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),toggle(c,force){const on=force??!classes.has(c);on?classes.add(c):classes.delete(c);return on;}},addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,[]);this.listeners.get(type).push(fn);},querySelectorAll:()=>[],replaceChildren(){this.innerHTML='';this.textContent='';},contains:()=>true};}
function exploration(){
  const context=vm.createContext({console,document:{getElementById:()=>null}});
  vm.runInContext(fs.readFileSync('graph-visuals.js','utf8')+'\n'+fs.readFileSync('graph-ui.js','utf8'),context);
  context.esc=vm.runInContext('GraphVisuals.h',context);
  const root=element(),panel=element();root.querySelector=()=>panel;
  const ui=vm.runInContext('GraphUI',context);ui.wireNodes(root,'task',{graph_version:'g',projection_version:'p'});
  const show=root.listeners.get('click').at(-1);
  return {context,root,panel,show};
}
function nodeEvent(id){const button={dataset:{entityId:id},classList:{contains:()=>false},closest:selector=>selector==='[data-entity-id],.gv-edge,[data-inspect-edge]'?button:null};return {type:'click',target:button,preventDefault(){}};}
function node(id){return {status:'completed',graph_version:'g',projection_version:'p',total_relations:0,node:{id,type:'movie',label:'Label '+id,training_cutoff:20,provenance:{kind:'observed_dataset_record'},attributes:{}},visualization:{nodes:[],edges:[]}};}
test('a slow node response cannot overwrite a later selected node or reopen a closed panel',async()=>{
  const a=exploration();let finish;
  a.context.getJson=url=>url.includes('movie%3A1')?new Promise(resolve=>{finish=resolve;}):Promise.resolve(node('movie:2'));
  const first=a.show(nodeEvent('movie:1'));await a.show(nodeEvent('movie:2'));finish(node('movie:1'));await first;
  assert.match(a.panel.innerHTML,/Label movie:2/);assert.doesNotMatch(a.panel.innerHTML,/Label movie:1/);
  const pending=a.show(nodeEvent('movie:1'));
  await a.show({type:'click',target:{closest:selector=>selector==='[data-close-node]'?{}:null}});
  finish(node('movie:1'));await pending;assert.equal(a.panel.innerHTML,'');
});
test('a detached conversation or mismatched graph version cannot show node facts',async()=>{
  const a=exploration();let finish;
  a.context.getJson=()=>new Promise(resolve=>{finish=resolve;});const pending=a.show(nodeEvent('movie:1'));a.root.isConnected=false;finish(node('movie:1'));await pending;
  assert.doesNotMatch(a.panel.innerHTML,/Label movie:1/);
  a.root.isConnected=true;a.context.getJson=async()=>({...node('movie:1'),graph_version:'stale'});await a.show(nodeEvent('movie:1'));
  assert.match(a.panel.innerHTML,/图谱版本与当前结果不一致/);assert.doesNotMatch(a.panel.innerHTML,/Label movie:1/);
});
