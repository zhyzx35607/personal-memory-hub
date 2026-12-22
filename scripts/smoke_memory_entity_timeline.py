#!/usr/bin/env python3
"""通过真实 SQLite 数据库和正式 CLI 验证人物、项目记忆时间线。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PERSON = "林予安"
PROJECT = "青栎项目"
FIXTURES = (
    {
        "key": "person_older",
        "title": "确定访谈安排",
        "content": "林予安确认周四上午参加需求访谈。",
        "created_at": "2026-04-10T08:30:00+00:00",
        "person": PERSON,
        "source_url": "https://example.test/notes/interview-plan",
    },
    {
        "key": "person_newer",
        "title": "更新访谈结论",
        "content": "访谈后将交付日期调整为周五。",
        "created_at": "2026-04-12T09:45:00+00:00",
        "person": PERSON,
        "source_file": "访谈纪要.md",
    },
    {
        "key": "project_older",
        "title": "记录项目范围",
        "content": "青栎项目首期只包含桌面端搜索。",
        "created_at": "2026-04-09T14:00:00+00:00",
        "project": PROJECT,
        "source_url": "https://example.test/projects/qingli/scope",
    },
    {
        "key": "project_newer",
        "title": "调整项目计划",
        "content": "青栎项目将移动端支持纳入下一阶段。",
        "created_at": "2026-04-11T16:15:00+00:00",
        "project": PROJECT,
        "source_file": "青栎项目计划.md",
    },
)
EMPTY_MESSAGE = "没有找到符合当前搜索条件的记忆。"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        [
            "uv",
            "run",
            "--project",
            str(ROOT),
            "memory-hub",
            "--db",
            str(database),
            *arguments,
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{' '.join(arguments)}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def add_fixture(database: Path, fixture: dict[str, str]) -> dict[str, object]:
    arguments = [
        "add",
        fixture["content"],
        "--title",
        fixture["title"],
        "--created-at",
        fixture["created_at"],
    ]
    if "person" in fixture:
        arguments.extend(("--person", fixture["person"]))
    if "project" in fixture:
        arguments.extend(("--project", fixture["project"]))
    if "source_url" in fixture:
        arguments.extend(("--source-url", fixture["source_url"]))
    if "source_file" in fixture:
        arguments.extend(("--source-file", fixture["source_file"]))
    record = json.loads(run_cli(database, *arguments, "--json").stdout)
    if not isinstance(record.get("id"), int):
        raise AssertionError(f"新增记忆没有有效编号：{fixture['key']}")
    for field in ("title", "content", "created_at", "source_url", "source_file"):
        expected = fixture.get(field)
        if expected is not None and record.get(field) != expected:
            raise AssertionError(f"正式 add 命令未保留 {fixture['key']} 的 {field}")
    return record


def timeline_records(payload: object) -> list[dict[str, object]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("groups"), list):
        raise AssertionError(f"时间线 JSON 结构不正确：{payload!r}")
    groups = payload["groups"]
    dates = [str(group.get("date")) for group in groups]
    if dates != sorted(dates, reverse=True):
        raise AssertionError(f"日期分组没有按从新到旧排序：{dates}")
    return [record for group in groups for record in group.get("results", [])]


def check_entity_timeline(
    database: Path,
    option: str,
    entity: str,
    expected: tuple[dict[str, str], ...],
    records_by_key: dict[str, dict[str, object]],
) -> None:
    arguments = ("search", "", option, entity, "--timeline")
    payload = json.loads(run_cli(database, *arguments, "--json").stdout)
    records = timeline_records(payload)
    expected_sorted = sorted(expected, key=lambda fixture: fixture["created_at"], reverse=True)
    expected_ids = [int(records_by_key[fixture["key"]]["id"]) for fixture in expected_sorted]
    actual_ids = [int(record["id"]) for record in records]
    if payload.get("count") != len(expected_sorted) or actual_ids != expected_ids:
        raise AssertionError(f"实体时间线数量或顺序不正确：{payload!r}")

    for record, fixture in zip(records, expected_sorted):
        for field in ("title", "created_at", "source_url", "source_file"):
            expected_value = fixture.get(field)
            if expected_value is not None and record.get(field) != expected_value:
                raise AssertionError(f"时间线未保留 {fixture['key']} 的 {field}")

    rendered = run_cli(database, *arguments).stdout
    for fixture in expected_sorted:
        record = records_by_key[fixture["key"]]
        expected_date = fixture["created_at"][:10]
        if expected_date not in rendered or fixture["title"] not in rendered:
            raise AssertionError(f"文本时间线缺少日期或标题：{fixture['key']}\n{rendered}")
        if fixture.get("source_url") and fixture["source_url"] not in rendered:
            raise AssertionError(f"文本时间线缺少网址来源：{fixture['key']}\n{rendered}")
        if fixture.get("source_file") and f"来源文件：{fixture['source_file']}" not in rendered:
            raise AssertionError(f"文本时间线缺少文件来源：{fixture['key']}\n{rendered}")


def main() -> int:
    with TemporaryDirectory(
        prefix="memory-entity-timeline-", dir=os.environ.get("TMPDIR")
    ) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        records_by_key = {
            fixture["key"]: add_fixture(database, fixture) for fixture in FIXTURES
        }
        check_entity_timeline(
            database,
            "--person",
            PERSON,
            tuple(fixture for fixture in FIXTURES if fixture.get("person") == PERSON),
            records_by_key,
        )
        print(f"人物时间线通过：{PERSON}，日期倒序、来源与记录对应。")
        check_entity_timeline(
            database,
            "--project",
            PROJECT,
            tuple(fixture for fixture in FIXTURES if fixture.get("project") == PROJECT),
            records_by_key,
        )
        print(f"项目时间线通过：{PROJECT}，日期倒序、来源与记录对应。")

        empty = json.loads(
            run_cli(
                database,
                "search",
                "",
                "--person",
                "不存在的人物",
                "--timeline",
                "--json",
            ).stdout
        )
        if empty.get("count") != 0 or empty.get("groups") != []:
            raise AssertionError(f"无匹配 JSON 结果不正确：{empty!r}")
        no_match = run_cli(
            database,
            "search",
            "",
            "--person",
            "不存在的人物",
            "--timeline",
        ).stdout
        if EMPTY_MESSAGE not in no_match:
            raise AssertionError(f"无匹配结果缺少明确提示：{no_match!r}")
        print(f"无匹配提示通过：{EMPTY_MESSAGE}")

    print("人物与项目时间线冒烟验证通过，临时 SQLite 数据已清理。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"实体时间线冒烟验证失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
