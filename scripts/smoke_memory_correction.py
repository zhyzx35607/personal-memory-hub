#!/usr/bin/env python3
"""Smoke-test ID-based memory correction using isolated CLI subprocesses."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DATABASE_NAME = "memory-correction.sqlite3"
SEARCH_TOKEN = "memorycorrectionsmoke"
OLD_TOKEN = "oldrevisiononlysmoke"
NEW_TOKEN = "newrevisiononlysmoke"
OTHER_TOKEN = "unrelatedmemorysmoke"
SOURCE_URL = "https://example.invalid/memory-correction-source"
TARGET_TAG = "correction-smoke"
ORIGINAL = f"{SEARCH_TOKEN} {OLD_TOKEN} original memory text."
REPLACEMENT = f"{SEARCH_TOKEN} {NEW_TOKEN} corrected memory text."
UNRELATED = f"{OTHER_TOKEN} independent memory must remain unchanged."
TARGET_TITLE = "Correction smoke target"


class SmokeFailure(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _environment(database: Path, isolated_home: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["XDG_DATA_HOME"] = str(isolated_home / "xdg")
    environment["HOME"] = str(isolated_home)
    environment["USERPROFILE"] = str(isolated_home)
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
    phase: str,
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
        raise SmokeFailure(f"{phase} 子进程未能完成") from error
    if result.returncode != 0:
        raise SmokeFailure(f"{phase} 子进程退出码异常")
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
    *,
    title: str,
    source_url: str | None = None,
    tags: tuple[str, ...] = (),
) -> dict[str, object]:
    arguments = ["add", content, "--title", title]
    if source_url:
        arguments.extend(("--source-url", source_url))
    for tag in tags:
        arguments.extend(("--tag", tag))
    arguments.append("--json")
    payload = _json_output(
        _run_cli(database, isolated_home, *arguments, phase="添加记忆"), "添加记忆"
    )
    _require(isinstance(payload, dict) and "id" in payload, "添加结果缺少记忆编号")
    try:
        int(payload["id"])
    except (TypeError, ValueError) as error:
        raise SmokeFailure("添加结果中的记忆编号无效") from error
    return payload


def _search(
    database: Path, isolated_home: Path, query: str
) -> list[dict[str, object]]:
    result = _run_cli(
        database, isolated_home, "search", query, "--json", phase="搜索记忆"
    )
    payload = _json_output(result, "搜索")
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise SmokeFailure("搜索结果格式异常")
    return payload


def _identifiers(records: list[dict[str, object]]) -> list[int]:
    try:
        return [int(record["id"]) for record in records]
    except (KeyError, TypeError, ValueError) as error:
        raise SmokeFailure("搜索结果缺少有效记忆编号") from error


def _stable_record_fields(record: dict[str, object]) -> dict[str, object]:
    fields = ("id", "content", "title", "tags", "source_url")
    return {field: record.get(field) for field in fields}


def _history_records(payload: object) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []

    def visit(value: object) -> None:
        if isinstance(value, dict):
            records.append(value)
            for nested in value.values():
                visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(payload)
    return records


def _run_smoke(database: Path, isolated_home: Path) -> None:
    target = _add_memory(
        database,
        isolated_home,
        ORIGINAL,
        title=TARGET_TITLE,
        source_url=SOURCE_URL,
        tags=(TARGET_TAG,),
    )
    unrelated = _add_memory(
        database,
        isolated_home,
        UNRELATED,
        title="Correction smoke unrelated memory",
        tags=("unrelated-smoke",),
    )
    target_id = int(target["id"])
    unrelated_id = int(unrelated["id"])
    _require(target_id != unrelated_id, "两条测试记忆未获得不同编号")

    unrelated_before = _search(database, isolated_home, OTHER_TOKEN)
    _require(_identifiers(unrelated_before) == [unrelated_id], "未能建立无关记录基线")

    correction = _run_cli(
        database,
        isolated_home,
        "correct",
        "--id",
        str(target_id),
        stdin=f"{REPLACEMENT}\n是\n",
        phase="按编号交互式更正",
    )
    _require(ORIGINAL in correction.stdout, "更正流程未显示原记忆")
    _require(REPLACEMENT in correction.stdout, "更正流程未显示新版本预览")
    _require(
        f"原文预览 #{target_id}：{TARGET_TITLE}" in correction.stdout,
        "更正流程未通过真实 CLI 显示目标编号和标题",
    )
    _require("候选更正预览：" in correction.stdout, "更正流程未显示候选预览标题")
    _require("确认保存请输入“是”" in correction.stdout, "更正流程未显示确认提示")
    _require("更正已保存。" in correction.stdout, "真实 CLI 未确认更正已保存")
    _require(
        correction.stdout.count(f"来源网址：{SOURCE_URL}") >= 3,
        "更正流程未在原文、预览和更新结果中显示原始来源",
    )
    _require(
        f"标签：{TARGET_TAG}" in correction.stdout,
        "更正流程未显示将保留的目标标签",
    )

    current = _search(database, isolated_home, SEARCH_TOKEN)
    _require(len(current) == 1, "默认搜索未仅返回目标的当前版本")
    corrected_id = _identifiers(current)[0]
    _require(corrected_id != target_id, "更正未创建新的记忆编号")
    _require(
        f"更新后的记录 #{corrected_id}" in correction.stdout,
        "更正流程未显示新版本编号",
    )
    _require("重新搜索" not in correction.stdout, "按编号更正不应触发额外搜索")
    _require(current[0].get("content") == REPLACEMENT, "默认搜索返回的不是新版本")
    _require(current[0].get("title") == TARGET_TITLE, "更正后标题未保留")
    _require(current[0].get("tags") == [TARGET_TAG], "更正后标签未保留")
    _require(not _search(database, isolated_home, OLD_TOKEN), "默认搜索仍命中旧版本内容")
    _require(
        _identifiers(_search(database, isolated_home, NEW_TOKEN)) == [corrected_id],
        "更正后的正文未能跨进程搜索到",
    )
    _require(current[0].get("source_url") == SOURCE_URL, "更正后来源信息未保留")

    history = _json_output(
        _run_cli(
            database,
            isolated_home,
            "--json",
            "history",
            str(target_id),
            phase="读取更正历史",
        ),
        "历史记录",
    )
    serialized_history = json.dumps(history, ensure_ascii=False)
    _require(ORIGINAL in serialized_history, "更正历史未保留旧正文")
    _require(REPLACEMENT in serialized_history, "更正历史未包含当前正文")
    versions = _history_records(history)
    versions_by_content: dict[str, list[dict[str, object]]] = {}
    for content, expected_id in ((ORIGINAL, target_id), (REPLACEMENT, corrected_id)):
        matching_versions = [
            record for record in versions if record.get("content") == content
        ]
        versions_by_content[content] = matching_versions
        _require(matching_versions, "更正历史未以版本记录保留正文")
        _require(
            any(str(record.get("id")) == str(expected_id) for record in matching_versions),
            "更正历史版本编号与原记录或新版本不符",
        )
        _require(
            any(record.get("source_url") == SOURCE_URL for record in matching_versions),
            "更正历史版本未关联原始来源",
        )
        _require(
            any(record.get("title") == TARGET_TITLE for record in matching_versions),
            "更正历史版本未保留原记忆标题",
        )
        _require(
            any(record.get("tags") == [TARGET_TAG] for record in matching_versions),
            "更正历史版本未保留原记忆标签",
        )
    _require(
        any(
            str(record.get("supersedes_id")) == str(target_id)
            for record in versions_by_content[REPLACEMENT]
        ),
        "更正历史未记录新版本取代原记录的关系",
    )

    unrelated_after = _search(database, isolated_home, OTHER_TOKEN)
    _require(_identifiers(unrelated_after) == [unrelated_id], "更正影响了无关记录")
    _require(
        _stable_record_fields(unrelated_after[0])
        == _stable_record_fields(unrelated_before[0]),
        "无关记录内容或元数据发生变化",
    )


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-correction-smoke-") as temporary_directory:
            root = Path(temporary_directory)
            isolated_home = root / "home"
            isolated_home.mkdir()
            database = root / DATABASE_NAME
            _run_smoke(database, isolated_home)
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：更正持久化、历史来源与无关记录均已验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
