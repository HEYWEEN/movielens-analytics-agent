"""Validation refinement focused on both community behavior and semantic separation."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import joblib,numpy as np
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import film_projection,community_partition,graph_from_projection
from movielens_agent.graph.quality import (similarity_matrix,community_features,community_quality,period_targets,reference_partition_quality)


def main():
    raw=ROOT/'runs/iteration3-quality-20261201';p=ROOT/'runs/iteration3/3a8def13083c';state=joblib.load(p/'models.joblib')
    source=json.loads((p/'manifest.json').read_text())['source'];data=load_dataset(source['source_dir']);roster,_=period_targets(state,data,'validation')
    previous=json.loads((raw/'graph-refinement.json').read_text());baseline=previous['baseline']['community']
    protocol={'reason':'joint PageRank constraints favored coarser communities with lower semantic separation; compare smaller graph views and lighter genre weights, allowing documented task-specific projections of the same graph if needed',
        'projections':['original cosine/top12','activity-weighted cosine/top20'], 'dimensions':[8,16,24,48],
        'genre_weights':[0.,.05,.1,.2],'community_counts':[6,8,10],
        'selection':'require nondecreasing validation behavior log-lift for both algorithms and higher mean genre JS separation for both, reference modularity within .03, coverage unchanged; maximize the minimum relative semantic gain, then minimum behavior gain. Report all remaining geometric tradeoffs.'}
    (raw/'community-refinement-protocol.json').write_text(json.dumps(protocol,indent=2))
    reference=graph_from_projection(state['projection']);ref_features=community_features(state['projection'],state['movie_content'],{'embedding':'svd','dimensions':32})
    result={'status':'running','period':'validation','baseline':baseline,'candidates':[],'selection':None}
    save=lambda:(raw/'community-refinement.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    for projection_config in [{'activity_power':0.,'shrinkage':10.,'minimum_common':2,'neighbors':12},
                              {'activity_power':.5,'shrinkage':10.,'minimum_common':2,'neighbors':20}]:
        projection=state['projection'] if not projection_config['activity_power'] else film_projection(similarity_matrix(state,.5,10.,2),20)
        for dimensions in (8,16,24,48):
            for genre in (0.,.05,.1,.2):
                view={'embedding':'svd','dimensions':dimensions,'genre_weight':genre};features=community_features(projection,state['movie_content'],view)
                for k in (6,8,10):
                    row={'projection':projection_config,'view':view,'n_communities':k,'algorithms':{}}
                    for algorithm in baseline:
                        labels,metrics,_=community_partition(projection,k,algorithm,features)
                        row['algorithms'][algorithm]={**metrics,**community_quality(state,labels,roster),**reference_partition_quality(reference,ref_features,labels)}
                    result['candidates'].append(row)
                save();print('community representation',projection_config['neighbors'],view,flush=True)
    feasible=[]
    for row in result['candidates']:
        if any(row['algorithms'][a]['assigned_nodes']<baseline[a]['assigned_nodes'] or
               row['algorithms'][a]['validation_community_log_lift']<baseline[a]['validation_community_log_lift'] or
               row['algorithms'][a]['community_genre_js_distance_mean']<baseline[a]['community_genre_js_distance_mean'] or
               row['algorithms'][a]['reference_modularity']<baseline[a]['reference_modularity']-.03 for a in baseline):continue
        semantic=[(row['algorithms'][a]['community_genre_js_distance_mean']-baseline[a]['community_genre_js_distance_mean'])/baseline[a]['community_genre_js_distance_mean'] for a in baseline]
        behavior=[row['algorithms'][a]['validation_community_log_lift']-baseline[a]['validation_community_log_lift'] for a in baseline]
        feasible.append((min(semantic),min(behavior),row))
    result['selection']=max(feasible,key=lambda r:r[:2])[2] if feasible else None
    result['status']='validation_selection_complete';save();print(json.dumps({'feasible':len(feasible),'selection':result['selection']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
