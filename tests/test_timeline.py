"""Focused checks for occurrence-date migration and timeline filtering."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from memory_hub.store import MemoryStore


def test_timeline_date_bases_and_legacy_record_migration(tmp_path: Path) -> None:
    database = tmp_path / "timeline.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                people_json TEXT NOT NULL DEFAULT '[]', project TEXT,
                record_type TEXT NOT NULL DEFAULT 'note', source_url TEXT
            )"""
        )
        connection.execute(
            "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("Older memory", "Captured today", "2026-12-04T10:00:00+00:00", "2026-12-04T10:00:00+00:00"),
        )

    store = MemoryStore(database)
    legacy = store.get(1)
    assert legacy is not None
    assert legacy["occurrence_date"] is None

    happened_earlier = store.add("A memory of the earlier trip", tags=["travel"])
    capture_time = happened_earlier["created_at"]
    updated = store.set_occurrence_date(happened_earlier["id"], "2024-06-12")
    assert updated is not None
    assert updated["created_at"] == capture_time
    assert updated["occurrence_date"] == "2024-06-12"

    occurrence_timeline = store.timeline(
        tags=["travel"], after="2024-06-01", before="2024-06-30", basis="occurrence"
    )
    assert [group["date"] for group in occurrence_timeline["groups"]] == ["2024-06-12"]
    assert occurrence_timeline["groups"][0]["results"][0]["timeline_date_source"] == "occurrence"

    capture_date = capture_time[:10]
    capture_timeline = store.timeline(
        tags=["travel"], after=capture_date, before=capture_date, basis="capture"
    )
    assert capture_timeline["groups"][0]["date"] == capture_date

    fallback_timeline = store.timeline(basis="occurrence")
    fallback = next(
        record for group in fallback_timeline["groups"] for record in group["results"]
        if record["id"] == legacy["id"]
    )
    assert fallback["effective_date"] == "2026-12-04"
    assert fallback["timeline_date_source"] == "capture"


def test_timeline_filters_by_person_and_tag(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "timeline-people.sqlite3")
    ada_memory = store.add(
        "A museum visit with Ada", tags=["travel"], people=["Ada Lovelace"],
        created_at="2024-06-12T10:00:00+00:00",
    )
    store.add(
        "A museum visit with Grace", tags=["travel"], people=["Grace Hopper"],
        created_at="2024-06-12T11:00:00+00:00",
    )
    store.add(
        "An Ada reading note", tags=["reading"], people=["Ada Lovelace"],
        created_at="2024-06-13T10:00:00+00:00",
    )

    timeline = store.timeline(tags=["travel"], person="Ada Lovelace")
    records = [record for group in timeline["groups"] for record in group["results"]]

    assert [record["id"] for record in records] == [ada_memory["id"]]
    assert [group["date"] for group in timeline["groups"]] == ["2024-06-12"]
