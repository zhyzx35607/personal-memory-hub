from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore
from memory_hub.topic_export import export_topic_memories, render_topic_json, render_topic_markdown

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "personal_memory_hub", "--db", str(database), *arguments],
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


def seed_memories(database: Path) -> tuple[int, int]:
    store = MemoryStore(database)
    original = store.add(
        "项目原定在北门发布。",
        title="项目发布安排",
        tags=["项目"],
        source_url="https://example.test/project-release",
    )
    corrected = store.create_correction(original["id"], "项目已更正为在西门发布。")
    assert corrected is not None
    store.add("不要导出的项目延伸内容。", title="更长标签", tags=["项目延伸"])
    store.add("其他主题的内部备注。", title="其他主题备注", tags=["其他主题"])
    store.close()
    return int(original["id"]), int(corrected["id"])


def test_topic_export_helpers_match_exact_tag_and_render_expected_formats(
    tmp_path: Path,
) -> None:
    database = tmp_path / "memories.sqlite3"
    original_id, corrected_id = seed_memories(database)
    store = MemoryStore(database, read_only=True)
    try:
        records = export_topic_memories(store, "项目")
    finally:
        store.close()

    assert [record["id"] for record in records] == [corrected_id]
    assert original_id not in [record["id"] for record in records]
    assert records[0]["content"] == "项目已更正为在西门发布。"
    markdown = render_topic_markdown("项目", records)
    assert "# 主题记忆导出" in markdown
    assert "项目已更正为在西门发布。" in markdown
    assert "项目延伸内容" not in markdown
    assert json.loads(render_topic_json(records)) == records


def test_topic_export_cli_writes_markdown_and_json_without_modifying_database(
    tmp_path: Path,
) -> None:
    database = tmp_path / "memories.sqlite3"
    _, corrected_id = seed_memories(database)
    before_export = database_snapshot(database)

    markdown_path = tmp_path / "exports" / "project.md"
    markdown_result = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "markdown",
        "--output",
        str(markdown_path),
    )
    assert markdown_result.returncode == 0, markdown_result.stderr
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "项目发布安排" in markdown
    assert "项目已更正为在西门发布。" in markdown
    assert "https://example.test/project-release" in markdown
    assert "项目原定在北门发布。" not in markdown
    assert "其他主题备注" not in markdown

    json_path = tmp_path / "exports" / "project.json"
    json_result = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "json",
        "--output",
        str(json_path),
    )
    assert json_result.returncode == 0, json_result.stderr
    records = json.loads(json_path.read_text(encoding="utf-8"))
    assert [record["id"] for record in records] == [corrected_id]
    assert records[0]["content"] == "项目已更正为在西门发布。"
    assert records[0]["source_url"] == "https://example.test/project-release"
    assert records[0]["created_at"]
    assert records[0]["updated_at"]
    assert records[0]["supersedes_id"] is not None
    assert records[0]["is_current"] is True
    assert database_snapshot(database) == before_export


def test_topic_export_cli_include_history_is_json_only(tmp_path: Path) -> None:
    database = tmp_path / "memories.sqlite3"
    original_id, corrected_id = seed_memories(database)
    json_path = tmp_path / "project-history.json"

    result = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "json",
        "--include-history",
        "--output",
        str(json_path),
    )

    assert result.returncode == 0, result.stderr
    records = json.loads(json_path.read_text(encoding="utf-8"))
    by_id = {record["id"]: record for record in records}
    assert set(by_id) == {original_id, corrected_id}
    assert by_id[original_id]["is_current"] is False
    assert by_id[corrected_id]["is_current"] is True

    markdown_result = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "markdown",
        "--include-history",
        "--output",
        str(tmp_path / "project-history.md"),
    )
    assert markdown_result.returncode == 2
    assert "仅支持 JSON 主题导出" in markdown_result.stderr

    non_topic_result = run_cli(
        database,
        "export",
        "--format",
        "json",
        "--include-history",
        "--output",
        str(tmp_path / "all-history.json"),
    )
    assert non_topic_result.returncode == 2
    assert "仅支持 JSON 主题导出" in non_topic_result.stderr


def test_topic_export_with_no_matches_does_not_create_or_overwrite_output(
    tmp_path: Path,
) -> None:
    database = tmp_path / "memories.sqlite3"
    seed_memories(database)
    missing_output = tmp_path / "not-created" / "unknown.json"

    missing = run_cli(
        database,
        "export",
        "--topic",
        "不存在的主题",
        "--format",
        "json",
        "--output",
        str(missing_output),
    )

    assert missing.returncode != 0
    assert "没有找到匹配的记忆" in missing.stderr
    assert not missing_output.parent.exists()

    existing_output = tmp_path / "existing.json"
    existing_output.write_text("keep this file", encoding="utf-8")
    missing_existing = run_cli(
        database,
        "export",
        "--topic",
        "不存在的主题",
        "--format",
        "json",
        "--output",
        str(existing_output),
    )
    assert missing_existing.returncode != 0
    assert existing_output.read_text(encoding="utf-8") == "keep this file"


def test_topic_export_refuses_database_destination_and_invalid_modes(tmp_path: Path) -> None:
    database = tmp_path / "memories.sqlite3"
    seed_memories(database)
    before_export = database_snapshot(database)

    database_target = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "json",
        "--output",
        str(database),
    )
    assert database_target.returncode == 2
    assert "不能与 SQLite 数据库相同" in database_target.stderr
    assert database_snapshot(database) == before_export

    missing_path = run_cli(database, "export", "--topic", "项目")
    assert missing_path.returncode == 2
    assert "需要同时指定 --out 或 --output" in missing_path.stderr

    unsupported_format = run_cli(
        database,
        "export",
        "--topic",
        "项目",
        "--format",
        "csv",
        "--output",
        str(tmp_path / "project.csv"),
    )
    assert unsupported_format.returncode == 2
    assert "仅支持 Markdown 或 JSON" in unsupported_format.stderr
