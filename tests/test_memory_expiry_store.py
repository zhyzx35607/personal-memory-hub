"""Focused checks for expiry persistence and date-based memory listing."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from memory_hub.store import MemoryStore


def test_expiry_column_migrates_existing_notes_without_losing_content(tmp_path: Path) -> None:
    database = tmp_path / "legacy-expiry.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("Legacy", "Keep this full content", "2024-01-01T00:00:00+00:00", "2024-01-01T00:00:00+00:00"),
        )

    store = MemoryStore(database)
    migrated = store.get(1)

    assert migrated is not None
    assert migrated["id"] == 1
    assert migrated["content"] == "Keep this full content"
    assert migrated["expires_on"] is None


def test_add_edit_and_set_expiry_preserve_record_and_support_clearing(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "expiry-edit.sqlite3")
    record = store.add("A record with expiry", expires_on=date(2027, 1, 15))

    assert record["expires_on"] == "2027-01-15"

    edited = store.edit(record["id"], expires_on="2027-02-01")
    assert edited is not None
    assert edited["id"] == record["id"]
    assert edited["content"] == record["content"]
    assert edited["expires_on"] == "2027-02-01"

    cleared = store.edit(record["id"], clear_expires_on=True)
    assert cleared is not None
    assert cleared["expires_on"] is None

    reset = store.set_expiry(record["id"], "2027-03-01")
    assert reset is not None
    assert reset["expires_on"] == "2027-03-01"
    assert store.set_expiry(record["id"], None)["expires_on"] is None
    assert store.set_expiry("missing", "2027-03-01") is None


def test_list_by_expiry_filters_status_and_inclusive_bounds(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "expiry-list.sqlite3")
    expired = store.add("Expired", expires_on="2026-12-15")
    today = store.add("Expires today", expires_on="2026-12-16")
    last_upcoming = store.add("Expires at window end", expires_on="2027-01-15")
    beyond_window = store.add("Expires beyond window", expires_on="2027-01-16")
    store.add("No expiry")

    assert [item["id"] for item in store.list_by_expiry(today="2026-12-16")] == [
        expired["id"], today["id"], last_upcoming["id"], beyond_window["id"]
    ]
    assert [item["id"] for item in store.list_by_expiry(status="expired", today="2026-12-16")] == [
        expired["id"]
    ]
    assert [item["id"] for item in store.list_by_expiry(status="upcoming", today="2026-12-16")] == [
        today["id"], last_upcoming["id"]
    ]
    assert [item["id"] for item in store.list_by_expiry(
        status="upcoming", today="2026-12-16", after="2026-12-16", before="2027-01-15"
    )] == [today["id"], last_upcoming["id"]]
    assert [item["id"] for item in store.list_by_expiry(
        after="2027-01-15", before="2027-01-15", today=date(2026, 12, 16)
    )] == [last_upcoming["id"]]


@pytest.mark.parametrize("value", ["20270115", "2027-1-15", "2027-02-30", " 2027-01-15"])
def test_expiry_dates_require_canonical_iso_date(tmp_path: Path, value: str) -> None:
    store = MemoryStore(tmp_path / "expiry-validation.sqlite3")

    with pytest.raises(ValueError):
        store.add("Invalid expiry", expires_on=value)


def test_expiry_filter_validation_and_edit_conflict(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "expiry-filter-validation.sqlite3")
    record = store.add("Expiry validation", expires_on="2027-01-15")

    with pytest.raises(ValueError):
        store.list_by_expiry(status="soon")
    with pytest.raises(ValueError):
        store.list_by_expiry(within=-1)
    with pytest.raises(TypeError):
        store.list_by_expiry(within=1.5)
    with pytest.raises(ValueError):
        store.list_by_expiry(status="upcoming", within=10**9)
    with pytest.raises(ValueError):
        store.edit(record["id"], expires_on="2027-02-01", clear_expires_on=True)
