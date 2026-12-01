"""Algorithms consume the published relation database, never held-out rows."""
from __future__ import annotations

import time
from collections import Counter

import networkx as nx
import numpy as np
from scipy import sparse
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import normalize

from .knowledge import json_text, open_graph
import json


def graph_matrices(path):
    with open_graph(path) as db:
        users = [int(row[0].split(':')[1]) for row in db.execute("SELECT id FROM entities WHERE type='user'")]
        movies = {}
        for row in db.execute("SELECT id,label,attributes FROM entities WHERE type='movie'"):
            movies[int(row[0].split(':')[1])] = {'title': row[1], **json.loads(row[2])}
        user_ids = np.array(sorted(users), dtype=np.int32)
        movie_ids = np.array(sorted(movies), dtype=np.int32)
        ui = {int(uid): i for i, uid in enumerate(user_ids)}
        mi = {int(mid): i for i, mid in enumerate(movie_ids)}
        # One latest TRAINING observation per pair; older events remain facts
        # in the knowledge graph. A later dislike supersedes an earlier like.
        rows, cols, ratings = [], [], []
        sql = """SELECT source,target,rating FROM (
          SELECT source,target,rating,ROW_NUMBER() OVER(
          PARTITION BY source,target ORDER BY timestamp DESC,id DESC) AS rn
          FROM relations WHERE type='rated') WHERE rn=1"""
        for uid, mid, rating in db.execute(sql):
            rows.append(ui[int(uid.split(':')[1])]); cols.append(mi[int(mid.split(':')[1])]); ratings.append(rating)
    seen = sparse.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)),
                             shape=(len(user_ids), len(movie_ids)))
    ratings = np.asarray(ratings)
    positive = ratings >= 4
    weighted = sparse.csr_matrix(((ratings[positive] - 3).astype(np.float32),
                                  (np.asarray(rows)[positive], np.asarray(cols)[positive])), shape=seen.shape)
    binary = weighted.copy(); binary.data[:] = 1
    genres = sorted({genre for info in movies.values() for genre in info['genres']})
    genre_features = np.array([[genre in movies[int(mid)]['genres'] for genre in genres]
                              for mid in movie_ids], dtype=np.float32)
    movie_content = normalize(genre_features, norm='l2')
    user_content = normalize(weighted @ movie_content, norm='l2')
    return {'user_ids': user_ids, 'movie_ids': movie_ids, 'user_index': ui, 'movie_index': mi,
            'movies': movies, 'genres': genres, 'seen': seen, 'weighted': weighted, 'binary': binary,
            'movie_content': movie_content, 'user_content': user_content,
            'positive_counts': np.asarray(binary.sum(axis=0)).ravel(),
            'history_counts': np.diff(binary.indptr)}


def top_neighbors(matrix, k):
    matrix = matrix.tocsr()
    values, columns, indptr = [], [], [0]
    for i in range(matrix.shape[0]):
        start, end = matrix.indptr[i:i + 2]
        indices = matrix.indices[start:end]; weights = matrix.data[start:end]
        valid = (indices != i) & (weights > 0)
        indices, weights = indices[valid], weights[valid]
        order = np.lexsort((indices, -weights))[:k]
        columns.extend(indices[order]); values.extend(weights[order]); indptr.append(len(values))
    return sparse.csr_matrix((np.asarray(values, dtype=np.float32), np.asarray(columns, dtype=np.int32),
                              np.asarray(indptr, dtype=np.int32)), shape=matrix.shape)


def movie_similarities(binary, minimum_common=2, shrinkage=10.0):
    common = (binary.T @ binary).tocsr().astype(np.float32)
    counts = np.asarray(binary.sum(axis=0)).ravel()
    common.setdiag(0); common.eliminate_zeros()
    for i in range(common.shape[0]):
        start, end = common.indptr[i:i + 2]
        support = common.data[start:end].copy()
        denominator = np.sqrt(counts[i] * counts[common.indices[start:end]])
        common.data[start:end] = np.divide(support, denominator, out=np.zeros_like(support), where=denominator > 0)
        common.data[start:end] *= support / (support + shrinkage)
        common.data[start:end][support < minimum_common] = 0
    common.eliminate_zeros()
    return common


def film_projection(similarities, neighbors):
    directed = top_neighbors(similarities, neighbors)
    return directed.maximum(directed.T).tocsr()


def scores_for(state, algorithm, user_index, item_neighbors=None, candidate_mask=None):
    if algorithm == 'content':
        if 'content_model' in state:
            from .quality import content_scores,diversify_content_scores
            values=content_scores(state['content_model'],state['content_blocks'],user_index)
            values[state['seen'][user_index].indices]=0
            if candidate_mask is not None:values[~candidate_mask]=0
            config=state['content_model']['params']
            return diversify_content_scores(state,values,config.get('diversity_strength',1.),config.get('diversity_pool',200))
        return np.asarray(state['movie_content'] @ state['user_content'][user_index]).ravel()
    if algorithm == 'item_item':
        if 'item_model' in state and item_neighbors is None:
            from .quality import item_scores
            return item_scores(state['item_model'],user_index)
        neighbors = state['item_neighbors'] if item_neighbors is None else item_neighbors
        # Columns are candidate items; rows are positively observed items.
        denominator = float(state['weighted'][user_index].sum())
        return np.asarray((state['weighted'][user_index] @ neighbors).toarray()).ravel() / max(denominator, 1)
    if algorithm == 'popularity_baseline':
        return state['positive_counts'].astype(float)
    raise ValueError('未登记的推荐算法。')


