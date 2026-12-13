from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from memory_hub.portable_backup import (
    export_backup,
    preview_backup,
    read_backup,
    restore_backup,
)
from memory_hub.store import MemoryStore


def _mixed_backup(tmp_path: Path) -> tuple[MemoryStore, dict[str, object]]:
    source = MemoryStore(tmp_path / "source.sqlite3")
    source.add(
        "Existing body",
        title="Existing title",
        tags=["shared", "research"],
        source_url="https://example.com/existing",
        created_at="2024-05-06T07:08:09+00:00",
    )
    source.add(
        "Backup version of conflicting body",
        title="Conflicting title",
        source_url="https://example.com/conflict",
        created_at="2024-05-07T07:08:09+00:00",
    )
    source.add("Brand-new body", created_at="2024-05-08T07:08:09+00:00")

    target = MemoryStore(tmp_path / "target.sqlite3")
    target.add(
        "Existing body",
        title="Existing title",
        tags=["shared", "research"],
        source_url="https://example.com/existing",
        created_at="2024-05-06T07:08:09+00:00",
    )
    target.add(
        "Target version of conflicting body",
        title="Conflicting title",
        source_url="https://example.com/conflict",
        created_at="2024-05-07T07:08:09+00:00",
    )
    return target, export_backup(source)


def test_backup_round_trip_preserves_memory_metadata(tmp_path: Path) -> None:
    source = MemoryStore(tmp_path / "round-trip-source.sqlite3")
    original = source.add(
        "A portable memory body.",
        title="A saved title",
        tags=["travel", "important"],
        source_url="https://example.com/story",
        created_at="2023-11-12T13:14:15+08:00",
    )
    source.set_occurrence_date(original["id"], "2019-04-05")
    expected = source.get(original["id"])
    assert expected is not None

    backup_path = tmp_path / "portable-backup.json"
    backup_path.write_text(
        json.dumps(export_backup(source), ensure_ascii=False), encoding="utf-8"
    )
    payload = read_backup(backup_path)
    target = MemoryStore(tmp_path / "round-trip-target.sqlite3")

    restored = restore_backup(target, payload)
    result = target.get(restored["restored"][0]["id"])

    assert result is not None
    assert result["content"] == expected["content"]
    assert result["title"] == expected["title"]
    assert result["tags"] == expected["tags"]
    assert result["source_url"] == expected["source_url"]
    assert result["created_at"] == expected["created_at"]
    assert result["occurrence_date"] == "2019-04-05"


def test_backup_preserves_bookmark_folder_and_title_order(tmp_path: Path) -> None:
    source = MemoryStore(tmp_path / "bookmark-order-source.sqlite3")
    bookmark, _ = source.add_bookmark(
        "Primary title", "https://example.com/ordered", "Z primary folder"
    )
    source.import_bookmarks(
        [{
            "title": "Secondary title",
            "url": "https://example.com/ordered#section",
            "folder_path": "A secondary folder",
        }]
    )
    expected = source.get(bookmark["id"])
    assert expected is not None

    payload = export_backup(source)
    record = payload["records"][0]
    assert record["bookmark_folders"] == expected["bookmark_folders"]
    assert record["bookmark_titles"] == expected["bookmark_titles"]

    target = MemoryStore(tmp_path / "bookmark-order-target.sqlite3")
    restored = restore_backup(target, payload)
    actual = target.get(restored["restored"][0]["id"])
    assert actual is not None
    assert actual["bookmark_folders"] == expected["bookmark_folders"]
    assert actual["bookmark_titles"] == expected["bookmark_titles"]


def test_preview_classifies_new_duplicate_and_conflict(tmp_path: Path) -> None:
    target, payload = _mixed_backup(tmp_path)

    preview = preview_backup(target, payload)

    assert preview["counts"] == {"new": 1, "duplicates": 1, "conflicts": 1}
    assert [item["classification"] for item in preview["records"]] == [
        "duplicate",
        "conflict",
        "new",
    ]


