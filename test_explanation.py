import unittest

from movielens_agent.core.explanation import guard_explanation


class ExplanationTests(unittest.TestCase):
    def test_matching_labels_do_not_establish_cross_algorithm_agreement(self):
        entries = [{'result': {'status': 'completed', 'task': 'clustering', 'user_id': 635,
            'results': [{'algorithm': 'kmeans', 'cluster_id': 0, 'segment': {'size': 12}},
                        {'algorithm': 'agglomerative', 'cluster_id': 0, 'segment': {'size': 21}}]}}]
        reply, review = guard_explanation('群体归属（两种算法一致）', entries)
        self.assertEqual(review['status'], 'replaced_with_tool_facts')
        self.assertIn('群规模 12', reply)
        self.assertIn('群规模 21', reply)
        self.assertIn('相同编号不证明相同划分', reply)

    def test_correct_negative_warning_is_preserved(self):
        text = '相同群号不代表两种算法一致。'
        self.assertEqual(guard_explanation(text, [])[0], text)

    def test_window_cutoff_confusion_is_replaced_with_actual_boundaries(self):
        result = {'status': 'completed', 'task': 'governance', 'report': {
            'raw': {'scores': {'Accurate': 90}}, 'clean': {'scores': {'Accurate': 99}},
            'time_boundaries': {'T1_utc': 'train-cutoff', 'T2_utc': 'validation-cutoff'}}}
        reply, review = guard_explanation('T1/T2 即评分窗口的起止边界。', [{'result': result}])
        self.assertEqual(review['status'], 'replaced_with_tool_facts')
        self.assertIn('训练截止', reply)
        self.assertIn('测试期位于 T2 之后', reply)

    def test_silhouette_is_not_relabelled_as_ari(self):
        _, review = guard_explanation('轮廓系数变好，但这是标签的一致性变化（ARI）。', [])
        self.assertEqual(review['status'], 'replaced_with_tool_facts')

    def test_default_configuration_ari_cannot_be_used_for_new_community_count(self):
        result = {'status': 'completed', 'task': 'community', 'results': [],
                  'comparison_metrics': {'n_communities': 4, 'between_algorithm_ari': .42}}
        reply, review = guard_explanation('当前4社区配置的 ARI 为 0.553。', [{'result': result}])
        self.assertEqual(review['status'], 'replaced_with_tool_facts')
        self.assertIn('0.4200', reply)
        self.assertNotIn('0.553', reply)

    def test_community_interpretation_is_grounded_even_without_known_pattern(self):
        result = {'status': 'completed', 'task': 'community', 'results': [],
                  'comparison_metrics': {'n_communities': 4, 'between_algorithm_ari': .42}}
        reply, review = guard_explanation('ARI 为 0.42，意味着42%的电影配对一致。', [{'result': result}])
        self.assertEqual(review['status'], 'tool_grounded_summary')
        self.assertIn('经随机一致性校正', reply)
        self.assertIn('不是配对重合百分比', reply)
        self.assertNotIn('42%', reply)
