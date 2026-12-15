"""Movie-level reputation prediction for tasks 1.1 and 1.2."""

from collections import defaultdict
import re

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

from runner import resolve_configuration
from . import GENRES, write_json

TOOL_NAME = "classify_genre"
FEATURES = ("early_mean", "early_count", "early_std", "release_year")
MEAN_FIELDS = ("accuracy", "precision", "recall", "f1")
PARAMETERS = dict(n_estimators=300, criterion="gini", max_depth=None, min_samples_leaf=1,
                  max_features="sqrt", class_weight=None, random_state=42, n_jobs=1)
PROMPTS = {
    "1.1": (
        "对 Action 电影进行一次独立口碑分类。用早期评分均值、次数、标准差和发行年份训练随机森林，"
        "预测后期平均评分是否达到 4.0。列出样本与标签分布、训练和测试电影数、"
        "Accuracy、Precision、Recall、F1 和混淆矩阵。结合检出、误报、漏报数及特征重要性简析表现。"
    ),
    "1.2": (
        f"按 {'、'.join(GENRES)} 的顺序逐类独立完成口碑分类，每类一次。统一用早期评分均值、"
        "次数、标准差和发行年份训练随机森林，预测后期平均评分是否达到 4.0。"
        "每类一行列出样本与标签分布、训练和测试电影数、四项指标与混淆矩阵。"
        "按有效类型等权平均 Accuracy、Precision、Recall、F1，使用舍入前数值计算。"
        "结合测试正类数和误判情况解释两处类型差异，保留异常类型和原因。"
    ),
}


def recover_years(movies, raw_movies):
    """Only use unambiguous year candidates from the same course input and genre set."""
    candidates = defaultdict(set)
    with raw_movies.open(encoding="latin-1") as stream:
        for line in stream:
            parts = line.strip().split("::")
            if len(parts) != 3 or not parts[0].isdigit():
                continue
            mid = int(parts[0])
            info = movies.get(mid)
            if not info or info["year"] is not None or set(parts[2].split("|")) != set(info["genres"]):
                continue
            match = re.search(r"\((\d{4})\)\s*$", parts[1])
            if match:
                candidates[mid].add(int(match.group(1)))
    return {mid: next(iter(years)) for mid, years in candidates.items() if len(years) == 1}


def movie_samples(data, recovered):
    # MovieID groups are contiguous. Same-second votes are ordered by UserID.
    order = np.lexsort((data.user_ids, data.timestamps, data.movie_ids))
    ids, starts, counts = np.unique(data.movie_ids[order], return_index=True, return_counts=True)
    ratings = data.ratings[order]
    samples = {}
    for mid, start, n in zip(ids.tolist(), starts.tolist(), counts.tolist()):
        if n < 2:
            continue
        votes = ratings[start:start + n]
        early, late = votes[:n // 2], votes[n // 2:]
        late_mean = float(late.mean())
        year = data.movies[mid]["year"]
        samples[mid] = {
            "movie_id": mid, "early_mean": float(early.mean()), "early_count": len(early),
            "early_std": float(early.std(ddof=0)), "release_year": year or recovered.get(mid),
            "late_count": len(late), "late_mean": late_mean, "label": int(late_mean >= 4.0),
        }
    return samples


def classify_genre(genre, directory, movies, samples):
    ids = sorted(mid for mid, info in movies.items() if genre in info["genres"])
    rows = [samples[mid].copy() for mid in ids if mid in samples]
    y = np.array([row["label"] for row in rows], dtype=int)
    negative, positive = np.bincount(y, minlength=2).tolist()
    summary = {"genre": genre, "n": len(rows), "negative": negative, "positive": positive}
    details = {"excluded_lt_2": [mid for mid in ids if mid not in samples]}
    if min(negative, positive) < 2 or len(rows) <= 5:
        summary.update(status="insufficient", reason="正负样本或测试样本不足以进行 4:1 分层划分")
        return {"summary": summary, "details": details}

    train, test = train_test_split(np.arange(len(rows)), test_size=0.2, random_state=42, stratify=y)
    years = [rows[i]["release_year"] for i in train if rows[i]["release_year"] is not None]
    if not years:
        summary.update(status="insufficient", reason="训练集没有可用发行年份")
        return {"summary": summary, "details": details}
    median_year = float(np.median(years))
    fixes = []
    for row in rows:
        mid = row["movie_id"]
        if movies[mid]["year"] is None:
            source = "course_candidate"
            if row["release_year"] is None:
                row["release_year"] = median_year
                source = "train_median"
            fixes.append({"movie_id": mid, "original": movies[mid]["title"],
                          "value": row["release_year"], "source": source, "verified": False})
    x = np.array([[row[key] for key in FEATURES] for row in rows], dtype=float)
    model = RandomForestClassifier(**PARAMETERS).fit(x[train], y[train])
    predicted = model.predict(x[test])
    matrix = confusion_matrix(y[test], predicted, labels=[0, 1]).tolist()
    precision, recall, f1, _ = precision_recall_fscore_support(
        y[test], predicted, average="binary", pos_label=1, zero_division=0)
    importance = dict(zip(FEATURES, model.feature_importances_.tolist()))
    top = max(importance, key=importance.get)
    summary.update(
        status="ok", train_n=len(train), test_n=len(test), test_positive=int(y[test].sum()),
        accuracy=float(accuracy_score(y[test], predicted)), precision=float(precision),
        recall=float(recall), f1=float(f1), confusion_matrix=matrix,
        top_feature=top, top_weight=importance[top],
    )
    for i in train:
        rows[i]["split"] = "train"
    for i, value in zip(test, predicted.tolist()):
        rows[i].update(split="test", prediction=value)
    errors = [row for row in rows if row.get("prediction", row["label"]) != row["label"]]
    details.update(
        year_fixes=fixes, feature_importance=importance, parameters=model.get_params(),
        split={"seed": 42, "test_fraction": 0.2, "stratified": True},
        zero_division=0, no_positive_predictions=not bool(predicted.any()),
        error_examples=errors[:3], train_positive=int(y[train].sum()),
        test_all_negative_accuracy=float(np.mean(y[test] == 0)),
    )
    write_json(directory / "movies.json", rows)
    joblib.dump(model, directory / "forest.joblib", compress=3)
    return {"summary": summary, "details": details}


def prepare(data, raw_dir, shared_dir):
    paths, _ = resolve_configuration(data_version=data.source_manifest["raw_data_version"],
                                     data_dir_override=raw_dir)
    recovered = recover_years(data.movies, paths["movies"])
    samples = movie_samples(data, recovered)

    def evaluate(genre, directory):
        return classify_genre(genre, directory, data.movies, samples)

    return evaluate
