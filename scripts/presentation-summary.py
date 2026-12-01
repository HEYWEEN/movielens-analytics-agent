"""Package local presentation evidence without modifying datasets or Git refs."""
import hashlib
import html
import json
import re
import sqlite3
import struct
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'runs/iteration3-presentation'
OUT = ROOT / 'docs/evidence/presentation'
BASE = '25f49ed6bd25355da03668111eea3504716ef64e'


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    live = read(RAW/'final/summary.json')
    normal = read(RAW/'normal-chat/summary.json')
    comparison = read(RAW/'comparison/summary.json')
    independent = read(RAW/'independent-verification.json')
    composite = read(RAW/'composite-answer.json')['answer']
    assert live['status'] == 'passed' and live['live'] and len(live['checks']) == 17
    assert normal['status'] == 'passed' and len(normal['checks']) == 8
    assert comparison['status'] == 'passed' and len(comparison['checks']) == 3
    assert independent['status'] == 'verified'
    assert not composite.get('error') and '用户 635' in composite['reply'] and '社区' in composite['reply']
    assert re.search(r'Ran 77 tests.*\n\nOK', (RAW/'backend-tests.log').read_text(), re.S)
    assert 'pass 9' in (RAW/'frontend-tests.log').read_text()
    assert live['graph_version'] == comparison['graph_version'] == independent['graph_version']

    image_dimensions = {}
    for name in ('before-recommendation.png','after-recommendation.png',
                 'before-communities.png','after-communities.png','before-links.png','after-links.png'):
        path = RAW/'comparison'/name
        image_dimensions[name] = struct.unpack('>II', path.read_bytes()[16:24])
        assert image_dimensions[name] == (1440,1000), (name,image_dimensions[name])
    head = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()
    upstream = subprocess.check_output(['git','rev-parse','@{upstream}'],cwd=ROOT).decode().strip()
    assert head == upstream == BASE
    changed = subprocess.check_output(['git','diff','--name-only','-z'],cwd=ROOT).decode().split('\0')
    added = subprocess.check_output(['git','ls-files','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
    source_paths = [ROOT/p for p in sorted(set(changed+added)) if p and not p.startswith(('.idea/','docs/evidence/presentation/')) and p!='ml-1m' and (ROOT/p).is_file()]
    secret_pattern = rb'sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'
    leaks = [str(p.relative_to(ROOT)) for p in source_paths if re.search(secret_pattern,p.read_bytes())]
    for path in RAW.rglob('*'):
        if path.is_file() and path.suffix in ('.json','.txt','.log','.html','.svg') and re.search(secret_pattern,path.read_bytes()):
            leaks.append(str(path.relative_to(ROOT)))
    assert not leaks, {'secret_like_file_count':len(leaks),'paths':leaks}

    opener = build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:8765/api/config') as response:
        config = json.load(response)
    assert config['latest_graph_task_id'] == live['graph_task_id'] and config['agent']['configured']
    old = read(RAW/'before-semantic-review/summary.json')
    with sqlite3.connect((ROOT/'runs/iteration3'/live['graph_task_id']/'knowledge.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        rows=db.execute("""SELECT e.attributes FROM entities e JOIN (
            SELECT target,rating,ROW_NUMBER() OVER(PARTITION BY target ORDER BY timestamp DESC,id DESC) rn
            FROM relations WHERE source='user:635' AND type='rated'
        ) r ON e.id=r.target WHERE r.rn=1 AND r.rating>=4""").fetchall()
    positive_genres = sorted({g for row in rows for g in json.loads(row[0])['genres']})
    semantic_review = {
        'before': {'history_absence_claim': '并不在用户历史类型里' in old['model_responses'][1]['data']['reply'],
                   'actual_positive_history_contains_crime': 'Crime' in positive_genres,
                   'unsupported_witness_narrowness_claim': '证据面较窄' in old['followup']['reply']},
        'after': {'registered_result_summaries': [r['data']['explanation_review']['status'] for r in live['model_responses']],
                  'rank_seven_reply': live['followup']['reply']},
        'scope': 'Agent review against actual registered records; not independent human annotation or a general language-model benchmark.'
    }
    summary = {
        'status':'local_presentation_validation_passed','checked_at_utc':datetime.now(timezone.utc).isoformat(),
        'base_commit':BASE,'current_head':head,'local_tracking_ref':upstream,
        'delivery':'Local working-tree changes only. No commit or push performed for this optimization.',
        'url':'http://127.0.0.1:8765/?view=presentation','graph_task_id':live['graph_task_id'],'graph_version':live['graph_version'],
        'tests':{'python':77,'frontend':9,'live_presentation_browser':17,'normal_chat_browser':8,
                 'data_equivalence_comparisons':3,'composite_live_request':'passed','independent_graph_verifier':independent},
        'comparison':comparison,'screenshot_viewports':image_dimensions,
        'live_stage_checks':[r['name'] for r in live['checks']],
        'semantic_review':semantic_review,
        'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in source_paths},
        'evidence_sha256':{name:sha(RAW/name) for name in (
            'final/summary.json','normal-chat/summary.json','comparison/summary.json','backend-tests.log',
            'frontend-tests.log','independent-verification.json','composite-answer.json')},
        'secret_scan':{'source_files':len(source_paths),'secret_like_findings':0},
        'limitations':['Automated and agent-operated checks do not establish TA or human-user acceptance.',
                       'The visual experiment checks visibility and preservation of data, not independent aesthetic preference.',
                       'Algorithms and offline scores are retained; content recommendation remains weaker than the popularity baseline.',
                       'Static metadata historical times and unverified source attributes remain limitations.',
                       'Free-form replies outside registered-result summaries still use limited known-error checks.',
                       'Lecture PPT algorithm-range verification remains pending because those files are absent locally.']
    }
    (OUT/'validation-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')

    def esc(value):
        return html.escape(str(value))
    def visible(value):
        return '是' if value is True else '否' if value is False else str(value)
    rows=''.join('<tr><td>'+esc(r['name'])+'</td><td>'+esc(visible(r['before']))+'</td><td>'+esc(visible(r['after']))+'</td></tr>' for r in comparison['visible_features'])
    figures=''.join('<section><h2>'+label+'</h2><div class="pair"><figure><figcaption>检查点25f49ed · 原工作台</figcaption><a href="before-'+name+'.png"><img src="before-'+name+'.png" alt="优化前'+label+'"></a></figure><figure><figcaption>本地新版 · 演示视图</figcaption><a href="after-'+name+'.png"><img src="after-'+name+'.png" alt="优化后'+label+'"></a></figure></div></section>' for label,name in [('推荐与实际依据','recommendation'),('电影社区与结构','communities'),('全局与主题排名','links')])
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MovieLens 展示优化对比</title><style>
    *{box-sizing:border-box}body{margin:0;background:#faf9f5;color:#34362e;font:15px/1.8 system-ui,sans-serif}main{max-width:1380px;margin:auto;padding:48px 32px}header small{color:#b36a48;letter-spacing:.12em}h1{font:32px Georgia,serif;margin:8px 0 18px}p{color:#807969}table{width:100%;border-collapse:collapse;margin:25px 0 40px;background:#fffefa}th,td{text-align:left;border-bottom:1px solid #e7dfcf;padding:12px 17px;font-size:13px}th{color:#9e8f76;font-weight:500}h2{font-size:19px;font-weight:500;margin:38px 0 12px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:22px}figure{margin:0}figcaption{font-size:12px;color:#978970;margin-bottom:8px}img{width:100%;height:auto;display:block;border:1px solid #e0d7c6;border-radius:9px}.note{border-left:2px solid #c99e77;padding-left:16px;font-size:13px}a{color:#a36142}footer{margin-top:40px;font-size:12px;color:#938672}@media(max-width:800px){.pair{grid-template-columns:1fr}main{padding:25px 15px}}</style><main><header><small>MOVIELENS · PRESENTATION EXPERIMENT</small><h1>同一批真实结果，更清晰的展示</h1><p>用户635 · 每种算法5部 · 排除Horror · Toy Story / 8社区 · Sci-Fi主题</p></header><p class="note">两版均使用图谱 '''+esc(live['graph_version'])+'''。自动检查确认推荐电影、分数、社区归属及链接排名保持一致。所有对比截图采用1440×1000视口；点击图片可查看原图。</p><table><thead><tr><th>展示检查</th><th>原工作台</th><th>本地演示视图</th></tr></thead><tbody>'''+rows+'''</tbody></table>'''+figures+'''<footer>77项Python、9项前端、17项真实演示浏览器、8项普通工作台浏览器检查通过；另有组合模型请求与独立图谱核验。截图、可见性检查及模型事实审阅不等于助教验收或独立用户实验。<br>本轮改动保留在本地，未提交或推送。<a href="summary.json">原始比较摘要</a></footer></main></html>'''
    (RAW/'comparison/index.html').write_text(page)
    print(json.dumps({'status':summary['status'],'tests':summary['tests'],'secret_findings':0,'report':str(RAW/'comparison/index.html')},ensure_ascii=False))


if __name__=='__main__':
    main()
