"""User-level PCA dimensionality reduction and neighbor-retention audit for tasks 2.1 and 2.2."""

from __future__ import annotations

import math
from pathlib import Path

import joblib
import numpy as np
from scipy.spatial.distance import cdist
from sklearn.decomposition import PCA

from movielens_agent.analysis.common import GENRES as ALL_GENRES
from movielens_agent.analysis.common import GENRE_INDEX
from . import GENRES, write_json

TOOL_NAME = "evaluate_pca"
MEAN_FIELDS = ()
CANDIDATE_DIMS = (2, 4, 6, 8, 10, 12)
FULL_DIMS = len(ALL_GENRES)
TOP_K = 10
MIN_RATINGS = 20
HIGH_RATING_THRESHOLD = 4
MIN_GENRE_HIGH_RATINGS = 5
RETENTION_THRESHOLD = 0.80
EXPLAINED_VARIANCE_THRESHOLD = 0.80
FALLBACK_KEPT_THRESHOLD = 8
MAX_AUDIT_USERS = 32
SPLIT_SEED = 42

PROMPTS = {
    "2.1": (
        "对 Action 偏好用户完成一次 PCA 降维与近邻验收评估。评估 2、4、6、8、10、12 六个候选维数并自动选维，"
        "汇总拟合/验证/测试三组人数、推荐维数、压缩比例、全测试集近邻保留率、重构 RMSE、验收状态，"
        "以及抽查人数、回退候选数、最差抽查用户及其保留数。分析中区分全测试集指标与抽查统计。"
    ),
    "2.2": (
        f"按 {'、'.join(GENRES)} 的顺序逐类独立调用 PCA 评估工具，每类一次。"
        "每类一行列出三组人数、推荐维数、压缩比例、测试保留率、重构 RMSE、验收状态、"
        "回退候选数、抽查人数、最差用户及其保留数，保留异常类型和原因。"
        "结合压缩比例、保留率与回退候选数，简析不同类型用户的降维表现差异。"
    ),
}


def build_profiles_and_split(data, shared_dir: Path | None = None):
    """Build 18-D high-rating-share user profiles (<= T1) and global 64/16/20 split."""
    train_idx = data.split["train"]
    t1_uids = data.user_ids[train_idx]
    t1_mids = data.movie_ids[train_idx]
    t1_ratings = data.ratings[train_idx]

    unique_uids, rating_counts = np.unique(t1_uids, return_counts=True)
    uid_to_pos = {int(uid): pos for pos, uid in enumerate(unique_uids.tolist())}

    high_mask = t1_ratings >= HIGH_RATING_THRESHOLD
    high_uids = t1_uids[high_mask]
    high_mids = t1_mids[high_mask]

    genre_high_counts = np.zeros((len(unique_uids), FULL_DIMS), dtype=np.int64)
    has_high_rating = np.zeros(len(unique_uids), dtype=bool)

    movie_flags = {mid: info["flags"].astype(np.int64) for mid, info in data.movies.items()}
    for uid, mid in zip(high_uids.tolist(), high_mids.tolist()):
        pos = uid_to_pos[uid]
        has_high_rating[pos] = True
        genre_high_counts[pos] += movie_flags[mid]

    eligible_mask = (rating_counts >= MIN_RATINGS) & has_high_rating
    eligible_positions = np.flatnonzero(eligible_mask)
    eligible_ids = unique_uids[eligible_positions].astype(np.int64)
    # unique_uids is already strictly ascending; enforce explicitly for safety.
    order = np.argsort(eligible_ids)
    eligible_positions = eligible_positions[order]
    eligible_ids = eligible_ids[order]

    counts_matrix = genre_high_counts[eligible_positions]
    totals = counts_matrix.sum(axis=1, keepdims=True)
    profiles_matrix = counts_matrix.astype(np.float64) / totals.astype(np.float64)

    profiles = {
        int(uid): {
            "vector": profiles_matrix[idx],
            "high_counts": counts_matrix[idx],
        }
        for idx, uid in enumerate(eligible_ids.tolist())
    }

    rng = np.random.default_rng(SPLIT_SEED)
    permuted = rng.permutation(eligible_ids)
    n_total = len(permuted)
    fit_end = math.floor(0.64 * n_total)
    val_end = math.floor(0.80 * n_total)
    split = {
        "fit": [int(uid) for uid in permuted[:fit_end].tolist()],
        "val": [int(uid) for uid in permuted[fit_end:val_end].tolist()],
        "test": [int(uid) for uid in permuted[val_end:].tolist()],
    }

    if shared_dir is not None:
        write_json(shared_dir / "profile_spec.json", {
            "t1": int(data.t1),
            "genres": list(ALL_GENRES),
            "min_ratings": MIN_RATINGS,
            "high_rating_threshold": HIGH_RATING_THRESHOLD,
            "normalization": "genre_high_count / sum_of_genre_high_counts",
            "standardize_per_feature": False,
            "eligible_users": int(n_total),
        })
        write_json(shared_dir / "global_split.json", {
            "seed": SPLIT_SEED,
            "ratios": {"fit": 0.64, "val": 0.16, "test": 0.20},
            "counts": {name: len(ids) for name, ids in split.items()},
            "splits": split,
        })

    return profiles, split


