#!/usr/bin/env python3
"""通过真实 CLI 验证中文记忆的 Markdown 和 JSON 导出。"""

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
    command = [sys.executable, "-m", "personal_memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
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
    with tempfile.TemporaryDirectory(prefix="memory-hub-export-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        by_id_markdown_path = temporary_path / "by-id.md"
        markdown_path = temporary_path / "filtered.md"
        json_path = temporary_path / "filtered.json"
        records = (
            {
                "content": '人工智能 研究复盘：**重点**、`代码`、\\反斜杠，以及 JSON {"状态": "可复现"}。',
                "title": '研究计划 [草稿] "甲"',
                "source_url": "https://example.com/research?a=1&topic=%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD",
                "created_at": "2024-06-15T10:20:30+08:00",
                "tags": ("研究", "人工智能"),
            },
            {
                "content": "人工智能 研究复盘但标签不匹配。",
                "title": "标签外记录",
                "source_url": "https://example.com/out-of-tag",
                "created_at": "2024-06-15T11:00:00+08:00",
                "tags": ("随手记",),
            },
            {
                "content": "人工智能 研究复盘但日期超出范围。",
                "title": "日期外记录",
                "source_url": "https://example.com/out-of-date",
                "created_at": "2024-07-01T00:00:00+08:00",
                "tags": ("研究",),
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

        filtered_arguments = (
            "人工智能",
            "--tag",
            "研究",
            "--after",
            "2024-06-01",
            "--before",
            "2024-06-30",
        )
        before_export = memory_snapshot(database)
        search = run_cli(database, "search", *filtered_arguments, "--json")
        if [record["id"] for record in json.loads(search.stdout)] != [identifiers[0]]:
            raise AssertionError("查询应只命中一条符合关键词、标签和日期条件的记忆")
        print("组合筛选查询：命中 1 条记忆")

        run_cli(
            database,
            "export",
            "--id",
            str(identifiers[0]),
            "--format",
            "markdown",
            "--out",
            str(by_id_markdown_path),
        )
        markdown = by_id_markdown_path.read_text(encoding="utf-8")
        for expected in (
            r'研究计划 \[草稿\] "甲"',
            records[0]["content"],
            r"https://example\.com/research?a=1&topic=%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD",
            r"2024\-06\-15T10:20:30\+08:00",
            "研究",
        ):
            if expected not in markdown:
                raise AssertionError(f"Markdown 导出缺少预期内容：{expected!r}")
        print(f"Markdown by ID: verified {by_id_markdown_path.name} (1 record)")

        run_cli(
            database,
            "export",
            *filtered_arguments,
            "--format",
            "markdown",
            "--out",
            str(markdown_path),
        )
        if not markdown_path.is_file():
            raise AssertionError("Markdown 导出文件不存在")
        markdown = markdown_path.read_text(encoding="utf-8")
        for expected in (
            r'研究计划 \[草稿\] "甲"',
            records[0]["content"],
            r"https://example\.com/research?a=1&topic=%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD",
            r"2024\-06\-15T10:20:30\+08:00",
            "人工智能, 研究",
        ):
            if expected not in markdown:
                raise AssertionError(f"筛选 Markdown 导出缺少预期内容：{expected!r}")
        for excluded in ("标签外记录", "日期外记录"):
            if excluded in markdown:
                raise AssertionError(f"筛选 Markdown 导出错误地包含：{excluded}")
        if memory_snapshot(database) != before_export:
            raise AssertionError("Markdown 导出改变了记忆记录")
        print(f"Filtered Markdown: verified {markdown_path.name} (1 record, records unchanged)")

        run_cli(
            database,
            "export",
            *filtered_arguments,
            "--format",
            "json",
            "--out",
            str(json_path),
        )
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        if len(payload) != 1:
            raise AssertionError(f"筛选应只命中一条记忆，实际命中 {len(payload)} 条")
        exported_record = payload[0]
        expected_fields = {
            "id": identifiers[0],
            "title": records[0]["title"],
            "content": records[0]["content"],
            "tags": ["人工智能", "研究"],
            "source": records[0]["source_url"],
            "created_at": records[0]["created_at"],
        }
        for field, value in expected_fields.items():
            if exported_record.get(field) != value:
                raise AssertionError(
                    f"JSON 导出字段 {field!r} 不匹配：{exported_record.get(field)!r} != {value!r}"
                )
        print(f"JSON result: verified {json_path.name} (1 record, source and timestamp intact)")

        empty_path = temporary_path / "empty.json"
        run_cli(
            database,
            "export",
            "不存在的关键词",
            "--format",
            "json",
            "--out",
            str(empty_path),
        )
        if json.loads(empty_path.read_text(encoding="utf-8")) != []:
            raise AssertionError("空结果应导出为空 JSON 数组")
        print("Empty result: verified []")
        if memory_snapshot(database) != before_export:
            raise AssertionError("查询或导出改变了源记忆记录")
        print("冒烟验证通过：Markdown 内容可读，全部查询和导出后源记录未改变")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
