/* A narrated route through the current graph's actual, registered results. */
const Presentation = (() => {
  let opened=false,initialized=false,stage=0,graphId=null,generation=0,busy=false,serverConfig={},focused=true;
  let viewChange=Promise.resolve();
  let settings={user:635,count:10,exclude:'Horror',communities:6,movie:260,topic:'Sci-Fi',alpha:null,shared_representation:false};
  let comparingCommunities=false;
  const bundles=new Map(),pending=new Map(),explanations=new Map(),communityExperiments=new Map();
  const steps=[
    ['用户与关系','从一位用户，读懂电影关系','每一条展示路径都来自训练期知识图谱。'],
    ['推荐与依据','同一个用户，两条推荐路线','点击任意推荐，查看它与用户历史之间的真实路径。'],
    ['电影社区','关系相近的电影，如何形成社区','在同一电影投影上比较两种划分与代表影片。'],
    ['主题影响','换一种跳转，重要性如何变化','比较全局关系结构与指定主题下的电影排名。']
  ];
  const root=()=>document.getElementById('presentationView');
  const h=value=>GraphVisuals.h(value);
  const activeKey=()=>JSON.stringify([graphId,settings]);
  const state=()=>bundles.get(activeKey())||{};
  const experimentKey=()=>JSON.stringify([graphId,settings.movie,settings.shared_representation]);
  function persist() {
    try{localStorage.setItem('movielensPresentationV2',JSON.stringify({settings,stage}));}catch(_){}
  }
  function shell() {
    root().dataset.stage=String(stage);
    const topicPicker='<div class="pv-field"><span class="field-label" id="presentationTopicLabel">主题</span><div class="picker" data-select="presentationTopic"><select id="presentationTopic" name="topic" class="sr-only" aria-hidden="true" tabindex="-1">'+['Sci-Fi','Drama','Animation','Comedy','Action','Romance','Horror'].map(g=>'<option value="'+g+'"'+(g===settings.topic?' selected':'')+'>'+h(GraphVisuals.genres[g])+'</option>').join('')+'</select><button type="button" class="picker-trigger" aria-label="选择主题" aria-haspopup="listbox" aria-expanded="false"><span class="picker-value"></span><span class="picker-chevron" aria-hidden="true"></span></button><div class="picker-menu" role="listbox" aria-labelledby="presentationTopicLabel" hidden></div></div></div>';
    root().innerHTML='<div class="pv-header"><div><span class="pv-brand">MOVIELENS · KNOWLEDGE IN ACTION</span><h1 class="pv-title">从一次观影，走向电影关系网络</h1></div><div class="pv-identity"><b>同源图谱</b><code data-pv-version>正在核验</code><button type="button" data-pv-focus>'+(focused?'显示导航':'专注展示')+'</button></div></div>'+
      '<nav class="pv-tabs" aria-label="演示步骤">'+steps.map((s,i)=>'<button type="button" data-pv-step="'+i+'" aria-selected="'+(i===stage)+'"><span>0'+(i+1)+'</span>'+s[0]+'</button>').join('')+'</nav>'+
      '<details class="pv-setup"><summary><strong>演示设置</strong><span>用户 '+settings.user+' · 各推荐 '+settings.count+' 部 · 排除 '+h(settings.exclude.split(/[,，、]+/).map(g=>GraphVisuals.genres[g.trim()]||g.trim()).join('、')||'无')+' · '+settings.communities+' 社区 · '+h(GraphVisuals.genres[settings.topic]||settings.topic)+' · alpha '+h(settings.alpha===null?'选定参数':GraphVisuals.fmt(settings.alpha,2))+'</span></summary><form class="pv-controls" id="presentationControls"><label>目标用户<input class="config-input" name="user" type="number" min="1" value="'+settings.user+'"></label><label>推荐数量<input class="config-input" name="count" type="number" min="1" max="50" value="'+settings.count+'"></label><label class="pv-grow">排除类型<input class="config-input" name="exclude" value="'+h(settings.exclude)+'"></label><label>社区数<input class="config-input" name="communities" type="number" min="2" max="20" value="'+settings.communities+'"></label><label>目标电影<input class="config-input" name="movie" type="number" min="1" value="'+settings.movie+'"></label>'+topicPicker+'<label>alpha<input class="config-input" name="alpha" type="number" min=".5" max=".95" step=".05" value="'+(settings.alpha??'')+'" placeholder="选定参数"></label><button type="submit">更新展示</button></form></details>'+
      '<div class="pv-stage-heading"><h2>'+h(steps[stage][1])+'</h2></div><section class="pv-stage-content" aria-live="polite"></section>'+
      '<section class="pv-explain"><div class="pv-explain-head"><strong>结果讲解</strong><button type="button" data-pv-explain>生成讲解 ↗</button></div><div class="pv-explain-text" aria-live="polite"></div></section>'+
      '<details class="pv-evidence"><summary>本次数据来源、版本与结果文件</summary><div></div></details>'+
      '<footer class="pv-footer"><button type="button" class="secondary" data-pv-prev>← 上一步</button><span class="pv-position">0'+(stage+1)+' / 04</span><button type="button" data-pv-next>'+(stage===3?'回到用户与关系':'下一步 →')+'</button></footer>';
    setupPicker('presentationTopic');
  }
  function loading(text) {
    root().querySelector('.pv-stage-content').innerHTML='<div class="pv-loading"><i></i><span>'+h(text)+'</span></div>';
  }
  function error(message) {
    root().querySelector('.pv-stage-content').innerHTML='<div class="graph-error"><strong>当前展示数据不可用</strong>'+h(message)+'<p>请调整上方目标与条件；图谱未完成时先构建并校验。</p>'+(!GraphUI.isReady()?'<button type="button" class="graph-action" data-pv-build>构建当前来源图谱</button>':'')+'</div>';
  }
  async function query(task,args={}) {
    const selected=graphId;
    if(!selected||selected!==GraphUI.id()||!GraphUI.isReady())throw Error('当前来源的图谱尚未校验完成。');
    const result=await getJson('/api/graph/tasks/'+encodeURIComponent(selected)+'/query',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({task,source_task_id:selectedSourceTaskId()||undefined,analysis_task_id:analysisTaskId||undefined,...args})
    });
    if(selected!==GraphUI.id())throw Error('数据来源已切换，请更新展示。');
    if(result.status!=='completed')throw Error(result.reason||'该目标暂时没有可展示的结果。');
    return result;
  }
  async function load(kind) {
    const key=activeKey();if(!bundles.has(key))bundles.set(key,{});
    const bundle=bundles.get(key);if(bundle[kind])return bundle[kind];
    const pendingKey=key+kind;if(pending.has(pendingKey))return pending.get(pendingKey);
    const request=(async()=>{
      let value;
      if(kind==='report')value=await getJson('/api/graph/tasks/'+encodeURIComponent(graphId)+'/report');
      if(kind==='node')value=await query('knowledge_graph',{entity_id:'user:'+settings.user,limit:16});
      if(kind==='graph')value=await query('knowledge_graph',{view:'browse',entity_id:'user:'+settings.user,node_limit:65,min_rating:1,hops:2,relation_types:['rated','has_genre'],include_unresolved:false});
      if(kind==='rec')value=await query('recommendation',{user_id:settings.user,limit:settings.count,exclude_genres:settings.exclude.split(/[,，、]+/).map(v=>v.trim()).filter(Boolean)});
      if(kind==='community')value=await query('community',{n_communities:settings.communities,movie_id:settings.movie,include_all_communities:true,shared_representation:settings.shared_representation});
      if(kind==='links')value=await query('link_analysis',{topic:settings.topic,limit:10,alpha:settings.alpha});
      bundle[kind]=value;return value;
    })().finally(()=>pending.delete(pendingKey));
    pending.set(pendingKey,request);return request;
  }
  function userControls() {
    return '<div class="pv-parameter-bar"><span>用户</span><div class="pv-choice-group">'+(state().report?.recommended_demo?.cases.map(c=>c.user_id)||[635,4000]).map(user=>'<button type="button" data-pv-user="'+user+'" aria-pressed="'+(settings.user===user)+'">用户 '+user+'</button>').join('')+'</div><small>验证期选定案例</small></div>';
  }
  function communityControls() {
    return '<div class="pv-parameter-bar"><span>社区数</span><div class="pv-choice-group">'+[4,6,8].map(k=>'<button type="button" data-pv-k="'+k+'" aria-pressed="'+(settings.communities===k)+'">'+k+' 个</button>').join('')+'</div><button type="button" class="pv-compare-button" data-pv-compare aria-expanded="'+comparingCommunities+'">'+(comparingCommunities?'收起参数对比':'对比 4 / 6 / 8 ↗')+'</button><div class="pv-choice-group"><button type="button" data-pv-representation="selected" aria-pressed="'+(!settings.shared_representation)+'">各自选定表示</button><button type="button" data-pv-representation="shared" aria-pressed="'+settings.shared_representation+'">同一SVD32对照</button></div><small>两种表示模式均使用同一投影；社区数实验固定当前表示模式</small></div>';
  }
  function linkControls() {
    return '<div class="pv-link-controls"><div class="pv-parameter-bar"><span>主题</span><div class="pv-choice-group">'+['Sci-Fi','Drama','Animation'].map(topic=>'<button type="button" data-pv-topic="'+topic+'" aria-pressed="'+(settings.topic===topic)+'">'+h(GraphVisuals.genres[topic])+'</button>').join('')+'</div><span class="pv-alpha-label">alpha</span><div class="pv-choice-group">'+[null,.65,.85,.95].map(alpha=>'<button type="button" data-pv-alpha="'+(alpha??'selected')+'" aria-pressed="'+(settings.alpha===alpha)+'">'+(alpha===null?'选定参数':GraphVisuals.fmt(alpha,2))+'</button>').join('')+'</div></div><p>'+(settings.alpha===null?'当前采用各算法验证期选定的alpha。':'共同alpha '+GraphVisuals.fmt(settings.alpha,2)+'，用于控制游走参数一致的算法对照。')+' 固定alpha时，全局榜不随主题改变。</p></div>';
  }
  async function loadCommunityExperiment() {
    const key=experimentKey(),selectedGraph=graphId,movie=settings.movie;
    if(communityExperiments.has(key))return communityExperiments.get(key);
    const pendingKey='community-experiment:'+key;if(pending.has(pendingKey))return pending.get(pendingKey);
    const request=(async()=>{
      const results=[];
      for(const k of [4,6,8]){
        if(selectedGraph!==graphId)throw Error('图谱已切换，请重新比较。');
        const result=await query('community',{movie_id:movie,n_communities:k,include_all_communities:true,shared_representation:settings.shared_representation});
        if(result.graph_task_id!==selectedGraph)throw Error('参数对比的图谱来源不一致。');
        results.push(result);
      }
      if(selectedGraph!==graphId)throw Error('图谱已切换，请重新比较。');
      communityExperiments.set(key,results);
      if(communityExperiments.size>12)communityExperiments.delete(communityExperiments.keys().next().value);
      return results;
    })().finally(()=>pending.delete(pendingKey));
    pending.set(pendingKey,request);return request;
  }
  function communityExperiment() {
    if(!comparingCommunities)return '';
    const results=communityExperiments.get(experimentKey());if(!results)return '';
    const group=(result,algorithm)=>result.results.find(row=>row.algorithm===algorithm).communities.find(g=>g.member_movie_ids.includes(settings.movie));
    const baseline=results.find(r=>r.comparison_metrics.n_communities===6);
    const target=baseline.results[0].target_assignment.movie_title;
    return '<section class="pv-community-experiment" aria-label="同一图谱的社区数实验"><div class="pv-experiment-heading"><div><span>同一目标 · 三组真实结果</span><h3>'+h(target)+'：社区数改变了什么？</h3></div><small>当前图谱 '+h(baseline.graph_version.slice(0,12))+'</small></div><div class="pv-experiment-grid">'+results.map(result=>{
      const k=result.comparison_metrics.n_communities;
      return '<article class="pv-experiment-card'+(k===settings.communities?' is-current':'')+'" data-pv-experiment-k="'+k+'" data-query-id="'+h(result.query_id)+'"><header><strong>'+k+' <span>个社区</span></strong><small>跨算法 ARI '+GraphVisuals.fmt(result.comparison_metrics.between_algorithm_ari)+'</small></header>'+result.results.map(item=>{
        const selected=group(result,item.algorithm),reference=new Set(group(baseline,item.algorithm).member_movie_ids),members=new Set(selected.member_movie_ids);
        const intersection=[...members].filter(mid=>reference.has(mid)).length,jaccard=intersection/new Set([...members,...reference]).size;
        return '<div class="pv-experiment-algorithm" data-experiment-algorithm="'+item.algorithm+'"><div><b>'+h(GraphVisuals.labels[item.algorithm])+'</b><strong data-target-size>'+selected.size+' 部</strong></div><p>目标电影的同社区规模</p><dl><div><dt>划分模块度</dt><dd data-modularity>'+GraphVisuals.fmt(item.metrics.weighted_modularity)+'</dd></div><div><dt>该社区密度</dt><dd>'+GraphVisuals.fmt(selected.structure.density)+'</dd></div><div><dt>与 6 社区成员重合度</dt><dd data-jaccard>'+GraphVisuals.fmt(jaccard,3)+'</dd></div></dl></div>';
      }).join('')+'<footer><button type="button" data-pv-use-k="'+k+'">'+(k===settings.communities?'查看当前划分':'查看这组划分')+' →</button><a href="/api/graph/tasks/'+encodeURIComponent(graphId)+'/queries/'+encodeURIComponent(result.query_id)+'" target="_blank" rel="noopener">原始结果 ↗</a></footer></article>';
    }).join('')+'</div><p class="pv-experiment-note">重合度是该电影同社区成员集合的交并比（Jaccard），以 6 社区为参照；社区编号仅在各自划分内有效。这是参数敏感性对比，单次指标不证明社区数最优或划分稳定。</p></section>';
  }
  function overview(bundle) {
    const {report,node,graph}=bundle,counts=report.validation.entity_counts;
    const profile=node.node.attributes.derived?.profile||{};
    const favorites=(profile.top_genres||[]).slice(0,3).map(g=>g.name||g.genre||g[0]);
    return '<div class="pv-overview-metrics">'+[['训练用户',counts.user],['训练电影',counts.movie],['电影类型',counts.genre],['训练评分关系',report.validation.relation_counts.rated]].map(([label,value])=>'<div><strong>'+Number(value).toLocaleString('zh-CN')+'</strong><span>'+label+'</span></div>').join('')+'</div>'+
      '<div class="pv-overview-intro"><div class="pv-avatar">'+settings.user+'</div><div><h3>从用户 '+settings.user+' 的历史出发</h3><p>'+h(profile.train_ratings??'—')+' 次训练期评分 · 高分比例 '+(Number.isFinite(profile.high_rate)?(profile.high_rate*100).toFixed(1)+'%':'—')+' · 训练历史与两跳关联</p>'+GraphVisuals.tags(favorites)+'</div></div>'+
      '<div class="pv-graph-entry"><span>用户、电影与类型</span><a href="/graph?task='+encodeURIComponent(graphId)+'&entity='+encodeURIComponent('user:'+settings.user)+'">打开知识图谱浏览 ↗</a></div>'+
      GraphVisuals.network(graph.visualization,'explorer',{center:'user:'+settings.user})+
      '<div class="pv-overview-caption"><div><h4>图谱中有哪些关系？</h4><p>用户评分电影，电影属于类型；共同高分用户把历史电影与候选电影连接起来。</p></div><div><h4>训练数据与算法结果分开记录</h4><p>图中评分截止于 '+h(report.source.T1_utc||report.T1)+'。用户属性为未核验快照；画像、用户群体和坐标属于算法派生结果。</p></div></div>';
  }
  function sourceFooter(bundle) {
    const report=bundle.report;if(!report)return;
    root().querySelector('[data-pv-version]').textContent=report.graph_version.slice(0,12);
    const result=stage===0?bundle.rec:stage===1?bundle.rec:stage===2?bundle.community:bundle.links;
    root().querySelector('.pv-evidence>div').innerHTML='<span>清洗 <code>'+h(report.source.task_id)+'</code></span><span>分析 <code>'+h(report.source.analysis_task_id)+'</code></span><span>图谱 <code>'+h(report.graph_version)+'</code></span><span>投影 <code>'+h(report.projection.version)+'</code></span><a href="/api/graph/tasks/'+graphId+'/report" target="_blank" rel="noopener">完整报告 ↗</a>'+(result?.query_id?'<a data-pv-result href="/api/graph/tasks/'+graphId+'/queries/'+result.query_id+'" target="_blank" rel="noopener">本次完整结果 JSON ↗</a>':'');
  }
  async function render() {
    if(!opened)return;const request=++generation;
    shell();persist();
    if(!GraphUI.id()||!GraphUI.isReady()){error('请先完成当前来源的知识图谱构建与校验。');return;}
    graphId=GraphUI.id();busy=true;root().querySelector('[data-pv-explain]').disabled=true;
    loading(['正在核验图谱，连接用户历史与推荐依据…','正在对照内容关系和共同高分行为…','正在读取同一电影投影的社区划分…','正在比较全局与主题跳转下的排名…'][stage]);
    try{
      await load('report');
      if(request!==generation||!opened)return;
      if(stage===0)await Promise.all([load('node'),load('graph'),load('rec')]);
      if(stage===1)await load('rec');
      if(stage===2){await load('community');if(comparingCommunities)await loadCommunityExperiment();}
      if(stage===2&&!state().community.results.some(row=>row.communities.some(group=>group.member_movie_ids.includes(settings.movie))))throw Error('目标电影未出现在本次已分配社区中；可能不存在于训练图谱或没有有效连接。');
      if(stage===3)await load('links');
      if(request!==generation||!opened)return;
      const bundle=state(),content=root().querySelector('.pv-stage-content');
      content.innerHTML=(stage===0?userControls()+overview(bundle):stage===1?userControls()+GraphVisuals.recommendation(bundle.rec):stage===2?communityControls()+communityExperiment()+GraphVisuals.communities(bundle.community,{movieId:settings.movie}):linkControls()+GraphVisuals.links(bundle.links))+GraphVisuals.qualityComparison(bundle.report)+'<div class="graph-node-detail" aria-live="polite"></div>';
      GraphUI.wireNodes(content,graphId,bundle.report);sourceFooter(bundle);
      if(typeof UIMotion!=='undefined')UIMotion.reveal(content,{duration:240});
      const saved=explanations.get(activeKey()+stage);if(saved)root().querySelector('.pv-explain-text').textContent=saved;
      root().querySelector('[data-pv-explain]').disabled=!serverConfig.agent?.configured;
      if(!serverConfig.agent?.configured)root().querySelector('.pv-explain-text').textContent='DeepSeek 未配置；图谱、算法结果与实际证据仍可直接查看。';
    }catch(e){if(request===generation)error(e.message);}
    finally{if(request===generation)busy=false;}
  }
  async function explain() {
    if(busy)return;const token=generation,key=activeKey()+stage,bundle=state();
    const result=stage<2?bundle.rec:stage===2?bundle.community:bundle.links;if(!result?.query_id)return;
    const button=root().querySelector('[data-pv-explain]'),panel=root().querySelector('.pv-explain-text');
    button.disabled=true;panel.textContent='DeepSeek 正在读取这次查询的实际结果…';
    const tasks=[
      '读取该推荐查询的第1名，分两三句话说明用户历史如何通过内容类型或共同高分用户连接到推荐电影。点名实际电影，不要重算。',
      '读取该推荐查询的第1名，简短解释两种算法推荐依据的差异。分数不是评分概率。不要重算。',
      '读取该社区查询，只解释目标电影 '+settings.movie+' 在两种算法中的归属，报告本次社区数及ARI含义。不要重算，不用默认配置替代本次参数。',
      '读取该链接分析查询，简短解释全局与指定主题的排名变化，点名榜首电影。节点重要性不代表电影质量。不要重算。'
    ];
    try{
      const data=await getJson('/api/agent/chat',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({message:tasks[stage]+' 查询ID：'+result.query_id+'。'+(stage<2?'调用read_graph_result时指定rank=1。':stage===2?'调用read_graph_result时指定movie_id='+settings.movie+'。':''),
          source_task_id:bundle.report.source.task_id,analysis_task_id:bundle.report.source.analysis_task_id,
          graph_task_id:graphId,query_context:queryRefs(),history:[]})});
      if(token!==generation||!opened)return;
      const used=(data.results||[]).some(row=>row.tool==='read_graph_result'&&row.result.status==='completed'&&row.result.query_id===result.query_id);
      if(data.error||!used)throw Error(data.reply||'没有读取到本次查询的实际证据。');
      panel.textContent=data.reply;explanations.set(key,data.reply);
      panel.dataset.queryId=result.query_id;panel.dataset.toolVerified='true';
    }catch(e){if(token===generation)panel.textContent='讲解暂不可用：'+e.message+' 图中的实际算法结果保持可查看。';}
    finally{if(token===generation)button.disabled=false;}
  }
  function queryRefs() {
    if(!graphId||graphId!==GraphUI.id())return [];
    const current=stage<2?'rec':stage===2?'community':'links';
    const results=[...(communityExperiments.get(experimentKey())||[]),...['rec','community','links'].filter(k=>k!==current).map(k=>state()[k]),state()[current]];
    const unique=new Map();
    for(const result of results)if(result?.query_id){unique.delete(result.query_id);unique.set(result.query_id,{graph_task_id:graphId,query_id:result.query_id,task:result.task});}
    return [...unique.values()];
  }
  function open(value=true,{onSwitch}={}) {
    if(opened===value)return onSwitch?viewChange.then(onSwitch):viewChange;
    opened=value;
    document.getElementById('presentationToggle').setAttribute('aria-pressed',String(value));
    document.getElementById('presentationToggle').textContent=value?'返回对话':'演示视图 ↗';
    if(!value)generation++;
    const update=()=>{
      document.body.classList.toggle('presentation-open',value);document.body.classList.toggle('presentation-focus',value&&focused);root().hidden=!value;
      if(value)render();
      onSwitch?.();
    };
    if(typeof UIMotion!=='undefined')return viewChange=UIMotion.swap(update,()=>value?root():document.getElementById('conversationBody'),{direction:value?1:-1});
    update();return viewChange=Promise.resolve();
  }
  function setFocused(value){
    focused=value;
    if(value&&typeof setInspectorOpen==='function')setInspectorOpen(false);
    document.body.classList.toggle('presentation-focus',opened&&focused);
    const button=root().querySelector('[data-pv-focus]');if(button)button.textContent=focused?'显示导航':'专注展示';
  }
  function onGraph(id,ready) {
    if(!opened)return;
    if(graphId!==id){graphId=id;generation++;if(!ready){shell();error('当前来源的图谱尚未校验。');}else render();}
    else if(ready&&!root().querySelector('[data-pv-result]'))render();
  }
  function init(config) {
    serverConfig=config;if(initialized)return;initialized=true;
    if(config.recommended_demo?.defaults)settings={...settings,...config.recommended_demo.defaults};
    if(new URLSearchParams(location.search).get('preset')!=='quality'){
      try{const saved=JSON.parse(localStorage.getItem('movielensPresentationV2'));if(saved?.settings)settings={...settings,...saved.settings};if(Number.isInteger(saved?.stage))stage=Math.max(0,Math.min(3,saved.stage));}catch(_){}
    }
    document.getElementById('presentationToggle').addEventListener('click',()=>open(!opened));
    root().addEventListener('click',event=>{
      const step=event.target.closest('[data-pv-step]');if(step){const next=Number(step.dataset.pvStep);if(next!==stage){stage=next;render();}return;}
      if(event.target.closest('[data-pv-prev]')){stage=(stage+3)%4;render();root().scrollTop=0;return;}
      if(event.target.closest('[data-pv-next]')){stage=(stage+1)%4;render();root().scrollTop=0;return;}
      if(event.target.closest('[data-pv-focus]')){setFocused(!focused);return;}
      if(event.target.closest('[data-pv-explain]')){explain();return;}
      if(event.target.closest('[data-pv-build]')){GraphUI.build();return;}
      const user=event.target.closest('[data-pv-user]');if(user){settings.user=Number(user.dataset.pvUser);render();return;}
      const community=event.target.closest('[data-pv-k],[data-pv-use-k]');if(community){settings.communities=Number(community.dataset.pvK||community.dataset.pvUseK);if(community.dataset.pvUseK)comparingCommunities=false;render();return;}
      if(event.target.closest('[data-pv-compare]')){comparingCommunities=!comparingCommunities;render();return;}
      const topic=event.target.closest('[data-pv-topic]');if(topic){settings.topic=topic.dataset.pvTopic;render();return;}
      const representation=event.target.closest('[data-pv-representation]');if(representation){settings.shared_representation=representation.dataset.pvRepresentation==='shared';render();return;}
      const alpha=event.target.closest('[data-pv-alpha]');if(alpha){settings.alpha=alpha.dataset.pvAlpha==='selected'?null:Number(alpha.dataset.pvAlpha);render();return;}
    });
    root().addEventListener('submit',event=>{
      if(event.target.id!=='presentationControls')return;event.preventDefault();const data=new FormData(event.target);
      settings={user:Number(data.get('user')),count:Number(data.get('count')),exclude:String(data.get('exclude')).trim(),communities:Number(data.get('communities')),movie:Number(data.get('movie')),topic:String(data.get('topic')),alpha:String(data.get('alpha')).trim()===''?null:Number(data.get('alpha')),shared_representation:settings.shared_representation};
      render();
    });
    if(new URLSearchParams(location.search).get('view')==='presentation')open(true);
  }
  return {init,open,onGraph,queryRefs,isOpen:()=>opened,render,setFocused};
})();
