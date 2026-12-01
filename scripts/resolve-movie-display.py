"""Resolve ambiguous film names against a local, checksum-verified MovieLens archive.

Outputs local research data under ignored runs/; never rewrites the published KG.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from movielens_agent.graph.display_metadata import catalog_version
from movielens_agent.graph.pipeline import verify_graph_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph', type=Path, required=True)
    parser.add_argument('--course-movies', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('runs/metadata-display/catalog.json'))
    args = parser.parse_args()
    manifest = verify_graph_manifest(args.graph)
    archive = args.reference.read_bytes()
    if hashlib.md5(archive).hexdigest() != 'c4d9eecfca2ab87c1945afe126590906':
        raise ValueError('参考包不是已登记摘要的 MovieLens 1M。')
    candidates = defaultdict(set)
    course = args.course_movies.read_bytes()
    for line in course.decode('latin-1').splitlines():
        fields = line.split('::')
        if len(fields) == 3 and fields[0].isdigit():
            candidates[int(fields[0])].add((fields[1], tuple(sorted(fields[2].split('|')))))
    with zipfile.ZipFile(args.reference) as z:
        reference_bytes = z.read('ml-1m/movies.dat')
        license_text = z.read('ml-1m/README').decode('latin-1')
        if 'research' not in license_text or 'may not redistribute' not in license_text:
            raise ValueError('参考包使用说明缺失。')
    reference = {}
    for line in reference_bytes.decode('latin-1').splitlines():
        mid, title, genres = line.split('::'); reference[int(mid)] = (title, tuple(sorted(genres.split('|'))))
    resolved = {}; unresolved = []
    db = sqlite3.connect('file:' + str((args.graph / 'knowledge.sqlite3').resolve()) + '?mode=ro', uri=True)
    for eid, label, attributes in db.execute("SELECT id,label,attributes FROM entities WHERE type='movie' AND json_extract(attributes,'$.unverified_conflict')=1"):
        mid = int(eid.split(':')[1]); attrs = json.loads(attributes); match = reference.get(mid)
        if not match or match not in candidates[mid] or match[1] != tuple(sorted(attrs['genres'])):
            unresolved.append(eid); continue
        year = re.search(r'\((\d{4})\)$', match[0])
        resolved[str(mid)] = {'title': match[0], 'year': int(year[1]) if year else None,
                             'original_label': label, 'canonical_in_course_variants': True}
    db.close()
    payload = {'publication': {key: manifest[key] for key in ('graph_task_id', 'graph_version')},
               'reference': {'source': 'GroupLens MovieLens 1M',
                 'url': 'https://files.grouplens.org/datasets/movielens/ml-1m.zip',
                 'archive_md5': hashlib.md5(archive).hexdigest(), 'archive_sha256': hashlib.sha256(archive).hexdigest(),
                 'movies_sha256': hashlib.sha256(reference_bytes).hexdigest(),
                 'course_movies_sha256': hashlib.sha256(course).hexdigest(),
                 'usage': 'local noncommercial research; reference dataset and resolution data are not redistributed',
                 'citation': 'Harper and Konstan (2015), The MovieLens Datasets: History and Context, DOI 10.1145/2827872'},
               'movies': resolved, 'unresolved': unresolved}
    value = {'version': catalog_version(payload), 'payload': payload}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix('.tmp'); temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n'); temporary.replace(args.output)
    print(json.dumps({'version': value['version'], 'resolved': len(resolved),
                      'changed_labels': sum(row['title'] != row['original_label'] for row in resolved.values()),
                      'unresolved': unresolved}, ensure_ascii=False))


if __name__ == '__main__':
    main()
