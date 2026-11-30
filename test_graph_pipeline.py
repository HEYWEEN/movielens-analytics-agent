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
        cls.report=run_graph(cls.analysis,cls.output,{'n_communities':2,'projection_neighbors':3,'item_neighbor_options':[2,4]})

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
