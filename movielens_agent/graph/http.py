"""Small HTTP adapter; graph computation and verification stay outside HTTP."""
import json
from urllib.parse import parse_qs, urlparse

from .pipeline import GRAPH_TOOLS, verify_graph_manifest
from .service import PUBLIC_FILES


def handle_get(handler, path, service):
    if not path.startswith('/api/graph/'):
        return False
    pieces = path.strip('/').split('/')
    try:
        if path == '/api/graph/tools':
            handler.send_json({'tools': [{'tool_id': tool, 'family': family, 'algorithm': algorithm}
                                         for tool, (family, algorithm) in GRAPH_TOOLS.items()]})
        elif path == '/api/graph/tasks':
            handler.send_json({'tasks': service.tasks()})
        elif len(pieces) >= 4 and pieces[:3] == ['api', 'graph', 'tasks']:
            task_id = pieces[3]; task = service.status(task_id, verify=True)
            if not task:
                handler.send_json({'error': 'graph task not found'}, 404)
            elif len(pieces) == 4:
                handler.send_json(task)
            elif len(pieces) == 5 and pieces[4] == 'report':
                handler.send_json(service.report(task_id))
            elif len(pieces) == 5 and pieces[4] in ('browse','entities'):
                parameters=parse_qs(urlparse(handler.path).query,keep_blank_values=True)
                value=lambda name,default=None:parameters.get(name,[default])[0]
                context={'source_task_id':value('source_task_id'),'analysis_task_id':value('analysis_task_id')}
                if pieces[4]=='browse':
                    relations=value('relations')
                    unresolved=value('include_unresolved','false')
                    if unresolved not in ('true','false'):raise ValueError('include_unresolved 仅支持 true 或 false。')
                    handler.send_json(service.query('knowledge_graph',task_id,**context,view='browse',
                        entity_id=value('entity_id') or None,node_limit=int(value('node_limit','65')),
                        min_rating=int(value('min_rating','1')),hops=int(value('hops','2')),
                        relation_types=None if relations is None else [kind for kind in relations.split(',') if kind],
                        include_unresolved=unresolved=='true'))
                else:
                    handler.send_json(service.query('knowledge_graph',task_id,**context,view='search',
                        search=value('q',''),entity_type=value('type') or None,search_limit=int(value('limit','12'))))
            elif len(pieces) == 5 and pieces[4] == 'node':
                parameters = parse_qs(urlparse(handler.path).query)
                entity_id = parameters.get('entity_id', [''])[0]
                limit=int(parameters.get('limit',['45'])[0])
                handler.send_json(service.query('knowledge_graph', task_id, entity_id=entity_id, limit=limit))
            elif len(pieces) == 5 and pieces[4] == 'relation':
                parameters=parse_qs(urlparse(handler.path).query)
                handler.send_json(service.query('knowledge_graph',task_id,relation_id=parameters.get('relation_id',[''])[0]))
            elif len(pieces) == 6 and pieces[4] == 'queries':
                handler.send_json(service.registered_query(task_id, pieces[5]))
            elif len(pieces) in (5, 6) and pieces[4] == 'artifacts':
                selected, error = service.resolve(task_id)
                if error:
                    raise ValueError(error['reason'])
                output = service.base/selected
                manifest = verify_graph_manifest(output)
                if len(pieces) == 5:
                    handler.send_json({'graph_task_id': selected, 'artifacts': [
                        {**item, 'url': f'/api/graph/tasks/{selected}/artifacts/{item["name"]}'}
                        for item in manifest['artifacts'] if item['name'] in PUBLIC_FILES] + [
                        {'name': 'manifest.json', 'url': f'/api/graph/tasks/{selected}/artifacts/manifest.json'}]})
                elif pieces[5] not in PUBLIC_FILES:
                    handler.send_json({'error': 'artifact not available'}, 404)
                else:
                    body = (output/pieces[5]).read_bytes()
                    handler.send_response(200); handler.send_header('Content-Type', 'application/json; charset=utf-8')
                    handler.send_header('Content-Length', str(len(body))); handler.end_headers();handler.wfile.write(body)
            else:
                handler.send_json({'error': 'graph endpoint not found'}, 404)
        else:
            handler.send_json({'error': 'graph endpoint not found'}, 404)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        handler.send_json({'status': 'unavailable', 'error': 'graph_unavailable', 'reason': str(error)}, 409)
    return True


def handle_post(handler, path, body, service, latest_analysis):
    if path == '/api/graph/tasks':
        source = body.get('source_task_id')
        analysis = body.get('analysis_task_id') or latest_analysis(source)
        result = service.start(analysis, body.get('graph_config'), source)
        handler.send_json(result, 202 if result.get('status') == 'queued' else 409)
    else:
        pieces = path.strip('/').split('/')
        if len(pieces) == 5 and pieces[:3] == ['api', 'graph', 'tasks'] and pieces[4] == 'query':
            if body.get('graph_task_id') not in (None, pieces[3]):
                handler.send_json({'status': 'invalid_request', 'reason': '路径与请求中的图任务 ID 不一致。'}, 409)
                return
            family = body.get('task', 'knowledge_graph')
            arguments = {key: value for key, value in body.items()
                         if key not in {'task', 'source_task_id', 'analysis_task_id', 'graph_task_id'}}
            result = service.query(family, pieces[3], body.get('source_task_id'), body.get('analysis_task_id'), **arguments)
            handler.send_json(result)
        else:
            handler.send_json({'error': 'graph endpoint not found'}, 404)
