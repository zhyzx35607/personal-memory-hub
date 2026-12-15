from __future__ import annotations

import pytest

from memory_hub.context_cards import build_context_card, render_context_card
from memory_hub.store import MemoryStore


def test_build_context_card_keeps_explicit_order_ids_and_original_timestamps() -> None:
    store = MemoryStore(":memory:")
    first = store.add(
        "First memory body.",
        title="First memory",
        tags=["Planning"],
        created_at="2024-06-15T10:20:30.123456+08:00",
    )
    unselected = store.add("This memory was not selected.", title="Unselected")
    second = store.add(
        "Second memory body.",
        title="Second memory",
        created_at="2021-02-03T04:05:06-07:00",
    )

    markdown = build_context_card(store, [second["id"], first["id"], second["id"]])

    assert markdown.index("## Second memory") < markdown.index("## First memory")
    assert markdown.count(f"**记忆编号：** #{second['id']}") == 1
    assert f"**记忆编号：** #{first['id']}" in markdown
    assert "**记录时间：**" in markdown
    assert "**标签：** planning" in markdown
    assert second["created_at"] in markdown
    assert first["created_at"] in markdown
    assert "planning" in markdown
    assert "First memory body." in markdown
    assert "Second memory body." in markdown
    assert "This memory was not selected." not in markdown
    assert f"#{unselected['id']}" not in markdown
    store.close()


def test_build_context_card_rejects_empty_or_missing_selection() -> None:
    store = MemoryStore(":memory:")

    with pytest.raises(ValueError, match="至少选择一条记忆"):
        build_context_card(store, [])
    with pytest.raises(ValueError, match="找不到记忆：10, 11"):
        build_context_card(store, [10, 11])

    store.close()


def test_render_context_card_ignores_mapping_collection_values() -> None:
    markdown = render_context_card(
        [
            {
                "id": 42,
                "title": "Selected memory",
                "tags": {"private_tag_key": "private_tag_value"},
                "people": {"private_person_key": "private_person_value"},
                "projects": {"private_project_key": "private_project_value"},
                "content": "Selected content.",
            }
        ]
    )

    assert "private_tag_key" not in markdown
    assert "private_tag_value" not in markdown
    assert "private_person_key" not in markdown
    assert "private_person_value" not in markdown
    assert "private_project_key" not in markdown
    assert "private_project_value" not in markdown
    assert "Selected content." in markdown


def test_render_context_card_uses_chinese_fallback_for_untitled_memory() -> None:
    markdown = render_context_card([{"id": 42, "content": "Selected content."}])

    assert "## 记忆 \\#42" in markdown


def test_render_context_card_omits_unrelated_store_extensions() -> None:
    markdown = render_context_card(
        [
            {
                "id": 42,
                "title": "Selected memory",
                "source_file": "/notes/selected.md",
                "content": "Selected content.",
                "bookmark_folder": "private-bookmark-folder",
                "bookmark_titles": ["private-bookmark-title"],
                "bookmark_note": "private-bookmark-note",
                "conversation_messages": [{"text": "private-conversation-message"}],
                "linked_context": ["private-linked-context"],
                "merged_sources": [{"source": "private-merged-source"}],
                "folder_paths": ["private-folder-path"],
                "record_type": "private-record-type",
            }
        ]
    )

    assert "Selected memory" in markdown
    assert r"/notes/selected\.md" in markdown
    assert "Selected content." in markdown
    assert "private-bookmark-folder" not in markdown
    assert "private-bookmark-title" not in markdown
    assert "private-bookmark-note" not in markdown
    assert "private-conversation-message" not in markdown
    assert "private-linked-context" not in markdown
    assert "private-merged-source" not in markdown
    assert "private-folder-path" not in markdown
    assert "private-record-type" not in markdown
