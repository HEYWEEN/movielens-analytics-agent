import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request,urlopen

import test_graph_pipeline as fixture_module
from movielens_agent.graph.service import GraphService
from movielens_agent.graph.http import handle_get,handle_post


class GraphServiceTests(unittest.TestCase):
    def test_named_result_selection_preserves_original_record_and_checks_source(self):
        original = self.service.query('recommendation', '333333333333', user_id=1, limit=3)
        query_id = original['query_id']
        snapshot = self.service.registered_query('333333333333', query_id)
        selected = self.service.read_result('333333333333', query_id, rank=2, algorithm='content')
        self.assertEqual(selected['status'], 'completed', selected)
        self.assertEqual(selected['evidence']['results'][0]['ranked_movies'][0]['rank'], 2)
        self.assertEqual(len(selected['evidence']['results']), 1)
        self.assertEqual(self.service.registered_query('333333333333', query_id), snapshot)
        self.assertEqual(self.service.read_result('333333333333', query_id, source_task_id='999999999999')['error'],
                         'graph_source_mismatch')
        self.assertEqual(self.service.read_result('333333333333', query_id, rank=100)['status'], 'unavailable')

    def test_movie_evidence_uses_registered_membership(self):
        original = self.service.query('community', '333333333333')
        selected = self.service.read_result('333333333333', original['query_id'], movie_id=1)
        self.assertEqual(selected['status'], 'completed', selected)
        for row in selected['evidence']['results']:
            self.assertEqual(row['target_assignment']['movie_id'], 1)
            self.assertEqual(len(row['communities']), 1)
            self.assertIn(1, row['communities'][0]['member_movie_ids'])

    @classmethod
    def setUpClass(cls):
        # Shared tiny synthetic fixture constructor; never production artifacts.
        fixture_module.GraphPipelineTests.setUpClass()
        cls.fixture=fixture_module.GraphPipelineTests
        cls.service=GraphService(Path(cls.fixture.temp.name),threading.BoundedSemaphore(1))
    @classmethod
    def tearDownClass(cls):
        fixture_module.GraphPipelineTests.tearDownClass()

    def test_pending_graph_blocks_all_upper_tasks(self):
        task='555555555555'
        self.service.store.put({'task_id':task,'graph_task_id':task,'status':'queued','stage':'queued',
          'progress':'waiting','analysis_task_id':'222222222222','source_task_id':'111111111111'})
        try:
            for family in ('recommendation','community','link_analysis'):
                result=self.service.query(family,task,user_id=1)
                self.assertEqual(result['error'],'graph_not_ready')
                self.assertNotIn('results',result)
        finally:
            with self.service.store._connect() as db:db.execute('DELETE FROM tasks WHERE id=?',(task,))

    def test_cross_source_graph_is_rejected(self):
        result=self.service.query('recommendation','333333333333',source_task_id='999999999999',user_id=1)
        self.assertEqual(result['error'],'graph_source_mismatch')
        self.assertNotIn('results',result)

    def test_invalid_start_does_not_schedule_a_job(self):
        before=len(self.service.tasks())
        for analysis,config,source in [('bad',None,None),('222222222222',{'n_communities':0},None),
                                       ('222222222222',None,'999999999999')]:
            self.assertEqual(self.service.start(analysis,config,source)['status'],'unavailable')
        self.assertEqual(len(self.service.tasks()),before)

    def test_verified_status_detects_changed_published_artifact(self):
        path=self.fixture.output/'report.json';original=path.read_bytes()
        try:
            path.write_bytes(original+b' ')
            self.assertEqual(self.service.status('333333333333',verify=True)['status'],'unavailable')
            for family in ('recommendation','community','link_analysis'):
                self.assertEqual(self.service.query(family,'333333333333',user_id=1)['error'],'graph_invalid')
        finally:path.write_bytes(original)

    def test_algorithms_remain_available_without_model_api_key(self):
        with patch.dict(os.environ,{},clear=True):
            result=self.service.query('recommendation','333333333333',user_id=1,limit=2)
        self.assertEqual(result['status'],'completed',result)
        self.assertEqual(len(result['results']),2)

    def test_http_routes_and_download_boundaries(self):
        service=self.service
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def send_json(self,data,status=200):
                body=json.dumps(data).encode();self.send_response(status);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):handle_get(self,urlparse(self.path).path,service)
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                handle_post(self,urlparse(self.path).path,body,service,lambda source:'222222222222')
        httpd=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
        def request(path,body=None):
            req=Request(f'http://127.0.0.1:{httpd.server_port}'+path,None if body is None else json.dumps(body).encode(),{'Content-Type':'application/json'})
            try:
                with urlopen(req) as response:return response.status,json.load(response)
            except HTTPError as error:
                try:return error.code,json.load(error)
                finally:error.close()
        try:
            prefix='/api/graph/tasks/333333333333'
            self.assertEqual(request(prefix)[1]['status'],'complete')
            self.assertEqual(request(prefix+'/report')[0],200)
            self.assertEqual(request(prefix+'/artifacts/models.joblib')[0],404)
            self.assertEqual(request(prefix+'/artifacts/knowledge.sqlite3')[0],404)
            self.assertEqual(request(prefix+'/query',{'task':'recommendation','user_id':1})[1]['status'],'completed')
            self.assertEqual(request(prefix+'/query',{'task':'recommendation','user_id':1,'graph_task_id':'444444444444'})[0],409)
            self.assertEqual(request(prefix+'/node?entity_id=user:1')[1]['status'],'completed')
            node=request(prefix+'/node?entity_id=user:1&limit=2')[1]
            self.assertEqual(len(node['relations']),2)
            relation=node['relations'][0]
            fact=request(prefix+'/relation?relation_id='+relation['id'])[1]
            self.assertEqual(fact['relation']['rating'],relation['rating'])
            self.assertEqual(fact['graph_version'],node['graph_version'])
            self.assertEqual(request(prefix+'/relation?relation_id=missing')[1]['status'],'unknown_id')
            self.assertEqual(request(prefix+'/node?entity_id=user:1&limit=invalid')[0],409)
            browse=request(prefix+'/browse?entity_id=user:1&node_limit=20&min_rating=4')[1]
            self.assertEqual(browse['status'],'completed',browse)
            self.assertLessEqual(browse['displayed_nodes'],20)
            self.assertTrue(all(e['type']!='rated' or e['rating']>=4 for e in browse['visualization']['edges']))
            self.assertEqual(request(prefix+'/browse?entity_id=user:1&relations=')[1]['displayed_relations'],0)
            self.assertEqual(request(prefix+'/browse?node_limit=bad')[0],409)
            self.assertEqual(request(prefix+'/entities?type=user&q=1')[1]['entities'][0]['id'],'user:1')
            self.assertNotEqual(request(prefix+'/browse?source_task_id=wrong')[1]['status'],'completed')
            self.assertNotEqual(request(prefix+'/entities?analysis_task_id=wrong')[1]['status'],'completed')
            status,reply=request('/api/graph/tasks',{'analysis_task_id':'222222222222','source_task_id':'111111111111',
                 'graph_config':{'n_communities':2,'projection_neighbors':3,'item_neighbor_options':[2],'default_topic':'Drama'}})
            self.assertEqual(status,202)
            for _ in range(100):
                task=self.service.status(reply['graph_task_id'])
                if task['status'] in ('complete','failed'):break
                time.sleep(.05)
            self.assertEqual(task['status'],'complete',task)
            self.assertEqual(task['source_task_id'],'111111111111')
        finally:httpd.shutdown();httpd.server_close();thread.join(timeout=2)
