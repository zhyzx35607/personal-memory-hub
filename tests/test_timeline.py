"""Focused checks for occurrence-date migration and timeline filtering."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from memory_hub.projects import ProjectStore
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


def test_timeline_filters_by_legacy_and_linked_project_with_inclusive_bounds(
    tmp_path: Path,
) -> None:
    database = tmp_path / "timeline-projects.sqlite3"
    store = MemoryStore(database)
    legacy_start = store.add(
        "Legacy project memory", project="Orion",
        created_at="2024-06-12T09:00:00+00:00",
    )
    linked_first = store.add(
        "First linked memory", created_at="2024-06-12T10:00:00+00:00",
    )
    linked_second = store.add(
        "Second linked memory", created_at="2024-06-12T12:00:00+00:00",
    )
    linked_end = store.add(
        "Linked memory on end date", created_at="2024-06-14T09:00:00+00:00",
    )
    store.add(
        "Before project range", project="Orion",
        created_at="2024-06-11T09:00:00+00:00",
    )
    after_range = store.add(
        "After project range", created_at="2024-06-15T09:00:00+00:00",
    )
    other_project_memory = store.add(
        "Memory for another project", created_at="2024-06-13T09:00:00+00:00",
    )

    projects = ProjectStore(database)
    orion = projects.create("Orion")
    other_project = projects.create("Apollo")
    projects.link(orion["id"], linked_first["id"], "decision")
    projects.link(orion["id"], linked_second["id"], "next-step")
    projects.link(orion["id"], linked_end["id"], "decision")
    projects.link(orion["id"], after_range["id"], "question")
    projects.link(other_project["id"], other_project_memory["id"], "decision")

    timeline = store.timeline(project="Orion", after="2024-06-12", before="2024-06-14")

    assert [group["date"] for group in timeline["groups"]] == ["2024-06-12", "2024-06-14"]
    assert [record["id"] for record in timeline["groups"][0]["results"]] == [
        legacy_start["id"], linked_first["id"], linked_second["id"],
    ]
    assert [record["id"] for record in timeline["groups"][1]["results"]] == [linked_end["id"]]


@pytest.mark.parametrize("basis, year", [("capture", "2010"), ("occurrence", "2018")])
def test_timeline_date_range_is_applied_before_result_limit(
    tmp_path: Path, basis: str, year: str
) -> None:
    database = tmp_path / "timeline-date-jump.sqlite3"
    store = MemoryStore(database)
    older_memory = store.add(
        "A memory from an earlier trip",
        people=["Ada Lovelace"],
        created_at="2010-06-12T10:00:00+00:00",
    )
    store.set_occurrence_date(older_memory["id"], "2018-06-12")

    with sqlite3.connect(database) as connection:
        connection.executemany(
            "INSERT INTO notes(title, content, created_at, updated_at, people_json) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (f"Recent memory {index}", "A more recent memory", "2025-06-12T10:00:00+00:00",
                 "2025-06-12T10:00:00+00:00", '["Ada Lovelace"]')
                for index in range(501)
            ],
        )

    timeline = store.timeline(
        person="Ada Lovelace",
        after=f"{year}-06-01",
        before=f"{year}-06-30",
        basis=basis,
    )
    records = [record for group in timeline["groups"] for record in group["results"]]

    assert [record["id"] for record in records] == [older_memory["id"]]
    assert timeline["groups"][0]["date"] == f"{year}-06-12"
