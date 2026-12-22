from __future__ import annotations

import sqlite3
from pathlib import Path

from memory_hub.export import export_memories, render_markdown
from memory_hub.store import MemoryStore


def _memory_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        note_tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            ).fetchall()
        )
    return notes, note_tags


def test_multi_tag_markdown_export_is_read_only_and_includes_full_memories(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tagged-export.sqlite3"
    store = MemoryStore(database)
    matching = store.add(
        "First paragraph.\nSecond paragraph with the complete memory body.",
        title="Planning and research",
        tags=["planning", "research"],
        created_at="2026-04-05T12:30:00+00:00",
    )
    store.add("Only one requested tag.", title="Planning only", tags=["planning"])
    store.add("The other requested tag.", title="Research only", tags=["research"])
    before_export = _memory_snapshot(database)

    records = export_memories(
        store,
        tags=["Planning", "research"],
        limit=None,
    )
    markdown = render_markdown(records)

    assert [record["id"] for record in records] == [matching["id"]]
    assert records[0]["content"] == matching["content"]
    assert records[0]["tags"] == ["planning", "research"]
    assert matching["content"] in markdown
    assert "**Tags:** planning, research" in markdown
    assert "Planning only" not in markdown
    assert "Research only" not in markdown
    assert _memory_snapshot(database) == before_export


def test_markdown_untagged_placeholder_is_opt_in() -> None:
    records = [{"id": 1, "title": "Untagged", "tags": []}]

    markdown = render_markdown(records)
    shareable_markdown = render_markdown(records, show_untagged_placeholder=True)

    assert "**Tags:**" not in markdown
    assert "- **Tags:** 无标签" in shareable_markdown
