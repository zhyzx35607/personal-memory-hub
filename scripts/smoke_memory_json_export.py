#!/usr/bin/env python3
"""Verify filtered JSON export through the real CLI and a temporary SQLite database."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{' '.join(arguments)}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def database_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        return tuple(
            tuple(tuple(row) for row in connection.execute(query).fetchall())
            for query in (
                "SELECT * FROM notes ORDER BY id",
                "SELECT * FROM tags ORDER BY id",
                "SELECT * FROM note_tags ORDER BY note_id, tag_id",
            )
        )


def add_memory(database: Path, content: str, *arguments: str) -> dict[str, object]:
    result = run_cli(database, "--json", "add", content, *arguments)
    record = json.loads(result.stdout)
    if not isinstance(record, dict):
        raise AssertionError(f"CLI 未返回记忆对象：{record!r}")
    return record


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-json-export-") as temporary_directory:
        root = Path(temporary_directory)
        database = root / "memories.sqlite3"
        expected = add_memory(
            database,
            "青溪计划的迁移清单与复盘正文。",
            "--title",
            "青溪计划复盘",
            "--tag",
            "旅行",
            "--tag",
            "工作",
            "--source-url",
            "https://example.org/qingxi",
            "--created-at",
            "2026-06-12T09:30:00+00:00",
        )
        add_memory(
            database,
            "青溪计划的其他主题记录。",
            "--title",
            "标签不匹配",
            "--tag",
            "工作",
        )
        add_memory(
            database,
            "旅行清单但关键词不匹配。",
            "--title",
            "关键词不匹配",
            "--tag",
            "旅行",
        )
        before_export = database_snapshot(database)

        destination = root / "exports" / "青溪计划.json"
        exported = run_cli(
            database,
            "export",
            "青溪计划",
            "--tag",
            "旅行",
            "--format",
            "json",
            "--out",
            str(destination),
        )
        records = json.loads(destination.read_text(encoding="utf-8"))
        if len(records) != 1:
            raise AssertionError(f"筛选结果应只有一条记忆：{records!r}")
        record = records[0]
        if (
            record["id"] != expected["id"]
            or record["title"] != expected["title"]
            or record["content"] != expected["content"]
            or set(record["tags"]) != {"工作", "旅行"}
            or record["source"] != "https://example.org/qingxi"
            or record["created_at"] != "2026-06-12T09:30:00+00:00"
        ):
            raise AssertionError(f"JSON 未保留匹配记录及可用元数据：{record!r}")

        missing_destination = root / "missing" / "空档案.json"
        no_match = run_cli(
            database,
            "export",
            "不存在的关键词",
            "--format",
            "json",
            "--out",
            str(missing_destination),
        )
        notice = "没有找到符合条件的记忆。"
        if notice not in no_match.stderr or missing_destination.exists():
            raise AssertionError(
                f"无匹配时应提示且不创建 JSON 文件：{no_match.stderr!r}"
            )

        existing_destination = root / "existing.json"
        existing_destination.write_text("保留原文件", encoding="utf-8")
        no_match_existing = run_cli(
            database,
            "export",
            "不存在的关键词",
            "--format",
            "json",
            "--out",
            str(existing_destination),
        )
        if notice not in no_match_existing.stderr:
            raise AssertionError(f"无匹配提示缺失：{no_match_existing.stderr!r}")
        if existing_destination.read_text(encoding="utf-8") != "保留原文件":
            raise AssertionError("无匹配导出覆盖了已存在的文件")
        if database_snapshot(database) != before_export:
            raise AssertionError("导出修改了原有 SQLite 记录")

        print(f"通过：按关键词和标签导出 {len(records)} 条 JSON 记忆。")
        print(f"通过：导出命令输出：{exported.stdout.strip()}")
        print(f"通过：无匹配提示：{no_match.stderr.strip()}")
        print("通过：无匹配时不创建或覆盖文件，SQLite 记录保持不变。")


if __name__ == "__main__":
    run_smoke()
