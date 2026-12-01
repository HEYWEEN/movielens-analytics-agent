"""Bounded, read-only exploration of the published knowledge graph."""
from collections import Counter, defaultdict, deque
from pathlib import Path

from .knowledge import open_graph
from .display_metadata import load_catalog


ENTITY_TYPES = frozenset({'user', 'movie', 'genre', 'user_group'})
RELATION_TYPES = frozenset({'rated', 'has_genre', 'member_of_user_group'})
MAX_EDGES = 2000


def search_entities(path, query='', entity_type=None, limit=12, resolved_ids=None):
    if entity_type is not None and (not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES):
        raise ValueError('未登记的实体类型。')
    if not isinstance(query, str) or len(query) > 120:
        raise ValueError('实体搜索最多120个字符。')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 30:
        raise ValueError('搜索数量须为1到30。')
    query = query.strip()
    exact = f'{entity_type}:{query}' if entity_type and ':' not in query else query
    pattern = '%' + query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    conditions = ['(id LIKE ? ESCAPE \'\\\' OR label LIKE ? ESCAPE \'\\\')']
    parameters = [pattern, pattern]
    if resolved_ids:
        conditions[0] = '(' + conditions[0] + ' OR id IN (' + ','.join('?' for _ in resolved_ids) + '))'
        parameters.extend(resolved_ids)
    if entity_type:
        conditions.append('type=?'); parameters.append(entity_type)
    with open_graph(path) as db:
        rows = db.execute('SELECT id,type,label,json_extract(attributes,\'$.unverified_conflict\') AS metadata_conflict '
                          'FROM entities WHERE ' + ' AND '.join(conditions) +
                          ' ORDER BY CASE WHEN id=? THEN 0 ELSE 1 END,label,id LIMIT ?',
                          [*parameters, exact, limit]).fetchall()
    return {'status': 'completed', 'entities': [dict(row) for row in rows], 'search': query}


