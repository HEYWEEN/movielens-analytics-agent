"""Package the current parameter experiment, actual runtime checks and rendered comparisons."""
import hashlib
import html
import json
import re
import struct
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'runs/iteration3-parameter-demo'
OUT = ROOT / 'docs/evidence/presentation/parameter-validation.json'
BASE = '25f49ed6bd25355da03668111eea3504716ef64e'


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT).decode()


def main():
    experiment = read(RAW/'experiments.json')
    live = read(RAW/'live/summary.json')
    normal = read(RAW/'workbench/summary.json')
    comparison = read(RAW/'baseline-comparison/summary.json')
    independent = read(RAW/'independent-verification.json')
    assert experiment['status'] == 'completed'
    assert live['status'] == 'passed' and live['live'] and len(live['checks']) == 24
    assert normal['status'] == 'passed' and len(normal['checks']) == 8
    assert comparison['status'] == 'passed' and len(comparison['checks']) == 3 and comparison['user_id'] == 4000
    assert independent['status'] == 'verified'
    assert experiment['graph_version'] == live['graph_version'] == comparison['graph_version'] == independent['graph_version']
    assert live['api_results'][0]['user_id'] == 4000
    assert not live['errors'] and not live['failed_requests'] and not normal['errors'] and not normal['request_failures']
    backend = (RAW/'backend-tests.log').read_text()
    frontend = (RAW/'frontend-tests.log').read_text()
    assert re.search(r'Ran 80 tests.*\n\nOK\s*$', backend, re.S)
    assert re.search(r'pass 9\b', frontend) and re.search(r'fail 0\b', frontend)
    assert all(row['data']['explanation_review']['status'] == 'tool_grounded_summary' for row in live['model_responses'])
    assert '第7名' in live['followup']['reply'] and '用户 4000' in live['followup']['reply']
    assert 'Western 类型诱导子图（67 部电影）' in live['scoped_explanation']['reply']
    assert '全图' not in live['scoped_explanation']['reply']
    states = Counter(row['status'] for row in experiment['recommendation'])
    assert states == {'completed': 9, 'insufficient_history': 6}
    assert len(experiment['community']) == 5 and len(experiment['links']) == 12
    graph = ROOT/'runs/iteration3'/live['graph_task_id']
    # Every successful experiment must identify an immutable, hashed real query.
    query_ids = {row['query_id'] for family in ('community', 'recommendation', 'links')
                 for row in experiment[family] if row.get('query_id')}
    assert len(query_ids) == 26
    for query_id in query_ids:
        saved = read(graph/'queries'/(query_id+'.json'))
        digest = hashlib.sha256(json.dumps(saved['result'], ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
        assert saved['result_sha256'] == digest
        assert saved['result']['status'] == 'completed' and saved['result']['graph_version'] == live['graph_version']
        assert saved['request']['query_version'] == 'ml1m-graph-query-v8'

    opener = build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:8765/api/config', timeout=10) as response:
        config = json.load(response)
    assert config['latest_graph_task_id'] == live['graph_task_id'] and config['agent']['configured']
    head, upstream = git('rev-parse', 'HEAD').strip(), git('rev-parse', '@{upstream}').strip()
    assert head == upstream == BASE
    changed = git('diff', '--name-only', '-z').split('\0')
    added = git('ls-files', '--others', '--exclude-standard', '-z').split('\0')
    paths = [ROOT/name for name in sorted(set(changed+added)) if name and not name.startswith(('.idea/', 'docs/evidence/presentation/'))
             and name != 'ml-1m' and (ROOT/name).is_file()]
    secret = rb'sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'
    candidates = paths + [p for p in RAW.rglob('*') if p.is_file() and p.suffix in ('.json', '.log', '.html', '.svg', '.txt')]
    leaks = [str(p.relative_to(ROOT)) for p in candidates if re.search(secret, p.read_bytes())]
    assert not leaks, {'secret_like_paths': leaks}
    dimensions = {}
    for name in ('before-recommendation.png', 'after-recommendation.png', 'before-communities.png',
                 'after-communities.png', 'before-links.png', 'after-links.png'):
        dimensions[name] = struct.unpack('>II', (RAW/'baseline-comparison'/name).read_bytes()[16:24])
        assert dimensions[name] == (1440, 1000)
    summary = {
        'status': 'current_local_parameter_demonstration_verified', 'checked_at_utc': datetime.now(timezone.utc).isoformat(),
        'delivery': 'Uncommitted local working-tree changes. No commit or push performed.',
        'current_head': head, 'local_tracking_ref': upstream,
        'url': 'http://127.0.0.1:8765/?view=presentation',
        'source_task_id': config['latest_source_task_id'], 'analysis_task_id': config['latest_analysis_task_id'],
        'graph_task_id': live['graph_task_id'], 'graph_version': live['graph_version'],
        'defaults': {'user_id': 4000, 'recommendation_count': 5, 'exclude_genres': ['Horror'],
                     'movie_id': 1, 'communities': 8, 'topic': 'Sci-Fi', 'alpha': .85},
        'checks': {'python': 80, 'frontend': 9, 'live_presentation_browser': 24, 'ordinary_workbench_browser': 8,
                   'baseline_data_equivalence': 3, 'deepseek_requests': 6, 'independent_graph_verifier': independent},
        'parameter_experiment': {'requests': 32, 'registered_successful_results': 26,
            'explicit_insufficient_history': 6, 'recommendation_states': dict(states),
            'community_counts': [row['n_communities'] for row in experiment['community']],
            'topics': sorted({row['topic'] for row in experiment['links']}),
            'alphas': sorted({row['alpha'] for row in experiment['links']})},
        'fixed_review_items': ['absent community IDs rejected even in overview mode',
                               'Western subset explanation names actual 67-movie scope',
                               'experiment document uses the currently selected source lineage'],
        'community_statistics': 'Full-community internal edges, density and boundary edges; verified independently with NetworkX.',
        'comparison_screenshot_dimensions': dimensions,
        'source_sha256': {str(p.relative_to(ROOT)): sha(p) for p in paths},
        'evidence_sha256': {str(p.relative_to(ROOT)): sha(p) for p in
                           (RAW/'experiments.json', RAW/'live/summary.json', RAW/'workbench/summary.json',
                            RAW/'baseline-comparison/summary.json', RAW/'independent-verification.json',
                            RAW/'backend-tests.log', RAW/'frontend-tests.log')},
        'secret_like_findings': 0,
        'limits': ['Automated and agent-operated checks do not establish human preference or TA acceptance.',
                   'Parameter sensitivity is not an optimality or stability proof; offline test metrics were not tuned.',
                   'Static metadata have no effective dates and some source conflicts remain unverified.',
                   'The selected six algorithms are explicitly listed in the teacher assignment; relevant lecture PPTs were unavailable for an extra cross-check.',
                   'Other free-form model replies have limited known-error checks.']
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    esc = html.escape
    rows = ''.join('<tr><td>'+str(r['n_communities'])+'</td><td>'+format(r['algorithms']['kmeans']['weighted_modularity'],'.4f')+
                   '</td><td>'+format(r['algorithms']['agglomerative']['weighted_modularity'],'.4f')+'</td><td>'+
                   format(r['between_algorithm_ari'],'.4f')+'</td><td>'+str(r['algorithms']['kmeans']['target_community_size'])+
                   ' / '+str(r['algorithms']['agglomerative']['target_community_size'])+'</td></tr>' for r in experiment['community'])
    figures = ''.join('<figure><figcaption>'+title+'</figcaption><a href="'+path+'"><img src="'+path+'" alt="'+title+'"></a></figure>'
                      for title,path in [('社区数4/8/12：同一目标、三组真实结果','live/03b-community-parameter-comparison.png'),
                                         ('1280×900投影布局','live/07-parameter-projector-1280.png')])
    pairs = ''.join('<section><h2>'+title+'</h2><div class="pair"><figure><figcaption>已推送工作台 · 相同数据</figcaption><img src="baseline-comparison/before-'+name+'.png"></figure><figure><figcaption>当前本地演示 · 相同数据</figcaption><img src="baseline-comparison/after-'+name+'.png"></figure></div></section>'
                    for title,name in [('推荐：榜单与路径','recommendation'),('社区：归属与结构','communities'),('链接：主题与排名','links')])
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MovieLens 参数与演示对比</title><style>
body{margin:0;background:#f8f6ef;color:#45493d;font:15px/1.8 system-ui,sans-serif}main{max-width:1180px;margin:45px auto;padding:0 32px}header small{color:#a57150;letter-spacing:.12em}h1{font:34px/1.5 Georgia,serif;margin:8px 0 15px}h2{font-size:22px;font-weight:500;margin:35px 0 15px}p{color:#837b69}.info{padding:18px 22px;background:#f0ecdf;border:1px solid #dfd5bd;border-radius:10px}code{font-size:12px;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;background:#fffdf7;margin:25px 0}td,th{padding:12px 17px;text-align:left;border-bottom:1px solid #e6decb;font-size:13px}th{color:#927e61;font-weight:500}.pair{display:grid;grid-template-columns:1fr 1fr;gap:20px}figure{margin:24px 0}figcaption{font-size:13px;color:#9a876a;margin-bottom:8px}img{width:100%;height:auto;display:block;border:1px solid #dcd2bc;border-radius:8px}a{color:#a26743}footer{margin:40px 0;color:#978a73;font-size:12px}@media(max-width:800px){.pair{grid-template-columns:1fr}main{padding:0 15px}}
</style><main><header><small>MOVIELENS · PARAMETER DEMONSTRATION</small><h1>同一份图谱，让参数变化看得见</h1><p>用户4000 · 每种算法5部 · 排除Horror · Toy Story / 8社区 · Sci-Fi / alpha 0.85</p></header><div class="info"><a href="http://127.0.0.1:8765/?view=presentation">打开当前演示 ↗</a><br>图谱 <code>'''+esc(live['graph_version'])+'''</code> · 32组参数请求，26组实际登记结果、6组训练历史不足。<br>80项Python、9项前端、24项演示浏览器、8项工作台及3项同数据对比通过。六组真实DeepSeek请求核对了讲解和追问。</div><h2>社区数实验</h2><p>固定图谱和Toy Story，只改变社区数。完整成员集合用于比较；单次指标不证明最优或稳定。</p><table><thead><tr><th>社区数</th><th>KMeans模块度</th><th>Ward模块度</th><th>跨算法ARI</th><th>目标同社区规模：KMeans / Ward</th></tr></thead><tbody>'''+rows+'''</tbody></table>'''+figures+'''<h2>与已推送工作台的同数据对比</h2><p>六张截图均为1440×1000视口。两边的推荐电影、分数、目标社区归属和链接榜单已通过实际数据一致性断言。</p>'''+pairs+'''<footer>代码保留在本地，未提交或推送。自动检查和代理浏览器操作不等于助教验收或独立用户研究。<br><a href="experiments.json">32组参数原始记录</a> · <a href="live/summary.json">当前浏览器验证</a> · <a href="baseline-comparison/summary.json">同数据比较</a></footer></main></html>'''
    (RAW/'index.html').write_text(page)
    print(json.dumps({'status': summary['status'], 'checks': summary['checks'], 'report': str(RAW/'index.html'),
                      'summary': str(OUT), 'secret_like_findings': 0}, ensure_ascii=False))


if __name__ == '__main__':
    main()
