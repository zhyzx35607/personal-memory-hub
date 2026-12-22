#!/usr/bin/env python3
"""用真实 CLI 冒烟验证自选日期范围 Markdown 回顾。"""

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
PERIOD_START = "2026-12-10"
PERIOD_END = "2026-12-12"
FIXTURES = (
    {
        "key": "before",
        "title": "范围外-开始之前",
        "content": "这条记录位于日期范围之前。",
        "created_at": "2026-12-09T23:59:59+00:00",
    },
    {
        "key": "first",
        "title": "范围内-第一天",
        "content": "第一天的完整正文应出现在 Markdown 回顾中。",
        "created_at": "2026-12-10T09:30:00+00:00",
    },
    {
        "key": "last",
        "title": "范围内-最后一天",
        "content": "最后一天的完整正文也应出现在 Markdown 回顾中。",
        "created_at": "2026-12-12T23:59:59+00:00",
    },
    {
        "key": "after",
        "title": "范围外-结束之后",
        "content": "这条记录位于日期范围之后。",
        "created_at": "2026-12-13T00:00:00+00:00",
    },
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
        timeout=30,
    )
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(
            f"真实 CLI 命令失败：{' '.join(arguments)}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def add_fixtures(database: Path) -> dict[str, dict[str, str]]:
    fixtures: dict[str, dict[str, str]] = {}
    for fixture in FIXTURES:
        result = run_cli(
            database,
            "add",
            fixture["content"],
            "--title",
            fixture["title"],
            "--created-at",
            fixture["created_at"],
            "--json",
        )
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
            raise AssertionError(f"记忆写入命令返回了意外结果：{payload!r}")
        fixtures[fixture["key"]] = fixture
    return fixtures


def database_records(database: Path) -> tuple[tuple[object, ...], ...]:
    with sqlite3.connect(database) as connection:
        return tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )


def assert_review(markdown: str, fixtures: dict[str, dict[str, str]]) -> None:
    if f"日期范围：{PERIOD_START} 至 {PERIOD_END}" not in markdown:
        raise AssertionError("Markdown 回顾没有显示请求的日期范围")
    for key in ("first", "last"):
        fixture = fixtures[key]
        for value in (fixture["title"], fixture["content"]):
            if value not in markdown:
                raise AssertionError(f"Markdown 回顾缺少范围内记录内容：{value!r}")
        if f"## {fixture['created_at'][:10]}" not in markdown:
            raise AssertionError(f"Markdown 回顾缺少记录日期：{fixture['created_at'][:10]}")
    for key in ("before", "after"):
        title = fixtures[key]["title"]
        if title in markdown:
            raise AssertionError(f"Markdown 回顾错误包含范围外记录：{title!r}")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-time-range-review-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        fixtures = add_fixtures(database)
        before_review = database_records(database)
        if len(before_review) != len(FIXTURES):
            raise AssertionError("合成记忆数量不正确")

        destination = temporary_path / "exports" / "period-review.md"
        run_cli(
            database,
            "period-review",
            "--from",
            PERIOD_START,
            "--to",
            PERIOD_END,
            "--timezone",
            "UTC",
            "--format",
            "markdown",
            "--out",
            str(destination),
        )
        assert_review(destination.read_text(encoding="utf-8"), fixtures)

        empty = run_cli(
            database,
            "period-review",
            "--from",
            "2030-01-01",
            "--to",
            "2030-01-02",
            "--timezone",
            "UTC",
            "--format",
            "markdown",
        )
        if "未找到匹配的记忆。" not in empty.stdout:
            raise AssertionError("无匹配结果的 Markdown 未明确提示没有匹配记忆")

        if database_records(database) != before_review:
            raise AssertionError("日期范围回顾修改了 SQLite 记忆记录")


if __name__ == "__main__":
    run_smoke()
    print("自选日期范围 Markdown 回顾冒烟验证通过。")
