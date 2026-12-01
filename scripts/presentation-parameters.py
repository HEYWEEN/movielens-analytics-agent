"""Compare real query parameters for a classroom demonstration, without refitting on test labels."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from movielens_agent.graph import queries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    _, manifest, _, _ = queries._load(args.graph)
    report = {'status': 'running', 'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'graph_task_id': manifest['graph_task_id'], 'graph_version': manifest['graph_version'],
              'projection_version': manifest['projection_version'], 'community': [], 'recommendation': [], 'links': [],
              'scope': 'Parameter and display comparison on the same verified training graph. '
                       'No change to the trained recommenders, no new test-based model selection, '
                       'no independent human presentation ratings or claim of an optimal configuration.'}
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def checked(result):
        if result.get('status') != 'completed' or result['graph_version'] != report['graph_version']:
            raise AssertionError(result)
        return result

    members = {}
    for k in (4, 6, 8, 10, 12):
        result = checked(queries.communities(args.graph, movie_id=1, n_communities=k, include_all_communities=True))
        row = {'n_communities': k, 'query_id': result['query_id'],
               'between_algorithm_ari': result['comparison_metrics']['between_algorithm_ari'], 'algorithms': {}}
        for item in result['results']:
            target = next(g for g in item['communities'] if 1 in g['member_movie_ids'])
            members[k, item['algorithm']] = set(target['member_movie_ids'])
            row['algorithms'][item['algorithm']] = {
                'weighted_modularity': item['metrics']['weighted_modularity'],
                'weighted_cut_ratio': item['metrics']['weighted_cut_ratio'],
                'fit_seconds': item['metrics']['fit_seconds'], 'community_sizes': [g['size'] for g in item['communities']],
                'target_community_size': target['size'], 'target_structure': target['structure'],
                'target_representatives': target['representative_movies'][:3]}
        report['community'].append(row)
        print('community', k, 'recorded', flush=True)
    for row in report['community']:
        for algorithm, metrics in row['algorithms'].items():
            current, baseline = members[row['n_communities'], algorithm], members[8, algorithm]
            metrics['target_membership_jaccard_vs_8'] = len(current & baseline) / len(current | baseline)

    for user in (635, 344, 1, 1000, 4000):
        for limit, exclude in ((5, ['Horror']), (10, ['Horror']), (5, [])):
            result = queries.recommend(args.graph, user_id=user, limit=limit, exclude_genres=exclude)
            if result.get('status') in ('insufficient_history', 'unknown_id', 'candidate_shortage'):
                report['recommendation'].append({'user_id': user, 'limit': limit, 'exclude_genres': exclude,
                    'status': result['status'], 'reason': result.get('reason'), 'query_id': result.get('query_id')})
                continue
            checked(result)
            a, b = [item['ranked_movies'] for item in result['results']]
            row = {'user_id': user, 'limit': limit, 'exclude_genres': exclude, 'query_id': result['query_id'], 'status': 'completed',
                   'shared_movies': len({m['movie_id'] for m in a} & {m['movie_id'] for m in b}),
                   'algorithms': {}}
            for item in result['results']:
                movies = item['ranked_movies']
                row['algorithms'][item['algorithm']] = {
                    'returned_count': len(movies), 'distinct_scores': len({round(m['score'], 7) for m in movies}),
                    'top_movies': [{k: m[k] for k in ('movie_id', 'title', 'score')} for m in movies[:3]],
                    'evidence_paths': sum(len(m['evidence']) for m in movies)}
            report['recommendation'].append(row)
        print('recommendation', user, 'recorded', flush=True)

    for topic in ('Sci-Fi', 'Drama', 'Animation', 'Action'):
        for alpha in (.65, .85, .95):
            result = checked(queries.links(args.graph, topic=topic, alpha=alpha, limit=10))
            global_result, topic_result = result['results']
            a = {m['movie_id'] for m in global_result['ranking']}
            b = {m['movie_id'] for m in topic_result['ranking']}
            row = {'topic': topic, 'alpha': alpha, 'query_id': result['query_id'],
                   'shared_movies': len(a & b), 'algorithms': {}}
            for item in result['results']:
                row['algorithms'][item['algorithm']] = {'metrics': item['metrics'], 'ranking': item['ranking']}
            report['links'].append(row)
        print('links', topic, 'recorded', flush=True)
    report['status'] = 'completed'
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    print(json.dumps({'status': report['status'], 'queries': sum(len(report[k]) for k in ('community', 'recommendation', 'links')),
                      'output': str(args.output.resolve())}, ensure_ascii=False))


if __name__ == '__main__':
    main()
