"""Execute a TypeScript function body in a fresh, permission-restricted Deno process."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile

from . import ROOT

BRIDGE = Path(__file__).with_name("bridge.ts")
CHECK_PROGRAM = """const rows: object[] = [];
for (const genre of genres) {
  const report = await evaluate(genre);
  rows.push(report.summary);
}
return rows;"""


def deno_path():
    binary = "deno.exe" if os.name == "nt" else "deno"
    local = ROOT / ".runtime" / "node_modules" / "deno" / binary
    path = str(local) if local.is_file() else shutil.which(binary)
    if not path:
        raise RuntimeError("请执行 npm install --prefix .runtime --no-save --no-package-lock deno@2.9.9")
    return path


async def _exchange(process, code, genres, evaluate):
    async def send(value):
        line = json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n"
        process.stdin.write(line.encode())
        await process.stdin.drain()

    await send({"code": code, "genres": genres})
    while True:
        line = await process.stdout.readline()
        if not line:
            raise RuntimeError("TypeScript 未返回结果。请检查 Deno 版本和保存的程序。")
        message = json.loads(line)
        if not isinstance(message, dict):
            raise ValueError("TypeScript 返回了无效消息")
        if set(message) == {"call"}:
            await send(evaluate(message["call"]))
        elif set(message) == {"rows"}:
            process.stdin.close()
            if await process.stdout.read(1) or await process.wait() != 0:
                raise ValueError("TypeScript 产生额外输出或异常退出")
            return message["rows"]
        else:
            raise ValueError(f"TypeScript 执行失败：{message.get('error', '无效消息')}")


async def _execute(code, genres, evaluate, timeout):
    with tempfile.TemporaryDirectory(prefix="movielens-ptc-") as workspace:
        env = {"DENO_DIR": workspace, "DENO_NO_UPDATE_CHECK": "1", "NO_COLOR": "1"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        process = await asyncio.create_subprocess_exec(
            deno_path(), "run", "--no-config", "--no-lock", "--no-npm", "--no-remote",
            "--no-prompt", "--deny-read", "--deny-write", "--deny-net", "--deny-import",
            "--deny-env", "--deny-run", "--deny-ffi", "--deny-sys", "--v8-flags=--max-old-space-size=128",
            str(BRIDGE), cwd=workspace, env=env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=262144,
        )
        try:
            return await asyncio.wait_for(_exchange(process, code, genres, evaluate), timeout)
        except asyncio.TimeoutError as exc:
            raise RuntimeError("TypeScript 程序超时") from exc
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


def execute(code, genres, evaluate, timeout=180):
    if not isinstance(code, str) or not code.strip() or len(code) > 32000:
        raise ValueError("需要非空的 TypeScript 程序，最多 32000 字符")
    return asyncio.run(_execute(code, genres, evaluate, timeout))
