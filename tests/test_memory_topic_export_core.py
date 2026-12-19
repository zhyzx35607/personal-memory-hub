from __future__ import annotations

import json
import sqlite3

import pytest

from memory_hub.store import MemoryStore
from memory_hub.topic_export import (
    export_topic_memories,
    render_topic_json,
    render_topic_markdown,
)


def _snapshot(database: str) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def test_export_topic_memories_uses_exact_tag_and_includes_version_metadata(tmp_path) -> None:
    database = tmp_path / "topic-export.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "The original project release plan.",
        title="Project release",
        tags=["Project"],
        source_url="https://example.test/project",
        created_at="2025-01-01T00:00:00+00:00",
    )
    corrected = store.create_correction(original["id"], "The corrected project release plan.")
    assert corrected is not None
    store.add("This mentions project in the body, but has another tag.", tags=["projects"])
    store.add("This note is not about the project.", tags=["Other"])

    records = export_topic_memories(store, "  project  ")

    assert len(records) == 1
    assert records[0]["id"] == corrected["id"]
    assert records[0]["content"] == "The corrected project release plan."
    assert records[0]["tags"] == ["project"]
    assert records[0]["supersedes_id"] == original["id"]
    assert records[0]["is_current"] is True
    assert records[0]["created_at"] == corrected["created_at"]
    assert records[0]["updated_at"] == corrected["updated_at"]
    store.close()


def test_export_topic_memories_can_include_full_history(tmp_path) -> None:
    database = tmp_path / "topic-export-history.sqlite3"
    store = MemoryStore(database)
    original = store.add("The original project release plan.", tags=["Project"])
    corrected = store.create_correction(original["id"], "The corrected project release plan.")
    assert corrected is not None

    records = export_topic_memories(store, "project", include_history=True)

    by_id = {record["id"]: record for record in records}
    assert set(by_id) == {original["id"], corrected["id"]}
    assert by_id[original["id"]]["is_current"] is False
    assert by_id[corrected["id"]]["is_current"] is True
    assert by_id[original["id"]]["content"] == "The original project release plan."
    store.close()


def test_topic_renderers_preserve_content_and_metadata() -> None:
    record = {
        "id": 15,
        "title": "Release checklist",
        "content": "Keep the exact **original** text.\nSecond line.",
        "tags": ["project", "release"],
        "source_url": "https://example.test/checklist",
        "source_file": None,
        "source_conversation_id": None,
        "source_conversation_branch": None,
        "created_at": "2025-01-01T00:00:00+00:00",
        "updated_at": "2025-01-02T00:00:00+00:00",
        "supersedes_id": 12,
        "is_current": True,
    }

    decoded = json.loads(render_topic_json([record]))
    markdown = render_topic_markdown("project", [record])

    assert decoded == [record]
    assert "Release checklist" in markdown
    assert record["content"] in markdown
    assert "**ID:** 15" in markdown
    assert "记录时间：" in markdown and record["created_at"] in markdown
    assert "更新时间：" in markdown and record["updated_at"] in markdown
    assert "更正自：** 12" in markdown
    assert "状态：** 当前版本" in markdown
    assert "project, release" in markdown
    assert record["source_url"] in markdown


def test_topic_export_does_not_modify_database(tmp_path) -> None:
    database = tmp_path / "topic-export-read-only.sqlite3"
    store = MemoryStore(database)
    original = store.add("Initial text", tags=["topic"])
    store.create_correction(original["id"], "Corrected text")
    before = _snapshot(str(database))

    records = export_topic_memories(store, "topic")
    render_topic_markdown("topic", records)
    render_topic_json(records)

    assert _snapshot(str(database)) == before
    store.close()


@pytest.mark.parametrize("topic", ["", "  ", None])
def test_topic_export_rejects_blank_topics(topic) -> None:
    class NeverSearch:
        def search(self, *args, **kwargs):
            raise AssertionError("blank topic must not trigger an unfiltered search")

    with pytest.raises(ValueError, match="主题不能为空"):
        export_topic_memories(NeverSearch(), topic)
