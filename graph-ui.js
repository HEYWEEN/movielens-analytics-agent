/* Actual graph publications and immutable per-message query results. */
const GraphUI = (() => {
  let selectedId=null,timer=null,verified=false,initialized=false;
  const overviewCache=new Map(),queryCache=new Map();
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
    return GraphVisuals.network(graph,kind);
  }
  function provenance(result){
    return '<details><summary>版本、来源与实际参数</summary><div class="graph-version">图谱 '+esc(result.graph_version||'未登记')+'<br>投影 '+esc(result.projection_version||'未登记')+'<br>清洗 '+esc(result.source_task_id||'未登记')+' · 分析 '+esc(result.analysis_task_id||'未登记')+(result.display_metadata?'<br>片名参考 '+esc(result.display_metadata.source)+' · '+esc(result.display_metadata.version):'')+'</div><pre>'+esc(JSON.stringify(result.results?.map(item=>({algorithm:item.algorithm,model_version:item.model_version,params:item.params,scope:item.scope}))||result.node?.provenance||{},null,2))+'</pre></details>';
  }
  function coverage(report){
    const validation=report.validation||{},entities=validation.entity_counts||{},relations=validation.relation_counts||{};
    return '<p class="graph-note">训练截止 T1：'+esc(report.source?.T1_utc||report.T1)+'；验证截止 T2：'+esc(report.source?.T2_utc||report.T2)+'。测试评分不参与构图。</p><div class="graph-stats">'+[['用户',entities.user],['电影',entities.movie],['类型',entities.genre],['训练评分关系',relations.rated]].map(([label,value])=>'<div class="graph-stat"><strong>'+esc(fmt(value))+'</strong><span>'+label+'</span></div>').join('')+'</div><details><summary>覆盖、异常和时间边界</summary><pre>'+esc(JSON.stringify({T1:report.T1,T2:report.T2,validation},null,2))+'</pre></details><div class="graph-alert">图谱仅使用训练期关系。用户属性来自未核验快照；画像、群体和坐标属于算法派生结果。</div>';
  }
  function renderRecommendation(result){
    return GraphVisuals.recommendation(result,{compact:true});
  }
  function renderCommunities(result){
    return GraphVisuals.communities(result);
  }
  function renderLinks(result){
    return GraphVisuals.links(result);
  }
  function renderKnowledge(result,preview){
    if(result.relation)return GraphVisuals.edgeDetail(result,result);
    if(result.node)return '<div class="pv-graph-entry"><h4>'+esc(GraphVisuals.title(preview?.visualization.nodes.find(n=>n.id===result.node.id)||result.node))+'</h4><a href="/graph?task='+encodeURIComponent(result.graph_task_id)+'&entity='+encodeURIComponent(result.node.id)+'">打开知识图谱浏览 ↗</a></div>'+GraphVisuals.network(preview?.visualization||result.visualization,preview?'explorer':'knowledge_graph',{center:result.node.id})+'<details><summary>节点属性与来源</summary><pre>'+esc(JSON.stringify(result.node,null,2))+'</pre></details><details><summary>关联关系（'+result.total_relations+' 条，当前有界返回）</summary><pre>'+esc(JSON.stringify(result.relations,null,2))+'</pre></details>';
    return coverage(result.report||{})+network(result.visualization);
  }
  function resultHTML(result,id,preview){
    const title=names[result.task]||'图任务结果';
    const body=result.status!=='completed'?fail(result):result.task==='knowledge_graph'?renderKnowledge(result,preview):({recommendation:renderRecommendation,community:renderCommunities,link_analysis:renderLinks}[result.task]||renderKnowledge)(result);
    return '<article class="graph-result"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h3>'+title+'</h3><span>'+esc(result.status==='completed'?(result.partial?'部分完成':'已完成'):'不可用')+'</span></header><div class="graph-body">'+body+'<div class="graph-node-detail" aria-live="polite"></div>'+provenance(result)+'<div class="graph-downloads">'+(id?'<a href="/api/graph/tasks/'+encodeURIComponent(id)+'/report" target="_blank" rel="noopener">图谱与评价报告 ↗</a>':'')+(result.query_id?'<a href="/api/graph/tasks/'+encodeURIComponent(id)+'/queries/'+encodeURIComponent(result.query_id)+'" target="_blank" rel="noopener">下载本次完整结果 ↗</a>':'')+'</div></div></article>';
  }
  function wireNodes(root,id,context={}){
    root.dataset.graphTaskId=id||'';
    root.dataset.graphVersion=context.graph_version||root.dataset.graphVersion||'';
    root.dataset.projectionVersion=context.projection_version||root.dataset.projectionVersion||'';
    root.dataset.metadataVersion=context.display_metadata?.version||root.dataset.metadataVersion||'';
    if(typeof GraphVisuals!=='undefined')GraphVisuals.bind(root);
    if(root.dataset.nodesWired)return;root.dataset.nodesWired='true';
    let request=0,selectedNode=null;
    const versionContext=()=>({graph_version:root.dataset.graphVersion,projection_version:root.dataset.projectionVersion});
    const matches=result=>(!root.dataset.graphVersion||result.graph_version===root.dataset.graphVersion)&&(!root.dataset.projectionVersion||result.projection_version===root.dataset.projectionVersion)&&(!root.dataset.metadataVersion||result.display_metadata?.version===root.dataset.metadataVersion);
    function clear(){request++;selectedNode=null;const panel=root.querySelector('.graph-node-detail');panel?.replaceChildren();panel?.classList.remove('has-neighborhood');}
    function renderNode(panel,result,expanded){
      panel.classList.toggle('has-neighborhood',expanded);panel.innerHTML=GraphVisuals.nodeDetail(result,{expanded});
      if(typeof UIMotion!=='undefined')UIMotion.reveal(panel,{duration:180,distance:8});
    }
    async function expandCommunity(button){
      const view=button.closest('[data-gv-record]'),state=GraphVisuals.registry.get(view?.dataset.gvRecord);if(!state)return;
      const [algorithm,communityId]=button.dataset.expandCommunity.split(':'),item=state.result.results.find(row=>row.algorithm===algorithm),group=item?.communities.find(row=>row.community_id===Number(communityId));if(!group)return;
      const panel=button.closest('[data-community-algorithm]'),detail=panel.querySelector('.gv-community-detail'),expanded=button.getAttribute('aria-expanded')!=='true';
      const stamp=Number(panel.dataset.expansionRequest||0)+1;panel.dataset.expansionRequest=String(stamp);
      const current=()=>root.isConnected&&panel.dataset.expansionRequest===String(stamp);
      try{
        let selected=group;
        if(expanded&&state.result.query_id){
          button.disabled=true;button.textContent='正在读取…';
          const url='/api/graph/tasks/'+encodeURIComponent(root.dataset.graphTaskId)+'/queries/'+encodeURIComponent(state.result.query_id);
          if(!queryCache.has(url))queryCache.set(url,getJson(url));
          let full;try{full=await queryCache.get(url);}catch(error){queryCache.delete(url);throw error;}
          if(!current())return;
          if(full.status!=='completed'||!matches(full))throw Error('原查询的图谱或投影版本不一致。');
          selected=full.results.find(row=>row.algorithm===algorithm)?.communities.find(row=>row.community_id===group.community_id);
          if(!selected)throw Error('原查询中没有这个社区。');
        }
        if(!current())return;
        detail.innerHTML=GraphVisuals.groupDetail(item,selected,{expanded});panel.classList.toggle('is-expanded',expanded);
        if(typeof UIMotion!=='undefined'){UIMotion.reveal(detail,{duration:230,distance:10});UIMotion.navigate(detail,{block:'nearest'});}
      }catch(error){if(current()){button.disabled=false;button.textContent='重新展开';let note=detail.querySelector('.gv-expand-error');if(!note){note=document.createElement('p');note.className='gv-expand-error graph-note';detail.append(note);}note.textContent=error.message;}}
    }
    async function show(event){
      const dismiss=event.target.closest('[data-close-node]');
      if(dismiss&&event.type==='click'){clear();return;}
      if(event.type==='keydown'&&event.key==='Escape'){clear();return;}
      if(event.type==='keydown'&&!['Enter',' '].includes(event.key))return;
      const communityButton=event.target.closest('[data-expand-community]');
      if(communityButton&&event.type==='click'){await expandCommunity(communityButton);return;}
      const expansion=event.target.closest('[data-expand-node]');
      if(expansion&&event.type==='click'&&selectedNode){
        const panel=root.querySelector('.graph-node-detail');renderNode(panel,selectedNode,expansion.getAttribute('aria-expanded')!=='true');panel.querySelector('[data-expand-node]')?.focus();return;
      }
      const exportButton=event.target.closest('[data-download-graph]');
      if(exportButton&&event.type==='click'){
        const svg=exportButton.closest('.graph-figure').querySelector('svg');
        const blob=new Blob([GraphVisuals.exportSVG(svg)],{type:'image/svg+xml'});
        const url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download='MovieLens-'+root.dataset.graphTaskId+'.svg';link.click();URL.revokeObjectURL(url);return;
      }
      const button=event.target.closest('[data-entity-id],.gv-edge,[data-inspect-edge]');if(!button||!root.contains(button))return;
      event.preventDefault();const panel=root.querySelector('.graph-node-detail');if(!panel)return;
      const stamp=++request,expanded=!!button.closest('.gv-neighborhood'),edge=button.dataset.edgeInfo!==undefined;
      const current=()=>stamp===request&&root.isConnected;
      selectedNode=null;panel.classList.remove('has-neighborhood');panel.textContent=edge?'正在核验关系来源…':'正在核验节点来源…';
      try{
        if(edge){
          const supplied=JSON.parse(button.dataset.edgeInfo),relationId=button.dataset.relationId;
          const result=relationId?await getJson('/api/graph/tasks/'+encodeURIComponent(root.dataset.graphTaskId)+'/relation?relation_id='+encodeURIComponent(relationId)):null;
          if(!current())return;
          if(result&&(result.status!=='completed'||!matches(result))){panel.innerHTML=fail(result.status==='completed'?{reason:'关系的图谱版本与当前结果不一致。'}:result);return;}
          panel.innerHTML=GraphVisuals.edgeDetail(result||supplied,versionContext());
        }else{
          const result=await getJson('/api/graph/tasks/'+encodeURIComponent(root.dataset.graphTaskId)+'/node?limit=40&entity_id='+encodeURIComponent(button.dataset.entityId));
          if(!current())return;
          if(result.status!=='completed'||!matches(result)){panel.innerHTML=fail(result.status==='completed'?{reason:'节点的图谱版本与当前结果不一致。'}:result);return;}
          selectedNode=result;renderNode(panel,result,expanded);
        }
        if(typeof UIMotion!=='undefined'){UIMotion.reveal(panel,{duration:180,distance:8});UIMotion.navigate(panel,{block:'nearest'});}
      }catch(error){if(current())panel.textContent='来源不可用：'+error.message;}
    }
    root.addEventListener('click',show);root.addEventListener('keydown',show);
  }
  async function attach(box,message){
    if(!message.graphResults?.length)return;
    for(const snapshot of message.graphResults){
      const root=document.createElement('div');root.className='message-graph-results';root.dataset.graphTaskId=snapshot.taskId||'';
      box.querySelector('.message-content').append(root);root.innerHTML='<p class="graph-note">正在核验图谱结果…</p>';
      try{
        let preview;
        let result=snapshot.result||await getJson('/api/graph/tasks/'+encodeURIComponent(snapshot.taskId)+'/queries/'+encodeURIComponent(snapshot.queryId));
        // Old chat snapshots are deliberately compact. Hydrate the same original
        // community record for the richer view without rewriting saved messages.
        if(['recommendation','community','link_analysis'].includes(result.task)&&(snapshot.queryId||result.query_id)){
          const url='/api/graph/tasks/'+encodeURIComponent(snapshot.taskId)+'/queries/'+encodeURIComponent(snapshot.queryId||result.query_id);
          if(!queryCache.has(url))queryCache.set(url,getJson(url));
          let full;try{full=await queryCache.get(url);}catch(error){queryCache.delete(url);throw error;}
          if(full.status!=='completed'||full.graph_version!==result.graph_version||full.projection_version!==result.projection_version)throw Error('原查询的版本与已保存结果不一致。');
          result=full;
        }
        if(result.status==='completed'&&result.task==='knowledge_graph'&&result.node){
          const url='/api/graph/tasks/'+encodeURIComponent(snapshot.taskId)+'/browse?'+new URLSearchParams({entity_id:result.node.id,node_limit:65,hops:2,relations:'rated,has_genre',include_unresolved:false,source_task_id:result.source_task_id,analysis_task_id:result.analysis_task_id});
          if(!queryCache.has(url))queryCache.set(url,getJson(url));
          try{preview=await queryCache.get(url);}catch(error){queryCache.delete(url);throw error;}
          if(preview.status!=='completed'||preview.graph_version!==result.graph_version||preview.projection_version!==result.projection_version)throw Error('图谱预览与已保存结果的版本不一致。');
        }
        if(!root.isConnected)return;root.innerHTML=resultHTML(result,snapshot.taskId,preview);wireNodes(root,snapshot.taskId,{...result,display_metadata:preview?.display_metadata||result.display_metadata});
      }catch(error){root.innerHTML=fail({reason:'已保存结果不可用：'+error.message});}
    }
  }
  function store(){const session=currentSession();if(session){session.graphTaskId=selectedId;saveSessions();}}
  function reset(){
    if(timer)clearInterval(timer);timer=null;selectedId=null;verified=false;
    const root=byId('graphOverview');if(root){root.hidden=true;root.replaceChildren();}
    if(byId('graphState'))byId('graphState').textContent='未构建';
    if(byId('graphTaskId'))byId('graphTaskId').textContent='—';
    byId('graphSummary')?.replaceChildren();
    if(byId('graphBrowserLink'))byId('graphBrowserLink').href='/graph?unavailable=1';
    if(typeof Presentation!=='undefined')Presentation.onGraph(null,false);
  }
  function bindSession(session){reset();selectedId=session.graphTaskId||null;if(selectedId)poll();}
  function progressHTML(state){
    return '<section class="graph-panel"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h2>知识图谱</h2><span>'+esc(state.status)+'</span></header><div class="graph-body">'+(state.status==='failed'||state.status==='unavailable'?fail({reason:state.error||state.progress}):'<p>'+esc(state.progress||'等待构建')+'</p><div class="graph-steps">'+(state.events||[]).map(event=>'<span>'+esc(event.message)+'</span>').join('')+'</div>')+'</div></section>';
  }
  function controls(report){
    return '<div class="graph-controls"><h4>从已验证图谱查询</h4><div class="graph-fields"><label>定位实体（如 movie:1 / user:635）<input data-field="entity" placeholder="movie:1"></label><button type="button" class="graph-action secondary" data-query="knowledge_graph">查看实体与邻接图</button></div><p class="graph-note">可以直接使用下方算法，也可在对话中指定目标、算法与条件。</p><div class="graph-fields"><label>推荐 UserID<input data-field="user" type="number" min="1" placeholder="635"></label><label>推荐数量<input data-field="limit" type="number" min="1" max="50" value="10"></label><label>排除类型（逗号分隔）<input data-field="exclude" placeholder="Horror / 恐怖"></label><label>算法<select data-field="recAlgorithm"><option value="">两种算法对照</option><option value="content">内容路线</option><option value="item_item">Item-Item</option></select></label><button class="graph-action" data-query="recommendation">生成推荐</button></div><details><summary>社区范围与算法</summary><div class="graph-fields"><label>目标 MovieID（可空）<input data-field="movie" type="number" min="1"></label><label>社区编号（可空）<input data-field="community" type="number" min="0"></label><label>社区数<input data-field="communities" type="number" min="2" max="20" value="'+report.configuration.n_communities+'"></label><label>算法<select data-field="communityAlgorithm"><option value="">两种算法对照</option><option value="kmeans">KMeans</option><option value="agglomerative">Ward 凝聚层次</option></select></label><label>子图 MovieID 集合（可空）<input data-field="scope" placeholder="1, 2, 3, 4"></label><label>子图类型（可空）<input data-field="genre" placeholder="Drama"></label><button class="graph-action" data-query="community">发现电影社区</button></div></details><details><summary>链接分析与跳转种子</summary><div class="graph-fields"><label>种子类型<select data-field="seedType"><option value="topic">主题</option><option value="user_id">用户</option><option value="movie_id">电影</option></select></label><label>种子值<input data-field="seed" value="'+esc(report.configuration.default_topic)+'"></label><label>alpha<input data-field="alpha" type="number" min=".5" max=".95" step=".05" placeholder="留空采用选定参数"></label><label>算法<select data-field="linkAlgorithm"><option value="">两种算法对照</option><option value="pagerank">PageRank</option><option value="topic_pagerank">主题 PageRank</option></select></label><button class="graph-action" data-query="link_analysis">分析节点重要性</button></div></details><p class="graph-query-note" role="status"></p></div>';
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
        if(family==='link_analysis'){const type=value('seedType'),seed=value('seed');args={limit:10};if(value('alpha'))args.alpha=Number(value('alpha'));if(seed)args[type]=type==='topic'?seed:Number(seed);if(value('linkAlgorithm'))args.algorithm=value('linkAlgorithm');}
        note.textContent='正在核验图谱并运行算法…';button.disabled=true;
        const result=await query(family,args);
        note.textContent=result.status==='completed'?'结果已添加到当前会话。':(result.reason||'任务不可用。');
      }catch(error){note.textContent=error.message;}finally{button.disabled=false;}
    });
  }
  function renderGraphSummary(report){
    const root=byId('graphSummary');if(!root)return;
    const v=report.validation||{},c=v.coverage||{},e=v.entity_counts||{},r=v.relation_counts||{};
    const proportion=(count,total)=>Number.isFinite(total)&&total>0?fmt(count)+' / '+fmt(total)+' · '+(count/total*100).toFixed(1)+'%':fmt(count);
    root.innerHTML='<div class="graph-record-summary"><dl><dt>用户覆盖</dt><dd>'+esc(proportion(c.training_users,c.known_users))+'</dd><dt>电影覆盖</dt><dd>'+esc(proportion(c.training_movies,c.known_movies))+'</dd><dt>训练评分</dt><dd>'+esc(fmt(r.rated))+'</dd><dt>类型 / 派生群体</dt><dd>'+esc(fmt(e.genre))+' / '+esc(fmt(e.user_group))+'</dd><dt>无效 / 悬空关系</dt><dd>'+esc(fmt(v.invalid_records))+' / '+esc(fmt(v.dangling_relations))+'</dd></dl><details><summary>时间边界与未纳入记录</summary><p>T1 '+esc(report.source?.T1_utc||report.T1)+'<br>T2 '+esc(report.source?.T2_utc||report.T2)+'</p><p>验证评分 '+esc(fmt(c.validation_ratings_excluded))+' 条，测试评分 '+esc(fmt(c.test_ratings_excluded))+' 条，均未用于构图。</p><p>无训练历史：用户 '+esc(fmt(c.users_excluded_no_training_history))+' 位、电影 '+esc(fmt(c.movies_excluded_no_training_history))+' 部。属性冲突待核验：用户 '+esc(fmt(c.unverified_user_conflicts_in_graph))+' 位、电影 '+esc(fmt(c.unverified_movie_conflicts_in_graph))+' 部。</p></details><a href="/api/graph/tasks/'+encodeURIComponent(selectedId)+'/report" target="_blank" rel="noopener">图谱与评价报告 ↗</a></div>';
  }
  async function loadOverview(id,{summaryOnly=false}={}){
    if(!overviewCache.has(id))overviewCache.set(id,getJson('/api/graph/tasks/'+encodeURIComponent(id)+'/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task:'knowledge_graph'})}));
    const result=await overviewCache.get(id);if(id!==selectedId)return;
    if(result.status!=='completed')throw Error(result.reason||'图谱不可用。');
    renderGraphSummary(result.report);if(summaryOnly)return;
    const root=byId('graphOverview');root.hidden=false;
    byId('analysisResults').hidden=true;
    root.innerHTML='<section class="graph-panel"><header class="graph-heading"><span class="graph-label">ITERATION 03</span><h2>电影知识图谱</h2><span>已校验</span></header><div class="graph-body">'+coverage(result.report)+'<div class="graph-version">图谱 '+esc(result.graph_version)+' · 投影 '+esc(result.projection_version)+'</div><details><summary>浏览图谱与节点来源</summary><div class="graph-legend">'+Object.entries({user:'用户',movie:'电影',genre:'类型'}).map(([kind,label])=>'<span><i style="background:'+color[kind]+'"></i>'+label+'</span>').join('')+'</div>'+network(result.visualization)+'<div class="graph-node-detail"></div></details>'+controls(result.report)+'<div class="graph-downloads"><a href="/api/graph/tasks/'+encodeURIComponent(id)+'/report" target="_blank" rel="noopener">完整图谱与评价报告 ↗</a><a href="/api/graph/tasks/'+encodeURIComponent(id)+'/artifacts/manifest.json" target="_blank" rel="noopener">版本清单 ↗</a></div></div></section>';
    wireNodes(root,id,result);wireControls(root);
  }
  async function poll(){
    if(!selectedId)return;const id=selectedId,sessionId=currentSession()?.id;
    try{const state=await getJson('/api/graph/tasks/'+encodeURIComponent(id));if(id!==selectedId||sessionId!==currentSession()?.id)return;
      byId('graphState').textContent=state.status==='complete'?'已校验':state.status==='failed'?'失败':state.status==='unavailable'?'不可用':'构建中';
      byId('graphTaskId').textContent=id;
      if(state.status==='complete'){verified=true;if(byId('graphBrowserLink'))byId('graphBrowserLink').href='/graph?task='+encodeURIComponent(id);if(timer)clearInterval(timer);timer=null;const prepared=!!currentSession()?.preparedVersion;if(prepared||!byId('graphOverview').querySelector('.graph-controls'))await loadOverview(id,{summaryOnly:prepared});}
      else {verified=false;byId('graphOverview').hidden=false;byId('graphOverview').innerHTML=progressHTML(state);if(['queued','running'].includes(state.status)&&!timer)timer=setInterval(poll,2500);if(!['queued','running'].includes(state.status)&&timer){clearInterval(timer);timer=null;}}
    }catch(error){verified=false;if(byId('graphBrowserLink'))byId('graphBrowserLink').href='/graph?unavailable=1';byId('graphState').textContent='不可用';byId('graphOverview').hidden=false;byId('graphOverview').innerHTML=fail({reason:error.message});if(timer)clearInterval(timer);timer=null;}
    store();
    if(typeof Presentation!=='undefined')Presentation.onGraph(selectedId,verified);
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
    const record=box.messageRecord;record.graphResults=[{taskId:selectedId,task:result.task,queryId:result.query_id,...(!result.query_id?{result}:{})}];await attach(box,record);touchSession();store();if(typeof UIMotion!=='undefined')UIMotion.navigate(box,{block:'start'});else box.scrollIntoView({block:'start',behavior:'smooth'});return result;
  }
  async function handleAnswer(data,box,record){
    if(data.reset_graph||data.reset_analysis)reset();
    if(data.graph_task_id&&data.graph_task_id!==selectedId){reset();selectedId=data.graph_task_id;store();await poll();}
    const rows=(data.results||[]).map(entry=>entry.result).filter(result=>families.has(result?.task));
    if(rows.length){record.graphResults=rows.map(result=>({taskId:result.graph_task_id||selectedId,task:result.task,queryId:result.query_id,...(!result.query_id?{result}:{})}));await attach(box,record);saveSessions();}
  }
  function queryRefs(){
    return (currentSession()?.messages||[]).flatMap(m=>m.graphResults||[]).filter(r=>r.taskId===selectedId&&r.queryId).slice(-8).map(r=>({graph_task_id:r.taskId,query_id:r.queryId,task:r.task||r.result?.task}));
  }
  function init(config){
    if(!initialized){initialized=true;byId('buildGraph').addEventListener('click',build);}
    if(typeof Presentation!=='undefined')Presentation.init(config);
    const session=currentSession();selectedId=session?.graphTaskId||(!session?.messages?.length?config.latest_graph_task_id:null)||selectedId;if(selectedId){store();poll();}
  }
  return {id:()=>selectedId,isReady:()=>verified,reset,bindSession,attach,handleAnswer,init,poll,build,query,queryRefs,wireNodes,renderGraphSummary};
})();
