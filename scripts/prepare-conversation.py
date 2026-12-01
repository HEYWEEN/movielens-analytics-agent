"""Prepare a readable conversation from verified, immutable graph results."""
import argparse
import copy
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from movielens_agent.graph.pipeline import verify_graph_manifest
from movielens_agent.graph.queries import recommend,communities,links,inspect_graph


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    manifest=verify_graph_manifest(args.graph)
    report=json.loads((args.graph/'report.json').read_text())
    graph_id=args.graph.name;messages=[]
    version='prepared-iteration3-v2:'+graph_id
    def ref(result):
        assert result['status']=='completed' and result['graph_version']==manifest['graph_version']
        snapshot=copy.deepcopy(result)
        # The renderer already draws only the first six community nodes.
        # Keep that exact actual subgraph in the prepared snapshot; complete
        # memberships, whole-community metrics and the full query stay intact.
        if snapshot['task']=='community':
            for algorithm in snapshot['results']:
                for group in algorithm['communities']:
                    graph=group['subgraph'];graph['nodes']=graph['nodes'][:6]
                    ids={n['id'] for n in graph['nodes']}
                    graph['edges']=[e for e in graph['edges'] if e['source'] in ids and e['target'] in ids]
                    graph['displayed_nodes']=len(ids)
                    graph['scope']='prepared display snapshot: at most six actual nodes; complete query remains available by query ID'
        return {'taskId':graph_id,'task':result['task'],'result':snapshot,
                **({'queryId':result['query_id']} if result.get('query_id') else {})}
    def turn(label,question,answer,results=()):
        index=len(messages)//2+1
        for role,content in (('user',question),('assistant',answer)):
            row={'id':hashlib.sha256((version+str(index)+role).encode()).hexdigest()[:24],
                'role':role,'content':content,'time':'','prepared':True}
            if role=='user':row['questionLabel']=label
            if role=='assistant' and results:row['graphResults']=[ref(r) for r in results]
            messages.append(row)
    node=inspect_graph(args.graph,entity_id='user:635',limit=16)
    counts=report['validation']['entity_counts'];edges=report['validation']['relation_counts']
    turn('图谱与来源','先介绍当前知识图谱：使用了哪些数据，图中有哪些实体和关系？',
        f"当前知识图谱已校验，来源是清洗任务{manifest['source']['task_id']}和分析任务{manifest['source']['analysis_task_id']}。\n\n"
        f"图中有{counts['user']:,}位训练用户、{counts['movie']:,}部电影、{counts['genre']}种类型，以及{counts['user_group']}个迭代二派生用户群体；保留{edges['rated']:,}条训练评分关系。\n\n"
        f"评分关系截止于{report['source']['T1_utc']}，验证截止于{report['source']['T2_utc']}；验证和测试评分用于评价。用户属性与电影元数据属于提供快照，冲突保留未核验标记，画像和群体属于派生结果。",[node])
    rec=recommend(args.graph,635,limit=10,exclude_genres=['Horror'])
    def by(result,name):return next(r for r in result['results'] if r['algorithm']==name)
    content=by(rec,'content');item=by(rec,'item_item')
    overlap=len({m['movie_id'] for m in content['ranked_movies']}&{m['movie_id'] for m in item['ranked_movies']})
    turn('推荐与命中','为635号用户推荐10部电影，排除恐怖片，用内容推荐和ItemItem对照，并说明实际效果。',
        f"已按两种方法各推荐10部，并排除训练期已评分电影及Horror类型。内容主导混合推荐的首位是{content['ranked_movies'][0]['title']}；ItemItem的首位是{item['ranked_movies'][0]['title']}，两榜共有{overlap}部。\n\n"
        f"该用户在当前过滤条件下，两种方法前10项分别有{content['validation_case']['hit_count']}项和{item['validation_case']['hit_count']}项对应验证期真实高分记录。它是按验证期挑选的案例，未评分不等于不喜欢；全体测试成绩另行报告。\n\n"
        "内容路线使用类型IDF、训练支持校准和MMR；ItemItem使用共同高分行为、活跃度校正及时间衰减。分数用于各自排序。",[rec])
    seventh=item['ranked_movies'][6];proof=seventh['evidence'][0]
    turn('第七项证据','解释刚才ItemItem推荐的第7部电影，使用原结果的实际图谱依据。',
        f"原查询第7名是{seventh['title']}，排序分数{seventh['score']:.4f}。\n\n"
        f"用户635训练期喜欢过{proof['historical_movie_title']}。这部历史电影与候选电影有{proof['common_training_users']}位共同高分用户；图谱中的用户{proof['witness_user_id']}是一位实际见证者。路径为：用户635 → 历史电影 → 共同高分用户 → 候选电影。\n\n"
        "这是读取前面已登记的第7项，原用户与排除条件保持一致。展示路径只列代表证据。")
    second=recommend(args.graph,639,limit=10,exclude_genres=['Horror'])
    second_overlap=len({m['movie_id'] for m in by(second,'content')['ranked_movies']}&{m['movie_id'] for m in by(second,'item_item')['ranked_movies']})
    turn('换用户对照','把目标换成639号用户，仍推荐10部并排除恐怖片，观察片单和依据有什么变化。',
        f"已保持推荐数量和排除条件，改用用户639的训练历史。两榜共有{second_overlap}部；内容路线首位为{by(second,'content')['ranked_movies'][0]['title']}，ItemItem首位为{by(second,'item_item')['ranked_movies'][0]['title']}。\n\n"
        f"两种方法前10项分别有{by(second,'content')['validation_case']['hit_count']}项和{by(second,'item_item')['validation_case']['hit_count']}项对应验证期高分记录。635和639均为选定的验证案例，片单差异需结合实际命中与证据看。",[second])
    community={k:communities(args.graph,movie_id=260,n_communities=k,include_all_communities=True) for k in (4,6,8)}
    def group(result,algorithm):return next(g for g in by(result,algorithm)['communities'] if 260 in g['member_movie_ids'])
    c=community[6]
    texts=[]
    for name,label in (('kmeans','KMeans'),('agglomerative','Ward')):
        a=by(c,name);g=group(c,name)
        texts.append(f"{label}将电影260归入社区{g['community_id']}，有{g['size']}部电影；加权模块度{a['metrics']['weighted_modularity']:.4f}，类型JS距离均值{a['metrics']['community_genre_js_distance_mean']:.4f}。代表影片："+'、'.join(m['title'] for m in g['representative_movies'][:2])+'。')
    turn('电影社区','比较Star Wars（电影260）在KMeans和Ward的归属，使用当前6社区方案。',
        '\n\n'.join(texts)+f"\n\n两种方法使用同一训练行为投影，各自采用验证期选定的表示。本次跨算法ARI={c['comparison_metrics']['between_algorithm_ari']:.4f}，表示划分一致程度。社区编号在各算法内部有效，子图只展示部分真实成员与投影边。",[c])
    rows=['| 社区数 | KMeans目标社区规模 | Ward目标社区规模 | 跨算法ARI |','|---|---:|---:|---:|']
    for k,r in community.items():rows.append(f"| {k} | {group(r,'kmeans')['size']} | {group(r,'agglomerative')['size']} | {r['comparison_metrics']['between_algorithm_ari']:.4f} |")
    turn('社区数对照','把社区数改成4和8，与刚才的6社区结果比较。',
        '固定同一图谱、目标电影和每种算法的表示，只改变社区数：\n\n'+'\n'.join(rows)+
        '\n\n粒度变化会改变目标电影的同社区成员；群号不能跨配置直接比较。ARI高只表示两个算法更一致。当前6社区方案是在验证期按行为、语义与结构指标共同选择的折中。',[community[4],community[8]])
    rankings={topic:links(args.graph,topic=topic,limit=10) for topic in ('Sci-Fi','Drama','Animation')}
    sci=rankings['Sci-Fi'];global_top=by(sci,'pagerank')['ranking'][0];topic_top=by(sci,'topic_pagerank')['ranking'][0]
    turn('全局与主题','对比全局PageRank与科幻主题PageRank，列出前10部并解释差异。',
        f"全局PageRank采用均匀跳转，alpha={by(sci,'pagerank')['params']['alpha']:.2f}，榜首是{global_top['title']}。科幻主题方法将跳转集中在科幻种子，alpha={by(sci,'topic_pagerank')['params']['alpha']:.2f}，榜首是{topic_top['title']}。\n\n"
        '当前采用各算法验证期选定的alpha。下方名次变化只连接两榜实际共有的电影。分数表示指定投影与跳转方式下的重要性，片名中的冲突元数据按来源保留并标记。',[sci])
    lines=[]
    for topic,label in (('Sci-Fi','科幻'),('Drama','剧情'),('Animation','动画')):
        r=rankings[topic];assert by(r,'pagerank')['ranking']==by(sci,'pagerank')['ranking']
        common=len({m['movie_id'] for m in by(r,'pagerank')['ranking']}&{m['movie_id'] for m in by(r,'topic_pagerank')['ranking']})
        lines.append(f"{label}：主题榜首{by(r,'topic_pagerank')['ranking'][0]['title']}，与全局前10共有{common}部。")
    turn('切换主题','保持参数固定，把主题换成剧情和动画，与科幻结果比较。',
        '\n\n'.join(lines)+'\n\n全局榜在三次请求中相同，主题榜随种子改变。这里展示主题响应；独立检索评价另用隐藏主题标签探针，避免把输入的已知标签占比当作独立效果。',[rankings['Drama'],rankings['Animation']])
    test=report['recommendation']['algorithms'];rows=['| 推荐方法 | Precision@10 | Recall@10 | NDCG@10 |','|---|---:|---:|---:|']
    for name,label in (('content','内容主导混合'),('item_item','ItemItem'),('popularity_baseline','训练热门基线')):
        m=test[name]['test'];rows.append(f"| {label} | {m['precision_at_10']:.2%} | {m['recall_at_10']:.2%} | {m['ndcg_at_10']:.4f} |")
    cm=report['community']['algorithms'];lm=report['link_analysis']
    turn('效果与局限','六种算法整体表现如何？目前哪些更好，哪些仍有不足？',
        f"推荐评价使用{test['content']['test']['evaluated_users']}位可评价测试用户、完整训练电影候选集，参数在验证期冻结后才评价测试期。\n\n"+'\n'.join(rows)+
        '\n\nItemItem适合作为主要推荐路线；内容混合方法改善较大，但准确度仍弱于热门基线，换取了更广的覆盖与更低的跨用户重合。ItemItem相对旧版的NDCG提升较小，配对bootstrap区间略跨0。'
        f"\n\n社区后续行为log-lift：KMeans为{cm['kmeans']['metrics']['test_community_log_lift']:.4f}，Ward为{cm['agglomerative']['metrics']['test_community_log_lift']:.4f}。0是训练热门社区先验；Ward虽改善仍未胜过该基线，固定参照轮廓系数也下降，社区质量存在取舍。"
        f"\n\n全局PageRank未来关注度NDCG@20为{lm['pagerank']['evaluation']['test']['future_positive_exposure_ndcg_at_20']:.4f}，未超过热门排序0.9334。主题方法在六主题隐藏标签探针上的NDCG@20为{lm['topic_pagerank']['evaluation']['test']['macro_ndcg_at_20']:.4f}，本次任务表现较好。这些指标属于各自任务，不能横向当同一种准确率比较，也尚无真人满意度结论。")
    payload={'version':version,'graphVersion':manifest['graph_version'],'projectionVersion':manifest['projection_version'],
        'session':{'id':'prepared-v2-'+graph_id,'title':'迭代三 · 推荐、社区与链接分析','updated':int(time.time()*1000),
            'taskId':manifest['source']['task_id'],'analysisTaskId':manifest['source']['analysis_task_id'],
            'graphTaskId':graph_id,'schemaVersion':3,'preparedVersion':version,'messages':messages}}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False))
    html=ROOT/'index.html';text=html.read_text();tag='<script type="application/json" id="preparedConversation">'
    block=tag+'\n'+json.dumps(payload,ensure_ascii=False,allow_nan=False).replace('<','\\u003c')+'\n</script>'
    if tag in text:
        start=text.index(tag);end=text.index('</script>',start)+len('</script>');text=text[:start]+block+text[end:]
    else:text=text.replace('<script>\n',block+'\n<script>\n',1)
    html.write_text(text)
    print(json.dumps({'status':'prepared','pairs':len(messages)//2,'registered_cards':sum(len(m.get('graphResults',[])) for m in messages),'graph_task_id':graph_id},ensure_ascii=False))


if __name__=='__main__':main()
