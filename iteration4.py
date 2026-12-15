"""Run one direction or one paired task, without the chat UI's history or truncation."""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import uuid

import numpy as np
import sklearn

from movielens_agent.analysis.common import load_dataset
from movielens_agent.core.deepseek_client import DEFAULT_MODEL, DeepSeekError
from movielens_agent.iteration4 import GENRES, ROOT, classification, pca, ptc, write_json
from movielens_agent.iteration4.harness import Harness, MAX_TOKENS
from movielens_agent.storage.artifacts import file_sha256

TOOLS = {"1": classification, "2": pca}


def write_table(path, table):
    rows = table["rows"].copy()
    if table["means"]:
        rows.append({"genre": "mean", **table["means"]})
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                             for k, v in row.items()})


def records(folder):
    """Compare reports and audit records, excluding serialized model binaries."""
    return {file.relative_to(folder).as_posix(): file_sha256(file)
            for file in folder.rglob("*") if file.is_file() and file.suffix != ".joblib"}


def compare(runs, experiment):
    summary = {}
    for run in runs:
        trace = run.trace
        summary[run.mode] = {key: trace[key] for key in (
            "status", "business_calls", "model_requests", "returned_chars", "usage", "problems")}
    result = {"modes": summary, "savings_percent": None, "different_genres": []}
    if len(runs) == 1:
        return result
    standard, program = runs
    for genre in standard.genres:
        if records(standard.directory / genre) != records(program.directory / genre):
            result["different_genres"].append(genre)
    if experiment == "live":
        models = sorted({request["model"] for run in runs for request in run.trace["requests"]})
        result["models"] = models
        valid = (len(models) == 1 and not result["different_genres"]
                 and all(run.trace["status"] == "completed" for run in runs))
        if valid:
            base = standard.trace["usage"]["total_tokens"]
            if base:
                result["savings_percent"] = 100 * (base - program.trace["usage"]["total_tokens"]) / base
    return result


def run_suite(source, raw_dir, task, experiment, output):
    tool = TOOLS[task[0]]
    tasks = list(tool.PROMPTS) if len(task) == 1 else [task]
    if experiment == "live":
        from dotenv import dotenv_values

        config = dotenv_values(ROOT / ".env", interpolate=False)
        for key in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"):
            if config.get(key):
                os.environ[key] = config[key].strip()
        if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
            raise ValueError("请在 .env 或进程环境配置 DEEPSEEK_API_KEY。离线联调用 --mode check。")
    if experiment != "local":
        ptc.deno_path()
    if not (source / "manifest.json").is_file():
        raise ValueError("缺少上游清单，请运行 python runner.py --engine local 并传入 --source runs/任务ID")
    data = load_dataset(source)
    output.mkdir(parents=True, exist_ok=False)
    shared = output / "shared"
    shared.mkdir()
    manifest = {
        "experiment": experiment, "tasks": tasks, "status": "running",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_manifest_sha256": file_sha256(source / "manifest.json"),
        "source": {k: data.source_manifest[k] for k in (
            "task_id", "raw_data_version", "clean_data_version", "rule_version", "time_boundaries")},
        "python": sys.version.split()[0], "numpy": np.__version__, "sklearn": sklearn.__version__,
        "code": {path.relative_to(ROOT).as_posix(): file_sha256(path) for path in (
            Path(__file__).resolve(), Path(tool.__file__), ROOT / "movielens_agent/iteration4/__init__.py",
            ROOT / "movielens_agent/iteration4/harness.py", Path(ptc.__file__), ptc.BRIDGE,
            ROOT / "movielens_agent/core/deepseek_client.py", ROOT / "movielens_agent/analysis/common.py")},
    }
    if experiment == "live":
        manifest["settings"] = {"model": os.environ.get("DEEPSEEK_MODEL", "").strip() or DEFAULT_MODEL,
                                "temperature": 0.2, "thinking": "disabled", "max_tokens": MAX_TOKENS}
    write_json(output / "manifest.json", manifest)
    try:
        evaluate = tool.prepare(data, raw_dir, shared)
        comparisons = {}
        modes = ("local",) if experiment == "local" else ("standard", "ptc")
        review = False
        for number in tasks:
            directory = output / number
            directory.mkdir()
            genres = GENRES[:1] if number.endswith(".1") else GENRES
            runs = []
            for mode in modes:
                print(f"{number} | {experiment} | {mode} | {len(genres)} 次单类分析", flush=True)
                run = Harness(directory / mode, number, mode, tool, genres, evaluate)
                table = run.run(experiment)
                write_table(run.directory / "table.csv", table)
                runs.append(run)
            result = compare(runs, experiment)
            comparisons[number] = result
            write_json(output / "comparison.json", comparisons)
            if result["different_genres"] or (experiment == "live" and result["savings_percent"] is None):
                review = True
        if len(tasks) == 2:
            first = output / tasks[0] / modes[0] / "Action"
            second = output / tasks[1] / modes[0] / "Action"
            manifest["action_consistent"] = records(first) == records(second)
            review |= not manifest["action_consistent"]
        manifest["status"] = "review" if review else "completed"
        return manifest
    except Exception as exc:
        manifest.update(status="failed", error=str(exc))
        raise
    finally:
        manifest["artifacts"] = {
            file.relative_to(output).as_posix(): file_sha256(file)
            for file in sorted(output.rglob("*")) if file.is_file() and file != output / "manifest.json"}
        write_json(output / "manifest.json", manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="迭代一任务目录，包含 manifest.json")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "ml-1m", help="课程原始三表目录，分类补充年份时校验")
    parser.add_argument("--task", choices=("1", "1.1", "1.2", "2", "2.1", "2.2"), required=True)
    parser.add_argument("--mode", choices=("local", "check", "live"), default="local",
                        help="local 单独运行业务，check 离线比对两条调用路径，live 使用 DeepSeek 实测")
    parser.add_argument("--output", type=Path, help="新建的输出目录，默认 runs/iteration4/<随机 ID>")
    args = parser.parse_args()
    output = args.output or ROOT / "runs" / "iteration4" / uuid.uuid4().hex[:12]
    print(f"输出目录：{output}")
    try:
        manifest = run_suite(args.source, args.raw_dir, args.task, args.mode, output)
    except (ValueError, OSError, RuntimeError, DeepSeekError) as exc:
        parser.exit(1, f"运行失败：{exc}\n")
    if manifest["status"] == "review":
        parser.exit(2, "需要复核。请查看 comparison.json 和各模式的 trace.json。\n")
    print(f"已完成 {args.mode} 模式。")
    if args.mode != "live":
        print("离线运行，未调用模型，Token 用量为空。")


if __name__ == "__main__":
    main()