def top_k_neighbors(query_matrix: np.ndarray, library_matrix: np.ndarray, library_ids: np.ndarray, k: int = TOP_K):
    """Retrieve exact top-k Euclidean neighbors, breaking distance ties by ascending user_id."""
    if len(query_matrix) == 0:
        return np.empty((0, k), dtype=np.int64)
    distances = cdist(query_matrix, library_matrix, metric="euclidean")
    result = np.empty((len(query_matrix), k), dtype=np.int64)
    for row_idx in range(len(query_matrix)):
        order = np.lexsort((library_ids, distances[row_idx]))
        result[row_idx] = library_ids[order[:k]]
    return result


def neighbor_kept_counts(orig_neighbors: np.ndarray, reduced_neighbors: np.ndarray) -> np.ndarray:
    """Count exact intersection sizes between original and reduced top-k neighbor lists."""
    kept = np.empty(len(orig_neighbors), dtype=np.int64)
    for idx in range(len(orig_neighbors)):
        kept[idx] = len(set(orig_neighbors[idx].tolist()).intersection(reduced_neighbors[idx].tolist()))
    return kept


def audit_sample_indices(n: int, max_samples: int = MAX_AUDIT_USERS) -> list[int]:
    """Select up to max_samples evenly spaced indices from 0..n-1."""
    if n <= 0:
        return []
    m = min(max_samples, n)
    if m == 1:
        return [0]
    return [i * (n - 1) // (m - 1) for i in range(m)]


def reconstruction_rmse(original: np.ndarray, reconstructed: np.ndarray) -> float:
    return float(np.sqrt(np.mean((original - reconstructed) ** 2)))


def evaluate_pca(genre: str, profiles: dict, split: dict, directory: Path):
    """Run full task-2.1 PCA fitting, model selection, testing, and neighbor audit for one genre."""
    genre_idx = GENRE_INDEX[genre]
    fit_ids = sorted(uid for uid in split["fit"] if int(profiles[uid]["high_counts"][genre_idx]) >= MIN_GENRE_HIGH_RATINGS)
    val_ids = sorted(uid for uid in split["val"] if int(profiles[uid]["high_counts"][genre_idx]) >= MIN_GENRE_HIGH_RATINGS)
    test_ids = sorted(uid for uid in split["test"] if int(profiles[uid]["high_counts"][genre_idx]) >= MIN_GENRE_HIGH_RATINGS)

    summary = {
        "genre": genre,
        "status": "ok",
        "fit_n": len(fit_ids),
        "val_n": len(val_ids),
        "test_n": len(test_ids),
    }
    if len(fit_ids) < TOP_K or len(val_ids) == 0 or len(test_ids) == 0:
        reasons = []
        if len(fit_ids) < TOP_K:
            reasons.append(f"拟合集人数为 {len(fit_ids)}，少于检索前 {TOP_K} 近邻所需下限")
        if len(val_ids) == 0:
            reasons.append("验证集人数为 0")
        if len(test_ids) == 0:
            reasons.append("测试集人数为 0")
        summary.update(status="insufficient", reason="；".join(reasons))
        details = {
            "genre": genre,
            "min_genre_high_ratings": MIN_GENRE_HIGH_RATINGS,
            "split_counts": {"fit": len(fit_ids), "val": len(val_ids), "test": len(test_ids)},
            "reason": summary["reason"],
        }
        return {"summary": summary, "details": details}

    fit_id_arr = np.asarray(fit_ids, dtype=np.int64)
    x_fit = np.vstack([profiles[uid]["vector"] for uid in fit_ids])
    x_val = np.vstack([profiles[uid]["vector"] for uid in val_ids])
    x_test = np.vstack([profiles[uid]["vector"] for uid in test_ids])

    val_orig_neighbors = top_k_neighbors(x_val, x_fit, fit_id_arr, k=TOP_K)
    test_orig_neighbors = top_k_neighbors(x_test, x_fit, fit_id_arr, k=TOP_K)

    candidates = []
    fitted_models = {}
    selected_dim = None
    max_possible_dim = min(len(fit_ids), FULL_DIMS)

    for dim in CANDIDATE_DIMS:
        if dim > max_possible_dim:
            candidates.append({
                "dimensions": dim,
                "status": "skipped",
                "reason": f"候选维数 {dim} 超过最大可用维数 {max_possible_dim}",
                "explained_variance_ratio": None,
                "val_retention": None,
                "val_rmse": None,
                "meets_criteria": False,
            })
            continue
        model = PCA(n_components=dim, svd_solver="full")
        z_fit = model.fit_transform(x_fit)
        z_val = model.transform(x_val)
        x_val_recon = model.inverse_transform(z_val)

        explained_var = float(np.sum(model.explained_variance_ratio_))
        val_red_neighbors = top_k_neighbors(z_val, z_fit, fit_id_arr, k=TOP_K)
        val_kept = neighbor_kept_counts(val_orig_neighbors, val_red_neighbors)
        val_retention = float(np.mean(val_kept / float(TOP_K)))
        val_rmse = reconstruction_rmse(x_val, x_val_recon)
        meets = bool(explained_var >= EXPLAINED_VARIANCE_THRESHOLD and val_retention >= RETENTION_THRESHOLD)

        candidates.append({
            "dimensions": dim,
            "status": "ok",
            "explained_variance_ratio": explained_var,
            "val_retention": val_retention,
            "val_rmse": val_rmse,
            "meets_criteria": meets,
        })
        fitted_models[dim] = (model, z_fit)
        if meets and selected_dim is None:
            selected_dim = dim

    if selected_dim is None:
        selected_dim = FULL_DIMS
        selection_reason = (
            f"全部候选维数均未同时满足累计解释方差比 >= {EXPLAINED_VARIANCE_THRESHOLD:.0%} "
            f"且验证近邻保留率 >= {RETENTION_THRESHOLD:.0%}，保留原始 {FULL_DIMS} 维"
        )
        test_red_neighbors = test_orig_neighbors.copy()
        test_kept = np.full(len(test_ids), TOP_K, dtype=np.int64)
        test_retention = 1.0
        test_rmse = 0.0
        selected_model = None
    else:
        selected_candidate = next(item for item in candidates if item["dimensions"] == selected_dim)
        selection_reason = (
            f"选择最小达标维数 {selected_dim}（累计解释方差比 {selected_candidate['explained_variance_ratio']:.4f} >= 0.80，"
            f"验证近邻保留率 {selected_candidate['val_retention']:.4f} >= 0.80）"
        )
        selected_model, z_fit = fitted_models[selected_dim]
        z_test = selected_model.transform(x_test)
        x_test_recon = selected_model.inverse_transform(z_test)
        test_red_neighbors = top_k_neighbors(z_test, z_fit, fit_id_arr, k=TOP_K)
        test_kept = neighbor_kept_counts(test_orig_neighbors, test_red_neighbors)
        test_retention = float(np.mean(test_kept / float(TOP_K)))
        test_rmse = reconstruction_rmse(x_test, x_test_recon)

    compression = float(1.0 - selected_dim / float(FULL_DIMS))
    verdict = "通过" if test_retention >= RETENTION_THRESHOLD else "需复核"

    sampled_indices = audit_sample_indices(len(test_ids), MAX_AUDIT_USERS)
    audit_records = []
    for idx in sampled_indices:
        kept_val = int(test_kept[idx])
        audit_records.append({
            "user_id": int(test_ids[idx]),
            "kept_count": kept_val,
            "retention": float(kept_val / float(TOP_K)),
            "fallback_candidate": bool(kept_val < FALLBACK_KEPT_THRESHOLD),
            "original_neighbors": [int(uid) for uid in test_orig_neighbors[idx].tolist()],
            "reduced_neighbors": [int(uid) for uid in test_red_neighbors[idx].tolist()],
        })

    fallback_records = [item for item in audit_records if item["fallback_candidate"]]
    worst_record = min(audit_records, key=lambda item: (item["kept_count"], item["user_id"]))
    audit_mean_retention = float(np.mean([item["retention"] for item in audit_records]))

    summary.update(
        dimensions=int(selected_dim),
        compression=compression,
        test_retention=test_retention,
        test_rmse=test_rmse,
        verdict=verdict,
        fallback_n=len(fallback_records),
        audit_n=len(audit_records),
        worst_user=int(worst_record["user_id"]),
        worst_kept=int(worst_record["kept_count"]),
    )

    write_json(directory / "candidates.json", {
        "genre": genre,
        "selected_dimensions": int(selected_dim),
        "selection_reason": selection_reason,
        "candidates": candidates,
    })
    write_json(directory / "audit.json", {
        "genre": genre,
        "test_n": len(test_ids),
        "audit_n": len(audit_records),
        "fallback_threshold": FALLBACK_KEPT_THRESHOLD,
        "fallback_n": len(fallback_records),
        "audit_mean_retention": audit_mean_retention,
        "worst_user": int(worst_record["user_id"]),
        "worst_kept": int(worst_record["kept_count"]),
        "records": audit_records,
    })
    model_artifact = None
    if selected_model is not None:
        model_artifact = "pca.joblib"
        joblib.dump(selected_model, directory / model_artifact, compress=3)

    details = {
        "genre": genre,
        "split_counts": {"fit": len(fit_ids), "val": len(val_ids), "test": len(test_ids)},
        "candidates": candidates,
        "selected_dimensions": int(selected_dim),
        "selection_reason": selection_reason,
        "test_metrics": {
            "test_n": len(test_ids),
            "test_retention": test_retention,
            "test_rmse": test_rmse,
            "compression": compression,
            "verdict": verdict,
        },
        "audit_summary": {
            "audit_n": len(audit_records),
            "audit_mean_retention": audit_mean_retention,
            "fallback_n": len(fallback_records),
            "fallback_users": [item["user_id"] for item in fallback_records],
            "worst_user": int(worst_record["user_id"]),
            "worst_kept": int(worst_record["kept_count"]),
        },
        "audit_records": audit_records,
        "artifacts": {
            "candidates": "candidates.json",
            "audit": "audit.json",
            "model": model_artifact,
        },
    }
    return {"summary": summary, "details": details}


def prepare(data, raw_dir, shared_dir):
    """Build global 18-D profiles and split once, then return per-genre evaluate()."""
    profiles, split = build_profiles_and_split(data, shared_dir)

    def evaluate(genre, directory):
        return evaluate_pca(genre, profiles, split, directory)

    return evaluate
