/* Actual graph publications and immutable per-message query results. */
const GraphUI = (() => {
  let selectedId=null,timer=null,verified=false,initialized=false;
  const overviewCache=new Map();
  const families=new Set(['knowledge_graph','recommendation','community','link_analysis']);
  const names={knowledge_graph:'知识图谱',recommendation:'电影推荐',community:'电影社区',link_analysis:'链接分析'};
  const algorithms={content:'内容推荐',item_item:'Item-Item 协同过滤',kmeans:'节点相似度 KMeans',agglomerative:'Ward 凝聚层次',pagerank:'PageRank',topic_pagerank:'主题 PageRank'};
  const color={user:'#89749d',movie:'#648f7c',genre:'#b79951',user_group:'#6f8ba3'};
  const byId=id=>document.getElementById(id);
  const fmt=value=>value===null||value===undefined?'未评价':typeof value==='boolean'?(value?'是':'否'):typeof value==='number'&&Number.isFinite(value)?(Number.isInteger(value)?value.toLocaleString('zh-CN'):value.toFixed(4)):String(value);
  function fail(result){return '<div class="graph-error"><strong>'+esc(({unknown_id:'目标不在可用数据中',insufficient_history:'训练期历史不足',empty_projection:'图投影不可用',no_valid_connections:'目标没有有效连接',invalid_request:'参数无效'})[result.status]||'结果暂不可用')+'</strong>'+esc(result.reason||result.error||'请先构建并校验知识图谱。')+'</div>';}
  function metrics(values){return '<table><tbody>'+Object.entries(values||{}).map(([key,value])=>'<tr><th>'+esc(key)+'</th><td>'+esc(fmt(value))+'</td></tr>').join('')+'</tbody></table>';}
  function nodeButton(id,label){return '<button type="button" class="graph-node-link" data-entity-id="'+esc(id)+'">'+esc(label||id)+'</button>';}
  function network(graph,kind='knowledge_graph'){
    if(!graph?.nodes?.length)return '<p class="graph-note">当前范围没有可展示的节点。</p>';
    const nodes=graph.nodes,positions=new Map(),width=900,height=Math.max(340,Math.min(600,nodes.length*15));
    if(kind==='knowledge_graph'){
      const types=['user','movie','genre','user_group'];
      types.forEach((type,col)=>{const list=nodes.filter(node=>node.type===type);list.forEach((node,i)=>positions.set(node.id,{x:70+col*255,y:35+(i+1)*(height-65)/(list.length+1)}));});
    }else nodes.forEach((node,i)=>{const a=2*Math.PI*i/nodes.length;positions.set(node.id,{x:450+Math.cos(a)*345,y:height/2+Math.sin(a)*(height/2-40)});});
    const edges=(graph.edges||[]).map(edge=>{const a=positions.get(edge.source),b=positions.get(edge.target);if(!a||!b)return '';return '<line x1="'+a.x+'" y1="'+a.y+'" x2="'+b.x+'" y2="'+b.y+'" stroke="#9caaa3" stroke-width="1" opacity=".35"><title>'+esc(edge.type||edge.kind||'关系')+(typeof edge.weight==='number'?' · '+edge.weight.toFixed(4):'')+'</title></line>';}).join('');
    const dots=nodes.map(node=>{const p=positions.get(node.id);if(!p)return '';const fill=kind==='knowledge_graph'?(color[node.type]||'#7c8d80'):groupColor(node.community_id||0);const label=String(node.label||node.id);return '<g data-entity-id="'+esc(node.id)+'" role="button" tabindex="0" aria-label="查看'+esc(label)+'"><title>'+esc(label)+' · '+esc(node.id)+'</title><circle cx="'+p.x+'" cy="'+p.y+'" r="5" fill="'+fill+'"/><text x="'+(p.x+9)+'" y="'+(p.y+4)+'" font-size="10" fill="#4b514b">'+esc(label.length>21?label.slice(0,20)+'…':label)+'</text></g>';}).join('');
    return '<div class="graph-figure"><svg xmlns="http://www.w3.org/2000/svg" class="graph-network" viewBox="0 0 '+width+' '+height+'" role="img" aria-label="真实图谱节点与关系">'+edges+dots+'</svg><p class="graph-note">显示 '+nodes.length+' 个实际节点、'+(graph.edges||[]).length+' 条实际关系；这是有界子图。点击节点查看来源。</p><button type="button" class="graph-action secondary" data-download-graph>下载此图 SVG</button></div>';
  }
  function provenance(result){
    return '<details><summary>版本、来源与实际参数</summary><div class="graph-version">图谱 '+esc(result.graph_version||'未登记')+'<br>投影 '+esc(result.projection_version||'未登记')+'<br>清洗 '+esc(result.source_task_id||'未登记')+' · 分析 '+esc(result.analysis_task_id||'未登记')+'</div><pre>'+esc(JSON.stringify(result.results?.map(item=>({algorithm:item.algorithm,model_version:item.model_version,params:item.params,scope:item.scope}))||result.node?.provenance||{},null,2))+'</pre></details>';
  }
  function coverage(report){
    const validation=report.validation||{},entities=validation.entity_counts||{},relations=validation.relation_counts||{};
    return '<p class="graph-note">训练截止 T1：'+esc(report.source?.T1_utc||report.T1)+'；验证截止 T2：'+esc(report.source?.T2_utc||report.T2)+'。测试评分不参与构图。</p><div class="graph-stats">'+[['用户',entities.user],['电影',entities.movie],['类型',entities.genre],['训练评分关系',relations.rated]].map(([label,value])=>'<div class="graph-stat"><strong>'+esc(fmt(value))+'</strong><span>'+label+'</span></div>').join('')+'</div><details><summary>覆盖、异常和时间边界</summary><pre>'+esc(JSON.stringify({T1:report.T1,T2:report.T2,validation},null,2))+'</pre></details><div class="graph-alert">图谱仅使用训练期关系。用户属性来自未核验快照；画像、群体和坐标属于算法派生结果。</div>';
  }
  function renderRecommendation(result){
    return '<p class="graph-note">用户 '+esc(result.user_id)+' · 已排除所有训练期已评分电影 · 排除类型：'+esc((result.exclusions?.genres||[]).join('、')||'无')+'。分数是相似度，不是评分概率。</p><div class="graph-algorithms">'+(result.results||[]).map(item=>'<section class="graph-algorithm"><h4>'+esc(algorithms[item.algorithm]||item.algorithm)+'</h4>'+(item.status==='candidate_shortage'?'<p class="graph-alert">候选不足：请求 '+esc(result.requested_count)+' 部，实际返回 '+esc(item.returned_count)+' 部。</p>':'')+'<table><thead><tr><th>排名 / 电影</th><th>分数</th></tr></thead><tbody>'+(item.ranked_movies||[]).map(movie=>'<tr><td><span>'+movie.rank+' · </span><span class="movie-title">'+esc(movie.title)+'</span><br><span class="graph-note">'+esc((movie.genres||[]).map(value=>genreNames[value]||value).join(' / '))+'</span><details><summary>推荐依据</summary>'+movie.evidence.map(proof=>'<p>'+proof.nodes.map(id=>nodeButton(id)).join(' → ')+'</p><pre>'+esc(JSON.stringify(proof,null,2))+'</pre>').join('')+'</details></td><td class="graph-score">'+esc(fmt(movie.score))+'</td></tr>').join('')+'</tbody></table><details><summary>离线评价、资源与适用范围</summary><p class="graph-note">测试用户数：'+esc(item.evaluation?.test?.evaluated_users)+'；完整候选集，未抽样负例。</p>'+metrics({NDCG_at_10:item.evaluation?.test?.ndcg_at_10,Recall_at_10:item.evaluation?.test?.recall_at_10,Precision_at_10:item.evaluation?.test?.precision_at_10})+'<pre>'+esc(JSON.stringify({evaluation:item.evaluation,resources:item.resources},null,2))+'</pre></details></section>').join('')+'</div>';
  }
  function renderCommunities(result){
    return '<p class="graph-note">'+esc(result.interpretation||'社区编号仅在各算法内部有效。')+'</p><div class="graph-algorithms">'+(result.results||[]).map(item=>'<section class="graph-algorithm"><h4>'+esc(algorithms[item.algorithm]||item.algorithm)+'</h4>'+metrics({加权模块度:item.metrics?.weighted_modularity,加权割边比例:item.metrics?.weighted_cut_ratio,嵌入空间轮廓:item.metrics?.silhouette_in_graph_embedding,社区数:item.metrics?.community_count,未分配孤立节点:item.metrics?.unassigned_nodes,拟合秒数:item.metrics?.fit_seconds})+(item.communities||[]).map(group=>'<details><summary>社区 '+group.community_id+' · '+group.size+' 部电影</summary><p>'+esc(group.top_genres.map(row=>(genreNames[row[0]]||row[0])+' '+row[1]).join('、'))+'</p><p class="graph-note">代表影片：'+esc(group.representative_movies.map(movie=>movie.title).join('；'))+'</p>'+network(group.subgraph,'community')+'</details>').join('')+(!item.communities?.length?fail({reason:'该算法内没有这个社区编号。'}):'')+'<details><summary>结构统计、范围与资源</summary><pre>'+esc(JSON.stringify({metrics:item.metrics,scope:item.scope},null,2))+'</pre></details></section>').join('')+'</div>';
  }
  function renderLinks(result){
    return '<div class="graph-alert">'+esc(result.interpretation||'节点重要性不是电影质量或用户喜好。')+'</div><div class="graph-algorithms">'+(result.results||[]).map(item=>'<section class="graph-algorithm"><h4>'+esc(algorithms[item.algorithm]||item.algorithm)+'</h4><p class="graph-note">'+esc(JSON.stringify(item.params?.seed))+'</p><table><thead><tr><th>排名</th><th>电影</th><th>分数</th></tr></thead><tbody>'+(item.ranking||[]).map(movie=>'<tr><td>'+movie.rank+'</td><td>'+nodeButton('movie:'+movie.movie_id,movie.title)+'</td><td class="graph-score">'+Number(movie.score).toFixed(6)+'</td></tr>').join('')+'</tbody></table><details><summary>指标、收敛与资源开销</summary>'+metrics(item.metrics)+'<pre>'+esc(JSON.stringify({params:item.params,target_movie:item.target_movie},null,2))+'</pre></details></section>').join('')+'</div>';
  }
  function renderKnowledge(result){
    if(result.node)return '<h4>'+esc(result.node.label)+'</h4>'+network(result.visualization)+'<pre>'+esc(JSON.stringify(result.node,null,2))+'</pre><details><summary>关联关系（'+result.total_relations+' 条，当前有界返回）</summary><pre>'+esc(JSON.stringify(result.relations,null,2))+'</pre></details>';
    return coverage(result.report||{})+network(result.visualization);
  }
  function resultHTML(result,id){
    const title=names[result.task]||'图任务结果';
    const body=result.status!=='completed'?fail(result):({recommendation:renderRecommendation,community:renderCommunities,link_analysis:renderLinks,knowledge_graph:renderKnowledge}[result.task]||renderKnowledge)(result);
    return '<article class="graph-result"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h3>'+title+'</h3><span>'+esc(result.status==='completed'?(result.partial?'部分完成':'已完成'):'不可用')+'</span></header><div class="graph-body">'+body+'<div class="graph-node-detail" aria-live="polite"></div>'+provenance(result)+'<div class="graph-downloads">'+(id?'<a href="/api/graph/tasks/'+encodeURIComponent(id)+'/report" target="_blank" rel="noopener">图谱与评价报告 ↗</a>':'')+(result.query_id?'<a href="/api/graph/tasks/'+encodeURIComponent(id)+'/queries/'+encodeURIComponent(result.query_id)+'" target="_blank" rel="noopener">下载本次完整结果 ↗</a>':'')+'</div></div></article>';
  }
  function wireNodes(root,id){
    root.dataset.graphTaskId=id||'';
    if(root.dataset.nodesWired)return;root.dataset.nodesWired='true';
    async function show(event){
      if(event.type==='keydown'&&!['Enter',' '].includes(event.key))return;
      const exportButton=event.target.closest('[data-download-graph]');
      if(exportButton&&event.type==='click'){
        const svg=exportButton.closest('.graph-figure').querySelector('svg');
        const blob=new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
        const url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download='MovieLens-'+root.dataset.graphTaskId+'.svg';link.click();URL.revokeObjectURL(url);return;
      }
      const button=event.target.closest('[data-entity-id]');if(!button||!root.contains(button))return;
      event.preventDefault();const panel=root.querySelector('.graph-node-detail');if(!panel)return;
      panel.textContent='正在核验节点来源…';
      try{const result=await getJson('/api/graph/tasks/'+encodeURIComponent(root.dataset.graphTaskId)+'/node?entity_id='+encodeURIComponent(button.dataset.entityId));
        panel.innerHTML=result.status==='completed'?'<strong>'+esc(result.node.label)+'</strong><p class="graph-note">来源 '+esc(result.node.provenance.source)+' · 截止 '+esc(result.node.training_cutoff)+'</p><pre>'+esc(JSON.stringify({attributes:result.node.attributes,provenance:result.node.provenance,derived_provenance:result.node.derived_provenance,relations:result.relations},null,2))+'</pre>':fail(result);
      }catch(error){panel.textContent='节点不可用：'+error.message;}
    }
    root.addEventListener('click',show);root.addEventListener('keydown',show);
  }
  async function attach(box,message){
    if(!message.graphResults?.length)return;
    for(const snapshot of message.graphResults){
      const root=document.createElement('div');root.className='message-graph-results';root.dataset.graphTaskId=snapshot.taskId||'';
      box.querySelector('.message-content').append(root);root.innerHTML='<p class="graph-note">正在核验图谱结果…</p>';
      try{
        const result=snapshot.result||await getJson('/api/graph/tasks/'+encodeURIComponent(snapshot.taskId)+'/queries/'+encodeURIComponent(snapshot.queryId));
        if(!root.isConnected)return;root.innerHTML=resultHTML(result,snapshot.taskId);wireNodes(root,snapshot.taskId);
      }catch(error){root.innerHTML=fail({reason:'已保存结果不可用：'+error.message});}
    }
  }
  function store(){const session=currentSession();if(session){session.graphTaskId=selectedId;saveSessions();}}
  function reset(){
    if(timer)clearInterval(timer);timer=null;selectedId=null;verified=false;
    const root=byId('graphOverview');if(root){root.hidden=true;root.replaceChildren();}
    if(byId('graphState'))byId('graphState').textContent='未构建';
    if(byId('graphTaskId'))byId('graphTaskId').textContent='—';
  }
  function bindSession(session){reset();selectedId=session.graphTaskId||null;if(selectedId)poll();}
  function progressHTML(state){
    return '<section class="graph-panel"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h2>知识图谱</h2><span>'+esc(state.status)+'</span></header><div class="graph-body">'+(state.status==='failed'||state.status==='unavailable'?fail({reason:state.error||state.progress}):'<p>'+esc(state.progress||'等待构建')+'</p><div class="graph-steps">'+(state.events||[]).map(event=>'<span>'+esc(event.message)+'</span>').join('')+'</div>')+'</div></section>';
  }
  function controls(report){
    return '<div class="graph-controls"><h4>从已验证图谱查询</h4><div class="graph-fields"><label>定位实体（如 movie:1 / user:635）<input data-field="entity" placeholder="movie:1"></label><button type="button" class="graph-action secondary" data-query="knowledge_graph">查看实体与邻接图</button></div><p class="graph-note">可以直接使用下方算法，也可在对话中指定目标、算法与条件。</p><div class="graph-fields"><label>推荐 UserID<input data-field="user" type="number" min="1" placeholder="635"></label><label>推荐数量<input data-field="limit" type="number" min="1" max="50" value="10"></label><label>排除类型（逗号分隔）<input data-field="exclude" placeholder="Horror / 恐怖"></label><label>算法<select data-field="recAlgorithm"><option value="">两种算法对照</option value="content">内容推荐</option><option value="item_item">Item-Item</option></select></label><button class="graph-action" data-query="recommendation">生成推荐</button></div><details><summary>社区范围与算法</summary><div class="graph-fields"><label>目标 MovieID（可空）<input data-field="movie" type="number" min="1"></label><label>社区编号（可空）<input data-field="community" type="number" min="0"></label><label>社区数<input data-field="communities" type="number" min="2" max="20" value="'+report.configuration.n_communities+'"></label><label>算法<select data-field="communityAlgorithm"><option value="">两种算法对照</option><option value="kmeans">KMeans</option><option value="agglomerative">Ward 凝聚层次</option></select></label><label>子图 MovieID 集合（可空）<input data-field="scope" placeholder="1, 2, 3, 4"></label><label>子图类型（可空）<input data-field="genre" placeholder="Drama"></label><button class="graph-action" data-query="community">发现电影社区</button></div></details><details><summary>链接分析与跳转种子</summary><div class="graph-fields"><label>种子类型<select data-field="seedType"><option value="topic">主题</option><option value="user_id">用户</option><option value="movie_id">电影</option></select></label><label>种子值<input data-field="seed" value="'+esc(report.configuration.default_topic)+'"></label><label>alpha<input data-field="alpha" type="number" min=".5" max=".95" step=".05" value=".85"></label><label>算法<select data-field="linkAlgorithm"><option value="">两种算法对照</option><option value="pagerank">PageRank</option><option value="topic_pagerank">主题 PageRank</option></select></label><button class="graph-action" data-query="link_analysis">分析节点重要性</button></div></details><p class="graph-query-note" role="status"></p></div>';
  }
  function wireControls(root){
    if(root.dataset.controlsWired)return;root.dataset.controlsWired='true';
    root.addEventListener('click',async event=>{
      const button=event.target.closest('[data-query]');if(!button||!root.contains(button))return;
      const value=name=>root.querySelector('[data-field="'+name+'"]').value.trim();
      const number=(name,optional=false)=>{const text=value(name);if(optional&&!text)return undefined;const n=Number(text);if(!text||!Number.isInteger(n))throw Error('请输入有效整数：'+name);return n;};
      const family=button.dataset.query,note=root.querySelector('.graph-query-note');
      let args={};
      try{
        if(family==='knowledge_graph'){if(value('entity'))args.entity_id=value('entity');}
        if(family==='recommendation'){args={user_id:number('user'),limit:number('limit'),exclude_genres:value('exclude')?value('exclude').split(/[,，、]+/).map(x=>x.trim()).filter(Boolean):[]};if(value('recAlgorithm'))args.algorithm=value('recAlgorithm');}
        if(family==='community'){args={n_communities:number('communities')};for(const [field,key] of [['movie','movie_id'],['community','community_id']]){const n=number(field,true);if(n!==undefined)args[key]=n;}if(value('scope'))args.movie_ids=value('scope').split(/[,，、\s]+/).map(Number);if(value('genre'))args.genre=value('genre');if(value('communityAlgorithm'))args.algorithm=value('communityAlgorithm');}
        if(family==='link_analysis'){const type=value('seedType'),seed=value('seed');args={alpha:Number(value('alpha')),limit:10};if(seed)args[type]=type==='topic'?seed:Number(seed);if(value('linkAlgorithm'))args.algorithm=value('linkAlgorithm');}
        note.textContent='正在核验图谱并运行算法…';button.disabled=true;
        const result=await query(family,args);
        note.textContent=result.status==='completed'?'结果已添加到当前会话。':(result.reason||'任务不可用。');
      }catch(error){note.textContent=error.message;}finally{button.disabled=false;}
    });
  }
  async function loadOverview(id){
    if(!overviewCache.has(id))overviewCache.set(id,getJson('/api/graph/tasks/'+encodeURIComponent(id)+'/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task:'knowledge_graph'})}));
    const result=await overviewCache.get(id);if(id!==selectedId)return;
    if(result.status!=='completed')throw Error(result.reason||'图谱不可用。');
    const root=byId('graphOverview');root.hidden=false;
    byId('analysisResults').hidden=true;
    root.innerHTML='<section class="graph-panel"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h2>电影知识图谱</h2><span>已校验</span></header><div class="graph-body">'+coverage(result.report)+'<div class="graph-version">图谱 '+esc(result.graph_version)+' · 投影 '+esc(result.projection_version)+'</div><details><summary>浏览图谱与节点来源</summary><div class="graph-legend">'+Object.entries({user:'用户',movie:'电影',genre:'类型'}).map(([kind,label])=>'<span><i style="background:'+color[kind]+'"></i>'+label+'</span>').join('')+'</div>'+network(result.visualization)+'<div class="graph-node-detail"></div></details>'+controls(result.report)+'<div class="graph-downloads"><a href="/api/graph/tasks/'+encodeURIComponent(id)+'/report" target="_blank" rel="noopener">完整图谱与评价报告 ↗</a><a href="/api/graph/tasks/'+encodeURIComponent(id)+'/artifacts/manifest.json" target="_blank" rel="noopener">版本清单 ↗</a></div></div></section>';
    wireNodes(root,id);wireControls(root);
  }
  async function poll(){
    if(!selectedId)return;const id=selectedId,sessionId=currentSession()?.id;
    try{const state=await getJson('/api/graph/tasks/'+encodeURIComponent(id));if(id!==selectedId||sessionId!==currentSession()?.id)return;
      byId('graphState').textContent=state.status==='complete'?'已校验':state.status==='failed'?'失败':state.status==='unavailable'?'不可用':'构建中';
      byId('graphTaskId').textContent=id;
      if(state.status==='complete'){verified=true;if(timer)clearInterval(timer);timer=null;if(!byId('graphOverview').querySelector('.graph-controls'))await loadOverview(id);}
      else {verified=false;byId('graphOverview').hidden=false;byId('graphOverview').innerHTML=progressHTML(state);if(['queued','running'].includes(state.status)&&!timer)timer=setInterval(poll,2500);if(!['queued','running'].includes(state.status)&&timer){clearInterval(timer);timer=null;}}
    }catch(error){verified=false;byId('graphState').textContent='不可用';byId('graphOverview').hidden=false;byId('graphOverview').innerHTML=fail({reason:error.message});if(timer)clearInterval(timer);timer=null;}
    store();
  }
  async function build(){
    const button=byId('buildGraph');button.disabled=true;
    try{const source=selectedSourceTaskId();if(!currentSession())createSession('构建电影知识图谱');const result=await getJson('/api/graph/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({source_task_id:source||null,analysis_task_id:analysisTaskId})});
      if(!result.graph_task_id)throw Error(result.reason||'图谱任务未启动。');reset();selectedId=result.graph_task_id;store();await poll();
    }catch(error){notice('图谱未启动：'+error.message,true);}finally{button.disabled=false;}
  }
  async function query(family,args){
    if(!verified||!selectedId)throw Error('请先完成当前来源的图谱构建和校验。');
    if(!currentSession())createSession(names[family]||'图谱查询');
    const result=await getJson('/api/graph/tasks/'+encodeURIComponent(selectedId)+'/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task:family,source_task_id:selectedSourceTaskId()||undefined,analysis_task_id:analysisTaskId||undefined,...args})});
    if(['graph_invalid','graph_source_mismatch'].includes(result.error)){verified=false;overviewCache.delete(selectedId);byId('graphState').textContent='不可用';byId('graphOverview').innerHTML=fail(result);}
    const box=addMessage('assistant',result.status==='completed'?'已读取同一图谱版本的实际'+(names[family]||'查询')+'结果。':(result.reason||'当前结果不可用。'));
    const record=box.messageRecord;record.graphResults=[{taskId:selectedId,queryId:result.query_id,...(!result.query_id?{result}:{})}];await attach(box,record);touchSession();store();box.scrollIntoView({block:'start',behavior:'smooth'});return result;
  }
  async function handleAnswer(data,box,record){
    if(data.reset_graph||data.reset_analysis)reset();
    if(data.graph_task_id&&data.graph_task_id!==selectedId){reset();selectedId=data.graph_task_id;store();await poll();}
    const rows=(data.results||[]).map(entry=>entry.result).filter(result=>families.has(result?.task));
    if(rows.length){record.graphResults=rows.map(result=>({taskId:result.graph_task_id||selectedId,queryId:result.query_id,...(!result.query_id?{result}:{})}));await attach(box,record);saveSessions();}
  }
  function init(config){
    if(!initialized){initialized=true;byId('buildGraph').addEventListener('click',build);}
    const session=currentSession();selectedId=session?.graphTaskId||(!session?.messages?.length?config.latest_graph_task_id:null)||selectedId;if(selectedId){store();poll();}
  }
  return {id:()=>selectedId,isReady:()=>verified,reset,bindSession,attach,handleAnswer,init,poll,build,query};
})();
