#!/usr/bin/env python3
"""通过已安装的 CLI 验证记忆版本恢复及其只读预览。"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "恢复演练：青杉展馆开放时间为上午八点。"
INCORRECT = "恢复演练：青杉展馆开放时间被误改为上午九点。"
UNRELATED = "其他展馆通知：北门今日开放时间为下午两点。"
TITLE = "青杉展馆开放时间"
SOURCE_URL = "https://example.test/memory-version-restore"


class SmokeFailure(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _command_prefix() -> list[str]:
    entrypoint = shutil.which("memory-hub")
    if entrypoint:
        return [entrypoint]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "--project", str(ROOT), "memory-hub"]
    raise SmokeFailure("未找到已安装的 memory-hub 命令；请先按 README 执行 uv sync --locked --group dev")


def _environment(database: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_cli(
    database: Path,
    *arguments: str,
    stdin: str | None = None,
    allow_failure: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [*_command_prefix(), "--db", str(database), *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(database),
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SmokeFailure(f"CLI 子进程未能完成：{' '.join(arguments)}") from error
    if result.returncode != 0 and not allow_failure:
        raise SmokeFailure(
            f"CLI 命令失败（{' '.join(arguments)}，退出码 {result.returncode}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def _json_output(result: subprocess.CompletedProcess[str], phase: str) -> object:
    try:
        return json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure(f"{phase} 未返回有效 JSON") from error


def _add_memory(
    database: Path,
    content: str,
    title: str,
    source_url: str | None = None,
) -> int:
    arguments = ["add", content, "--title", title, "--json"]
    if source_url is not None:
        arguments.extend(["--source-url", source_url])
    result = _run_cli(database, *arguments)
    payload = _json_output(result, "新增记忆")
    _require(isinstance(payload, dict) and "id" in payload, "新增结果缺少记忆编号")
    try:
        return int(payload["id"])
    except (TypeError, ValueError) as error:
        raise SmokeFailure("新增结果中的记忆编号无效") from error


def _correct_memory(database: Path, memory_id: int, content: str) -> None:
    result = _run_cli(
        database,
        "correct",
        "--id",
        str(memory_id),
        stdin=f"{content}\n是\n",
    )
    _require("更正已保存。" in result.stdout, "真实 CLI 未确认第二版更正已保存")
    _require(content in result.stdout, "更正流程未显示第二版正文")


def _history(database: Path, memory_id: int) -> list[dict[str, object]]:
    payload = _json_output(
        _run_cli(database, "history", str(memory_id), "--json"),
        "读取记忆版本历史",
    )
    _require(isinstance(payload, list), "版本历史结果格式异常")
    _require(all(isinstance(record, dict) for record in payload), "版本历史记录格式异常")
    return payload


def _logical_snapshot(database: Path) -> dict[str, tuple[tuple[object, ...], ...]]:
    with sqlite3.connect(database) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE '%_fts%' ORDER BY name"
        ).fetchall()
        snapshot: dict[str, tuple[tuple[object, ...], ...]] = {}
        for (name,) in tables:
            quoted_name = '"' + str(name).replace('"', '""') + '"'
            rows = connection.execute(f"SELECT * FROM {quoted_name}").fetchall()
            snapshot[str(name)] = tuple(sorted((tuple(row) for row in rows), key=repr))
        return snapshot


def _assert_failure_is_read_only(
    database: Path,
    before_rows: dict[str, tuple[tuple[object, ...], ...]],
    before_bytes: bytes,
    *arguments: str,
) -> subprocess.CompletedProcess[str]:
    result = _run_cli(database, *arguments, stdin="是\n", allow_failure=True)
    _require(result.returncode != 0, f"无效恢复请求意外成功：{' '.join(arguments)}")
    _require("Traceback" not in result.stderr, "拒绝无效请求时 CLI 输出了异常堆栈")
    _require(_logical_snapshot(database) == before_rows, "拒绝无效请求时数据库记录发生变化")
    _require(database.read_bytes() == before_bytes, "拒绝无效请求时数据库文件发生变化")
    return result


def _run_smoke(database: Path) -> None:
    original_id = _add_memory(database, ORIGINAL, TITLE, SOURCE_URL)
    other_memory_id = _add_memory(database, UNRELATED, "北门开放时间")
    _correct_memory(database, original_id, INCORRECT)

    two_version_history = _history(database, original_id)
    _require(len(two_version_history) == 2, "误改后应保留原始版和第二版")
    _require(
        [record.get("content") for record in two_version_history] == [ORIGINAL, INCORRECT],
        "第二版历史未保留第一版与误改正文",
    )
    first_id, second_id = (int(record["id"]) for record in two_version_history)
    _require(first_id == original_id, "第一版编号与新增结果不一致")
    _require(
        [record.get("supersedes_id") for record in two_version_history] == [None, first_id],
        "恢复前版本来源关系不正确",
    )
    _require(
        [record.get("is_current") for record in two_version_history] == [False, True],
        "恢复前的当前版本标记不正确",
    )

    before_preview_rows = _logical_snapshot(database)
    before_preview_bytes = database.read_bytes()
    preview = _run_cli(
        database,
        "restore-version",
        "--id",
        str(second_id),
        "--version",
        str(first_id),
        stdin="否\n",
    )
    _require("预览" in preview.stdout or "差异" in preview.stdout, "恢复前未展示目标版本预览")
    _require(ORIGINAL in preview.stdout, "恢复预览没有显示目标第一版正文")
    _require(INCORRECT in preview.stdout, "恢复预览没有显示当前误改正文")
    _require(
        f"来源网址：{SOURCE_URL}" in preview.stdout,
        "恢复预览没有显示目标第一版的来源网址",
    )
    _require("取消" in preview.stdout, "拒绝确认后 CLI 未确认取消恢复")
    _require(
        _logical_snapshot(database) == before_preview_rows,
        "恢复预览或拒绝确认意外更改了数据库记录",
    )
    _require(database.read_bytes() == before_preview_bytes, "恢复预览或拒绝确认写入了数据库文件")
    print("通过：恢复第一版的预览展示差异，拒绝确认后数据库完全不变。")

    _assert_failure_is_read_only(
        database,
        before_preview_rows,
        before_preview_bytes,
        "restore-version",
        "--id",
        str(second_id),
        "--version",
        str(max(first_id, second_id) + 100000),
    )
    _assert_failure_is_read_only(
        database,
        before_preview_rows,
        before_preview_bytes,
        "restore-version",
        "--id",
        str(second_id),
        "--version",
        str(other_memory_id),
    )
    print("通过：不存在的版本及另一条记忆的版本均被拒绝，且没有写入。")

    confirmation = _run_cli(
        database,
        "restore-version",
        "--id",
        str(second_id),
        "--version",
        str(first_id),
        stdin="是\n",
    )
    _require("预览" in confirmation.stdout or "差异" in confirmation.stdout, "确认前未展示恢复预览")
    _require(ORIGINAL in confirmation.stdout, "确认流程未展示第一版目标正文")
    _require(
        f"来源网址：{SOURCE_URL}" in confirmation.stdout,
        "确认流程未显示目标第一版的来源网址",
    )
    success_output = "\n".join(
        line
        for line in confirmation.stdout.splitlines()
        if "恢复已保存" in line or "恢复成功" in line
    )
    _require(bool(success_output), "CLI 未确认恢复成功")

    restored_history = _history(database, original_id)
    _require(len(restored_history) == 3, "恢复后应保留第一版、第二版和恢复版")
    _require(
        [record.get("content") for record in restored_history]
        == [ORIGINAL, INCORRECT, ORIGINAL],
        "恢复后的历史正文、顺序或目标内容错误",
    )
    version_ids = [int(record["id"]) for record in restored_history]
    restored_id = version_ids[2]
    _require(version_ids[:2] == [first_id, second_id], "恢复过程未保留原有两个版本编号")
    _require(restored_id not in (first_id, second_id), "恢复操作覆盖旧版本，而非创建新版本")
    _require(f"来源版本 #{first_id} " in success_output, "恢复成功提示中的来源版本编号不正确")
    _require(f"恢复记忆 #{second_id}；" in success_output, "恢复成功提示中的原当前版本编号不正确")
    _require(
        f"新当前版本编号为 #{restored_id}。" in success_output,
        "恢复成功提示中的新当前版本编号不正确",
    )
    _require(
        [record.get("supersedes_id") for record in restored_history]
        == [None, first_id, second_id],
        "恢复版没有作为第二版的后继保留在同一更正链中",
    )
    _require(
        [record.get("is_current") for record in restored_history] == [False, False, True],
        "恢复后历史未只将恢复版标记为当前版本",
    )
    _require(
        restored_history[2].get("source_url") == SOURCE_URL,
        "恢复版未保留目标第一版的来源网址",
    )
    for field in (
        "title",
        "content",
        "tags",
        "people",
        "project",
        "record_type",
        "source_url",
        "folder_path",
        "source_file",
        "occurrence_date",
    ):
        _require(
            restored_history[2].get(field) == restored_history[0].get(field),
            f"恢复版的 {field} 未从目标第一版恢复",
        )

    search = _json_output(
        _run_cli(database, "search", "恢复演练", "--json"),
        "查询当前恢复版",
    )
    _require(isinstance(search, list), "当前记忆搜索结果格式异常")
    _require(len(search) == 1, "普通查询未只返回恢复后的当前记忆")
    _require(
        isinstance(search[0], dict)
        and int(search[0].get("id", -1)) == restored_id
        and search[0].get("content") == ORIGINAL,
        "普通查询未返回恢复后的当前版本",
    )
    wrong_version_search = _json_output(
        _run_cli(database, "search", "误改为上午九点", "--json"),
        "确认第二版不再是当前查询结果",
    )
    _require(wrong_version_search == [], "普通查询仍返回已被恢复取代的误改正文")

    restarted_history = _history(database, restored_id)
    _require(restarted_history == restored_history, "新 CLI 进程未能读取持久化的完整版本历史")
    history_display = _run_cli(database, "history", str(restored_id))
    _require(
        f"来源网址：{SOURCE_URL}" in history_display.stdout,
        "恢复后的历史文本未显示来源网址",
    )
    restarted_current = _json_output(
        _run_cli(database, "show", str(restored_id), "--json"),
        "重新启动 CLI 后读取恢复版",
    )
    _require(
        isinstance(restarted_current, dict)
        and restarted_current.get("id") == restored_id
        and restarted_current.get("content") == ORIGINAL,
        "重新启动 CLI 后未读到持久化的恢复版正文",
    )
    print("通过：恢复版成为当前查询结果，完整历史和正文均跨 CLI 进程持久化。")


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-version-restore-smoke-") as temporary_directory:
            database = Path(temporary_directory) / "memory.sqlite3"
            _run_smoke(database)
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：记忆版本恢复端到端检查全部完成（仅使用临时数据库）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
