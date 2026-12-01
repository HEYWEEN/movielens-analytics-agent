import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import networkx as nx
import numpy as np
from scipy import sparse

from movielens_agent.graph.algorithms import graph_matrices,ranked_indices
from movielens_agent.graph.quality import (training_signals,histories,metadata_blocks,content_model,content_scores,
    similarity_matrix,diversify_content_scores,topic_folds,topic_probe_quality,community_quality,
    reference_partition_quality)


class GraphQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'graph.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('CREATE TABLE entities(id TEXT,type TEXT,label TEXT,attributes TEXT);'
                            'CREATE TABLE relations(id TEXT,source TEXT,target TEXT,type TEXT,rating INTEGER,timestamp INTEGER);')
            for uid in (1,2):db.execute('INSERT INTO entities VALUES(?,?,?,?)',(f'user:{uid}','user',str(uid),'{}'))
            for mid,year in [(1,1999),(2,2000),(3,1998)]:
                db.execute('INSERT INTO entities VALUES(?,?,?,?)',(f'movie:{mid}','movie',f'Movie {mid} ({year})',json.dumps({'genres':['Action'],'year':year})))
            for i,(uid,mid,rating,timestamp) in enumerate([(1,1,5,10),(1,1,1,15),(1,2,4,12),(2,1,5,11),(2,2,5,13),(2,3,1,14)]):
                db.execute('INSERT INTO relations VALUES(?,?,?,?,?,?)',(str(i),f'user:{uid}',f'movie:{mid}','rated',rating,timestamp))
        self.state=graph_matrices(self.path)

    def tearDown(self):self.temp.cleanup()

    def test_latest_dislike_supersedes_old_like_and_future_feature_read_is_rejected(self):
        signals=training_signals(self.path,self.state,20)
        self.assertEqual(self.state['weighted'][0,0],0)
        self.assertEqual(signals['negative'][0,0],2)
        positive,_=histories(self.state,signals,180)
        self.assertLess(positive[0,1],self.state['weighted'][0,1])
        with closing(sqlite3.connect(self.path)) as db, db:db.execute('INSERT INTO relations VALUES(?,?,?,?,?,?)',('future','user:1','movie:3','rated',5,21))
        with self.assertRaisesRegex(ValueError,'截止时间'):training_signals(self.path,self.state,20)

    def test_support_prior_cannot_create_a_recommendation_without_positive_content_score(self):
        signals=training_signals(self.path,self.state,20);blocks=metadata_blocks(self.state)
        model=content_model(self.state,signals,blocks,{'negative_weight':1.,'support_prior':.15})
        np.testing.assert_allclose(content_scores(model,blocks,0),0,atol=1e-8)

    def test_activity_weighted_similarity_matches_independent_dense_vector_geometry(self):
        b=np.array([[1,1,0],[1,0,1],[1,1,1],[0,1,1]],dtype=np.float32)
        state={'binary':sparse.csr_matrix(b)};power=.5;shrink=3.
        actual=similarity_matrix(state,power,shrink,2).toarray()
        vectors=b/(b.sum(axis=1)[:,None]**(power/2))
        expected=np.zeros((3,3))
        for a in range(3):
            for c in range(3):
                common=int(np.count_nonzero((b[:,a]>0)&(b[:,c]>0)))
                if a!=c and common>=2:expected[a,c]=np.dot(vectors[:,a],vectors[:,c])/(np.linalg.norm(vectors[:,a])*np.linalg.norm(vectors[:,c]))*common/(common+shrink)
        np.testing.assert_allclose(actual,expected,rtol=1e-6)
        self.assertEqual(similarity_matrix(state,power,shrink,3).nnz,0)

    def test_diversity_reranking_preserves_positive_pool_and_changes_redundant_top_pair(self):
        state={'movie_ids':np.arange(1,5),'movie_content':np.array([[1.,0],[1.,0],[0,1.],[0,1.]])}
        scores=np.array([.9,.89,.8,.79]);ranked=diversify_content_scores(state,scores,.7,limit=4)
        order=ranked_indices(ranked,state['movie_ids'],limit=4)
        self.assertEqual(order[:2].tolist(),[0,2])
        self.assertTrue(np.all(np.diff(ranked[order])<=0))
        empty=scores.copy();empty[2:]=0
        self.assertTrue(np.all(diversify_content_scores(state,empty,.7)[2:]==0))

    def test_topic_probe_labels_never_enter_seed_distribution(self):
        ids=np.arange(1,121);state={'movie_ids':ids,'positive_counts':np.ones(120),
            'movies':{int(mid):{'genres':['Action'] if mid%3 else ['Drama']} for mid in ids},'genres':['Action','Drama']}
        folds=topic_folds(ids);seen=[]
        def solve(projection,personalization,alpha):
            seen.append(personalization.copy());return np.arange(1,121)/7260,{}
        with patch('movielens_agent.graph.algorithms.pagerank',side_effect=solve):
            result=topic_probe_quality(sparse.eye(120,format='csr'),state,.85,period='validation',topics=['Action'])
        self.assertTrue(np.all(seen[0][folds>=6]==0))
        self.assertEqual(result['topics'][0]['probe_movies'],int(np.isin(folds,[6,7]).sum()))
        with self.assertRaises(ValueError):topic_probe_quality(sparse.eye(120),state,.85,period='unknown')

    def test_reference_metrics_use_fixed_graph_and_distinguish_coherent_from_mixed_groups(self):
        graph=nx.disjoint_union_all([nx.complete_graph(3) for _ in range(3)])
        for a,b in graph.edges:graph[a][b]['weight']=1.
        features=np.repeat(np.eye(3),3,axis=0);good=np.repeat(np.arange(3),3);mixed=np.tile(np.arange(3),3)
        first=reference_partition_quality(graph,features,good);second=reference_partition_quality(graph,features,mixed)
        self.assertAlmostEqual(first['reference_modularity'],2/3)
        self.assertAlmostEqual(first['reference_silhouette'],1.)
        self.assertGreater(first['reference_modularity'],second['reference_modularity'])

    def test_validation_community_affinity_rewards_subsequent_preference_without_label_permutation_error(self):
        state={'positive_counts':np.ones(4),'weighted':sparse.csr_matrix([[1.,1.,0,0]]),
               'movie_content':np.array([[1.,0],[1.,0],[1.,0],[0,1.]])}
        roster=[(1,0,{2})];good=np.array([0,0,0,1]);bad=np.array([0,0,1,0])
        a=community_quality(state,good,roster)['validation_community_log_lift']
        b=community_quality(state,bad,roster)['validation_community_log_lift']
        self.assertGreater(a,b)
        self.assertAlmostEqual(a,community_quality(state,1-good,roster)['validation_community_log_lift'])