def ranked_indices(scores, ids, seen_indices=(), limit=10, candidate_mask=None):
    scores = np.asarray(scores, dtype=float).copy()
    allowed = np.isfinite(scores) & (scores > 0)
    if candidate_mask is not None:
        allowed &= candidate_mask
    allowed[np.asarray(list(seen_indices), dtype=int)] = False
    indexes = np.flatnonzero(allowed)
    order = np.lexsort((ids[indexes], -scores[indexes]))
    return indexes[order[:limit]]


def ranking_metrics(ranked, relevant, k=10):
    hits = np.array([int(item in relevant) for item in ranked[:k]])
    dcg = float((hits / np.log2(np.arange(len(hits)) + 2)).sum())
    ideal = float((1 / np.log2(np.arange(min(k, len(relevant))) + 2)).sum())
    return {'precision_at_10': float(hits.sum() / k),
            'recall_at_10': float(hits.sum() / len(relevant)), 'ndcg_at_10': dcg / ideal if ideal else 0.0}


def evaluate_recommender(state, data, period, algorithm, item_neighbors=None):
    # This is the only recommendation code that sees held-out labels.
    targets = {}
    for index in data.split[period]:
        if data.ratings[index] >= 4:
            uid, mid = int(data.user_ids[index]), int(data.movie_ids[index])
            targets.setdefault(uid, set()).add(mid)
    exclusions = Counter(); measured = []
    for uid, relevant_ids in sorted(targets.items()):
        if uid not in state['user_index']:
            exclusions['no_training_user'] += 1; continue
        ui = state['user_index'][uid]
        if state['history_counts'][ui] < 5:
            exclusions['fewer_than_5_positive_training_movies'] += 1; continue
        seen = state['seen'][ui].indices
        relevant = {state['movie_index'][mid] for mid in relevant_ids
                    if mid in state['movie_index'] and state['movie_index'][mid] not in seen}
        if not relevant:
            exclusions['no_unseen_relevant_movie_in_training_catalog'] += 1; continue
        scores = scores_for(state, algorithm, ui, item_neighbors)
        ranking = ranked_indices(scores, state['movie_ids'], seen)
        measured.append(ranking_metrics(ranking, relevant))
    metrics = {name: float(np.mean([row[name] for row in measured])) if measured else None
               for name in ('precision_at_10', 'recall_at_10', 'ndcg_at_10')}
    return {**metrics, 'evaluated_users': len(measured), 'users_with_positive_heldout_ratings': len(targets),
            'excluded_users': dict(exclusions), 'candidate_policy': 'all training-observed movies minus all training-rated pairs; no sampled negatives',
            'relevance': 'held-out rating >=4; repeated items deduplicated; metrics macro-averaged across evaluable users',
            'period': period}


def fit_recommenders(state, similarities, data, neighbor_options=(20, 40), minimum_common=2):
    began = time.perf_counter(); candidates = []
    for k in sorted(set(neighbor_options)):
        matrix = top_neighbors(similarities, k)
        metrics = evaluate_recommender(state, data, 'validation', 'item_item', matrix)
        candidates.append((k, metrics, matrix))
    best = max(candidates, key=lambda row: (row[1]['ndcg_at_10'] if row[1]['ndcg_at_10'] is not None else -1, -row[0]))
    state['item_neighbors'] = best[2]
    report = {'selection': 'Item-Item neighbor count chosen by validation NDCG@10, ties prefer fewer neighbors; test evaluated after selection.',
              'item_item_candidates': [{'neighbors': k, 'validation': metrics} for k, metrics, _ in candidates],
              'selected_neighbors': best[0], 'algorithms': {}}
    for algorithm in ('content', 'item_item', 'popularity_baseline'):
        report['algorithms'][algorithm] = {
            'params': ({'profile': 'L2-normalized sum of genre vectors weighted by latest training rating minus 3',
                        'similarity': 'cosine', 'min_positive_history': 5} if algorithm == 'content' else
                       {'neighbors': best[0], 'min_common_users': minimum_common, 'cosine_shrinkage': 10,
                        'score': 'sum of weighted training likes times item cosine, divided by total user history weight'} if algorithm == 'item_item' else
                       {'score': 'number of training users with latest rating >=4'}),
            'validation': evaluate_recommender(state, data, 'validation', algorithm),
            'test': evaluate_recommender(state, data, 'test', algorithm)}
    report['fit_and_evaluation_seconds'] = time.perf_counter() - began
    return report


def graph_from_projection(projection):
    return nx.from_scipy_sparse_array(projection, edge_attribute='weight')


