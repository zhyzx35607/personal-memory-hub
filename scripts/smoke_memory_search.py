#!/usr/bin/env python3
"""通过隔离数据库和真实 CLI 验证关键词与重复标签组合搜索。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
QUERY = "青杉计划检索词"
FIRST_TAG = "smoke-search-project"
SECOND_TAG = "smoke-search-review"
CREATED_AT = "2026-04-18T09:42:00+00:00"
CONTENT = f"本周确定{QUERY}，周五复核上线方案。"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{' '.join(arguments)}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result.stdout


def add_memory(database: Path, title: str, content: str, *tags: str) -> int:
    arguments = ["add", content, "--title", title, "--created-at", CREATED_AT]
    for tag in tags:
        arguments.extend(("--tag", tag))
    record = json.loads(run_cli(database, *arguments, "--json"))
    return int(record["id"])


def snapshot(database: Path) -> tuple[list[tuple], list[tuple], list[tuple]]:
    connection = sqlite3.connect(database)
    try:
        return (
            connection.execute("SELECT * FROM notes ORDER BY id").fetchall(),
            connection.execute("SELECT * FROM tags ORDER BY id").fetchall(),
            connection.execute(
                "SELECT * FROM note_tags ORDER BY note_id, tag_id"
            ).fetchall(),
        )
    finally:
        connection.close()


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-hub-search-") as directory:
        database = Path(directory) / "memories.sqlite3"
        match_id = add_memory(
            database,
            "双标签目标记忆",
            CONTENT,
            FIRST_TAG,
            SECOND_TAG,
        )
        add_memory(
            database,
            "缺少第二标签",
            f"正文也包含{QUERY}，但只有第一个标签。",
            FIRST_TAG,
        )
        add_memory(
            database,
            "缺少关键词",
            "正文没有检索词，但具有两个指定标签。",
            FIRST_TAG,
            SECOND_TAG,
        )

        arguments = (
            "search",
            QUERY,
            "--tag",
            FIRST_TAG,
            "--tag",
            SECOND_TAG,
        )
        before = snapshot(database)
        results = json.loads(run_cli(database, *arguments, "--json"))
        assert isinstance(results, list), results
        assert [int(record["id"]) for record in results] == [match_id], results

        rendered = run_cli(database, *arguments)
        assert f"#{match_id}" in rendered, rendered
        assert "标题：双标签目标记忆" in rendered, rendered
        assert CONTENT in rendered, rendered
        assert f"标签：{FIRST_TAG}、{SECOND_TAG}" in rendered, rendered
        assert "2026-04-18 09:42 UTC" in rendered, rendered

        no_match = run_cli(
            database,
            "search",
            "绝无匹配的冒烟词",
            "--tag",
            FIRST_TAG,
            "--tag",
            SECOND_TAG,
        )
        assert "没有找到符合所选标签及其他搜索条件的记忆。" in no_match, no_match
        assert snapshot(database) == before, "检索改变了 SQLite 记录或标签关联"

    assert not Path(directory).exists(), "临时数据库目录未清理"


if __name__ == "__main__":
    run_smoke()
    print("记忆关键词与组合标签搜索冒烟验证通过。")
