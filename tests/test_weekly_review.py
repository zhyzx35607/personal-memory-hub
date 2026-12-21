"""Command-line weekly review export checks."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def database_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            ).fetchall()
        )
    return notes, tags


def assert_memory_id_in_markdown(markdown: str, memory_id: int) -> None:
    assert re.search(
        rf"(?:ID|编号)\s*[：:#]?\s*#?{memory_id}\b|#{memory_id}\b",
        markdown,
        flags=re.IGNORECASE,
    )


def test_weekly_review_exports_anchor_week_in_timezone_without_mutating_database(
    tmp_path: Path,
) -> None:
    database = tmp_path / "weekly-review.sqlite3"
    store = MemoryStore(database)
    before_week = store.add(
        "不应进入本周的记录。",
        tags=["范围外"],
        created_at="2025-03-03T07:59:59+00:00",
    )
    monday = store.add(
        "周一正文。",
        tags=["计划"],
        created_at="2025-03-03T08:00:00+00:00",
    )
    wednesday = store.add(
        "原始 Markdown：**不要改写**，保留此行。\n第二行继续保留。",
        tags=["计划", "设计"],
        created_at="2025-03-06T04:30:00+00:00",
    )
    sunday = store.add(
        "周日边界正文。",
        tags=["复盘"],
        created_at="2025-03-10T06:59:59+00:00",
    )
    after_week = store.add(
        "下周记录不能导出。",
        tags=["范围外"],
        created_at="2025-03-10T07:00:00+00:00",
    )
    store.close()
    before_export = database_snapshot(database)
    destination = tmp_path / "weekly-review.md"

    exported = run_cli(
        database,
        "weekly-review",
        "--week",
        "2025-03-05",
        "--timezone",
        "America/Los_Angeles",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "2025-03-03" in markdown
    assert "2025-03-09" in markdown
    assert "America/Los_Angeles" in markdown
    assert re.search(
        r"(?:共\s*)?3\s*(?:条(?:记忆|记录)?|条目)|(?:数量|条数|总数|共计)\s*[：:]?\s*3",
        markdown,
    )
    assert "周一正文。" in markdown
    assert "周日边界正文。" in markdown
    assert "原始 Markdown：**不要改写**，保留此行。\n第二行继续保留。" in markdown
    assert "计划" in markdown and "设计" in markdown and "复盘" in markdown
    for entry in (monday, wednesday, sunday):
        assert_memory_id_in_markdown(markdown, entry["id"])
    assert before_week["content"] not in markdown
    assert after_week["content"] not in markdown
    assert database_snapshot(database) == before_export


@pytest.mark.parametrize(
    ("timezone_name", "inside_created_at", "outside_created_at"),
    [
        (
            "Pacific/Kiritimati",
            "2025-03-01T22:00:00-12:00",
            "2025-03-01T21:00:00-12:00",
        ),
        (
            "Etc/GMT+12",
            "2025-03-11T01:30:00+14:00",
            "2025-03-11T02:30:00+14:00",
        ),
    ],
)
def test_weekly_review_includes_records_two_source_dates_from_local_week(
    tmp_path: Path,
    timezone_name: str,
    inside_created_at: str,
    outside_created_at: str,
) -> None:
    database = tmp_path / "weekly-review-offset-boundary.sqlite3"
    store = MemoryStore(database)
    inside = store.add("本地周边界内的记录。", created_at=inside_created_at)
    outside = store.add("本地周界外的记录。", created_at=outside_created_at)
    store.close()

    exported = run_cli(
        database,
        "weekly-review",
        "--week",
        "2025-03-05",
        "--timezone",
        timezone_name,
        "--json",
    )

    assert exported.returncode == 0, exported.stderr
    review = json.loads(exported.stdout)
    assert review["count"] == 1
    assert [item["id"] for item in review["items"]] == [inside["id"]]
    assert outside["id"] not in {item["id"] for item in review["items"]}


def test_weekly_review_defaults_to_previous_complete_week_in_selected_timezone(
    tmp_path: Path,
) -> None:
    database = tmp_path / "default-weekly-review.sqlite3"
    timezone_name = "America/Los_Angeles"
    timezone = ZoneInfo(timezone_name)
    today = datetime.now(timezone).date()
    current_monday = today - timedelta(days=today.weekday())
    previous_monday = current_monday - timedelta(days=7)
    previous_sunday = previous_monday + timedelta(days=6)

    store = MemoryStore(database)
    expected = store.add(
        "上一完整周的周日记录。",
        tags=["上一周"],
        created_at=datetime.combine(
            previous_sunday, time(23, 30), tzinfo=timezone
        ).isoformat(),
    )
    current_week = store.add(
        "当前周记录不能出现在默认周报。",
        tags=["本周"],
        created_at=datetime.combine(
            current_monday, time(0, 30), tzinfo=timezone
        ).isoformat(),
    )
    store.close()

    exported = run_cli(database, "weekly-review", "--timezone", timezone_name)

    assert exported.returncode == 0, exported.stderr
    assert previous_monday.isoformat() in exported.stdout
    assert previous_sunday.isoformat() in exported.stdout
    assert timezone_name in exported.stdout
    assert "上一完整周的周日记录。" in exported.stdout
    assert "当前周记录不能出现在默认周报。" not in exported.stdout
    assert_memory_id_in_markdown(exported.stdout, expected["id"])
    assert current_week["content"] not in exported.stdout


def test_weekly_review_empty_week_prints_chinese_notice(tmp_path: Path) -> None:
    database = tmp_path / "empty-weekly-review.sqlite3"
    store = MemoryStore(database)
    store.close()

    exported = run_cli(
        database,
        "weekly-review",
        "--week",
        "2025-03-05",
        "--timezone",
        "UTC",
    )

    assert exported.returncode == 0, exported.stderr
    assert "没有" in exported.stdout
    assert "记忆" in exported.stdout


def test_weekly_review_does_not_truncate_weeks_over_500_records(tmp_path: Path) -> None:
    database = tmp_path / "large-weekly-review.sqlite3"
    store = MemoryStore(database)
    for number in range(501):
        store.add(
            f"第 {number} 条周内记忆。",
            created_at="2025-03-05T12:00:00+00:00",
        )
    store.close()

    exported = run_cli(
        database,
        "weekly-review",
        "--week",
        "2025-03-05",
        "--timezone",
        "UTC",
    )

    assert exported.returncode == 0, exported.stderr
    assert "共 501 条记忆" in exported.stdout
    assert "第 500 条周内记忆。" in exported.stdout
