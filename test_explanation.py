import unittest
from copy import deepcopy

from movielens_agent.core.explanation import guard_explanation


class ExplanationTests(unittest.TestCase):
    def test_reference_checked_node_name_is_explained_from_tool_fields(self):
        node={'id':'movie:296','type':'movie','label':'Original conflict','display_label':'Verified title',
              'metadata_resolution':{'source':'Reference fixture','version':'v'}}
        reply,review=guard_explanation('这里显示原始冲突片名。',[{'result':{'status':'completed','task':'knowledge_graph','node':node}}])
        self.assertIn('Verified title',reply);self.assertIn('Reference fixture',reply)
        self.assertEqual(review['status'],'tool_grounded_summary')

    def test_recommendation_comparison_uses_actual_movie_ids_instead_of_model_count(self):
        def movie(mid,title,rank):return {'movie_id':mid,'title':title,'rank':rank,'score':.2,'evidence':[]}
        result={'status':'completed','task':'recommendation','user_id':635,'results':[
            {'algorithm':'content','ranked_movies':[movie(1,'Same title',1),movie(2,'Actual shared movie',2)]},
            {'algorithm':'item_item','ranked_movies':[movie(3,'Same title',1),movie(2,'Actual shared movie',2)]}]}
        original=deepcopy(result)
        reply,review=guard_explanation('两榜仅3部重合，Same title也在两榜。',[{'result':result}])
        self.assertEqual(review['status'],'tool_grounded_summary')
        self.assertIn('两榜实际共有1部电影：Actual shared movie',reply)
        self.assertNotIn('两榜仅3部',reply)
        self.assertEqual(result,original)

    def test_recommendation_summary_separates_test_metrics_from_individual_validation_hits(self):
        result={'status':'completed','task':'recommendation','user_id':635,'requested_count':10,'results':[
            {'algorithm':'item_item','ranked_movies':[],
             'validation_case':{'status':'available','hit_count':3},
             'evaluation':{'test':{'precision_at_10':.2,'ndcg_at_10':.25,'catalog_coverage_at_10':.1,'genre_intra_list_diversity':.7}}}]}
        reply,_=guard_explanation('这个用户命中3部，所以总体精度是30%。',[{'result':result}])
        self.assertIn('原请求前10项中有3项对应验证期已知高分记录',reply)
        self.assertIn('总体测试期指标：P@10=0.2000，NDCG@10=0.2500',reply)
        self.assertIn('不按当前过滤条件重算',reply)
        self.assertNotIn('总体精度是30%',reply)

    def test_registered_recommendation_uses_existing_unconflicted_path_without_changing_publication(self):
        movie={'rank':1,'title':'Actual candidate','score':.125,'evidence':[
            {'historical_movie_title':'Conflicted history','common_training_users':1023,'witness_user_id':2,'metadata_unverified_entities':['movie:42']},
            {'historical_movie_title':'Unconflicted history','common_training_users':14,'witness_user_id':3,'metadata_unverified_entities':[]}]}
        result={'status':'completed','task':'recommendation','user_id':1,'results':[{'algorithm':'item_item','ranked_movies':[movie]}]}
        original=deepcopy(result)
        reply,_=guard_explanation('解释排名第一。',[{'result':{'status':'completed','task':'graph_evidence','evidence':result}}])
        self.assertIn('Unconflicted history',reply);self.assertIn('14 位共同高分用户',reply)
        self.assertNotIn('Conflicted history',reply);self.assertNotIn('1023',reply)
        self.assertIn('部分路径中的电影元数据含未核验冲突',reply)
        self.assertEqual(result,original)

    def test_no_explicit_clean_evidence_keeps_the_original_path(self):
        for markers in [(['movie:42'],['movie:43']),(None,None),(['movie:42'],None)]:
            with self.subTest(markers=markers):
                proofs=[{'historical_movie_title':title,'common_training_users':14,'witness_user_id':2,
                         **({'metadata_unverified_entities':marker} if marker is not None else {})}
                        for title,marker in zip(['Original history','Other history'],markers)]
                evidence={'status':'completed','task':'recommendation','results':[{'algorithm':'item_item','ranked_movies':[{'rank':1,'title':'Candidate','score':.1,'evidence':proofs}]}]}
                reply,_=guard_explanation('解释。',[{'result':{'status':'completed','task':'graph_evidence','evidence':evidence}}])
                self.assertIn('Original history',reply);self.assertNotIn('Other history',reply)

    def test_target_community_is_explained_before_other_groups_without_reordering_the_record(self):
        groups=[{'community_id':i,'size':10+i,'representative_movies':[{'title':f'Film {i}'}],
                 'structure':{'internal_edges':20+i,'density':.2,'boundary_edges':4+i}} for i in range(6)]
        item={'algorithm':'kmeans','params':{'n_clusters':6},'metrics':{'weighted_modularity':.5,'weighted_cut_ratio':.2},
              'target_assignment':{'movie_id':260,'movie_title':'Target','community_id':3},'communities':groups}
        reply,_=guard_explanation('解释这部电影。',[{'result':{'status':'completed','task':'community','results':[item]}}])
        self.assertLess(reply.index('社区 3 有 13'),reply.index('社区 0 有 10'))
        self.assertIn('内部有23条边',reply);self.assertIn('边界边7条',reply)
        self.assertEqual([g['community_id'] for g in groups],list(range(6)))

    def test_link_reply_distinguishes_top_three_excerpt_and_unmeasured_seed(self):
        item={'algorithm':'topic_pagerank','params':{'alpha':.65,'seed':{'user_id':635}},
              'evaluation_context':{'note':'当前用户种子未单独评测。'},
              'ranking':[{'rank':i,'title':f'Film {i}','score':.01} for i in range(1,11)]}
        reply,_=guard_explanation('说明榜单。',[{'result':{'status':'completed','task':'link_analysis','results':[item]}}])
        self.assertIn('完整Top10',reply);self.assertIn('当前用户种子未单独评测',reply)
        self.assertIn('Film 3',reply);self.assertNotIn('Film 4',reply)

    def test_community_summary_names_actual_subgraph_scope(self):
        for scope, expected in [({'genre': 'Western', 'nodes': 67}, 'Western 类型诱导子图（67 部电影）'),
                                ({'movie_ids': [1, 2, 3], 'nodes': 3}, '指定电影集合的诱导子图（3 部电影）'),
                                ({'nodes': 3662, 'recomputed_for_parameters': True}, '完整电影投影（3662 部电影）')]:
            result = {'status': 'completed', 'task': 'community', 'results': [
                {'algorithm': 'kmeans', 'params': {'n_clusters': 4}, 'scope': scope,
                 'metrics': {'weighted_modularity': .2254, 'weighted_cut_ratio': .2486}, 'communities': []}]}
            reply, _ = guard_explanation('这是全图指标。', [{'result': result}])
            self.assertIn(expected, reply)
            self.assertNotIn('全图', reply)
            self.assertIn('0.2254', reply)

    def test_registered_evidence_summary_does_not_infer_support_from_witness_sample(self):
        evidence = {'status': 'completed', 'task': 'recommendation', 'user_id': 635,
            'results': [{'algorithm': 'item_item', 'ranked_movies': [
                {'rank': 7, 'title': 'Citizen Kane (1941)', 'score': .1184,
                 'evidence': [{'historical_movie_title': 'Actual history', 'common_training_users': 304,
                               'witness_user_id': 656}]}]}]}
        reply, review = guard_explanation('只有2位见证用户，证据面较窄。', [
            {'result': {'status': 'completed', 'task': 'graph_evidence', 'evidence': evidence}}])
        self.assertEqual(review['status'], 'tool_grounded_summary')
        self.assertIn('304', reply)
        self.assertIn('见证示例', reply)
        self.assertNotIn('只有2位', reply)
        self.assertIn('第7名', reply)

    def test_community_grounding_preserves_other_tasks_in_same_answer(self):
        recommendation = {'status': 'completed', 'task': 'recommendation', 'user_id': 635,
            'results': [{'algorithm': 'item_item', 'ranked_movies': [
                {'rank': 1, 'title': 'Fargo (1996)', 'score': .14, 'evidence': []}]}]}
        community = {'status': 'completed', 'task': 'community', 'results': [],
            'comparison_metrics': {'n_communities': 4, 'between_algorithm_ari': .42}}
        links = {'status': 'completed', 'task': 'link_analysis', 'results': [
            {'algorithm': 'pagerank', 'params': {'seed': 'uniform'},
             'ranking': [{'rank': 1, 'title': 'Actual ranked film', 'score': .003}]}]}
        reply, _ = guard_explanation('请比较三类结果。', [{'result': r} for r in (recommendation,community,links)])
        self.assertIn('用户 635', reply)
        self.assertIn('Fargo (1996)', reply)
        self.assertIn('0.4200', reply)
        self.assertIn('Actual ranked film', reply)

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
