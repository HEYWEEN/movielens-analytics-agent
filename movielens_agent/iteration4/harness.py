"""One experiment, one fresh conversation and one auditable sequence of tool calls."""

import json
import math
import statistics
from time import perf_counter

from movielens_agent.core import deepseek_client
from movielens_agent.storage.artifacts import file_sha256
from . import ptc, write_json

MAX_TOKENS = 8192
TOKEN_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")
COMMON = (
    "按给出的类型顺序完成任务，每种类型恰好分析一次，遇到样本不足也保留结果。"
    "仅根据本轮工具结果回答。最终只输出 JSON 对象，含 rows、means、analysis 三个字段。"
    "rows 按顺序逐行保留全部 summary 字段，包括 genre 和 status。"
    "means 仅填写题目要求的平均指标，键名与 summary 一致，无要求时用空对象。analysis 为简洁的中文结果分析。"
    "小数至少保留四位精度，整数和矩阵保持原值。"
)
PROGRAM_RULES = (
    "仅调用 run_typescript 一次，提交 TypeScript 异步函数体。已有 genres: string[]，"
    "按顺序用 for...of 和 await evaluate(genre) 逐类取得完整报告，提取每次的 report.summary，"
    "最后 return 汇总行数组。单类型也返回数组。禁止导入、打印、并发或自己填造结果。"
)


def tool_definition(name, description, key, field):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {key: field},
                       "required": [key], "additionalProperties": False}}}


def expected_table(reports, mean_fields):
    rows = [report["summary"] for report in reports]
    valid = [row for row in rows if row["status"] == "ok"]
    means = {}
    if valid and len(rows) > 1:
        means = {key: statistics.fmean(row[key] for row in valid) for key in mean_fields}
    return {"rows": rows, "means": means}


