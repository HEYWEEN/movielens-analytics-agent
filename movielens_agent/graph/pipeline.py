"""Atomic iteration-three publication and recursive dependency verification."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from scipy import sparse
from threadpoolctl import threadpool_limits

from analysis_pipeline import verify_analysis_manifest
from movielens_agent.storage.artifacts import file_sha256
from .algorithms import (film_projection, fit_communities, fit_recommenders, graph_matrices,
                         movie_similarities, pagerank)
from .knowledge import build_graph, json_text, open_graph, read_json, verified_inputs
from .quality import (load_recipe,similarity_matrix,fit_quality_recommenders,fit_quality_communities,
                      global_exposure_targets,exposure_quality,topic_probe_quality,baseline_comparison,choose_demo_cases)

GRAPH_ARTIFACTS = ('knowledge.sqlite3', 'models.joblib', 'projection.npz', 'report.json',
                   'communities.json', 'links.json')
GRAPH_TOOLS = {'recommendation.content': ('recommendation', 'content'),
               'recommendation.item_item': ('recommendation', 'item_item'),
               'community.kmeans': ('community', 'kmeans'),
               'community.agglomerative': ('community', 'agglomerative'),
               'link.pagerank': ('link_analysis', 'pagerank'),
               'link.topic_pagerank': ('link_analysis', 'topic_pagerank')}


def normalize_graph_config(config=None):
    config = dict(config or {})
    mode=config.get('quality_recipe','quality-v1')
    if mode not in ('legacy','quality-v1'):raise ValueError('未知图算法方案。')
    recipe,_=load_recipe()
    defaults = {'n_communities': recipe['n_communities'] if mode!='legacy' else 8,
                'projection_neighbors': recipe['projection']['neighbors'] if mode!='legacy' else 12,
                'min_common_users': 2, 'quality_recipe':mode,
                'item_neighbor_options': [recipe['item']['params']['neighbors']] if mode!='legacy' else [20,40],
                'default_topic': recipe['default_topic'] if mode!='legacy' else 'Drama',
                'global_alpha':recipe['link']['global_alpha'] if mode!='legacy' else .85,
                'topic_alpha':recipe['link']['topic_alpha'] if mode!='legacy' else .85,
                'topic_seed_power':recipe['link']['topic_seed_power'] if mode!='legacy' else 0.}
    if set(config) - set(defaults):
        raise ValueError('图谱配置含未支持参数。')
    result = defaults | config
    for key, low, high in [('n_communities', 2, 20), ('projection_neighbors', 2, 50), ('min_common_users', 1, 20)]:
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f'{key} 必须为 {low} 到 {high} 的整数。')
    choices = result['item_neighbor_options']
    if (not isinstance(choices, list) or not 1 <= len(choices) <= 4 or
        any(isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 100 for k in choices)):
        raise ValueError('item_neighbor_options 必须为 1 到 100 的整数列表，最多四项。')
    result['item_neighbor_options'] = sorted(set(choices))
    if not isinstance(result['default_topic'], str) or not result['default_topic']:
        raise ValueError('默认主题不能为空。')
    for key in ('global_alpha','topic_alpha'):
        if isinstance(result[key],bool) or not isinstance(result[key],(int,float)) or not .5<=result[key]<=.95:raise ValueError(key+' 必须介于0.5和0.95。')
    if isinstance(result['topic_seed_power'],bool) or not isinstance(result['topic_seed_power'],(int,float)) or not -.5<=result['topic_seed_power']<=.5:raise ValueError('topic_seed_power 必须介于-0.5和0.5。')
    return result


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def run_graph(analysis_dir, output_dir, config=None, on_progress=None):
    config = normalize_graph_config(config)
    output_dir = Path(output_dir).resolve()
    if output_dir.exists():
        raise FileExistsError('图任务目录已存在，请使用新任务 ID。')
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    def progress(stage, message):
        if on_progress:
            on_progress(stage, message)
    progress('verify_upstream', '正在核验前两轮清单、分类模型、画像、坐标和时间边界')
    inputs = verified_inputs(analysis_dir)
    data = inputs['data']; graph_version = inputs['graph_version']
    analysis_dir = inputs['analysis_dir']
    recipe,recipe_sha256=load_recipe()
    optimized=config['quality_recipe']!='legacy'
    source = {'analysis_dir': str(analysis_dir), 'analysis_task_id': analysis_dir.name,
              'analysis_version': inputs['analysis_report']['analysis_version'],
              'analysis_manifest_sha256': file_sha256(analysis_dir / 'manifest.json'),
              **inputs['analysis_manifest']['source']}
    with tempfile.TemporaryDirectory(prefix='.graph-staging-', dir=output_dir.parent) as directory, threadpool_limits(limits=2):
        staging = Path(directory) / 'published'; staging.mkdir()
        progress('build_graph', '正在构建带来源的训练期用户、电影、类型和派生关系')
        audit = build_graph(staging / 'knowledge.sqlite3', inputs)
        progress('project', '图谱已校验，正在从关系库生成训练期矩阵和电影投影')
        state = graph_matrices(staging / 'knowledge.sqlite3')
        similarities = (similarity_matrix(state,recipe['projection']['activity_power'],recipe['projection']['shrinkage'],config['min_common_users'])
                        if optimized else movie_similarities(state['binary'], config['min_common_users']))
        projection = film_projection(similarities, config['projection_neighbors'])
        if projection.nnz == 0:
            raise ValueError('训练图没有有效电影连接，不能执行上层任务。')
        projection_version = hashlib.sha256(json_text({'graph_version': graph_version,
            'projection_neighbors': config['projection_neighbors'],
            'min_common_users': config['min_common_users'], 'cosine_shrinkage': recipe['projection']['shrinkage'] if optimized else 10,
            'activity_power':recipe['projection']['activity_power'] if optimized else 0.,
            'projection_schema':'training-co-like-cosine-v2',
            'definition': 'symmetric maximum of per-movie top-k shrunk co-like cosine edges'}).encode()).hexdigest()[:20]
        progress('recommendation', '正在比较内容推荐与 Item-Item；验证选参数，测试仅作最终评价')
        # Static relation matrices and content profiles are already frozen.
        recommendations = (fit_quality_recommenders(state,data,staging/'knowledge.sqlite3',recipe,config['item_neighbor_options'])
                           if optimized else fit_recommenders(state, similarities, data, config['item_neighbor_options'], config['min_common_users']))
        progress('community', '正在同一电影投影上执行 KMeans 与凝聚层次社区发现')
        labels, communities = (fit_quality_communities(state,projection,config['n_communities'],recipe,data)
                               if optimized else fit_communities(projection, config['n_communities']))
        progress('link_analysis', '正在执行 PageRank 与主题 PageRank 并核对收敛')
        if config['default_topic'] not in state['genres']:
            raise ValueError('默认主题不存在于训练期图谱。')
        topic = np.array([config['default_topic'] in state['movies'][int(mid)]['genres'] for mid in state['movie_ids']], dtype=float)
        topic *= (state['positive_counts']+1.)**config['topic_seed_power']
        global_scores, global_metrics = pagerank(projection,alpha=config['global_alpha'])
        topic_scores, topic_metrics = pagerank(projection, topic,alpha=config['topic_alpha'])
        links = {'pagerank': {'scores': global_scores.tolist(), 'metrics': global_metrics,
                             'params': {'alpha': config['global_alpha'], 'teleportation': 'uniform'}},
                 'topic_pagerank': {'scores': topic_scores.tolist(), 'metrics': topic_metrics,
                                   'params': {'alpha': config['topic_alpha'], 'topic': config['default_topic'],
                                              'seed_power':config['topic_seed_power'],
                                              'teleportation': 'training genre mask times (positive_count+1)^seed_power'}}}
        if optimized:
            links['pagerank']['evaluation']={period:exposure_quality(global_scores,state['movie_ids'],global_exposure_targets(state,data,period)) for period in ('validation','test')}
            links['pagerank']['evaluation']['scope']='future attention proxy from held-out ratings, not film quality or individual recommendation accuracy'
            links['topic_pagerank']['evaluation']={period:topic_probe_quality(projection,state,config['topic_alpha'],config['topic_seed_power'],period) for period in ('validation','test')}
            links['topic_pagerank']['evaluation']['scope']='disjoint hidden-topic movie probes on the training graph; probe genres excluded from teleport seeds; distinct from temporal rating test'
        state['link_defaults']={'global_alpha':config['global_alpha'],'topic_alpha':config['topic_alpha'],'topic_seed_power':config['topic_seed_power']}
        state.update({'projection': projection, 'community_labels': labels,
                      'known_user_ids': set(data.users), 'known_movie_ids': set(data.movies),
                      'graph_version': graph_version, 'projection_version': projection_version,
                      'link_scores': {'pagerank': global_scores, 'topic_pagerank': topic_scores}})
        comparison=baseline_comparison(state,data) if optimized else None
        demo=choose_demo_cases(state,data) if optimized else None
        if demo:demo['defaults']['communities']=config['n_communities']
        community_artifact = {name: {'labels': values.tolist(), **communities['algorithms'][name]}
                              for name, values in labels.items()}
        state['recommendation_report'] = recommendations
        joblib.dump(state, staging / 'models.joblib', compress=3)
        sparse.save_npz(staging / 'projection.npz', projection)
        write_json(staging / 'communities.json', community_artifact)
        write_json(staging / 'links.json', links)
        quality = read_json(data.source_dir / 'report.json')
        report = {'status': 'completed', 'task': 'knowledge_graph', 'graph_task_id': output_dir.name,
                  'graph_version': graph_version, 'projection_version': projection_version,
                  'created_at_utc': datetime.now(timezone.utc).isoformat(), 'configuration': config,
                  'source': source, 'T1': data.t1, 'T2': data.t2,
                  'source_quality': {'scope': 'upstream quality summary only; not a graph relation or model feature',
                      'before_scores': quality.get('raw', {}).get('scores'),
                      'after_scores': quality.get('clean', {}).get('scores'),
                      'unresolved_conflicts': quality.get('unresolved_ties'),
                      'disposition': quality.get('disposition')},
                  'validation': audit, 'recommendation': recommendations, 'community': communities,
                  'quality_comparison':comparison,'recommended_demo':demo,
                  'link_analysis': {key: {k: v for k, v in value.items() if k != 'scores'} for key, value in links.items()},
                  'projection': {'version': projection_version, 'nodes': len(state['movie_ids']),
                      'undirected_edges': int(projection.nnz // 2), 'weight': 'activity-weighted training co-like cosine times support/(support+shrinkage)' if optimized else 'cosine of training co-like users times support/(support+10)',
                      'top_neighbors': config['projection_neighbors'], 'minimum_common_users': config['min_common_users'],
                      'activity_power':recipe['projection']['activity_power'] if optimized else 0.,
                      'cosine_shrinkage':recipe['projection']['shrinkage'] if optimized else 10.,
                      'construction': 'only SQL training relations from the verified knowledge graph; no held-out edges',
                      'cf_projection': 'Latest training positive matrix; separately recorded recommendation neighbor recipe, never validation/test input edges'},
                  'quality_recipe': {'version':recipe['version'],'sha256':recipe_sha256,'selection_period':'validation',
                      'selected_for_clean_data_version':recipe['selected_for_clean_data_version'],
                      'same_source_as_selection':recipe['selected_for_clean_data_version']==data.source_manifest.get('clean_data_version'),
                      'content_definition':recipe['content']['definition'],'tradeoffs':recipe['selection_tradeoffs']} if optimized else None,
                  'registered_tools': list(GRAPH_TOOLS),
                  'limitations': ['静态电影和用户属性没有逐属性生效时间；只纳入训练期出现实体，按提供快照使用，不能证明历史属性已正确。',
                      '用户自填属性与同频冲突未经现实事实核验，清洗格式正确不代表内容真实。',
                      '画像、用户群体和坐标是迭代二算法派生结果；社区编号在各自算法内部有效。',
                      '离线推荐只评价有足够训练历史且存在可评价新电影的用户，排除统计同时报告，不能冒充线上效果。',
                      'PageRank 是指定投影和跳转分布的节点重要性，不是电影质量或用户喜好。',
                      '图社区仅为一次参数配置下的结构划分，不证明用户或电影类型稳定。'],
                  'interpretation_contract': {'T1': '训练截止', 'T2': '验证截止，测试在其后',
                      'cluster_ids': 'algorithm-local', 'facts_vs_derived': 'explicit provenance kind'}}
        write_json(staging / 'report.json', report)
        manifest = {'tool_id': 'knowledge.iteration3', 'schema_version': 1, 'status': 'completed',
                    'graph_task_id': output_dir.name, 'graph_version': graph_version,
                    'projection_version': projection_version, 'source': source,
                    'configuration': config, 'artifacts': [{'name': name, 'bytes': (staging / name).stat().st_size,
                    'sha256': file_sha256(staging / name)} for name in GRAPH_ARTIFACTS]}
        write_json(staging / 'manifest.json', manifest)
        progress('publish', '正在原子发布图谱、六算法结果和版本清单')
        # Verification occurs before publication; the directory name is checked
        # only after moving the otherwise identical complete artifact set.
        verify_graph_manifest(staging, require_directory_id=False)
        staging.rename(output_dir)
    return report


def verify_graph_manifest(output_dir, require_directory_id=True):
    output_dir = Path(output_dir)
    manifest = read_json(output_dir / 'manifest.json')
    if manifest.get('tool_id') != 'knowledge.iteration3' or manifest.get('status') != 'completed':
        raise ValueError('图谱尚未构建或清单类型不正确。')
    if require_directory_id and manifest.get('graph_task_id') != output_dir.name:
        raise ValueError('图任务 ID 与产物目录不一致。')
    names = [item.get('name') for item in manifest.get('artifacts', [])]
    if set(names) != set(GRAPH_ARTIFACTS) or len(names) != len(set(names)):
        raise ValueError('图谱清单文件不完整。')
    for item in manifest['artifacts']:
        path = output_dir / item['name']
        if not path.is_file() or path.stat().st_size != item['bytes'] or file_sha256(path) != item['sha256']:
            raise ValueError('图谱产物摘要不匹配：' + item['name'])
    report = read_json(output_dir / 'report.json')
    for key in ('graph_task_id', 'graph_version', 'projection_version', 'configuration', 'source', 'status'):
        if report.get(key) != manifest.get(key):
            raise ValueError('图谱报告与清单不一致：' + key)
    if report.get('validation', {}).get('status') != 'verified':
        raise ValueError('图谱校验未通过。')
    source = manifest['source']; upstream = Path(source['analysis_dir'])
    if file_sha256(upstream / 'manifest.json') != source['analysis_manifest_sha256']:
        raise ValueError('迭代二源清单已变化。')
    analysis = verify_analysis_manifest(upstream)
    if analysis['analysis_version'] != source['analysis_version'] or analysis['source']['task_id'] != source['task_id']:
        raise ValueError('图谱与迭代二或迭代一来源不一致。')
    for key in ('task_id', 'raw_data_version', 'clean_data_version', 'rule_version', 'score_config_version', 'T1', 'T2', 'source_manifest_sha256'):
        if source.get(key) != analysis['source'].get(key):
            raise ValueError('图谱来源字段与迭代二不一致：' + key)
    if report['T1'] != source['T1'] or report['T2'] != source['T2']:
        raise ValueError('图谱时间边界与上游不一致。')
    with open_graph(output_dir / 'knowledge.sqlite3') as db:
        metadata = {row['key']: json.loads(row['value']) for row in db.execute('SELECT * FROM metadata')}
        if metadata['graph_version'] != manifest['graph_version'] or metadata['T1'] != report['T1'] or metadata['T2'] != report['T2']:
            raise ValueError('关系库与清单的版本或时间边界不一致。')
    return manifest
