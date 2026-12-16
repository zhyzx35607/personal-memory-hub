#!/usr/bin/env python3
"""通过真实 CLI 验证创建、查询和筛选导出 Markdown 的流程。"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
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
    environment["TZ"] = "Asia/Shanghai"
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


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-export-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        markdown_path = temporary_path / "filtered-memories.md"
        records = (
            {
                "content": "河岸步道备份：从北门出发，带上水和地图。",
                "title": "河岸步道周末路线",
                "source_url": "https://example.com/river-trail",
                "created_at": "2024-06-15T10:20:30+08:00",
                "tags": ("旅行", "路线"),
            },
            {
                "content": "河岸步道备份，但标签不匹配。",
                "title": "标签范围外的路线",
                "source_url": "https://example.com/wrong-tag",
                "created_at": "2024-06-15T11:00:00+08:00",
                "tags": ("工作",),
            },
            {
                "content": "河岸步道备份，但记录日期超出范围。",
                "title": "日期范围外的路线",
                "source_url": "https://example.com/wrong-date",
                "created_at": "2024-07-01T00:00:00+08:00",
                "tags": ("旅行",),
            },
        )

        identifiers: list[int] = []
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
                "--json",
            ]
            for tag in record["tags"]:
                arguments.extend(("--tag", tag))
            added = run_cli(database, *arguments)
            identifiers.append(int(json.loads(added.stdout)["id"]))

        before_export = memory_snapshot(database)
        filters = (
            "河岸步道",
            "--tag",
            "旅行",
            "--after",
            "2024-06-01",
            "--before",
            "2024-06-30",
        )
        search_result = run_cli(database, "search", *filters, "--json")
        matches = json.loads(search_result.stdout)
        if [record["id"] for record in matches] != [identifiers[0]]:
            raise AssertionError(f"筛选查询应只命中目标记忆，实际结果：{matches!r}")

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
            "## 河岸步道周末路线",
            records[0]["content"],
            r"https://example\.com/river\-trail",
            r"2024\-06\-15T10:20:30\+08:00",
            "旅行",
            "路线",
        ):
            if expected not in markdown:
                raise AssertionError(f"Markdown 导出缺少预期内容：{expected!r}")
        for excluded_title in (records[1]["title"], records[2]["title"]):
            if excluded_title in markdown:
                raise AssertionError(f"Markdown 导出不应包含筛选范围外的记忆：{excluded_title}")
        print(f"Markdown result: verified {markdown_path.name} (1 filtered record)")

        empty_markdown_path = temporary_path / "empty-memories.md"
        run_cli(
            database,
            "export",
            "不存在的关键词",
            "--format",
            "markdown",
            "--out",
            str(empty_markdown_path),
        )
        empty_markdown = empty_markdown_path.read_text(encoding="utf-8")
        if "未找到符合条件的记忆。" not in empty_markdown:
            raise AssertionError(f"空结果 Markdown 缺少提示：{empty_markdown!r}")
        if memory_snapshot(database) != before_export:
            raise AssertionError("搜索和导出不应修改 SQLite 中的记忆正文或标签")
        print("Empty result and source database integrity: verified")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
