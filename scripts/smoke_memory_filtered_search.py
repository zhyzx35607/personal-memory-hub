#!/usr/bin/env python3
"""通过真实 CLI 验证记忆搜索的标签与日期筛选。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

QUERY = "青杉计划检索词"
TAG = "smoke-filtered-search"
SECOND_TAG = "smoke-combined-search"
AFTER = "2025-07-10"
BEFORE = "2025-07-12"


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
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{' '.join(arguments)}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result.stdout


def add_memory(database: Path, title: str, content: str, created_at: str, *tags: str) -> int:
    arguments = ["add", content, "--title", title, "--created-at", created_at]
    for tag in tags:
        arguments.extend(("--tag", tag))
    result = json.loads(run_cli(database, *arguments, "--json"))
    return int(result["id"])


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-hub-filtered-search-") as directory:
        database = Path(directory) / "memories.sqlite3"
        start_id = add_memory(
            database, "开始边界记忆", "标签和开始日期都符合。", f"{AFTER}T00:00:00+00:00", TAG
        )
        match_id = add_memory(
            database,
            "组合筛选命中",
            f"正文包含 {QUERY}。",
            "2025-07-11T12:00:00+00:00",
            TAG,
            SECOND_TAG,
        )
        missing_tag_id = add_memory(
            database,
            "缺少第二标签",
            f"正文包含 {QUERY}，但少一个标签。",
            "2025-07-11T13:00:00+00:00",
            TAG,
        )
        end_id = add_memory(
            database, "结束边界记忆", "标签和结束日期都符合。", f"{BEFORE}T23:59:59+00:00", TAG
        )
        add_memory(
            database,
            "标签不匹配",
            f"日期范围内且包含 {QUERY}。",
            "2025-07-11T14:00:00+00:00",
            "smoke-other-tag",
        )
        add_memory(
            database,
            "日期范围外",
            f"标签符合且包含 {QUERY}。",
            "2025-07-09T23:59:59+00:00",
            TAG,
            SECOND_TAG,
        )

        filters = ("--tag", TAG, "--after", AFTER, "--before", BEFORE)
        tag_date_results = json.loads(run_cli(database, "search", *filters, "--json"))
        assert {int(record["id"]) for record in tag_date_results} == {
            start_id,
            match_id,
            missing_tag_id,
            end_id,
        }, tag_date_results

        combined = json.loads(
            run_cli(
                database,
                "search",
                QUERY,
                "--tag",
                TAG,
                "--tag",
                SECOND_TAG,
                "--after",
                AFTER,
                "--before",
                BEFORE,
                "--json",
            )
        )
        assert [int(record["id"]) for record in combined] == [match_id], combined
        output = run_cli(
            database,
            "search",
            QUERY,
            "--tag",
            TAG,
            "--tag",
            SECOND_TAG,
            "--after",
            AFTER,
            "--before",
            BEFORE,
        )
        assert "标题：组合筛选命中" in output and QUERY in output, output
        assert f"正文包含 {QUERY}。" in output, output

        no_match = run_cli(database, "search", "无匹配词", *filters)
        assert "没有找到符合所选标签及其他搜索条件的记忆。" in no_match, no_match

    assert not Path(directory).exists(), "临时数据库目录未清理"


if __name__ == "__main__":
    run_smoke()
    print("记忆标签与日期筛选冒烟验证通过。")
