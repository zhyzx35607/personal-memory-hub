#!/usr/bin/env python3
"""Exercise timeline date filtering, ordering, and Markdown export via the CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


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
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != expected_exit:
        raise RuntimeError(
            f"CLI command failed: {' '.join(command)}\n"
            f"expected exit code: {expected_exit}, got: {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def main() -> int:
    after = "2024-06-10"
    before = "2024-06-12"
    records = (
        ("Upper-bound memory", "2024-06-12", "2024-06-12T14:00:00+00:00"),
        ("Middle memory", "2024-06-11", "2024-06-11T10:00:00+00:00"),
        ("Lower-bound memory", "2024-06-10", "2024-06-10T09:00:00+00:00"),
        ("Before-range memory", "2024-06-09", "2024-06-09T12:00:00+00:00"),
        ("After-range memory", "2024-06-13", "2024-06-13T12:00:00+00:00"),
    )

    with TemporaryDirectory(prefix="memory-hub-timeline-") as temporary:
        temporary_path = Path(temporary)
        database = temporary_path / "timeline.sqlite3"
        markdown_path = temporary_path / "timeline.md"
        identifiers: dict[str, int] = {}
        bodies: dict[str, str] = {}

        for title, occurrence_date, created_at in records:
            body = f"{title} 的完整正文。" * 30 + "\n第二行正文也应保留。"
            source_url = f"https://example.test/timeline/{title.lower().replace(' ', '-')}"
            bodies[title] = body
            added = run_cli(
                database,
                "add",
                body,
                "--title",
                title,
                "--source-url",
                source_url,
                "--created-at",
                created_at,
                "--json",
            )
            payload = json.loads(added.stdout)
            identifier = int(payload["id"])
            identifiers[title] = identifier
            run_cli(database, "edit", str(identifier), "--occurrence-date", occurrence_date)

        preview = run_cli(
            database,
            "timeline",
            "--basis",
            "occurrence",
            "--after",
            after,
            "--before",
            before,
        )
        for title in ("Lower-bound memory", "Middle memory", "Upper-bound memory"):
            rendered_body = "  " + bodies[title].replace("\n", "\n  ")
            if rendered_body not in preview.stdout:
                raise AssertionError(f"CLI preview is missing the full body: {title}")
            source_url = f"https://example.test/timeline/{title.lower().replace(' ', '-')}"
            if source_url not in preview.stdout:
                raise AssertionError(f"CLI preview is missing the source URL: {title}")
        if preview.stdout.index("\n2024-06-10\n") > preview.stdout.index("\n2024-06-12\n"):
            raise AssertionError("CLI preview dates are not in chronological order")

        run_cli(
            database,
            "timeline",
            "--basis",
            "occurrence",
            "--after",
            after,
            "--before",
            before,
            "--format",
            "markdown",
            "--out",
            str(markdown_path),
        )

        markdown = markdown_path.read_text(encoding="utf-8")
        expected_sections = [
            "## 2024-06-10",
            "## 2024-06-11",
            "## 2024-06-12",
        ]
        positions = [markdown.index(section) for section in expected_sections]
        if positions != sorted(positions):
            raise AssertionError("timeline dates are not in chronological order")
        for title in ("Lower-bound memory", "Middle memory", "Upper-bound memory"):
            if f"/records/{identifiers[title]}" not in markdown or title not in markdown:
                raise AssertionError(f"Markdown export is missing in-range memory: {title}")
            if bodies[title] not in markdown:
                raise AssertionError(f"Markdown export is missing the full body: {title}")
            source_url = f"https://example.test/timeline/{title.lower().replace(' ', '-')}"
            if source_url not in markdown:
                raise AssertionError(f"Markdown export is missing the source URL: {title}")
        for title in ("Before-range memory", "After-range memory"):
            if title in markdown:
                raise AssertionError(f"out-of-range memory was exported: {title}")
        if f"日期范围：{after} 至 {before}" not in markdown:
            raise AssertionError("Markdown export does not record the requested date range")

        empty = run_cli(database, "timeline", "--after", "2030-01-01")
        if "未找到匹配的记忆" not in empty.stdout:
            raise AssertionError("empty timeline does not explain that no memories matched")
        empty_markdown = run_cli(
            database,
            "timeline",
            "--after",
            "2030-01-01",
            "--format",
            "markdown",
        )
        if "未找到匹配的记忆" not in empty_markdown.stdout:
            raise AssertionError("empty Markdown export does not explain that no memories matched")

        invalid_date = run_cli(
            database, "timeline", "--after", "2024-02-30", expected_exit=2
        )
        if "日期必须采用 YYYY-MM-DD 格式" not in invalid_date.stderr:
            raise AssertionError("invalid dates do not produce a clear format error")
        reversed_range = run_cli(
            database,
            "timeline",
            "--after",
            before,
            "--before",
            after,
            expected_exit=2,
        )
        if "起始日期 --after 不能晚于结束日期 --before" not in reversed_range.stderr:
            raise AssertionError("reversed date ranges do not produce a clear error")

    print("Timeline smoke check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
