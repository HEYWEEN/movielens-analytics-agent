/* Read-only browser: all displayed entities, relations and provenance come from one publication. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id),h=GraphVisuals.h;
  const types={user:'用户',movie:'电影',genre:'类型',user_group:'派生用户群'};
  const relations={rated:'用户评分',has_genre:'电影类型',member_of_user_group:'派生用户群'};
  const params=new URLSearchParams(location.search);
  let task=params.get('task'),report,graph,center=params.get('entity')||'user:635',selected=null,epoch=0,detailEpoch=0,searchEpoch=0,editEpoch=0,searchTimer;
  const reduced=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
  const reveal=element=>{if(!reduced())element.animate([{opacity:.3,transform:'translateY(7px)'},{opacity:1,transform:'translateY(0)'}],{duration:210,easing:'ease-out'});};
  function status(message,error=false){$('kgStatus').textContent=message;$('kgStatus').classList.toggle('is-error',error);}
  async function json(url){const response=await fetch(url);let value;try{value=await response.json();}catch{throw Error('服务未返回有效结果。');}if(!response.ok)throw Error(value.reason||value.error||'图谱读取失败。');return value;}
  function context(){return {source_task_id:report.source.task_id,analysis_task_id:report.source.analysis_task_id};}
  function url(endpoint,arguments_={}){return '/api/graph/tasks/'+encodeURIComponent(task)+'/'+endpoint+'?'+new URLSearchParams({...context(),...arguments_});}
  function check(result){if(result.graph_task_id!==task||result.graph_version!==report.graph_version||result.projection_version!==report.projection.version)throw Error('图谱或投影版本与当前页面不一致，请刷新。');if(result.status!=='completed')throw Error(result.reason||'当前条件没有可用结果。');if(graph?.display_metadata?.version&&result.display_metadata?.version!==graph.display_metadata.version)throw Error('片名核对版本已变化，请刷新图谱。');return result;}
  function closeSuggestions(){clearTimeout(searchTimer);searchEpoch++;$('kgSuggestions').hidden=true;$('kgSearch').setAttribute('aria-expanded','false');$('kgSearch').removeAttribute('aria-activedescendant');}
  function renderSuggestions(items){
    const menu=$('kgSuggestions');menu.innerHTML=items.length?items.map((n,i)=>'<button type="button" id="kg-match-'+i+'" role="option" aria-selected="false" data-search-entity="'+h(n.id)+'"><span>'+h(GraphVisuals.title(n))+'</span><small>'+h(n.id)+(n.metadata_conflict&&!n.metadata_resolution?' · 元数据待核验':'')+'</small></button>').join(''):'<p>当前训练图谱中没有匹配实体。</p>';
    menu.hidden=false;$('kgSearch').setAttribute('aria-expanded','true');reveal(menu);
  }
  async function search(){
    if(!report)return;const stamp=++searchEpoch,q=$('kgSearch').value.trim(),kind=$('kgType').value;
    try{const result=check(await json(url('entities',{q,type:kind})));if(stamp===searchEpoch)renderSuggestions(result.entities);}catch(error){if(stamp===searchEpoch){closeSuggestions();status(error.message,true);}}
  }
  function chooseSuggestion(button){editEpoch++;const id=button.dataset.searchEntity;$('kgType').value=id.split(':')[0];refreshPicker('kgType');$('kgSearch').value=id;closeSuggestions();$('kgSearch').focus();}
  async function resolveEntity(){
    const value=$('kgSearch').value.trim(),kind=$('kgType').value;if(!value)throw Error('请输入实体 ID 或名称。');
    if(value.includes(':'))return value;if(/^\d+$/.test(value)&&kind!=='user_group')return kind+':'+value;
    const result=check(await json(url('entities',{q:value,type:kind})));
    const exact=result.entities.find(n=>(n.display_label||n.label).toLowerCase()===value.toLowerCase()||n.id.toLowerCase()===(kind+':'+value).toLowerCase());
    if(exact)return exact.id;if(result.entities.length===1)return result.entities[0].id;
    renderSuggestions(result.entities);throw Error(result.entities.length?'请从匹配列表中选择一个实体。':'当前训练图谱中没有匹配实体。');
  }
  function emptyDetail(){selected=null;detailEpoch++;$('kgDetail').innerHTML='<div class="kg-empty-detail"><span>节点与关系</span><h2>选择一个节点</h2><p>查看属性与来源，或以该实体为中心继续展开。</p></div>';}
  function clearCanvas(message){graph=null;$('kgCanvas').innerHTML='<div class="kg-empty-detail" style="padding:35px"><h2>当前范围没有可展示的图谱</h2><p>'+h(message)+'</p></div>';emptyDetail();}
  async function browse(entity){
    if(!report)return;const stamp=++epoch,editorStamp=editEpoch;closeSuggestions();detailEpoch++;selected=null;
    if(entity?.startsWith('user_group:'))document.querySelector('input[name="kgRelation"][value="member_of_user_group"]').checked=true;
    $('kgCanvas').setAttribute('aria-busy','true');$('kgLocate').disabled=true;status('正在读取训练期实际关系…');
    try{
      const filters={entity_id:entity||'',node_limit:$('kgLimit').value,min_rating:$('kgRating').value,hops:$('kgHops').value,
        relations:[...document.querySelectorAll('input[name="kgRelation"]:checked')].map(el=>el.value).join(','),include_unresolved:$('kgUnresolved').checked};
      const result=check(await json(url('browse',filters)));if(stamp!==epoch)return;
      graph=result;center=entity||null;
      if(editorStamp===editEpoch&&entity&&types[entity.split(':')[0]]){$('kgType').value=entity.split(':')[0];refreshPicker('kgType');$('kgSearch').value=entity;}
      $('kgCanvas').innerHTML=GraphVisuals.network(result.visualization,'explorer',{center:result.center_id});
      labels();reveal($('kgCanvas'));emptyDetail();
      const scope=result.scope;status('当前展示 '+result.displayed_nodes+' 个节点 · '+result.displayed_relations+' 条关系 · '+scope.hops+' 跳'+(scope.min_rating>1?' · 最低评分 '+scope.min_rating:'')+(scope.node_limit_reached?' · 节点上限 '+scope.node_limit:'')+(scope.omitted_relations?' · 另有 '+scope.omitted_relations+' 条边未绘制':'')+(!scope.relation_types.length?' · 未选择关系类型':''));
      const next=new URL(location.href);next.searchParams.set('task',task);entity?next.searchParams.set('entity',entity):next.searchParams.delete('entity');history.replaceState(null,'',next);
      if(entity)await inspectNode(entity);
    }catch(error){if(stamp===epoch){clearCanvas(error.message);status(error.message,true);}}
    finally{if(stamp===epoch){$('kgCanvas').setAttribute('aria-busy','false');$('kgLocate').disabled=false;}}
  }
  const date=value=>value==null?'—':new Date(value*1000).toISOString().replace('T',' ').slice(0,19)+' UTC';
  function facts(rows){return '<dl>'+rows.filter(row=>row[1]!==undefined&&row[1]!==null).map(([key,value])=>'<div><dt>'+h(key)+'</dt><dd>'+h(typeof value==='boolean'?(value?'是':'否'):typeof value==='object'?JSON.stringify(value):value)+'</dd></div>').join('')+'</dl>';}
  async function inspectNode(id){
    const stamp=++detailEpoch;selected=id;$('kgDetail').innerHTML='<p class="graph-note">正在核验节点属性…</p>';
    try{
      const detail=check(await json(url('node',{entity_id:id,limit:20})));if(stamp!==detailEpoch)return;
      const n=detail.node,a=n.attributes||{},p=n.provenance||{},profile=a.derived?.profile;
      const incident=(graph?.visualization.edges||[]).filter(e=>e.source===id||e.target===id).slice(0,12);
      const fieldNames={movie_id:'MovieID',year:'上映年份',static_snapshot:'静态快照',gender:'性别',age_band:'年龄分组编码',occupation:'职业编码',verified_real_world:'人口属性已核验',zipcode:'邮编',algorithm:'算法',cluster_id:'算法内群体编号',model_version:'模型版本',label_scope:'编号作用域'};
      const rawRows=Object.entries(a).filter(([key,value])=>!['derived','unverified_conflict'].includes(key)&&typeof value!=='object').map(([key,value])=>[fieldNames[key]||key,key==='year'?(n.display_year??value):value]);
      $('kgDetail').innerHTML='<span class="kg-detail-kind">'+h(types[n.type]||n.type)+' / '+h(p.kind==='algorithm_derived'?'算法派生':'数据集观察记录')+'</span><h2>'+h(GraphVisuals.title(n))+'</h2><code class="kg-entity-code">'+h(id)+'</code><button type="button" class="kg-primary" data-center-entity="'+h(id)+'">以此为中心展开 →</button>'+(n.metadata_resolution?'<p class="kg-resolved">片名已按参考记录核对</p>':a.unverified_conflict?'<p class="kg-unverified">元数据含未核验冲突，保留原始记录。</p>':'')+facts([['关联关系总数',detail.total_relations],...rawRows,['电影类型',a.genres?.map(g=>GraphVisuals.genres[g]||g).join(' / ')],['训练评分次数',profile?.train_ratings],['训练截止 T1',date(n.training_cutoff)],['数据来源',p.source],['来源记录 SHA-256',p.source_sha256],['图谱版本',detail.graph_version],['片名参考来源',n.metadata_resolution?.source],['片名核对版本',n.metadata_resolution?.version]])+
        (incident.length?'<div class="kg-incident"><h3>当前子图中的关系</h3>'+incident.map(e=>'<button type="button" data-detail-relation="'+h(e.id)+'">'+h(relations[e.type]||e.type)+' · '+h(e.source===id?e.target:e.source)+(e.rating!=null?' · '+e.rating+'/5':'')+'</button>').join('')+'</div>':'')+
        '<details><summary>完整属性与来源记录</summary><pre>'+h(JSON.stringify(n,null,2))+'</pre></details>';
      reveal($('kgDetail'));
    }catch(error){if(stamp===detailEpoch)$('kgDetail').innerHTML='<p class="graph-error">'+h(error.message)+'</p>';}
  }
  async function inspectRelation(id){
    const stamp=++detailEpoch;selected=null;$('kgDetail').innerHTML='<p class="graph-note">正在核验关系来源…</p>';
    try{const detail=check(await json(url('relation',{relation_id:id})));if(stamp!==detailEpoch)return;
      const r=detail.relation,p=r.provenance||{};
      $('kgDetail').innerHTML='<span class="kg-detail-kind">实际关系 / '+h(relations[r.type]||r.type)+'</span><h2>'+h(relations[r.type]||r.type)+'</h2><code class="kg-entity-code">'+h(id)+'</code>'+facts([['起点',r.source],['终点',r.target],['评分',r.rating==null?undefined:r.rating+' / 5'],['记录时间',r.timestamp==null?undefined:date(r.timestamp)],['训练截止 T1',date(r.training_cutoff)],['数据来源',p.source],['来源类型',p.kind],['图谱版本',detail.graph_version]])+'<div class="kg-incident">'+Object.values(detail.endpoints).map(n=>'<button type="button" data-detail-node="'+h(n.id)+'">'+h(GraphVisuals.title(n))+' ↗</button>').join('')+'</div><details><summary>完整关系与来源记录</summary><pre>'+h(JSON.stringify(detail,null,2))+'</pre></details>';reveal($('kgDetail'));
    }catch(error){if(stamp===detailEpoch)$('kgDetail').innerHTML='<p class="graph-error">'+h(error.message)+'</p>';}
  }
  function labels(){$('kgCanvas').querySelector('svg')?.classList.toggle('kg-hide-labels',!$('kgLabels').checked);}
  function download(button){const svg=button.closest('.graph-figure').querySelector('svg'),blob=new Blob([GraphVisuals.exportSVG(svg)],{type:'image/svg+xml'}),link=document.createElement('a'),objectUrl=URL.createObjectURL(blob);link.href=objectUrl;link.download='movielens-'+task+'-'+(center||'overview').replace(':','-')+'.svg';link.click();setTimeout(()=>URL.revokeObjectURL(objectUrl),1000);}
  function refreshPicker(id){const picker=document.querySelector('[data-select="'+id+'"]'),select=$(id);picker.querySelector('.picker-value').textContent=select.selectedOptions[0].textContent;picker.querySelector('.picker-menu').innerHTML=[...select.options].map(o=>'<button type="button" class="picker-option" role="option" data-value="'+h(o.value)+'" aria-selected="'+o.selected+'"><span>'+h(o.textContent)+'</span><span aria-hidden="true">'+(o.selected?'✓':'')+'</span></button>').join('');}
  function setupPicker(id){
    const picker=document.querySelector('[data-select="'+id+'"]'),trigger=picker.querySelector('.picker-trigger'),menu=picker.querySelector('.picker-menu');
    const toggle=open=>{document.querySelectorAll('.picker').forEach(other=>{if(other!==picker){other.querySelector('.picker-menu').hidden=true;other.querySelector('.picker-trigger').setAttribute('aria-expanded','false');}});menu.hidden=!open;trigger.setAttribute('aria-expanded',String(open));if(open){reveal(menu);menu.querySelector('[aria-selected=true]')?.focus();}};
    trigger.addEventListener('click',()=>toggle(menu.hidden));trigger.addEventListener('keydown',e=>{if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();toggle(true);}});
    menu.addEventListener('click',e=>{const option=e.target.closest('.picker-option');if(!option)return;$(id).value=option.dataset.value;refreshPicker(id);toggle(false);trigger.focus();if(id==='kgType'){editEpoch++;closeSuggestions();$('kgSearch').value='';$('kgSearch').focus();}else if(graph)browse(center);});
    menu.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();toggle(false);trigger.focus();return;}const options=[...menu.querySelectorAll('button')],at=options.indexOf(document.activeElement);let next;if(e.key==='ArrowDown')next=(at+1)%options.length;else if(e.key==='ArrowUp')next=(at-1+options.length)%options.length;else if(e.key==='Home')next=0;else if(e.key==='End')next=options.length-1;else return;e.preventDefault();options[next].focus();});
    picker.addEventListener('focusout',e=>{if(!picker.contains(e.relatedTarget))toggle(false);});refreshPicker(id);
  }
  ['kgType','kgHops','kgRating'].forEach(setupPicker);
  $('kgForm').addEventListener('submit',async e=>{e.preventDefault();try{const id=await resolveEntity();$('kgSearch').value=id;await browse(id);}catch(error){status(error.message,true);}});
  $('kgOverview').addEventListener('click',()=>browse(null));
  function focusGraph(on){document.body.classList.toggle('kg-focus',on);$('kgFocus').setAttribute('aria-pressed',String(on));$('kgFocus').textContent=on?'返回筛选':'专注图谱';const next=new URL(location.href);on?next.searchParams.set('focus','1'):next.searchParams.delete('focus');history.replaceState(null,'',next);reveal($('kgCanvas'));}
  $('kgFocus').addEventListener('click',()=>focusGraph(!document.body.classList.contains('kg-focus')));
  if(params.get('focus')==='1')focusGraph(true);
  $('kgLabels').addEventListener('change',labels);
  $('kgUnresolved').addEventListener('change',()=>browse(center));
  document.querySelectorAll('input[name="kgRelation"]').forEach(input=>input.addEventListener('change',()=>browse(center)));
  $('kgLimit').addEventListener('change',()=>{if($('kgForm').reportValidity()&&graph)browse(center);});
  $('kgSearch').addEventListener('input',()=>{editEpoch++;closeSuggestions();clearTimeout(searchTimer);searchTimer=setTimeout(search,180);});
  $('kgSearch').addEventListener('keydown',e=>{
    const options=[...$('kgSuggestions').querySelectorAll('button')],active=options.findIndex(o=>o.getAttribute('aria-selected')==='true');
    if(e.key==='Escape'){closeSuggestions();return;}if(e.key==='Enter'&&!$('kgSuggestions').hidden&&active>=0){e.preventDefault();chooseSuggestion(options[active]);return;}
    if(['ArrowDown','ArrowUp'].includes(e.key)&&!$('kgSuggestions').hidden&&options.length){e.preventDefault();const at=(active+(e.key==='ArrowDown'?1:-1)+options.length)%options.length;options.forEach((o,i)=>o.setAttribute('aria-selected',String(i===at)));$('kgSearch').setAttribute('aria-activedescendant',options[at].id);options[at].scrollIntoView({block:'nearest'});}
  });
  $('kgSuggestions').addEventListener('click',e=>{const choice=e.target.closest('[data-search-entity]');if(choice)chooseSuggestion(choice);});
  document.addEventListener('pointerdown',e=>{if(!e.target.closest('.kg-search-field'))closeSuggestions();if(!e.target.closest('.picker'))document.querySelectorAll('.picker').forEach(p=>{p.querySelector('.picker-menu').hidden=true;p.querySelector('.picker-trigger').setAttribute('aria-expanded','false');});});
  GraphVisuals.bind($('kgCanvas'));
  async function selectGraph(event){
    if(event.type==='keydown'&&!['Enter',' '].includes(event.key))return;
    const node=event.target.closest('svg [data-entity-id]'),edge=event.target.closest('.gv-edge,[data-inspect-edge]'),button=event.target.closest('[data-download-graph]');
    if(event.type==='keydown'&&(node||edge))event.preventDefault();
    if(node)await inspectNode(node.dataset.entityId);else if(edge?.dataset.relationId)await inspectRelation(edge.dataset.relationId);else if(button&&event.type==='click')download(button);
  }
  $('kgCanvas').addEventListener('click',selectGraph);$('kgCanvas').addEventListener('keydown',selectGraph);
  $('kgCanvas').addEventListener('dblclick',event=>{const node=event.target.closest('svg [data-entity-id]');if(!node)return;$('kgHops').value='2';refreshPicker('kgHops');browse(node.dataset.entityId);});
  $('kgDetail').addEventListener('click',e=>{const expand=e.target.closest('[data-center-entity]'),node=e.target.closest('[data-detail-node]'),edge=e.target.closest('[data-detail-relation]');if(expand){$('kgSearch').value=expand.dataset.centerEntity;$('kgHops').value='2';refreshPicker('kgHops');browse(expand.dataset.centerEntity);}else if(node)inspectNode(node.dataset.detailNode);else if(edge)inspectRelation(edge.dataset.detailRelation);});
  async function boot(){
    try{
      if(params.has('unavailable'))throw Error('当前对话尚未绑定已校验图谱，请从迭代三进入。');
      if(!task){const config=await json('/api/config');task=config.latest_graph_task_id;}if(!task)throw Error('尚无已发布知识图谱。');
      const publication=await json('/api/graph/tasks/'+encodeURIComponent(task));if(publication.status!=='complete')throw Error(publication.reason||publication.error||'该图谱未通过校验。');
      report=await json('/api/graph/tasks/'+encodeURIComponent(task)+'/report');
      if((params.has('source')&&params.get('source')!==report.source.task_id)||(params.has('analysis')&&params.get('analysis')!==report.source.analysis_task_id))throw Error('入口与图谱的数据来源不一致。');
      $('kgVersion').textContent='已校验 · '+report.graph_version.slice(0,12);$('kgReport').href='/api/graph/tasks/'+encodeURIComponent(task)+'/report';
      const ec=report.validation.entity_counts,rc=report.validation.relation_counts,sum=obj=>Object.values(obj).reduce((a,b)=>a+b,0);
      $('kgTotals').innerHTML='<span><strong>'+sum(ec).toLocaleString('zh-CN')+'</strong>图谱实体总数</span><span><strong>'+sum(rc).toLocaleString('zh-CN')+'</strong>图谱关系总数</span>';
      $('kgSource').textContent='清洗 '+report.source.task_id+' · 分析 '+report.source.analysis_task_id+' · T1 '+report.source.T1_utc;
      if(types[center.split(':')[0]]){$('kgType').value=center.split(':')[0];refreshPicker('kgType');}$('kgSearch').value=center;
      await browse(center);
    }catch(error){report=null;clearCanvas(error.message);status(error.message,true);$('kgCanvas').setAttribute('aria-busy','false');$('kgLocate').disabled=true;$('kgOverview').disabled=true;}
  }
  boot();
})();
