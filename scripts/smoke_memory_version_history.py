#!/usr/bin/env python3
"""Smoke-test ordered memory history and scoped version diffs through the CLI."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "青杉展馆开放时间为上午八点。"
FIRST_CORRECTION = "青杉展馆开放时间为上午九点。"
LATEST = "青杉展馆开放时间为上午十点。"
UNRELATED = "独立事项：周五在图书馆归还借书。"
ORIGINAL_TIMESTAMP = "2026-04-18T09:00:00+00:00"


class SmokeFailure(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _environment(database: Path, isolated_home: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["HOME"] = str(isolated_home)
    environment["USERPROFILE"] = str(isolated_home)
    environment["XDG_DATA_HOME"] = str(isolated_home / "xdg")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_cli(
    database: Path,
    isolated_home: Path,
    *arguments: str,
    stdin: str | None = None,
    allow_failure: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(database, isolated_home),
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SmokeFailure(f"CLI 子进程未能完成：{' '.join(arguments)}") from error
    if result.returncode != 0 and not allow_failure:
        raise SmokeFailure(f"CLI 命令失败：{' '.join(arguments)}")
    return result


def _json_output(result: subprocess.CompletedProcess[str], phase: str) -> object:
    try:
        return json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure(f"{phase} 未返回有效 JSON") from error


def _add_memory(database: Path, isolated_home: Path, content: str, title: str) -> int:
    result = _run_cli(
        database,
        isolated_home,
        "add",
        content,
        "--title",
        title,
        "--created-at",
        ORIGINAL_TIMESTAMP,
        "--json",
    )
    payload = _json_output(result, "新增记忆")
    _require(isinstance(payload, dict) and "id" in payload, "新增结果缺少记忆编号")
    try:
        return int(payload["id"])
    except (TypeError, ValueError) as error:
        raise SmokeFailure("新增结果中的记忆编号无效") from error


def _correct_memory(
    database: Path, isolated_home: Path, memory_id: int, content: str
) -> int:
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
    match = re.search(r"更新后的记录 #(\d+)", result.stdout)
    _require(match is not None, "更正结果缺少新版本编号")
    return int(match.group(1))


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


def _run_smoke(database: Path, isolated_home: Path) -> None:
    original_id = _add_memory(database, isolated_home, ORIGINAL, "青杉展馆开放时间")
    unrelated_id = _add_memory(database, isolated_home, UNRELATED, "独立还书提醒")
    corrections_started_at = datetime.now(timezone.utc).replace(microsecond=0)
    intermediate_id = _correct_memory(database, isolated_home, original_id, FIRST_CORRECTION)
    latest_id = _correct_memory(database, isolated_home, intermediate_id, LATEST)
    corrections_finished_at = datetime.now(timezone.utc).replace(microsecond=0)

    before_queries = _logical_snapshot(database)
    before_database_bytes = database.read_bytes()

    history = _json_output(
        _run_cli(database, isolated_home, "history", str(original_id), "--json"),
        "读取完整历史",
    )
    _require(isinstance(history, list), "历史结果格式异常")
    _require(len(history) == 3, "更正两次后应有三个有序版本")
    expected_bodies = [ORIGINAL, FIRST_CORRECTION, LATEST]
    history_records = history
    _require(
        all(isinstance(record, dict) for record in history_records),
        "历史版本格式异常",
    )
    _require(
        [record.get("content") for record in history_records] == expected_bodies,
        "历史正文未按原始版本到当前版本排序",
    )
    version_ids = [int(record["id"]) for record in history_records]
    _require(
        version_ids == [original_id, intermediate_id, latest_id],
        "历史编号与 CLI 实际创建的有序版本不符",
    )
    _require(
        [record.get("supersedes_id") for record in history_records]
        == [None, version_ids[0], version_ids[1]],
        "历史更正关系未按顺序连接",
    )
    current_flags = [record.get("is_current") for record in history_records]
    _require(
        all(isinstance(flag, bool) for flag in current_flags)
        and current_flags == [False, False, True],
        "JSON 历史应只将最后一个版本标记为当前版本",
    )
    _require(
        history_records[0].get("created_at") == ORIGINAL_TIMESTAMP,
        "原始记录时间未保留",
    )
    for record in history_records:
        for field in ("created_at", "updated_at"):
            try:
                timestamp = datetime.fromisoformat(str(record.get(field, "")))
            except ValueError as error:
                raise SmokeFailure(f"历史版本 #{record['id']} 缺少有效的 {field} 时间") from error
            _require(timestamp.utcoffset() is not None, "历史时间缺少时区")
            if record.get("supersedes_id") is not None:
                _require(
                    corrections_started_at <= timestamp <= corrections_finished_at,
                    "更正版本时间不是实际交互更正时间",
                )
        if record.get("supersedes_id") is not None:
            _require(record["created_at"] == record["updated_at"], "新更正版本时间不一致")
    for member_id in (intermediate_id, latest_id):
        member_history = _json_output(
            _run_cli(database, isolated_home, "history", str(member_id), "--json"),
            "从更正版本读取完整历史",
        )
        _require(member_history == history, "从更正版本读取的历史不完整或顺序不一致")

    rendered_history = _run_cli(database, isolated_home, "history", str(original_id)).stdout
    for position, record in enumerate(history_records, start=1):
        status = "当前版本" if position == 3 else "已被取代"
        heading = f"版本 {position}/3（{status}）"
        _require(
            heading in rendered_history,
            "终端历史未标明完整顺序和当前版本",
        )
        rendered_version = rendered_history.split(heading, 1)[1].split("\n版本 ", 1)[0]
        _require(
            all(str(record[field]) in rendered_version for field in ("created_at", "updated_at")),
            f"终端历史未显示版本 #{record['id']} 的记录或更正时间",
        )
        time_label = "更正时间：" if record.get("supersedes_id") is not None else "创建时间："
        _require(time_label in rendered_version, f"版本 #{record['id']} 未显示正确的时间类型")
    _require(
        rendered_history.count("（当前版本）") == 1,
        "历史应且仅应标记一个当前版本",
    )

    selected_diff = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(version_ids[0]),
        str(version_ids[2]),
    )
    diff_output = selected_diff.stdout
    _require(f"当前版本：#{latest_id}" in diff_output, "差异未显示真正的当前版本编号")
    _require(
        any(line.startswith("-") and ORIGINAL in line for line in diff_output.splitlines()),
        "版本差异未显示所选旧正文",
    )
    _require(
        any(line.startswith("+") and LATEST in line for line in diff_output.splitlines()),
        "版本差异未显示所选新正文",
    )
    _require(FIRST_CORRECTION not in diff_output, "差异包含未选择的中间版本正文")
    _require(UNRELATED not in diff_output, "差异混入了另一条记忆的正文")
    selected_diff_json = _json_output(
        _run_cli(
            database,
            isolated_home,
            "diff",
            str(original_id),
            str(version_ids[0]),
            str(version_ids[2]),
            "--json",
        ),
        "读取结构化版本差异",
    )
    _require(isinstance(selected_diff_json, dict), "结构化差异结果格式异常")
    before_record = selected_diff_json.get("before")
    after_record = selected_diff_json.get("after")
    current_record = selected_diff_json.get("current")
    _require(
        isinstance(before_record, dict)
        and before_record.get("id") == version_ids[0]
        and before_record.get("content") == ORIGINAL
        and before_record.get("is_current") is False,
        "结构化差异未返回所选旧版本正文",
    )
    _require(
        isinstance(after_record, dict)
        and after_record.get("id") == version_ids[2]
        and after_record.get("content") == LATEST
        and after_record.get("is_current") is True,
        "结构化差异未返回所选新版本正文",
    )
    _require(
        isinstance(current_record, dict)
        and current_record.get("id") == latest_id
        and selected_diff_json.get("changed") is True,
        "结构化差异未标明真正的当前版本或正文变化",
    )
    unified_diff = selected_diff_json.get("unified_diff")
    _require(
        isinstance(unified_diff, list)
        and any(line.startswith("-") and ORIGINAL in line for line in unified_diff)
        and any(line.startswith("+") and LATEST in line for line in unified_diff),
        "结构化差异未包含所选版本的正文变化",
    )
    same_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(latest_id),
        str(latest_id),
    )
    unchanged_message = "两个版本的正文相同，没有差异。"
    _require(unchanged_message in same_version.stdout, "同版差异缺少明确的中文无差异提示")

    unrelated_history = _json_output(
        _run_cli(database, isolated_home, "history", str(unrelated_id), "--json"),
        "读取另一条记忆历史",
    )
    _require(
        isinstance(unrelated_history, list)
        and len(unrelated_history) == 1
        and int(unrelated_history[0]["id"]) == unrelated_id
        and unrelated_history[0].get("content") == UNRELATED,
        "另一条记忆的历史被目标更正链污染",
    )
    unrelated_json = json.dumps(unrelated_history, ensure_ascii=False)
    _require(
        all(body not in unrelated_json for body in expected_bodies),
        "另一条记忆历史包含目标更正链正文",
    )

    foreign_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(version_ids[0]),
        str(unrelated_id),
        allow_failure=True,
    )
    invalid_version_id = 999999999
    invalid_history = _run_cli(
        database, isolated_home, "history", str(invalid_version_id), allow_failure=True
    )
    invalid_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(version_ids[0]),
        str(invalid_version_id),
        allow_failure=True,
    )
    malformed_version = _run_cli(
        database,
        isolated_home,
        "history",
        "not-a-version-id",
        allow_failure=True,
    )
    failure_cases = (
        (
            "跨链差异",
            foreign_version,
            f"版本 #{unrelated_id} 不属于指定记忆 #{original_id}，无法比较。",
        ),
        ("缺失历史", invalid_history, f"未找到记忆 #{invalid_version_id}。"),
        (
            "缺失差异版本",
            invalid_version,
            f"未找到版本 #{invalid_version_id}，无法比较。",
        ),
        ("非法历史编号", malformed_version, "记忆编号必须是正整数"),
    )
    for label, result, message in failure_cases:
        _require(result.returncode != 0, f"{label}未拒绝无效请求")
        failure_output = result.stdout + result.stderr
        _require(message in failure_output, f"{label}缺少清楚的中文提示")
        _require(
            all(body not in failure_output for body in (*expected_bodies, UNRELATED)),
            f"{label}错误泄露了记忆正文",
        )

    after_queries = _logical_snapshot(database)
    _require(
        before_queries == after_queries,
        "历史或差异查询修改了 SQLite 逻辑内容",
    )
    _require(
        database.read_bytes() == before_database_bytes,
        "历史或差异查询改写了 SQLite 数据文件",
    )
    print("通过：真实 CLI 已创建中文事实，并完成两次交互更正。")
    print("版本顺序（原始 → 当前）：" + " → ".join(f"#{version_id}" for version_id in version_ids))
    print(f"JSON 当前标记：{json.dumps(current_flags)}；更正时间与真实操作时间一致。")
    print("终端历史（顺序、当前标记与时间均已验证）：")
    print(rendered_history, end="")
    print("\n首版与第三版的完整差异输出：")
    print(diff_output, end="")
    print(f"通过：独立记忆 #{unrelated_id} 的历史仅含自身，所选差异未混入其他正文。")
    print(f"同版差异提示：{unchanged_message}")
    for label, result, message in failure_cases:
        print(f"{label}提示：{(result.stdout + result.stderr).strip()}")
    print(
        f"只读结论：查询前后 {len(before_queries)} 张业务表的完整逻辑快照和 SQLite 数据文件均未写入。"
    )


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-version-history-") as temporary_directory:
            root = Path(temporary_directory)
            isolated_home = root / "home"
            isolated_home.mkdir()
            database = root / "memory-history.sqlite3"
            _run_smoke(database, isolated_home)
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：版本历史、差异隔离与只读查询均已验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
