"""Build a provenance-bearing SQLite graph from verified upstream artifacts.

Every entity/relationship records graph version, training cutoff and an FK to
source metadata. Static attributes are dataset-snapshot observations, not proven
historical truth. Held-out ratings are never inserted into this database.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import joblib
import numpy as np

from analysis_pipeline import verify_analysis_manifest
from movielens_agent.analysis.common import load_dataset
from movielens_agent.graph import GRAPH_SCHEMA_VERSION
from movielens_agent.storage.artifacts import file_sha256


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


@contextmanager
def open_graph(path):
    # Query tools cannot mutate published graph facts.
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def verified_inputs(analysis_dir):
    analysis_dir = Path(analysis_dir).resolve()
    manifest = verify_analysis_manifest(analysis_dir)
    source = manifest['source']
    data = load_dataset(source['source_dir'])
    report = read_json(analysis_dir / 'report.json')
    profiles = read_json(analysis_dir / 'profiles.json')
    coordinates = read_json(analysis_dir / 'coordinates.json')
    models = joblib.load(analysis_dir / 'models.joblib')
    if profiles.get('T1') != data.t1:
        raise ValueError('迭代二画像的训练截止时间与来源不一致。')
    if set(models['classifiers']) != {'logistic_regression', 'decision_tree'}:
        raise ValueError('迭代二分类模型不完整。')
    train = data.split['train']
    counts = np.bincount(data.user_ids[train], minlength=max(data.users) + 1)
    if not np.array_equal(counts, models['frozen']['user_count']):
        raise ValueError('迭代二冻结用户历史不符合训练期评分。')
    expected_pairs = np.unique((data.user_ids[train].astype(np.uint64) << 32) |
                               data.movie_ids[train].astype(np.uint64))
    if not np.array_equal(expected_pairs, models['known_training_pairs']):
        raise ValueError('迭代二已知评分对与训练期不一致。')
    users = {row['user_id']: row for row in profiles['users']}
    coords = {row['user_id']: row for row in coordinates['users']}
    expected_users = {int(uid) for uid in np.flatnonzero(counts >= 20)}
    if set(users) != expected_users or set(coords) != expected_users:
        raise ValueError('迭代二画像/坐标的用户覆盖不符合训练期历史。')
    for uid, row in users.items():
        if row['train_ratings'] != int(counts[uid]) or len(row['feature_vector']) != 37:
            raise ValueError('迭代二画像历史数或维数不一致。')
        for algorithm in ('pca', 'nmf'):
            if len(coords[uid][algorithm]) != report['reduction']['algorithms'][algorithm]['actual_dimensions']:
                raise ValueError('迭代二降维坐标与报告维数不一致。')
    version_material = {'schema': GRAPH_SCHEMA_VERSION,
                        'source_manifest_sha256': file_sha256(data.source_dir / 'manifest.json'),
                        'analysis_manifest_sha256': file_sha256(analysis_dir / 'manifest.json'),
                        'T1': data.t1, 'T2': data.t2,
                        'static_policy': 'only entities observed in training; dataset snapshot, not timestamped attributes'}
    version = hashlib.sha256(json_text(version_material).encode()).hexdigest()[:20]
    return {'data': data, 'analysis_dir': analysis_dir, 'analysis_manifest': manifest,
            'analysis_report': report, 'profiles': users, 'coordinates': coords,
            'graph_version': version, 'version_material': version_material}


def build_graph(path, inputs):
    data = inputs['data']; report = inputs['analysis_report']
    version = inputs['graph_version']; cutoff = data.t1
    train = data.split['train']
    train_users = set(map(int, data.user_ids[train]))
    train_movies = set(map(int, data.movie_ids[train]))
    genres = sorted({g for mid in train_movies for g in data.movies[mid]['genres']})
    markers = {'users': set(), 'movies': set()}
    uncertain = data.source_dir / 'unresolved_conflicts.jsonl'
    if uncertain.is_file():
        with uncertain.open(encoding='utf-8') as input_stream:
            for line in input_stream:
                row = json.loads(line)
                if row['table'] in markers:
                    markers[row['table']].add(int(row['business_key']))
    user_metadata = {}
    with (data.source_dir / 'users_clean.dat').open(encoding='utf-8') as input_stream:
        for line in input_stream:
            uid, gender, age, occupation, zipcode = line.rstrip('\n').split('::')
            user_metadata[int(uid)] = {'gender': gender, 'age_band': int(age),
                                       'occupation': int(occupation), 'zipcode': zipcode,
                                       'verified_real_world': False}
    path = Path(path)
    if path.exists():
        raise FileExistsError('图谱文件已存在，不能覆盖已发布事实。')
    db = sqlite3.connect(path)
    try:
        db.executescript('''
          PRAGMA foreign_keys=ON;
          CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
          CREATE TABLE provenance(id TEXT PRIMARY KEY,source TEXT NOT NULL,source_sha256 TEXT NOT NULL,
             source_version TEXT NOT NULL,kind TEXT NOT NULL,training_cutoff INTEGER NOT NULL);
          CREATE TABLE entities(id TEXT PRIMARY KEY,type TEXT NOT NULL,label TEXT NOT NULL,
             attributes TEXT NOT NULL,provenance_id TEXT NOT NULL REFERENCES provenance(id),
             training_cutoff INTEGER NOT NULL,graph_version TEXT NOT NULL);
          CREATE TABLE relations(id TEXT PRIMARY KEY,source TEXT NOT NULL REFERENCES entities(id),
             target TEXT NOT NULL REFERENCES entities(id),type TEXT NOT NULL,rating INTEGER,timestamp INTEGER,
             provenance_id TEXT NOT NULL REFERENCES provenance(id),training_cutoff INTEGER NOT NULL,graph_version TEXT NOT NULL);
        ''')
        clean_version = data.source_manifest['clean_data_version']
        for table in ('users', 'movies', 'ratings'):
            source = data.source_dir / f'{table}_clean.dat'
            db.execute('INSERT INTO provenance VALUES(?,?,?,?,?,?)',
                       ('raw_' + table, str(source), file_sha256(source), clean_version,
                        'observed_dataset_record', cutoff))
        for name in ('profiles', 'coordinates'):
            source = inputs['analysis_dir'] / (name + '.json')
            db.execute('INSERT INTO provenance VALUES(?,?,?,?,?,?)',
                       (name, str(source), file_sha256(source), report['analysis_version'],
                        'algorithm_derived', cutoff))
        for algorithm, detail in report['clustering']['algorithms'].items():
            source = inputs['analysis_dir'] / 'profiles.json'
            db.execute('INSERT INTO provenance VALUES(?,?,?,?,?,?)',
                       ('cluster_' + algorithm, str(source), file_sha256(source), detail['model_version'],
                        'algorithm_derived', cutoff))
        def entity(eid, kind, label, attributes, provenance):
            db.execute('INSERT INTO entities VALUES(?,?,?,?,?,?,?)',
                       (eid, kind, label, json_text(attributes), provenance, cutoff, version))
        for genre in genres:
            entity('genre:' + genre, 'genre', genre, {'static_snapshot': True}, 'raw_movies')
        for algorithm, detail in report['clustering']['algorithms'].items():
            for segment in detail['segments']:
                group = segment['cluster_id']
                entity(f'user_group:{algorithm}:{group}', 'user_group', f'{algorithm} 群 {group}',
                       {'algorithm': algorithm, 'cluster_id': group, 'model_version': detail['model_version'],
                        'summary': segment['summary'], 'label_scope': 'algorithm-local'}, 'cluster_' + algorithm)
        for uid in sorted(train_users):
            attrs = dict(user_metadata[uid]); attrs['unverified_conflict'] = uid in markers['users']
            if uid in inputs['profiles']:
                attrs['derived'] = {'profile': inputs['profiles'][uid], 'coordinates': inputs['coordinates'][uid],
                                    'profile_provenance': 'profiles', 'coordinate_provenance': 'coordinates',
                                    'analysis_version': report['analysis_version']}
            entity(f'user:{uid}', 'user', f'用户 {uid}', attrs, 'raw_users')
        for mid in sorted(train_movies):
            movie = data.movies[mid]
            entity(f'movie:{mid}', 'movie', movie['title'],
                   {'movie_id': mid, 'genres': movie['genres'], 'year': movie['year'],
                    'unverified_conflict': mid in markers['movies'], 'static_snapshot': True}, 'raw_movies')
        def relation(rid, source, target, kind, rating, timestamp, provenance):
            return (rid, source, target, kind, rating, timestamp, provenance, cutoff, version)
        for mid in sorted(train_movies):
            for genre in data.movies[mid]['genres']:
                db.execute('INSERT INTO relations VALUES(?,?,?,?,?,?,?,?,?)', relation(
                    f'genre:{mid}:{genre}', f'movie:{mid}', 'genre:' + genre,
                    'has_genre', None, None, 'raw_movies'))
        db.executemany('INSERT INTO relations VALUES(?,?,?,?,?,?,?,?,?)',
                       (relation(f'rating:{int(i) + 1}', f'user:{int(data.user_ids[i])}',
                        f'movie:{int(data.movie_ids[i])}', 'rated', int(data.ratings[i]),
                        int(data.timestamps[i]), 'raw_ratings') for i in train))
        for uid, profile in inputs['profiles'].items():
            for algorithm, group in profile['clusters'].items():
                db.execute('INSERT INTO relations VALUES(?,?,?,?,?,?,?,?,?)', relation(
                    f'group:{uid}:{algorithm}', f'user:{uid}', f'user_group:{algorithm}:{group}',
                    'member_of_user_group', None, None, 'cluster_' + algorithm))
        metadata = {'graph_version': version, 'schema_version': GRAPH_SCHEMA_VERSION,
                    'T1': data.t1, 'T2': data.t2, 'version_material': inputs['version_material'],
                    'classification_models': {name: {'model_version': detail['model_version'], 'params': detail['params']}
                                              for name, detail in report['classification']['algorithms'].items()},
                    'static_attribute_policy': 'Only training-observed users/movies; dataset snapshot without attribute effective times.',
                    'user_attribute_limit': 'User-supplied attributes and equal-frequency conflicts are unverified.'}
        db.executemany('INSERT INTO metadata VALUES(?,?)', ((key, json_text(value)) for key, value in metadata.items()))
        db.executescript('CREATE INDEX relations_source ON relations(source); CREATE INDEX relations_target ON relations(target); CREATE INDEX relations_type ON relations(type);')
        db.commit()
    finally:
        db.close()
    audit = validate_graph(path, version, cutoff)
    audit['coverage'] = {'known_users': len(data.users), 'training_users': len(train_users),
                         'known_movies': len(data.movies), 'training_movies': len(train_movies),
                         'profiled_training_users': len(inputs['profiles']),
                         'users_excluded_no_training_history': len(data.users) - len(train_users),
                         'movies_excluded_no_training_history': len(data.movies) - len(train_movies),
                         'training_ratings': len(train), 'validation_ratings_excluded': len(data.split['validation']),
                         'test_ratings_excluded': len(data.split['test']),
                         'unverified_user_conflicts_in_graph': len(train_users & markers['users']),
                         'unverified_movie_conflicts_in_graph': len(train_movies & markers['movies'])}
    return audit


def validate_graph(path, version, cutoff):
    with open_graph(path) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('知识图谱数据库或关系引用损坏。')
        metadata = {row['key']: json.loads(row['value']) for row in db.execute('SELECT * FROM metadata')}
        if metadata['graph_version'] != version or metadata['T1'] != cutoff:
            raise ValueError('知识图谱版本或训练截止不匹配。')
        for table in ('entities', 'relations'):
            invalid = db.execute(f'SELECT COUNT(*) FROM {table} WHERE graph_version!=? OR training_cutoff!=?',
                                 (version, cutoff)).fetchone()[0]
            missing = db.execute(f'SELECT COUNT(*) FROM {table} e LEFT JOIN provenance p ON e.provenance_id=p.id '
                                 'WHERE p.id IS NULL OR p.training_cutoff!=?', (cutoff,)).fetchone()[0]
            if invalid or missing:
                raise ValueError('实体/关系缺失有效来源、版本或训练截止。')
        bad_ratings = db.execute("SELECT COUNT(*) FROM relations WHERE type='rated' AND "
                                 '(timestamp IS NULL OR timestamp>? OR rating NOT BETWEEN 1 AND 5)', (cutoff,)).fetchone()[0]
        if bad_ratings:
            raise ValueError('知识图谱含有训练期外评分或非法评分。')
        entities = {row[0]: row[1] for row in db.execute('SELECT type,COUNT(*) FROM entities GROUP BY type')}
        relations = {row[0]: row[1] for row in db.execute('SELECT type,COUNT(*) FROM relations GROUP BY type')}
        if not {'user', 'movie', 'genre'}.issubset(entities) or not {'rated', 'has_genre'}.issubset(relations):
            raise ValueError('知识图谱缺少必需实体或关系。')
        return {'status': 'verified', 'graph_version': version, 'training_cutoff': cutoff,
                'entity_counts': entities, 'relation_counts': relations,
                'max_rating_timestamp': db.execute("SELECT MAX(timestamp) FROM relations WHERE type='rated'").fetchone()[0],
                'invalid_records': 0, 'dangling_relations': 0,
                'provenance_types': [row[0] for row in db.execute('SELECT DISTINCT kind FROM provenance')]}


def graph_relation(path, relation_id):
    with open_graph(path) as db:
        row=db.execute('SELECT * FROM relations WHERE id=?',(relation_id,)).fetchone()
        if row is None:
            return {'status':'unknown_id','reason':'目标关系不存在于训练期知识图谱。','relation_id':relation_id}
        relation=dict(row)
        relation['provenance']=dict(db.execute('SELECT * FROM provenance WHERE id=?',(relation['provenance_id'],)).fetchone())
        endpoints={key:dict(db.execute('SELECT id,type,label FROM entities WHERE id=?',(relation[key],)).fetchone()) for key in ('source','target')}
        return {'status':'completed','relation':relation,'endpoints':endpoints}


def graph_node(path, entity_id, limit=40):
    with open_graph(path) as db:
        row = db.execute('SELECT * FROM entities WHERE id=?', (entity_id,)).fetchone()
        if row is None:
            return {'status': 'unknown_id', 'reason': '目标实体不存在于训练期知识图谱。', 'entity_id': entity_id}
        node = dict(row); node['attributes'] = json.loads(node['attributes'])
        node['provenance'] = dict(db.execute('SELECT * FROM provenance WHERE id=?', (node['provenance_id'],)).fetchone())
        if 'derived' in node['attributes']:
            node['derived_provenance'] = [dict(r) for r in db.execute(
                "SELECT * FROM provenance WHERE id IN ('profiles','coordinates','cluster_kmeans','cluster_agglomerative')")]
        relations = [dict(r) for r in db.execute('SELECT * FROM relations WHERE source=? OR target=? ORDER BY id LIMIT ?',
                                                (entity_id, entity_id, limit))]
        ids = list(dict.fromkeys([entity_id] + [value for r in relations for value in (r['source'], r['target'])]))
        nodes = [dict(db.execute('SELECT id,type,label FROM entities WHERE id=?', (eid,)).fetchone()) for eid in ids]
        return {'status': 'completed', 'node': node, 'relations': relations,
                'visualization': {'nodes': nodes, 'edges': relations, 'scope': 'bounded ego graph'},
                'total_relations': db.execute('SELECT COUNT(*) FROM relations WHERE source=? OR target=?',
                                             (entity_id, entity_id)).fetchone()[0]}
