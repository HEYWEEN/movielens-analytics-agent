"""Versioned name resolution for display; published facts and scores stay intact."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path


CATALOG_PATH = Path(__file__).resolve().parents[2] / 'runs/metadata-display/catalog.json'


def catalog_version(payload):
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(body.encode()).hexdigest()[:20]


@lru_cache(maxsize=8)
def _read_catalog(path, modified, size):
    value = json.loads(Path(path).read_text())
    if value.get('version') != catalog_version(value.get('payload', {})):
        raise ValueError('片名参考核对记录摘要不一致。')
    return value


def load_catalog(output_dir):
    output = Path(output_dir)
    if not CATALOG_PATH.is_file() or not (output / 'manifest.json').is_file():
        return None
    stat = CATALOG_PATH.stat()
    value = _read_catalog(str(CATALOG_PATH), stat.st_mtime_ns, stat.st_size)
    manifest = json.loads((output / 'manifest.json').read_text())
    binding = value['payload']['publication']
    if any(binding.get(key) != manifest.get(key) for key in ('graph_task_id', 'graph_version')):
        return None
    return value


def resolved_search_ids(output_dir, query, entity_type):
    catalog = load_catalog(output_dir)
    if not catalog or entity_type not in (None, 'movie') or not isinstance(query, str) or not query.strip():
        return []
    needle = query.strip().casefold()
    return ['movie:' + mid for mid, row in catalog['payload']['movies'].items()
            if needle in row['title'].casefold()]


def decorate_display(result, output_dir):
    catalog = load_catalog(output_dir)
    if not catalog or result.get('graph_version') != catalog['payload']['publication']['graph_version']:
        return result
    movies = catalog['payload']['movies']
    reference = catalog['payload']['reference']
    evidence = {'version': catalog['version'], 'source': reference['source'],
                'url': reference['url'], 'movies_sha256': reference['movies_sha256'],
                'rule': 'same MovieID; official title occurs in course variants; genres agree',
                'scope': 'display names only; original algorithm inputs and scores unchanged'}
    value = deepcopy(result)

    def resolution(mid, original):
        row = movies.get(str(mid))
        return row if row and original in (row['original_label'], row['title']) else None

    def walk(item):
        if isinstance(item, list):
            for child in item:
                walk(child)
        elif isinstance(item, dict):
            # Walk only original fields; added provenance is not another entity.
            for child in list(item.values()):
                walk(child)
            eid = item.get('id', '')
            if item.get('type') == 'movie' and isinstance(eid, str) and eid.startswith('movie:'):
                row = resolution(eid.split(':', 1)[1], item.get('label'))
                if row:
                    item.update(display_label=row['title'], display_year=row['year'],
                                display_metadata_conflict=False, metadata_resolution=evidence)
            mid = item.get('movie_id')
            for original, display in [('title', 'display_title'), ('movie_title', 'display_movie_title')]:
                row = resolution(mid, item.get(original))
                if row:
                    item[display] = row['title']; item['metadata_resolution'] = evidence
            nodes = item.get('nodes')
            if item.get('historical_movie_title') and isinstance(nodes, list) and len(nodes) > 1:
                history = nodes[1]
                if isinstance(history, str) and history.startswith('movie:'):
                    row = resolution(history.split(':', 1)[1], item['historical_movie_title'])
                    if row:
                        item['historical_movie_display_title'] = row['title']
            if isinstance(item.get('metadata_unverified_entities'), list):
                item['display_metadata_unresolved_entities'] = [eid for eid in item['metadata_unverified_entities']
                    if not (isinstance(eid, str) and eid.startswith('movie:') and eid.split(':', 1)[1] in movies)]

    walk(value)
    value['display_metadata'] = {**evidence, 'resolved_movies': len(movies),
                                 'changed_labels': sum(row['title'] != row['original_label'] for row in movies.values())}
    return value
