#!/usr/bin/env python3
"""通过官方 MCP Python 客户端验证项目记忆时间线。"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "青栎项目"
OTHER_PROJECT = "白鹭研究"
TIMEZONE = "Asia/Tokyo"
AFTER = "2026-06-01"
BEFORE = "2026-06-03"
FIXTURES = (
    {
        "key": "before_range",
        "title": "范围前记录",
        "content": "这条项目记录位于所选日期范围之前。",
        "created_at": "2026-05-31T14:59:00+00:00",
        "linked_project": PROJECT,
    },
    {
        "key": "start_boundary",
        "title": "确认项目起始安排",
        "content": "青栎项目在日期范围起点确认了研究安排。",
        "created_at": "2026-05-31T15:00:00+00:00",
        "project": PROJECT,
        "source_url": "https://example.test/projects/qingli/kickoff",
    },
    {
        "key": "same_day_first",
        "title": "记录银杏线索",
        "content": "青栎项目发现银杏线索，安排进一步核对。",
        "created_at": "2026-06-01T03:00:00+00:00",
        "linked_project": PROJECT,
        "source_file": "青栎项目会谈.md",
    },
    {
        "key": "same_day_second",
        "title": "更新当日任务顺序",
        "content": "青栎项目将资料核对排在访谈之后。",
        "created_at": "2026-06-01T09:00:00+00:00",
        "linked_project": PROJECT,
    },
    {
        "key": "middle_capture",
        "title": "补充事件日期",
        "content": "这条记录的发生日期与记录日期不同。",
        "created_at": "2026-06-02T12:00:00+00:00",
        "occurrence_date": "2026-06-03",
        "linked_project": PROJECT,
    },
    {
        "key": "end_boundary",
        "title": "整理阶段结论",
        "content": "青栎项目在日期范围终点整理阶段结论。",
        "created_at": "2026-06-02T15:30:00+00:00",
        "linked_project": PROJECT,
        "source_url": "https://example.test/projects/qingli/conclusion",
    },
    {
        "key": "after_range",
        "title": "范围后记录",
        "content": "这条项目记录位于所选日期范围之后。",
        "created_at": "2026-06-03T15:00:00+00:00",
        "linked_project": PROJECT,
    },
    {
        "key": "occurrence_only",
        "title": "回顾较早事件",
        "content": "较晚记录的青栎项目事件发生在范围起点。",
        "created_at": "2026-06-05T12:00:00+00:00",
        "occurrence_date": "2026-06-01",
        "linked_project": PROJECT,
    },
    {
        "key": "other_project",
        "title": "另一项目的记录",
        "content": "白鹭研究也有一条日期范围内的记录。",
        "created_at": "2026-06-01T06:00:00+00:00",
        "linked_project": OTHER_PROJECT,
    },
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _tool_json(result: object) -> object:
    require(not bool(getattr(result, "isError", False)), "MCP 工具返回错误")
    content = getattr(result, "content")
    require(bool(content) and content[0].type == "text", "MCP 工具没有返回文本 JSON")
    try:
        return json.loads(content[0].text)
    except json.JSONDecodeError as error:
        raise AssertionError(content[0].text) from error


def seed_database(database: Path) -> dict[str, dict[str, object]]:
    store = MemoryStore(database)
    originals: dict[str, dict[str, object]] = {}
    for fixture in FIXTURES:
        original = store.add(
            fixture["content"],
            title=fixture["title"],
            project=fixture.get("project"),
            source_url=fixture.get("source_url"),
            source_file=fixture.get("source_file"),
            occurrence_date=fixture.get("occurrence_date"),
            created_at=fixture["created_at"],
        )
        require(isinstance(original.get("id"), int), f"新增记录缺少编号：{fixture['key']}")
        originals[fixture["key"]] = original
    store.close()

    projects = ProjectStore(database)
    projects.create(PROJECT)
    projects.create(OTHER_PROJECT)
    for fixture in FIXTURES:
        linked_project = fixture.get("linked_project")
        if linked_project:
            projects.link(linked_project, int(originals[fixture["key"]]["id"]), "decision")
    projects.close()
    return originals


def _database_dump(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(connection.iterdump())


def _timeline_records(payload: object) -> list[dict[str, object]]:
    require(isinstance(payload, dict), f"项目时间线 JSON 必须为对象：{payload!r}")
    groups = payload.get("groups")
    require(isinstance(groups, list), f"项目时间线没有日期分组：{payload!r}")
    dates = [str(group.get("date")) for group in groups]
    require(dates == sorted(dates), f"日期分组没有按从早到晚排列：{dates}")
    records: list[dict[str, object]] = []
    for group in groups:
        require(isinstance(group.get("results"), list), "日期分组缺少结果列表")
        records.extend(group["results"])
    require(payload.get("count") == len(records), "项目时间线总数与记录数不符")
    return records


def _check_records(
    records: list[dict[str, object]],
    expected_keys: tuple[str, ...],
    basis: str,
    originals: dict[str, dict[str, object]],
) -> None:
    fixtures_by_id = {
        int(original["id"]): fixture
        for fixture in FIXTURES
        if (original := originals[fixture["key"]])
    }
    expected_ids = [int(originals[key]["id"]) for key in expected_keys]
    actual_ids = [int(record["id"]) for record in records]
    require(actual_ids == expected_ids, f"项目范围或记录顺序不正确：{actual_ids}")

    for record in records:
        fixture = fixtures_by_id[int(record["id"])]
        original = originals[fixture["key"]]
        for field in ("title", "content", "created_at", "occurrence_date", "source_url", "source_file"):
            if field in original:
                require(record.get(field) == original.get(field), f"时间线改变了 {fixture['key']} 的 {field}")
        require(
            record.get("effective_date") is not None
            and record.get("timeline_date_source") in {"capture", "occurrence"},
            f"时间线缺少日期元数据：{fixture['key']}",
        )
        expected_source = "occurrence" if basis == "occurrence" and fixture.get("occurrence_date") else "capture"
        expected_date = (
            str(fixture["occurrence_date"])
            if expected_source == "occurrence"
            else {
                "start_boundary": "2026-06-01",
                "same_day_first": "2026-06-01",
                "same_day_second": "2026-06-01",
                "middle_capture": "2026-06-02",
                "end_boundary": "2026-06-03",
                "occurrence_only": "2026-06-05",
            }[fixture["key"]]
        )
        require(
            record["effective_date"] == expected_date
            and record["timeline_date_source"] == expected_source,
            f"日期依据或时区分组不正确：{fixture['key']}",
        )
        source_action = record.get("source_action")
        require(
            isinstance(source_action, dict)
            and source_action.get("href") == f"/records/{record['id']}",
            f"记录缺少已有来源定位：{fixture['key']}",
        )


async def exercise_tools(
    database: Path, originals: dict[str, dict[str, object]]
) -> None:
    fixtures_by_id = {
        int(originals[fixture["key"]]["id"]): fixture for fixture in FIXTURES
    }
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    parameters = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=environment,
    )

    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            baseline = _database_dump(database)

            capture_payload = _tool_json(
                await session.call_tool(
                    "project_timeline",
                    {
                        "project": PROJECT,
                        "after": AFTER,
                        "before": BEFORE,
                        "date_basis": "capture",
                        "timezone": TIMEZONE,
                        "limit": 50,
                    },
                )
            )
            capture_records = _timeline_records(capture_payload)
            _check_records(
                capture_records,
                (
                    "start_boundary",
                    "same_day_first",
                    "same_day_second",
                    "middle_capture",
                    "end_boundary",
                ),
                "capture",
                originals,
            )
            for record in capture_records:
                readback = _tool_json(
                    await session.call_tool("get", {"note_id": record["id"]})
                )
                original = originals[fixtures_by_id[int(record["id"])]["key"]]
                require(isinstance(readback, dict), "MCP get 未返回完整记录")
                for field in ("id", "title", "content", "created_at"):
                    require(
                        readback.get(field) == original.get(field),
                        f"MCP get 未按编号还原 {field}",
                    )
                for field in ("source_url", "source_file"):
                    if original.get(field):
                        require(
                            readback.get(field) == original[field],
                            f"MCP get 未还原原始来源 {field}",
                        )

            occurrence_payload = _tool_json(
                await session.call_tool(
                    "project_timeline",
                    {
                        "project": PROJECT,
                        "after": AFTER,
                        "before": BEFORE,
                        "date_basis": "occurrence",
                        "timezone": TIMEZONE,
                        "limit": 50,
                    },
                )
            )
            occurrence_records = _timeline_records(occurrence_payload)
            _check_records(
                occurrence_records,
                (
                    "start_boundary",
                    "same_day_first",
                    "same_day_second",
                    "occurrence_only",
                    "middle_capture",
                    "end_boundary",
                ),
                "occurrence",
                originals,
            )

            keyword_payload = _tool_json(
                await session.call_tool(
                    "project_timeline",
                    {
                        "project": PROJECT,
                        "after": AFTER,
                        "before": BEFORE,
                        "query": "银杏线索",
                        "date_basis": "capture",
                        "timezone": TIMEZONE,
                        "limit": 50,
                    },
                )
            )
            keyword_records = _timeline_records(keyword_payload)
            _check_records(keyword_records, ("same_day_first",), "capture", originals)

            empty_payload = _tool_json(
                await session.call_tool(
                    "project_timeline",
                    {
                        "project": PROJECT,
                        "after": AFTER,
                        "before": BEFORE,
                        "query": "绝无此词的空结果探针",
                        "date_basis": "capture",
                        "timezone": TIMEZONE,
                        "limit": 50,
                    },
                )
            )
            require(
                isinstance(empty_payload, dict)
                and empty_payload.get("count") == 0
                and empty_payload.get("groups") == [],
                f"无匹配的项目时间线未返回空结果：{empty_payload!r}",
            )

            require(
                _database_dump(database) == baseline,
                "MCP 项目时间线或 get 查询改变了 SQLite 逻辑数据",
            )


def main() -> int:
    with TemporaryDirectory(
        prefix="memory-project-timeline-", dir=os.environ.get("TMPDIR")
    ) as temporary:
        database = Path(temporary) / "project-timeline.sqlite3"
        originals = seed_database(database)
        asyncio.run(exercise_tools(database, originals))

    print("项目时间线 MCP 烟测通过：日期范围、日期依据、来源和只读性均已验证。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        print(f"项目时间线 MCP 烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