def browse_graph(path, entity_id=None, node_limit=65, min_rating=1, relation_types=None, hops=2, include_unresolved=False):
    if isinstance(node_limit, bool) or not isinstance(node_limit, int) or not 10 <= node_limit <= 200:
        raise ValueError('节点上限须为10到200。')
    if isinstance(min_rating, bool) or not isinstance(min_rating, int) or not 1 <= min_rating <= 5:
        raise ValueError('最低评分须为1到5。')
    if isinstance(hops, bool) or not isinstance(hops, int) or hops not in (1, 2):
        raise ValueError('关联范围仅支持一跳或两跳。')
    if not isinstance(include_unresolved, bool):
        raise ValueError('include_unresolved 必须为布尔值。')
    if relation_types is None:
        relation_types = ['has_genre', 'rated']
    if not isinstance(relation_types, list) or any(not isinstance(kind, str) or kind not in RELATION_TYPES for kind in relation_types):
        raise ValueError('包含未登记的关系类型。')
    relation_types = sorted(set(relation_types))
    if entity_id is not None and (not isinstance(entity_id, str) or not entity_id.strip() or len(entity_id) > 120):
        raise ValueError('请输入有效的实体ID。')
    entity_id = entity_id.strip() if entity_id is not None else None

    with open_graph(path) as db:
        catalog = load_catalog(Path(path).parent)
        resolved = set(catalog['payload']['movies']) if catalog else set()
        excluded = [row['id'] for row in db.execute("SELECT id FROM entities WHERE type='movie' AND json_extract(attributes,'$.unverified_conflict')=1")
                    if row['id'].split(':',1)[1] not in resolved] if not include_unresolved else []
        if entity_id in excluded:
            return {'status':'metadata_conflict','entity_id':entity_id,
                    'reason':'该电影的片名冲突尚无参考核对记录，可打开“含未核验电影”查看原始记录。'}
        fields = "id,type,label,training_cutoff,graph_version,json_extract(attributes,'$.unverified_conflict') AS metadata_conflict"
        if entity_id:
            center = db.execute('SELECT ' + fields + ' FROM entities WHERE id=?', (entity_id,)).fetchone()
            if center is None:
                return {'status': 'unknown_id', 'entity_id': entity_id,
                        'reason': '目标实体不存在于当前训练期知识图谱。'}
            roots = [dict(center)]
        else:
            roots = [dict(row) for row in db.execute('SELECT ' + fields + " FROM entities WHERE type='user' ORDER BY id LIMIT 3")]

        selected = {row['id']: {**row, 'distance': 0, 'connections': 0} for row in roots}
        candidates = dict(selected)
        counts = Counter(row['type'] for row in selected.values())
        allowed = set()
        for kind, types in [('rated', {'user', 'movie'}), ('has_genre', {'movie', 'genre'}),
                            ('member_of_user_group', {'user', 'user_group'})]:
            if kind in relation_types: allowed |= types
        weights = {'user': .25, 'movie': .55, 'genre': .17, 'user_group': .03}
        total = sum(weights[kind] for kind in allowed) or 1
        quotas = {kind: max(counts[kind], int(node_limit * weights[kind] / total)) if kind in allowed else counts[kind]
                  for kind in ENTITY_TYPES}
        while sum(quotas.values()) > node_limit:
            kind = max(sorted(quotas), key=lambda key: quotas[key] - counts[key]); quotas[kind] -= 1
        while sum(quotas.values()) < node_limit and allowed:
            kind = min(sorted(allowed), key=lambda key: quotas[key] / weights[key]); quotas[kind] += 1

        def relation_filter():
            if not relation_types: return '0', []
            return 'r.type IN (' + ','.join('?' for _ in relation_types) + ") AND (r.type!='rated' OR r.rating>=?)", [*relation_types, min_rating]

        frontier = list(selected)
        candidate_limit_hit = False
        for distance in range(1, hops + 1):
            if not frontier or not relation_types: break
            marks = ','.join('?' for _ in frontier)
            known = list(selected); known_marks = ','.join('?' for _ in known)
            condition, values = relation_filter()
            exclusion = ' AND e.id NOT IN (' + ','.join('?' for _ in excluded) + ')' if excluded else ''
            rows = db.execute(
                f'WITH adjacent AS (SELECT CASE WHEN r.source IN ({marks}) THEN r.target ELSE r.source END AS neighbor,'
                f'r.id,r.timestamp FROM relations r WHERE (r.source IN ({marks}) OR r.target IN ({marks})) AND {condition}) '
                'SELECT e.id,e.type,e.label,e.training_cutoff,e.graph_version,'
                "json_extract(e.attributes,'$.unverified_conflict') AS metadata_conflict,COUNT(*) AS connections,"
                'MAX(COALESCE(a.timestamp,0)) AS latest FROM adjacent a JOIN entities e ON e.id=a.neighbor '
                f'WHERE e.id NOT IN ({known_marks})' + exclusion + ' GROUP BY e.id '
                "ORDER BY CASE WHEN e.type IN ('genre','user_group') THEN 0 ELSE 1 END,connections DESC,latest DESC,e.id LIMIT 4000",
                [*frontier, *frontier, *frontier, *values, *known, *excluded]).fetchall()
            candidate_limit_hit |= len(rows) == 4000
            frontier = []
            for row in rows:
                candidate = {**dict(row), 'distance': distance}
                previous = candidates.get(candidate['id'])
                if previous: candidate['distance'] = min(previous['distance'], distance)
                candidates[candidate['id']] = candidate
                kind = candidate['type']
                if len(selected) < node_limit and counts[kind] < quotas[kind]:
                    selected[candidate['id']] = candidate; counts[kind] += 1; frontier.append(candidate['id'])

        # Spare capacity goes to actual discovered neighbors, never fabricated nodes.
        spare_priority={'genre':0,'user_group':1,'movie':2,'user':3}
        for candidate in sorted(candidates.values(), key=lambda row: (spare_priority[row['type']],-row['connections'],row['distance'],row['id'])):
            if len(selected) >= node_limit: break
            if candidate['id'] not in selected:
                selected[candidate['id']] = candidate

        ids = list(selected); marks = ','.join('?' for _ in ids)
        condition, values = relation_filter()
        rows = [dict(row) for row in db.execute(
            f'SELECT r.* FROM relations r WHERE r.source IN ({marks}) AND r.target IN ({marks}) AND {condition} '
            "ORDER BY CASE r.type WHEN 'has_genre' THEN 0 WHEN 'member_of_user_group' THEN 1 ELSE 2 END,"
            'r.rating DESC,r.timestamp DESC,r.id', [*ids, *ids, *values])] if ids else []

        # When the induced subgraph is dense, retain a genuine spanning forest
        # before bounding the remaining displayed edges.
        if len(rows) > MAX_EDGES:
            adjacent = defaultdict(list)
            for row in rows:
                adjacent[row['source']].append(row); adjacent[row['target']].append(row)
            seen = {row['id'] for row in roots}; queue = deque(seen); required = {}
            while queue:
                current = queue.popleft()
                for row in adjacent[current]:
                    neighbor = row['target'] if row['source'] == current else row['source']
                    if neighbor not in seen:
                        seen.add(neighbor); queue.append(neighbor); required[row['id']] = row
            displayed = list(required.values())
            displayed.extend(row for row in rows if row['id'] not in required)
            displayed = displayed[:MAX_EDGES]
        else:
            displayed = rows

        degree = Counter(endpoint for row in displayed for endpoint in (row['source'], row['target']))
        nodes = [{**row, 'displayed_degree': degree[row['id']]} for row in selected.values()]
        return {'status': 'completed', 'view_version': 'kg-browser-v2',
                'center_id': entity_id, 'root_ids': [row['id'] for row in roots],
                'visualization': {'nodes': nodes, 'edges': displayed, 'scope': 'bounded actual training knowledge graph'},
                'displayed_nodes': len(nodes), 'displayed_relations': len(displayed),
                'scope': {'hops': hops, 'node_limit': node_limit, 'min_rating': min_rating,
                          'relation_types': relation_types, 'candidate_nodes_examined': len(candidates),
                          'include_unresolved': include_unresolved, 'excluded_unresolved_movies': len(excluded),
                          'node_limit_reached': len(candidates) > len(nodes) or candidate_limit_hit,
                          'induced_relations': len(rows), 'omitted_relations': len(rows) - len(displayed),
                          'edge_limit': MAX_EDGES}}
