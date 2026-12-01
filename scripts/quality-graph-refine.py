"""Second validation stage using a fixed reference graph for fair partition comparison."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import joblib,numpy as np
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import film_projection,community_partition,pagerank,graph_from_projection
from movielens_agent.graph.quality import (similarity_matrix,community_features,community_quality,period_targets,
    global_exposure_targets,exposure_quality,topic_probe_quality,reference_partition_quality)


def main():
    raw=ROOT/'runs/iteration3-quality-20261201';graph=ROOT/'runs/iteration3/3a8def13083c';state=joblib.load(graph/'models.joblib')
    source=json.loads((graph/'manifest.json').read_text())['source'];data=load_dataset(source['source_dir']);roster,_=period_targets(state,data,'validation')
    exposure=global_exposure_targets(state,data,'validation');first=json.loads((raw/'graph-validation.json').read_text())
    reference=graph_from_projection(state['projection']);reference_features=community_features(state['projection'],state['movie_content'],{'embedding':'svd','dimensions':32})
    baseline={name:{**first['baseline']['community'][name],**reference_partition_quality(reference,reference_features,labels)} for name,labels in state['community_labels'].items()}
    bglobal=first['baseline']['global']['future_positive_exposure_ndcg_at_20'];btopic=first['baseline']['topic']['macro_ndcg_at_20']
    protocol={'reason':'refine neighborhoods near the joint validation winner and evaluate all partitions on a fixed reference graph/view',
        'neighbors':[16,20,24],'activity_power':.5,'shrinkage':10,'views':['svd16','svd64','spectral16'],
        'genre_weights':[0.,.2],'community_counts':[6,8,10],
        'selection':'prefer all four primary validation gains nonnegative, fixed reference modularity no worse by more than .01 and silhouette no worse by more than .01; maximize worst relative gain, then mean gain. If no feasible row exists, retain the declared structural gate .05/.03 and explicitly report the tradeoff.'}
    (raw/'graph-refinement-protocol.json').write_text(json.dumps(protocol,indent=2))
    result={'status':'running','period':'validation','baseline':{'community':baseline,'global':first['baseline']['global'],'topic':first['baseline']['topic']},'graphs':[],'selection':None}
    save=lambda:(raw/'graph-refinement.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    similarity=similarity_matrix(state,.5,10.,2)
    for neighbors in (16,20,24):
        projection=film_projection(similarity,neighbors)
        row={'projection':{'activity_power':.5,'shrinkage':10.,'minimum_common':2,'neighbors':neighbors},'communities':[],'links':[]}
        result['graphs'].append(row)
        for method,dimensions in [('svd',16),('svd',64),('spectral',16)]:
            for genre in (0.,.2):
                cfg={'embedding':method,'dimensions':dimensions,'genre_weight':genre};features=community_features(projection,state['movie_content'],cfg)
                for k in (6,8,10):
                    record={'view':cfg,'n_communities':k,'algorithms':{}}
                    for algorithm in baseline:
                        labels,metrics,_=community_partition(projection,k,algorithm,features)
                        record['algorithms'][algorithm]={**metrics,**community_quality(state,labels,roster),**reference_partition_quality(reference,reference_features,labels)}
                    row['communities'].append(record)
                save();print('refined community',neighbors,cfg,flush=True)
        for alpha in (.65,.75,.85,.95):
            scores,_=pagerank(projection,alpha=alpha);global_quality=exposure_quality(scores,state['movie_ids'],exposure)
            for power in (-.5,0.,.5):row['links'].append({'alpha':alpha,'topic_seed_power':power,'global':global_quality,'topic':topic_probe_quality(projection,state,alpha,power)})
            save()
    def choose(strict):
        candidates=[]
        for row in result['graphs']:
            for community in row['communities']:
                if any(community['algorithms'][a]['assigned_nodes']<baseline[a]['assigned_nodes'] for a in baseline):continue
                if any(community['algorithms'][a]['reference_modularity']<baseline[a]['reference_modularity']-(.01 if strict else .05) or community['algorithms'][a]['reference_silhouette']<baseline[a]['reference_silhouette']-(.01 if strict else .03) for a in baseline):continue
                for link in row['links']:
                    deltas=[(community['algorithms'][a]['validation_community_log_lift']-baseline[a]['validation_community_log_lift'])/(abs(baseline[a]['validation_community_log_lift'])+.05) for a in baseline]
                    deltas += [(link['global']['future_positive_exposure_ndcg_at_20']-bglobal)/bglobal,(link['topic']['macro_ndcg_at_20']-btopic)/btopic]
                    if min(deltas)<-1e-10:continue
                    candidates.append({'projection':row['projection'],'community':community,'link':link,'improvements':deltas,
                        'worst_relative_improvement':min(deltas),'mean_relative_improvement':float(np.mean(deltas)),'strict_reference_gate':strict})
        return max(candidates,key=lambda r:(r['worst_relative_improvement'],r['mean_relative_improvement'])) if candidates else None
    result['selection']=choose(True) or choose(False)
    if result['selection'] is None:result['selection']=first['selection'];result['selection']['strict_reference_gate']=False;result['selection']['fallback']='first-stage structural gate; no dominating fixed-reference refinement'
    result['status']='validation_selection_complete';save();print(json.dumps(result['selection'],ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
