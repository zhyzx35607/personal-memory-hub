#!/usr/bin/env python3
"""通过已安装的 memory-hub 命令验证按周回顾与 Markdown 导出。"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CLI = shutil.which("memory-hub")
WEEK_START = "2026-12-21"
WEEK_END = "2026-12-27"
TIMEZONE = "Asia/Shanghai"
FIXTURES = (
    {
        "key": "before",
        "title": "周回顾范围外-周前",
        "content": "这条合成记忆位于目标周之前。",
        "created_at": "2026-12-20T23:30:00+08:00",
        "source_url": "https://example.test/week-review/before",
    },
    {
        "key": "monday",
        "title": "周回顾-周一边界",
        "content": "周一确认了周末出发时间。",
        "created_at": "2026-12-21T00:00:00+08:00",
        "source_url": "https://example.test/week-review/monday",
    },
    {
        "key": "middle",
        "title": "周回顾-周中记录",
        "content": "周三订好了两晚住宿。",
        "created_at": "2026-12-23T14:20:00+08:00",
        "source_url": "https://example.test/week-review/middle",
    },
    {
        "key": "sunday",
        "title": "周回顾-周日边界",
        "content": "周日核对了返程车票。",
        "created_at": "2026-12-27T23:59:59+08:00",
        "source_url": "https://example.test/week-review/sunday",
    },
    {
        "key": "after",
        "title": "周回顾范围外-周后",
        "content": "这条合成记忆位于目标周之后。",
        "created_at": "2026-12-28T00:00:00+08:00",
        "source_url": "https://example.test/week-review/after",
    },
)


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    if CLI is None:
        raise RuntimeError(
            "找不到已安装的 memory-hub 命令；请先运行 uv sync --locked --group dev，"
            "再通过 uv run python scripts/smoke_memory_week_review.py 启动此脚本。"
        )
    command = [CLI, "--db", str(database), *arguments]
    environment = os.environ.copy()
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


def add_fixtures(database: Path) -> dict[str, dict[str, int | str]]:
    fixtures: dict[str, dict[str, int | str]] = {}
    for fixture in FIXTURES:
        result = run_cli(
            database,
            "add",
            str(fixture["content"]),
            "--title",
            str(fixture["title"]),
            "--created-at",
            str(fixture["created_at"]),
            "--source-url",
            str(fixture["source_url"]),
            "--json",
        )
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
            raise AssertionError(f"记忆写入命令返回了意外结果：{payload!r}")
        fixtures[str(fixture["key"])] = {
            "id": int(payload["id"]),
            "title": str(fixture["title"]),
            "content": str(fixture["content"]),
            "source_url": str(fixture["source_url"]),
        }
    return fixtures


def database_snapshot(database: Path) -> tuple[object, ...]:
    uri = f"file:{database.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            )
        )
        tables = tuple(
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        )
        rows = tuple(
            (table, tuple(tuple(row) for row in connection.execute(f'SELECT * FROM "{table}"')))
            for table in tables
        )
        record_count = int(connection.execute("SELECT COUNT(*) FROM notes").fetchone()[0])
    return schema, rows, record_count


def assert_review_content(
    rendered: str,
    fixtures: dict[str, dict[str, int | str]],
    *,
    context: str,
) -> None:
    for key in ("monday", "middle", "sunday"):
        fixture = fixtures[key]
        for field in ("title", "content", "source_url"):
            value = str(fixture[field])
            if value not in rendered:
                raise AssertionError(f"{context}缺少 {key} 记录的{field}：{value!r}")
    for key in ("before", "after"):
        title = str(fixtures[key]["title"])
        if title in rendered:
            raise AssertionError(f"{context}错误包含相邻周记录：{title!r}")


def run_smoke() -> None:
    if CLI is None:
        raise RuntimeError(
            "找不到已安装的 memory-hub 命令；请先运行 uv sync --locked --group dev。"
        )

    with TemporaryDirectory(prefix="memory-week-review-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        fixtures = add_fixtures(database)
        before_review = database_snapshot(database)
        if before_review[2] != len(FIXTURES):
            raise AssertionError("合成记录写入数量不正确")

        displayed = run_cli(
            database,
            "period-review",
            "--week",
            "2026-12-23",
            "--timezone",
            TIMEZONE,
        )
        if f"{WEEK_START} 至 {WEEK_END}" not in displayed.stdout:
            raise AssertionError("终端回顾没有显示预期的周一至周日日期范围")
        if "共 3 条记忆" not in displayed.stdout:
            raise AssertionError("终端回顾中的记录数量不是 3 条")
        assert_review_content(displayed.stdout, fixtures, context="终端回顾")

        destination = temporary_path / "exports" / "week-review.md"
        run_cli(
            database,
            "period-review",
            "--week",
            "2026-12-23",
            "--timezone",
            TIMEZONE,
            "--format",
            "markdown",
            "--out",
            str(destination),
        )
        markdown = destination.read_text(encoding="utf-8")
        if f"日期范围：{WEEK_START} 至 {WEEK_END}" not in markdown:
            raise AssertionError("Markdown 回顾没有保留预期日期范围")
        if f"时区：{TIMEZONE}" not in markdown or "共 3 条记忆" not in markdown:
            raise AssertionError("Markdown 回顾没有保留时区或记录数量")
        assert_review_content(markdown, fixtures, context="Markdown 回顾")
        for expected_date in (WEEK_START, "2026-12-23", WEEK_END):
            if f"## {expected_date}" not in markdown:
                raise AssertionError(f"Markdown 回顾缺少日期分组：{expected_date}")

        after_review = database_snapshot(database)
        if after_review != before_review:
            raise AssertionError("周回顾或 Markdown 导出修改了原始 SQLite 数据")
        print(f"数据库原始记忆数量保持不变：{after_review[2]} 条。")


if __name__ == "__main__":
    run_smoke()
    print("按周记忆回顾冒烟验证通过：安装入口、日期边界、正文、来源和只读导出均正常。")
