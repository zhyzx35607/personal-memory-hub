from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
TAG_FILTER = ("--tag", "旅行", "--tag", "阅读")
TAG_CONDITION = "筛选条件：记忆须同时包含全部标签：「旅行」、「阅读」"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def database_dump(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(connection.iterdump())


def test_multi_tag_cli_exports_more_than_500_records_and_preserves_metadata(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tagged-export.sqlite3"
    markdown_destination = tmp_path / "tagged-export.md"
    json_destination = tmp_path / "tagged-export.json"
    store = MemoryStore(database)

    matching_inputs: list[dict[str, object]] = []
    for index in range(503):
        item: dict[str, object] = {
            "content": f"双标签完整正文 {index:03d}。保留段落内容。",
            "title": f"双标签记录 {index:03d}",
            "tags": ["旅行", "阅读"],
            "created_at": f"2026-06-15T10:{index // 60:02d}:{index % 60:02d}+00:00",
        }
        if index == 0:
            item.update(
                {
                    "source_url": "https://example.test/travel?date=2026-06-15",
                    "source_file": "旅行计划.md",
                    "source_conversation_id": "会话-42",
                    "source_conversation_branch": "分支-2",
                }
            )
        matching_inputs.append(item)

    matching_records = store.add_many(matching_inputs)
    store.add("只有旅行标签的对照记录。", title="仅旅行", tags=["旅行"])
    store.add("只有阅读标签的对照记录。", title="仅阅读", tags=["阅读"])
    store.close()

    before_dump = database_dump(database)
    before_bytes = database.read_bytes()

    markdown_export = run_cli(
        database,
        "export",
        *TAG_FILTER,
        "--format",
        "markdown",
        "--out",
        str(markdown_destination),
    )

    assert markdown_export.returncode == 0, markdown_export.stderr
    assert markdown_export.stderr == ""
    assert TAG_CONDITION in markdown_export.stdout
    assert "已导出 503 条记忆" in markdown_export.stdout
    markdown = markdown_destination.read_text(encoding="utf-8")
    assert markdown.count("\n## 双标签记录 ") == 503
    assert "## 双标签记录 000" in markdown
    assert "## 双标签记录 502" in markdown
    assert "## 仅旅行" not in markdown
    assert "## 仅阅读" not in markdown
    assert "双标签完整正文 000。保留段落内容。" in markdown
    assert "- **Tags:** 旅行, 阅读" in markdown
    assert r"https://example\.test/travel?date=2026\-06\-15" in markdown
    assert "旅行计划\\.md" in markdown
    assert "会话\\-42" in markdown
    assert "分支\\-2" in markdown
    assert r"2026\-06\-15T10:00:00\+00:00" in markdown

    json_export = run_cli(
        database,
        "export",
        *TAG_FILTER,
        "--format",
        "json",
        "--out",
        str(json_destination),
    )

    assert json_export.returncode == 0, json_export.stderr
    assert json_export.stderr == ""
    assert TAG_CONDITION in json_export.stdout
    assert "已导出 503 条记忆" in json_export.stdout
    json_records = json.loads(json_destination.read_text(encoding="utf-8"))
    assert len(json_records) == 503
    assert {record["id"] for record in json_records} == {
        record["id"] for record in matching_records
    }
    sourced_record = next(
        record for record in json_records if record["id"] == matching_records[0]["id"]
    )
    assert sourced_record == {
        "id": matching_records[0]["id"],
        "title": "双标签记录 000",
        "content": "双标签完整正文 000。保留段落内容。",
        "tags": ["旅行", "阅读"],
        "source": "https://example.test/travel?date=2026-06-15",
        "source_url": "https://example.test/travel?date=2026-06-15",
        "source_file": "旅行计划.md",
        "source_conversation_id": "会话-42",
        "source_conversation_branch": "分支-2",
        "created_at": "2026-06-15T10:00:00+00:00",
    }
    missing_source_record = next(
        record for record in json_records if record["id"] == matching_records[1]["id"]
    )
    assert missing_source_record["source"] is None
    assert missing_source_record["source_url"] is None
    assert missing_source_record["source_file"] is None
    assert missing_source_record["source_conversation_id"] is None
    assert missing_source_record["source_conversation_branch"] is None
    missing_source_section = markdown.split("## 双标签记录 001", maxsplit=1)[1].split(
        "\n## ", maxsplit=1
    )[0]
    assert "- **Source:** 未记录" in missing_source_section
    assert "https://" not in missing_source_section
    last_record = next(
        record for record in json_records if record["id"] == matching_records[502]["id"]
    )
    assert last_record["title"] == "双标签记录 502"
    assert last_record["content"] == "双标签完整正文 502。保留段落内容。"
    assert last_record["created_at"] == "2026-06-15T10:08:22+00:00"

    assert database_dump(database) == before_dump
    assert database.read_bytes() == before_bytes


def test_multi_tag_cli_reports_empty_markdown_and_keeps_json_machine_readable(
    tmp_path: Path,
) -> None:
    database = tmp_path / "empty-tagged-export.sqlite3"
    markdown_destination = tmp_path / "empty-tagged-export.md"
    json_destination = tmp_path / "empty-tagged-export.json"
    store = MemoryStore(database)
    store.add("只有旅行标签。", tags=["旅行"])
    store.add("只有阅读标签。", tags=["阅读"])
    store.close()
    before_dump = database_dump(database)
    before_bytes = database.read_bytes()

    markdown_export = run_cli(
        database,
        "export",
        *TAG_FILTER,
        "--format",
        "markdown",
        "--out",
        str(markdown_destination),
    )

    assert markdown_export.returncode == 0, markdown_export.stderr
    assert TAG_CONDITION in markdown_export.stdout
    assert "已导出 0 条记忆" in markdown_export.stdout
    assert "没有找到符合条件的记忆。" in markdown_export.stderr
    assert "未找到符合条件的记忆。" in markdown_destination.read_text(encoding="utf-8")

    json_stdout_export = run_cli(
        database,
        "export",
        *TAG_FILTER,
        "--format",
        "json",
    )

    assert json_stdout_export.returncode == 0, json_stdout_export.stderr
    assert json.loads(json_stdout_export.stdout) == []
    assert TAG_CONDITION not in json_stdout_export.stdout
    assert "没有找到符合条件的记忆。" in json_stdout_export.stderr

    empty_json_file_export = run_cli(
        database,
        "export",
        *TAG_FILTER,
        "--format",
        "json",
        "--out",
        str(json_destination),
    )

    assert empty_json_file_export.returncode == 0, empty_json_file_export.stderr
    assert "没有找到符合条件的记忆。" in empty_json_file_export.stderr
    assert not json_destination.exists()
    assert database_dump(database) == before_dump
    assert database.read_bytes() == before_bytes


def test_cli_without_tag_keeps_json_stdout_parseable_and_reports_scope(
    tmp_path: Path,
) -> None:
    database = tmp_path / "untagged-export.sqlite3"
    store = MemoryStore(database)
    store.add("This note is included without a tag filter.", title="Included")
    store.close()
    before_dump = database_dump(database)
    before_bytes = database.read_bytes()

    exported = run_cli(database, "export", "--format", "json")

    assert exported.returncode == 0, exported.stderr
    records = json.loads(exported.stdout)
    assert [record["title"] for record in records] == ["Included"]
    assert "未指定标签，导出符合其他筛选条件的记忆。" in exported.stderr
    assert database_dump(database) == before_dump
    assert database.read_bytes() == before_bytes


def test_cli_rejects_empty_and_whitespace_only_tags(tmp_path: Path) -> None:
    database = tmp_path / "invalid-tagged-export.sqlite3"
    store = MemoryStore(database)
    store.add("保留在数据库中的记忆。", tags=["旅行"])
    store.close()
    before_dump = database_dump(database)
    before_bytes = database.read_bytes()

    for invalid_tag in ("", "   ", "\t", "\n"):
        exported = run_cli(
            database,
            "export",
            "--tag",
            invalid_tag,
            "--format",
            "json",
        )

        assert exported.returncode == 2
        assert "--tag 不能为空" in exported.stderr
        assert exported.stdout == ""
        assert database_dump(database) == before_dump
        assert database.read_bytes() == before_bytes
