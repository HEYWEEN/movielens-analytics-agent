"""Compare training-only graph projections, shared community views and PageRank controls."""
import hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import joblib,numpy as np
from threadpoolctl import threadpool_limits
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph.algorithms import film_projection,community_partition,pagerank
from movielens_agent.graph.quality import (similarity_matrix,community_features,community_quality,period_targets,
    global_exposure_targets,exposure_quality,topic_probe_quality)


def main():
    raw=ROOT/'runs/iteration3-quality-20261201';graph=ROOT/'runs/iteration3/3a8def13083c'
    state=joblib.load(graph/'models.joblib');manifest=json.loads((graph/'manifest.json').read_text())
    data=load_dataset(manifest['source']['source_dir']);roster,scope=period_targets(state,data,'validation')
    exposure=global_exposure_targets(state,data,'validation')
    configs=[{'activity_power':a,'shrinkage':sh,'minimum_common':2,'neighbors':n}
             for a,sh,n in [(0,10,12),(.5,10,12),(1.,10,12),(.5,30,12),(.5,10,20),(1.,10,20)]]
    protocol={'period':'validation','projection_candidates':configs,'community_views':['svd32','spectral32'],
        'genre_weights':[0.,.3,.6],'community_counts':[6,8,10],'alphas':[.65,.75,.85,.95],'topic_seed_powers':[-.5,0.,.5],
        'constraints':'retain at least baseline assigned nodes; community modularity no more than .05 below baseline and silhouette no more than .03 below baseline',
        'selection':'maximize the worst relative validation improvement across KMeans/Ward behavior log-lift, global future-exposure NDCG20, and masked-topic NDCG20; break ties by average improvement. Same projection for the four algorithms, same community view/k, same alpha for PageRank comparison.'}
    (raw/'graph-search-protocol.json').write_text(json.dumps(protocol,indent=2))
    report=json.loads((graph/'report.json').read_text())
    baseline={name:{**report['community']['algorithms'][name]['metrics'],**community_quality(state,labels,roster)} for name,labels in state['community_labels'].items()}
    baseline_global=exposure_quality(state['link_scores']['pagerank'],state['movie_ids'],exposure)
    baseline_topic=topic_probe_quality(state['projection'],state,.85,0.)
    result={'status':'running','scope':scope,'graph_version':manifest['graph_version'],
        'baseline':{'community':baseline,'global':baseline_global,'topic':baseline_topic},'graphs':[],'selection':None}
    save=lambda:(raw/'graph-validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    save();print('baseline community lifts',{k:v['validation_community_log_lift'] for k,v in baseline.items()},'global',baseline_global['future_positive_exposure_ndcg_at_20'],'topic',baseline_topic['macro_ndcg_at_20'],flush=True)
    for projection_config in configs:
        similarity=similarity_matrix(state,projection_config['activity_power'],projection_config['shrinkage'],2)
        projection=film_projection(similarity,projection_config['neighbors']);del similarity
        active=int((np.diff(projection.indptr)>0).sum())
        row={'projection':projection_config,'assigned_nodes':active,'edges':int(projection.nnz//2),'communities':[],'links':[]}
        result['graphs'].append(row)
        for embedding in ('svd','spectral'):
            for weight in (0.,.3,.6):
                view={'embedding':embedding,'dimensions':32,'genre_weight':weight}
                began=time.perf_counter();features=community_features(projection,state['movie_content'],view)
                feature_seconds=time.perf_counter()-began
                for k in (6,8,10):
                    record={'view':view,'n_communities':k,'embedding_seconds':feature_seconds,'algorithms':{}}
                    for algorithm in ('kmeans','agglomerative'):
                        labels,metrics,_=community_partition(projection,k,algorithm,features)
                        record['algorithms'][algorithm]={**metrics,**community_quality(state,labels,roster)}
                    row['communities'].append(record)
                save();print('community',projection_config,view,'done',flush=True)
        for alpha in (.65,.75,.85,.95):
            scores,metrics=pagerank(projection,alpha=alpha)
            global_quality=exposure_quality(scores,state['movie_ids'],exposure)
            for power in (-.5,0.,.5):
                probe=topic_probe_quality(projection,state,alpha,power)
                row['links'].append({'alpha':alpha,'topic_seed_power':power,'global':global_quality,'global_resources':metrics,'topic':probe})
            save();print('link',projection_config,alpha,'done',flush=True)
        bglobal=baseline_global['future_positive_exposure_ndcg_at_20'];btopic=baseline_topic['macro_ndcg_at_20']
        eligible=[]
        for record in row['communities']:
            if active<baseline['kmeans']['assigned_nodes']:continue
            if any(record['algorithms'][a]['weighted_modularity']<baseline[a]['weighted_modularity']-.05 or
                   record['algorithms'][a]['silhouette_in_graph_embedding']<baseline[a]['silhouette_in_graph_embedding']-.03 for a in baseline):continue
            deltas=[(record['algorithms'][a]['validation_community_log_lift']-baseline[a]['validation_community_log_lift'])/(abs(baseline[a]['validation_community_log_lift'])+.05) for a in baseline]
            eligible.append((min(deltas),float(np.mean(deltas)),record,deltas))
        if eligible:
            _,_,best_community,deltas=max(eligible,key=lambda x:(x[0],x[1]))
            candidates=[]
            for link in row['links']:
                improvements=deltas+[(link['global']['future_positive_exposure_ndcg_at_20']-bglobal)/bglobal,
                                     (link['topic']['macro_ndcg_at_20']-btopic)/btopic]
                candidates.append((min(improvements),float(np.mean(improvements)),link,improvements))
            worst,mean,best_link,improvements=max(candidates,key=lambda x:(x[0],x[1]))
            row['best_joint']={'worst_relative_improvement':worst,'mean_relative_improvement':mean,'improvements':improvements,
                'projection':projection_config,'community':best_community,'link':best_link}
        save()
    candidates=[g['best_joint'] for g in result['graphs'] if g.get('best_joint')]
    result['selection']=max(candidates,key=lambda r:(r['worst_relative_improvement'],r['mean_relative_improvement']))
    result['status']='validation_selection_complete';result['quality_source_sha256']=hashlib.sha256((ROOT/'movielens_agent/graph/quality.py').read_bytes()).hexdigest();save()
    print(json.dumps({'status':result['status'],'selection':result['selection']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
