"""Verify one full paired run and export a shareable classification or PCA summary."""

import argparse
from pathlib import Path
from types import SimpleNamespace

from iteration4 import compare
from movielens_agent.iteration4 import GENRES, write_json
from verify_iteration4 import read_json, require, verify_run


def check_peer(record, peer):
    """Task IDs and the two analysis modules differ. The experimental controls must match."""
    expected = "pca" if "classification" in record else "classification"
    require(expected in peer, f"请使用另一方向的 {expected}.json")
    for key in ("raw_data_version", "clean_data_version", "rule_version", "time_boundaries"):
        require(record["source"][key] == peer["source"][key], f"两方向的数据不一致：{key}")
    for path, digest in record["code"].items():
        if path not in ("movielens_agent/iteration4/classification.py", "movielens_agent/iteration4/pca.py"):
            require(peer["code"].get(path) == digest, f"两方向的公共实现不一致：{path}")
    if record["experiment"] == "live":
        require(peer["experiment"] == "live" and record["settings"] == peer["settings"],
                "两方向的实测模型配置不一致")
        models = {model for run in (record, peer) for pair in run["comparison"].values()
                  for model in pair["models"]}
        require(len(models) == 1, "两方向的 API 返回模型不一致")


def export_run(directory, source, peer=None, *, audit_means=False):
    verified = verify_run(directory, source, audit_means=audit_means)
    tasks = verified["tasks"]
    require(verified["experiment"] in ("check", "live")
            and tasks in (["1.1", "1.2"], ["2.1", "2.2"]),
            "请传入 --task 1 或 --task 2 的完整 check 或 live 运行目录")
    single, batch = tasks
    name = "classification" if single == "1.1" else "pca"
    manifest = read_json(directory / "manifest.json")
    require(manifest["action_consistent"], "专项与批量的 Action 结果不一致")
    record = {k: manifest[k] for k in ("experiment", "source", "settings", "python", "sklearn",
                                      "numpy", "code", "action_consistent") if k in manifest}
    record["prompts"] = {}
    pairs = read_json(directory / "comparison.json")
    for task in tasks:
        runs = []
        for mode in ("standard", "ptc"):
            folder = directory / task / mode
            trace = read_json(folder / "trace.json")
            genres = GENRES[:1] if task == single else GENRES
            require(trace["business_calls"] == len(genres)
                    and trace["returned_chars"] == sum(len(r["content"]) for r in trace["returns"]),
                    f"{folder} 调用数或回传字符数错误")
            runs.append(SimpleNamespace(directory=folder, trace=trace, mode=mode, genres=genres))
        require(compare(runs, record["experiment"]) == pairs[task], f"{task} 汇总与逐轮轨迹不符")
        record["prompts"][task] = runs[0].trace["prompt"]

    action = directory / single / "standard/Action"
    action_report = read_json(action / "report.json")
    require(action_report["summary"]["status"] == "ok", "Action 样本不足，无法导出专项分析")
    if name == "classification":
        details = action_report["details"]
        record["action_importance"] = details["feature_importance"]
        record["forest"] = details["parameters"]
    else:
        record["profile_spec"] = read_json(directory / "shared/profile_spec.json")
        record["global_split_counts"] = read_json(directory / "shared/global_split.json")["counts"]
        record["action_candidates"] = read_json(action / "candidates.json")
        record["action_audit_summary"] = {k: v for k, v in read_json(action / "audit.json").items()
                                         if k not in ("genre", "records")}
    record["comparison"] = pairs
    if record["experiment"] == "live":
        if "model_means" in verified:
            record.update(status="review", model_means=verified["model_means"])
        for task in tasks:
            pair = pairs[task]
            require(len(pair["models"]) == 1 and (pair["savings_percent"] is not None or
                    (task == "1.2" and "model_means" in record)), f"{task} 实测用量不可比较")
        record["ptc_programs"] = {
            task: (directory / task / "ptc/program.ts").read_text(encoding="utf-8") for task in tasks}
    record[name] = read_json(directory / batch / "standard/table.json")
    if name == "classification":
        record["prediction_digests"] = {
            r["genre"]: manifest["artifacts"][f"{batch}/standard/{r['genre']}/movies.json"]
            for r in record[name]["rows"] if r["status"] == "ok"}
    if peer is not None:
        check_peer(record, read_json(peer))
    suffix = "-review" if "model_means" in record else ""
    output = directory / f"{name}{suffix}.json"
    write_json(output, record)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source", type=Path, required=True, help="迭代一任务目录")
    parser.add_argument("--peer", type=Path, help="另一方向的汇总 JSON，用于核对数据、公共代码及实测配置")
    parser.add_argument("--audit-means", action="store_true", help="单独导出 1.2 仅模型均值有误的复核记录，保留 review 状态")
    args = parser.parse_args()
    try:
        print(export_run(args.directory, args.source, args.peer, audit_means=args.audit_means))
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(1, f"导出失败：{exc}\n")
