from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def database_snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def test_duplicates_find_reports_empty_results_in_chinese(tmp_path: Path) -> None:
    database = tmp_path / "empty-similar-review.sqlite3"
    result = run_cli(
        database,
        "duplicates",
        "find",
        "unrelated query words",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "没有找到达到相似度阈值的相似记忆。"
    assert not database.exists()


def test_duplicates_find_shows_one_candidate_and_source_fields(tmp_path: Path) -> None:
    database = tmp_path / "one-similar-review.sqlite3"
    store = MemoryStore(database)
    candidate = store.add(
        "The solar battery installation moved to Friday.",
        title="Solar battery installation",
        source_url="https://example.test/solar",
        source_file="/notes/solar-plan.md",
        folder_path="research/solar",
        source_conversation_id="conversation-42",
        source_conversation_branch="main",
    )
    store.add("Blueberry muffins need a little more cinnamon.", title="Baking notes")
    store.close()

    result = run_cli(
        database,
        "duplicates",
        "find",
        "solar battery installation moved Friday",
        "--json",
    )

    assert result.returncode == 0, result.stderr
    candidates = json.loads(result.stdout)
    assert [item["id"] for item in candidates] == [candidate["id"]]
    assert candidates[0]["title"] == "Solar battery installation"
    assert isinstance(candidates[0]["score"], (int, float))
    assert candidates[0]["created_at"] == candidate["created_at"]
    assert candidates[0]["source_url"] == "https://example.test/solar"
    assert candidates[0]["source_file"] == "/notes/solar-plan.md"
    assert candidates[0]["folder_path"] == "research/solar"
    assert candidates[0]["source_conversation_id"] == "conversation-42"
    assert candidates[0]["source_conversation_branch"] == "main"

    text_result = run_cli(
        database,
        "duplicates",
        "find",
        "solar battery installation moved Friday",
    )
    assert text_result.returncode == 0, text_result.stderr
    assert f"记忆 #{candidate['id']}" in text_result.stdout
    assert "标题：Solar battery installation" in text_result.stdout
    assert "相似度：" in text_result.stdout
    assert f"创建时间：{candidate['created_at']}" in text_result.stdout
    assert "来源网址：https://example.test/solar" in text_result.stdout
    assert "来源文件：/notes/solar-plan.md" in text_result.stdout
    assert "来源文件夹：research/solar" in text_result.stdout
    assert "来源对话：conversation-42" in text_result.stdout
    assert "来源对话分支：main" in text_result.stdout


def test_duplicates_find_limits_multiple_candidates_without_mutating_database(
    tmp_path: Path,
) -> None:
    database = tmp_path / "multiple-similar-review.sqlite3"
    store = MemoryStore(database)
    first = store.add(
        "The solar battery installation moved to Friday.",
        title="Solar battery installation",
    )
    second = store.add(
        "The solar battery installation is planned for Friday.",
        title="Friday solar installation",
    )
    store.add("Blueberry muffins need a little more cinnamon.", title="Baking notes")
    store.close()
    before = database_snapshot(database)

    result = run_cli(
        database,
        "duplicates",
        "find",
        "solar battery installation moved Friday",
        "--limit",
        "1",
        "--json",
    )

    assert result.returncode == 0, result.stderr
    candidates = json.loads(result.stdout)
    assert len(candidates) == 1
    assert candidates[0]["id"] in {first["id"], second["id"]}
    assert database_snapshot(database) == before

    all_candidates = run_cli(
        database,
        "duplicates",
        "find",
        "solar battery installation moved Friday",
        "--json",
    )
    assert all_candidates.returncode == 0, all_candidates.stderr
    assert {item["id"] for item in json.loads(all_candidates.stdout)} == {
        first["id"],
        second["id"],
    }