def test_restore_requires_explicit_duplicate_and_conflict_choices(
    tmp_path: Path,
) -> None:
    target, payload = _mixed_backup(tmp_path)

    with pytest.raises(ValueError, match="explicit duplicates choice required"):
        restore_backup(target, payload)
    with pytest.raises(ValueError, match="explicit conflicts choice required"):
        restore_backup(target, payload, duplicates="skip")

    result = restore_backup(target, payload, duplicates="skip", conflicts="skip")

    assert result["skipped"] == [0, 1]
    assert len(export_backup(target)["records"]) == 3


def test_repeated_restore_can_safely_skip_already_imported_record(
    tmp_path: Path,
) -> None:
    source = MemoryStore(tmp_path / "repeat-source.sqlite3")
    source.add(
        "Imported once",
        tags=["portable"],
        created_at="2024-01-02T03:04:05+00:00",
    )
    payload = export_backup(source)
    target = MemoryStore(tmp_path / "repeat-target.sqlite3")

    first = restore_backup(target, payload)
    original = target.get(first["restored"][0]["id"])
    assert original is not None

    with pytest.raises(ValueError, match="explicit duplicates choice required"):
        restore_backup(target, payload)
    second = restore_backup(target, payload, duplicates="skip")

    assert second["skipped"] == [0]
    assert second["restored"] == []
    assert target.get(original["id"]) == original
    assert len(export_backup(target)["records"]) == 1


def test_restore_keep_both_keeps_duplicate_and_conflicting_records(
    tmp_path: Path,
) -> None:
    target, payload = _mixed_backup(tmp_path)
    original_records = [target.get(1), target.get(2)]

    result = restore_backup(
        target, payload, duplicates="keep-both", conflicts="keep-both"
    )
    records = export_backup(target)["records"]
    bodies = [record["content"] for record in records]

    assert result["restored"] and len(result["restored"]) == 3
    assert bodies.count("Existing body") == 2
    assert bodies.count("Target version of conflicting body") == 1
    assert bodies.count("Backup version of conflicting body") == 1
    assert bodies.count("Brand-new body") == 1
    assert original_records == [target.get(1), target.get(2)]


def test_restored_duplicate_bookmarks_survive_reopen_and_import_safely(
    tmp_path: Path,
) -> None:
    source = MemoryStore(tmp_path / "bookmark-source.sqlite3")
    source.add_bookmark("Backup title", "https://example.com/article")
    payload = export_backup(source)
    source.close()

    database = tmp_path / "bookmark-target.sqlite3"
    target = MemoryStore(database)
    target.add_bookmark("Target title", "https://example.com/article")
    target.close()

    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX notes_bookmark_url_lookup")
        connection.execute(
            "CREATE UNIQUE INDEX notes_bookmark_url_unique "
            "ON notes(source_url) WHERE record_type = 'bookmark' AND source_url IS NOT NULL"
        )

    target = MemoryStore(database)
    restored = restore_backup(target, payload, conflicts="keep-both")
    assert len(restored["restored"]) == 1
    assert len(export_backup(target)["records"]) == 2
    target.close()

    target = MemoryStore(database)
    with target._connection() as connection:
        indexes = {
            row["name"]: row["unique"]
            for row in connection.execute("PRAGMA index_list(notes)")
        }
    assert "notes_bookmark_url_unique" not in indexes
    assert indexes["notes_bookmark_url_lookup"] == 0
    assert len(export_backup(target)["records"]) == 2

    imported = target.import_bookmarks(
        [{
            "title": "Imported alias",
            "url": "https://EXAMPLE.com/article#section",
            "folders": ["Reading list"],
        }]
    )
    assert (imported["added"], imported["existing"]) == (0, 1)
    records = export_backup(target)["records"]
    assert len(records) == 2
    assert any("Imported alias" in record["bookmark_titles"] for record in records)
    target.close()

    target = MemoryStore(database)
    assert len(export_backup(target)["records"]) == 2
    target.close()
