"""SQLite-backed people notes and follow-ups."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3

from memory_hub.store import MemoryStore


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_date(value: str | date) -> str:
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("dates must use YYYY-MM-DD format") from error
    return parsed.isoformat()


class PeopleStore:
    """Store people, their notes, linked memories, and follow-up commitments."""

    def __init__(self, db_path: str | Path | None = None):
        self.memories = MemoryStore(db_path)
        with self.memories._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS people (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS person_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS person_note_memories (
                    person_note_id INTEGER NOT NULL REFERENCES person_notes(id) ON DELETE CASCADE,
                    memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    PRIMARY KEY (person_note_id, memory_id)
                );
                CREATE TABLE IF NOT EXISTS follow_ups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    note_id INTEGER NOT NULL REFERENCES person_notes(id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS follow_ups_open_due
                    ON follow_ups(completed_at, due_date);
                """
            )

    @staticmethod
    def _person(row: sqlite3.Row) -> dict[str, object]:
        return {"id": row["id"], "name": row["name"], "created_at": row["created_at"]}

    @staticmethod
    def _follow_up(row: sqlite3.Row) -> dict[str, object]:
        return {
            "id": row["id"],
            "person_id": row["person_id"],
            "note_id": row["note_id"],
            "content": row["content"],
            "due_date": row["due_date"],
            "completed_at": row["completed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add(self, name: str) -> dict[str, object]:
        """Create a person and return their stable database ID."""
        name = name.strip()
        if not name:
            raise ValueError("person name cannot be empty")
        now = _timestamp()
        with self.memories._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO people(name, created_at) VALUES (?, ?)", (name, now)
            )
            row = connection.execute("SELECT * FROM people WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return self._person(row)

    def note(
        self,
        person_id: int | str,
        content: str,
        *,
        memory_ids: list[int | str] | None = None,
        follow_up: str | date | None = None,
        commitment: str | None = None,
    ) -> dict[str, object] | None:
        """Add a person note, links to existing memories, and an optional follow-up."""
        content = content.strip()
        if not content:
            raise ValueError("note content cannot be empty")
        if commitment and follow_up is None:
            raise ValueError("a commitment requires a follow-up date")
        due_date = _iso_date(follow_up) if follow_up is not None else None
        try:
            identifier = int(person_id)
        except (TypeError, ValueError):
            return None

        requested_memory_ids = list(dict.fromkeys(int(value) for value in (memory_ids or [])))
        now = _timestamp()
        with self.memories._connection() as connection:
            person = connection.execute("SELECT id FROM people WHERE id = ?", (identifier,)).fetchone()
            if person is None:
                return None
            for memory_id in requested_memory_ids:
                exists = connection.execute("SELECT 1 FROM notes WHERE id = ?", (memory_id,)).fetchone()
                if exists is None:
                    raise ValueError(f"memory #{memory_id} was not found")

            note_cursor = connection.execute(
                "INSERT INTO person_notes(person_id, content, created_at) VALUES (?, ?, ?)",
                (identifier, content, now),
            )
            note_id = note_cursor.lastrowid
            for memory_id in requested_memory_ids:
                connection.execute(
                    "INSERT INTO person_note_memories(person_note_id, memory_id) VALUES (?, ?)",
                    (note_id, memory_id),
                )
            follow_up_record = None
            if due_date is not None:
                follow_up_cursor = connection.execute(
                    """INSERT INTO follow_ups
                       (person_id, note_id, content, due_date, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (identifier, note_id, (commitment or content).strip(), due_date, now, now),
                )
                follow_up_row = connection.execute(
                    "SELECT * FROM follow_ups WHERE id = ?", (follow_up_cursor.lastrowid,)
                ).fetchone()
                follow_up_record = self._follow_up(follow_up_row)

            return {
                "note": self._get_note(connection, note_id),
                "follow_up": follow_up_record,
            }

    def _get_note(self, connection: sqlite3.Connection, note_id: int) -> dict[str, object]:
        row = connection.execute("SELECT * FROM person_notes WHERE id = ?", (note_id,)).fetchone()
        memories = connection.execute(
            """SELECT notes.* FROM notes
               JOIN person_note_memories ON person_note_memories.memory_id = notes.id
               WHERE person_note_memories.person_note_id = ? ORDER BY notes.id""",
            (note_id,),
        ).fetchall()
        return {
            "id": row["id"],
            "person_id": row["person_id"],
            "content": row["content"],
            "created_at": row["created_at"],
            "memories": [MemoryStore._note(memory, connection) for memory in memories],
        }

    def show(self, person_id: int | str) -> dict[str, object] | None:
        """Return one person's notes, linked memories, and follow-ups."""
        try:
            identifier = int(person_id)
        except (TypeError, ValueError):
            return None
        with self.memories._connection() as connection:
            row = connection.execute("SELECT * FROM people WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return None
            notes = connection.execute(
                "SELECT id FROM person_notes WHERE person_id = ? ORDER BY created_at, id",
                (identifier,),
            ).fetchall()
            follow_ups = connection.execute(
                "SELECT * FROM follow_ups WHERE person_id = ? ORDER BY due_date, id",
                (identifier,),
            ).fetchall()
            note_records = [self._get_note(connection, note["id"]) for note in notes]
            memories_by_id = {
                memory["id"]: memory
                for note in note_records
                for memory in note["memories"]
            }
            return {
                **self._person(row),
                "notes": note_records,
                "memories": list(memories_by_id.values()),
                "follow_ups": [self._follow_up(item) for item in follow_ups],
            }

    def agenda(self, on: str | date | None = None) -> list[dict[str, object]]:
        """List every open commitment, marking it overdue, due today, or upcoming."""
        today = _iso_date(on) if on is not None else date.today().isoformat()
        with self.memories._connection() as connection:
            rows = connection.execute(
                """SELECT follow_ups.*, people.name AS person_name FROM follow_ups
                   JOIN people ON people.id = follow_ups.person_id
                   WHERE follow_ups.completed_at IS NULL
                   ORDER BY follow_ups.due_date, people.name COLLATE NOCASE, follow_ups.id"""
            ).fetchall()
            result = []
            for row in rows:
                follow_up = self._follow_up(row)
                follow_up["person_name"] = row["person_name"]
                follow_up["status"] = (
                    "overdue" if row["due_date"] < today
                    else "today" if row["due_date"] == today
                    else "upcoming"
                )
                result.append(follow_up)
            return result

    def complete(self, follow_up_id: int | str) -> dict[str, object] | None:
        """Mark a commitment complete. Repeating completion is safe."""
        try:
            identifier = int(follow_up_id)
        except (TypeError, ValueError):
            return None
        with self.memories._connection() as connection:
            connection.execute(
                """UPDATE follow_ups SET completed_at = coalesce(completed_at, ?), updated_at = ?
                   WHERE id = ?""",
                (_timestamp(), _timestamp(), identifier),
            )
            row = connection.execute("SELECT * FROM follow_ups WHERE id = ?", (identifier,)).fetchone()
            return self._follow_up(row) if row is not None else None

    def reschedule(
        self, follow_up_id: int | str, due_date: str | date
    ) -> dict[str, object] | None:
        """Change a commitment's date, including when it was previously completed."""
        identifier = int(follow_up_id)
        new_date = _iso_date(due_date)
        now = _timestamp()
        with self.memories._connection() as connection:
            cursor = connection.execute(
                "UPDATE follow_ups SET due_date = ?, updated_at = ? WHERE id = ?",
                (new_date, now, identifier),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM follow_ups WHERE id = ?", (identifier,)).fetchone()
            return self._follow_up(row)

    def close(self) -> None:
        self.memories.close()
