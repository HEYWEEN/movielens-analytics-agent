"""Audit a frozen publication and export its measured six-algorithm comparison.

This never chooses parameters: the recipe is hashed before the final test run.
Paired bootstrap intervals describe test-user uncertainty, not independence
from validation search or evidence of online/human acceptance.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import joblib
import numpy as np
from scipy.stats import spearmanr
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import scores_for,ranked_indices,ranking_metrics
from movielens_agent.graph.pipeline import verify_graph_manifest
from movielens_agent.graph.quality import period_targets,exposure_quality,global_exposure_targets


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph',type=Path,required=True)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    manifest=verify_graph_manifest(args.graph);baseline_manifest=verify_graph_manifest(args.baseline)
    assert manifest['graph_version']==baseline_manifest['graph_version']
    r=json.loads((args.graph/'report.json').read_text());old=r['quality_comparison']
    frozen=(args.output.parent/'frozen-recipe.json').read_bytes()
    assert hashlib.sha256(frozen).hexdigest()==r['quality_recipe']['sha256']
    assert frozen==(ROOT/'movielens_agent/graph/quality_recipe.json').read_bytes()
    state=joblib.load(args.graph/'models.joblib');baseline=joblib.load(args.baseline/'models.joblib')
    data=load_dataset(manifest['source']['source_dir']);roster,_=period_targets(state,data,'test')
    result={'status':'verified','graph_task_id':args.graph.name,'graph_version':manifest['graph_version'],
        'projection_version':manifest['projection_version'],'recipe':r['quality_recipe'],
        'recommendation':{},'community':{},'link':{},'recommended_demo':r['recommended_demo']}
    rng=np.random.default_rng(42);samples=rng.integers(0,len(roster),size=(5000,len(roster)))
    for algorithm in ('content','item_item'):
        paired=[]
        for uid,ui,relevant in roster:
            pair={'user_id':uid}
            for name,model in (('before',baseline),('after',state)):
                assert int(model['user_ids'][ui])==uid
                scores=scores_for(model,algorithm,ui)
                selected=ranked_indices(scores,model['movie_ids'],model['seen'][ui].indices,10)
                pair[name]=ranking_metrics(selected,relevant)
            paired.append(pair)
        intervals={}
        for key in ('precision_at_10','recall_at_10','ndcg_at_10'):
            differences=np.array([p['after'][key]-p['before'][key] for p in paired])
            means=differences[samples].mean(axis=1)
            intervals[key]={'mean_delta':float(differences.mean()),'paired_bootstrap_95_percentile_interval':np.quantile(means,[.025,.975]).tolist()}
            assert abs(np.mean([p['after'][key] for p in paired])-r['recommendation']['algorithms'][algorithm]['test'][key])<1e-10
            assert abs(np.mean([p['before'][key] for p in paired])-old['recommendation'][algorithm]['test'][key])<1e-10
        result['recommendation'][algorithm]={'display_name':r['recommendation']['algorithms'][algorithm]['display_name'],
            'params':r['recommendation']['algorithms'][algorithm]['params'],
            'before':old['recommendation'][algorithm],
            'after':{p:r['recommendation']['algorithms'][algorithm][p] for p in ('validation','test')},
            'test_paired_user_uncertainty':intervals,
            'uncertainty_scope':'5000 paired user bootstrap draws, RNG42; finite temporal test cohort, not an online effect; no correction for validation search',
            'paired_test_users':paired}
    for algorithm in ('kmeans','agglomerative'):
        result['community'][algorithm]={'before':old['community'][algorithm],
            'after':r['community']['algorithms'][algorithm]}
    result['community']['between_algorithm_ari']=r['community']['between_algorithm_ari']
    links=json.loads((args.graph/'links.json').read_text())
    global_scores=np.array(links['pagerank']['scores']);projection=state['projection']
    connected=np.diff(projection.indptr)>0
    degree=np.asarray(projection.sum(axis=1)).ravel()
    result['link']['pagerank']={'before':old['link']['pagerank'],'after':r['link_analysis']['pagerank'],
        'weighted_degree_spearman':float(spearmanr(global_scores[connected],degree[connected]).statistic),
        'training_popularity_spearman':float(spearmanr(global_scores[connected],state['positive_counts'][connected]).statistic)}
    result['link']['pagerank']['simple_baselines']={name:{period:exposure_quality(scores,state['movie_ids'],global_exposure_targets(state,data,period))
        for period in ('validation','test')} for name,scores in (('weighted_degree',degree),('training_popularity',state['positive_counts']))}
    result['link']['topic_pagerank']={'before':old['link']['topic_pagerank'],'after':r['link_analysis']['topic_pagerank']}
    result['limitations']=[
        'Content is a hybrid: support calibration drives much of the accuracy gain; novelty decreases.',
        'ItemItem gains are small, and test genre diversity decreases slightly.',
        'Communities have no true labels. Genre JS is auxiliary and partly input-related; fixed-reference silhouette decreases. Ward test behavior lift remains negative.',
        'Global PageRank future attention and topic hidden-label retrieval use different relevance definitions; neither is film quality or individual preference.',
        'Demo users were selected only from validation data and are explicitly selected examples.',
        'Only the final frozen recipe is evaluated on test; this report never retunes from test scores.']
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({'status':result['status'],'task':args.graph.name,
        'recommendation_uncertainty':{a:v['test_paired_user_uncertainty'] for a,v in result['recommendation'].items()}},ensure_ascii=False,indent=2))


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
