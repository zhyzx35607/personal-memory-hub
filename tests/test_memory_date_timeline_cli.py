"""Date-aware timeline CLI regressions through the public module entry point."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from memory_hub.cli import main
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path, *arguments: str, local_timezone: str = "UTC"
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["TZ"] = local_timezone
    return subprocess.run(
        [sys.executable, "-m", "personal_memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_timeline_json_orders_real_instants_and_respects_dst_day_boundaries(
    tmp_path: Path,
) -> None:
    database = tmp_path / "offset-timeline.sqlite3"
    store = MemoryStore(database)
    end = store.add("needle at day end", created_at="2025-03-10T03:59:59+00:00")
    following = store.add("needle next day", created_at="2025-03-10T04:00:00+00:00")
    first_tie = store.add(
        "needle in the original conversation",
        record_type="conversation",
        source_conversation_id="conversation-date",
        source_conversation_branch="branch-date",
        conversation_messages=[{"role": "user", "content": "needle original message"}],
        created_at="2025-03-09T09:00:00+02:00",
    )
    later = store.add("needle after the tied instant", created_at="2025-03-09T03:15:00-04:00")
    previous = store.add("needle previous day", created_at="2025-03-08T23:59:59-05:00")
    second_tie = store.add("needle at the same instant", created_at="2025-03-09T02:00:00-05:00")
    start = store.add(
        "needle at day start",
        source_url="https://example.test/day-start",
        created_at="2025-03-09T05:00:00Z",
    )
    store.close()

    result = run_cli(
        database,
        "timeline", "needle",
        "--after", "2025-03-09", "--before", "2025-03-09",
        "--timezone", "America/New_York", "--format", "json",
    )

    assert result.returncode == 0, result.stderr
    timeline = json.loads(result.stdout)
    assert set(timeline) == {"query", "basis", "count", "groups"}
    assert timeline["query"] == "needle"
    assert timeline["basis"] == "capture"
    assert timeline["count"] == 5
    assert [group["date"] for group in timeline["groups"]] == ["2025-03-09"]
    records = timeline["groups"][0]["results"]
    expected = [end, later, second_tie, first_tie, start]
    assert [record["id"] for record in records] == [record["id"] for record in expected]
    assert {record["effective_date"] for record in records} == {"2025-03-09"}
    assert {record["timeline_date_source"] for record in records} == {"capture"}
    records_by_id = {record["id"]: record for record in records}
    assert records_by_id[start["id"]]["source_url"] == "https://example.test/day-start"
    assert records_by_id[first_tie["id"]]["source_action"] == {
        "label": "打开来源记录",
        "href": f"/records/{first_tie['id']}#message-0",
    }
    assert records_by_id[first_tie["id"]]["source_conversation_id"] == "conversation-date"
    assert records_by_id[first_tie["id"]]["source_conversation_branch"] == "branch-date"

    expanded = run_cli(
        database,
        "timeline", "needle",
        "--after", "2025-03-08", "--before", "2025-03-10",
        "--timezone", "America/New_York", "--json",
    )

    assert expanded.returncode == 0, expanded.stderr
    groups = json.loads(expanded.stdout)["groups"]
    assert [group["date"] for group in groups] == ["2025-03-10", "2025-03-09", "2025-03-08"]
    assert groups[0]["results"][0]["id"] == following["id"]
    assert groups[-1]["results"][0]["id"] == previous["id"]


@pytest.mark.parametrize("output_format", ["text", "markdown"])
def test_timeline_week_displays_timezone_inclusive_range_full_text_and_sources(
    tmp_path: Path, output_format: str
) -> None:
    database = tmp_path / "week-timeline.sqlite3"
    store = MemoryStore(database)
    manual = store.add("手动记录：一周终点", created_at="2025-06-09T06:59:59+00:00")
    file_record = store.add(
        "文件记录：本周中段",
        source_file="notes/week.md",
        created_at="2025-06-05T07:00:00+00:00",
    )
    conversation = store.add(
        "对话记录：保留来源分支",
        record_type="conversation",
        source_conversation_id="conversation-week",
        source_conversation_branch="branch-week",
        created_at="2025-06-03T16:00:00+00:00",
    )
    full_content = "网页记录：一周起点\n第二行必须保留。\n" + "完整正文不会被截断。" * 30
    web_record = store.add(
        full_content,
        source_url="https://example.test/week-source",
        created_at="2025-06-02T07:00:00+00:00",
    )
    store.add("范围外更早", created_at="2025-06-02T06:59:59+00:00")
    store.add("范围外更晚", created_at="2025-06-09T07:00:00+00:00")
    store.close()
    arguments = [
        "timeline", "--after", "2025-06-02", "--before", "2025-06-08",
        "--timezone", "America/Los_Angeles", "--format", output_format,
    ]
    destination = tmp_path / "exports" / "timeline.md"
    if output_format == "markdown":
        arguments.extend(["--out", str(destination)])

    result = run_cli(database, *arguments)

    assert result.returncode == 0, result.stderr
    output = (
        destination.read_text(encoding="utf-8")
        if output_format == "markdown" else result.stdout
    )
    assert "时区：America/Los_Angeles" in output
    assert "2025-06-02 至 2025-06-08" in output
    assert "含首尾" in output
    assert "共 4 条记忆" in output
    assert re.search(r"2025-06-02[ T]00:00:00\s*-07:?00", output)
    assert re.search(r"2025-06-08[ T]23:59:59\s*-07:?00", output)
    expected = [manual, file_record, conversation, web_record]
    positions = [output.index(str(record["content"]).splitlines()[0]) for record in expected]
    assert positions == sorted(positions)
    for line in full_content.splitlines():
        assert line in output
    for record in expected:
        locator = f"/records/{record['id']}" if output_format == "markdown" else f"#{record['id']}"
        assert locator in output
    assert "来源网址：https://example.test/week-source" in output
    assert "来源文件：notes/week.md" in output
    assert "来源对话：conversation-week" in output
    assert "来源对话分支：branch-week" in output
    assert "来源：（无来源）" in output
    assert "范围外更早" not in output
    assert "范围外更晚" not in output


def test_timeline_without_timezone_uses_the_local_calendar_day(tmp_path: Path) -> None:
    database = tmp_path / "local-timeline.sqlite3"
    store = MemoryStore(database)
    memory = store.add("本地跨年记录", created_at="2025-01-01T00:30:00+00:00")
    store.close()

    result = run_cli(
        database,
        "timeline", "--after", "2024-12-31", "--before", "2024-12-31", "--json",
        local_timezone="America/New_York",
    )

    assert result.returncode == 0, result.stderr
    timeline = json.loads(result.stdout)
    assert timeline["count"] == 1
    assert timeline["groups"][0]["date"] == "2024-12-31"
    assert timeline["groups"][0]["results"][0]["id"] == memory["id"]


def test_timeline_is_read_only_and_does_not_use_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    database = tmp_path / "read-only-timeline.sqlite3"
    store = MemoryStore(database)
    memory = store.add("本地只读记录", created_at="2025-06-04T12:34:56+00:00")
    store.close()
    before = database.read_bytes()

    def reject_network(*arguments: object, **keywords: object) -> None:
        raise AssertionError("timeline must not access the network")

    monkeypatch.setattr(socket.socket, "connect", reject_network)

    result = main([
        "--db", str(database), "timeline", "--after", "2025-06-04",
        "--before", "2025-06-04", "--timezone", "UTC", "--json",
    ])

    assert result == 0
    timeline = json.loads(capsys.readouterr().out)
    assert timeline["groups"][0]["results"][0]["id"] == memory["id"]
    assert database.read_bytes() == before
    assert sorted(path.name for path in tmp_path.iterdir()) == [database.name]


@pytest.mark.parametrize("destination_kind", ["database", "symlink", "hardlink"])
def test_timeline_markdown_cannot_overwrite_the_database(
    tmp_path: Path, destination_kind: str
) -> None:
    database = tmp_path / "protected-timeline.sqlite3"
    store = MemoryStore(database)
    store.add("不能被导出覆盖的记忆")
    store.close()
    before = database.read_bytes()
    destination = database
    if destination_kind == "symlink":
        destination = tmp_path / "symlink.md"
        destination.symlink_to(database)
    elif destination_kind == "hardlink":
        destination = tmp_path / "hardlink.md"
        os.link(database, destination)

    result = run_cli(database, "timeline", "--format", "markdown", "--out", str(destination))

    assert result.returncode == 2
    assert "不能与 SQLite 数据库相同" in result.stderr
    assert database.read_bytes() == before
    assert destination.read_bytes() == before


def test_timeline_does_not_create_a_missing_database(tmp_path: Path) -> None:
    database = tmp_path / "not-created" / "missing.sqlite3"

    result = run_cli(database, "timeline", "--after", "2025-06-04", "--before", "2025-06-04")

    assert result.returncode == 2
    assert "记忆数据库不存在" in result.stderr
    assert not database.parent.exists()


@pytest.mark.parametrize("output_format", ["text", "markdown", "json"])
def test_timeline_empty_results_are_explicit_and_machine_readable(
    tmp_path: Path, output_format: str
) -> None:
    database = tmp_path / "empty-timeline.sqlite3"
    MemoryStore(database).close()

    result = run_cli(
        database, "timeline", "--after", "2025-06-04", "--before", "2025-06-04",
        "--timezone", "UTC", "--format", output_format,
    )

    assert result.returncode == 0, result.stderr
    if output_format == "json":
        assert json.loads(result.stdout) == {
            "query": "", "basis": "capture", "count": 0, "groups": [],
        }
    else:
        assert "共 0 条记忆" in result.stdout
        assert "未找到匹配的记忆。" in result.stdout


@pytest.mark.parametrize("timezone_name", ["Mars/Olympus", ""])
def test_timeline_invalid_timezone_reports_a_chinese_error_without_writing(
    tmp_path: Path, timezone_name: str
) -> None:
    database = tmp_path / "invalid-zone-timeline.sqlite3"
    MemoryStore(database).close()
    before = database.read_bytes()

    result = run_cli(database, "timeline", "--timezone", timezone_name)

    assert result.returncode == 2
    assert "时区" in result.stderr
    assert "Traceback" not in result.stderr
    assert database.read_bytes() == before
