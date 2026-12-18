#!/usr/bin/env python3
"""Smoke-check weekly and inclusive period reviews through the real CLI."""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

AFTER = "2025-06-10"
BEFORE = "2025-06-12"
SOURCE_URL = "https://example.test/memory-period-review"
FIXTURES = (
    (
        "before",
        "Outside before period",
        "This memory is before the requested period.",
        "2025-06-08T23:59:59+00:00",
        (),
        None,
    ),
    (
        "before_adjacent",
        "Outside adjacent day before period",
        "This memory is on the day before the requested period.",
        "2025-06-09T23:59:59+00:00",
        (),
        None,
    ),
    (
        "start",
        "Period start boundary",
        "The period starts with this complete body.\nThe second line must remain visible.",
        "2025-06-10T00:00:00+00:00",
        ("period-review", "boundary"),
        SOURCE_URL,
    ),
    (
        "middle",
        "Period middle memory",
        "This complete middle body belongs in the review.",
        "2025-06-11T12:30:00+00:00",
        ("period-review",),
        None,
    ),
    (
        "end",
        "Period end boundary",
        "The period ends with this complete body.",
        "2025-06-12T23:59:59+00:00",
        ("period-review",),
        None,
    ),
    (
        "after_adjacent",
        "Outside adjacent day after period",
        "This memory is on the day after the requested period.",
        "2025-06-13T00:00:00+00:00",
        (),
        None,
    ),
    (
        "after",
        "Outside after period",
        "This memory is after the requested period.",
        "2025-06-16T00:00:00+00:00",
        (),
        None,
    ),
)


def run_cli(
    database: Path, *arguments: str, expected_exit: int = 0
) -> subprocess.CompletedProcess[str]:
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
    if result.returncode != expected_exit:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"expected exit code: {expected_exit}, got: {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def add_fixtures(database: Path) -> dict[str, dict[str, int | str]]:
    fixtures: dict[str, dict[str, int | str]] = {}
    for key, title, content, created_at, tags, source_url in FIXTURES:
        arguments = [
            "add",
            content,
            "--title",
            title,
            "--created-at",
            created_at,
            "--json",
        ]
        for tag in tags:
            arguments.extend(("--tag", tag))
        if source_url is not None:
            arguments.extend(("--source-url", source_url))
        result = run_cli(database, *arguments)
        payload = json.loads(result.stdout)
        fixtures[key] = {
            "id": int(payload["id"]),
            "title": title,
            "content": content,
        }
    return fixtures


def database_snapshot(database: Path) -> tuple[object, ...]:
    with sqlite3.connect(database) as connection:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            )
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


def assert_in_range_content(
    rendered: str,
    fixtures: dict[str, dict[str, int | str]],
    *,
    context: str,
) -> None:
    for key in ("start", "middle", "end"):
        fixture = fixtures[key]
        title = str(fixture["title"])
        content = str(fixture["content"])
        if title not in rendered:
            raise AssertionError(f"{context} is missing in-range title {title!r}")
        indented_content = content.replace("\n", "\n  ")
        if content not in rendered and indented_content not in rendered:
            raise AssertionError(f"{context} is missing complete body for {title!r}")
    for key in ("before", "after"):
        title = str(fixtures[key]["title"])
        if title in rendered:
            raise AssertionError(f"{context} unexpectedly includes out-of-range title {title!r}")
    for key in ("before_adjacent", "after_adjacent"):
        title = str(fixtures[key]["title"])
        if title in rendered:
            raise AssertionError(
                f"{context} unexpectedly includes adjacent out-of-range title {title!r}"
            )


def assert_week_content(
    rendered: str,
    fixtures: dict[str, dict[str, int | str]],
    *,
    context: str,
) -> None:
    for key in ("before_adjacent", "start", "middle", "end", "after_adjacent"):
        title = str(fixtures[key]["title"])
        if title not in rendered:
            raise AssertionError(f"{context} is missing in-week title {title!r}")
    for key in ("before", "after"):
        title = str(fixtures[key]["title"])
        if title in rendered:
            raise AssertionError(f"{context} unexpectedly includes out-of-week title {title!r}")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-period-review-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        fixtures = add_fixtures(database)
        before_review = database_snapshot(database)

        preview = run_cli(
            database, "period-review", "--from", AFTER, "--to", BEFORE, "--timezone", "UTC"
        )
        assert_in_range_content(preview.stdout, fixtures, context="Period terminal review")
        if SOURCE_URL not in preview.stdout:
            raise AssertionError("Period terminal review is missing the source URL")
        for boundary in (AFTER, BEFORE):
            if f"\n{boundary}\n" not in preview.stdout:
                raise AssertionError(f"Period terminal review is missing date boundary {boundary}")

        destination = temporary_path / "exports" / "period-review.md"
        run_cli(
            database,
            "period-review",
            "--from",
            AFTER,
            "--to",
            BEFORE,
            "--timezone",
            "UTC",
            "--format",
            "markdown",
            "--out",
            str(destination),
        )
        if not destination.is_file():
            raise AssertionError(f"Period review Markdown file was not created: {destination}")
        markdown = destination.read_text(encoding="utf-8")
        if f"日期范围：{AFTER} 至 {BEFORE}" not in markdown:
            raise AssertionError("Period review Markdown is missing the requested date range")
        assert_in_range_content(markdown, fixtures, context="Period Markdown review")
        if SOURCE_URL not in markdown:
            raise AssertionError("Period Markdown review is missing the source URL")

        empty = run_cli(
            database,
            "period-review",
            "--from",
            "2030-01-01",
            "--to",
            "2030-01-02",
            "--timezone",
            "UTC",
        )
        if "未找到匹配的记忆。" not in empty.stdout:
            raise AssertionError(
                f"Empty period review is missing its Chinese no-results notice: {empty.stdout!r}"
            )
        if any(str(fixtures[key]["title"]) in empty.stdout for key in fixtures):
            raise AssertionError("Empty period review unexpectedly returned fixture content")

        weekly = run_cli(
            database,
            "period-review",
            "--week",
            "2025-06-11",
            "--timezone",
            "UTC",
        )
        assert_week_content(weekly.stdout, fixtures, context="Weekly terminal review")
        if "2025-06-09 至 2025-06-15" not in weekly.stdout:
            raise AssertionError("Weekly terminal review is missing the anchor week bounds")
        if SOURCE_URL not in weekly.stdout:
            raise AssertionError("Weekly terminal review is missing the source URL")

        if database_snapshot(database) != before_review:
            raise AssertionError("Period review changed notes, tags, or note_tags in SQLite")


if __name__ == "__main__":
    run_smoke()
    print("按日期范围回顾冒烟验证通过。")
