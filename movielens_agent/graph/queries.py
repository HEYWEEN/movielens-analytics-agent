"""Independently callable, evidence-bearing queries on a verified graph version."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
from threadpoolctl import threadpool_limits
from sklearn.metrics import adjusted_rand_score

from .algorithms import community_partition, graph_from_projection, pagerank, ranked_indices, scores_for
from .knowledge import graph_node, graph_relation, json_text, open_graph, read_json
from .exploration import browse_graph, search_entities
from .display_metadata import resolved_search_ids
from .pipeline import GRAPH_TOOLS, verify_graph_manifest

QUERY_VERSION = 'ml1m-graph-query-v11'
GENRE_ALIASES = {'动作': 'Action', '冒险': 'Adventure', '动画': 'Animation', '儿童': "Children's",
    '喜剧': 'Comedy', '犯罪': 'Crime', '纪录': 'Documentary', '剧情': 'Drama', '奇幻': 'Fantasy',
    '黑色电影': 'Film-Noir', '恐怖': 'Horror', '音乐': 'Musical', '歌舞': 'Musical', '悬疑': 'Mystery',
    '爱情': 'Romance', '科幻': 'Sci-Fi', '惊悚': 'Thriller', '战争': 'War', '西部': 'Western'}


@lru_cache(maxsize=2)
def _models(path, digest):
    return joblib.load(Path(path) / 'models.joblib')


def _load(output_dir):
    output_dir = Path(output_dir).resolve()
    manifest = verify_graph_manifest(output_dir)
    digest = next(item['sha256'] for item in manifest['artifacts'] if item['name'] == 'models.joblib')
    state = _models(str(output_dir), digest)
    report = read_json(output_dir / 'report.json')
    if state['graph_version'] != manifest['graph_version'] or state['projection_version'] != manifest['projection_version']:
        raise ValueError('图模型版本与图谱清单不匹配。')
    return output_dir, manifest, state, report


def _positive(value, name, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or (maximum and value > maximum):
        raise ValueError(f'{name} 必须为 1 到 {maximum} 的整数。' if maximum else f'{name} 必须为正整数。')
    return value


def _genre(value, state):
    if not isinstance(value, str):
        raise ValueError('电影类型必须为字符串。')
    value = value.strip()
    value = GENRE_ALIASES.get(value, GENRE_ALIASES.get(value.removesuffix('片'), value))
    found = next((genre for genre in state['genres'] if genre.lower() == value.lower()), None)
    if found is None:
        raise ValueError('未知电影类型：' + value)
    return found


def _model_version(manifest, algorithm, params):
    digest = next(row['sha256'] for row in manifest['artifacts'] if row['name'] == 'models.joblib')
    return hashlib.sha256(json_text([QUERY_VERSION, digest, algorithm, params]).encode()).hexdigest()[:20]


def _base(manifest, task):
    return {'status': 'completed', 'task': task, 'graph_task_id': manifest['graph_task_id'],
            'graph_version': manifest['graph_version'], 'projection_version': manifest['projection_version'],
            'source_task_id': manifest['source']['task_id'], 'analysis_task_id': manifest['source']['analysis_task_id']}


def _record(output_dir, manifest, request, compute):
    request = {'query_version': QUERY_VERSION, 'manifest': manifest['graph_version'],
               'projection_version': manifest['projection_version'],
               'model_digest': next(row['sha256'] for row in manifest['artifacts'] if row['name'] == 'models.joblib'), **request}
    query_id = hashlib.sha256(json_text(request).encode()).hexdigest()[:24]
    path = output_dir / 'queries' / (query_id + '.json')
    if path.is_file():
        saved = read_json(path)
        if saved['request'] != request or hashlib.sha256(json_text(saved['result']).encode()).hexdigest() != saved['result_sha256']:
            raise ValueError('已登记查询结果摘要不匹配。')
        return {**saved['result'], 'query_id': query_id, 'cache_hit': True}
    with threadpool_limits(limits=2):
        result = compute()
    result['query_id'] = query_id
    result['query_version'] = QUERY_VERSION
    path.parent.mkdir(exist_ok=True)
    saved = {'request': request, 'result': result,
             'result_sha256': hashlib.sha256(json_text(result).encode()).hexdigest(),
             'created_at_utc': datetime.now(timezone.utc).isoformat()}
    try:
        with path.open('x', encoding='utf-8') as target:
            json.dump(saved, target, ensure_ascii=False, indent=2, allow_nan=False)
    except FileExistsError:
        return _record(output_dir, manifest, request, compute)
    return result


def _safe_query(function):
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError) as error:
            return {'status': 'unavailable', 'reason': str(error)}
    return call


def _rating(db, uid, mid):
    row = db.execute("SELECT id,rating,timestamp FROM relations WHERE source=? AND target=? AND type='rated' "
                     'ORDER BY timestamp DESC,id DESC LIMIT 1', (f'user:{uid}', f'movie:{mid}')).fetchone()
    if row is None:
        raise ValueError('推荐证据缺少真实评分关系。')
    return dict(row)


def _recommendation_evidence(db, state, ui, candidate, algorithm):
    uid = int(state['user_ids'][ui]); mid = int(state['movie_ids'][candidate])
    history = state.get('content_model' if algorithm=='content' else 'item_model',{}).get('positive',state['weighted'])[ui]
    if algorithm == 'content':
        records = []
        genres = state['movies'][mid]['genres']
        for old, weight in zip(history.indices, history.data):
            old_mid = int(state['movie_ids'][old])
            common = set(genres) & set(state['movies'][old_mid]['genres'])
            for genre in sorted(common):
                records.append((float(weight), old_mid, genre))
        records.sort(key=lambda row: (-row[0], row[1], row[2]))
        return [{'nodes': [f'user:{uid}', f'movie:{old}', f'genre:{genre}', f'movie:{mid}'],
                 'relation_ids': [_rating(db, uid, old)['id'], f'genre:{old}:{genre}', f'genre:{mid}:{genre}'],
                 'kind': 'training_history_shared_genre', 'genre': genre,
                 'historical_movie_id': old, 'historical_movie_title': state['movies'][old]['title'],
                 'historical_rating': _rating(db, uid, old)['rating']} for _, old, genre in records[:3]]
    contributions = []
    for old, weight in zip(history.indices, history.data):
        similarity = float(state['item_neighbors'][old, candidate])
        if similarity > 0:
            contributions.append((float(weight * similarity), int(old), similarity))
    contributions.sort(key=lambda row: (-row[0], int(state['movie_ids'][row[1]])))
    columns = state['binary'].tocsc()
    proofs = []
    for contribution, old, similarity in contributions[:3]:
        left = columns.indices[columns.indptr[old]:columns.indptr[old + 1]]
        right = columns.indices[columns.indptr[candidate]:columns.indptr[candidate + 1]]
        common = np.intersect1d(left, right)
        if not len(common):
            raise ValueError('Item-Item 证据缺少共同训练用户。')
        witness = int(state['user_ids'][common[0]])
        old_mid = int(state['movie_ids'][old])
        proofs.append({'nodes': [f'user:{uid}', f'movie:{old_mid}', f'user:{witness}', f'movie:{mid}'],
                       'relation_ids': [_rating(db, uid, old_mid)['id'], _rating(db, witness, old_mid)['id'],
                                        _rating(db, witness, mid)['id']],
                       'kind': 'training_co_like_path', 'historical_movie_id': old_mid,
                       'historical_movie_title': state['movies'][old_mid]['title'], 'witness_user_id': witness,
                       'common_training_users': len(common), 'item_similarity': similarity,
                       **({'shrunk_cosine_similarity':similarity} if 'quality_version' not in state else {}),
                       'score_contribution': contribution,
                       'contribution_scope':'positive training-history weight times item similarity, before query normalization'})
    return proofs


def _label_proof(db, proof):
    """Display labels and edge directions come from the same published facts."""
    return {**proof,
            'node_details': [dict(db.execute('SELECT id,type,label FROM entities WHERE id=?', (eid,)).fetchone())
                             for eid in proof['nodes']],
            'relation_details': [dict(db.execute('SELECT id,source,target,type,rating,timestamp,training_cutoff,graph_version '
                                                 'FROM relations WHERE id=?', (rid,)).fetchone())
                                 for rid in proof['relation_ids']]}


def _validation_case(report,state,user_id,ranked,mask,requested):
    if 'validation_observations' not in report['recommendation']:
        return {'status':'unavailable','period':'validation','reason':'该历史图谱未登记逐用户验证反馈。','scope':'no per-user evaluation record; never infer accuracy from recommendation titles'}
    records=report['recommendation'].get('validation_observations',{}).get(str(user_id),[])
    eligible={row['movie_id']:row for row in records if mask[state['movie_index'][row['movie_id']]]}
    available=bool(eligible)
    hits=[m['movie_id'] for m in ranked if m['movie_id'] in eligible]
    return {'status':'available' if available else 'unavailable', 'period':'validation',
            'reason':None if available else ('当前条件下没有可评价的验证期高分新电影。' if records else '该用户没有可评价的验证期高分新电影，不能据此判断个体准确率。'),
            'known_relevant_movies':len(eligible),'hit_count':len(hits) if available else None,
            'precision_at_requested':len(hits)/requested if available else None,
            'recall_at_requested':len(hits)/len(eligible) if available else None,
            'hits':[{'movie_id':mid,**eligible[mid]} for mid in hits],
            'T1':report['T1'],'T2':report['T2'],
            'scope':'known validation-period rating>=4 on unseen training-catalog movies, after request filters; evaluation only, never a scoring feature. Unobserved items are not known dislikes.'}


@_safe_query
def recommend(output_dir, user_id, limit=10, algorithm=None, exclude_genres=None, exclude_movie_ids=None):
    output, manifest, state, report = _load(output_dir)
    user_id = _positive(user_id, 'UserID'); limit = _positive(limit, '推荐数量', 50)
    if user_id not in state['known_user_ids']:
        return {'status': 'unknown_id', 'reason': '用户不在已校验的清洗数据中。', 'user_id': user_id}
    if user_id not in state['user_index'] or state['history_counts'][state['user_index'][user_id]] < 5:
        return {'status': 'insufficient_history', 'reason': '至少需要5部训练期高分电影，当前历史不足。', 'user_id': user_id}
    if algorithm not in (None, 'content', 'item_item'):
        raise ValueError('未登记的推荐算法。')
    if exclude_genres is not None and (not isinstance(exclude_genres, list) or len(exclude_genres) > 18):
        raise ValueError('排除类型应为最多18个类型的列表。')
    excluded = sorted({_genre(value, state) for value in (exclude_genres or [])})
    if exclude_movie_ids is not None and not isinstance(exclude_movie_ids, list):
        raise ValueError('排除电影应为 MovieID 列表。')
    excluded_ids = sorted({_positive(value, '排除 MovieID') for value in (exclude_movie_ids or [])})
    def compute():
        ui = state['user_index'][user_id]; seen = state['seen'][ui].indices
        mask = np.array([int(mid) not in excluded_ids and not set(state['movies'][int(mid)]['genres']) & set(excluded)
                         for mid in state['movie_ids']], dtype=bool)
        results = []
        with open_graph(output / 'knowledge.sqlite3') as db:
            for name in (('content', 'item_item') if algorithm is None else (algorithm,)):
                began = time.perf_counter()
                scores = scores_for(state, name, ui,candidate_mask=mask)
                selected = ranked_indices(scores, state['movie_ids'], seen, limit, mask)
                ranked = []
                raw_content=None;content_cosine=None;maximum=1.;selected_vectors=[]
                if name=='content' and 'content_model' in state:
                    from .quality import content_scores
                    model=state['content_model'];raw_content=content_scores(model,state['content_blocks'],ui)
                    content_cosine=np.asarray((model['profiles'][ui]@model['features'].T).toarray()).ravel()
                    eligible_raw=raw_content.copy();eligible_raw[seen]=0;eligible_raw[~mask]=0
                    maximum=max(float(eligible_raw.max()),1e-12)
                validation_records={r['movie_id']:r for r in report['recommendation'].get('validation_observations',{}).get(str(user_id),[])}
                for rank, index in enumerate(selected, 1):
                    mid = int(state['movie_ids'][index]); proof = _recommendation_evidence(db, state, ui, int(index), name)
                    if not proof:
                        raise ValueError('推荐未产生可核验图谱路径，拒绝发布。')
                    proof = [_label_proof(db, item) for item in proof]
                    for item in proof:
                        item['metadata_unverified_entities']=[eid for eid in item['nodes'] if eid.startswith('movie:')
                            and state['movies'][int(eid.split(':')[1])].get('unverified_conflict',False)]
                    row={'rank':rank,'movie_id':mid,'title':state['movies'][mid]['title'],
                         'genres':state['movies'][mid]['genres'],'score':float(scores[index]),'evidence':proof,
                         'metadata_unverified':bool(state['movies'][mid].get('unverified_conflict',False)),
                         'validation_feedback':validation_records.get(mid)}
                    if raw_content is not None:
                        strength=model['params'].get('diversity_strength',1.)
                        vector=state['movie_content'][index]
                        similarity=max((float(vector@v) for v in selected_vectors),default=0.)
                        support=model['params'].get('support_prior',0)*float(model['support_prior'][index])
                        row['score_components']={'content_cosine':float(content_cosine[index]),'training_support_adjustment':support,
                            'base_score':float(raw_content[index]),'normalized_relevance':float(raw_content[index]/maximum),
                            'relevance_term':float(strength*raw_content[index]/maximum) if strength<1 else float(raw_content[index]),
                            'diversity_bonus':float((1-strength)*(1-similarity)),
                            'final_rank_score':float(scores[index])}
                        selected_vectors.append(vector)
                    ranked.append(row)
                detail = report['recommendation']['algorithms'][name]
                arrays = ([state['movie_content'], state['user_content']] if name == 'content'
                          else [state['item_neighbors'].data, state['item_neighbors'].indices,
                                state['item_neighbors'].indptr])
                if name=='content' and 'content_model' in state:
                    arrays=[a for matrix in (state['content_model']['features'],state['content_model']['profiles']) for a in (matrix.data,matrix.indices,matrix.indptr)]
                resources = {'query_compute_seconds': time.perf_counter() - began,
                             'algorithm_array_bytes': sum(int(array.nbytes) for array in arrays),
                             'shared_fit_and_evaluation_seconds': report['recommendation']['fit_and_evaluation_seconds'],
                             'scope': 'query scoring, filtering and graph evidence; excludes manifest verification and model loading. '
                                      'Array bytes cover content vectors or the Item-Item sparse matrix; '
                                      'shared histories, process RSS and peak memory are not measured. '
                                      'Shared fit/evaluation time covers both recommenders, the popularity baseline and parameter selection together.'}
                results.append({'algorithm': name, 'tool_id': 'recommendation.' + name,
                                'display_name':detail.get('display_name',{'content':'内容推荐','item_item':'Item-Item协同过滤'}[name]),
                                'model_version': _model_version(manifest, name, detail['params']),
                                'status': 'completed' if len(ranked) == limit else 'candidate_shortage',
                                'ranked_movies': ranked, 'returned_count': len(ranked),
                                'params': detail['params'], 'resources': resources,
                                'evaluation': {'validation': detail['validation'], 'test': detail['test']},
                                'validation_case':_validation_case(report,state,user_id,ranked,mask,limit),
                                'score_meaning': ('候选集内归一化的内容混合MMR排序得分，含训练支持度和多样性；不能跨用户或算法当作概率比较。'
                                    if name=='content' and 'content_model' in state else '训练期协同或内容关联排序分数，不是评分概率。')})
        no_candidates = all(not item['ranked_movies'] for item in results)
        return {**_base(manifest, 'recommendation'), 'status': 'candidate_shortage' if no_candidates else 'completed',
                **({'reason': '排除已评分电影和指定条件后，没有正分候选电影。'} if no_candidates else {}),
                'user_id': user_id, 'requested_count': limit,
                'exclusions': {'genres': excluded, 'movie_ids': excluded_ids, 'training_seen_items_excluded': True},
                'partial': any(item['status'] != 'completed' for item in results), 'results': results}
    return _record(output, manifest, {'task': 'recommendation', 'user_id': user_id, 'limit': limit,
        'algorithm': algorithm, 'exclude_genres': excluded, 'exclude_movie_ids': excluded_ids}, compute)


def _subgraph(state, indices, labels=None, selected=None, max_nodes=40):
    projection = state['projection']; indices = list(map(int, indices))
    if selected is not None and selected in indices:
        indices.remove(selected); indices.insert(0, selected)
    if len(indices) > max_nodes:
        indices = indices[:max_nodes]
    allowed = set(indices); nodes = []; edges = []
    for i in indices:
        mid = int(state['movie_ids'][i]); node = {'id': f'movie:{mid}', 'movie_id': mid, 'type': 'movie',
                                               'label': state['movies'][mid]['title']}
        if labels is not None:
            node['community_id'] = int(labels[i])
        nodes.append(node)
        start, end = projection.indptr[i:i + 2]
        for j, weight in zip(projection.indices[start:end], projection.data[start:end]):
            if int(j) in allowed and i < j:
                edges.append({'source': f'movie:{mid}', 'target': f'movie:{int(state["movie_ids"][j])}',
                              'weight': float(weight), 'kind': 'training_co_like_projection'})
    return {'nodes': nodes, 'edges': edges, 'scope': 'bounded actual projection; omitted nodes/edges are not displayed',
            'displayed_nodes': len(nodes)}


@_safe_query
def communities(output_dir, algorithm=None, movie_id=None, community_id=None, movie_ids=None, genre=None, n_communities=None,
                include_all_communities=False,shared_representation=False):
    output, manifest, state, report = _load(output_dir)
    if not isinstance(include_all_communities, bool):
        raise ValueError('include_all_communities 必须为布尔值。')
    if not isinstance(shared_representation,bool):raise ValueError('shared_representation 必须为布尔值。')
    if algorithm not in (None, 'kmeans', 'agglomerative'):
        raise ValueError('未登记的社区算法。')
    if movie_id is not None:
        movie_id = _positive(movie_id, 'MovieID')
        if movie_id not in state['movie_index']:
            return {'status': 'unknown_id', 'reason': '电影不存在于训练期图谱。', 'movie_id': movie_id}
    if movie_id is not None and state['projection'][state['movie_index'][movie_id]].nnz == 0:
        return {'status': 'no_valid_connections', 'reason': '电影在训练期投影中没有有效连接，未分配社区。'}
    if community_id is not None and (isinstance(community_id, bool) or not isinstance(community_id, int) or community_id < 0):
        raise ValueError('社区编号必须为非负整数。')
    if community_id is not None and movie_id is not None:
        raise ValueError('目标电影与目标社区编号只能指定一个。')
    if movie_ids is not None and (not isinstance(movie_ids, list) or not 3 <= len(movie_ids) <= 500):
        raise ValueError('子图范围应为3到500个 MovieID。')
    scope_ids = sorted(set(_positive(value, 'MovieID') for value in (movie_ids or [])))
    if any(mid not in state['movie_index'] for mid in scope_ids):
        return {'status': 'unknown_id', 'reason': '子图含训练图谱外电影。'}
    genre = _genre(genre, state) if genre is not None else None
    k = report['configuration']['n_communities'] if n_communities is None else _positive(n_communities, '社区数', 20)
    if k < 2:
        raise ValueError('社区数至少为2。')
    def compute():
        indices = np.array([i for i, mid in enumerate(state['movie_ids'])
            if (not scope_ids or int(mid) in scope_ids) and (genre is None or genre in state['movies'][int(mid)]['genres'])], dtype=int)
        projection = state['projection'][indices][:, indices].tocsr()
        if projection.nnz == 0 or len(indices) <= k:
            return {'status': 'empty_projection', 'reason': '子图连接为空或电影数量不足以支持所选社区数。'}
        scoped = len(indices) != len(state['movie_ids'])
        limited = scoped or k != report['configuration']['n_communities'] or shared_representation
        local_index = {int(value): i for i, value in enumerate(indices)}
        results = []; partitions = {}
        for name in (('kmeans', 'agglomerative') if algorithm is None else (algorithm,)):
            view={'embedding':'svd','dimensions':32,'genre_weight':0.}
            features=None
            if 'community_views' in state:
                from .quality import community_features,community_quality,reference_partition_quality
                view=view if shared_representation else state['community_views'][name]
                features=(community_features(projection,state['movie_content'][indices],view) if scoped else
                          state['shared_community_features'] if shared_representation else state['community_features'][name])
            if limited:
                local_labels, metrics, _ = community_partition(projection, k, name,features)
                labels = np.full(len(state['movie_ids']), -1, dtype=int); labels[indices] = local_labels
                if 'community_views' in state:
                    metrics.update(community_quality(state,labels,[]))
                    reference=state['reference_projection'][indices][:,indices]
                    reference_features=(community_features(reference,state['movie_content'][indices],{'embedding':'svd','dimensions':32}) if scoped else state['reference_community_features'])
                    metrics.update(reference_partition_quality(graph_from_projection(reference),reference_features,local_labels))
                    metrics['evaluation_note']='This requested k/view/scope has no published held-out evaluation; only current training structure/semantic metrics are shown.'
            else:
                labels = state['community_labels'][name]; metrics = report['community']['algorithms'][name]['metrics']
            partitions[name] = labels
            target_group = int(labels[state['movie_index'][movie_id]]) if movie_id is not None else community_id
            if target_group == -1:
                return {'status': 'unknown_id', 'reason': '目标电影不在指定子图范围内。'}
            group_list = sorted(value for value in set(map(int, labels[indices])) if value >= 0)
            if target_group is not None:
                # An overview must not turn an absent target into a successful
                # query merely because other communities exist.
                if target_group not in group_list:
                    group_list = []
                elif not include_all_communities:
                    group_list = [target_group]
            summaries = []
            for group in group_list:
                members = np.flatnonzero(labels == group)
                local_members = [local_index[int(value)] for value in members]
                member_rows = projection[local_members]
                internal = member_rows[:, local_members]
                degrees = np.asarray((internal if 'community_views' in state else member_rows).sum(axis=1)).ravel()
                order = members[np.lexsort((state['movie_ids'][members], -degrees))]
                genre_counts = Counter(g for i in members for g in state['movies'][int(state['movie_ids'][i])]['genres'])
                possible_edges = len(members) * (len(members) - 1) // 2
                structure = {'internal_edges': int(internal.nnz // 2),
                             'density': float((internal.nnz // 2) / possible_edges) if possible_edges else 0.0,
                             'internal_weight': float(internal.sum() / 2),
                             'boundary_edges': int(member_rows.nnz - internal.nnz),
                             'scope': 'entire community within requested projection; not the displayed node sample',
                             'density_definition': 'internal undirected edges / (size * (size - 1) / 2); unweighted, no self-loops'}
                summaries.append({'community_id': group, 'size': len(members), 'top_genres': genre_counts.most_common(5),
                    'structure': structure,
                    'representative_movies': [{'movie_id': int(state['movie_ids'][i]), 'title': state['movies'][int(state['movie_ids'][i])]['title'],
                                              'metadata_unverified':bool(state['movies'][int(state['movie_ids'][i])].get('unverified_conflict',False))} for i in order[:8]],
                    'member_movie_ids': [int(state['movie_ids'][i]) for i in members],
                    'subgraph': _subgraph(state, order, labels, state['movie_index'].get(movie_id))})
            params = {'n_clusters':k,'view':view,'representation_mode':'shared_graph_svd32' if shared_representation else 'validation_selected' if 'community_views' in state else 'legacy_graph_svd32',
                      **({'random_state':42,'n_init':10} if name=='kmeans' else {'linkage':'ward'})}
            params['embedding_dimensions'] = metrics['embedding_dimensions']
            params['representative_order'] = 'internal community weighted degree' if 'community_views' in state else 'weighted degree within requested projection scope'
            results.append({'algorithm': name, 'tool_id': 'community.' + name, 'model_version': _model_version(manifest, name, {'k': k, 'movie_ids': scope_ids, 'genre': genre,'view':view,'shared_representation':shared_representation}),
                            'status': 'completed' if summaries else 'unknown_community', 'params': params,
                            'scope': {'movie_ids': scope_ids, 'genre': genre, 'nodes': len(indices),
                                      'full_graph_nodes': len(state['movie_ids']),
                                      'recomputed_on_induced_subgraph': scoped,
                                      'recomputed_for_parameters': limited and not scoped},
                            'metrics': metrics, 'communities': summaries,
                            'target_community_id': community_id,
                            'target_assignment': {'movie_id': movie_id, 'movie_title': state['movies'][movie_id]['title'],
                                                  'community_id': target_group} if movie_id else None})
        missing = all(item['status'] != 'completed' for item in results)
        comparison = None
        if len(partitions) == 2:
            first, second = partitions['kmeans'], partitions['agglomerative']
            active = (first >= 0) & (second >= 0)
            comparison = {'n_communities': k, 'compared_movies': int(active.sum()),
                          'between_algorithm_ari': float(adjusted_rand_score(first[active], second[active])),
                          'definition': 'adjusted-for-chance partition agreement; not a proportion of matching pairs',
                          'scope': 'same active movie set and current requested configuration; not repeated-run stability'}
        return {**_base(manifest, 'community'), 'status': 'unknown_community' if missing else 'completed',
                **({'reason': '所选算法内没有该社区编号。'} if missing else {}), 'results': results,
                'comparison_metrics': comparison,
                'interpretation': '社区编号在各算法内部有效；不同编号或相同编号都不能直接推出跨算法一致或稳定性。'}
    return _record(output, manifest, {'task': 'community', 'algorithm': algorithm, 'movie_id': movie_id,
        'community_id': community_id, 'movie_ids': scope_ids, 'genre': genre, 'n_communities': k,
        'include_all_communities': include_all_communities,'shared_representation':shared_representation}, compute)


def link_evaluation_context(algorithm, seed, alpha, defaults, evaluation):
    topic_algorithm=algorithm=='topic_pagerank'
    seed_type=('user' if 'user_id' in seed else 'movie' if 'movie_id' in seed else 'topic') if topic_algorithm else 'uniform'
    benchmark_alpha=defaults['topic_alpha' if topic_algorithm else 'global_alpha']
    alpha_matches=float(alpha)==float(benchmark_alpha)
    available=bool((evaluation or {}).get('test'))
    if not available:
        note='尚未登记发布方案的测试评价。'
    elif topic_algorithm:
        note=({'user':'当前用户种子未单独评测。','movie':'当前电影种子未单独评测。','topic':'六主题平均，不是本次榜单的单独成绩。'}[seed_type])
        if not alpha_matches:note+='当前alpha与发布方案不同。'
    else:
        note='未来高分用户数代理，不代表电影质量。' if alpha_matches else '当前alpha未单独评测；此成绩属于发布默认方案。'
    return {'scope':'published_model_benchmark','benchmark_available':available,
            'query_seed_type':seed_type,'benchmark_seed_type':'topic' if topic_algorithm else 'uniform',
            'benchmark_alpha':float(benchmark_alpha),'parameters_match':alpha_matches,
            'seed_type_matches':not topic_algorithm or seed_type=='topic',
            'current_query_evaluated':available and not topic_algorithm and alpha_matches,
            'benchmark_topics':[row['topic'] for row in (evaluation or {}).get('test',{}).get('topics',[])],
            'note':note}


@_safe_query
def links(output_dir, algorithm=None, limit=10, topic=None, user_id=None, movie_id=None, alpha=None):
    output, manifest, state, report = _load(output_dir)
    limit = _positive(limit, '返回数量', 100)
    if algorithm not in (None, 'pagerank', 'topic_pagerank'):
        raise ValueError('未登记的链接分析算法。')
    if alpha is not None and (isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not .5 <= alpha <= .95):
        raise ValueError('alpha 必须介于0.5和0.95。')
    if sum(value is not None for value in (topic, user_id, movie_id)) > 1:
        raise ValueError('主题、用户种子和电影种子只能指定一种。')
    if user_id is not None:
        user_id = _positive(user_id, 'UserID')
        if user_id not in state['known_user_ids']:
            return {'status': 'unknown_id', 'reason': '用户不在清洗数据中。'}
        if user_id not in state['user_index'] or not state['history_counts'][state['user_index'][user_id]]:
            return {'status': 'insufficient_history', 'reason': '用户没有训练期高分历史，无法生成跳转种子。'}
    if movie_id is not None:
        movie_id = _positive(movie_id, 'MovieID')
        if movie_id not in state['movie_index']:
            return {'status': 'unknown_id', 'reason': '电影不在训练期图谱中。'}
        if state['projection'][state['movie_index'][movie_id]].nnz == 0:
            return {'status': 'no_valid_connections', 'reason': '电影没有有效投影连接。'}
    topic = _genre(topic, state) if topic is not None else None
    def compute():
        personalization = np.zeros(len(state['movie_ids']))
        selected_topic = topic
        if user_id is not None:
            personalization = np.asarray(state['weighted'][state['user_index'][user_id]].toarray()).ravel()
            seed = {'user_id': user_id, 'policy': 'latest positive training history only'}
        elif movie_id is not None:
            personalization[state['movie_index'][movie_id]] = 1
            seed = {'movie_id': movie_id}
        else:
            selected_topic = topic or report['configuration']['default_topic']
            personalization = np.array([selected_topic in state['movies'][int(mid)]['genres'] for mid in state['movie_ids']], dtype=float)
            seed = {'topic': selected_topic, 'default_topic_used': topic is None}
        results = []
        defaults=state.get('link_defaults',{'global_alpha':.85,'topic_alpha':.85,'topic_seed_power':0.})
        seed_power=defaults.get('topic_seed_power',0.)
        personalization *= (state['positive_counts']+1.)**seed_power
        for name in (('pagerank', 'topic_pagerank') if algorithm is None else (algorithm,)):
            actual_alpha=float(alpha) if alpha is not None else defaults['global_alpha' if name=='pagerank' else 'topic_alpha']
            scores, metrics = pagerank(state['projection'], personalization if name == 'topic_pagerank' else None, alpha=actual_alpha)
            selected = ranked_indices(scores, state['movie_ids'], limit=limit)
            target = None
            if movie_id is not None:
                full = ranked_indices(scores, state['movie_ids'], limit=len(scores))
                target_index = state['movie_index'][movie_id]
                target = {'movie_id': movie_id, 'rank': int(np.flatnonzero(full == target_index)[0]) + 1, 'score': float(scores[target_index])}
            results.append({'algorithm': name, 'tool_id': 'link.' + name,
                'model_version': _model_version(manifest, name, {'alpha': actual_alpha, 'seed': seed if name == 'topic_pagerank' else 'uniform','seed_power':seed_power}),
                'params': {'alpha': actual_alpha,'alpha_source':'explicit common override' if alpha is not None else 'published selected default',
                           'seed_power':seed_power if name=='topic_pagerank' else 0.,
                           'seed': seed if name == 'topic_pagerank' else 'uniform global; request seed does not personalize this algorithm'},
                'metrics': metrics, 'target_movie': target,
                'published_default_evaluation':report['link_analysis'][name].get('evaluation'),
                'evaluation_matches_current_alpha':actual_alpha==defaults['global_alpha' if name=='pagerank' else 'topic_alpha'],
                'evaluation_context':link_evaluation_context(name,seed,actual_alpha,defaults,report['link_analysis'][name].get('evaluation')),
                'ranking': [{'rank': rank, 'movie_id': int(state['movie_ids'][i]),
                            'title': state['movies'][int(state['movie_ids'][i])]['title'], 'score': float(scores[i]),
                            'metadata_unverified':bool(state['movies'][int(state['movie_ids'][i])].get('unverified_conflict',False))}
                           for rank, i in enumerate(selected, 1)]})
        return {**_base(manifest, 'link_analysis'), 'results': results,
                'interpretation': '节点重要性是指定电影投影和跳转分布下的随机游走稳态分数，不是电影质量或用户喜好。'}
    return _record(output, manifest, {'task': 'link_analysis', 'algorithm': algorithm, 'limit': limit,
        'topic': topic, 'user_id': user_id, 'movie_id': movie_id, 'alpha': float(alpha) if alpha is not None else None}, compute)


@_safe_query
def inspect_graph(output_dir, entity_id=None, limit=45, relation_id=None, view=None,
                  node_limit=65, min_rating=1, relation_types=None, hops=2,
                  search='', entity_type=None, search_limit=12, include_unresolved=False):
    output, manifest, state, report = _load(output_dir)
    if view == 'browse':
        return {**_base(manifest,'knowledge_graph'),**browse_graph(output/'knowledge.sqlite3',entity_id,node_limit,min_rating,relation_types,hops,include_unresolved)}
    if view == 'search':
        if entity_type=='genre':search=GENRE_ALIASES.get(search,search)
        if entity_type=='user_group' and isinstance(search,str):
            search=search.lower().replace('ward','agglomerative').replace('用户群',' 群 ')
            search=' '.join(search.split())
        return {**_base(manifest,'knowledge_graph'),**search_entities(output/'knowledge.sqlite3',search,entity_type,search_limit,resolved_search_ids(output,search,entity_type))}
    if view is not None:raise ValueError('未登记的图谱视图。')
    limit = _positive(limit, '节点数量', 100)
    if relation_id is not None:
        if entity_id is not None:raise ValueError('一次只能定位实体或关系之一。')
        return {**_base(manifest,'knowledge_graph'),**graph_relation(output/'knowledge.sqlite3',relation_id)}
    if entity_id is not None:
        detail = graph_node(output / 'knowledge.sqlite3', entity_id, limit)
        return {**_base(manifest, 'knowledge_graph'), **detail}
    with open_graph(output / 'knowledge.sqlite3') as db:
        users = [f'user:{int(uid)}' for uid in state['user_ids'][:3]]
        rows = []
        for uid in users:
            rows.extend(dict(row) for row in db.execute("SELECT * FROM relations WHERE source=? AND type='rated' ORDER BY rating DESC,timestamp DESC LIMIT 8", (uid,)))
        movies = list(dict.fromkeys(row['target'] for row in rows))[:max(1, limit // 2)]
        rows = [row for row in rows if row['target'] in movies]
        for mid in movies:
            rows.extend(dict(row) for row in db.execute("SELECT * FROM relations WHERE source=? AND type='has_genre'", (mid,)))
        ids = list(dict.fromkeys(value for row in rows for value in (row['source'], row['target'])))[:limit]
        allowed = set(ids); nodes = []
        for eid in ids:
            row = db.execute('SELECT id,type,label,provenance_id,training_cutoff,graph_version FROM entities WHERE id=?', (eid,)).fetchone()
            nodes.append(dict(row))
        edges = [row for row in rows if row['source'] in allowed and row['target'] in allowed]
    return {**_base(manifest, 'knowledge_graph'), 'report': report,
            'visualization': {'nodes': nodes, 'edges': edges, 'sample_scope': 'bounded actual training relations; not the complete graph'},
            'node_detail_hint': 'Select a node to read attributes, provenance and incident relation records.'}


def execute_graph_tool(tool_id, output_dir, **arguments):
    if tool_id not in GRAPH_TOOLS:
        return {'status': 'invalid_request', 'reason': '未登记图算法工具。'}
    family, algorithm = GRAPH_TOOLS[tool_id]
    function = {'recommendation': recommend, 'community': communities, 'link_analysis': links}[family]
    return function(output_dir, algorithm=algorithm, **arguments)
