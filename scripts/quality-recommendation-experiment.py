"""Validation-only searches for transparent content and Item-Item variants."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import joblib
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import scores_for,top_neighbors
from movielens_agent.graph.pipeline import verify_graph_manifest
from movielens_agent.graph.quality import (training_signals,metadata_blocks,content_model,content_scores,
    similarity_matrix,histories,item_scores,period_targets,evaluate_scores)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    manifest=verify_graph_manifest(args.graph)
    state=joblib.load(args.graph/'models.joblib');data=load_dataset(manifest['source']['source_dir'])
    roster,scope=period_targets(state,data,'validation')
    signals=training_signals(args.graph/'knowledge.sqlite3',state,data.t1);blocks=metadata_blocks(state)
    result={'status':'running','selection_period':'validation','scope':scope,'graph_version':manifest['graph_version'],
            'baseline':{},'content_candidates':[],'item_candidates':[],'selection':{}}
    def save():args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    for name in ('content','item_item','popularity_baseline'):
        result['baseline'][name]=evaluate_scores(state,roster,lambda ui:scores_for(state,name,ui))
    old=json.loads((args.graph/'report.json').read_text())
    for name,metrics in result['baseline'].items():
        assert abs(metrics['ndcg_at_10']-old['recommendation']['algorithms'][name]['validation']['ndcg_at_10'])<1e-10
    save();print('baseline', {k:round(v['ndcg_at_10'],5) for k,v in result['baseline'].items()},flush=True)
    for idf in (False,True):
        for year,title in ((0,0),(.2,0),(.2,.2),(.1,.4),(.5,.1)):
            for negative in (0,.35):
                base={'genre_idf':idf,'year_weight':year,'title_weight':title,'negative_weight':negative,'half_life_days':0}
                model=content_model(state,signals,blocks,base)
                for prior in (0,.05,.15):
                    config={**base,'support_prior':prior};model['params']=config
                    started=time.perf_counter();metrics=evaluate_scores(state,roster,lambda ui:content_scores(model,blocks,ui))
                    row={'params':config,'validation':metrics,'evaluation_seconds':time.perf_counter()-started}
                    result['content_candidates'].append(row)
                save()
                print('content',len(result['content_candidates']),'best',round(max(x['validation']['ndcg_at_10'] for x in result['content_candidates']),5),flush=True)
    shortlist=sorted(result['content_candidates'],key=lambda x:x['validation']['ndcg_at_10'],reverse=True)[:3]
    for row in shortlist:
        for half_life in (180,730):
            config={**row['params'],'half_life_days':half_life};model=content_model(state,signals,blocks,config)
            metrics=evaluate_scores(state,roster,lambda ui:content_scores(model,blocks,ui))
            result['content_candidates'].append({'params':config,'validation':metrics})
            save()
    positive,negative=histories(state,signals)
    for activity in (0.,.5,1.):
        for shrink in (5.,10.,30.):
            similarity=similarity_matrix(state,activity,shrink)
            for neighbors in (20,40,80):
                matrix=top_neighbors(similarity,neighbors)
                for power in (0.,.3):
                    config={'activity_power':activity,'shrinkage':shrink,'minimum_common':2,'neighbors':neighbors,
                            'normalization_power':power,'negative_weight':0.,'half_life_days':0}
                    model={'neighbors':matrix,'positive':positive,'negative':negative,'binary':state['binary'],'params':config}
                    metrics=evaluate_scores(state,roster,lambda ui:item_scores(model,ui))
                    result['item_candidates'].append({'params':config,'validation':metrics})
            save();print('item',len(result['item_candidates']),'best',round(max(x['validation']['ndcg_at_10'] for x in result['item_candidates']),5),flush=True)
    shortlist=sorted(result['item_candidates'],key=lambda x:x['validation']['ndcg_at_10'],reverse=True)[:3]
    for row in shortlist:
        cfg=row['params'];matrix=top_neighbors(similarity_matrix(state,cfg['activity_power'],cfg['shrinkage']),cfg['neighbors'])
        for neg,half_life in ((.15,0),(.35,0),(0.,180),(0.,730)):
            config={**cfg,'negative_weight':neg,'half_life_days':half_life};pos,minus=histories(state,signals,half_life)
            model={'neighbors':matrix,'positive':pos,'negative':minus,'binary':state['binary'],'params':config}
            result['item_candidates'].append({'params':config,'validation':evaluate_scores(state,roster,lambda ui:item_scores(model,ui))})
        save()
    for family in ('content','item'):
        candidates=result[family+'_candidates']
        chosen=max(candidates,key=lambda x:(x['validation']['ndcg_at_10'],x['validation']['precision_at_10'],-x['validation']['mean_tie_rate_at_10']))
        result['selection'][family]=chosen
    result['status']='validation_selection_complete';result['quality_source_sha256']=hashlib.sha256((ROOT/'movielens_agent/graph/quality.py').read_bytes()).hexdigest();save()
    print(json.dumps({'status':result['status'],'candidate_counts':{k:len(result[k+'_candidates']) for k in ('content','item')},'selection':result['selection']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
