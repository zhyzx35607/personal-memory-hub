#!/usr/bin/env python3
"""通过真实 CLI 验证记忆标签管理、筛选和旧数据库兼容性。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

QUERY = "memorytagfiltersmoketoken"
TAG = "smoke-project-planning"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if value
    )
    environment["PYTHONUTF8"] = "1"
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


def run_json(database: Path, *arguments: str) -> object:
    return json.loads(run_cli(database, *arguments, "--json"))


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-hub-tag-filter-") as directory:
        database = Path(directory) / "memories.sqlite3"
        with sqlite3.connect(database) as connection:
            connection.execute(
                """CREATE TABLE notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (
                    "旧版项目记忆",
                    f"这是一条升级前的旧记录，包含 {QUERY}。",
                    "2025-05-10T09:00:00+00:00",
                    "2025-05-10T09:00:00+00:00",
                ),
            )

        legacy_before_tagging = run_json(database, "show", "1")
        assert isinstance(legacy_before_tagging, dict), legacy_before_tagging
        assert legacy_before_tagging["content"].find(QUERY) >= 0, legacy_before_tagging
        assert legacy_before_tagging["tags"] == [], legacy_before_tagging
        legacy_results = run_json(database, "search", QUERY)
        assert isinstance(legacy_results, list) and len(legacy_results) == 1, legacy_results
        assert legacy_results[0]["id"] == 1 and legacy_results[0]["tags"] == [], legacy_results
        legacy_rendered = run_cli(database, "search", QUERY)
        assert "旧版项目记忆" in legacy_rendered and "标签：无" in legacy_rendered, legacy_rendered

        created = run_json(
            database,
            "add",
            f"新项目记忆包含 {QUERY}，用于核对标签筛选。",
            "--title",
            "新项目记忆",
            "--tag",
            "临时标签",
        )
        assert isinstance(created, dict), created
        new_id = int(created["id"])
        assert created["tags"] == ["临时标签"], created

        updated = run_json(database, "tag", "add", str(new_id), TAG)
        assert isinstance(updated, dict) and set(updated["tags"]) == {"临时标签", TAG}, updated
        adjusted = run_json(database, "tag", "remove", str(new_id), "临时标签")
        assert isinstance(adjusted, dict) and adjusted["tags"] == [TAG], adjusted

        legacy_tagged = run_json(database, "tag", "add", "1", TAG)
        assert isinstance(legacy_tagged, dict) and legacy_tagged["tags"] == [TAG], legacy_tagged

        results = run_json(database, "search", QUERY, "--tag", TAG)
        assert isinstance(results, list), results
        assert {int(record["id"]) for record in results} == {1, new_id}, results
        assert all(TAG in record["tags"] for record in results), results

        rendered = run_cli(database, "search", QUERY, "--tag", TAG)
        assert "标签：" + TAG in rendered, rendered
        assert "旧版项目记忆" in rendered and "新项目记忆" in rendered, rendered

        details = run_cli(database, "show", str(new_id))
        assert "标签：" + TAG in details, details
        assert f"新项目记忆包含 {QUERY}" in details, details

    print("记忆标签筛选冒烟验证通过：真实 CLI 写入、调整、筛选、详情及无标签旧记录兼容均正常。")


if __name__ == "__main__":
    run_smoke()
