import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.export import export_memories, render_markdown
from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    local_timezone: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    if local_timezone is not None:
        environment["TZ"] = local_timezone
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def memory_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            ).fetchall()
        )
    return notes, tags


def test_export_by_id_writes_markdown_with_source_and_special_characters(
    tmp_path: Path,
) -> None:
    database = tmp_path / "memories.sqlite3"
    destination = tmp_path / "by-id.md"
    record = MemoryStore(database).add(
        '人工智能方案：**加粗**、`代码`、[链接](https://例子.test/?a=1&b="二")，以及\\换行。\n'
        'JSON 字符：{"键": ["值", true]}。',
        title="研究计划 [草稿] | #1",
        tags=["研究", "人工智能"],
        source_url="https://example.com/research?a=1&b=%22two%22",
        created_at="2024-06-15T10:20:30+08:00",
    )

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--format",
        "markdown",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert r"研究计划 \[草稿\] \| \#1" in markdown
    assert record["content"] in markdown
    assert r"https://example\.com/research?a=1&b=%22two%22" in markdown
    assert r"2024\-06\-15T10:20:30\+08:00" in markdown
    assert "研究" in markdown


def test_export_refuses_to_overwrite_database(tmp_path: Path) -> None:
    database = tmp_path / "memories.sqlite3"
    store = MemoryStore(database)
    record = store.add("This database must remain intact.", title="Keep me")
    before_export = memory_snapshot(database)
    store.close()

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(database),
    )

    assert exported.returncode == 2
    assert "不能与 SQLite 数据库相同" in exported.stderr
    assert memory_snapshot(database) == before_export


def test_markdown_file_export_without_filters_or_with_one_tag_exceeds_search_limit(
    tmp_path: Path,
) -> None:
    database = tmp_path / "large-markdown-export.sqlite3"
    store = MemoryStore(database)
    for index in range(501):
        store.add(
            f"Archive memory content {index}",
            title=f"Archive memory {index}",
            tags=["archive"],
        )
    store.close()

    for filters in ((), ("--tag", "archive")):
        destination = tmp_path / f"archive-{len(filters)}.md"
        exported = run_cli(
            database,
            "export",
            *filters,
            "--out",
            str(destination),
        )

        assert exported.returncode == 0, exported.stderr
        assert "已导出 501 条记忆" in exported.stdout
        markdown = destination.read_text(encoding="utf-8")
        assert markdown.count("\n## Archive memory ") == 501
        assert "## Archive memory 500" in markdown


