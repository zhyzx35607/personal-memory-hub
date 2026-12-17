"""Focused checks for adding, removing, and filtering memory tags."""

from __future__ import annotations

from pathlib import Path

from memory_hub.store import MemoryStore


def test_add_tags_merges_existing_tags_without_duplicates(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "tagged-organization-add.sqlite3")
    record = store.add("Organize a project note", tags=["planning", "research"])

    updated = store.add_tags(record["id"], ["research", "urgent", "urgent"])

    assert updated is not None
    assert updated["id"] == record["id"]
    assert updated["tags"] == ["planning", "research", "urgent"]
    assert store.add_tags("missing", ["urgent"]) is None


def test_remove_tags_removes_only_selected_tags(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "tagged-organization-remove.sqlite3")
    record = store.add("Organize a project note", tags=["planning", "research", "urgent"])

    updated = store.remove_tags(record["id"], ["research", "not-present"])

    assert updated is not None
    assert updated["id"] == record["id"]
    assert updated["tags"] == ["planning", "urgent"]
    assert store.remove_tags("missing", ["research"]) is None


def test_list_tags_returns_only_tags_still_used_by_memories(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "tagged-organization-list.sqlite3")
    assert store.list_tags() == []

    first = store.add("A project note", tags=["urgent"])
    second = store.add("Another note", tags=["research", "planning"])

    assert store.list_tags() == ["planning", "research", "urgent"]

    store.add_tags(first["id"], ["research", "planning"])
    assert store.list_tags() == ["planning", "research", "urgent"]

    store.remove_tags(first["id"], ["urgent", "planning", "research"])
    assert store.list_tags() == ["planning", "research"]

    store.delete(second["id"])
    assert store.list_tags() == []


def test_search_filters_by_all_requested_tags_and_returns_tags(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "tagged-organization-filter.sqlite3")
    matching = store.add("A note for planning and research", tags=["planning", "research"])
    store.add("A planning-only note", tags=["planning"])
    store.add("A research-only note", tags=["research"])

    results = store.search(tags=["planning", "research"])

    assert [result["id"] for result in results] == [matching["id"]]
    assert results[0]["tags"] == ["planning", "research"]
