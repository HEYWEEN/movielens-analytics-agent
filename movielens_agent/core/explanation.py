"""Guard the specific interpretation mistakes reproduced in live validation.

This is a conservative check for known mistakes, not a general truth detector.
On a match, measured tool facts replace the unsupported explanation. The
structured tool results remain available to the caller without alteration.
"""

import re


def guard_explanation(reply, entries):
    sentences = re.split(r'[。；\n]', reply)
    issues = []
    community_results = [entry.get('result', {}) for entry in entries
                         if entry.get('result', {}).get('task') == 'community']
    grounded_community = any(row.get('status') == 'completed' for row in community_results)
    expected_ari = [row['comparison_metrics']['between_algorithm_ari'] for row in community_results
                    if row.get('comparison_metrics')]
    for match in re.finditer(r'ARI\s*(?:为|=|是|：|:)?\s*(0(?:\.\d+)?|1(?:\.0+)?)', reply):
        value = match.group(1)
        tolerance = .5 * 10 ** (-len(value.split('.')[1])) if '.' in value else .01
        if expected_ari and all(abs(float(value) - actual) > tolerance + 1e-6 for actual in expected_ari):
            issues.append('ARI 数值不属于本次社区参数配置')
    for sentence in sentences:
        if re.search(r'不代表|不等于|不能|并非|没有证据|不意味着|不具有', sentence):
            continue
        if re.search(r'(两种|两套|两个).{0,8}(算法|分群|划分).{0,6}(一致|相同)', sentence):
            issues.append('群号不能证明跨算法划分一致')
        if 'T1' in sentence and 'T2' in sentence and '起止' in sentence:
            issues.append('T1/T2 是训练和验证截止点，不是数据窗口起止')
        if '轮廓' in sentence and re.search(r'这是.{0,30}一致性变化', sentence):
            issues.append('轮廓系数与 ARI 不是同一指标')
        if '边界' in sentence and '不稳定' in sentence:
            issues.append('跨算法差异不能替代稳定性实验')
        if '距离更集中' in sentence:
            issues.append('未验证的距离变化机制')
        if community_results and re.search(r'说明.{0,20}(偏少|不够|最优)', sentence):
            issues.append('单次社区指标不足以证明社区数偏少或最优')
    if not issues and not grounded_community:
        return reply, {'status': 'known_checks_passed', 'scope': '仅检查已知概念错误，不保证全文正确'}
    facts = []
    tasks = []
    for entry in entries:
        result = entry.get('result', {})
        tasks.append(result.get('task'))
        if result.get('status') not in ('completed', 'complete'):
            if result.get('reason'):
                facts.append(result['reason'])
            continue
        report = result.get('report', {})
        if result.get('task') == 'governance':
            for name, before in report['raw']['scores'].items():
                facts.append(f"{name}：{before} → {report['clean']['scores'][name]}。")
            boundaries = report['time_boundaries']
            facts.append(f"T1（训练截止）={boundaries['T1_utc']}；"
                         f"T2（验证截止）={boundaries['T2_utc']}；测试期位于 T2 之后。")
        for item in result.get('results', []):
            if 'algorithm' not in item:
                continue
            name = item['algorithm']
            if 'communities' in item:
                metrics = item['metrics']
                facts.append(f"{name}：本次 {item['params']['n_clusters']} 个社区，"
                             f"加权模块度 {metrics['weighted_modularity']:.4f}，"
                             f"加权割边比例 {metrics['weighted_cut_ratio']:.4f}。")
                for group in item['communities'][:3]:
                    titles = '、'.join(movie['title'] for movie in group['representative_movies'][:3])
                    facts.append(f"{name} 社区 {group['community_id']}：{group['size']} 部电影；代表影片 {titles}。")
                if len(item['communities']) > 3:
                    facts.append('这里只列出前3个社区摘要；完整社区与子图见结构化结果。')
            if 'cluster_id' in item:
                facts.append(f"{name}：用户 {result.get('user_id')} 属于群 {item['cluster_id']}，"
                             f"群规模 {item.get('segment', {}).get('size')}。")
            if 'positive_probability' in item:
                facts.append(f"{name}：预测高分概率 {item['positive_probability']:.4f}，"
                             f"阈值 {item['decision_threshold']}；这不是实际评分。")
            if 'information' in item:
                facts.append(f"{name}：{item['original_dimensions']} → {item['actual_dimensions']} 维，"
                             f"中心化重建 R²={item['information']['reconstruction_r2']:.4f}。")
        if result.get('comparison_metrics'):
            comparison = result['comparison_metrics']
            facts.append(f"当前 {comparison['n_communities']} 社区配置的跨算法 ARI="
                         f"{comparison['between_algorithm_ari']:.4f}；"
                         "这是经随机一致性校正的分区指标，不是配对重合百分比，也不是重复运行稳定性。")
    if grounded_community:
        facts.append('社区编号仅在各算法内部有效；单次指标不证明社区数最优、划分正确或稳定。')
    if 'clustering' in tasks:
        facts.append('群号仅在各算法内部有效，相同编号不证明相同划分；本次未做稳定性实验。')
    if 'reduction' in tasks:
        facts.append('轮廓系数衡量给定空间中的簇分离；ARI 比较同一算法降维前后标签，'
                     '不同距离空间的轮廓系数不能直接证明信息保留更好。')
    text = '\n\n'.join(dict.fromkeys(facts)) or '工具已返回实际结果，请查看下方结构化结果及指标。'
    return text, {'status': 'replaced_with_tool_facts' if issues else 'tool_grounded_summary',
                  'issues': list(dict.fromkeys(issues)),
                  'scope': '仅检查已知概念错误，不保证全文正确'}
