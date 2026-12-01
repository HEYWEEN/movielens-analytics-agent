"""Guard the specific interpretation mistakes reproduced in live validation.

This is a conservative check for known mistakes, not a general truth detector.
On a match, measured tool facts replace the unsupported explanation. The
structured tool results remain available to the caller without alteration.
"""

import re


def movie_title(movie):
    return movie.get('display_title') or movie['title']


def unverified_entities(proof):
    return proof.get('display_metadata_unresolved_entities', proof.get('metadata_unverified_entities'))


def preferred_recommendation_evidence(proofs):
    """Prefer a path without recorded metadata conflicts; retain publication order."""
    return next((proof for proof in proofs if unverified_entities(proof) == []), proofs[0] if proofs else None)


def guard_explanation(reply, entries):
    grounded_query = any(entry.get('result', {}).get('task') == 'graph_evidence' and entry['result'].get('status') == 'completed' for entry in entries)
    entries = [{'result': entry['result']['evidence']} if entry.get('result', {}).get('task') == 'graph_evidence'
               and entry['result'].get('status') == 'completed' else entry for entry in entries]
    sentences = re.split(r'[。；\n]', reply)
    issues = []
    community_results = [entry.get('result', {}) for entry in entries
                         if entry.get('result', {}).get('task') == 'community']
    grounded_community = any(row.get('status') == 'completed' for row in community_results)
    grounded_link = any(entry.get('result', {}).get('task') == 'link_analysis' and entry['result'].get('status') == 'completed' for entry in entries)
    grounded_recommendation = any(entry.get('result', {}).get('task') == 'recommendation'
                                 and entry['result'].get('status') == 'completed' for entry in entries)
    grounded_name = any(entry.get('result', {}).get('node', {}).get('metadata_resolution') for entry in entries)
    expected_ari = [row['comparison_metrics']['between_algorithm_ari'] for row in community_results
                    if row.get('comparison_metrics')]
    for match in re.finditer(r'ARI\s*(?:为|=|是|：|:)?\s*(0(?:\.\d+)?|1(?:\.0+)?)', reply):
        value = match.group(1)
        tolerance = .5 * 10 ** (-len(value.split('.')[1])) if '.' in value else .01
        if expected_ari and all(abs(float(value) - actual) > tolerance + 1e-6 for actual in expected_ari):
            issues.append('ARI 数值不属于本次社区参数配置')
    for sentence in sentences:
        if re.search(r'不代表|不等于|不能|并非|没有证据|不意味着|不具有', sentence):
            continue
        if re.search(r'(两种|两套|两个).{0,8}(算法|分群|划分).{0,6}(一致|相同)', sentence):
            issues.append('群号不能证明跨算法划分一致')
        if 'T1' in sentence and 'T2' in sentence and '起止' in sentence:
            issues.append('T1/T2 是训练和验证截止点，不是数据窗口起止')
        if '轮廓' in sentence and re.search(r'这是.{0,30}一致性变化', sentence):
            issues.append('轮廓系数与 ARI 不是同一指标')
        if '边界' in sentence and '不稳定' in sentence:
            issues.append('跨算法差异不能替代稳定性实验')
        if '距离更集中' in sentence:
            issues.append('未验证的距离变化机制')
        if community_results and re.search(r'说明.{0,20}(偏少|不够|最优)', sentence):
            issues.append('单次社区指标不足以证明社区数偏少或最优')
    if not issues and not grounded_community and not grounded_query and not grounded_link and not grounded_recommendation and not grounded_name:
        return reply, {'status': 'known_checks_passed', 'scope': '仅检查已知概念错误，不保证全文正确'}
    facts = []
    tasks = []
    for entry in entries:
        result = entry.get('result', {})
        tasks.append(result.get('task'))
        if result.get('status') not in ('completed', 'complete'):
            if result.get('reason'):
                facts.append(result['reason'])
            continue
        report = result.get('report', {})
        if result.get('node', {}).get('metadata_resolution'):
            node=result['node'];resolution=node['metadata_resolution']
            facts.append(f"{node['id']}：{node['display_label']}。片名按{resolution['source']}参考记录核对，核对版本{resolution['version']}；课程原始片名与来源记录保留。")
        if result.get('task') == 'governance':
            for name, before in report['raw']['scores'].items():
                facts.append(f"{name}：{before} → {report['clean']['scores'][name]}。")
            boundaries = report['time_boundaries']
            facts.append(f"T1（训练截止）={boundaries['T1_utc']}；"
                         f"T2（验证截止）={boundaries['T2_utc']}；测试期位于 T2 之后。")
        for item in result.get('results', []):
            if 'algorithm' not in item:
                continue
            name = item['algorithm']
            display_name = item.get('display_name') or {'content':'内容推荐','item_item':'Item-Item协同过滤','kmeans':'KMeans','agglomerative':'Ward凝聚层次','pagerank':'全局PageRank','topic_pagerank':'主题PageRank'}.get(name, name)
            if 'ranked_movies' in item:
                parts = [f"{display_name}：用户 {result.get('user_id')}，排除类型 "
                         f"{', '.join(result.get('exclusions', {}).get('genres', [])) or '无'}。"]
                for movie in item['ranked_movies'][:3]:
                    parts.append(f"第{movie['rank']}名为 {movie_title(movie)}，分数 {movie['score']:.4f}。")
                    if movie.get('evidence'):
                        proof = preferred_recommendation_evidence(movie['evidence'])
                        if proof.get('genre'):
                            parts.append(f"训练期历史电影 {proof.get('historical_movie_display_title') or proof['historical_movie_title']} "
                                         f"与该推荐共享 {proof['genre']} 类型。")
                        elif proof.get('witness_user_id') is not None:
                            parts.append(f"历史电影 {proof.get('historical_movie_display_title') or proof['historical_movie_title']} 与候选电影有 "
                                         f"{proof['common_training_users']} 位共同高分用户，"
                                         f"图中用户 {proof['witness_user_id']} 是可回查的见证示例，展示路径不是全部支持者。")
                parts.append('分数用于本算法排序，不是评分概率。')
                if name=='content' and item.get('params',{}).get('support_prior'):
                    cfg=item['params'];parts.append(f"排序含训练支持度校准（{cfg['support_prior']:.2f}）及多样性重排（相关性权重{cfg.get('diversity_strength',1):.2f}）；这条路径展示其中的类型依据。")
                case=item.get('validation_case',{})
                if case.get('status')=='available':
                    parts.append(f"原请求前{result.get('requested_count',item.get('returned_count'))}项中有{case['hit_count']}项对应验证期已知高分记录；这是该案例记录，不代表未命中项一定不喜欢。")
                evaluation=item.get('evaluation',{}).get('test',{})
                measurements=[f"{label}={evaluation[key]:.4f}" for key,label in
                              [('precision_at_10','P@10'),('ndcg_at_10','NDCG@10'),
                               ('catalog_coverage_at_10','目录覆盖率'),('genre_intra_list_diversity','类型多样性')]
                              if isinstance(evaluation.get(key),(int,float))]
                if measurements:
                    parts.append('总体测试期指标：'+'，'.join(measurements)+'；不按当前过滤条件重算。')
                if len(item['ranked_movies']) > 3:
                    parts.append('这里只列前3项说明，完整排序和路径见结果卡片。')
                if any(unverified_entities(p) for movie in item['ranked_movies'] for p in movie.get('evidence',[])):
                    parts.append('部分路径中的电影元数据含未核验冲突，片名按来源原样显示，可点击节点回查。')
                facts.append(''.join(parts))
            if 'ranking' in item:
                seed = item.get('params', {}).get('seed')
                seed_text = (f"{seed.get('topic')} 主题" if isinstance(seed, dict) and seed.get('topic') else
                             f"用户 {seed.get('user_id')} 的训练历史" if isinstance(seed, dict) and seed.get('user_id') else
                             f"电影 {seed.get('movie_id')} 种子" if isinstance(seed, dict) and seed.get('movie_id') else
                             '均匀跳转，全局结构')
                parts = [f"{display_name}，{seed_text}。"]
                if 'alpha' in item.get('params', {}):
                    parts.append(f"alpha={item['params']['alpha']:.2f}。")
                parts.extend(f"第{movie['rank']}名 {movie_title(movie)}，网络分数 {movie['score']:.6f}。"
                             for movie in item['ranking'][:3])
                if len(item['ranking'])>3:
                    parts.append(f"这里只列前三项，完整Top{len(item['ranking'])}见结果卡片。")
                context=item.get('evaluation_context',{})
                if context.get('note'):
                    parts.append(context['note'])
                elif isinstance(seed,dict) and (seed.get('user_id') or seed.get('movie_id')):
                    parts.append('当前用户或电影种子未单独评测；六主题检索成绩仅作发布模型基准。')
                if any((movie.get('metadata_unverified') and not movie.get('metadata_resolution')) for movie in item['ranking'][:3]):
                    parts.append('榜单中的冲突元数据已标记待核验，片名保留来源记录。')
                facts.append(''.join(parts))
            if 'communities' in item:
                metrics = item['metrics']; parts = []
                if item.get('target_assignment'):
                    target = item['target_assignment']; target_name = target.get('display_movie_title') or target.get('movie_title') or f"电影 {target['movie_id']}"
                    parts.append(f"{target_name} 在 {display_name} 中归入社区 {target['community_id']}。")
                scope = item.get('scope', {})
                scope_name = (f"{scope['genre']} 类型诱导子图" if scope.get('genre') else
                              '指定电影集合的诱导子图' if scope.get('movie_ids') else
                              '请求的诱导子图' if scope.get('recomputed_on_induced_subgraph') else
                              '完整电影投影' if scope.get('nodes') else '本次请求投影')
                nodes = scope.get('nodes', metrics.get('nodes'))
                parts.append(scope_name + (f"（{nodes} 部电影）" if nodes is not None else '') + '。')
                parts.append(f"本次 {item['params']['n_clusters']} 个社区配置的加权模块度 "
                             f"{metrics['weighted_modularity']:.4f}，加权割边比例 {metrics['weighted_cut_ratio']:.4f}。")
                if item['params'].get('view'):
                    view=item['params']['view'];parts.append(f"使用{view['embedding']}图表示{view['dimensions']}维，类型特征权重{view.get('genre_weight',0):.3f}。")
                if metrics.get('community_genre_js_distance_mean') is not None:
                    parts.append(f"群间类型分布JS距离均值{metrics['community_genre_js_distance_mean']:.4f}，属于辅助语义区分指标。")
                target_id=(item.get('target_assignment') or {}).get('community_id',item.get('target_community_id'))
                target_group=next((group for group in item['communities'] if group['community_id']==target_id),None)
                ordered=([target_group] if target_group else [])+[group for group in item['communities'] if group is not target_group]
                for group in ordered[:3]:
                    titles = '、'.join(movie_title(movie) for movie in group['representative_movies'][:2])
                    parts.append(f"{display_name} 社区 {group['community_id']} 有 {group['size']} 部电影；代表影片 {titles}。")
                    if group is target_group and group.get('structure'):
                        structure=group['structure']
                        parts.append(f"该目标社区内部有{structure['internal_edges']}条边，密度{structure['density']:.4f}，边界边{structure['boundary_edges']}条。")
                if len(item['communities']) > 3:
                    parts.append('这里优先列目标社区及部分其他摘要，完整社区与子图见结果卡片。' if target_group else '这里只列前3个摘要，完整社区与子图见结构化结果。')
                facts.append(''.join(parts))
            if 'cluster_id' in item:
                facts.append(f"{name}：用户 {result.get('user_id')} 属于群 {item['cluster_id']}，"
                             f"群规模 {item.get('segment', {}).get('size')}。")
            if 'positive_probability' in item:
                facts.append(f"{name}：预测高分概率 {item['positive_probability']:.4f}，"
                             f"阈值 {item['decision_threshold']}；这不是实际评分。")
            if 'information' in item:
                facts.append(f"{name}：{item['original_dimensions']} → {item['actual_dimensions']} 维，"
                             f"中心化重建 R²={item['information']['reconstruction_r2']:.4f}。")
        if result.get('task')=='recommendation':
            ranked={item.get('algorithm'):item.get('ranked_movies',[]) for item in result.get('results',[])}
            if 'content' in ranked and 'item_item' in ranked and all('movie_id' in movie for movies in ranked.values() for movie in movies):
                common={movie['movie_id'] for movie in ranked['content']} & {movie['movie_id'] for movie in ranked['item_item']}
                titles=list(dict.fromkeys(movie_title(movie) for movie in ranked['content'] if movie['movie_id'] in common))
                facts.append(f"两榜实际共有{len(common)}部电影"+('：'+'、'.join(titles) if titles else '')+'。交集按MovieID核对；两种算法的分数尺度不同，不能当作同一概率比较。')
        if result.get('comparison_metrics'):
            comparison = result['comparison_metrics']
            facts.append(f"当前 {comparison['n_communities']} 社区配置的跨算法 ARI="
                         f"{comparison['between_algorithm_ari']:.4f}；"
                         "这是经随机一致性校正的分区指标，不是配对重合百分比，也不是重复运行稳定性。")
    if grounded_community:
        facts.append('社区编号仅在各算法内部有效；单次指标不证明社区数最优、划分正确或稳定。')
    if 'link_analysis' in tasks:
        facts.append('网络重要性是指定图投影与跳转方式的稳态分数，不等于电影质量或用户喜好。')
    if 'clustering' in tasks:
        facts.append('群号仅在各算法内部有效，相同编号不证明相同划分；本次未做稳定性实验。')
    if 'reduction' in tasks:
        facts.append('轮廓系数衡量给定空间中的簇分离；ARI 比较同一算法降维前后标签，'
                     '不同距离空间的轮廓系数不能直接证明信息保留更好。')
    text = '\n\n'.join(dict.fromkeys(facts)) or '工具已返回实际结果，请查看下方结构化结果及指标。'
    return text, {'status': 'replaced_with_tool_facts' if issues else 'tool_grounded_summary',
                  'issues': list(dict.fromkeys(issues)),
                  'scope': '实际图任务采用工具事实摘要；未调用工具的自由回复只检查已知概念错误。'}
