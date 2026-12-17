#!/usr/bin/env python3
"""通过真实 CLI 验证标签维护、查询、列表和跨进程持久化。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

QUERY = "memorytaggroupsmoketoken"
PROJECT_TAG = "项目计划"
PLANNING_TAG = "路线图"
REMOVED_TAG = "临时标签"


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
    with TemporaryDirectory(prefix="memory-hub-tag-groups-") as directory:
        database = Path(directory) / "memories.sqlite3"
        assert run_json(database, "tag", "list") == []
        assert run_cli(database, "tag", "list").strip() == "当前没有使用的标签。"
        content = f"{QUERY}：项目阶段记录了交付范围和下一步路线。"
        created = run_json(
            database,
            "add",
            content,
            "--title",
            "项目阶段记录",
            "--tag",
            PROJECT_TAG,
            "--tag",
            REMOVED_TAG,
        )
        assert isinstance(created, dict), created
        memory_id = str(created["id"])

        added = run_json(database, "tag", "add", memory_id, PLANNING_TAG)
        assert isinstance(added, dict) and PLANNING_TAG in added["tags"], added
        removed = run_json(database, "tag", "remove", memory_id, REMOVED_TAG)
        assert isinstance(removed, dict) and REMOVED_TAG not in removed["tags"], removed

        persisted = run_json(database, "show", memory_id)
        assert isinstance(persisted, dict), persisted
        assert persisted["content"] == content, persisted
        assert set(persisted["tags"]) == {PROJECT_TAG, PLANNING_TAG}, persisted

        results = run_json(database, "search", "--tag", PROJECT_TAG)
        assert isinstance(results, list) and len(results) == 1, results
        assert results[0]["id"] == int(memory_id), results
        assert results[0]["content"] == content, results
        assert set(results[0]["tags"]) == {PROJECT_TAG, PLANNING_TAG}, results
        assert run_json(database, "search", "--tag", REMOVED_TAG) == []

        listed = run_json(database, "tag", "list")
        assert isinstance(listed, list) and set(listed) == {PROJECT_TAG, PLANNING_TAG}, listed
        rendered = run_cli(database, "tag", "list")
        assert PROJECT_TAG in rendered and PLANNING_TAG in rendered, rendered
        assert REMOVED_TAG not in rendered, rendered

        search_text = run_cli(database, "search", "--tag", PROJECT_TAG)
        assert QUERY in search_text and "标签：" in search_text, search_text

    print("记忆标签分组冒烟验证通过：真实 CLI 的标签增删、查询、列表及跨进程持久化均正常。")


if __name__ == "__main__":
    run_smoke()
