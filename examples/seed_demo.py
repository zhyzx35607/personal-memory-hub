"""Create the bundled demo database used in search and profile walkthroughs."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from memory_hub.inbox import InboxStore
from memory_hub.people import PeopleStore
from memory_hub.profiles import ProfileStore
from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore


def _get_or_add(store: MemoryStore, content: str, **options: object) -> dict[str, object]:
    title = options.get("title")
    with store._connection() as connection:
        row = connection.execute(
            "SELECT id FROM notes WHERE title IS ? AND content = ?",
            (title, content),
        ).fetchone()
    if row is not None:
        return store.get(row["id"])
    return store.add(content, **options)


def seed(database: Path) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    store = MemoryStore(database)
    records = [
        _get_or_add(store,
            "Inbox: confirm the demo launch review with Ada.",
            tags=["inbox", "launch"],
            people=["Ada Lovelace"],
            project="demo",
            record_type="inbox",
        ),
        _get_or_add(store,
            "Launch decision: ship the demo on Friday after review.",
            title="Demo launch decision",
            tags=["decision", "release"],
            people=["Ada Lovelace"],
            project="demo",
            source_url="https://example.com/demo/launch-review",
        ),
        _get_or_add(store,
            "Launch decision: keep rollout paused until access checks pass.",
            title="Rollout follow-up",
            tags=["decision"],
            people=["Morgan Yu"],
            project="demo",
        ),
        _get_or_add(store,
            "Launch decision: ship alpha after the demo.",
            project="alpha",
            people=["Riley Chen"],
        ),
    ]
    ada_memories = [
        _get_or_add(
            store,
            "Ada Chen and Jordan Lee agreed to publish the profile brief after the launch review.",
            title="Profile launch review",
            tags=["launch", "planning", "profile-demo"],
            people=["Ada Chen", "Jordan Lee"],
            project="Memory Profiles",
            source_url="https://example.com/meetings/profile-launch-review",
        ),
        _get_or_add(
            store,
            "Ada Chen owns the technical brief and will confirm the linked source records.",
            title="Profile briefing owner",
            tags=["ownership", "profile-demo"],
            people=["Ada Chen"],
            project="Memory Profiles",
            source_url="https://example.com/notes/profile-briefing-owner",
        ),
    ]
    dates = [
        "2025-03-05T08:30:00+00:00",
        "2025-03-05T10:00:00+00:00",
        "2025-03-06T09:15:00+00:00",
        "2025-03-07T14:00:00+00:00",
    ]
    dates.extend(("2025-03-08T09:00:00+00:00", "2025-03-09T11:30:00+00:00"))
    records.extend(ada_memories)
    with sqlite3.connect(database) as connection:
        connection.executemany(
            "UPDATE notes SET created_at = ?, updated_at = ? WHERE id = ?",
            [(created_at, created_at, record["id"])
             for record, created_at in zip(records, dates, strict=True)],
        )
    store.close()

    people = PeopleStore(database)
    with people.memories._connection() as connection:
        person = connection.execute(
            "SELECT id FROM people WHERE name = ? COLLATE NOCASE", ("Ada Chen",)
        ).fetchone()
    ada = people.add("Ada Chen") if person is None else {"id": person["id"]}
    person_note = "Profile launch planning and source review."
    with people.memories._connection() as connection:
        note = connection.execute(
            "SELECT id FROM person_notes WHERE person_id = ? AND content = ?",
            (ada["id"], person_note),
        ).fetchone()
        person_note_id = note["id"] if note else connection.execute(
            "INSERT INTO person_notes(person_id, content, created_at) VALUES (?, ?, ?)",
            (ada["id"], person_note, "2025-03-08T09:00:00+00:00"),
        ).lastrowid
        connection.executemany(
            "INSERT OR IGNORE INTO person_note_memories(person_note_id, memory_id) VALUES (?, ?)",
            [(person_note_id, record["id"]) for record in ada_memories],
        )
    people.close()

    projects = ProjectStore(database)
    with projects.memories._connection() as connection:
        project = connection.execute(
            "SELECT id FROM projects WHERE name = ? COLLATE NOCASE", ("Memory Profiles",)
        ).fetchone()
    project_id = project["id"] if project else projects.create("Memory Profiles")["id"]
    current = projects.get(project_id)
    linked_ids = {item["memory_id"] for item in current["items"]}
    for memory, kind in zip(ada_memories, ("decision", "next_step"), strict=True):
        if memory["id"] not in linked_ids:
            projects.link(project_id, memory["id"], kind)
    projects.close()

    profiles = ProfileStore(database)
    profiles.close()

    inbox = InboxStore(database)
    content = "Launch decision: ship demo on Friday after review."
    with inbox._connection() as connection:
        exists = connection.execute(
            "SELECT 1 FROM inbox_items WHERE content = ?", (content,)
        ).fetchone()
    if exists is None:
        inbox.capture(
            content,
            tags=["work", "decision"],
            source="demo review",
            captured_at="2025-03-05T09:30:00+00:00",
        )
    inbox.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database", nargs="?", type=Path,
        default=Path(__file__).with_name("demo.sqlite3"),
    )
    args = parser.parse_args()
    seed(args.database)
    print(f"Seeded {args.database}")


if __name__ == "__main__":
    main()
