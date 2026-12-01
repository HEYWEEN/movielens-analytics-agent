"""Declared second validation stage: diversity tradeoffs and Item-Item score shapes."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import joblib
import numpy as np
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import top_neighbors
from movielens_agent.graph.quality import (training_signals,metadata_blocks,content_model,content_scores,
    diversify_content_scores,similarity_matrix,histories,item_scores,period_targets,evaluate_scores)


def main():
    raw=ROOT/'runs/iteration3-quality-20261201';first=json.loads((raw/'recommendation-validation.json').read_text())
    graph=ROOT/'runs/iteration3/3a8def13083c';state=joblib.load(graph/'models.joblib');manifest=json.loads((graph/'manifest.json').read_text())
    data=load_dataset(manifest['source']['source_dir']);roster,_=period_targets(state,data,'validation')
    signals=training_signals(graph/'knowledge.sqlite3',state,data.t1);blocks=metadata_blocks(state)
    protocol={'phase':'validation-refinement-v1','reason':'content accuracy improved but genre diversity remained limited; CF gains were small',
        'content':'compare MMR strengths .7,.8,.9,.95,1 on the six best first-stage configurations; pool=200 excluding all train-seen items',
        'item':'activity power=.5, shrink=30; asymmetry .25/.5/.75, similarity powers .5/1/2/3, neighbors40/80, then popularity penalties -.1/.1/.25 on the three best candidates',
        'selection':'content: within 10% of highest validation NDCG, maximize genre ILD, then NDCG, with tie rate<=.05. Item: highest validation NDCG; no test labels used.'}
    (raw/'refinement-protocol.json').write_text(json.dumps(protocol,indent=2))
    result={'status':'running','period':'validation','content':[],'item':[],'selection':{}}
    save=lambda:(raw/'recommendation-refinement.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    for row in sorted(first['content_candidates'],key=lambda r:r['validation']['ndcg_at_10'],reverse=True)[:6]:
        model=content_model(state,signals,blocks,row['params'])
        cache={ui:content_scores(model,blocks,ui) for _,ui,_ in roster}
        for strength in (.7,.8,.9,.95,1.):
            def scorer(ui):
                values=cache[ui].copy();values[state['seen'][ui].indices]=0
                return diversify_content_scores(state,values,strength)
            metrics=evaluate_scores(state,roster,scorer)
            result['content'].append({'params':{**row['params'],'diversity_strength':strength,'diversity_pool':200},'validation':metrics})
        save();print('content refinement',len(result['content']),flush=True)
    pos,neg=histories(state,signals)
    for asymmetry in (.25,.5,.75):
        similarity=similarity_matrix(state,.5,30.,2,asymmetry)
        for n in (40,80):
            base=top_neighbors(similarity,n)
            for power in (.5,1.,2.,3.):
                matrix=base.copy();matrix.data **=power
                cfg={'activity_power':.5,'shrinkage':30.,'minimum_common':2,'neighbors':n,'normalization_power':0.,
                     'negative_weight':0.,'half_life_days':0,'asymmetry':asymmetry,'similarity_power':power,'popularity_penalty':0.}
                model={'neighbors':matrix,'positive':pos,'negative':neg,'binary':state['binary'],'positive_counts':state['positive_counts'],'params':cfg}
                result['item'].append({'params':cfg,'validation':evaluate_scores(state,roster,lambda ui:item_scores(model,ui))})
        save();print('item refinement',len(result['item']),flush=True)
    for row in sorted(result['item'],key=lambda r:r['validation']['ndcg_at_10'],reverse=True)[:3]:
        cfg=row['params'];matrix=top_neighbors(similarity_matrix(state,cfg['activity_power'],cfg['shrinkage'],2,cfg['asymmetry']),cfg['neighbors']);matrix.data **=cfg['similarity_power']
        for penalty in (-.1,.1,.25):
            config={**cfg,'popularity_penalty':penalty}
            model={'neighbors':matrix,'positive':pos,'negative':neg,'binary':state['binary'],'positive_counts':state['positive_counts'],'params':config}
            result['item'].append({'params':config,'validation':evaluate_scores(state,roster,lambda ui:item_scores(model,ui))})
        save()
    best=max(r['validation']['ndcg_at_10'] for r in result['content'])
    eligible=[r for r in result['content'] if r['validation']['ndcg_at_10']>=.9*best and r['validation']['mean_tie_rate_at_10']<=.05]
    result['selection']['content']=max(eligible,key=lambda r:(r['validation']['genre_intra_list_diversity'],r['validation']['ndcg_at_10']))
    result['selection']['item']=max(result['item']+first['item_candidates'],key=lambda r:r['validation']['ndcg_at_10'])
    result['status']='validation_selection_complete';save();print(json.dumps(result['selection'],ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
