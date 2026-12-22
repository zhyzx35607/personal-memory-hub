from __future__ import annotations

import sqlite3

import pytest

from memory_hub.duplicate_review import find_similar_records
from memory_hub.store import MemoryStore


def _snapshot(database: str) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def test_find_similar_records_returns_ranked_notes_and_source_metadata(tmp_path) -> None:
    database = tmp_path / "similar-records.sqlite3"
    store = MemoryStore(database)
    first = store.add(
        "Rotate Friday archives and verify restoring the backup in staging.",
        title="Friday archive restore checklist",
        source_url="https://example.test/archive-checklist",
        source_file="notes/archive-checklist.md",
        source_conversation_id="conversation-42",
        source_conversation_branch="main",
        created_at="2025-02-03T04:05:06+00:00",
    )
    second = store.add(
        "Before sign-off, restore Friday archives in staging.",
        title="Friday archive restore",
    )
    store.add("Water the garden before sunrise.", title="Garden routine")
    store.add(
        "Friday archive restore checklist in staging.",
        title="Conversation transcript",
        record_type="conversation",
    )

    matches = find_similar_records(
        store,
        "Friday archive restore checklist in staging",
        threshold=0.2,
    )

    assert [match["id"] for match in matches] == [first["id"], second["id"]]
    assert matches[0]["title"] == "Friday archive restore checklist"
    assert matches[0]["content"] == first["content"]
    assert matches[0]["created_at"] == "2025-02-03T04:05:06+00:00"
    assert matches[0]["source_url"] == "https://example.test/archive-checklist"
    assert matches[0]["source_file"] == "notes/archive-checklist.md"
    assert matches[0]["source_conversation_id"] == "conversation-42"
    assert matches[0]["source_conversation_branch"] == "main"
    assert matches[0]["score"] > matches[1]["score"]
    assert "Friday archives" in matches[0]["snippet"]
    assert len(matches) == 2
    store.close()


def test_find_similar_records_does_not_change_database_or_review_state(tmp_path) -> None:
    database = tmp_path / "similar-records-read-only.sqlite3"
    store = MemoryStore(database)
    store.add("Review the release checklist before launch.", title="Release review")
    before = _snapshot(str(database))

    find_similar_records(store, "release checklist", threshold=0)

    assert _snapshot(str(database)) == before
    with sqlite3.connect(database) as connection:
        table_names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert "duplicate_review_decisions" not in table_names
    assert "duplicate_review_sources" not in table_names
    store.close()


def test_find_similar_records_works_with_read_only_store(tmp_path) -> None:
    database = tmp_path / "similar-records-enforced-read-only.sqlite3"
    store = MemoryStore(database)
    note = store.add("Review the migration checklist before launch.", title="Migration review")
    store.close()
    before = _snapshot(str(database))

    read_only_store = MemoryStore(database, read_only=True)
    matches = find_similar_records(read_only_store, "migration checklist", threshold=0.1)

    assert [match["id"] for match in matches] == [note["id"]]
    read_only_store.close()
    assert _snapshot(str(database)) == before


@pytest.mark.parametrize("threshold", [-0.01, 1.01, float("nan"), True, "0.5"])
def test_find_similar_records_rejects_invalid_threshold(threshold) -> None:
    with pytest.raises(ValueError):
        find_similar_records(MemoryStore(":memory:"), "example", threshold=threshold)


@pytest.mark.parametrize("limit", [-1, 1.5, True])
def test_find_similar_records_rejects_invalid_limit(limit) -> None:
    with pytest.raises(ValueError):
        find_similar_records(MemoryStore(":memory:"), "example", limit=limit)


def test_find_similar_records_accepts_zero_limit() -> None:
    store = MemoryStore(":memory:")
    store.add("An example note.")

    assert find_similar_records(store, "example", limit=0) == []

    store.close()
