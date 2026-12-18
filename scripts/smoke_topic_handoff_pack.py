#!/usr/bin/env python3
"""Smoke-check explicitly selected topic handoff packs through the real CLI."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEYWORD = "topic-handoff-smoke-cedar-742"
NO_MATCH_KEYWORD = "missing-topic-handoff-smoke-cedar-742"
TIMESTAMPS = (
    "2026-12-01T09:30:00+00:00",
    "2026-12-02T14:45:10+00:00",
    "2026-12-03T20:05:30+00:00",
)
NO_MATCH_NOTICE = "没有找到符合条件的记忆。"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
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
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode:
        raise AssertionError(
            f"CLI command failed: {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def database_snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def unescape_markdown(value: str) -> str:
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", value)


def add_memory(
    database: Path,
    *,
    title: str,
    content: str,
    source_url: str,
    created_at: str,
) -> int:
    result = run_cli(
        database,
        "add",
        content,
        "--title",
        title,
        "--source-url",
        source_url,
        "--created-at",
        created_at,
        "--json",
    )
    record = json.loads(result.stdout)
    assert record["created_at"] == created_at, record
    return int(record["id"])


def run_smoke() -> None:
    with tempfile.TemporaryDirectory(prefix="memory-topic-handoff-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memories.sqlite3"
        preview_output = temporary_path / "handoff" / "preview.md"
        output = temporary_path / "handoff" / "selected-topic.md"

        selected_content = f"Complete selected release plan for {KEYWORD}."
        second_selected_content = f"Complete selected rollout checklist for {KEYWORD}."
        unselected_content = f"Private unselected candidate for {KEYWORD}."
        unrelated_content = "Unrelated note that must never enter this topic pack."

        selected_id = add_memory(
            database,
            title="Selected release plan",
            content=selected_content,
            source_url="https://example.test/topic-handoff/release-plan",
            created_at=TIMESTAMPS[0],
        )
        second_selected_id = add_memory(
            database,
            title="Selected rollout checklist",
            content=second_selected_content,
            source_url="https://example.test/topic-handoff/rollout-checklist",
            created_at=TIMESTAMPS[1],
        )
        unselected_id = add_memory(
            database,
            title="Unselected private candidate",
            content=unselected_content,
            source_url="https://example.test/topic-handoff/private-candidate",
            created_at=TIMESTAMPS[2],
        )
        add_memory(
            database,
            title="Unrelated note",
            content=unrelated_content,
            source_url="https://example.test/topic-handoff/unrelated",
            created_at="2026-12-04T08:00:00+00:00",
        )

        before_pack = database_snapshot(database)
        preview = run_cli(
            database,
            "topic-pack",
            KEYWORD,
        )
        if database_snapshot(database) != before_pack:
            raise AssertionError("Topic-pack preview changed the original SQLite database")
        if preview_output.exists():
            raise AssertionError(f"Topic-pack preview unexpectedly created: {preview_output}")
        for expected in (
            "Selected release plan",
            "Selected rollout checklist",
            "Unselected private candidate",
            "匹配片段（检索摘录，非摘要）",
        ):
            if expected not in preview.stdout:
                raise AssertionError(f"Topic-pack preview omitted {expected!r}:\n{preview.stdout}")
        if "Unrelated note" in preview.stdout:
            raise AssertionError(f"Topic-pack preview included an unrelated candidate:\n{preview.stdout}")

        result = run_cli(
            database,
            "topic-pack",
            KEYWORD,
            "--id",
            str(selected_id),
            "--id",
            str(second_selected_id),
            "--out",
            str(output),
        )
        if database_snapshot(database) != before_pack:
            raise AssertionError("Topic-pack export changed the original SQLite database")
        if not output.is_file():
            raise AssertionError(f"Topic-pack Markdown was not created: {output}")

        markdown = output.read_text(encoding="utf-8")
        plain_markdown = unescape_markdown(markdown)
        for expected in (
            selected_content,
            second_selected_content,
            "## Selected release plan",
            "## Selected rollout checklist",
            "https://example.test/topic-handoff/release-plan",
            "https://example.test/topic-handoff/rollout-checklist",
            TIMESTAMPS[0],
            TIMESTAMPS[1],
        ):
            if expected not in plain_markdown:
                raise AssertionError(f"Topic-pack Markdown omitted {expected!r}:\n{markdown}")
        for excluded in (
            unselected_content,
            unrelated_content,
            "https://example.test/topic-handoff/private-candidate",
            f"#{unselected_id}",
            "**ID：**",
            "**ID:**",
            "**Tags:**",
            "**标签：**",
            str(database),
            "CREATE TABLE",
            "note_tags",
        ):
            if excluded in plain_markdown:
                raise AssertionError(
                    f"Topic-pack Markdown unexpectedly contains {excluded!r}:\n{markdown}"
                )
        if not result.stdout.strip():
            raise AssertionError("Topic-pack command returned no preview or export confirmation")

        no_match_output = temporary_path / "no-match.md"
        empty = run_cli(
            database,
            "topic-pack",
            NO_MATCH_KEYWORD,
        )
        if database_snapshot(database) != before_pack:
            raise AssertionError("No-match topic-pack command changed the original SQLite database")
        if no_match_output.exists():
            raise AssertionError(f"No-match topic-pack unexpectedly created: {no_match_output}")
        if NO_MATCH_NOTICE not in empty.stdout + empty.stderr:
            raise AssertionError(
                f"No-match topic-pack output omitted its Chinese notice:\n"
                f"stdout:\n{empty.stdout}\nstderr:\n{empty.stderr}"
            )
        if "更换主题关键词后重试" not in empty.stdout:
            raise AssertionError(f"No-match topic-pack output omitted its next step:\n{empty.stdout}")


if __name__ == "__main__":
    run_smoke()
    print("主题交接包 CLI 烟测通过（使用临时 SQLite 数据库）。")
