/* Presentation of verified query results. No generated scores or placeholder nodes. */
const GraphVisuals = (() => {
  const h = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const genres = {Action:'动作',Adventure:'冒险',Animation:'动画',"Children's":'儿童',Comedy:'喜剧',Crime:'犯罪',Documentary:'纪录',Drama:'剧情',Fantasy:'奇幻','Film-Noir':'黑色电影',Horror:'恐怖',Musical:'歌舞',Mystery:'悬疑',Romance:'爱情','Sci-Fi':'科幻',Thriller:'惊悚',War:'战争',Western:'西部'};
  const labels = {content:'内容推荐',item_item:'Item-Item',kmeans:'KMeans',agglomerative:'Ward 层次',pagerank:'全局 PageRank',topic_pagerank:'主题 PageRank'};
  const ink = {user:'#8b739c',movie:'#658979',genre:'#b19350',user_group:'#6e89a1'};
  const tint = {user:'#f2edf5',movie:'#edf3ee',genre:'#f7f2e5',user_group:'#ecf0f5'};
  const registry = new Map(); let serial = 0;
  const fmt = (value, digits=4) => Number.isFinite(value) ? value.toFixed(digits) : '—';
  const movieTitle = movie => movie.display_title || movie.title;
  const needsVerification = movie => movie.metadata_unverified && !movie.metadata_resolution;
  const unverifiedEntities = proof => proof.display_metadata_unresolved_entities ?? proof.metadata_unverified_entities;
  const title = node => node.type === 'user' ? '用户 ' + node.id.split(':')[1] : node.type === 'genre' ? (genres[node.id.slice(6)] || node.label) : node.type === 'user_group' ? (({kmeans:'KMeans',agglomerative:'Ward'})[node.id.split(':')[1]]||node.id.split(':')[1])+'用户群 '+node.id.split(':')[2] : node.display_label || node.label || node.id;
  const short = (text, n=24) => String(text).length > n ? String(text).slice(0,n-1)+'…' : String(text);
  const tags = values => '<span class="gv-tags">'+(values||[]).map(v=>'<span>'+h(genres[v]||v)+'</span>').join('')+'</span>';
  function remember(result, extra={}) {
    const id='gv-'+(++serial); registry.set(id,{result,...extra});
    if(registry.size>160)registry.delete(registry.keys().next().value);
    return id;
  }
  function words(value, n=22) {
    const text=String(value); if(text.length<=n)return [text];
    let at=text.lastIndexOf(' ',n); if(at<n/2)at=n;
    return [text.slice(0,at),short(text.slice(at).trim(),n)];
  }
  function metric(label,value,note) {
    return '<div class="gv-metric"><span>'+h(label)+'</span><strong>'+h(value)+'</strong><small>'+h(note||'')+'</small></div>';
  }
  function method(input,calculation,output) {
    return '<div class="gv-method"><div><span>输入</span>'+h(input)+'</div><i>→</i><div><span>计算</span>'+h(calculation)+'</div><i>→</i><div><span>输出</span>'+h(output)+'</div></div>';
  }
  function denseNetwork(graph,kind,options={}) {
    const community=kind==='community',limit=community?(options.expanded?40:20):200;
    const nodes=graph.nodes.slice(0,limit),byId=new Map(nodes.map(n=>[n.id,n]));
    const edges=(graph.edges||[]).filter(e=>byId.has(e.source)&&byId.has(e.target));
    const degree=new Map(nodes.map(n=>[n.id,0]));edges.forEach(e=>{degree.set(e.source,degree.get(e.source)+1);degree.set(e.target,degree.get(e.target)+1);});
    const center=options.center||nodes[0].id,width=community?900:1200,height=community?650:Math.max(440,Math.ceil(nodes.filter(n=>n.type==='movie').length/3)*24+70);
    const positions=new Map(),types=['user','movie','genre','user_group'];
    if(community){
      positions.set(nodes[0].id,{x:width/2,y:height/2});
      const rest=nodes.slice(1),inner=rest.length>22?12:rest.length;
      rest.forEach((n,i)=>{const outer=i>=inner,count=outer?rest.length-inner:inner,index=outer?i-inner:i,angle=-Math.PI/2+2*Math.PI*index/count;
        positions.set(n.id,{x:width/2+Math.cos(angle)*(outer?330:rest.length>22?165:285),y:height/2+Math.sin(angle)*(outer?245:rest.length>22?132:220)});
      });
    }else{
      const users=nodes.filter(n=>n.type==='user'||n.type==='user_group'),movies=nodes.filter(n=>n.type==='movie'),genresList=nodes.filter(n=>n.type==='genre');
      const column=(list,x,columns=1)=>list.forEach((n,i)=>{const rows=Math.ceil(list.length/columns),row=Math.floor(i/columns),col=i%columns;
        positions.set(n.id,{x:x+col*255,y:45+(row+.5)*(height-70)/Math.max(1,rows)});
      });
      column(users,65);column(movies,300,3);column(genresList,1060);
      // Place the selected center near the middle without changing membership.
      for(const list of [users,movies,genresList]){const at=list.findIndex(n=>n.id===center);if(at<0)continue;
        const mid=list[Math.floor(list.length/2)],a=positions.get(center),b=positions.get(mid.id);positions.set(center,b);positions.set(mid.id,a);
      }
    }
    const prominent=new Set([...nodes].sort((a,b)=>degree.get(b.id)-degree.get(a.id)).slice(0,community?6:10).map(n=>n.id));prominent.add(center);
    const dataFor=e=>({id:e.id||e.relation_id||'',source:e.source,target:e.target,type:e.type,rating:e.rating,weight:e.weight,
      source_label:title(byId.get(e.source)),target_label:title(byId.get(e.target))});
    const targets=[];
    const lines=edges.map((e,i)=>{
      const a=positions.get(e.source),b=positions.get(e.target),info=dataFor(e),raw=h(JSON.stringify(info));
      const attrs=' data-from="'+h(e.source)+'" data-to="'+h(e.target)+'" data-relation-id="'+h(info.id)+'" data-edge-info="'+raw+'"';
      const bend=community?0:(a.x===b.x?40:0),cx=(a.x+b.x)/2+bend,cy=(a.y+b.y)/2;
      const path='M'+a.x+','+a.y+' Q'+cx+','+cy+' '+b.x+','+b.y;
      const desc=e.type==='rated'?'评分 '+e.rating+'/5':e.type==='has_genre'?'电影类型':e.type==='member_of_user_group'?'派生群体成员':'共喜好权重 '+fmt(e.weight,5);
      targets.push('<circle class="gv-edge-target" data-inspect-edge'+attrs+' cx="'+((a.x+2*cx+b.x)/4)+'" cy="'+((a.y+2*cy+b.y)/4)+'" r="4" fill="transparent" tabindex="-1" role="button" aria-label="'+h(info.source_label+' → '+info.target_label+'，'+desc)+'"><title>'+h(desc)+'</title></circle>');
      return '<g class="gv-edge"'+attrs+'><path class="gv-edge-hit" d="'+path+'" fill="none" stroke="transparent" stroke-width="7"/><path class="gv-edge-line" d="'+path+'" fill="none" stroke="'+(e.type==='has_genre'?'#b69e63':e.type==='member_of_user_group'?'#8c9eaf':'#8aa494')+'" stroke-width="'+(community?Math.min(2.4,.6+(e.weight||0)*3):.8)+'"/><title>'+h(desc)+'</title></g>';
    }).join('');
    const dots=nodes.map(n=>{
      const p=positions.get(n.id),radius=(n.id===center?9:4.5)+Math.min(3,Math.sqrt(degree.get(n.id))*.35),full=title(n);
      const label=n.type==='movie'&&(n.display_metadata_conflict??n.metadata_conflict)?'电影 '+n.id.split(':')[1]+' · 待核验':short(full,community?27:25);
      const show=!community||prominent.has(n.id),left=community&&p.x>width*.7;
      const font=community?12:n.id===center?16:14;
      const textWidth=show?Math.min(245,[...label].reduce((sum,c)=>sum+font*(c.charCodeAt(0)>255?1:.56),0)):0;
      const hit='<rect class="gv-node-hit" x="'+(left?-radius-10-textWidth:-radius-4)+'" y="-12" width="'+(2*radius+18+textWidth)+'" height="24" fill="transparent" stroke="none" style="stroke:none!important" pointer-events="all"/>';
      return '<g class="gv-node gv-dot-node'+(n.id===center?' is-center':'')+(show?'':' gv-quiet-label')+'" data-entity-id="'+h(n.id)+'" tabindex="0" role="button" aria-label="查看'+h(full)+'" transform="translate('+p.x.toFixed(2)+','+p.y.toFixed(2)+')">'+hit+'<title>'+h(full)+' · '+h(n.id)+'</title>'+(n.id===center?'<circle class="gv-center-halo" r="'+(radius+7)+'" fill="none" stroke="'+ink[n.type]+'" stroke-opacity=".25" stroke-width="6"/>':'')+'<circle class="gv-dot" r="'+radius.toFixed(2)+'" fill="'+(ink[n.type]||ink.movie)+'" stroke="#fffdf7" stroke-width="2"/><text x="'+(left?-radius-7:radius+7)+'" y="4" text-anchor="'+(left?'end':'start')+'" font-size="'+font+'" fill="#535c50" stroke="#fffdf8" stroke-width="3" paint-order="stroke">'+h(label)+'</text></g>';
    }).join('');
    const legend=types.filter(type=>nodes.some(n=>n.type===type)).map(type=>'<span><i style="background:'+ink[type]+'"></i>'+({user:'用户',movie:'电影',genre:'类型',user_group:'派生用户群'})[type]+'</span>').join('');
    return '<div class="graph-figure gv-figure gv-dense-figure'+(community?' gv-community-network':'')+'"><div class="gv-graph-tools"><span class="gv-legend">'+legend+'</span><span><button type="button" data-zoom="in" aria-label="放大图谱">＋</button><button type="button" data-zoom="out" aria-label="缩小图谱">−</button><button type="button" data-zoom="reset">复位</button></span></div><svg xmlns="http://www.w3.org/2000/svg" class="graph-network gv-network gv-dense-network" viewBox="0 0 '+width+' '+height+'" data-original-viewbox="0 0 '+width+' '+height+'" data-wheel-zoom="'+(!community)+'" data-proof-paths="[]" role="img" aria-label="'+(community?'电影社区的实际关系子图':'训练期知识图谱有界浏览')+'"><style>.gv-node,.gv-edge{cursor:pointer}.gv-dense-network .gv-edge-line{opacity:.26}.gv-dense-network.has-selection .gv-edge:not(.is-active){opacity:.09}.gv-dense-network .gv-edge.is-active .gv-edge-line{stroke:#b85f42;stroke-width:1.8;opacity:.85}.gv-dot-node.is-active .gv-dot,.gv-dot-node:focus .gv-dot{stroke:#b85f42;stroke-width:3}.gv-quiet-label text{opacity:0}.gv-quiet-label:hover text,.gv-quiet-label.is-active text,.gv-quiet-label:focus text{opacity:1}</style>'+lines+targets.join('')+dots+'</svg><div class="gv-graph-caption"><span>'+nodes.length+' 个实际节点 · '+edges.length+' 条实际关系</span><button type="button" data-download-graph>导出 SVG ↗</button></div></div>';
  }
  function network(graph, kind='knowledge_graph', options={}) {
    if(!graph?.nodes?.length)return '<p class="graph-note">当前范围没有可展示的节点。</p>';
    if(kind==='explorer'||kind==='community')return denseNetwork(graph,kind,options);
    const max=kind==='path'?4:kind==='neighborhood'?25:kind==='community'?(options.expanded?24:6):18;
    const grouped=kind==='knowledge_graph'&&!graph.nodes.some(n=>n.view_role);
    const types=['user','movie','genre','user_group'],limits={user:2,movie:6,genre:4,user_group:2};
    const ordered=options.center?[...graph.nodes.filter(n=>n.id===options.center),...graph.nodes.filter(n=>n.id!==options.center)]:graph.nodes;
    const nodes=grouped?types.flatMap(type=>ordered.filter(n=>n.type===type).slice(0,limits[type])):ordered.slice(0,max);
    const ids=new Set(nodes.map(n=>n.id));
    const edges=(graph.edges||[]).filter(e=>ids.has(e.source)&&ids.has(e.target));
    const expanded=kind==='community'&&options.expanded,neighborhood=kind==='neighborhood';
    const width=neighborhood||expanded?1200:kind==='community'?600:1000;
    const height=neighborhood?840:expanded?Math.max(300,Math.ceil(nodes.length/4)*112+40):kind==='path'?200:kind==='community'?300:nodes.some(n=>n.view_role)?300:grouped?Math.max(320,...types.map(type=>nodes.filter(n=>n.type===type).length*80+40)):460;
    let positions;
    if(kind==='path')positions=new Map(nodes.map((n,i)=>[n.id,{x:115+i*257,y:95}]));
    else if(kind==='community')positions=new Map(nodes.map((n,i)=>[n.id,{x:expanded?145+(i%4)*300:145+(i%2)*310,y:55+Math.floor(i/(expanded?4:2))*(expanded?112:95)}]));
    else if(neighborhood){
      positions=new Map([[nodes[0].id,{x:600,y:420}]]);
      const rest=nodes.slice(1),inner=rest.length>12?8:rest.length;
      rest.forEach((n,i)=>{const ring=i<inner?0:1,count=ring?rest.length-inner:inner,index=ring?i-inner:i,angle=-Math.PI/2+2*Math.PI*index/count;
        positions.set(n.id,{x:600+Math.cos(angle)*(ring||rest.length<=12?490:250),y:420+Math.sin(angle)*(ring||rest.length<=12?328:165)});
      });
    }
    else if(nodes.some(n=>n.view_role)){
      const columns=['anchor','history','bridge','candidate'];positions=new Map();
      columns.forEach((role,c)=>{const list=nodes.filter(n=>n.view_role===role);list.forEach((n,i)=>positions.set(n.id,{x:110+c*258,y:65+(i+1)*(height-110)/(list.length+1)}));});
    }else {
      const present=types.filter(type=>nodes.some(n=>n.type===type));positions=new Map();
      present.forEach((type,column)=>{const list=nodes.filter(n=>n.type===type);list.forEach((n,i)=>positions.set(n.id,{x:present.length===1?width/2:110+column*(width-220)/(present.length-1),y:(height-(list.length-1)*80)/2+i*80}));});
    }
    const edgeTargets=[],targetPositions=[];
    const lines=edges.map((e,i)=>{
      const a=positions.get(e.source),b=positions.get(e.target);if(!a||!b)return '';
      const mx=(a.x+b.x)/2,desc=e.type==='rated'?'训练评分 '+e.rating+' / 5':e.type==='has_genre'?'电影所属类型':e.type==='member_of_user_group'?'算法派生群体':'训练期共喜好 · '+fmt(e.weight);
      const weight=kind==='community'?Math.min(3,1+(e.weight||0)*3):1.6;
      const relationId=e.id||e.relation_id||'',edge={id:relationId,source:e.source,target:e.target,type:e.type,weight:e.weight,rating:e.rating,
        source_label:title(nodes.find(n=>n.id===e.source)),target_label:title(nodes.find(n=>n.id===e.target))};
      const my=(a.y+b.y)/2,clear=(x,y)=>x>8&&x<width-8&&y>8&&y<height-8&&!nodes.some(n=>{const p=positions.get(n.id);return Math.abs(p.x-x)<104&&Math.abs(p.y-y)<38;});
      let bendX=0,bendY=0;
      if(!clear(mx,my))for(const [x,y] of [[160,0],[-160,0],[0,65],[0,-65]])if(clear(mx+.75*x,my+.75*y)){bendX=x;bendY=y;break;}
      const path='M'+a.x+','+a.y+' C'+(mx+bendX)+','+(a.y+bendY)+' '+(mx+bendX)+','+(b.y+bendY)+' '+b.x+','+b.y;
      const point=t=>{const u=1-t;return {x:u*u*u*a.x+3*u*u*t*(mx+bendX)+3*u*t*t*(mx+bendX)+t*t*t*b.x,y:u*u*u*a.y+3*u*u*t*(a.y+bendY)+3*u*t*t*(b.y+bendY)+t*t*t*b.y};};
      const target=[.5,.4,.6,.3,.7,.2,.8].map(point).find(p=>clear(p.x,p.y)&&targetPositions.every(q=>Math.hypot(q.x-p.x,q.y-p.y)>18))||point(.5);targetPositions.push(target);
      const data=' data-from="'+h(e.source)+'" data-to="'+h(e.target)+'" data-relation-id="'+h(relationId)+'" data-edge-info="'+h(JSON.stringify(edge))+'"';
      edgeTargets.push('<circle class="gv-edge-target" cx="'+target.x+'" cy="'+target.y+'" r="8" fill="transparent" data-inspect-edge'+data+' tabindex="0" role="button" aria-label="查看关系：'+h(edge.source_label+' → '+edge.target_label+'，'+desc)+'"><title>'+h(desc)+'</title></circle>');
      return '<g class="gv-edge"'+data+'><path class="gv-edge-hit" d="'+path+'" fill="none" stroke="transparent" stroke-width="14"/><path class="gv-edge-line" d="'+path+'" fill="none" stroke="#bfc8bf" stroke-width="'+weight+'"/><title>'+h(desc)+(relationId?' · '+h(relationId):'')+'</title></g>';
    }).join('');
    const dots=nodes.map(n=>{
      const p=positions.get(n.id);if(!p)return '';const text=words(title(n),neighborhood?18:kind==='path'?24:kind==='community'?20:23),role=n.id===options.center?'当前中心':({anchor:'目标用户',history:'训练期历史',bridge:n.type==='genre'?'共享类型':'共同高分用户',candidate:'推荐候选'}[n.view_role]||{user:'用户',movie:'电影',genre:'类型',user_group:'派生用户群'}[n.type]||'实体');
      return '<g class="gv-node" data-entity-id="'+h(n.id)+'" tabindex="0" role="button" aria-label="查看'+h(title(n))+'" transform="translate('+p.x.toFixed(2)+','+p.y.toFixed(2)+')"><title>'+h(title(n))+' · '+h(n.id)+'</title><rect x="-96" y="-32" width="192" height="64" rx="13" fill="'+(tint[n.type]||'#f1f1eb')+'" stroke="'+(ink[n.type]||'#879389')+'" stroke-opacity=".45"/><circle cx="-79" cy="-17" r="3" fill="'+(ink[n.type]||'#879389')+'"/><text x="-68" y="-12" font-size="11" fill="#7a766d">'+h(role)+'</text>'+text.map((line,i)=>'<text x="0" y="'+(8+i*16)+'" text-anchor="middle" font-size="14" fill="#383c35">'+h(line)+'</text>').join('')+'</g>';
    }).join('');
    const legend=types.filter(type=>nodes.some(n=>n.type===type)).map(type=>'<span><i style="background:'+ink[type]+'"></i>'+({user:'用户',movie:'电影',genre:'类型',user_group:'派生用户群'})[type]+'</span>').join('');
    return '<div class="graph-figure gv-figure'+(neighborhood?' gv-neighborhood-figure':'')+'"><div class="gv-graph-tools"><span class="gv-legend">'+legend+'</span><span><button type="button" data-zoom="in" aria-label="放大图谱">＋</button><button type="button" data-zoom="out" aria-label="缩小图谱">−</button><button type="button" data-zoom="reset">复位</button></span></div><svg xmlns="http://www.w3.org/2000/svg" class="graph-network gv-network" viewBox="0 0 '+width+' '+height+'" data-original-viewbox="0 0 '+width+' '+height+'" data-proof-paths="'+h(JSON.stringify(graph.paths||[]))+'" role="img" aria-label="'+(neighborhood?'以'+h(title(nodes[0]))+'为中心的一跳关联':'真实图谱节点与关系')+'"><style>.gv-node,.gv-edge{cursor:pointer}.gv-node.is-active rect{stroke:#b85f42;stroke-width:2.5}.gv-edge.is-active .gv-edge-line,.gv-edge:focus .gv-edge-line{stroke:#b85f42;stroke-width:3}.gv-network.has-selection .gv-edge:not(.is-active){opacity:.16}.gv-node:focus rect{stroke:#b85f42;stroke-width:2.5}</style>'+lines+edgeTargets.join('')+dots+'</svg><div class="gv-graph-caption"><span>'+nodes.length+'个实际节点 · '+edges.length+'条实际关系 · '+(graph.paths?.length?'推荐路径':neighborhood?'一跳关联':'有界子图')+'</span><button type="button" data-download-graph>导出 SVG ↗</button></div></div>';
  }
  function proofGraph(proof,movie) {
    const details=new Map((proof.node_details||[]).map(n=>[n.id,n]));
    const nodes=proof.nodes.map((id,i)=>({...details.get(id),id,type:id.split(':')[0],
      label:details.get(id)?.label||(i===1?(proof.historical_movie_display_title||proof.historical_movie_title):i===3?movieTitle(movie):id),
      view_role:['anchor','history','bridge','candidate'][i]}));
    const edges=proof.relation_details||proof.nodes.slice(0,-1).map((id,i)=>({id:proof.relation_ids[i],source:id,target:proof.nodes[i+1],type:proof.kind==='training_history_shared_genre'&&i>0?'has_genre':'rated',rating:i===0?proof.historical_rating:undefined}));
    return {nodes,edges,paths:[{nodes:proof.nodes,relations:proof.relation_ids}],scope:'actual registered recommendation path'};
  }
  function reason(proof,movie) {
    const history=proof.historical_movie_display_title||proof.historical_movie_title;
    if(proof.genre)return '训练期喜欢过 '+history+'，它与 '+movieTitle(movie)+' 共享“'+(genres[proof.genre]||proof.genre)+'”类型。';
    return history+' 与 '+movieTitle(movie)+' 有 '+proof.common_training_users+' 位共同高分用户；用户 '+proof.witness_user_id+' 是图谱中可核验的一位。';
  }
  function preferredEvidence(proofs=[]) {
    return proofs.find(proof=>Array.isArray(unverifiedEntities(proof))&&unverifiedEntities(proof).length===0)||proofs[0];
  }
  function factsTable(caption,rows) {
    const available=rows.filter(row=>row[1]!==undefined&&row[1]!==null);
    if(!available.length)return '';
    return '<div class="gv-table-scroll"><table class="gv-facts-table"><caption>'+h(caption)+'</caption><thead><tr><th>项目</th><th>实际值</th><th>含义与范围</th></tr></thead><tbody>'+available.map(([key,value,note])=>'<tr><th scope="row">'+h(key)+'</th><td>'+h(typeof value==='boolean'?(value?'是':'否'):value)+'</td><td>'+h(note)+'</td></tr>').join('')+'</tbody></table></div>';
  }
  function evaluationContext(item) {
    if(item.evaluation_context)return item.evaluation_context;
    const topic=item.algorithm==='topic_pagerank',seed=item.params?.seed||{},kind=topic?(seed.user_id?'user':seed.movie_id?'movie':'topic'):'uniform';
    let note=topic?({user:'当前用户种子未单独评测。',movie:'当前电影种子未单独评测。',topic:'六主题平均，不是本次榜单的单独成绩。'})[kind]:'未来高分用户数代理，不代表电影质量。';
    if(item.evaluation_matches_current_alpha===false)note+='当前alpha与发布方案不同。';
    return {query_seed_type:kind,benchmark_seed_type:topic?'topic':'uniform',parameters_match:item.evaluation_matches_current_alpha,
      benchmark_alpha:item.evaluation_matches_current_alpha===true?item.params?.alpha:undefined,
      current_query_evaluated:!topic&&item.evaluation_matches_current_alpha===true&&!!item.published_default_evaluation?.test,note};
  }
  function taskDetails(item,family) {
    const p=item.params||{},m=item.metrics||{},r=item.resources||{},e=item.evaluation?.test||{},context=family==='link_analysis'?evaluationContext(item):null;
    const definitions={genre_idf:['类型IDF','减轻常见类型的权重'],support_prior:['支持校准权重','训练期电影支持度对基础分的补充'],diversity_strength:['MMR相关权重','越大越偏向相关性；其余权重用于多样性'],diversity_pool:['MMR候选池','执行多样性重排的候选数量'],min_positive_history:['最少高分历史','推荐所需的训练期高分电影数'],activity_power:['活跃度校正','减轻高活跃用户对共同高分的影响'],shrinkage:['共同支持收缩','减轻少量共同用户造成的高相似度'],minimum_common:['最少共同用户','不足此支持数的关联不进入相似度'],neighbors:['电影近邻数','每部电影保留的关联候选数'],normalization_power:['支持归一化','降低热门候选累积分数优势'],half_life_days:['时间半衰期 / 天','仅作用于训练历史；0表示不衰减'],n_clusters:['社区数','本次划分请求的社区数量'],embedding_dimensions:['最终表示维数','图表示与类型特征拼接后的维数'],random_state:['随机种子','控制KMeans初始化'],n_init:['初始化次数','KMeans选择其中惯性最小的解'],linkage:['合并准则','Ward最小化合并后的类内平方和增量'],alpha:['alpha','沿图边转移概率；其余概率按种子跳转'],seed_power:['种子支持权重','对主题种子按训练支持度加权，0表示不加权']};
    const params=Object.entries(definitions).filter(([key])=>p[key]!==undefined).map(([key,[label,note]])=>[label,p[key],note]);
    if(p.view)params.push(['图SVD维数',p.view.dimensions,'当前算法选定的投影表示'],['类型混合权重',p.view.genre_weight,'与图表示共同用于划分']);
    if(family==='link_analysis')params.push(['本次跳转种子',seedLabel(item),'只改变主题方法；全局方法始终均匀跳转']);
    const measurements=family==='community'?[
      ['加权模块度',fmt(m.weighted_modularity),'相对加权随机网络的社区内部连接集中程度'],['加权割边比例',fmt(m.weighted_cut_ratio),'跨社区的边权 / 全部边权'],['轮廓系数',fmt(m.silhouette_in_graph_embedding),'当前表示中的抽样几何分离度；不能跨表示直接判优'],['轮廓抽样数',m.silhouette_sample_nodes,'实际参与轮廓计算的电影数'],['已分配 / 投影电影',m.assigned_nodes!==undefined?m.assigned_nodes+' / '+m.nodes:undefined,'孤立节点单独记为未分配'],['未分配节点',m.unassigned_nodes,'没有有效投影连接'],['测试行为 log-lift',m.test_community_log_lift==null?undefined:fmt(m.test_community_log_lift),'0为训练热门社区先验；负值表示未超过该基线'],['验证行为 log-lift',m.validation_community_log_lift==null?undefined:fmt(m.validation_community_log_lift),'只在已有发布评价的配置下显示']
    ]:family==='link_analysis'?[
      ['评价对象',context.benchmark_seed_type==='topic'?'发布方案的六主题平均':'发布方案的均匀跳转','与当前种子、alpha分别核对'],['本次alpha与基准一致',context.parameters_match,'参数一致不代表用户或电影种子已评测'],['基准alpha',context.benchmark_alpha,'登记评价所用的发布参数'],['本次结果已单独评测',context.current_query_evaluated,context.note],['迭代次数',m.iterations,'达到残差阈值前的实际迭代数'],['L1残差',m.l1_residual?.toExponential(3),'最后两次稳态分数之差'],['收敛阈值',m.tolerance?.toExponential(3),'与L1残差使用同一口径'],['已收敛',m.converged,'残差达到阈值'],['分数和',fmt(m.score_sum,10),'稳态概率归一化检查']
    ]:[['测试用户数',e.evaluated_users,'完整训练电影候选集；未按当前过滤条件重算'],['Precision@10',fmt(e.precision_at_10),'全体可评价测试用户的前10命中比例'],['Recall@10',fmt(e.recall_at_10),'前10覆盖该用户测试期相关电影的比例'],['NDCG@10',fmt(e.ndcg_at_10),'考虑命中位置的排序质量']];
    const resources=family==='recommendation'?[
      ['查询计算 / 秒',r.query_compute_seconds==null?undefined:fmt(r.query_compute_seconds,3),'原查询的打分、过滤与路径核验；不含模型加载和清单校验'],['算法数组 / MiB',r.algorithm_array_bytes==null?undefined:fmt(r.algorithm_array_bytes/1048576,3),'内容向量或稀疏相似度矩阵；未测峰值内存'],['共享拟合与评价 / 秒',r.shared_fit_and_evaluation_seconds==null?undefined:fmt(r.shared_fit_and_evaluation_seconds,3),'两种推荐、热门基线和选参的合计；不可按算法相加']
    ]:[['记录计算 / 秒',m.fit_seconds==null?undefined:fmt(m.fit_seconds,4),family==='community'?'当次划分路径的处理及指标计算；不是当前接口响应时间':'当前PageRank计算；不含模型加载和接口开销'],['投影矩阵 / MiB',m.projection_matrix_bytes==null?undefined:fmt(m.projection_matrix_bytes/1048576,3),'稀疏矩阵存储量；未测峰值内存']];
    const scope=family==='community'?(item.scope?.genre?'类型 '+(genres[item.scope.genre]||item.scope.genre):item.scope?.movie_ids?.length?'指定 '+item.scope.movie_ids.length+' 部电影':'完整电影投影')+'；结构指标属于当前请求。'+(m.evaluation_note?'此配置未登记留出期行为评价。':''):family==='recommendation'?'同一离线测试口径；当前列表的个体命中见验证期反馈。':context.note;
    return '<details class="gv-task-details"><summary>参数、指标与资源</summary><p class="graph-note">'+h(scope)+'</p>'+factsTable('实际参数',params)+factsTable('指标与评价范围',measurements)+factsTable('计算记录',resources)+'<details><summary>原始记录</summary><pre>'+h(JSON.stringify({params:p,metrics:family==='recommendation'?item.evaluation:m,resources:r,evaluation_context:context,scope:item.scope,target_movie:item.target_movie},null,2))+'</pre></details></details>';
  }
  const algorithmLabel = item => item.display_name || labels[item.algorithm];
  function validationCase(item,total) {
    const c=item.validation_case;
    if(!c)return '';
    if(c.status!=='available')return '<p class="gv-case-note">'+h(c.reason)+'</p>';
    return '<div class="gv-case-feedback"><b>该用户验证期命中 '+c.hit_count+' / '+total+'</b><span>当前过滤条件 · P@'+total+' '+fmt(c.precision_at_requested,3)+' · 可评价高分新电影 '+c.known_relevant_movies+' 部</span><small>个体案例不能替代全体测试，未评分不等于不喜欢。</small></div>';
  }
  function evidence(result,algorithm,movieId,proofIndex) {
    const item=result.results.find(r=>r.algorithm===algorithm)||result.results[0];
    const movie=item.ranked_movies.find(m=>m.movie_id===Number(movieId))||item.ranked_movies[0];
    if(!movie)return '<p class="graph-note">没有符合条件的候选电影。</p>';
    const first=movie.evidence[proofIndex]||preferredEvidence(movie.evidence),c=movie.score_components;
    const pathTabs='<div class="gv-proof-tabs" aria-label="选择实际推荐路径">'+movie.evidence.map((proof,i)=>'<button type="button" data-pick-proof="'+h(item.algorithm)+':'+movie.movie_id+':'+i+'" aria-pressed="'+(proof===first)+'">路径 '+(i+1)+(unverifiedEntities(proof)?.length?' · 待核验':'')+'</button>').join('')+'</div>';
    const provenanceNote=unverifiedEntities(first)?.length?'<p class="gv-unverified">路径中的电影元数据含未核验冲突，片名按来源原样显示。</p>':'';
    const components=c?'<div class="gv-score-components">'+metric('内容余弦',fmt(c.content_cosine),'IDF类型与用户画像')+metric('训练支持校准','+ '+fmt(c.training_support_adjustment),'权重 '+item.params.support_prior)+metric('MMR相关项',fmt(c.relevance_term),'候选内归一化 × '+item.params.diversity_strength)+metric('多样性项','+ '+fmt(c.diversity_bonus),'减轻同类型重复')+'</div><p class="graph-note">基础分 = 内容余弦 + 训练支持校准；最终排序分 = MMR相关项 + 多样性项。首位1.0000来自归一化，不表示百分百喜欢；分数不是评分概率。</p>':'';
    return '<div class="gv-proof-head"><div><span class="gv-eyebrow">推荐依据 / '+h(algorithmLabel(item))+'</span><h4>为什么是 '+h(movieTitle(movie))+'？</h4></div><span class="gv-score">#'+movie.rank+' · '+fmt(movie.score)+'</span></div><p class="gv-reason">'+h(reason(first,movie))+'</p>'+provenanceNote+components+pathTabs+network(proofGraph(first,movie),'path')+'<details class="gv-evidence-record"><summary>'+movie.evidence.length+'条实际路径 · 关系ID与训练截止</summary>'+movie.evidence.map((p,i)=>'<p><b>路径 '+(i+1)+'</b> '+h(reason(p,movie))+(unverifiedEntities(p)?.length?'<span class="gv-unverified">元数据待核验</span>':'')+'</p><code>'+h(p.relation_ids.join(' → '))+'</code>').join('')+'<p>图谱 '+h(result.graph_version)+'</p></details>';
  }
  function recommendation(result,options={}) {
    const id=remember(result),items=result.results||[],left=new Set(items[0]?.ranked_movies.map(m=>m.movie_id)||[]);
    const common=items.length>1?items[1].ranked_movies.filter(m=>left.has(m.movie_id)):[];
    const initial=items.find(i=>i.algorithm==='item_item'&&i.ranked_movies.length)||items[0];
    const total=result.requested_count;
    const detail='<section class="gv-rec-detail" aria-live="polite">'+evidence(result,initial.algorithm,initial.ranked_movies[0]?.movie_id)+'</section>';
    const workbench=options.compact?'<details class="gv-evidence-panel"><summary>推荐路径与分数组成</summary>'+detail+'</details>':detail;
    const html='<div class="gv-recommendation" data-gv-record="'+id+'">'+method('用户 '+result.user_id+' 的训练期高分历史','内容关系 / 共同高分用户','各请求 '+total+' 部，排除已评分与指定类型')+
      '<div class="gv-comparison-line"><span>'+tags(result.exclusions?.genres)+'<b>已排除训练期已评分电影</b></span>'+(items.length>1?'<span>两榜共有 <strong>'+common.length+'</strong> 部 · 各自独有 '+(items[0].ranked_movies.length-common.length)+' / '+(items[1].ranked_movies.length-common.length)+' 部</span>':'')+'</div><div class="graph-algorithms gv-rec-columns">'+items.map(item=>{
        const m=item.evaluation?.test||{};
        return '<section class="graph-algorithm gv-algorithm"><div class="gv-algorithm-head"><span class="gv-algorithm-mark '+h(item.algorithm)+'">'+(item.algorithm==='content'?'A':'B')+'</span><div><h4>'+h(algorithmLabel(item))+'</h4><p>'+h(item.algorithm==='content'?(item.params.support_prior?'IDF类型内容 + 训练支持校准 + MMR多样性':'从电影类型寻找内容相近的候选'):(item.params.activity_power?'活跃度校正共同高分 + 时间衰减 + 支持归一化':'从共同高分行为寻找关联候选'))+'</p></div></div><div class="gv-small-metrics">'+metric('NDCG@10',fmt(m.ndcg_at_10),'测试排序质量')+metric('Precision@10',fmt(m.precision_at_10),'测试前10命中比例')+metric('Recall@10',fmt(m.recall_at_10),'测试相关电影召回')+metric('目录覆盖率',fmt(m.catalog_coverage_at_10),'全体测试用户的推荐并集')+metric('类型多样性',fmt(m.genre_intra_list_diversity),'列表内类型余弦距离均值')+metric('跨用户重合度',fmt(m.mean_cross_user_jaccard_at_10),'固定随机种子抽样的Jaccard')+'</div>'+validationCase(item,total)+'<div class="gv-movie-list">'+item.ranked_movies.map(movie=>'<button type="button" class="gv-movie-row'+(item===initial&&movie.rank===1?' is-selected':'')+'" data-pick-recommendation="'+h(item.algorithm)+':'+movie.movie_id+'"><span class="gv-rank">'+movie.rank+'</span><span class="gv-movie-name"><strong>'+h(movieTitle(movie))+'</strong>'+(movie.validation_feedback?'<span class="gv-hit">验证期实际评分 '+movie.validation_feedback.rating+'/5</span>':'')+(needsVerification(movie)?'<span class="gv-unverified">元数据冲突待核验</span>':'')+tags(movie.genres)+'</span><span class="gv-row-score">'+fmt(movie.score)+'<small>'+((common.some(m=>m.movie_id===movie.movie_id))?'两榜共有':'依据 ↗')+'</small></span></button>').join('')+'</div>'+(item.status==='candidate_shortage'?'<p class="graph-alert">候选不足，实际返回 '+item.returned_count+' 部。</p>':'')+taskDetails(item,'recommendation')+'</section>';
      }).join('')+'</div>'+workbench+'</div>';
    const choices='<div class="gv-eval-summary"><span>离线排序质量 NDCG@10</span>'+items.map(item=>'<b>'+h(algorithmLabel(item))+' <strong>'+fmt(item.evaluation?.test?.ndcg_at_10)+'</strong></b>').join('')+'<small>统一测试口径，未按本次过滤条件重算</small></div><div class="gv-proof-choices">'+items.filter(item=>item.ranked_movies.length).map(item=>'<button type="button" data-pick-recommendation="'+item.algorithm+':'+item.ranked_movies[0].movie_id+'" class="'+(item===initial?'is-selected':'')+'">'+h(algorithmLabel(item))+'的首位依据</button>').join('')+'</div>';
    return html.replace(workbench,'').replace('<div class="graph-algorithms gv-rec-columns">',choices+workbench+'<div class="graph-algorithms gv-rec-columns">');
  }
  function groupDetail(item,group,options={}) {
    if(!group)return '<p class="graph-note">该范围内没有这个社区。</p>';
    const structure=group.structure;
    const stats=structure?'<div class="gv-group-stats" aria-label="整个社区的结构统计">'+metric('内部边',structure.internal_edges,'社区全部成员之间')+metric('密度',fmt(structure.density),'实际边 / 可能边')+metric('边界边',structure.boundary_edges,'连接该社区与其余电影')+'</div>':'';
    const control=group.size>20?'<button type="button" class="gv-expand-control" data-expand-community="'+h(item.algorithm)+':'+group.community_id+'" aria-expanded="'+!!options.expanded+'">'+(options.expanded?'收起子图':'展开至 40 个成员')+'</button>':'';
    return '<div class="gv-group-heading"><div><span class="gv-eyebrow">'+h(algorithmLabel(item))+' / 算法内社区编号</span><h4>社区 '+group.community_id+' <small>· '+group.size+' 部电影</small></h4></div>'+tags(group.top_genres.slice(0,3).map(row=>row[0]))+'</div>'+stats+'<p class="gv-representatives"><span>代表影片</span>'+group.representative_movies.slice(0,3).map(m=>h(movieTitle(m))).join(' · ')+'</p><div class="gv-subgraph-heading"><span>社区关系子图</span>'+control+'</div>'+network(group.subgraph,'community',options)+'<p class="graph-note">当前展示'+Math.min(group.subgraph.nodes.length,options.expanded?40:20)+'个真实成员，连线来自训练期投影；位置不表示嵌入距离。</p><details><summary>社区成员、类型分布与原始记录</summary><pre>'+h(JSON.stringify({community_id:group.community_id,size:group.size,structure,top_genres:group.top_genres,representative_movies:group.representative_movies,member_movie_ids:group.member_movie_ids},null,2))+'</pre></details>';
  }
  function communities(result,options={}) {
    const id=remember(result),comparison=result.comparison_metrics,items=result.results||[];
    const targetTitle=items[0]?.target_assignment?.display_movie_title||items[0]?.target_assignment?.movie_title;
    const intro=options.movieId?'查看 '+(targetTitle||'MovieID '+options.movieId)+' 的社区归属':'在同一训练电影投影发现社区';
    return '<div class="gv-communities" data-gv-record="'+id+'">'+method(intro,items[0]?.params?.representation_mode==='validation_selected'?'同一投影，各自选定表示：KMeans / Ward':'同一图表示：KMeans / Ward','社区规模、代表影片和实际关系子图')+
      (comparison?'<div class="gv-ari"><span>同一批 '+comparison.compared_movies+' 部有连接电影</span><strong>跨算法 ARI '+fmt(comparison.between_algorithm_ari)+'</strong><span>比较当前 '+comparison.n_communities+' 社区配置 · 编号在各算法内部有效</span></div>':'')+
      '<div class="graph-algorithms gv-community-columns">'+items.map(item=>{
        const groups=item.communities||[],metrics=item.metrics||{};
        const group=groups.find(g=>g.community_id===item.target_assignment?.community_id)||
          groups.find(g=>g.community_id===item.target_community_id)||
          groups.find(g=>options.movieId&&g.member_movie_ids.includes(Number(options.movieId)))||groups[0];
        const max=Math.max(1,...groups.map(g=>g.size));
        return '<section class="graph-algorithm gv-algorithm" data-community-algorithm="'+h(item.algorithm)+'"><div class="gv-algorithm-head"><span class="gv-algorithm-mark '+h(item.algorithm)+'">'+(item.algorithm==='kmeans'?'A':'B')+'</span><div><h4>'+h(algorithmLabel(item))+'</h4><p>'+h(item.algorithm==='kmeans'?'按节点相似度划分电影':'按 Ward 准则逐步合并电影')+'</p></div></div><div class="gv-small-metrics">'+metric('加权模块度',fmt(metrics.weighted_modularity),'整张请求投影的结构指标')+metric('加权割边比例',fmt(metrics.weighted_cut_ratio),'跨社区边权占比')+(metrics.community_genre_js_distance_mean!=null?metric('类型 JS 距离',fmt(metrics.community_genre_js_distance_mean),'社区间语义差异，辅助指标'):'')+'</div><p class="gv-view-label">'+h(item.params.view?'图SVD '+item.params.view.dimensions+'维 · 类型混合 '+item.params.view.genre_weight:'图SVD表示')+'</p><details class="gv-community-overview"><summary>查看 '+groups.length+' 个社区的规模分布</summary><div class="gv-community-bars" aria-label="'+h(algorithmLabel(item))+'社区规模">'+groups.map(g=>'<button type="button" data-pick-community="'+h(item.algorithm)+':'+g.community_id+'" class="'+(group===g?'is-selected':'')+'"><span>'+g.community_id+'</span><i style="width:'+Math.max(2,g.size/max*100)+'%"></i><b>'+g.size+'</b></button>').join('')+'</div></details>'+(options.movieId&&group?.member_movie_ids.includes(Number(options.movieId))?'<p class="gv-target-assignment">电影 '+options.movieId+' → <strong>社区 '+group.community_id+'</strong></p>':'')+'<div class="gv-community-detail">'+groupDetail(item,group)+'</div>'+taskDetails(item,'community')+'</section>';
      }).join('')+'</div><p class="graph-note">子图可展开查看至多40个实际成员；'+(items[0]?.metrics?.unassigned_nodes??0)+'个孤立节点未分配社区。位置不代表嵌入距离。</p></div>';
  }
  function seedLabel(item) {
    const seed=item.params?.seed;
    if(!seed||typeof seed==='string')return '均匀跳转 · 全局结构';
    if(seed.topic)return (genres[seed.topic]||seed.topic)+'主题';
    if(seed.user_id)return '用户 '+seed.user_id+' 的训练历史';
    if(seed.movie_id)return '电影 '+seed.movie_id+' 的邻接关系';
    return '指定跳转分布';
  }
  function rankChange(left,right) {
    const rows=5,l=left.ranking.slice(0,rows),r=right.ranking.slice(0,rows),height=370;
    const match=new Map(r.map((m,i)=>[m.movie_id,i]));
    let lines='';
    for(let i=0;i<l.length;i++){
      const j=match.get(l[i].movie_id);if(j===undefined)continue;
      const color=j<i?'#698879':j>i?'#af8d68':'#b7b5aa';
      lines+='<path d="M390,'+(95+i*54)+' C465,'+(95+i*54)+' 535,'+(95+j*54)+' 610,'+(95+j*54)+'" fill="none" stroke="'+color+'" stroke-width="2.5"/>';
    }
    function column(movies,x,side) {
      return movies.map((m,i)=>{
        const y=95+i*54,opposite=(side==='left'?right:left).ranking.find(v=>v.movie_id===m.movie_id);
        const delta=opposite?(side==='right'?opposite.rank-m.rank:m.rank-opposite.rank):null;
        return '<g><title>'+h(movieTitle(m))+' · '+fmt(m.score,6)+'</title><circle cx="'+x+'" cy="'+y+'" r="16" fill="'+(side==='left'?'#f0ece2':'#edf2ed')+'" stroke="#ddd6c8"/><text x="'+x+'" y="'+(y+5)+'" text-anchor="middle" font-size="14" fill="#514d43">'+m.rank+'</text><text x="'+(side==='left'?x-29:x+29)+'" y="'+(y-3)+'" text-anchor="'+(side==='left'?'end':'start')+'" font-size="15" fill="#353a33">'+h(short(movieTitle(m),36))+'</text><text x="'+(side==='left'?x-29:x+29)+'" y="'+(y+17)+'" text-anchor="'+(side==='left'?'end':'start')+'" font-size="11" fill="#858073">'+fmt(m.score,6)+(side==='right'&&delta!==null?' · '+(delta>0?'↑'+delta:delta<0?'↓'+(-delta):'排名相同'):'')+(side==='right'&&!opposite?' · 进入当前榜单':'')+(needsVerification(m)?' · 元数据待核验':'')+'</text></g>';
      }).join('');
    }
    return '<div class="gv-rank-figure"><svg viewBox="0 0 1000 '+height+'" role="img" aria-label="两种PageRank的真实排名变化"><text x="65" y="35" font-size="19" fill="#5c584e">全局 PageRank</text><text x="640" y="35" font-size="19" fill="#658371">'+h(seedLabel(right))+'</text>'+lines+column(l,390,'left')+column(r,610,'right')+'</svg><p>图中展示各榜前'+Math.min(rows,l.length,r.length)+'名；连线连接两图共有的电影，名次变化按本次完整榜单计算。</p></div>';
  }
  function linkEvaluation(item) {
    const e=item.published_default_evaluation?.test;if(!e)return '';
    const topic=item.algorithm==='topic_pagerank';
    const context=evaluationContext(item);
    return '<div class="gv-link-quality">'+metric(topic?'隐藏主题检索 NDCG@20':'未来关注度 NDCG@20',fmt(topic?e.macro_ndcg_at_20:e.future_positive_exposure_ndcg_at_20),topic?'发布方案 · 六主题基准':'发布方案 · 均匀跳转基准')+'<p>'+h(context.note)+(topic?' 探针电影的类型未进入跳转种子。':'')+'</p></div>';
  }
  function qualityComparison(report) {
    const old=report.quality_comparison;if(!old)return '';
    const rows=[];
    for(const a of ['content','item_item'])rows.push([report.recommendation.algorithms[a].display_name,'推荐 NDCG@10',old.recommendation[a].validation.ndcg_at_10,report.recommendation.algorithms[a].validation.ndcg_at_10,old.recommendation[a].test.ndcg_at_10,report.recommendation.algorithms[a].test.ndcg_at_10]);
    for(const a of ['kmeans','agglomerative'])rows.push([labels[a],'社区行为 log-lift',old.community[a].metrics.validation_community_log_lift,report.community.algorithms[a].metrics.validation_community_log_lift,old.community[a].metrics.test_community_log_lift,report.community.algorithms[a].metrics.test_community_log_lift]);
    for(const a of ['pagerank','topic_pagerank']){
      const key=a==='pagerank'?'future_positive_exposure_ndcg_at_20':'macro_ndcg_at_20';
      rows.push([labels[a],a==='pagerank'?'未来关注度 NDCG@20':'隐藏主题检索 NDCG@20',old.link[a].validation[key],report.link_analysis[a].evaluation.validation[key],old.link[a].test[key],report.link_analysis[a].evaluation.test[key]]);
    }
    return '<details class="gv-quality-comparison"><summary>六算法优化前后 · 同口径验证与测试</summary><div class="gv-table-scroll"><table><thead><tr><th>算法 / 指标</th><th>验证前 → 后</th><th>测试前 → 后</th></tr></thead><tbody>'+rows.map(r=>'<tr><th>'+h(r[0])+'<small>'+h(r[1])+'</small></th><td>'+fmt(r[2])+' → <b>'+fmt(r[3])+'</b></td><td>'+fmt(r[4])+' → <b>'+fmt(r[5])+'</b></td></tr>').join('')+'</tbody></table></div><p>参数只由验证期选择，冻结后才评价测试期。推荐使用'+report.recommendation.algorithms.content.validation.evaluated_users+'位验证用户、'+report.recommendation.algorithms.content.test.evaluated_users+'位测试用户与完整训练电影候选集；主题测试是互斥电影哈希探针，不是时间划分。社区没有真实标签，行为log-lift衡量后续喜好与训练社区偏好的关系，0为训练热门先验水平。</p><p>取舍：内容方法加入训练支持校准后新颖性下降；社区类型差异略增，但固定参照轮廓系数下降，Ward测试行为指标仍为负。各行指标任务不同，不能横向比较数值大小。</p></details>';
  }
  function links(result) {
    const items=result.results||[],left=items.find(i=>i.algorithm==='pagerank'),right=items.find(i=>i.algorithm==='topic_pagerank');
    const common=left&&right?left.ranking.filter(m=>right.ranking.some(v=>v.movie_id===m.movie_id)):[];
    return '<div class="gv-links">'+method('同一电影关系投影','全局跳转 / '+seedLabel(right||items[0]),'稳态重要性及主题影响')+
      '<div class="gv-link-summary">'+(left&&right?metric('两榜共有电影',common.length+' / '+left.ranking.length,'按当前返回数量计算'):'')+items.map(item=>metric((item.algorithm==='pagerank'?'全局':'主题')+' alpha',fmt(item.params.alpha,2),item.params.alpha_source==='published selected default'?'验证期选定参数':'共同参数对照')).join('')+metric('收敛状态',items.every(i=>i.metrics.converged)?'全部收敛':'查看残差','分数总和均在结果中核对')+'</div>'+
      (left&&right?rankChange(left,right):'')+'<div class="graph-algorithms gv-link-columns">'+items.map(item=>{
        const max=Math.max(...item.ranking.map(m=>m.score),1e-12);
        return '<section class="graph-algorithm gv-algorithm"><h4>'+h(algorithmLabel(item))+'</h4><p class="graph-note">'+h(seedLabel(item))+'</p>'+linkEvaluation(item)+'<div class="gv-score-bars">'+item.ranking.map(m=>'<div><span class="gv-rank">'+m.rank+'</span><button type="button" class="graph-node-link" data-entity-id="movie:'+m.movie_id+'">'+h(movieTitle(m))+(needsVerification(m)?'<span class="gv-unverified">元数据待核验</span>':'')+'</button><strong>'+fmt(m.score,6)+'</strong><i style="width:'+m.score/max*100+'%"></i></div>').join('')+'</div>'+taskDetails(item,'link_analysis')+'</section>';
      }).join('')+'</div><p class="gv-meaning">分数表示指定关系网络和跳转方式中的重要性，不代表电影质量或用户喜好。</p></div>';
  }
  function bind(root) {
    if(root.dataset.visualsWired)return;root.dataset.visualsWired='true';
    root.addEventListener('click',event=>{
      const proof=event.target.closest('[data-pick-proof]');
      if(proof){const view=proof.closest('[data-gv-record]'),state=registry.get(view.dataset.gvRecord);if(!state)return;
        const [algorithm,movie,index]=proof.dataset.pickProof.split(':'),detail=view.querySelector('.gv-rec-detail');detail.innerHTML=evidence(state.result,algorithm,movie,Number(index));
        if(typeof UIMotion!=='undefined')UIMotion.reveal(detail,{duration:200,distance:7});return;
      }
      const choice=event.target.closest('[data-pick-recommendation]');
      if(choice){const view=choice.closest('[data-gv-record]'),state=registry.get(view.dataset.gvRecord);if(!state)return;
        const [algorithm,movie]=choice.dataset.pickRecommendation.split(':');
        view.querySelectorAll('[data-pick-recommendation]').forEach(row=>row.classList.toggle('is-selected',row.dataset.pickRecommendation===choice.dataset.pickRecommendation));
        view.querySelector('.gv-rec-detail').innerHTML=evidence(state.result,algorithm,movie);
        const panel=view.querySelector('.gv-evidence-panel');
        if(typeof UIMotion!=='undefined'){
          if(panel)UIMotion.toggleDetails(panel,true);
          UIMotion.navigate(view.querySelector('.gv-rec-detail'),{block:'start'});
          UIMotion.reveal(view.querySelector('.gv-rec-detail'),{duration:200,distance:8});
        }else{if(panel)panel.open=true;view.querySelector('.gv-rec-detail').scrollIntoView({block:'nearest',behavior:'smooth'});}
        return;
      }
      const group=event.target.closest('[data-pick-community]');
      if(group){const view=group.closest('[data-gv-record]'),state=registry.get(view.dataset.gvRecord);if(!state)return;
        const [algorithm,id]=group.dataset.pickCommunity.split(':'),item=state.result.results.find(row=>row.algorithm===algorithm),selected=item.communities.find(row=>row.community_id===Number(id));
        const panel=group.closest('[data-community-algorithm]');
        panel.dataset.expansionRequest=String(Number(panel.dataset.expansionRequest||0)+1);panel.classList.remove('is-expanded');
        panel.querySelectorAll('[data-pick-community]').forEach(b=>b.classList.toggle('is-selected',b===group));
        const detail=panel.querySelector('.gv-community-detail');detail.innerHTML=groupDetail(item,selected);
        if(typeof UIMotion!=='undefined')UIMotion.reveal(detail,{duration:200,distance:8});return;
      }
      const zoom=event.target.closest('[data-zoom]');
      if(zoom){const svg=zoom.closest('.graph-figure').querySelector('svg');zoomSvg(svg,zoom.dataset.zoom);return;}
      const node=event.target.closest('svg [data-entity-id]');
      if(node)highlight(node);
      const edge=event.target.closest('.gv-edge,[data-inspect-edge]');if(edge)highlightEdge(edge);
    });
    root.addEventListener('focusin',event=>{const node=event.target.closest('svg [data-entity-id]');if(node)highlight(node);const edge=event.target.closest('.gv-edge,[data-inspect-edge]');if(edge)highlightEdge(edge);});
    root.addEventListener('wheel',event=>{const svg=event.target.closest('svg[data-wheel-zoom="true"]');if(!svg||event.deltaY===0)return;event.preventDefault();zoomSvg(svg,event.deltaY<0?'in':'out');},{passive:false});
    let drag;
    root.addEventListener('pointerdown',event=>{
      const svg=event.target.closest('svg.gv-network');if(!svg||event.target.closest('[data-entity-id],.gv-edge,[data-inspect-edge]')||event.button!==0)return;
      drag={svg,x:event.clientX,y:event.clientY,box:svg.viewBox.baseVal.width,view:svg.getAttribute('viewBox').split(' ').map(Number)};
      svg.setPointerCapture(event.pointerId);svg.classList.add('is-panning');
    });
    root.addEventListener('pointermove',event=>{
      if(!drag)return;const rect=drag.svg.getBoundingClientRect(),scale=drag.box/rect.width,[x,y,w,h]=drag.view;
      drag.svg.setAttribute('viewBox',[x-(event.clientX-drag.x)*scale,y-(event.clientY-drag.y)*scale,w,h].join(' '));
    });
    root.addEventListener('pointerup',()=>{if(drag)drag.svg.classList.remove('is-panning');drag=null;});
    root.addEventListener('pointercancel',()=>{drag=null;});
  }
  function highlight(node) {
    const svg=node.closest('svg'),id=node.dataset.entityId;svg.classList.add('has-selection');
    const paths=JSON.parse(svg.dataset.proofPaths||'[]').filter(path=>path.nodes.includes(id));
    const nodes=new Set(paths.flatMap(path=>path.nodes)),relations=new Set(paths.flatMap(path=>path.relations));
    svg.querySelectorAll('.gv-node').forEach(n=>n.classList.toggle('is-active',paths.length?nodes.has(n.dataset.entityId):n.dataset.entityId===id));
    svg.querySelectorAll('.gv-edge').forEach(e=>e.classList.toggle('is-active',paths.length?relations.has(e.dataset.relationId):e.dataset.from===id||e.dataset.to===id));
  }
  function highlightEdge(edge) {
    const svg=edge.closest('svg');svg.classList.add('has-selection');
    svg.querySelectorAll('.gv-edge').forEach(row=>row.classList.toggle('is-active',row.dataset.from===edge.dataset.from&&row.dataset.to===edge.dataset.to&&row.dataset.relationId===edge.dataset.relationId));
    svg.querySelectorAll('.gv-node').forEach(node=>node.classList.toggle('is-active',[edge.dataset.from,edge.dataset.to].includes(node.dataset.entityId)));
  }
  function nodeDetail(detail,options={}) {
    const n=detail.node,p=n.provenance,a=n.attributes||{},profile=a.derived?.profile;
    const origin=p.kind==='algorithm_derived'?'算法派生结果':'数据集观察记录';
    const cutoff=new Date(n.training_cutoff*1000).toISOString().replace('T',' ').slice(0,19)+' UTC';
    const expanded=!!options.expanded;
    const browserLink=detail.graph_task_id?'<a class="gv-browse-link" href="/graph?task='+encodeURIComponent(detail.graph_task_id)+'&entity='+encodeURIComponent(n.id)+'">在知识图谱中定位 ↗</a>':'';
    return '<div class="gv-node-profile"><button type="button" class="gv-close-node" data-close-node aria-label="关闭节点详情">×</button><div><span class="gv-eyebrow">'+h(origin)+'</span><h4>'+h(title(n))+'</h4></div><div class="gv-node-facts"><span>实体 <b>'+h(n.id)+'</b></span><span>训练截止 <b>'+h(cutoff)+'</b></span>'+(profile?'<span>训练评分 <b>'+profile.train_ratings+' 次</b></span>':'')+(a.genres?'<span>类型 '+tags(a.genres)+'</span>':'')+'</div><p>'+h(n.type==='user'?'用户属性为未经核验的自填快照；画像、群体和坐标为算法派生结果。':n.metadata_resolution?'片名已按MovieLens 1M参考记录核对；原始属性保留在来源记录中。':a.unverified_conflict?'该节点保留了未核验属性冲突标记。':'属性来自提供的数据快照；静态元数据缺少历史生效时间。')+'</p>'+browserLink+'<div class="gv-subgraph-heading"><span>中心关联 '+h(detail.total_relations)+' 条</span><button type="button" class="gv-expand-control" data-expand-node aria-expanded="'+expanded+'">'+(expanded?'收起关联':'展开一跳')+'</button></div><div class="gv-neighborhood"'+(expanded?'':' hidden')+'>'+ (expanded?network(detail.visualization,'neighborhood',{center:n.id}):'')+'</div><details><summary>来源记录、属性与相邻关系</summary><pre>'+h(JSON.stringify({provenance:p,attributes:a,derived_provenance:n.derived_provenance,relations:detail.relations},null,2))+'</pre></details></div>';
  }
  function edgeDetail(detail,context={}) {
    const relation=detail.relation||detail,projection=!relation.id,endpoints=Object.values(detail.endpoints||{});
    const endpoint=id=>(endpoints.find(n=>n.id===id)?title(endpoints.find(n=>n.id===id)):id);
    const date=value=>value==null?undefined:new Date(value*1000).toISOString().replace('T',' ').slice(0,19)+' UTC';
    const kind={rated:'训练评分',has_genre:'电影类型',member_of_user_group:'算法派生群体成员'}[relation.type]||'训练期电影投影';
    const rows=[['关系类型',kind,projection?'由训练高分共现构造的电影投影':'已登记关系库记录'],['起点',relation.source_label||endpoint(relation.source),relation.source],['终点',relation.target_label||endpoint(relation.target),relation.target],['关系ID',projection?undefined:relation.id,'关系库主键'],['训练评分',relation.rating==null?undefined:relation.rating+' / 5','数据集记录值'],['投影权重',projection?fmt(relation.weight,6):undefined,'电影共喜好投影的实际边权；不是评分'],['记录时间',date(relation.timestamp),'评分发生时间'],['训练截止',date(relation.training_cutoff),'构图所用的时间边界'],['图谱版本',context.graph_version,'当前已校验图谱'],['投影版本',projection?context.projection_version:undefined,'当前电影关系投影']];
    return '<div class="gv-node-profile"><button type="button" class="gv-close-node" data-close-node aria-label="关闭关系详情">×</button><span class="gv-eyebrow">'+(projection?'投影关系':'关系来源')+'</span><h4>'+h(kind)+'</h4>'+factsTable('关系事实',rows)+'<details><summary>来源与原始记录</summary><pre>'+h(JSON.stringify(detail,null,2))+'</pre></details></div>';
  }
  function zoomSvg(svg,mode) {
    if(mode==='reset'){svg.setAttribute('viewBox',svg.dataset.originalViewbox);return;}
    const [x,y,w,h]=svg.getAttribute('viewBox').split(' ').map(Number),factor=mode==='in'?.8:1.25;
    if(w*factor<300||w*factor>2600)return;
    svg.setAttribute('viewBox',[x+w*(1-factor)/2,y+h*(1-factor)/2,w*factor,h*factor].join(' '));
  }
  function exportSVG(svg){
    const copy=svg.cloneNode(true),box=svg.getAttribute('viewBox').split(' ').map(Number);
    copy.setAttribute('width',String(box[2]));copy.setAttribute('height',String(box[3]));
    copy.setAttribute('style','background:#fffdf8;font-family:'+getComputedStyle(svg).fontFamily);
    const style=copy.querySelector('style');if(style)style.textContent+=' .kg-hide-labels .gv-node:not(.is-active):not(.is-center) text{opacity:0}';
    return new XMLSerializer().serializeToString(copy);
  }
  return {network,recommendation,communities,links,proofGraph,reason,preferredEvidence,nodeDetail,edgeDetail,groupDetail,bind,metric,method,h,tags,fmt,remember,registry,labels,genres,qualityComparison,factsTable,evaluationContext,taskDetails,exportSVG,title,movieTitle};
})();
