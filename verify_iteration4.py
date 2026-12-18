"""Verify a saved iteration-four run without loading pickled models or calling an API."""

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

from movielens_agent.iteration4 import GENRES, classification, pca
from movielens_agent.iteration4.harness import check_answer, expected_table, total_usage
from movielens_agent.storage.artifacts import file_sha256, verify_manifest


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_movies(folder, summary):
    rows = read_json(folder / "movies.json")
    test = [row for row in rows if row["split"] == "test"]
    require(len({row["movie_id"] for row in rows}) == len(rows) == summary["n"],
            f"{folder}: MovieID 重复或样本数错误")
    require(len(test) == summary["test_n"] and len(rows) - len(test) == summary["train_n"],
            f"{folder}: 划分电影数错误")
    require(all(row["label"] == int(row["late_mean"] >= 4.0)
                and row["late_count"] - row["early_count"] in (0, 1) for row in rows),
            f"{folder}: 标签或早晚期划分错误")
    labels = [row["label"] for row in test]
    predictions = [row["prediction"] for row in test]
    require(sum(labels) == summary["test_positive"]
            and sum(row["label"] for row in rows) == summary["positive"]
            and summary["negative"] + summary["positive"] == len(rows), f"{folder}: 正负类数量不符")
    require(confusion_matrix(labels, predictions, labels=[0, 1]).tolist() == summary["confusion_matrix"],
            f"{folder}: 混淆矩阵不符")
    scores = precision_recall_fscore_support(labels, predictions, average="binary", zero_division=0)
    actual = [accuracy_score(labels, predictions), *scores[:3]]
    require(np.allclose(actual, [summary[k] for k in classification.MEAN_FIELDS], rtol=0, atol=1e-12),
            f"{folder}: 测试指标不符")
    require((folder / "forest.joblib").stat().st_size > 0, f"{folder}: 缺少模型")


def audit_model_means(answer, table):
    """Keep the original numeric answers, including incorrect values, for the error analysis."""
    require(check_answer(answer, table) == ["平均指标不符"], "回答错误不限于均值，不能单独复核均值")
    text = answer.strip()
    if text.startswith("```"):
        text = "\n".join(text.splitlines()[1:-1])
    means = json.loads(text).get("means")
    require(isinstance(means, dict) and means.keys() == table["means"].keys()
            and all(type(v) in (float, int) and np.isfinite(v) for v in means.values()),
            "模型均值字段缺失或非数值")
    return means


def verify_run(directory, source=None, *, audit_means=False):
    manifest = read_json(directory / "manifest.json")
    reviewing = audit_means and manifest["status"] == "review" and manifest["experiment"] == "live"
    require(manifest["status"] == "completed" or reviewing, "该运行未通过，检查 comparison.json 和 trace.json")
    model_means = {}
    if source is not None:
        verify_manifest(source)
        require(file_sha256(source / "manifest.json") == manifest["source_manifest_sha256"],
                "上游清单与实验记录不匹配")
    for name, digest in manifest["artifacts"].items():
        path = (directory / name).resolve()
        require(path.is_relative_to(directory.resolve()) and path.is_file() and file_sha256(path) == digest,
                f"产物缺失或已改变：{name}")
    experiment = manifest["experiment"]
    modes = ("local",) if experiment == "local" else ("standard", "ptc")
    comparisons = read_json(directory / "comparison.json")
    calls = 0
    for task in manifest["tasks"]:
        tool = classification if task.startswith("1.") else pca
        genres = GENRES[:1] if task.endswith(".1") else GENRES
        reference = None
        for mode in modes:
            folder = directory / task / mode
            trace = read_json(folder / "trace.json")
            mean_error = (reviewing and task == "1.2" and trace["status"] == "review"
                          and trace["problems"] == ["平均指标不符"])
            require(trace["experiment"] == experiment and trace["mode"] == mode
                    and (trace["status"] == "completed" or mean_error), f"{folder}: 运行状态不符")
            require([event["genre"] for event in trace["calls"]] == list(genres),
                    f"{folder}: 调用次数或顺序不符")
            calls += len(genres)
            reports = []
            for genre in genres:
                report = read_json(folder / genre / "report.json")
                row = report["summary"]
                require(row["genre"] == genre, f"{folder}: 类型不一致")
                if tool is classification and row["status"] == "ok":
                    verify_movies(folder / genre, row)
                reports.append(report)
            table = expected_table(reports, tool.MEAN_FIELDS)
            require(table == read_json(folder / "table.json"), f"{folder}: 汇总表错误")
            pair = (trace["prompt"], reports)
            require(reference is None or pair == reference, f"{folder}: Prompt 或业务结果不一致")
            reference = pair
            require(len(trace["requests"]) == trace["model_requests"]
                    and total_usage(trace["requests"]) == trace["usage"], f"{folder}: 计量不符")
            if experiment == "live":
                require(trace["usage"] is not None, f"{folder}: 缺失用量")
                answer = trace["requests"][-1]["message"]["content"]
                if mean_error:
                    model_means[mode] = audit_model_means(answer, table)
                else:
                    require(not check_answer(answer, table), f"{folder}: 最终回答与工具输出不符")
            else:
                require(not trace["requests"] and trace["usage"] is None, f"{folder}: 离线运行出现模型用量")
        require(not comparisons[task]["different_genres"], f"{task}: 明细不一致")
    require(not reviewing or model_means, "找不到可复核的模型均值错误")
    result = {"experiment": experiment, "tasks": manifest["tasks"], "business_calls": calls,
              "verified_files": len(manifest["artifacts"]), "source_checked": source is not None}
    if reviewing:
        result.update(status="review", model_means=model_means)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source", type=Path, help="同时复核迭代一清洗文件和清单")
    args = parser.parse_args()
    try:
        print(json.dumps(verify_run(args.directory, args.source), ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(1, f"核验失败：{exc}\n")
