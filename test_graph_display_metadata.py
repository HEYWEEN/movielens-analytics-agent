from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from movielens_agent.graph import display_metadata as display
from movielens_agent.graph.exploration import browse_graph


class DisplayMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.output=Path(self.temp.name);self.catalog=self.output/'catalog.json'
        (self.output/'manifest.json').write_text(json.dumps({'graph_task_id':'fixture','graph_version':'v'}))
        payload={'publication':{'graph_task_id':'fixture','graph_version':'v'},
                 'reference':{'source':'Reference fixture','url':'https://example.test/catalog','movies_sha256':'hash'},
                 'movies':{'296':{'original_label':'Conflicting title','title':'Verified title','year':1994}}}
        self.catalog.write_text(json.dumps({'version':display.catalog_version(payload),'payload':payload}))
        replacement=patch.object(display,'CATALOG_PATH',self.catalog);replacement.start();self.addCleanup(replacement.stop)

    def test_aliases_are_bound_to_source_and_preserve_published_values(self):
        original={'status':'completed','graph_version':'v','results':[{'ranked_movies':[
            {'movie_id':296,'title':'Conflicting title','score':.25,'rank':2,'metadata_unverified':True,
             'evidence':[{'nodes':['user:1','movie:296','genre:Drama','movie:2'],
                          'historical_movie_title':'Conflicting title','metadata_unverified_entities':['movie:296','movie:2']}]}]}],
                  'visualization':{'nodes':[{'id':'movie:296','type':'movie','label':'Conflicting title','metadata_conflict':1}]}}
        before=deepcopy(original);value=display.decorate_display(original,self.output)
        movie=value['results'][0]['ranked_movies'][0]
        self.assertEqual(movie['display_title'],'Verified title');self.assertEqual(movie['title'],'Conflicting title')
        self.assertEqual(movie['evidence'][0]['historical_movie_display_title'],'Verified title')
        self.assertEqual(movie['evidence'][0]['display_metadata_unresolved_entities'],['movie:2'])
        self.assertEqual(value['visualization']['nodes'][0]['display_label'],'Verified title')
        self.assertEqual(movie['score'],.25);self.assertEqual(movie['rank'],2);self.assertTrue(movie['metadata_unverified'])
        self.assertEqual(original,before)

    def test_catalog_does_not_apply_to_another_publication_or_unrelated_label(self):
        value={'graph_version':'another','node':{'id':'movie:296','type':'movie','label':'Conflicting title'}}
        self.assertIs(display.decorate_display(value,self.output),value)
        (self.output/'manifest.json').write_text(json.dumps({'graph_task_id':'other','graph_version':'v'}))
        self.assertIsNone(display.load_catalog(self.output))

    def test_catalog_checksum_is_checked_and_search_uses_verified_names(self):
        self.assertEqual(display.resolved_search_ids(self.output,'verified','movie'),['movie:296'])
        self.assertEqual(display.resolved_search_ids(self.output,'verified','user'),[])
        self.assertEqual(display.resolved_search_ids(self.output,[],'movie'),[])
        value=json.loads(self.catalog.read_text());value['payload']['movies']['296']['title']='Tampered title'
        self.catalog.write_text(json.dumps(value))
        with self.assertRaises(ValueError):display.load_catalog(self.output)

    def test_missing_catalog_keeps_raw_flags_and_titles(self):
        self.catalog.unlink();value={'graph_version':'v','movie_id':296,'title':'Conflicting title','metadata_unverified':True}
        self.assertIs(display.decorate_display(value,self.output),value)

    def test_default_graph_excludes_derived_groups_and_unresolved_movies(self):
        self.catalog.unlink();path=self.output/'knowledge.sqlite3'
        with sqlite3.connect(path) as db:
            db.executescript('CREATE TABLE entities(id TEXT PRIMARY KEY,type TEXT,label TEXT,training_cutoff INTEGER,graph_version TEXT,attributes TEXT);'
                             'CREATE TABLE relations(id TEXT,source TEXT,target TEXT,type TEXT,rating INTEGER,timestamp INTEGER);')
            db.executemany('INSERT INTO entities VALUES(?,?,?,?,?,?)',[
                ('user:1','user','User',20,'v','{}'),('movie:1','movie','Clean',20,'v','{}'),
                ('movie:2','movie','Unresolved',20,'v','{"unverified_conflict":true}'),
                ('genre:Drama','genre','Drama',20,'v','{}'),('user_group:kmeans:0','user_group','Group',20,'v','{}')])
            db.executemany('INSERT INTO relations VALUES(?,?,?,?,?,?)',[
                ('r:1','user:1','movie:1','rated',5,10),('r:2','user:1','movie:2','rated',5,10),
                ('g:1','movie:1','genre:Drama','has_genre',None,None),('g:2','movie:2','genre:Drama','has_genre',None,None),
                ('m:1','user:1','user_group:kmeans:0','member_of_user_group',None,None)])
        clean=browse_graph(path,'user:1');ids={n['id'] for n in clean['visualization']['nodes']}
        self.assertEqual(ids,{'user:1','movie:1','genre:Drama'})
        raw=browse_graph(path,'user:1',include_unresolved=True,relation_types=['rated','has_genre','member_of_user_group'])
        self.assertEqual(len(raw['visualization']['nodes']),5)
        self.assertEqual(browse_graph(path,'movie:2')['status'],'metadata_conflict')
        self.assertEqual(browse_graph(path,'movie:2',include_unresolved=True)['status'],'completed')


if __name__=='__main__':unittest.main()
