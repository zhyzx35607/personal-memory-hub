"""CLI checks for period reviews over weeks and custom inclusive ranges."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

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


def database_snapshot(database: Path) -> tuple[object, ...]:
    with sqlite3.connect(database) as connection:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            ).fetchall()
        )
        rows = tuple(
            (
                table,
                tuple(tuple(row) for row in connection.execute(f'SELECT * FROM "{table}"')),
            )
            for table in (
                "notes", "tags", "note_tags", "bookmark_folders", "knowledge_links",
                "notes_fts", "sqlite_sequence",
            )
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
        )
    return schema, rows


def test_custom_period_includes_both_boundaries_and_exports_filtered_markdown(
    tmp_path: Path,
) -> None:
    database = tmp_path / "period-review.sqlite3"
    store = MemoryStore(database)
    start = store.add(
        "needle at start\nComplete second line.",
        title="Start boundary",
        tags=["focus", "important"],
        source_url="https://example.test/origin",
        created_at="2025-06-10T00:00:00+00:00",
    )
    store.add(
        "needle in middle but filtered out",
        tags=["other"],
        source_url="https://example.test/origin",
        created_at="2025-06-11T12:00:00+00:00",
    )
    store.add(
        "needle at end",
        tags=["focus", "important"],
        source_url="https://example.test/origin",
        created_at="2025-06-12T23:59:59+00:00",
    )
    store.add("outside before", created_at="2025-06-09T23:59:59+00:00")
    store.add("outside after", created_at="2025-06-13T00:00:00+00:00")
    legacy_bookmark, _ = store.add_bookmark(
        "Legacy bookmark needing normalization",
        "https://example.test/legacy-bookmark",
        "legacy/folder",
    )
    store.close()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE notes SET created_at = '2025-06-09T23:59:59+00:00', folder_path = '', "
            "bookmark_folder = 'legacy/folder', "
            "bookmark_folders_json = '[]', bookmark_titles_json = '[]', "
            "bookmark_note = '', content = 'Legacy body needing normalization' WHERE id = ?",
            (legacy_bookmark["id"],),
        )
    before = database_snapshot(database)
    destination = tmp_path / "exports" / "period.md"

    result = run_cli(
        database,
        "period-review",
        "needle",
        "--from",
        "2025-06-10",
        "--to",
        "2025-06-12",
        "--timezone",
        "UTC",
        "--tag",
        "focus",
        "--tag",
        "important",
        "--source",
        "example.test",
        "--format",
        "markdown",
        "--out",
        str(destination),
    )

    assert result.returncode == 0, result.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "2025-06-10 至 2025-06-12" in markdown
    assert "时区：UTC" in markdown
    assert "共 2 条记忆" in markdown
    assert "needle at start\nComplete second line." in markdown
    assert "needle at end" in markdown
    assert "outside before" not in markdown and "outside after" not in markdown
    assert "https://example.test/origin" in markdown
    assert f"{start['id']}" in markdown
    assert database_snapshot(database) == before


def test_period_review_rejects_missing_database_without_creating_it(tmp_path: Path) -> None:
    database = tmp_path / "missing.sqlite3"

    result = run_cli(
        database,
        "period-review",
        "--from",
        "2025-06-10",
        "--to",
        "2025-06-12",
    )

    assert result.returncode == 2
    assert "记忆数据库不存在" in result.stderr
    assert not database.exists()


def test_week_mode_uses_anchor_week_and_occurrence_dates_in_json(tmp_path: Path) -> None:
    database = tmp_path / "period-week.json.sqlite3"
    store = MemoryStore(database)
    store.add(
        "Occurrence in selected week, captured earlier.",
        tags=["history"],
        created_at="2020-01-01T12:00:00+00:00",
        occurrence_date="2025-03-03",
    )
    store.add(
        "Capture in selected week, occurrence outside.",
        tags=["history"],
        created_at="2025-03-05T12:00:00+00:00",
        occurrence_date="2025-02-28",
    )
    store.close()

    result = run_cli(
        database,
        "period-review",
        "--week",
        "2025-03-05",
        "--timezone",
        "UTC",
        "--basis",
        "occurrence",
        "--format",
        "json",
    )

    assert result.returncode == 0, result.stderr
    review = json.loads(result.stdout)
    assert review["period_type"] == "week"
    assert review["period_start"] == review["week_start"] == "2025-03-03"
    assert review["period_end"] == review["week_end"] == "2025-03-09"
    assert review["timezone"] == "UTC"
    assert review["basis"] == "occurrence"
    assert review["count"] == 1
    assert review["groups"][0]["date"] == "2025-03-03"
    assert review["groups"][0]["results"][0]["content"].startswith(
        "Occurrence in selected week"
    )


def test_period_review_short_output_alias_and_json_conflict(tmp_path: Path) -> None:
    database = tmp_path / "period-review-output-alias.sqlite3"
    MemoryStore(database).close()
    destination = tmp_path / "period.md"

    result = run_cli(
        database,
        "period-review",
        "--from",
        "2025-06-10",
        "--to",
        "2025-06-12",
        "--timezone",
        "UTC",
        "--format",
        "markdown",
        "-o",
        str(destination),
    )

    assert result.returncode == 0, result.stderr
    assert destination.exists()
    assert "2025-06-10 至 2025-06-12" in destination.read_text(encoding="utf-8")

    conflict = run_cli(
        database,
        "period-review",
        "--from",
        "2025-06-10",
        "--to",
        "2025-06-12",
        "-o",
        str(destination),
        "--json",
    )

    assert conflict.returncode == 2
    assert "--out 不能与 --json 同时使用" in conflict.stderr


def test_period_review_rejects_incomplete_conflicting_and_reversed_ranges(
    tmp_path: Path,
) -> None:
    database = tmp_path / "period-review-validation.sqlite3"
    MemoryStore(database).close()

    invalid_arguments = (
        ("--from", "2025-06-01"),
        ("--week", "2025-06-01", "--from", "2025-06-01", "--to", "2025-06-07"),
        ("--from", "2025-06-08", "--to", "2025-06-01"),
        ("--from", "2025-02-30", "--to", "2025-03-01"),
    )
    for arguments in invalid_arguments:
        result = run_cli(database, "period-review", *arguments)
        assert result.returncode == 2


def test_period_review_does_not_truncate_large_result_sets(tmp_path: Path) -> None:
    database = tmp_path / "period-review-large.sqlite3"
    store = MemoryStore(database)
    store.add_many(
        [
            {
                "content": f"Period record {number}.",
                "created_at": "2025-06-11T12:00:00+00:00",
            }
            for number in range(501)
        ]
    )
    store.close()

    result = run_cli(
        database,
        "period-review",
        "--from",
        "2025-06-10",
        "--to",
        "2025-06-12",
        "--timezone",
        "UTC",
        "--json",
    )

    assert result.returncode == 0, result.stderr
    review = json.loads(result.stdout)
    assert review["count"] == 501
    contents = {
        record["content"]
        for group in review["groups"]
        for record in group["results"]
    }
    assert "Period record 500." in contents