def test_export_markdown_by_multiple_tags_reports_conditions_and_matches_all(
    tmp_path: Path,
) -> None:
    database = tmp_path / "multiple-tag-export.sqlite3"
    destination = tmp_path / "travel-reading.md"
    store = MemoryStore(database)
    included = store.add(
        "A walking route worth reading again.",
        title="River walk",
        tags=["旅行", "阅读"],
    )
    store.add("A trip note without the reading tag.", title="Trip only", tags=["旅行"])
    store.add("A reading note without the travel tag.", title="Reading only", tags=["阅读"])
    before_export = memory_snapshot(database)
    store.close()

    exported = run_cli(
        database,
        "export",
        "--tag",
        "旅行",
        "--tag",
        "阅读",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    assert "筛选条件：记忆须同时包含全部标签：「旅行」、「阅读」" in exported.stdout
    assert f"已导出 1 条记忆到：{destination}" in exported.stdout
    markdown = destination.read_text(encoding="utf-8")
    assert "## River walk" in markdown
    assert included["content"] in markdown
    assert "Trip only" not in markdown
    assert "Reading only" not in markdown
    assert memory_snapshot(database) == before_export


def test_export_markdown_by_multiple_tags_writes_no_match_message(tmp_path: Path) -> None:
    database = tmp_path / "multiple-tag-empty-export.sqlite3"
    destination = tmp_path / "empty-tagged-export.md"
    store = MemoryStore(database)
    store.add("Only one tag is present.", tags=["旅行"])
    store.close()

    exported = run_cli(
        database,
        "export",
        "--tag",
        "旅行",
        "--tag",
        "阅读",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    assert "筛选条件：记忆须同时包含全部标签：「旅行」、「阅读」" in exported.stdout
    assert "已导出 0 条记忆" in exported.stdout
    assert "没有找到符合条件的记忆。" in exported.stderr
    assert "未找到符合条件的记忆。" in destination.read_text(encoding="utf-8")


def test_export_by_id_person_filter_matches_linked_display_names_and_aliases(
    tmp_path: Path,
) -> None:
    database = tmp_path / "linked-person.sqlite3"
    memories = MemoryStore(database)
    record = memories.add("Renewal plan for the next review.", title="Renewal plan")
    people = PeopleStore(database)
    person = people.add("Morgan Chen", display_name="Morgan", aliases=["Mo"])
    people.link_memory(person["id"], record["id"])

    for name in ("Morgan", "Mo"):
        destination = tmp_path / f"export-{name}.md"
        exported = run_cli(
            database,
            "export",
            "--id",
            str(record["id"]),
            "--person",
            name,
            "--out",
            str(destination),
        )

        assert exported.returncode == 0, exported.stderr
        markdown = destination.read_text(encoding="utf-8")
        assert "## Renewal plan" in markdown
        assert record["content"] in markdown

    people.close()
    memories.close()


def test_export_preserves_each_available_source_field(tmp_path: Path) -> None:
    database = tmp_path / "conversation-sources.sqlite3"
    destination = tmp_path / "conversation.md"
    record = MemoryStore(database).add(
        "A useful conversation excerpt.",
        title="Conversation excerpt",
        record_type="conversation",
        source_file="chat-export.json",
        source_conversation_id="conversation-42",
        source_conversation_branch="branch-2",
    )

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "chat\\-export\\.json" in markdown
    assert "conversation\\-42" in markdown
    assert "branch\\-2" in markdown


def test_source_filtered_markdown_export_preserves_source_time_and_body(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "source-filtered-export.sqlite3")
    included = store.add(
        "Review the launch checklist before Friday.",
        title="Launch checklist",
        source_file="Slack-export.md",
        created_at="2025-04-12T09:30:00+00:00",
    )
    store.add(
        "Keep this unrelated note out of the export.",
        title="Other source",
        source_url="https://example.test/other-source",
        created_at="2025-04-13T09:30:00+00:00",
    )

    records = export_memories(store, source="slack")
    markdown = render_markdown(records)

    assert [record["id"] for record in records] == [included["id"]]
    assert "Slack\\-export\\.md" in markdown
    assert r"2025\-04\-12T09:30:00\+00:00" in markdown
    assert included["content"] in markdown
    assert "Keep this unrelated note" not in markdown

    no_matches = render_markdown(export_memories(store, source="missing-source"))
    assert "未找到符合条件的记忆。" in no_matches


def test_filtered_export_json_preserves_records_and_empty_result(tmp_path: Path) -> None:
    database = tmp_path / "memories.sqlite3"
    store = MemoryStore(database)
    included = store.add(
        '人工智能 复盘：标题里的 "引号"、反斜杠 \\ 和 Markdown **标记**。',
        title='复盘 "甲" {版本: 1}',
        tags=["研究", "中文"],
        source_url="https://example.com/人工智能?topic=研究&quote=%22",
        created_at="2024-06-15T10:20:30+08:00",
    )
    store.add(
        "人工智能 复盘但标签不符。",
        tags=["随手记"],
        source_url="https://example.com/wrong-tag",
        created_at="2024-06-15T12:00:00+08:00",
    )
    store.add(
        "人工智能 复盘但日期较晚。",
        tags=["研究"],
        source_url="https://example.com/after-range",
        created_at="2024-07-01T00:00:00+08:00",
    )
    store.add(
        "别的主题复盘。",
        tags=["研究"],
        source_url="https://example.com/wrong-keyword",
        created_at="2024-06-20T00:00:00+08:00",
    )
    markdown_destination = tmp_path / "filtered.md"
    before_export = memory_snapshot(database)

    markdown_export = run_cli(
        database,
        "export",
        "人工智能",
        "--tag",
        "研究",
        "--after",
        "2024-06-01",
        "--before",
        "2024-06-30",
        "--format",
        "markdown",
        "--out",
        str(markdown_destination),
        local_timezone="Asia/Shanghai",
    )

    assert markdown_export.returncode == 0, markdown_export.stderr
    assert markdown_destination.is_file()
    markdown = markdown_destination.read_text(encoding="utf-8")
    assert r'## 复盘 "甲" \{版本: 1\}' in markdown
    assert included["content"] in markdown
    assert r"https://example\.com/人工智能?topic=研究&quote=%22" in markdown
    assert r"2024\-06\-15T10:20:30\+08:00" in markdown
    assert "中文, 研究" in markdown
    assert "标签不符" not in markdown
    assert "日期较晚" not in markdown
    assert "别的主题" not in markdown
    assert memory_snapshot(database) == before_export

    destination = tmp_path / "filtered.json"

    exported = run_cli(
        database,
        "export",
        "人工智能",
        "--tag",
        "研究",
        "--after",
        "2024-06-01",
        "--before",
        "2024-06-30",
        "--format",
        "json",
        "--out",
        str(destination),
        local_timezone="Asia/Shanghai",
    )

    assert exported.returncode == 0, exported.stderr
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert len(payload) == 1
    exported_record = payload[0]
    assert exported_record["id"] == included["id"]
    assert exported_record["title"] == included["title"]
    assert exported_record["content"] == included["content"]
    assert exported_record["tags"] == ["中文", "研究"]
    assert exported_record["source"] == included["source_url"]
    assert exported_record["created_at"] == "2024-06-15T10:20:30+08:00"

    empty_destination = tmp_path / "empty.json"
    empty = run_cli(
        database,
        "export",
        "不存在的关键词",
        "--format",
        "json",
        "--out",
        str(empty_destination),
    )

    assert empty.returncode == 0, empty.stderr
    assert "没有找到符合条件的记忆。" in empty.stderr
    assert not empty_destination.exists()
    assert "已导出 0 条记忆" not in empty.stdout

    existing_destination = tmp_path / "existing-empty.json"
    existing_destination.write_text("保留原文件", encoding="utf-8")
    existing_empty = run_cli(
        database,
        "export",
        "不存在的关键词",
        "--format",
        "json",
        "--out",
        str(existing_destination),
    )

    assert existing_empty.returncode == 0, existing_empty.stderr
    assert "没有找到符合条件的记忆。" in existing_empty.stderr
    assert existing_destination.read_text(encoding="utf-8") == "保留原文件"
    assert memory_snapshot(database) == before_export

    empty_markdown_destination = tmp_path / "empty.md"
    empty_markdown = run_cli(
        database,
        "export",
        "不存在的关键词",
        "--out",
        str(empty_markdown_destination),
    )

    assert empty_markdown.returncode == 0, empty_markdown.stderr
    assert "未找到符合条件的记忆。" in empty_markdown_destination.read_text(encoding="utf-8")


def test_export_ids_keep_order_with_all_filters_beyond_search_limit(tmp_path: Path) -> None:
    database = tmp_path / "filtered-ids.sqlite3"
    store = MemoryStore(database)
    shared_fields = {
        "tags": ["shared"],
        "people": ["Ada Lovelace"],
        "project": "Memory Hub",
        "record_type": "bookmark",
        "folder_path": "Work/Reading/Archive",
    }
    first = store.add(
        "needle archive item", title="Needle archive item", created_at="2020-01-01T00:00:00+00:00",
        **shared_fields,
    )
    second = store.add(
        "needle archive item", title="Needle archive item", created_at="2020-01-02T00:00:00+00:00",
        **shared_fields,
    )
    for index in range(500):
        store.add(
            "needle archive item", title="Needle archive item",
            created_at=f"2024-01-01T00:00:{index % 60:02d}+00:00",
            **shared_fields,
        )

    exported = run_cli(
        database,
        "export",
        "needle archive",
        "--id",
        str(second["id"]),
        str(first["id"]),
        "--tag",
        "shared",
        "--person",
        "Ada Lovelace",
        "--project",
        "Memory Hub",
        "--folder",
        "Work/Reading",
        "--after",
        "2020-01-01",
        "--before",
        "2024-12-31",
        "--format",
        "json",
    )

    assert exported.returncode == 0, exported.stderr
    records = json.loads(exported.stdout)
    assert [record["id"] for record in records] == [second["id"], first["id"]]
