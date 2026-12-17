"""Focused persistence tests for the memory review queue."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from memory_hub.store import MemoryStore


def test_review_marker_migrates_legacy_notes_as_pending(tmp_path: Path) -> None:
    database = tmp_path / "legacy-review.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("Legacy", "Existing content", "2024-01-01T00:00:00+00:00", "2024-01-01T00:00:00+00:00"),
        )

    store = MemoryStore(database)

    pending = store.list_unreviewed_memories()
    assert len(pending) == 1
    assert pending[0]["id"] == 1
    assert pending[0]["content"] == "Existing content"
    assert pending[0]["reviewed_at"] is None


def test_review_queue_lists_pending_records_with_tags_and_optional_limit(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "review-queue.sqlite3")
    first = store.add("First pending", tags=["queue", "important"])
    second = store.add("Second pending", tags="queue")
    third = store.add("Third pending")

    assert first["reviewed_at"] is None
    assert [item["id"] for item in store.list_unreviewed_memories(limit=2)] == [
        first["id"], second["id"]
    ]
    assert [item["id"] for item in store.list_unreviewed_memories()] == [
        first["id"], second["id"], third["id"]
    ]
    assert store.list_unreviewed_memories(limit=0) == []
    assert store.list_unreviewed_memories()[0]["tags"] == ["important", "queue"]


def test_mark_reviewed_returns_record_and_removes_it_from_queue(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "review-mark.sqlite3")
    record = store.add("Review me", tags="ready")

    reviewed = store.mark_memory_reviewed(record["id"])

    assert reviewed is not None
    assert reviewed["id"] == record["id"]
    assert reviewed["content"] == record["content"]
    assert reviewed["tags"] == ["ready"]
    assert reviewed["reviewed_at"]
    assert store.list_unreviewed_memories() == []
    assert store.mark_memory_reviewed(str(record["id"]))["reviewed_at"] == reviewed["reviewed_at"]
    assert store.mark_memory_reviewed("missing") is None


@pytest.mark.parametrize("limit", [-1, 1.5, True])
def test_review_queue_rejects_invalid_limits(tmp_path: Path, limit: object) -> None:
    store = MemoryStore(tmp_path / "review-limit.sqlite3")

    with pytest.raises((TypeError, ValueError)):
        store.list_unreviewed_memories(limit=limit)  # type: ignore[arg-type]
