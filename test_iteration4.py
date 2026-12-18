"""Regression checks for the movie split and the two tool protocols. No network or course data."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from movielens_agent.iteration4 import GENRES, classification, ptc
from movielens_agent.iteration4.harness import Harness, check_answer, expected_table, total_usage
from verify_iteration4 import audit_model_means


class MovieTests(unittest.TestCase):
    def test_temporal_ties_odd_count_and_label_boundary(self):
        data = SimpleNamespace(
            movies={i: {"year": 2000} for i in (1, 2, 3)},
            user_ids=np.array([4, 3, 1, 2, 5, 7, 6, 8]),
            movie_ids=np.array([1, 1, 1, 1, 1, 2, 2, 3]),
            timestamps=np.array([3, 2, 1, 2, 4, 2, 1, 1]),
            ratings=np.array([4, 5, 1, 3, 3, 4, 2, 5]),
        )
        rows = classification.movie_samples(data, {})
        self.assertEqual(set(rows), {1, 2})
        self.assertEqual([rows[1][key] for key in classification.FEATURES], [2, 2, 1, 2000])
        self.assertEqual((rows[1]["late_count"], rows[1]["label"]), (3, 1))
        self.assertEqual(rows[2]["early_std"], 0)
        data.ratings[1] = 1
        changed = classification.movie_samples(data, {})
        self.assertEqual(changed[1]["label"], 0)
        for field in classification.FEATURES:
            self.assertEqual(changed[1][field], rows[1][field])

    def test_year_recovery_rejects_multiple_years_or_wrong_genres(self):
        movies = {i: {"genres": ["Action"], "year": None} for i in (1, 2, 3)}
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "movies.dat"
            raw.write_text("1::A (1987)::Action\n1::A (1988)::Action\n2::B (1987)::Drama\n"
                           "3::C (1990)::Action\n", encoding="latin-1")
            self.assertEqual(classification.recover_years(movies, raw), {3: 1990})

    def test_insufficient_sample_remains_in_table(self):
        report = classification.classify_genre("Action", None, {}, {})
        ok = {"summary": {"genre": "Drama", "status": "ok", "f1": 0.2}}
        table = expected_table([report, ok], ["f1"])
        self.assertTrue(table["rows"][0]["reason"])
        self.assertEqual(table["means"], {"f1": 0.2})


def fake_evaluate(genre, directory):
    return {"summary": {"genre": genre, "status": "ok", "score": 0.5},
            "details": {"only_in_full_report": [1, 2, 3]}}


def completion(calls=None, answer=None):
    message = {"role": "assistant", "content": answer}
    if calls:
        message["tool_calls"] = [
            {"id": str(i), "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(calls)]
    return {"message": message, "model": "test", "finish_reason": "tool_calls" if calls else "stop",
            "usage": {"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10}}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tool = SimpleNamespace(TOOL_NAME="one_genre", MEAN_FIELDS=["score"],
                                    PROMPTS={"2.2": "same task prompt"})
        self.rows = [fake_evaluate(g, None)["summary"] for g in GENRES]
        self.answer = json.dumps({"rows": self.rows, "means": {"score": 0.5}, "analysis": "test"})

    def harness(self, mode):
        return Harness(self.root / mode, "2.2", mode, self.tool, GENRES, fake_evaluate)

    def require_deno(self):
        try:
            ptc.deno_path()
        except RuntimeError as exc:
            self.skipTest(str(exc))

    def test_ten_calls_can_share_one_request_and_all_turns_are_counted(self):
        run = self.harness("standard")
        calls = [("one_genre", {"genre": g}) for g in GENRES]
        with patch("movielens_agent.core.deepseek_client.complete",
                   side_effect=[completion(calls), completion(answer=self.answer)]):
            run.run("live")
        self.assertEqual(run.trace["status"], "completed")
        self.assertEqual((run.trace["business_calls"], run.trace["model_requests"]), (10, 2))
        self.assertEqual(run.trace["usage"]["total_tokens"], 20)
        self.assertIn("only_in_full_report", run.trace["returns"][0]["content"])

    def test_real_typescript_with_simulated_provider_only_returns_summaries(self):
        self.require_deno()
        run = self.harness("ptc")
        # The PCA run redeclared the injected genres variable and returned fenced JSON.
        code = f"const genres: string[] = {json.dumps(GENRES)};\n" + ptc.CHECK_PROGRAM
        calls = [("run_typescript", {"code": code})]
        with patch("movielens_agent.core.deepseek_client.complete",
                   side_effect=[completion(calls), completion(answer=f"```json\n{self.answer}\n```")]):
            run.run("live")
        self.assertEqual(run.trace["status"], "completed")
        self.assertEqual(run.trace["business_calls"], 10)
        self.assertEqual(len(run.trace["returns"]), 1)
        self.assertEqual(json.loads(run.trace["returns"][0]["content"]), self.rows)
        self.assertTrue((run.directory / "Thriller" / "report.json").is_file())

    def test_duplicate_calls_fail_and_preserve_trace(self):
        run = self.harness("standard")
        with patch("movielens_agent.core.deepseek_client.complete",
                   return_value=completion([("one_genre", {"genre": "Action"})] * 2)):
            with self.assertRaisesRegex(ValueError, "重复"):
                run.run("live")
        trace = json.loads((run.directory / "trace.json").read_text(encoding="utf-8"))
        self.assertEqual(trace["status"], "failed")
        self.assertEqual(trace["business_calls"], 1)

    def test_missing_usage_and_wrong_final_numbers_are_not_accepted(self):
        self.assertIsNone(total_usage([completion(), {"usage": None}]))
        self.assertIsNone(total_usage([]))
        table = {"rows": self.rows, "means": {"score": 0.51}}
        self.assertIn("平均指标不符", check_answer(self.answer, table))
        self.assertIn("平均指标不符", check_answer(f"```json\n{self.answer}\n```", table))
        self.rows[0]["score"] = 0.6
        self.assertIn("Action", check_answer(self.answer, table)[0])

    def test_mean_audit_preserves_errors_but_rejects_bad_rows_and_missing_values(self):
        table = {"rows": self.rows, "means": {"score": 0.51}}
        self.assertEqual(audit_model_means(f"```json\n{self.answer}\n```", table), {"score": 0.5})
        for bad in ({"rows": self.rows[:-1]}, {"means": {}}, {"means": {"score": None}}):
            with self.subTest(fields=list(bad)), self.assertRaises(ValueError):
                audit_model_means(json.dumps({**json.loads(self.answer), **bad}), table)

    def test_ptc_denies_environment_access_and_rejects_fabricated_rows(self):
        self.require_deno()
        with self.assertRaises(ValueError):
            ptc.execute('Deno.env.get("PATH"); return [];', GENRES, lambda _: None)
        run = self.harness("ptc")
        run.directory.mkdir()
        with self.assertRaisesRegex(ValueError, "摘要"):
            run.program("return [];")
