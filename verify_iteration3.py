"""Independent artifact, temporal, evidence-path and PageRank cross-checks."""
import argparse
import hashlib
import json
from pathlib import Path

import joblib
import networkx as nx
import numpy as np

from movielens_agent.graph.knowledge import json_text, open_graph, validate_graph
from movielens_agent.graph.pipeline import GRAPH_TOOLS, verify_graph_manifest
from movielens_agent.graph.queries import execute_graph_tool


def verify(output_dir):
    output=Path(output_dir);manifest=verify_graph_manifest(output)
    report=json.loads((output/'report.json').read_text())
    state=joblib.load(output/'models.joblib')
    audit=validate_graph(output/'knowledge.sqlite3',manifest['graph_version'],report['T1'])
    assert set(report['registered_tools'])==set(GRAPH_TOOLS)
    projection=state['projection'];assert projection.shape==(len(state['movie_ids']),)*2
    assert (projection-projection.T).nnz==0 and np.isfinite(projection.data).all() and (projection.data>0).all()
    assert (projection.diagonal()==0).all()
    active=np.diff(projection.indptr)>0
    for labels in state['community_labels'].values():
        assert (labels[~active]==-1).all() and (labels[active]>=0).all()
    with open_graph(output/'knowledge.sqlite3') as db:
        metadata={row['key']:json.loads(row['value']) for row in db.execute('SELECT * FROM metadata')}
        assert hashlib.sha256(json_text(metadata['version_material']).encode()).hexdigest()[:20]==manifest['graph_version']
        assert audit['relation_counts']['rated']==report['validation']['coverage']['training_ratings']
        # Count and time-check against the actual upstream file independently.
        source=Path(manifest['source']['source_dir'])/'ratings_clean.dat'
        independent_train=independent_validation=independent_test=0
        with source.open(encoding='utf-8') as rows:
            for line in rows:
                timestamp=int(line.rstrip('\n').split('::')[3])
                if timestamp<=report['T1']:independent_train+=1
                elif timestamp<=report['T2']:independent_validation+=1
                else:independent_test+=1
        assert independent_train==audit['relation_counts']['rated']
        assert independent_validation==report['validation']['coverage']['validation_ratings_excluded']
        assert independent_test==report['validation']['coverage']['test_ratings_excluded']
        ui=int(np.flatnonzero(state['history_counts']>=5)[0]);uid=int(state['user_ids'][ui])
        target_movie=int(state['movie_ids'][np.flatnonzero(active)[0]])
        paths=0
        for tool_id in GRAPH_TOOLS:
            arguments=({'user_id':uid,'limit':3} if tool_id.startswith('recommendation.') else
                       {'movie_id':target_movie} if tool_id.startswith('community.') else {'limit':3})
            result=execute_graph_tool(tool_id,output,**arguments)
            assert result['status']=='completed',(tool_id,result)
            assert result['graph_version']==manifest['graph_version'] and len(result['results'])==1
            if tool_id.startswith('recommendation.'):
                seen={int(state['movie_ids'][i]) for i in state['seen'][ui].indices}
                for movie in result['results'][0]['ranked_movies']:
                    assert movie['movie_id'] not in seen and movie['evidence']
                    for proof in movie['evidence']:
                        assert len(proof['relation_ids'])==len(proof['nodes'])-1
                        for a,b,rid in zip(proof['nodes'],proof['nodes'][1:],proof['relation_ids']):
                            row=db.execute('SELECT * FROM relations WHERE id=?',(rid,)).fetchone()
                            assert row is not None and {row['source'],row['target']}=={a,b}
                            assert row['graph_version']==manifest['graph_version'] and row['training_cutoff']==report['T1']
                            assert row['timestamp'] is None or row['timestamp']<=report['T1']
                        paths+=1
    graph=nx.from_scipy_sparse_array(projection)
    links=json.loads((output/'links.json').read_text())
    topic=report['configuration']['default_topic']
    seed_power=links['topic_pagerank']['params'].get('seed_power',0.)
    personalization={i:float(topic in state['movies'][int(mid)]['genres'])*(float(state['positive_counts'][i])+1.)**seed_power for i,mid in enumerate(state['movie_ids'])}
    for algorithm in ('pagerank','topic_pagerank'):
        expected=nx.pagerank(graph,alpha=links[algorithm]['params']['alpha'],personalization=personalization if algorithm=='topic_pagerank' else None,
                             tol=1e-13,max_iter=1000)
        actual=np.array(links[algorithm]['scores'])
        np.testing.assert_allclose(actual,[expected[i] for i in range(len(actual))],atol=1e-9)
        assert abs(actual.sum()-1)<1e-8 and np.isfinite(actual).all() and (actual>=0).all()
    observation_count=0
    if report.get('quality_recipe'):
        records={}
        with source.open(encoding='utf-8') as rows:
            for line in rows:
                uid,mid,rating,timestamp=map(int,line.rstrip('\n').split('::'))
                if report['T1']<timestamp<=report['T2'] and rating>=4:
                    records.setdefault((uid,mid),set()).add((rating,timestamp))
        for uid,observations in report['recommendation']['validation_observations'].items():
            ui=state['user_index'][int(uid)]
            for row in observations:
                assert (row['rating'],row['timestamp']) in records[(int(uid),row['movie_id'])]
                assert not state['seen'][ui,state['movie_index'][row['movie_id']]]
                observation_count+=1
        case=report['recommended_demo']['cases'][0]['user_id']
        recommendations=execute_graph_tool('recommendation.content',output,user_id=case,limit=10,exclude_genres=['Horror'])
        for movie in recommendations['results'][0]['ranked_movies']:
            parts=movie['score_components']
            assert abs(movie['score']-parts['relevance_term']-parts['diversity_bonus'])<1e-6
    return {'status':'verified','graph_version':manifest['graph_version'],
        'projection_version':manifest['projection_version'],'verified_independent_tools':len(GRAPH_TOOLS),
        'verified_recommendation_paths':paths,'entity_counts':audit['entity_counts'],'relation_counts':audit['relation_counts'],
        'heldout_exclusion':{'validation':independent_validation,'test':independent_test},
        'pagerank_crosscheck':'both algorithms match independent NetworkX implementation',
        'isolated_movies_unassigned':int((~active).sum()),'verified_validation_feedback_records':observation_count}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output_dir',type=Path);args=parser.parse_args()
    print(json.dumps(verify(args.output_dir),ensure_ascii=False,indent=2))
