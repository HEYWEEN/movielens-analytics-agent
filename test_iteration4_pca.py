"""Unit tests for iteration-four PCA dimensionality reduction and neighbor-retention audit."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from movielens_agent.analysis.common import GENRES as ALL_GENRES
from movielens_agent.analysis.common import GENRE_INDEX
from movielens_agent.iteration4 import pca


class PcaAlgorithmTests(unittest.TestCase):
    def test_equal_distance_neighbors_break_ties_by_ascending_user_id(self):
        # All 12 library points are at identical distance 1.0 from query [0, 0, ...].
        query = np.zeros((1, 4), dtype=np.float64)
        library = np.tile(np.array([1.0, 0.0, 0.0, 0.0]), (12, 1))
        # Deliberately unsorted user IDs; top 10 must be the 10 smallest IDs in ascending order.
        library_ids = np.array([50, 12, 7, 99, 3, 25, 1, 88, 14, 6, 40, 2], dtype=np.int64)
        neighbors = pca.top_k_neighbors(query, library, library_ids, k=10)
        self.assertEqual(neighbors[0].tolist(), [1, 2, 3, 6, 7, 12, 14, 25, 40, 50])

    def test_audit_sample_indices_boundaries(self):
        self.assertEqual(pca.audit_sample_indices(0), [])
        self.assertEqual(pca.audit_sample_indices(1), [0])
        self.assertEqual(pca.audit_sample_indices(2), [0, 1])
        self.assertEqual(pca.audit_sample_indices(32), list(range(32)))
        indices_33 = pca.audit_sample_indices(33)
        self.assertEqual(len(indices_33), 32)
        self.assertEqual(indices_33[0], 0)
        self.assertEqual(indices_33[-1], 32)
        indices_100 = pca.audit_sample_indices(100)
        self.assertEqual(len(indices_100), 32)
        self.assertEqual(indices_100, [i * 99 // 31 for i in range(32)])

    def test_no_candidate_meets_criteria_keeps_18_dims(self):
        # Construct 18-D data with nearly uniform variance across all 18 orthogonal axes
        # so even 12 components explain only ~12/18 = 66.7% (< 80%), forcing fallback to 18 dims.
        rng = np.random.default_rng(7)
        n_fit, n_val, n_test = 36, 10, 10
        eye = np.eye(18, dtype=np.float64)
        x_fit = np.vstack([eye, eye]) + rng.normal(0.0, 1e-4, size=(n_fit, 18))
        x_val = rng.normal(0.0, 1.0, size=(n_val, 18))
        x_test = rng.normal(0.0, 1.0, size=(n_test, 18))

        profiles = {}
        high_counts = np.full(18, 10, dtype=np.int64)
        fit_ids = list(range(1, n_fit + 1))
        val_ids = list(range(101, 101 + n_val))
        test_ids = list(range(201, 201 + n_test))
        for uid, vec in zip(fit_ids, x_fit):
            profiles[uid] = {"vector": vec, "high_counts": high_counts.copy()}
        for uid, vec in zip(val_ids, x_val):
            profiles[uid] = {"vector": vec, "high_counts": high_counts.copy()}
        for uid, vec in zip(test_ids, x_test):
            profiles[uid] = {"vector": vec, "high_counts": high_counts.copy()}
        split = {"fit": fit_ids, "val": val_ids, "test": test_ids}

        with tempfile.TemporaryDirectory() as tmp:
            report = pca.evaluate_pca("Action", profiles, split, Path(tmp))
            summary = report["summary"]
            self.assertEqual(summary["status"], "ok")
            self.assertEqual(summary["dimensions"], 18)
            self.assertEqual(summary["compression"], 0.0)
            self.assertEqual(summary["test_retention"], 1.0)
            self.assertEqual(summary["test_rmse"], 0.0)
            self.assertEqual(summary["verdict"], "通过")
            self.assertEqual(summary["fallback_n"], 0)
            self.assertEqual(summary["audit_n"], n_test)
            self.assertEqual(summary["worst_kept"], 10)
            self.assertEqual(summary["worst_user"], 201)
            self.assertIsNone(report["details"]["artifacts"]["model"])
            self.assertTrue(all(not c["meets_criteria"] for c in report["details"]["candidates"]))

    def test_worst_user_tie_breaks_by_smallest_user_id(self):
        # Mock neighbor_kept_counts so multiple test users tie at kept=5,
        # verifying worst_user selects the smallest user_id among tied minimums.
        rng = np.random.default_rng(123)
        high_counts = np.full(18, 10, dtype=np.int64)
        # Low-rank 2D signal so d=2 easily explains >99% variance.
        basis = rng.normal(0.0, 1.0, size=(2, 18))
        fit_ids = list(range(1, 21))
        val_ids = list(range(101, 107))
        test_ids = [305, 301, 309, 302, 310]  # unsorted in split; evaluate_pca sorts to [301, 302, 305, 309, 310]

        profiles = {}
        for uid in fit_ids + val_ids + test_ids:
            vec = rng.normal(0.0, 1.0, size=2) @ basis
            profiles[uid] = {"vector": vec, "high_counts": high_counts.copy()}
        split = {"fit": fit_ids, "val": val_ids, "test": test_ids}

        original_kept = pca.neighbor_kept_counts

        def fake_kept(orig, red):
            if len(orig) == len(test_ids):
                # Corresponds to sorted test_ids: [301, 302, 305, 309, 310]
                return np.array([9, 5, 8, 5, 7], dtype=np.int64)
            return original_kept(orig, red)

        with tempfile.TemporaryDirectory() as tmp, patch.object(pca, "neighbor_kept_counts", side_effect=fake_kept):
            report = pca.evaluate_pca("Action", profiles, split, Path(tmp))
            summary = report["summary"]
            self.assertEqual(summary["status"], "ok")
            self.assertEqual(summary["dimensions"], 2)
            # Users 302 (5), 309 (5), 310 (7) are < 8 => fallback_n = 3
            self.assertEqual(summary["fallback_n"], 3)
            # Minimum kept is 5, tied between 302 and 309 => smallest user_id is 302
            self.assertEqual(summary["worst_kept"], 5)
            self.assertEqual(summary["worst_user"], 302)
            # Full test mean retention = (9+5+8+5+7)/(5*10) = 0.68 < 0.80 => 需复核
            self.assertAlmostEqual(summary["test_retention"], 0.68, places=6)
            self.assertEqual(summary["verdict"], "需复核")

    def test_insufficient_sample_returns_status_and_reason(self):
        high_counts = np.zeros(18, dtype=np.int64)
        high_counts[GENRE_INDEX["Action"]] = 5
        profiles = {uid: {"vector": np.ones(18) / 18.0, "high_counts": high_counts.copy()} for uid in range(1, 15)}
        split = {"fit": list(range(1, 9)), "val": [9, 10], "test": [11, 12]}  # fit_n=8 < 10
        with tempfile.TemporaryDirectory() as tmp:
            report = pca.evaluate_pca("Action", profiles, split, Path(tmp))
            self.assertEqual(report["summary"]["status"], "insufficient")
            self.assertIn("拟合集人数", report["summary"]["reason"])

    def test_profiles_and_split_filters_t1_and_multi_genre_counts(self):
        flags_action_comedy = np.zeros(len(ALL_GENRES), dtype=np.float32)
        flags_action_comedy[GENRE_INDEX["Action"]] = 1
        flags_action_comedy[GENRE_INDEX["Comedy"]] = 1
        flags_drama = np.zeros(len(ALL_GENRES), dtype=np.float32)
        flags_drama[GENRE_INDEX["Drama"]] = 1
        movies = {
            1: {"title": "M1 (1995)", "genres": ["Action", "Comedy"], "flags": flags_action_comedy, "year": 1995},
            2: {"title": "M2 (1996)", "genres": ["Drama"], "flags": flags_drama, "year": 1996},
        }
        # User 10: 20 ratings <= T1, 10 high on movie 1 (Action+Comedy), 10 low on movie 2 -> eligible
        # User 20: 19 ratings <= T1 (+ 5 after T1) -> excluded (< 20 up to T1)
        # User 30: 20 ratings <= T1, all rating=3 (no high rating) -> excluded
        uids, mids, ratings, timestamps = [], [], [], []
        for i in range(10):
            uids.append(10); mids.append(1); ratings.append(5); timestamps.append(100 + i)
            uids.append(10); mids.append(2); ratings.append(2); timestamps.append(200 + i)
        for i in range(19):
            uids.append(20); mids.append(1); ratings.append(5); timestamps.append(100 + i)
        for i in range(5):
            uids.append(20); mids.append(1); ratings.append(5); timestamps.append(1000 + i)  # > T1
        for i in range(20):
            uids.append(30); mids.append(1); ratings.append(3); timestamps.append(100 + i)

        ts_arr = np.asarray(timestamps, dtype=np.int64)
        data = SimpleNamespace(
            t1=500,
            movies=movies,
            user_ids=np.asarray(uids, dtype=np.int32),
            movie_ids=np.asarray(mids, dtype=np.int32),
            ratings=np.asarray(ratings, dtype=np.uint8),
            timestamps=ts_arr,
            split={"train": np.flatnonzero(ts_arr <= 500)},
        )
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp)
            profiles, split = pca.build_profiles_and_split(data, shared)
            self.assertEqual(list(profiles.keys()), [10])
            vec = profiles[10]["vector"]
            # 10 high ratings on Action|Comedy -> Action=10, Comedy=10, sum=20 -> 0.5 each
            self.assertAlmostEqual(vec[GENRE_INDEX["Action"]], 0.5, places=12)
            self.assertAlmostEqual(vec[GENRE_INDEX["Comedy"]], 0.5, places=12)
            self.assertAlmostEqual(float(vec.sum()), 1.0, places=12)
            self.assertEqual(sum(len(v) for v in split.values()), 1)
            spec = json.loads((shared / "profile_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["eligible_users"], 1)


if __name__ == "__main__":
    unittest.main()
