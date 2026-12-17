#!/usr/bin/env python3
"""通过真实 CLI 验证 Markdown 全量、标签和空结果导出。"""

from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAGGED_RECORD_COUNT = 502
UNTAGGED_RECORD_COUNT = 2
ARCHIVE_TAG = "archive"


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
    print(f"exit: {result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"CLI 命令失败：{shlex.join(command)}")
    return result


def memory_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row) for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        tags = tuple(
            tuple(row) for row in connection.execute("SELECT * FROM tags ORDER BY id").fetchall()
        )
        note_tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            ).fetchall()
        )
    return notes, tags, note_tags


def add_test_records(database: Path) -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from memory_hub.store import MemoryStore

    store = MemoryStore(database)
    try:
        for index in range(TAGGED_RECORD_COUNT):
            if index == 0:
                title = "河岸步道周末路线"
                content = "河岸步道备份：从北门出发，带上水和地图。"
                created_at = "2024-06-15T10:20:30+08:00"
            else:
                title = f"批量归档记忆 {index:04d}"
                content = f"批量归档正文 {index:04d}。"
                created_at = f"2024-06-{(index % 28) + 1:02d}T10:20:30+08:00"
            store.add(
                content,
                title=title,
                tags=(ARCHIVE_TAG, "research"),
                created_at=created_at,
            )

        for index in range(UNTAGGED_RECORD_COUNT):
            store.add(
                f"未归档正文 {index + 1}。",
                title=f"未归档记忆 {index + 1}",
                tags=("misc",),
                created_at="2024-06-15T11:00:00+08:00",
            )
    finally:
        store.close()


def exported_ids(markdown: str) -> list[int]:
    prefix = "- **ID:** "
    return [int(line[len(prefix) :]) for line in markdown.splitlines() if line.startswith(prefix)]


def verify_export(
    database: Path,
    destination: Path,
    expected_ids: set[int],
    *filters: str,
) -> str:
    result = run_cli(
        database,
        "export",
        *filters,
        "--format",
        "markdown",
        "--out",
        str(destination),
    )
    if not destination.is_file():
        raise AssertionError(f"导出文件不存在：{destination}")
    expected_output = f"已导出 {len(expected_ids)} 条记忆到：{destination}"
    if expected_output not in result.stdout:
        raise AssertionError(f"CLI 未报告目标路径和导出数量：{result.stdout!r}")

    markdown = destination.read_text(encoding="utf-8")
    actual_ids = exported_ids(markdown)
    if len(actual_ids) != len(expected_ids) or set(actual_ids) != expected_ids:
        raise AssertionError(
            f"导出记录编号异常，预期 {len(expected_ids)} 条，实际 {len(actual_ids)} 条"
        )
    return markdown


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-export-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        add_test_records(database)

        before_export = memory_snapshot(database)
        all_ids = {int(note[0]) for note in before_export[0]}
        tagged_ids = {int(note_id) for note_id, tag in before_export[2] if tag == ARCHIVE_TAG}
        if len(all_ids) <= 500 or len(tagged_ids) <= 500:
            raise AssertionError("测试数据应让全量和标签导出都超过 500 条")

        all_destination = temporary_path / "exports" / "full" / "all.md"
        all_markdown = verify_export(database, all_destination, all_ids)
        if "## 河岸步道周末路线" not in all_markdown:
            raise AssertionError("全量 Markdown 缺少预期标题")
        if "河岸步道备份：从北门出发，带上水和地图。" not in all_markdown:
            raise AssertionError("全量 Markdown 缺少预期正文")
        if "- **Created:** 2024\\-06\\-15T10:20:30\\+08:00" not in all_markdown:
            raise AssertionError("全量 Markdown 缺少预期记录时间")
        if "- **Tags:** archive, research" not in all_markdown:
            raise AssertionError("全量 Markdown 缺少预期标签")
        if "## 未归档记忆 1" not in all_markdown:
            raise AssertionError("全量 Markdown 缺少未归档记录")
        print(f"Unfiltered Markdown: verified {len(all_ids)} records")

        tagged_destination = temporary_path / "exports" / "tagged.md"
        tagged_markdown = verify_export(
            database,
            tagged_destination,
            tagged_ids,
            "--tag",
            ARCHIVE_TAG,
        )
        if "## 河岸步道周末路线" not in tagged_markdown:
            raise AssertionError("标签 Markdown 缺少预期标题")
        if "河岸步道备份：从北门出发，带上水和地图。" not in tagged_markdown:
            raise AssertionError("标签 Markdown 缺少预期正文")
        if "- **Created:** 2024\\-06\\-15T10:20:30\\+08:00" not in tagged_markdown:
            raise AssertionError("标签 Markdown 缺少预期记录时间")
        if "- **Tags:** archive, research" not in tagged_markdown:
            raise AssertionError("标签 Markdown 缺少预期标签")
        if "## 未归档记忆 1" in tagged_markdown:
            raise AssertionError("标签 Markdown 包含标签范围外的记录")
        print(f"Single-tag Markdown: verified {len(tagged_ids)} records")

        empty_destination = temporary_path / "exports" / "empty.md"
        empty_markdown = verify_export(database, empty_destination, set(), "--tag", "missing")
        if "未找到符合条件的记忆。" not in empty_markdown:
            raise AssertionError("空结果 Markdown 缺少提示")
        print("Empty Markdown export: verified")

        if memory_snapshot(database) != before_export:
            raise AssertionError("导出不应修改 SQLite 中的记忆正文、标签或记录字段")
        print("SQLite record snapshot: unchanged")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
