#!/usr/bin/env python3
"""通过真实 CLI 验证记忆归档、搜索可见性和恢复。"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

KEYWORD = "memoryarchiverestoresmoketoken"
TAG = "smoke-archive-restore"
AFTER = "2025-03-10"
BEFORE = "2025-03-20"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if value
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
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
    output = result.stdout.strip()
    if output:
        print(output)
    return result.stdout


def run_json(database: Path, *arguments: str) -> object:
    return json.loads(run_cli(database, *arguments, "--json"))


def add_memory(
    database: Path,
    title: str,
    content: str,
    created_at: str,
    *tags: str,
) -> dict[str, object]:
    arguments = ["add", content, "--title", title, "--created-at", created_at]
    for tag in tags:
        arguments.extend(("--tag", tag))
    record = run_json(database, *arguments)
    assert isinstance(record, dict) and "id" in record, record
    return record


def records_from_json(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        records = [value] if "id" in value else []
        for nested in value.values():
            records.extend(records_from_json(nested))
        return records
    if isinstance(value, list):
        return [record for item in value for record in records_from_json(item)]
    return []


def record_ids(value: object) -> set[int]:
    return {int(record["id"]) for record in records_from_json(value)}


def comparable_data(record: dict[str, object]) -> dict[str, object]:
    return {
        key: record[key]
        for key in ("id", "title", "content", "tags", "created_at")
    }


def database_snapshot(database: Path) -> dict[str, list[tuple[object, ...]]]:
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
        columns = [
            row[1]
            for row in connection.execute("PRAGMA table_info(notes)")
            if row[1] != "archived_at"
        ]
        snapshot = {
            "notes": connection.execute(
                f"SELECT {', '.join(columns)} FROM notes ORDER BY id"
            ).fetchall()
        }
        for table in ("tags", "note_tags", "bookmark_folders", "knowledge_links"):
            snapshot[table] = connection.execute(
                f"SELECT * FROM {table} ORDER BY rowid"
            ).fetchall()
        snapshot["notes_fts"] = connection.execute(
            "SELECT rowid, * FROM notes_fts ORDER BY rowid"
        ).fetchall()
        return snapshot


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-hub-archive-") as directory:
        database = Path(directory) / "memories.sqlite3"
        first = add_memory(
            database,
            "归档目标一",
            f"包含 {KEYWORD} 的第一条目标记忆。",
            "2025-03-12T10:00:00+00:00",
            TAG,
        )
        second = add_memory(
            database,
            "归档目标二",
            f"包含 {KEYWORD} 的第二条目标记忆。",
            "2025-03-18T16:30:00+00:00",
            TAG,
        )
        target_ids = {int(first["id"]), int(second["id"])}

        add_memory(
            database,
            "关键词匹配但标签不符",
            f"包含 {KEYWORD}，但不应因标签筛选而归档。",
            "2025-03-14T12:00:00+00:00",
            "smoke-other-tag",
        )
        add_memory(
            database,
            "关键词和标签匹配但日期过早",
            f"包含 {KEYWORD}，但不应因日期筛选而归档。",
            "2025-03-09T12:00:00+00:00",
            TAG,
        )
        add_memory(
            database,
            "标签和日期匹配但无关键词",
            "不包含搜索词，因此不应被归档。",
            "2025-03-15T12:00:00+00:00",
            TAG,
        )

        original_data: dict[int, dict[str, object]] = {}
        for memory_id in sorted(target_ids):
            shown = run_json(database, "show", str(memory_id))
            assert isinstance(shown, dict), shown
            original_data[memory_id] = comparable_data(shown)

        original_snapshot = database_snapshot(database)
        assert len(original_snapshot["notes"]) == 5, original_snapshot
        assert len(original_snapshot["tags"]) == 2, original_snapshot
        assert len(original_snapshot["note_tags"]) == 5, original_snapshot

        archive_arguments = (
            "archive",
            "--keyword",
            KEYWORD,
            "--tag",
            TAG,
            "--after",
            AFTER,
            "--before",
            BEFORE,
        )
        archived_result = run_json(database, *archive_arguments)
        assert isinstance(archived_result, dict), archived_result
        assert archived_result["count"] == len(target_ids), archived_result
        assert len(archived_result["records"]) == len(target_ids), archived_result
        assert record_ids(archived_result) == target_ids, archived_result
        assert all(record["archived_at"] for record in archived_result["records"]), (
            archived_result
        )
        assert database_snapshot(database) == original_snapshot, "归档改变了原始字段或关联数据"

        repeated_archive = run_json(database, *archive_arguments)
        assert repeated_archive == {"count": 0, "records": []}, repeated_archive
        assert database_snapshot(database) == original_snapshot, "重复归档改变了原始字段或关联数据"

        archived_listing = run_json(database, "archived")
        assert record_ids(archived_listing) == target_ids, archived_listing

        ordinary_search = run_json(database, "search", KEYWORD)
        ordinary_ids = record_ids(ordinary_search)
        assert not (ordinary_ids & target_ids), ordinary_search

        archived_search = run_json(
            database, "search", KEYWORD, "--archive-status", "archived"
        )
        assert record_ids(archived_search) == target_ids, archived_search

        restore_arguments = ("restore", *(str(memory_id) for memory_id in sorted(target_ids)))
        restored_result = run_json(database, *restore_arguments)
        assert isinstance(restored_result, dict), restored_result
        assert restored_result["count"] == len(target_ids), restored_result
        assert len(restored_result["records"]) == len(target_ids), restored_result
        assert record_ids(restored_result) == target_ids, restored_result
        assert all(record["archived_at"] is None for record in restored_result["records"]), (
            restored_result
        )
        assert database_snapshot(database) == original_snapshot, "恢复改变了原始字段或关联数据"

        repeated_restore = run_json(database, *restore_arguments)
        assert repeated_restore == {"count": 0, "records": []}, repeated_restore
        assert database_snapshot(database) == original_snapshot, "重复恢复改变了原始字段或关联数据"

        restored_listing = run_json(database, "archived")
        assert restored_listing == {"count": 0, "records": []}, restored_listing
        restored_search = run_json(database, "search", KEYWORD)
        restored_records = {
            int(record["id"]): record for record in records_from_json(restored_search)
        }
        assert target_ids <= restored_records.keys(), restored_search

        for memory_id in sorted(target_ids):
            shown = run_json(database, "show", str(memory_id))
            assert isinstance(shown, dict), shown
            assert comparable_data(shown) == original_data[memory_id], shown
            assert comparable_data(restored_records[memory_id]) == original_data[memory_id], (
                restored_records[memory_id]
            )

    print("归档与恢复冒烟验证通过：筛选、隐藏、归档检索、幂等及全部原始字段和关联数据均正常。")


if __name__ == "__main__":
    run_smoke()
