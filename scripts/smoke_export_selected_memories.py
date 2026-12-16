#!/usr/bin/env python3
"""Verify filtered Markdown memory exports through the real CLI."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"CLI command failed: {shlex.join(command)}")
    return result


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-export-selected-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        markdown_path = temporary_path / "selected.md"
        records = (
            {
                "title": "Selected garden plan",
                "content": "Garden plan: reserve the north bed for herbs and leave the west path clear.",
                "source_url": "https://example.com/garden-plan",
                "created_at": "2025-03-12T09:45:00+00:00",
                "tags": ("project", "garden"),
            },
            {
                "title": "Wrong-tag garden plan",
                "content": "Garden plan outside the selected tag.",
                "source_url": "https://example.com/wrong-tag",
                "created_at": "2025-03-12T10:00:00+00:00",
                "tags": ("personal",),
            },
            {
                "title": "Out-of-range garden plan",
                "content": "Garden plan outside the selected date range.",
                "source_url": "https://example.com/out-of-range",
                "created_at": "2025-04-01T00:00:00+00:00",
                "tags": ("project",),
            },
            {
                "title": "Wrong-source garden plan",
                "content": "Garden plan matching every filter except the source.",
                "source_url": "https://example.com/other-plan",
                "created_at": "2025-03-12T11:00:00+00:00",
                "tags": ("project",),
            },
        )

        for record in records:
            arguments = [
                "add",
                record["content"],
                "--title",
                record["title"],
                "--source-url",
                record["source_url"],
                "--created-at",
                record["created_at"],
            ]
            for tag in record["tags"]:
                arguments.extend(("--tag", tag))
            run_cli(database, *arguments)

        filters = (
            "garden plan",
            "--tag",
            "project",
            "--after",
            "2025-03-01",
            "--before",
            "2025-03-31",
            "--source",
            "garden-plan",
        )
        run_cli(
            database,
            "export",
            *filters,
            "--format",
            "markdown",
            "--out",
            str(markdown_path),
        )
        markdown = markdown_path.read_text(encoding="utf-8")
        for expected in (
            "## Selected garden plan",
            records[0]["content"],
            r"https://example\.com/garden\-plan",
            r"2025\-03\-12T09:45:00\+00:00",
        ):
            if expected not in markdown:
                raise AssertionError(f"Filtered Markdown is missing {expected!r}")
        for excluded_title in (records[1]["title"], records[2]["title"], records[3]["title"]):
            if excluded_title in markdown:
                raise AssertionError(f"Filtered Markdown unexpectedly includes {excluded_title!r}")

        empty_path = temporary_path / "empty.md"
        run_cli(
            database,
            "export",
            "no-matching-memory-token",
            "--format",
            "markdown",
            "--out",
            str(empty_path),
        )
        empty_markdown = empty_path.read_text(encoding="utf-8")
        if "未找到符合条件的记忆。" not in empty_markdown:
            raise AssertionError(f"Empty export is missing its message: {empty_markdown!r}")

        print("Selected Markdown filtering, metadata, and empty result: verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
