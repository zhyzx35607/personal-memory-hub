#!/usr/bin/env python3
"""Smoke-check date-filtered Markdown exports through the real CLI."""

from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

AFTER = "2025-06-10"
BEFORE = "2025-06-12"
NO_MATCH_NOTICE = "没有找到符合条件的记忆。"
NO_MATCH_MARKDOWN = "未找到符合条件的记忆。"
FIXTURES = (
    ("before", "Outside before", "Outside the lower date boundary.", "2025-06-09T23:59:59+00:00"),
    ("lower", "Lower boundary", "Lower boundary body line one.\nLower boundary body line two.", "2025-06-10T00:00:00+00:00"),
    ("inside", "Inside range", "An in-range body.", "2025-06-11T12:30:00+00:00"),
    ("upper", "Upper boundary", "Upper boundary body.", "2025-06-12T23:59:59+00:00"),
    ("after", "Outside after", "Outside the upper date boundary.", "2025-06-13T00:00:00+00:00"),
)


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    print(f"exit: {result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def add_fixtures(database: Path) -> dict[str, int]:
    from memory_hub.store import MemoryStore

    store = MemoryStore(database)
    memory_ids = {}
    try:
        for key, title, content, created_at in FIXTURES:
            record = store.add(
                content,
                title=title,
                tags=("dateexportsmoke", "boundarycheck") if key == "lower" else ("dateexportsmoke",),
                created_at=created_at,
            )
            memory_ids[key] = int(record["id"])
    finally:
        store.close()
    return memory_ids


def database_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row) for row in connection.execute("SELECT * FROM notes ORDER BY id")
        )
        tags = tuple(
            tuple(row) for row in connection.execute("SELECT * FROM tags ORDER BY id")
        )
        note_tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            )
        )
    return notes, tags, note_tags


def exported_ids(markdown: str) -> list[int]:
    prefix = "- **ID:** "
    return [int(line[len(prefix) :]) for line in markdown.splitlines() if line.startswith(prefix)]


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-date-export-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        memory_ids = add_fixtures(database)
        before_export = database_snapshot(database)

        destination = temporary_path / "exports" / "date-range.md"
        result = run_cli(
            database,
            "export",
            "--after",
            AFTER,
            "--before",
            BEFORE,
            "--format",
            "markdown",
            "--out",
            str(destination),
        )
        if not destination.is_file():
            raise AssertionError(f"Markdown export file was not created: {destination}")
        if "已导出 3 条记忆到：" not in result.stdout:
            raise AssertionError(f"CLI did not report the expected export count: {result.stdout!r}")

        markdown = destination.read_text(encoding="utf-8")
        expected_ids = {memory_ids["lower"], memory_ids["inside"], memory_ids["upper"]}
        actual_ids = exported_ids(markdown)
        if len(actual_ids) != len(expected_ids) or set(actual_ids) != expected_ids:
            raise AssertionError(f"Unexpected date-filtered record IDs: {actual_ids!r}")
        for title in ("Lower boundary", "Inside range", "Upper boundary"):
            if f"## {title}" not in markdown:
                raise AssertionError(f"Date-range Markdown is missing {title!r}")
        for title in ("Outside before", "Outside after"):
            if f"## {title}" in markdown:
                raise AssertionError(f"Date-range Markdown unexpectedly includes {title!r}")

        expected_details = (
            "Lower boundary body line one.\nLower boundary body line two.",
            "- **Tags:** boundarycheck, dateexportsmoke",
            "- **Created:** 2025\\-06\\-10T00:00:00\\+00:00",
        )
        for detail in expected_details:
            if detail not in markdown:
                raise AssertionError(f"Markdown export is missing expected detail: {detail!r}")

        empty_destination = temporary_path / "exports" / "empty.md"
        empty_result = run_cli(
            database,
            "export",
            "--after",
            "2030-01-01",
            "--before",
            "2030-01-01",
            "--format",
            "markdown",
            "--out",
            str(empty_destination),
        )
        if NO_MATCH_NOTICE not in empty_result.stderr:
            raise AssertionError(f"Empty export is missing its Chinese CLI notice: {empty_result.stderr!r}")
        empty_markdown = empty_destination.read_text(encoding="utf-8")
        if NO_MATCH_MARKDOWN not in empty_markdown or exported_ids(empty_markdown):
            raise AssertionError("Empty Markdown export does not contain the expected no-match notice")

        if database_snapshot(database) != before_export:
            raise AssertionError("Export changed the original SQLite memory data")


if __name__ == "__main__":
    run_smoke()
    print("按日期筛选 Markdown 记忆导出冒烟验证通过。")
