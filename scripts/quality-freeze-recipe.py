"""Freeze a validation-selected recipe before any new real test-period evaluation."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import joblib,numpy as np
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import film_projection,community_partition,graph_from_projection
from movielens_agent.graph.quality import (similarity_matrix,community_features,community_quality,period_targets,reference_partition_quality)


def main():
    raw=ROOT/'runs/iteration3-quality-20261201'
    if (raw/'final-publication.json').exists():
        raise SystemExit('最终测试已发布；禁止覆盖本实验冻结方案。新搜索请使用独立实验目录。')
    p=ROOT/'runs/iteration3/3a8def13083c';s=joblib.load(p/'models.joblib')
    manifest=json.loads((p/'manifest.json').read_text());data=load_dataset(manifest['source']['source_dir']);roster,_=period_targets(s,data,'validation')
    first=json.loads((raw/'recommendation-validation.json').read_text());refined=json.loads((raw/'recommendation-refinement.json').read_text())
    graphs=json.loads((raw/'graph-validation.json').read_text());communities=json.loads((raw/'community-refinement.json').read_text());baseline=communities['baseline']
    protocol={'phase':'final validation selection','test_period_used':False,
        'item':'within 1% of best validation NDCG, require P/R, genre ILD, catalog coverage no worse than baseline and cross-user Jaccard no higher; then choose maximum NDCG',
        'community':'same activity-weighted cosine/top20 projection and common k=6; choose per-algorithm views. KMeans final local view check: d20/28/32 and genre .025/.05/.075 plus existing d24/.05. Require validation log-lift and genre JS nondecreasing, reference modularity within .01; maximize minimum relative behavior/semantic gain. Ward: existing eligible view with best same two gains and reference Q within .03.',
        'link':'same projection; choose global alpha by validation future-attention NDCG; topic alpha and seed power by masked-topic validation NDCG. Explicit alpha requests remain a controlled common-alpha comparison.'}
    (raw/'final-selection-protocol.json').write_text(json.dumps(protocol,indent=2))
    content=refined['selection']['content']
    items=first['item_candidates']+refined['item'];best=max(x['validation']['ndcg_at_10'] for x in items);b=first['baseline']['item_item']
    eligible=[r for r in items if r['validation']['ndcg_at_10']>=.99*best and all(r['validation'][k]>=b[k] for k in ('precision_at_10','recall_at_10','genre_intra_list_diversity','catalog_coverage_at_10')) and r['validation']['mean_cross_user_jaccard_at_10']<=b['mean_cross_user_jaccard_at_10']]
    item=max(eligible,key=lambda r:r['validation']['ndcg_at_10'])
    projection_cfg={'activity_power':.5,'shrinkage':10.,'minimum_common':2,'neighbors':20}
    projection=film_projection(similarity_matrix(s,.5,10.,2),20)
    reference=graph_from_projection(s['projection']);ref_features=community_features(s['projection'],s['movie_content'],{'embedding':'svd','dimensions':32})
    krows=[]
    for dimensions,weight in [(24,.05)]+[(d,w) for d in (20,28,32) for w in (.025,.05,.075)]:
        view={'embedding':'svd','dimensions':dimensions,'genre_weight':weight};features=community_features(projection,s['movie_content'],view)
        labels,metrics,_=community_partition(projection,6,'kmeans',features)
        row={'view':view,'metrics':{**metrics,**community_quality(s,labels,roster),**reference_partition_quality(reference,ref_features,labels)}}
        krows.append(row);print('final KMeans view',view,flush=True)
    def gains(m,a):
        b=baseline[a]
        return [(m['validation_community_log_lift']-b['validation_community_log_lift'])/(abs(b['validation_community_log_lift'])+.05),
                (m['community_genre_js_distance_mean']-b['community_genre_js_distance_mean'])/b['community_genre_js_distance_mean']]
    kval=[r for r in krows if min(gains(r['metrics'],'kmeans'))>=0 and r['metrics']['reference_modularity']>=baseline['kmeans']['reference_modularity']-.01]
    kmeans=max(kval,key=lambda r:(min(gains(r['metrics'],'kmeans')),sum(gains(r['metrics'],'kmeans'))))
    wardrows=[r for r in communities['candidates'] if r['projection']['activity_power']==.5 and r['projection']['neighbors']==20 and r['n_communities']==6]
    wardvalid=[r for r in wardrows if min(gains(r['algorithms']['agglomerative'],'agglomerative'))>=0 and r['algorithms']['agglomerative']['reference_modularity']>=baseline['agglomerative']['reference_modularity']-.03]
    ward=max(wardvalid,key=lambda r:(min(gains(r['algorithms']['agglomerative'],'agglomerative')),sum(gains(r['algorithms']['agglomerative'],'agglomerative'))))
    linkrows=next(g for g in graphs['graphs'] if g['projection']==projection_cfg)['links']
    global_link=max(linkrows,key=lambda r:r['global']['future_positive_exposure_ndcg_at_20'])
    topic_link=max(linkrows,key=lambda r:r['topic']['macro_ndcg_at_20'])
    recipe={'version':'ml1m-quality-v1','selected_for_clean_data_version':manifest['source']['clean_data_version'],
        'training_cutoff':data.t1,'validation_cutoff':data.t2,'selection_period':'validation',
        'content':{'params':content['params'],'display_name':'内容主导混合推荐','validation':content['validation'],
            'definition':'IDF genre content cosine + explicit training-support calibration, with genre MMR reranking; not pure content-only recommendation'},
        'item':{'params':item['params'],'display_name':'Item-Item协同过滤','validation':item['validation']},
        'projection':projection_cfg,'n_communities':6,
        'community':{'kmeans':{'view':kmeans['view'],'validation':kmeans['metrics']},
                     'agglomerative':{'view':ward['view'],'validation':ward['algorithms']['agglomerative']}},
        'link':{'global_alpha':global_link['alpha'],'topic_alpha':topic_link['alpha'],
                'topic_seed_power':topic_link['topic_seed_power'],'global_validation':global_link['global'],'topic_validation':topic_link['topic']},
        'default_topic':'Sci-Fi','baseline_graph_task_id':p.name,
        'selection_tradeoffs':['Each graph algorithm uses the same behavioral projection; community views and PageRank alpha values are independently selected and explicitly reported.',
            'Original-space silhouette is retained as a fixed-reference check; semantic separation, later-behavior lift and geometry need not improve together.',
            'Support calibration improves content ranking but reduces novelty; both pure metadata and old genre-only controls remain in the experiment report.'],
        'evidence_sha256':{name:hashlib.sha256((raw/name).read_bytes()).hexdigest() for name in ['recommendation-validation.json','recommendation-refinement.json','graph-validation.json','graph-refinement.json','community-refinement.json','final-selection-protocol.json']}}
    (raw/'final-kmeans-validation.json').write_text(json.dumps(krows,ensure_ascii=False,indent=2))
    payload=json.dumps(recipe,ensure_ascii=False,indent=2,allow_nan=False)
    (raw/'frozen-recipe.json').write_text(payload)
    (ROOT/'movielens_agent/graph/quality_recipe.json').write_text(payload)
    (raw/'frozen-recipe.sha256').write_text(hashlib.sha256(payload.encode()).hexdigest()+'\n')
    print(json.dumps({'content':recipe['content']['params'],'item':recipe['item']['params'],'community':{a:r['view'] for a,r in recipe['community'].items()},'link':{k:recipe['link'][k] for k in ['global_alpha','topic_alpha','topic_seed_power']},'frozen_sha256':hashlib.sha256(payload.encode()).hexdigest()},ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
