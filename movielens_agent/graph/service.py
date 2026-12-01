"""Durable graph jobs share the application's expensive-task semaphore."""
import json
import re
import threading
import traceback
import uuid
from pathlib import Path

from analysis_pipeline import verify_analysis_manifest
from movielens_agent.storage.task_store import TaskStore
from .pipeline import normalize_graph_config, run_graph, verify_graph_manifest
from .knowledge import read_json
from .display_metadata import decorate_display
from . import queries

ID = re.compile(r'[0-9a-f]{12}\Z')
PUBLIC_FILES = frozenset({'report.json', 'communities.json', 'links.json', 'manifest.json'})


class GraphService:
    def __init__(self, runs_dir, semaphore):
        self.runs_dir = Path(runs_dir)
        self.base = self.runs_dir / 'iteration3'
        self.store = TaskStore(self.runs_dir / 'graph_tasks.sqlite3')
        self.semaphore = semaphore
        self.base.mkdir(parents=True, exist_ok=True)
        # CLI-produced publications remain usable after starting the web service.
        for path in sorted(self.base.iterdir()):
            if not ID.fullmatch(path.name) or self.store.get(path.name) or not (path/'manifest.json').is_file():
                continue
            try:
                manifest = verify_graph_manifest(path)
            except (OSError, ValueError, KeyError):
                continue
            self.store.put({'task_id': path.name, 'graph_task_id': path.name, 'status': 'complete',
                'stage': 'complete', 'progress': '图谱及六算法已发布', 'events': [],
                'analysis_task_id': manifest['source']['analysis_task_id'], 'source_task_id': manifest['source']['task_id'],
                'graph_version': manifest['graph_version'], 'projection_version': manifest['projection_version']})

    def tasks(self, source_task_id=None, analysis_task_id=None, limit=20):
        with self.store._connect() as db:
            rows = db.execute('SELECT payload FROM tasks ORDER BY created_at DESC,rowid DESC').fetchall()
        tasks = [json.loads(row[0]) for row in rows]
        return [task for task in tasks if (not source_task_id or task['source_task_id'] == source_task_id)
                and (not analysis_task_id or task['analysis_task_id'] == analysis_task_id)][:limit]

    def latest(self, source_task_id=None, analysis_task_id=None):
        tasks = self.tasks(source_task_id, analysis_task_id, 1)
        return tasks[0]['task_id'] if tasks else None

    def status(self, task_id, verify=False):
        task = self.store.get(task_id) if ID.fullmatch(str(task_id)) else None
        if task and task['status'] == 'complete' and verify:
            try:
                verify_graph_manifest(self.base/task_id)
            except (OSError, ValueError, KeyError) as error:
                return {**task, 'status': 'unavailable', 'error': str(error), 'progress': '图谱产物或前置依赖已失效'}
        return task

    def start(self, analysis_task_id, config=None, source_task_id=None):
        try:
            config = normalize_graph_config(config)
            if not ID.fullmatch(str(analysis_task_id)):
                raise ValueError('需要已完成的迭代二任务 ID，不能在前置结果缺失时构图。')
            analysis = verify_analysis_manifest(self.runs_dir/'iteration2'/analysis_task_id)
            if source_task_id and analysis['source']['task_id'] != source_task_id:
                raise ValueError('迭代二结果与所选清洗来源不一致。')
        except (OSError, ValueError, KeyError) as error:
            return {'status': 'unavailable', 'error': 'graph_input_unavailable', 'reason': str(error)}
        task_id = uuid.uuid4().hex[:12]
        self.store.put({'task_id': task_id, 'graph_task_id': task_id, 'source_task_id': analysis['source']['task_id'],
            'analysis_task_id': analysis_task_id, 'status': 'queued', 'stage': 'queued',
            'progress': '等待构建和验证图谱', 'graph_config': config, 'events': []})
        threading.Thread(target=self._run, args=(task_id,), daemon=True).start()
        return {'status': 'queued', 'graph_task_id': task_id, 'analysis_task_id': analysis_task_id,
                'source_task_id': analysis['source']['task_id'], 'reply': '图谱任务已提交，验证完成前不能查询上层结果。'}

    def _run(self, task_id):
        with self.semaphore:
            task = self.store.get(task_id)
            def progress(stage, message):
                task = self.store.get(task_id)
                events = task.get('events', []) + [{'stage': stage, 'message': message}]
                self.store.update(task_id, status='running', stage=stage, progress=message, events=events)
            try:
                report = run_graph(self.runs_dir/'iteration2'/task['analysis_task_id'], self.base/task_id,
                                   task['graph_config'], on_progress=progress)
                self.store.update(task_id, status='complete', stage='complete', progress='图谱与六算法已发布',
                                  graph_version=report['graph_version'], projection_version=report['projection_version'])
            except Exception as error:
                task = self.store.get(task_id)
                self.store.update(task_id, status='failed', failed_stage=task.get('stage'),
                                  progress='图任务失败', error=str(error), detail=traceback.format_exc(limit=3))

    def resolve(self, graph_task_id=None, source_task_id=None, analysis_task_id=None):
        task_id = graph_task_id or self.latest(source_task_id, analysis_task_id)
        task = self.status(task_id)
        if not task:
            return None, {'status': 'unavailable', 'error': 'graph_missing', 'reason': '当前来源尚无知识图谱，请先构建并校验图谱。'}
        if (source_task_id and task['source_task_id'] != source_task_id) or (
            analysis_task_id and task['analysis_task_id'] != analysis_task_id):
            return None, {'status': 'unavailable', 'error': 'graph_source_mismatch', 'reason': '所选图谱与当前清洗或分析来源不一致。'}
        if task['status'] != 'complete':
            return None, {'status': 'unavailable', 'error': 'graph_not_ready',
                          'reason': task.get('error') or task['progress'], 'graph_task_id': task_id}
        try:
            verify_graph_manifest(self.base/task_id)
        except (OSError, ValueError, KeyError) as error:
            return None, {'status': 'unavailable', 'error': 'graph_invalid', 'reason': str(error)}
        return task_id, None

    def query(self, family, graph_task_id=None, source_task_id=None, analysis_task_id=None, **arguments):
        task_id, error = self.resolve(graph_task_id, source_task_id, analysis_task_id)
        if error:
            return {**error, 'task': family, 'graph_task_id': error.get('graph_task_id', graph_task_id)}
        functions = {'knowledge_graph': queries.inspect_graph, 'recommendation': queries.recommend,
                     'community': queries.communities, 'link_analysis': queries.links}
        if family not in functions:
            return {'status': 'invalid_request', 'reason': '未登记的图任务类别。'}
        try:
            result = functions[family](self.base/task_id, **arguments)
            result.setdefault('task', family)
            result.setdefault('graph_task_id', task_id)
            return decorate_display(result, self.base/task_id)
        except TypeError:
            return {'status': 'invalid_request', 'reason': '图任务包含不支持或缺失的参数。'}
        except ValueError as error:
            return {'status':'unavailable','reason':str(error)}

    def report(self, task_id):
        task_id, error = self.resolve(task_id)
        if error:
            raise ValueError(error['reason'])
        return read_json(self.base/task_id/'report.json')

    def registered_query(self, task_id, query_id):
        task_id, error = self.resolve(task_id)
        if error:
            raise ValueError(error['reason'])
        if not re.fullmatch(r'[0-9a-f]{24}', str(query_id)):
            raise ValueError('查询 ID 无效。')
        record = read_json(self.base/task_id/'queries'/(query_id+'.json'))
        import hashlib
        from .knowledge import json_text
        if hashlib.sha256(json_text(record['result']).encode()).hexdigest() != record['result_sha256']:
            raise ValueError('查询结果摘要不匹配。')
        if record['result'].get('graph_version') not in (None, self.status(task_id)['graph_version']):
            raise ValueError('查询结果图谱版本不匹配。')
        return decorate_display(record['result'], self.base/task_id)

    def read_result(self, graph_task_id, query_id, source_task_id=None, analysis_task_id=None,
                    algorithm=None, rank=None, movie_id=None):
        """Retrieve evidence from a named, verified query; never rerun or use a global latest result."""
        task_id, error = self.resolve(graph_task_id, source_task_id, analysis_task_id)
        if error:
            return {**error, 'task': 'graph_evidence'}
        if rank is not None and (isinstance(rank, bool) or not isinstance(rank, int) or rank < 1):
            return {'status': 'invalid_request', 'task': 'graph_evidence', 'reason': '排名必须为正整数。'}
        try:
            original = self.registered_query(task_id, query_id)
            # JSON copy preserves the immutable registered record.
            evidence = json.loads(json.dumps(original))
            if algorithm is not None:
                evidence['results'] = [row for row in evidence.get('results', []) if row.get('algorithm') == algorithm]
                if not evidence['results']:
                    raise ValueError('该查询没有所选算法的结果。')
            if movie_id is not None:
                if isinstance(movie_id, bool) or not isinstance(movie_id, int) or movie_id < 1 or evidence['task'] != 'community':
                    raise ValueError('电影社区证据需要有效的 MovieID。')
                found = []
                for row in evidence.get('results', []):
                    selected = [group for group in row.get('communities', []) if movie_id in group.get('member_movie_ids', [])]
                    if selected:
                        row['communities'] = selected
                        previous_assignment = row.get('target_assignment') or {}
                        row['target_assignment'] = {'movie_id': movie_id, 'community_id': selected[0]['community_id']}
                        if previous_assignment.get('movie_id') == movie_id and previous_assignment.get('movie_title'):
                            row['target_assignment']['movie_title'] = previous_assignment['movie_title']
                        found.append(row)
                if not found:
                    raise ValueError('该电影未出现在本次查询所登记的社区中。')
                evidence['results'] = found
            if rank is not None:
                found = []
                for row in evidence.get('results', []):
                    field = 'ranked_movies' if 'ranked_movies' in row else 'ranking'
                    chosen = [item for item in row.get(field, []) if item.get('rank') == rank]
                    if chosen:
                        original_count = row.get('returned_count', len(row.get(field, [])))
                        row[field] = chosen
                        row['original_returned_count'] = original_count
                        row['returned_count'] = len(chosen)
                        found.append(row)
                if not found:
                    raise ValueError('该查询没有所选排名；不能推测未生成的电影。')
                evidence['results'] = found
            return decorate_display({'status': 'completed', 'task': 'graph_evidence', 'original_task': original['task'],
                    'query_id': query_id, 'graph_task_id': task_id, 'graph_version': original.get('graph_version'),
                    'selection': {'algorithm': algorithm, 'rank': rank, 'movie_id': movie_id}, 'evidence': evidence,
                    'notice': '读取已登记结果及实际路径，未重新计算或改变原有条件。'},self.base/task_id)
        except (ValueError, OSError, KeyError) as exc:
            return {'status': 'unavailable', 'task': 'graph_evidence', 'reason': str(exc)}