def community_partition(projection, k, algorithm, features=None):
    began = time.perf_counter(); graph = graph_from_projection(projection)
    active = np.flatnonzero(np.diff(projection.indptr) > 0)
    if projection.shape[0] < 3 or projection.nnz == 0 or not 2 <= k < len(active):
        raise ValueError('图投影为空或有连接的电影不足以支持所选社区数。')
    # Isolates have no similarity evidence. Do not turn identical zero feature
    # rows into an apparently meaningful movie community.
    if features is None:
        sub = projection[active][:, active]
        components = min(32, len(active) - 1)
        embedding = TruncatedSVD(n_components=components, random_state=42)
        active_features = normalize(embedding.fit_transform(normalize(sub)), norm='l2')
        features = np.zeros((projection.shape[0], components), dtype=active_features.dtype)
        features[active] = active_features
    else:
        active_features = features[active]
    if algorithm == 'kmeans':
        local = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(active_features)
    elif algorithm == 'agglomerative':
        local = AgglomerativeClustering(n_clusters=k, linkage='ward').fit_predict(active_features)
    else:
        raise ValueError('未登记的图社区算法。')
    labels = np.full(projection.shape[0], -1, dtype=int); labels[active] = local
    groups = [set(map(int, active[local == value])) for value in sorted(set(local))]
    isolates = set(range(len(labels))) - set(map(int, active))
    # NetworkX requires a partition of every node. Isolated singleton terms
    # contribute zero to modularity and are not reported as learned groups.
    modularity_groups = groups + [{i} for i in sorted(isolates)]
    total_weight = graph.size(weight='weight')
    within = sum(graph.subgraph(group).size(weight='weight') for group in groups)
    sample = np.sort(np.random.default_rng(42).choice(active, min(1200, len(active)), replace=False))
    silhouette = (float(silhouette_score(features[sample], labels[sample]))
                  if 1 < len(set(labels[sample])) < len(sample) else None)
    metrics = {'weighted_modularity': float(nx.community.modularity(graph, modularity_groups, weight='weight')),
               'weighted_cut_ratio': float((total_weight - within) / total_weight),
               'silhouette_in_graph_embedding': silhouette, 'silhouette_sample_nodes': len(sample),
               'community_count': len(groups), 'nodes': len(labels), 'assigned_nodes': len(active),
               'edges': graph.number_of_edges(), 'isolated_nodes': len(isolates),
               'unassigned_nodes': len(isolates), 'connected_components': nx.number_connected_components(graph),
               'embedding_dimensions': features.shape[1], 'fit_seconds': time.perf_counter() - began,
               'isolate_policy': 'no graph connections: unassigned (-1), not a learned community or noise diagnosis'}
    return labels, metrics, features


def fit_communities(projection, k):
    first, first_metrics, features = community_partition(projection, k, 'kmeans')
    second, second_metrics, _ = community_partition(projection, k, 'agglomerative', features)
    report = {'algorithms': {'kmeans': {'params': {'n_clusters': k, 'n_init': 10, 'random_state': 42}, 'metrics': first_metrics},
                             'agglomerative': {'params': {'n_clusters': k, 'linkage': 'ward'}, 'metrics': second_metrics}},
              'between_algorithm_ari': float(adjusted_rand_score(first[first >= 0], second[first >= 0])),
              'interpretation': 'Between-algorithm ARI is a partition comparison on the same movie set, not repeated-run stability. Cluster IDs are local to each algorithm.'}
    return {'kmeans': first, 'agglomerative': second}, report


def pagerank(projection, personalization=None, alpha=.85, tolerance=1e-10, max_iter=500):
    began = time.perf_counter()
    matrix = projection.tocsr().astype(float)
    n = matrix.shape[0]
    if n == 0 or matrix.nnz == 0:
        raise ValueError('图投影缺少有效连接，不能计算节点重要性。')
    teleport = np.ones(n) / n if personalization is None else np.asarray(personalization, dtype=float)
    if len(teleport) != n or not np.isfinite(teleport).all() or (teleport < 0).any() or teleport.sum() <= 0:
        raise ValueError('主题或种子没有有效电影连接。')
    teleport = teleport / teleport.sum()
    degree = np.asarray(matrix.sum(axis=1)).ravel()
    transition = sparse.diags(np.divide(1., degree, out=np.zeros_like(degree), where=degree > 0)) @ matrix
    score = np.ones(n) / n
    for iteration in range(1, max_iter + 1):
        updated = alpha * (np.asarray(transition.T @ score).ravel() + score[degree == 0].sum() * teleport) + (1 - alpha) * teleport
        error = float(np.abs(updated - score).sum()); score = updated
        if error < tolerance:
            return score, {'alpha': alpha, 'iterations': iteration, 'l1_residual': error, 'tolerance': tolerance,
                           'converged': True, 'score_sum': float(score.sum()), 'dangling_nodes': int((degree == 0).sum()),
                           'fit_seconds': time.perf_counter() - began,
                           'projection_matrix_bytes': int(matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes)}
    raise RuntimeError(f'PageRank 在 {max_iter} 次迭代内未收敛，残差 {error}。')
