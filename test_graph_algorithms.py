import unittest

import networkx as nx
import numpy as np
from scipy import sparse

from movielens_agent.graph.algorithms import (film_projection, movie_similarities, pagerank,
    ranked_indices, ranking_metrics, top_neighbors, scores_for, community_partition)
from movielens_agent.graph.pipeline import normalize_graph_config


class GraphAlgorithmTests(unittest.TestCase):
    def test_pagerank_matches_independent_networkx_with_dangling_node(self):
        graph = nx.Graph(); graph.add_nodes_from(range(5)); graph.add_weighted_edges_from([(0, 1, .8), (1, 2, .4), (2, 3, 1.)])
        matrix = nx.to_scipy_sparse_array(graph, nodelist=list(range(5)), format='csr')
        topic = np.array([1., 0., 0., 0., 0.])
        actual, metrics = pagerank(matrix, topic)
        expected = nx.pagerank(graph, alpha=.85, personalization=dict(enumerate(topic)), tol=1e-13, max_iter=1000)
        np.testing.assert_allclose(actual, [expected[i] for i in range(5)], atol=1e-9)
        self.assertAlmostEqual(actual.sum(), 1)
        self.assertTrue(metrics['converged'])
        self.assertEqual(metrics['dangling_nodes'], 1)

    def test_topic_is_applied_to_dangling_mass_and_global_is_different(self):
        matrix = sparse.csr_matrix([[0, 1, 0], [1, 0, 0], [0, 0, 0]], dtype=float)
        global_score, _ = pagerank(matrix)
        topic_score, _ = pagerank(matrix, [0, 0, 1])
        self.assertGreater(topic_score[2], global_score[2])
        self.assertAlmostEqual(topic_score.sum(), 1)
        with self.assertRaises(ValueError): pagerank(matrix, [0, 0, 0])
        with self.assertRaises(ValueError): pagerank(sparse.csr_matrix((3, 3)))

    def test_similarity_uses_common_training_users_and_removes_diagonal(self):
        binary = sparse.csr_matrix([[1, 1, 0], [1, 1, 1], [1, 0, 1]], dtype=np.float32)
        sim = movie_similarities(binary, minimum_common=2, shrinkage=0)
        self.assertAlmostEqual(float(sim[0, 1]), 2 / np.sqrt(6), places=6)
        self.assertEqual(float(sim[1, 2]), 0)
        self.assertTrue((sim.diagonal() == 0).all())
        neighbors = top_neighbors(sim, 1)
        self.assertTrue((np.diff(neighbors.indptr) <= 1).all())
        projection = film_projection(sim, 1)
        np.testing.assert_array_equal(projection.toarray(), projection.T.toarray())

    def test_ranking_excludes_seen_and_breaks_ties_by_movie_id(self):
        ids = np.array([9, 4, 7, 1])
        indexes = ranked_indices([.9, .5, .5, 0], ids, [0])
        self.assertEqual(ids[indexes].tolist(), [4, 7])
        self.assertEqual(ranked_indices([1, 2, 3, 4], ids, candidate_mask=np.array([False]*4)).tolist(), [])

    def test_metric_denominators_include_missing_recommendation_slots(self):
        metrics = ranking_metrics([3, 8], {3, 9})
        self.assertAlmostEqual(metrics['precision_at_10'], .1)
        self.assertAlmostEqual(metrics['recall_at_10'], .5)
        self.assertAlmostEqual(metrics['ndcg_at_10'], 1 / (1 + 1 / np.log2(3)))

    def test_content_and_cf_scores_are_actual_matrix_products(self):
        state = {'movie_content': np.array([[1., 0.], [0., 1.]]), 'user_content': np.array([[.6, .8]]),
                 'weighted': sparse.csr_matrix([[2., 0.]]), 'item_neighbors': sparse.csr_matrix([[0., .25], [.25, 0.]])}
        np.testing.assert_allclose(scores_for(state, 'content', 0), [.6, .8])
        np.testing.assert_allclose(scores_for(state, 'item_item', 0), [0, .25])

    def test_graph_communities_recover_two_dense_components(self):
        matrix = np.zeros((8, 8)); matrix[:4, :4] = 1; matrix[4:, 4:] = 1; np.fill_diagonal(matrix, 0)
        projection = sparse.csr_matrix(matrix)
        for algorithm in ('kmeans', 'agglomerative'):
            labels, metrics, _ = community_partition(projection, 2, algorithm)
            self.assertEqual(len(set(labels[:4])), 1)
            self.assertEqual(len(set(labels[4:])), 1)
            self.assertNotEqual(labels[0], labels[4])
            self.assertAlmostEqual(metrics['weighted_modularity'], .5)

    def test_configuration_rejects_unsupported_or_invalid_parameters(self):
        for config in ({'n_communities': True}, {'projection_neighbors': 0}, {'item_neighbor_options': [False]}, {'unknown': 1}):
            with self.assertRaises(ValueError): normalize_graph_config(config)
        self.assertEqual(normalize_graph_config({'item_neighbor_options': [40, 20, 20]})['item_neighbor_options'], [20, 40])
