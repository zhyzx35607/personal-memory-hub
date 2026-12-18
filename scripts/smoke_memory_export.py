#!/usr/bin/env python3
"""Smoke-check confirmed, filtered Markdown export through the real CLI."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
KEYWORD = "citationexportsmoke"
SOURCE_FILTER = "citation-source-smoke"
AFTER = "2025-06-10"
BEFORE = "2025-06-12"
NO_MATCH_NOTICE = "没有找到符合条件的记忆。"
FIXTURES = (
    {
        "key": "lower",
        "title": "Citation lower boundary",
        "content": "citationexportsmoke lower-boundary body line one.\nLower-boundary body line two.",
        "created_at": "2025-06-10T00:00:00+00:00",
        "source_url": "https://example.test/citation-source-smoke/lower",
        "matches": True,
    },
    {
        "key": "upper",
        "title": "Citation upper boundary",
        "content": "citationexportsmoke upper-boundary body.",
        "created_at": "2025-06-12T23:59:59+00:00",
        "source_url": "https://example.test/citation-source-smoke/upper",
        "matches": True,
    },
    {
        "key": "before",
        "title": "Citation before date range",
        "content": "citationexportsmoke before-range body.",
        "created_at": "2025-06-09T23:59:59+00:00",
        "source_url": "https://example.test/citation-source-smoke/before",
        "matches": False,
    },
    {
        "key": "after",
        "title": "Citation after date range",
        "content": "citationexportsmoke after-range body.",
        "created_at": "2025-06-13T00:00:00+00:00",
        "source_url": "https://example.test/citation-source-smoke/after",
        "matches": False,
    },
    {
        "key": "source",
        "title": "Citation wrong source",
        "content": "citationexportsmoke wrong-source body.",
        "created_at": "2025-06-11T12:00:00+00:00",
        "source_url": "https://example.test/unrelated-source/note",
        "matches": False,
    },
)


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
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
        input=input_text,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"CLI 子进程失败，退出码 {result.returncode}")
    return result


def add_fixtures(database: Path) -> dict[str, dict[str, object]]:
    records = {}
    for fixture in FIXTURES:
        result = run_cli(
            database,
            "--json",
            "add",
            str(fixture["content"]),
            "--title",
            str(fixture["title"]),
            "--source-url",
            str(fixture["source_url"]),
            "--created-at",
            str(fixture["created_at"]),
        )
        record = json.loads(result.stdout)
        if not isinstance(record, dict) or not isinstance(record.get("id"), int):
            raise RuntimeError("添加记忆时未收到稳定 ID")
        records[str(fixture["key"])] = record
    return records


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
                "SELECT * FROM note_tags ORDER BY note_id, tag_id"
            )
        )
    return notes, tags, note_tags


def markdown_ids(markdown: str) -> list[int]:
    prefix = "- **ID:** "
    return [int(line[len(prefix) :]) for line in markdown.splitlines() if line.startswith(prefix)]


def verify_preview(stdout: str, records: dict[str, dict[str, object]]) -> None:
    if "导出预览：共 2 条记忆" not in stdout:
        raise RuntimeError("确认预览未报告预期的两条匹配记忆")
    for fixture in FIXTURES:
        key = str(fixture["key"])
        if not fixture["matches"]:
            if str(fixture["title"]) in stdout or str(fixture["content"]) in stdout:
                raise RuntimeError("确认预览包含筛选范围外的记忆")
            continue
        record = records[key]
        expected_preview = (
            f"- 标题：{fixture['title']}",
            f"  日期：{fixture['created_at']}",
            f"  来源（网址）：{fixture['source_url']}",
            f"  稳定 ID：#{record['id']}",
            *(f"    {line}" for line in str(fixture["content"]).splitlines()),
        )
        if any(line not in stdout for line in expected_preview):
            raise RuntimeError("确认预览缺少预期的匹配记忆元数据或正文")
    if "确认写入该 Markdown 文件" not in stdout:
        raise RuntimeError("确认预览缺少写入确认提示")


def verify_markdown(markdown: str, records: dict[str, dict[str, object]]) -> None:
    actual_ids = markdown_ids(markdown)
    expected_ids = {int(records[key]["id"]) for key in ("lower", "upper")}
    if len(actual_ids) != len(expected_ids) or set(actual_ids) != expected_ids:
        raise RuntimeError("Markdown 导出包含的稳定 ID 与预期不符")

    for key in ("lower", "upper"):
        fixture = next(item for item in FIXTURES if item["key"] == key)
        record_id = records[key]["id"]
        escaped_created_at = (
            str(fixture["created_at"]).replace("-", r"\-").replace("+", r"\+")
        )
        expected_details = (
            f"## {fixture['title']}",
            f"- **ID:** {record_id}",
            f"- **Created:** {escaped_created_at}",
            str(fixture["source_url"]).replace(".", r"\.").replace("-", r"\-"),
            str(fixture["content"]),
        )
        if any(detail not in markdown for detail in expected_details):
            raise RuntimeError("Markdown 导出缺少匹配记忆的元数据或正文")

    for fixture in FIXTURES:
        if not fixture["matches"] and f"## {fixture['title']}" in markdown:
            raise RuntimeError("Markdown 导出包含筛选范围外的记忆")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-confirmed-export-") as temporary_directory:
        root = Path(temporary_directory)
        database = root / "memories.sqlite3"
        records = add_fixtures(database)
        before_export = database_snapshot(database)

        destination = root / "exports" / "confirmed.md"
        result = run_cli(
            database,
            "export",
            KEYWORD,
            "--source",
            SOURCE_FILTER,
            "--after",
            AFTER,
            "--before",
            BEFORE,
            "--out",
            str(destination),
            "--confirm",
            input_text="y\n",
        )
        verify_preview(result.stdout, records)
        if not destination.is_file():
            raise RuntimeError("确认导出后未创建 Markdown 文件")
        verify_markdown(destination.read_text(encoding="utf-8"), records)

        empty_destination = root / "exports" / "no-match.md"
        empty_result = run_cli(
            database,
            "export",
            "citationexportnomatch",
            "--source",
            SOURCE_FILTER,
            "--after",
            AFTER,
            "--before",
            BEFORE,
            "--out",
            str(empty_destination),
            "--confirm",
        )
        if NO_MATCH_NOTICE not in empty_result.stderr:
            raise RuntimeError("无匹配导出缺少中文提示")
        if empty_destination.exists():
            raise RuntimeError("无匹配导出意外创建了文件")

        if database_snapshot(database) != before_export:
            raise RuntimeError("导出修改了原 SQLite 数据")


if __name__ == "__main__":
    try:
        run_smoke()
    except Exception as error:
        print(f"记忆导出冒烟验证失败：{error}", file=sys.stderr)
        raise SystemExit(1) from None
    print("记忆引用导出冒烟验证通过。")
