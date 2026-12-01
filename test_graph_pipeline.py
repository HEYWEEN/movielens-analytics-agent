"""Synthetic integration cases; full MovieLens evidence is kept separately."""
import json
import tempfile
import unittest
from pathlib import Path

from analysis_pipeline import run_analysis
from movielens_agent.graph.knowledge import open_graph, validate_graph
from movielens_agent.graph.pipeline import run_graph, verify_graph_manifest
from movielens_agent.graph.queries import recommend, communities, links, inspect_graph, execute_graph_tool
from movielens_agent.storage.artifacts import publish_manifest


class GraphPipelineTests(unittest.TestCase):
    def test_browser_keeps_rare_entity_types_when_user_candidate_cap_is_hit(self):
        import sqlite3
        from movielens_agent.graph.exploration import browse_graph
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'graph.sqlite3'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE entities(id TEXT PRIMARY KEY,type TEXT,label TEXT,training_cutoff INTEGER,graph_version TEXT,attributes TEXT);'
                                 'CREATE TABLE relations(id TEXT,source TEXT,target TEXT,type TEXT,rating INTEGER,timestamp INTEGER);')
                nodes=[('user:'+str(i),'user','User '+str(i),20,'v','{}') for i in range(4006)]
                nodes += [('movie:1','movie','Film',20,'v','{}'),('genre:Rare','genre','Rare',20,'v','{}')]
                db.executemany('INSERT INTO entities VALUES(?,?,?,?,?,?)',nodes)
                edges=[('r:'+str(i),'user:'+str(i),'movie:1','rated',5,10) for i in range(4006)]
                edges.append(('genre:1','movie:1','genre:Rare','has_genre',None,None))
                db.executemany('INSERT INTO relations VALUES(?,?,?,?,?,?)',edges)
            result=browse_graph(path,'user:0',node_limit=20)
            self.assertIn('genre:Rare',{n['id'] for n in result['visualization']['nodes']})
            self.assertTrue(any(e['id']=='genre:1' for e in result['visualization']['edges']))

    def test_browser_uses_actual_filtered_relations_within_requested_hops(self):
        import networkx as nx
        result=inspect_graph(self.output,view='browse',entity_id='user:1',node_limit=20,min_rating=4)
        self.assertEqual(result['status'],'completed',result)
        ids={n['id'] for n in result['visualization']['nodes']}
        self.assertIn('user:1',ids);self.assertLessEqual(len(ids),20)
        actual=nx.Graph()
        with open_graph(self.output/'knowledge.sqlite3') as db:
            for row in db.execute("SELECT * FROM relations WHERE type!='rated' OR rating>=4"):
                actual.add_edge(row['source'],row['target'])
            for edge in result['visualization']['edges']:
                self.assertIn(edge['source'],ids);self.assertIn(edge['target'],ids)
                self.assertEqual(edge,dict(db.execute('SELECT * FROM relations WHERE id=?',(edge['id'],)).fetchone()))
        distances=nx.single_source_shortest_path_length(actual,'user:1',cutoff=2)
        self.assertTrue(ids <= distances.keys())
        one=inspect_graph(self.output,view='browse',entity_id='user:1',node_limit=20,hops=1,relation_types=['rated'])
        self.assertTrue(all(n['type'] in ('user','movie') for n in one['visualization']['nodes']))
        self.assertTrue(all(e['source']=='user:1' for e in one['visualization']['edges']))
        self.assertEqual(inspect_graph(self.output,view='browse',entity_id='movie:missing')['status'],'unknown_id')

    def test_browser_empty_filters_search_and_invalid_parameters(self):
        empty=inspect_graph(self.output,view='browse',entity_id='user:1',relation_types=[])
        self.assertEqual(empty['displayed_nodes'],1);self.assertEqual(empty['visualization']['edges'],[])
        for args in ({'node_limit':9},{'node_limit':201},{'min_rating':0},{'hops':2.0},{'hops':3},
                     {'relation_types':['invented']},{'relation_types':[{}]},{'entity_id':[]}):
            invalid=inspect_graph(self.output,view='browse',**args)
            self.assertEqual(invalid['status'],'unavailable',invalid)
        found=inspect_graph(self.output,view='search',entity_type='user',search='1')
        self.assertEqual(found['entities'][0]['id'],'user:1')
        self.assertTrue(all(n['type']=='user' for n in found['entities']))
        self.assertEqual(inspect_graph(self.output,view='search',search='%')['entities'],[])
        self.assertEqual(inspect_graph(self.output,view='search',entity_type='genre',search='剧情')['entities'][0]['id'],'genre:Drama')
        self.assertEqual(inspect_graph(self.output,view='search',entity_type='user_group',search='Ward用户群0')['entities'][0]['id'],'user_group:agglomerative:0')
        self.assertEqual(inspect_graph(self.output,view='search',entity_type='bad')['status'],'unavailable')

    def test_link_evaluation_is_scoped_to_seed_type_and_published_parameters(self):
        for arguments,kind in [({'user_id':1},'user'),({'movie_id':1},'movie'),({'topic':'Action'},'topic')]:
            result=links(self.output,**arguments)
            self.assertEqual(result['status'],'completed',result)
            global_context,topic_context=[r['evaluation_context'] for r in result['results']]
            self.assertEqual(global_context['query_seed_type'],'uniform')
            self.assertEqual(topic_context['query_seed_type'],kind)
            self.assertFalse(topic_context['current_query_evaluated'])
            self.assertEqual(topic_context['seed_type_matches'],kind=='topic')
            self.assertEqual(topic_context['benchmark_seed_type'],'topic')
        override=links(self.output,alpha=.75,user_id=1)
        for row in override['results']:
            self.assertFalse(row['evaluation_context']['parameters_match'])
            self.assertFalse(row['evaluation_context']['current_query_evaluated'])

    def test_relation_inspection_returns_original_fact_and_provenance(self):
        node=inspect_graph(self.output,entity_id='user:1',limit=2)
        self.assertEqual(len(node['relations']),2)
        relation=node['relations'][0]
        actual=inspect_graph(self.output,relation_id=relation['id'])
        self.assertEqual(actual['status'],'completed',actual)
        self.assertEqual({k:actual['relation'][k] for k in relation},relation)
        self.assertEqual(actual['relation']['provenance']['training_cutoff'],actual['relation']['training_cutoff'])
        self.assertEqual(actual['endpoints']['source']['id'],relation['source'])
        self.assertEqual(inspect_graph(self.output,relation_id='missing')['status'],'unknown_id')
        self.assertEqual(inspect_graph(self.output,entity_id='user:1',relation_id=relation['id'])['status'],'unavailable')

    def test_community_overview_validates_target_and_keeps_valid_target_selection(self):
        for algorithm in (None, 'kmeans', 'agglomerative'):
            missing = communities(self.output, algorithm=algorithm, community_id=999, include_all_communities=True)
            self.assertEqual(missing['status'], 'unknown_community', missing)
            self.assertTrue(all(not row['communities'] for row in missing['results']))
        result = communities(self.output, community_id=1, include_all_communities=True)
        self.assertEqual(result['status'], 'completed', result)
        for item in result['results']:
            self.assertEqual(len(item['communities']), 2)
            self.assertEqual(item['target_community_id'], 1)

    def test_community_structure_matches_independent_graph_counts_in_each_scope(self):
        import joblib
        import networkx as nx
        from scipy.sparse import load_npz
        state = joblib.load(self.output/'models.joblib')
        graph = nx.from_scipy_sparse_array(load_npz(self.output/'projection.npz'))
        by_id = state['movie_index']
        for arguments in ({}, {'genre': 'Drama'}, {'n_communities': 3}):
            result = communities(self.output, **arguments)
            self.assertEqual(result['status'], 'completed', result)
            scope = {i for i, mid in enumerate(state['movie_ids'])
                     if not arguments.get('genre') or arguments['genre'] in state['movies'][int(mid)]['genres']}
            requested = graph.subgraph(scope)
            for item in result['results']:
                self.assertEqual(item['scope']['recomputed_on_induced_subgraph'], bool(arguments.get('genre')))
                self.assertEqual(item['scope']['recomputed_for_parameters'], 'n_communities' in arguments)
                for group in item['communities']:
                    members = {by_id[mid] for mid in group['member_movie_ids']}
                    expected = requested.subgraph(members)
                    self.assertEqual(group['structure']['internal_edges'], expected.number_of_edges())
                    self.assertAlmostEqual(group['structure']['density'], nx.density(expected))
                    self.assertAlmostEqual(group['structure']['internal_weight'], expected.size(weight='weight'), places=5)
                    self.assertEqual(group['structure']['boundary_edges'], len(list(nx.edge_boundary(requested, members))))

    def test_overview_can_show_all_communities_and_anchor_actual_target_in_subgraph(self):
        result=communities(self.output,movie_id=1,include_all_communities=True)
        self.assertEqual(result['status'],'completed',result)
        for item in result['results']:
            self.assertEqual(len(item['communities']),2)
            self.assertEqual(item['target_assignment']['movie_id'],1)
            selected=next(g for g in item['communities'] if g['community_id']==item['target_assignment']['community_id'])
            self.assertEqual(selected['subgraph']['nodes'][0]['id'],'movie:1')
            self.assertIn(1,selected['member_movie_ids'])

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name); cls.source = root / '111111111111'; cls.source.mkdir()
        (cls.source/'users_clean.dat').write_text('\n'.join(f'{i}::M::25::3::00501' for i in range(1,22))+'\n')
        genres=['Action','Drama','Comedy','Action|Drama','Comedy|Drama','Action|Comedy']
        (cls.source/'movies_clean.dat').write_text('\n'.join(f'{i}::Synthetic {i} (1999)::{genres[i%6]}' for i in range(1,14))+'\n')
        records=[]
        for uid in range(1,21):
            for repeat in range(3):
                for j in range(8):
                    rating=(4+(uid+j)%2) if j<6 else 1+(uid+j)%2
                    records.append(f'{uid}::{(uid+j)%12+1}::{rating}::{1000+uid*30+repeat*8+j}')
            records.append(f'{uid}::{(uid+8)%12+1}::{5 if uid%2 else 2}::{3500+uid}')
            records.append(f'{uid}::{(uid+9)%12+1}::{5 if uid%2 else 2}::{4500+uid}')
        records.append('21::13::5::4600')
        (cls.source/'ratings_clean.dat').write_text('\n'.join(records)+'\n')
        report={'task_id':'111111111111','engine':'local-verification','raw_data_version':'synthetic-input',
            'clean_data_version':'synthetic-clean','rule_version':'synthetic-rules','score_config_version':'synthetic-quality',
            'time_boundaries':{'T1':3000,'T2':4000,'T1_utc':'1970-01-01T00:50:00+00:00','T2_utc':'1970-01-01T01:06:40+00:00'}}
        (cls.source/'report.json').write_text(json.dumps(report))
        publish_manifest(cls.source,report)
        cls.analysis=root/'iteration2'/'222222222222';run_analysis(cls.source,cls.analysis,config={'n_clusters':2,'target_dimensions':2})
        cls.output=root/'iteration3'/'333333333333'
        cls.report=run_graph(cls.analysis,cls.output,{'n_communities':2,'projection_neighbors':3,'item_neighbor_options':[2,4],'default_topic':'Drama'})

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_only_training_entities_and_relations_are_present(self):
        with open_graph(self.output/'knowledge.sqlite3') as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM relations WHERE type='rated'").fetchone()[0],480)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM relations WHERE timestamp>3000').fetchone()[0],0)
            self.assertIsNone(db.execute("SELECT * FROM entities WHERE id='user:21'").fetchone())
            self.assertIsNone(db.execute("SELECT * FROM entities WHERE id='movie:13'").fetchone())
            self.assertEqual(db.execute('SELECT COUNT(*) FROM entities WHERE training_cutoff!=3000').fetchone()[0],0)
        self.assertEqual(self.report['validation']['coverage']['test_ratings_excluded'],21)
        self.assertEqual(validate_graph(self.output/'knowledge.sqlite3',self.report['graph_version'],3000)['status'],'verified')

    def test_selected_link_defaults_and_explicit_common_alpha(self):
        selected=links(self.output,topic='Action')
        common=links(self.output,topic='Action',alpha=.85)
        self.assertEqual([r['params']['alpha'] for r in selected['results']],[.85,.65])
        self.assertEqual([r['params']['alpha'] for r in common['results']],[.85,.85])
        self.assertEqual(selected['results'][0]['ranking'],common['results'][0]['ranking'])
        self.assertNotEqual(selected['results'][1]['model_version'],common['results'][1]['model_version'])
        self.assertFalse(common['results'][1]['evaluation_matches_current_alpha'])

    def test_shared_community_view_is_a_distinct_controlled_request(self):
        chosen=communities(self.output)
        shared=communities(self.output,shared_representation=True)
        self.assertEqual(shared['status'],'completed',shared)
        self.assertNotEqual(chosen['query_id'],shared['query_id'])
        self.assertEqual(shared['results'][0]['params']['view'],shared['results'][1]['params']['view'])
        self.assertEqual({r['params']['representation_mode'] for r in shared['results']},{'shared_graph_svd32'})
        for row in shared['results']:
            self.assertNotIn('test_community_log_lift',row['metrics'])

    def test_validation_case_comes_from_filtered_unseen_heldout_records(self):
        result=recommend(self.output,1,limit=10,exclude_genres=['Action'])
        records=self.report['recommendation']['validation_observations'].get('1',[])
        with open_graph(self.output/'knowledge.sqlite3') as db:
            for row in records:
                self.assertTrue(3000<row['timestamp']<=4000)
                self.assertGreaterEqual(row['rating'],4)
                self.assertIsNone(db.execute("SELECT id FROM relations WHERE source='user:1' AND target=? AND type='rated'",('movie:'+str(row['movie_id']),)).fetchone())
        for item in result['results']:
            feedback=item['validation_case']
            positives={row['movie_id'] for row in records}
            actual={m['movie_id'] for m in item['ranked_movies'] if m['movie_id'] in positives}
            if feedback['status']=='available':
                self.assertEqual(feedback['hit_count'],len(actual))
                self.assertAlmostEqual(feedback['precision_at_requested'],len(actual)/10)

    def test_content_score_decomposition_and_filters_precede_diversification(self):
        first=recommend(self.output,1,algorithm='content',limit=10)
        excluded=[m['movie_id'] for m in first['results'][0]['ranked_movies'][:2]]
        filtered=recommend(self.output,1,algorithm='content',limit=10,exclude_movie_ids=excluded)
        self.assertIn('混合',filtered['results'][0]['display_name'])
        for movie in filtered['results'][0]['ranked_movies']:
            self.assertNotIn(movie['movie_id'],excluded)
            c=movie['score_components']
            self.assertAlmostEqual(c['base_score'],c['content_cosine']+c['training_support_adjustment'],places=6)
            self.assertAlmostEqual(movie['score'],c['relevance_term']+c['diversity_bonus'],places=6)

    def test_six_tools_use_same_graph_and_algorithms_are_independently_callable(self):
        for tool in ['recommendation.content','recommendation.item_item','community.kmeans',
                     'community.agglomerative','link.pagerank','link.topic_pagerank']:
            args={'user_id':1,'limit':2} if tool.startswith('recommendation') else {}
            result=execute_graph_tool(tool,self.output,**args)
            self.assertEqual(result['status'],'completed',(tool,result))
            self.assertEqual(result['graph_version'],self.report['graph_version'])
            self.assertEqual(len(result['results']),1)

    def test_recommendation_filters_seen_items_and_all_evidence_is_in_database(self):
        result=recommend(self.output,1,limit=50,exclude_genres=['剧情'])
        self.assertEqual(result['status'],'completed',result)
        self.assertTrue(result['partial'])
        with open_graph(self.output/'knowledge.sqlite3') as db:
            seen={int(row[0].split(':')[1]) for row in db.execute("SELECT target FROM relations WHERE source='user:1' AND type='rated'")}
            for algorithm in result['results']:
                for item in algorithm['ranked_movies']:
                    self.assertNotIn(item['movie_id'],seen)
                    self.assertNotIn('Drama',item['genres'])
                    self.assertTrue(item['evidence'])
                    for proof in item['evidence']:
                        self.assertEqual([node['id'] for node in proof['node_details']], proof['nodes'])
                        self.assertEqual([edge['id'] for edge in proof['relation_details']], proof['relation_ids'])
                        for edge in proof['relation_details']:
                            actual = dict(db.execute('SELECT * FROM relations WHERE id=?',(edge['id'],)).fetchone())
                            for field in ('source','target','rating','timestamp','training_cutoff','graph_version'):
                                self.assertEqual(edge[field], actual[field])
                        for rid in proof['relation_ids']:
                            self.assertIsNotNone(db.execute('SELECT id FROM relations WHERE id=?',(rid,)).fetchone())
                        for eid in proof['nodes']:
                            self.assertIsNotNone(db.execute('SELECT id FROM entities WHERE id=?',(eid,)).fetchone())

    def test_unknown_ids_and_no_training_history_never_get_placeholder_results(self):
        self.assertEqual(recommend(self.output,99999)['status'],'unknown_id')
        self.assertEqual(recommend(self.output,21)['status'],'insufficient_history')
        self.assertEqual(links(self.output,user_id=21)['status'],'insufficient_history')
        self.assertEqual(communities(self.output,movie_id=13)['status'],'unknown_id')
        self.assertEqual(inspect_graph(self.output,entity_id='user:21')['status'],'unknown_id')
        self.assertEqual(recommend(self.output,True)['status'],'unavailable')
        for item in recommend(self.output, 1, limit=2)['results']:
            self.assertGreaterEqual(item['resources']['query_compute_seconds'], 0)
            self.assertGreater(item['resources']['algorithm_array_bytes'], 0)
            self.assertIn('process RSS and peak memory are not measured', item['resources']['scope'])

    def test_missing_or_tampered_graph_is_unavailable_for_all_task_types(self):
        path=self.output/'report.json';original=path.read_bytes()
        try:
            path.write_bytes(original+b' ')
            for fn,args in [(recommend,{'user_id':1}),(communities,{}),(links,{})]:
                result=fn(self.output,**args)
                self.assertEqual(result['status'],'unavailable')
                self.assertNotIn('results',result)
        finally:path.write_bytes(original)
        self.assertEqual(recommend(self.output/'missing',1)['status'],'unavailable')

    def test_upstream_change_invalidates_graph_even_when_graph_files_are_untouched(self):
        path=self.source/'manifest.json';original=path.read_bytes()
        try:
            path.write_bytes(original+b' ')
            self.assertEqual(inspect_graph(self.output)['status'],'unavailable')
            self.assertEqual(links(self.output)['status'],'unavailable')
        finally:path.write_bytes(original)
        self.assertEqual(verify_graph_manifest(self.output)['graph_version'],self.report['graph_version'])

    def test_registered_query_detects_tampering(self):
        result=links(self.output,topic='Action',limit=2)
        self.assertEqual(result['status'],'completed')
        path=self.output/'queries'/(result['query_id']+'.json');original=path.read_bytes()
        try:
            data=json.loads(original);data['result']['results'][0]['ranking'][0]['score']=999
            path.write_text(json.dumps(data))
            changed=links(self.output,topic='Action',limit=2)
            self.assertEqual(changed['status'],'unavailable')
        finally:path.write_bytes(original)
        cached=links(self.output,topic='Action',limit=2)
        self.assertTrue(cached['cache_hit'])

    def test_topic_and_community_parameter_changes_have_distinct_result_versions(self):
        a=communities(self.output,n_communities=2)
        b=communities(self.output,n_communities=3)
        self.assertEqual(b['status'],'completed',b)
        self.assertNotEqual(a['results'][0]['model_version'],b['results'][0]['model_version'])
        a=links(self.output,topic='Action');b=links(self.output,topic='Drama')
        self.assertNotEqual(a['results'][1]['model_version'],b['results'][1]['model_version'])
        self.assertEqual(links(self.output,topic='not-a-genre')['status'],'unavailable')

    def test_empty_candidates_unknown_communities_and_entity_provenance_are_explicit(self):
        result=recommend(self.output,1,exclude_genres=['Action','Comedy','Drama'])
        self.assertEqual(result['status'],'candidate_shortage')
        self.assertTrue(all(not item['ranked_movies'] for item in result['results']))
        self.assertEqual(communities(self.output,community_id=999)['status'],'unknown_community')
        node=inspect_graph(self.output,entity_id='user:1')
        self.assertEqual(node['status'],'completed')
        self.assertTrue(node['node']['derived_provenance'])
        self.assertTrue(node['visualization']['nodes'])
