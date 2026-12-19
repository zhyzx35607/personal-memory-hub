#!/usr/bin/env python3
"""Smoke-test read-only version diffs through the real memory-hub CLI."""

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
ORIGINAL = "青杉展馆开放时间为上午八点。\n每日均需提前预约。\n请从东门入场。"
CORRECTED = "青杉展馆开放时间为上午九点。"
UNRELATED = "独立事项：周五在图书馆归还借书。"
TITLE = "青杉展馆开放时间"
SOURCE_URL = "https://example.test/memory-version-diff"
SOURCE_FILE = "行程/新版.md"
MISSING_ID = 999999999


class SmokeFailure(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _command_prefix() -> list[str]:
    entrypoint = shutil.which("memory-hub")
    if entrypoint:
        return [entrypoint]
    return [sys.executable, "-m", "memory_hub"]


def _environment(database: Path, isolated_home: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["HOME"] = str(isolated_home)
    environment["USERPROFILE"] = str(isolated_home)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    for variable in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        environment[variable] = str(isolated_home / variable.removeprefix("XDG_").lower())
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_cli(
    database: Path,
    isolated_home: Path,
    *arguments: str,
    stdin: str | None = None,
    allow_failure: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [*_command_prefix(), "--db", str(database), *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(database, isolated_home),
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
    isolated_home: Path,
    content: str,
    title: str,
    source_url: str | None = None,
) -> int:
    arguments = ["add", content, "--title", title, "--json"]
    if source_url is not None:
        arguments.extend(["--source-url", source_url])
    payload = _json_output(_run_cli(database, isolated_home, *arguments), "新增记忆")
    _require(isinstance(payload, dict) and "id" in payload, "新增结果缺少记忆编号")
    try:
        return int(payload["id"])
    except (TypeError, ValueError) as error:
        raise SmokeFailure("新增结果中的记忆编号无效") from error


def _correct_memory(
    database: Path, isolated_home: Path, memory_id: int, content: str
) -> None:
    result = _run_cli(
        database,
        isolated_home,
        "correct",
        "--id",
        str(memory_id),
        stdin=f"{content}\n是\n",
    )
    _require("更正已保存。" in result.stdout, "真实 CLI 未确认更正已保存")
    _require(content in result.stdout, "更正流程未显示新版本正文")


def _history(database: Path, isolated_home: Path, memory_id: int) -> list[dict[str, object]]:
    payload = _json_output(
        _run_cli(database, isolated_home, "history", str(memory_id), "--json"),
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


def _assert_json_diff(
    payload: object,
    before: dict[str, object],
    after: dict[str, object],
    current_id: int,
) -> list[str]:
    _require(isinstance(payload, dict), "差异结果格式异常")
    _require(isinstance(payload.get("before"), dict), "差异结果缺少对比前版本")
    _require(isinstance(payload.get("after"), dict), "差异结果缺少对比后版本")
    _require(isinstance(payload.get("current"), dict), "差异结果缺少当前版本")
    before_record = payload["before"]
    after_record = payload["after"]
    current_record = payload["current"]
    _require(before_record.get("id") == before["id"], "差异中的对比前版本编号错误")
    _require(after_record.get("id") == after["id"], "差异中的对比后版本编号错误")
    _require(before_record.get("content") == ORIGINAL, "差异中的对比前正文错误")
    _require(after_record.get("content") == CORRECTED, "差异中的对比后正文错误")
    _require(before_record.get("source_url") == SOURCE_URL, "差异未保留对比前来源")
    _require(after_record.get("source_url") is None, "对比后版本仍包含已删除来源网址")
    _require(after_record.get("source_file") == SOURCE_FILE, "差异未保留新增来源文件")
    _require(current_record.get("id") == current_id, "差异结果的当前版本编号错误")
    _require(current_record.get("content") == CORRECTED, "差异结果的当前正文错误")
    _require(payload.get("changed") is True, "不同正文未标记为 changed")
    _require(
        payload.get("source_changes")
        == {
            "removed": [
                {
                    "field": "source_url",
                    "label": "来源网址",
                    "value": SOURCE_URL,
                }
            ],
            "added": [
                {
                    "field": "source_file",
                    "label": "来源文件",
                    "value": SOURCE_FILE,
                }
            ],
        },
        "JSON 结果未准确列出来源删增",
    )
    diff = payload.get("unified_diff")
    _require(isinstance(diff, list) and all(isinstance(line, str) for line in diff), "统一差异格式异常")
    expected_lines = [
        f"--- #{before['id']}",
        f"+++ #{after['id']}",
        "@@ -1,3 +1 @@",
        f"-{ORIGINAL.splitlines()[0]}",
        f"-{ORIGINAL.splitlines()[1]}",
        f"-{ORIGINAL.splitlines()[2]}",
        f"+{CORRECTED}",
    ]
    _require(diff == expected_lines, "多行正文的逐行新增、删除或差异顺序不正确")
    return diff


def _run_smoke(database: Path, isolated_home: Path) -> None:
    original_id = _add_memory(database, isolated_home, ORIGINAL, TITLE, SOURCE_URL)
    unrelated_id = _add_memory(database, isolated_home, UNRELATED, "独立还书提醒")
    _correct_memory(database, isolated_home, original_id, CORRECTED)

    history_before_queries = _history(database, isolated_home, original_id)
    _require(len(history_before_queries) == 2, "更正后应有两个历史版本")
    old_record, new_record = history_before_queries
    _require(int(old_record["id"]) == original_id, "历史首版本编号与新增结果不一致")
    try:
        old_id = int(old_record["id"])
        new_id = int(new_record["id"])
    except (KeyError, TypeError, ValueError) as error:
        raise SmokeFailure("历史版本编号无效") from error
    _require(new_id != old_id, "更正没有创建独立的新版本编号")
    _require(old_record.get("content") == ORIGINAL, "历史未保存多行原始正文")
    _require(new_record.get("content") == CORRECTED, "历史未保存更正正文")
    _require(old_record.get("source_url") == SOURCE_URL, "历史未保留初始来源")
    _require(new_record.get("source_url") == SOURCE_URL, "更正版本未保留来源")
    _require(
        [record.get("supersedes_id") for record in history_before_queries] == [None, old_id],
        "版本未按更正关系连接",
    )
    _require(
        [record.get("is_current") for record in history_before_queries] == [False, True],
        "当前版本标记不正确",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE notes SET source_url = NULL, source_file = ? WHERE id = ?",
            (SOURCE_FILE, new_id),
        )
    history_before_queries = _history(database, isolated_home, original_id)
    old_record, new_record = history_before_queries

    before_database = _logical_snapshot(database)
    before_database_bytes = database.read_bytes()

    diff_payload = _json_output(
        _run_cli(
            database,
            isolated_home,
            "diff",
            str(original_id),
            str(old_id),
            str(new_id),
            "--json",
        ),
        "比较两个不同版本",
    )
    diff = _assert_json_diff(diff_payload, old_record, new_record, new_id)

    text_diff = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(old_id),
        str(new_id),
    )
    _require("对比前创建时间：" in text_diff.stdout, "终端差异未显示对比前时间信息")
    _require("对比后更正时间：" in text_diff.stdout, "终端差异未显示对比后时间信息")
    _require("来源变化：" in text_diff.stdout, "终端差异未显示来源变化标题")
    _require(f"- 来源网址：{SOURCE_URL}" in text_diff.stdout, "终端差异未显示来源删除")
    _require(f"+ 来源文件：{SOURCE_FILE}" in text_diff.stdout, "终端差异未显示来源新增")
    _require("-每日均需提前预约。" in text_diff.stdout, "终端差异未显示中文正文删除行")
    _require(f"+{CORRECTED}" in text_diff.stdout, "终端差异未显示中文正文新增行")

    same_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(new_id),
        str(new_id),
    )
    _require(
        "两个版本的正文相同，没有差异。" in same_version.stdout,
        "同版差异未明确报告正文相同",
    )
    _require("来源无变化。" in same_version.stdout, "同版差异未明确报告来源相同")
    _require("两个版本完全相同，无变化。" in same_version.stdout, "同版差异未提示无变化")

    foreign_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(old_id),
        str(unrelated_id),
        allow_failure=True,
    )
    missing_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(old_id),
        str(MISSING_ID),
        allow_failure=True,
    )
    for label, result, expected_message in (
        (
            "跨链差异",
            foreign_version,
            f"版本 #{unrelated_id} 不属于指定记忆 #{original_id}，无法比较。",
        ),
        ("缺失版本", missing_version, f"未找到版本 #{MISSING_ID}，无法比较。"),
    ):
        output = result.stdout + result.stderr
        _require(result.returncode != 0, f"{label}请求意外成功")
        _require(expected_message in output, f"{label}缺少清楚的 CLI 错误提示")
        _require("Traceback" not in output, f"{label}输出异常堆栈")
        _require(
            all(body not in output for body in (ORIGINAL, CORRECTED, UNRELATED)),
            f"{label}错误输出泄露了记忆正文",
        )

    history_after_queries = _history(database, isolated_home, original_id)
    _require(
        history_after_queries == history_before_queries,
        "历史或差异查询修改了版本数量、正文、来源或版本记录",
    )
    _require(
        _logical_snapshot(database) == before_database,
        "历史或差异查询修改了 SQLite 逻辑内容",
    )
    _require(
        database.read_bytes() == before_database_bytes,
        "历史或差异查询改写了 SQLite 数据文件",
    )

    print("通过：真实 CLI 已比较多行中文正文，并验证逐行差异。")
    print(f"版本顺序：#{old_id} → #{new_id}；来源删除：{SOURCE_URL}；来源新增：{SOURCE_FILE}")
    print("差异：")
    print("\n".join(diff))
    print("通过：终端输出包含中文时间、来源与正文差异；同版比较报告无变化。")
    print("通过：跨链与缺失版本均安全拒绝且不泄露正文。")
    print(
        f"只读结论：查询前后历史均为 {len(history_before_queries)} 个版本，"
        f"来源、正文、业务表快照和 SQLite 文件均未改变。"
    )


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-version-diff-smoke-") as temporary_directory:
            root = Path(temporary_directory)
            isolated_home = root / "home"
            isolated_home.mkdir()
            database = root / "memory.sqlite3"
            _run_smoke(database, isolated_home)
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：版本差异 CLI 端到端检查全部完成（仅使用临时数据库）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
