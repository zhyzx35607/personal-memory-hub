import json

import pytest

from memory_hub.store import MemoryStore


def test_restore_appends_source_version_fields_without_rewriting_history() -> None:
    store = MemoryStore(":memory:")
    original = store.add(
        "Historical body.",
        tags=["historical"],
        title="Historical title",
        people=["Alice"],
        project="Historical project",
        source_url="https://example.org/historical",
        folder_path="Historical folder",
        source_file="historical.md",
        occurrence_date="2024-02-03",
    )
    current = store.create_correction(original["id"], "Current body.")
    assert current is not None

    with store._connection() as connection:
        connection.execute(
            """UPDATE notes SET title = ?, people_json = ?, project = ?,
                   source_url = ?, folder_path = ?, source_file = ?, occurrence_date = ?,
                   pinned_at = ?, expires_on = ?, reviewed_at = ? WHERE id = ?""",
            (
                "Current title",
                json.dumps(["Bob"]),
                "Current project",
                "https://example.org/current",
                "Current folder",
                "current.md",
                "2025-06-07",
                "2025-06-08T00:00:00+00:00",
                "2025-06-09",
                "2025-06-10T00:00:00+00:00",
                current["id"],
            ),
        )
        store._save_tags(connection, int(current["id"]), ["current"])

    restored = store.restore_version(current["id"], original["id"])

    assert restored is not None
    assert restored["id"] != original["id"]
    assert restored["supersedes_id"] == current["id"]
    assert restored["content"] == "Historical body."
    assert restored["title"] == "Historical title"
    assert restored["tags"] == ["historical"]
    assert restored["people"] == ["Alice"]
    assert restored["project"] == "Historical project"
    assert restored["source_url"] == "https://example.org/historical"
    assert restored["folder_path"] == "Historical folder"
    assert restored["source_file"] == "historical.md"
    assert restored["occurrence_date"] == "2024-02-03"
    assert restored["pinned"] is False
    assert restored["expires_on"] is None
    assert restored["reviewed_at"] is None

    history = store.version_history(original["id"])
    assert [version["id"] for version in history] == [
        original["id"],
        current["id"],
        restored["id"],
    ]
    assert [version["is_current"] for version in history] == [False, False, True]
    assert store.get(original["id"])["content"] == "Historical body."
    assert store.get(current["id"])["content"] == "Current body."
    store.close()


def test_restore_preserves_bookmark_metadata_and_associations() -> None:
    store = MemoryStore(":memory:")
    original, _ = store.add_bookmark(
        "Historical article", "https://example.org/article", "Reading/History"
    )
    store.add_bookmark(
        "Archived article", "https://example.org/article", "Reading/Archive"
    )
    original = store.save_bookmark_note(original["id"], "Historical bookmark note")
    assert original is not None
    store.add_tags(original["id"], ["historical bookmark"])
    current = store.create_correction(original["id"], "Current bookmark note")
    assert current is not None

    restored = store.restore_version(current["id"], original["id"])

    assert restored is not None
    assert restored["record_type"] == "bookmark"
    assert restored["content"] == original["content"]
    assert restored["bookmark_note"] == "Historical bookmark note"
    assert restored["bookmark_titles"] == original["bookmark_titles"]
    assert restored["bookmark_folders"] == ["Reading/History", "Reading/Archive"]
    assert restored["folder_path"] == original["folder_path"]
    assert restored["tags"] == ["historical bookmark"]
    store.close()


def test_restore_requires_current_version_and_same_existing_chain() -> None:
    store = MemoryStore(":memory:")
    original = store.add("Original body.")
    current = store.create_correction(original["id"], "Current body.")
    unrelated = store.add("Unrelated body.")
    assert current is not None

    assert store.restore_version(current["id"], 999999) is None
    assert store.restore_version(999999, original["id"]) is None
    assert store.restore_version("invalid", original["id"]) is None
    with pytest.raises(ValueError, match="同一条记忆更正链"):
        store.restore_version(current["id"], unrelated["id"])
    with pytest.raises(ValueError, match="当前版本"):
        store.restore_version(original["id"], original["id"])

    assert [version["id"] for version in store.version_history(original["id"])] == [
        original["id"],
        current["id"],
    ]
    assert [version["id"] for version in store.version_history(unrelated["id"])] == [
        unrelated["id"]
    ]
    store.close()