def matches(actual, expected):
    """Check JSON structure exactly, allowing only display rounding for floats."""
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and expected.keys() == actual.keys()
                and all(matches(actual[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(matches(a, b) for a, b in zip(actual, expected)))
    if isinstance(expected, float):
        return type(actual) in (int, float) and math.isclose(actual, expected, abs_tol=0.0000500001, rel_tol=0)
    return type(actual) is type(expected) and actual == expected


def check_answer(answer, table):
    if isinstance(answer, str):
        text = answer.strip()
        if text.startswith("```") and text.endswith("```"):
            lines = text.splitlines()
            if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
                text = "\n".join(lines[1:-1]).strip()
    else:
        text = answer
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return ["最终回答不是合法 JSON"]
    if not isinstance(value, dict):
        return ["最终回答应为 JSON 对象"]
    problems = []
    actual = value.get("rows")
    if not isinstance(actual, list) or len(actual) != len(table["rows"]):
        problems.append("汇总行数不符")
    else:
        for row, expected in zip(actual, table["rows"]):
            if not matches(row, expected):
                problems.append(f"{expected['genre']} 汇总字段或数值不符")
    if not matches(value.get("means"), table["means"]):
        problems.append("平均指标不符")
    if not isinstance(value.get("analysis"), str) or not value["analysis"].strip():
        problems.append("缺少结果分析")
    return problems


def total_usage(requests):
    if not requests:
        return None
    totals = dict.fromkeys(TOKEN_KEYS, 0)
    for request in requests:
        usage = request.get("usage")
        if not isinstance(usage, dict):
            return None
        for key in TOKEN_KEYS:
            if type(usage.get(key)) is not int or usage[key] < 0:
                return None
            totals[key] += usage[key]
        if usage["prompt_tokens"] + usage["completion_tokens"] != usage["total_tokens"]:
            return None
    return totals


class Harness:
    def __init__(self, directory, task, mode, tool, genres, evaluate):
        self.directory = directory
        self.task = task
        self.mode = mode
        self.tool = tool
        self.genres = tuple(genres)
        self.evaluate = evaluate
        self.reports = []
        self.trace = {"requests": [], "calls": [], "returns": []}

    def call(self, genre):
        index = len(self.reports)
        if index >= len(self.genres) or genre != self.genres[index]:
            raise ValueError(f"类型缺失、重复或顺序错误：第 {index + 1} 次收到 {genre!r}")
        folder = self.directory / genre
        folder.mkdir()
        event = {"genre": genre, "request": len(self.trace["requests"]), "status": "started"}
        self.trace["calls"].append(event)
        started = perf_counter()
        report = self.evaluate(genre, folder)
        summary = report["summary"]
        if summary["genre"] != genre or summary["status"] not in ("ok", "insufficient"):
            raise ValueError(f"{genre} 的 summary 缺少正确的类型或状态")
        if summary["status"] != "ok" and not summary.get("reason"):
            raise ValueError("异常类型需要写明原因")
        write_json(folder / "report.json", report)
        event.update(status=summary["status"], elapsed_seconds=perf_counter() - started,
                     report_sha256=file_sha256(folder / "report.json"))
        self.reports.append(report)
        return report

    def program(self, code):
        if self.trace.get("program") or not isinstance(code, str):
            raise ValueError("每个 PTC 任务仅接受一份 TypeScript 程序")
        self.trace["program"] = "program.ts"
        (self.directory / "program.ts").write_text(code, encoding="utf-8")
        rows = ptc.execute(code, self.genres, self.call)
        if len(self.reports) != len(self.genres) or not matches(rows, [r["summary"] for r in self.reports]):
            raise ValueError("程序未按要求调用全部类型，或回传的摘要与实际报告不符")
        return rows

    def feedback(self, result, call_id):
        content = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        self.trace["returns"].append({"request": len(self.trace["requests"]),
                                      "tool_call_id": call_id, "chars": len(content), "content": content})
        return {"role": "tool", "tool_call_id": call_id, "content": content}

    def live(self, prompt):
        if self.mode == "ptc":
            system = COMMON + PROGRAM_RULES
            tool = tool_definition("run_typescript", "执行程序并返回各类型摘要数组", "code", {"type": "string"})
            argument = "code"
            handler = self.program
        else:
            system = COMMON + "直接调用单类工具。一次请求可发起多个独立调用，按题目顺序列出。"
            tool = tool_definition(self.tool.TOOL_NAME, "独立分析一种电影类型，返回 summary 和 details",
                                   "genre", {"type": "string", "enum": self.genres})
            argument = "genre"
            handler = self.call
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        self.trace.update(system=system, tool=tool)
        for _ in range(len(self.genres) + 1):
            entry = {"index": len(self.trace["requests"]) + 1}
            self.trace["requests"].append(entry)
            completion = deepseek_client.complete(messages, [tool], max_tokens=MAX_TOKENS, timeout=180)
            entry.update(completion)
            message = completion["message"]
            calls = message.get("tool_calls") or []
            if not calls and completion["finish_reason"] == "stop":
                return message.get("content")
            if not calls or completion["finish_reason"] != "tool_calls":
                raise ValueError("模型回复被截断或工具调用未完成")
            messages.append(message)
            for call in calls:
                function = call["function"]
                arguments = json.loads(function["arguments"])
                if function["name"] != tool["function"]["name"] or set(arguments) != {argument}:
                    raise ValueError("工具名或参数不匹配")
                messages.append(self.feedback(handler(arguments[argument]), call["id"]))
        raise RuntimeError("已超过本任务的模型请求上限")

    def run(self, experiment):
        self.directory.mkdir()
        prompt = self.tool.PROMPTS[self.task]
        self.trace.update(task=self.task, mode=self.mode, experiment=experiment, prompt=prompt)
        self.trace["status"] = "running"
        write_json(self.directory / "trace.json", self.trace)
        try:
            if experiment == "live":
                answer = self.live(prompt)
            elif self.mode == "ptc":
                self.feedback(self.program(ptc.CHECK_PROGRAM), "offline-program")
            else:
                for genre in self.genres:
                    self.feedback(self.call(genre), "offline-" + genre)
            if len(self.reports) != len(self.genres):
                raise ValueError("模型提前结束，缺少要求的业务调用")
            table = expected_table(self.reports, self.tool.MEAN_FIELDS)
            write_json(self.directory / "table.json", table)
            problems = []
            if experiment == "live":
                problems = check_answer(answer, table)
                if total_usage(self.trace["requests"]) is None:
                    problems.append("API 的 usage 缺失或不一致")
            self.trace.update(status="review" if problems else "completed", problems=problems)
            return table
        except Exception as exc:
            self.trace.update(status="failed", error=str(exc))
            raise
        finally:
            self.trace.update(usage=total_usage(self.trace["requests"]),
                              model_requests=len(self.trace["requests"]),
                              business_calls=len(self.trace["calls"]),
                              returned_chars=sum(item["chars"] for item in self.trace["returns"]))
            write_json(self.directory / "trace.json", self.trace)
