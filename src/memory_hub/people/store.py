"""SQLite-backed people notes and follow-ups."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from memory_hub.store import MemoryStore


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_date(value: str | date) -> str:
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("日期格式应为 YYYY-MM-DD") from error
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
                    display_name TEXT,
                    remarks TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS person_aliases (
                    alias TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    PRIMARY KEY (person_id, alias)
                );
                CREATE TABLE IF NOT EXISTS person_memories (
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (person_id, memory_id)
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
                CREATE TABLE IF NOT EXISTS person_topics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS person_topics_person
                    ON person_topics(person_id, created_at, id);
                CREATE INDEX IF NOT EXISTS follow_ups_open_due
                    ON follow_ups(completed_at, due_date);
                """
            )
            people_columns = {row["name"] for row in connection.execute("PRAGMA table_info(people)")}
            if "display_name" not in people_columns:
                connection.execute("ALTER TABLE people ADD COLUMN display_name TEXT")
            if "remarks" not in people_columns:
                connection.execute("ALTER TABLE people ADD COLUMN remarks TEXT NOT NULL DEFAULT ''")
            note_columns = {row["name"] for row in connection.execute("PRAGMA table_info(person_notes)")}
            if "pinned" not in note_columns:
                connection.execute(
                    "ALTER TABLE person_notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
                )
            if "memory_id" not in note_columns:
                connection.execute(
                    "ALTER TABLE person_notes ADD COLUMN memory_id INTEGER REFERENCES notes(id) ON DELETE SET NULL"
                )

    @staticmethod
    def _person(row: sqlite3.Row, connection: sqlite3.Connection) -> dict[str, object]:
        aliases = connection.execute(
            "SELECT alias FROM person_aliases WHERE person_id = ? ORDER BY alias COLLATE NOCASE",
            (row["id"],),
        ).fetchall()
        return {
            "id": row["id"],
            "name": row["name"],
            "display_name": row["display_name"] or row["name"],
            "remarks": row["remarks"] or "",
            "aliases": [alias["alias"] for alias in aliases],
            "created_at": row["created_at"],
        }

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

    @staticmethod
    def _topic(row: sqlite3.Row) -> dict[str, object]:
        return {
            "id": row["id"],
            "person_id": row["person_id"],
            "content": row["content"],
            "completed_at": row["completed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _person_row(connection: sqlite3.Connection, identifier: int | str) -> sqlite3.Row | None:
        try:
            numeric_id = int(identifier)
        except (TypeError, ValueError):
            value = str(identifier).strip()
            if not value:
                return None
            rows = connection.execute(
                """SELECT DISTINCT people.* FROM people
                   LEFT JOIN person_aliases ON person_aliases.person_id = people.id
                   WHERE people.name = ? COLLATE NOCASE
                      OR people.display_name = ? COLLATE NOCASE
                      OR person_aliases.alias = ? COLLATE NOCASE
                   ORDER BY people.id LIMIT 2""",
                (value, value, value),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError(f"联系人姓名或别名 {value!r} 存在歧义")
            return rows[0] if rows else None
        return connection.execute("SELECT * FROM people WHERE id = ?", (numeric_id,)).fetchone()

    @staticmethod
    def _set_aliases(connection: sqlite3.Connection, person_id: int, aliases: list[str]) -> None:
        cleaned = list(dict.fromkeys(alias.strip() for alias in aliases if alias.strip()))
        for alias in cleaned:
            duplicate = connection.execute(
                "SELECT person_id FROM person_aliases WHERE alias = ? COLLATE NOCASE",
                (alias,),
            ).fetchone()
            if duplicate is not None and duplicate["person_id"] != person_id:
                raise ValueError(f"别名 {alias!r} 已分配给其他联系人")
            name_conflict = connection.execute(
                """SELECT id FROM people
                   WHERE id != ? AND (name = ? COLLATE NOCASE
                                      OR display_name = ? COLLATE NOCASE) LIMIT 1""",
                (person_id, alias, alias),
            ).fetchone()
            if name_conflict is not None:
                raise ValueError(f"别名 {alias!r} 与其他联系人的姓名或显示名重复")
        connection.execute("DELETE FROM person_aliases WHERE person_id = ?", (person_id,))
        connection.executemany(
            "INSERT INTO person_aliases(person_id, alias) VALUES (?, ?)",
            [(person_id, alias) for alias in cleaned],
        )

    @staticmethod
    def _check_names_against_aliases(
        connection: sqlite3.Connection, person_id: int | None, names: list[str]
    ) -> None:
        for name in names:
            if not name:
                continue
            alias = connection.execute(
                """SELECT person_id FROM person_aliases
                   WHERE alias = ? COLLATE NOCASE AND (? IS NULL OR person_id != ?) LIMIT 1""",
                (name, person_id, person_id),
            ).fetchone()
            if alias is not None:
                raise ValueError(f"姓名或显示名 {name!r} 与其他联系人的别名重复")

    def add(
        self,
        name: str,
        *,
        display_name: str | None = None,
        aliases: list[str] | None = None,
        remarks: str = "",
    ) -> dict[str, object]:
        """Create a person and return their stable database ID."""
        name = name.strip()
        if not name:
            raise ValueError("联系人姓名不能为空")
        cleaned_display_name = display_name.strip() if display_name else ""
        cleaned_remarks = remarks.strip()
        now = _timestamp()
        with self.memories._connection() as connection:
            self._check_names_against_aliases(connection, None, [name, cleaned_display_name])
            cursor = connection.execute(
                "INSERT INTO people(name, display_name, remarks, created_at) VALUES (?, ?, ?, ?)",
                (name, cleaned_display_name or None, cleaned_remarks, now),
            )
            row = connection.execute("SELECT * FROM people WHERE id = ?", (cursor.lastrowid,)).fetchone()
            self._set_aliases(connection, row["id"], aliases or [])
            return self._person(row, connection)

    def list(self) -> list[dict[str, object]]:
        """List people in display-name order."""
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM people ORDER BY coalesce(display_name, name) COLLATE NOCASE, id"
            ).fetchall()
            return [self._person(row, connection) for row in rows]

    def find(self, query: str) -> list[dict[str, object]]:
        """Find people by canonical name, display name, or alias."""
        value = query.strip()
        if not value:
            return self.list()
        pattern = "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        with self.memories._connection() as connection:
            rows = connection.execute(
                """SELECT DISTINCT people.* FROM people
                   LEFT JOIN person_aliases ON person_aliases.person_id = people.id
                   WHERE people.name LIKE ? COLLATE NOCASE ESCAPE '!'
                      OR people.display_name LIKE ? COLLATE NOCASE ESCAPE '!'
                      OR person_aliases.alias LIKE ? COLLATE NOCASE ESCAPE '!'
                   ORDER BY coalesce(people.display_name, people.name) COLLATE NOCASE, people.id""",
                (pattern, pattern, pattern),
            ).fetchall()
            return [self._person(row, connection) for row in rows]

    def update(
        self,
        person_id: int | str,
        *,
        display_name: str | None = None,
        clear_display_name: bool = False,
        aliases: list[str] | None = None,
        remarks: str | None = None,
    ) -> dict[str, object] | None:
        """Update user-authored display details for a person."""
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            if display_name is not None or clear_display_name:
                cleaned = display_name.strip() if display_name else ""
                self._check_names_against_aliases(connection, person["id"], [cleaned])
                connection.execute(
                    "UPDATE people SET display_name = ? WHERE id = ?",
                    (cleaned or None, person["id"]),
                )
            if aliases is not None:
                self._set_aliases(connection, person["id"], aliases)
            if remarks is not None:
                connection.execute(
                    "UPDATE people SET remarks = ? WHERE id = ?",
                    (remarks.strip(), person["id"]),
                )
            row = connection.execute("SELECT * FROM people WHERE id = ?", (person["id"],)).fetchone()
            return self._person(row, connection)

    def link_memory(
        self, person_id: int | str, memory_id: int | str
    ) -> dict[str, object] | None:
        """Explicitly link an existing memory to a person."""
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            try:
                identifier = int(memory_id)
            except (TypeError, ValueError) as error:
                raise ValueError("记忆编号必须是整数") from error
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                raise ValueError(f"未找到记忆 #{identifier}")
            connection.execute(
                "INSERT OR IGNORE INTO person_memories(person_id, memory_id, created_at) VALUES (?, ?, ?)",
                (person["id"], identifier, _timestamp()),
            )
            record = MemoryStore._note(row, connection)
            record["source_ref"] = {"label": f"Memory #{identifier}", "href": f"/records/{identifier}"}
            return record

    def unlink_memory(self, person_id: int | str, memory_id: int | str) -> bool | None:
        """Remove a person-memory link without deleting the memory."""
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            try:
                identifier = int(memory_id)
            except (TypeError, ValueError) as error:
                raise ValueError("记忆编号必须是整数") from error
            cursor = connection.execute(
                "DELETE FROM person_memories WHERE person_id = ? AND memory_id = ?",
                (person["id"], identifier),
            )
            return cursor.rowcount > 0

    def note(
        self,
        person_id: int | str,
        content: str,
        *,
        memory_ids: list[int | str] | None = None,
        follow_up: str | date | None = None,
        commitment: str | None = None,
        pinned: bool = False,
    ) -> dict[str, object] | None:
        """Add a person note, links to existing memories, and an optional follow-up."""
        content = content.strip()
        if not content:
            raise ValueError("联系人笔记不能为空")
        if commitment and follow_up is None:
            raise ValueError("设置跟进事项时必须指定日期")
        due_date = _iso_date(follow_up) if follow_up is not None else None
        requested_memory_ids = list(dict.fromkeys(int(value) for value in (memory_ids or [])))
        now = _timestamp()
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            for memory_id in requested_memory_ids:
                exists = connection.execute("SELECT 1 FROM notes WHERE id = ?", (memory_id,)).fetchone()
                if exists is None:
                    raise ValueError(f"未找到记忆 #{memory_id}")

            memory_cursor = connection.execute(
                """INSERT INTO notes(title, content, created_at, updated_at, people_json,
                       project, record_type, source_url) VALUES (?, ?, ?, ?, ?, NULL, 'person', NULL)""",
                (
                    "Meeting note",
                    content,
                    now,
                    now,
                    json.dumps([], ensure_ascii=False),
                ),
            )
            memory_id = memory_cursor.lastrowid
            note_cursor = connection.execute(
                """INSERT INTO person_notes(person_id, content, created_at, pinned, memory_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (person["id"], content, now, int(pinned), memory_id),
            )
            note_id = note_cursor.lastrowid
            connection.execute(
                "INSERT INTO person_memories(person_id, memory_id, created_at) VALUES (?, ?, ?)",
                (person["id"], memory_id, now),
            )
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
                    (person["id"], note_id, (commitment or content).strip(), due_date, now, now),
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
        source = None
        if row["memory_id"] is not None:
            source_row = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (row["memory_id"],)
            ).fetchone()
            if source_row is not None:
                source = MemoryStore._note(source_row, connection)
                source["source_ref"] = {
                    "label": f"Memory #{source_row['id']}",
                    "href": f"/records/{source_row['id']}",
                }
        linked_memories = []
        for memory in memories:
            record = MemoryStore._note(memory, connection)
            record["source_ref"] = {
                "label": f"Memory #{memory['id']}",
                "href": f"/records/{memory['id']}",
            }
            linked_memories.append(record)
        return {
            "id": row["id"],
            "person_id": row["person_id"],
            "content": row["content"],
            "created_at": row["created_at"],
            "pinned": bool(row["pinned"]),
            "source_memory": source,
            "source_ref": source["source_ref"] if source else None,
            "memories": linked_memories,
        }

    def edit_note(
        self,
        note_id: int | str,
        *,
        content: str | None = None,
        pinned: bool | None = None,
        person_id: int | str | None = None,
    ) -> dict[str, object] | None:
        """Edit the text or pinned state of a user-authored person note."""
        if content is not None and not content.strip():
            raise ValueError("联系人笔记不能为空")
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        with self.memories._connection() as connection:
            if person_id is None:
                row = connection.execute(
                    "SELECT * FROM person_notes WHERE id = ?", (identifier,)
                ).fetchone()
            else:
                person = self._person_row(connection, person_id)
                if person is None:
                    return None
                row = connection.execute(
                    "SELECT * FROM person_notes WHERE id = ? AND person_id = ?",
                    (identifier, person["id"]),
                ).fetchone()
            if row is None:
                return None
            updates: list[str] = []
            parameters: list[object] = []
            if content is not None:
                cleaned = content.strip()
                updates.append("content = ?")
                parameters.append(cleaned)
                if row["memory_id"] is not None:
                    connection.execute(
                        "UPDATE notes SET content = ?, updated_at = ? WHERE id = ?",
                        (cleaned, _timestamp(), row["memory_id"]),
                    )
            if pinned is not None:
                updates.append("pinned = ?")
                parameters.append(int(pinned))
            if updates:
                parameters.append(identifier)
                connection.execute(
                    f"UPDATE person_notes SET {', '.join(updates)} WHERE id = ?", parameters
                )
            return self._get_note(connection, identifier)

    def add_topic(self, person_id: int | str, content: str) -> dict[str, object] | None:
        """Save a user-authored topic to bring up in a future conversation."""
        content = content.strip()
        if not content:
            raise ValueError("待聊话题不能为空")
        now = _timestamp()
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            cursor = connection.execute(
                """INSERT INTO person_topics(person_id, content, created_at, updated_at)
                   VALUES (?, ?, ?, ?)""",
                (person["id"], content, now, now),
            )
            row = connection.execute(
                "SELECT * FROM person_topics WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return self._topic(row)

    def edit_topic(
        self, person_id: int | str, topic_id: int | str, content: str
    ) -> dict[str, object] | None:
        """Edit a topic only when it belongs to the requested person."""
        content = content.strip()
        if not content:
            raise ValueError("待聊话题不能为空")
        try:
            identifier = int(topic_id)
        except (TypeError, ValueError):
            return None
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            now = _timestamp()
            cursor = connection.execute(
                """UPDATE person_topics SET content = ?, updated_at = ?
                   WHERE id = ? AND person_id = ?""",
                (content, now, identifier, person["id"]),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM person_topics WHERE id = ?", (identifier,)
            ).fetchone()
            return self._topic(row)

    def complete_topic(
        self, person_id: int | str, topic_id: int | str
    ) -> dict[str, object] | None:
        """Mark a topic as discussed, preserving the first completion time."""
        try:
            identifier = int(topic_id)
        except (TypeError, ValueError):
            return None
        with self.memories._connection() as connection:
            person = self._person_row(connection, person_id)
            if person is None:
                return None
            now = _timestamp()
            cursor = connection.execute(
                """UPDATE person_topics
                   SET completed_at = coalesce(completed_at, ?), updated_at = ?
                   WHERE id = ? AND person_id = ?""",
                (now, now, identifier, person["id"]),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM person_topics WHERE id = ?", (identifier,)
            ).fetchone()
            return self._topic(row)

    @staticmethod
    def _review_sheet(person: dict[str, object], memories: list[dict[str, object]],
                      notes: list[dict[str, object]], topics: list[dict[str, object]]) -> str:
        """Render a copy-ready review from only the person's saved context."""
        lines = [f"与{person['display_name']}交流前回顾"]
        remarks = str(person.get("remarks") or "").strip()
        if remarks:
            lines.extend(["", "联系人备注", remarks])
        if memories:
            lines.extend(["", "关联记忆（按沟通时间排序）"])
            for memory in memories:
                date_label = memory.get("occurrence_date") or str(memory.get("created_at", ""))[:10]
                title = memory.get("title") or f"记忆 #{memory['id']}"
                lines.extend([
                    f"- {date_label} · {title}（记忆 #{memory['id']}）",
                    str(memory["content"]).strip(),
                    f"  原文：{memory['source_ref']['href']}",
                ])
        if notes:
            lines.extend(["", "我记下的沟通内容"])
            for note in notes:
                created = str(note.get("created_at", ""))[:10]
                lines.append(f"- {created} · {note['content']}")
        open_topics = [topic for topic in topics if not topic["completed_at"]]
        if open_topics:
            lines.extend(["", "待聊话题"])
            lines.extend(f"- {topic['content']}" for topic in open_topics)
        return "\n".join(lines)

    def show(self, person_id: int | str) -> dict[str, object] | None:
        """Return one person's notes, linked memories, and follow-ups."""
        with self.memories._connection() as connection:
            row = self._person_row(connection, person_id)
            if row is None:
                return None
            notes = connection.execute(
                "SELECT id FROM person_notes WHERE person_id = ? ORDER BY created_at, id",
                (row["id"],),
            ).fetchall()
            follow_ups = connection.execute(
                "SELECT * FROM follow_ups WHERE person_id = ? ORDER BY due_date, id",
                (row["id"],),
            ).fetchall()
            topics = connection.execute(
                "SELECT * FROM person_topics WHERE person_id = ? ORDER BY created_at, id",
                (row["id"],),
            ).fetchall()
            note_records = [self._get_note(connection, note["id"]) for note in notes]
            memory_ids = {
                item["memory_id"]
                for item in connection.execute(
                    "SELECT memory_id FROM person_memories WHERE person_id = ?",
                    (row["id"],),
                ).fetchall()
            }
            memory_ids.update(
                memory["id"] for note in note_records for memory in note["memories"]
            )
            memory_rows = connection.execute(
                f"SELECT * FROM notes WHERE id IN ({', '.join('?' for _ in memory_ids)}) "
                "ORDER BY coalesce(nullif(occurrence_date, ''), substr(created_at, 1, 10)), created_at, id"
                if memory_ids else "SELECT * FROM notes WHERE 0",
                tuple(memory_ids),
            ).fetchall()
            memories = []
            for memory_row in memory_rows:
                memory = MemoryStore._note(memory_row, connection)
                memory["source_ref"] = {
                    "label": f"Memory #{memory_row['id']}",
                    "href": f"/records/{memory_row['id']}",
                }
                memories.append(memory)
            person_record = self._person(row, connection)
            topic_records = [self._topic(item) for item in topics]
            linked_memories = [
                memory for memory in memories
                if connection.execute(
                    "SELECT 1 FROM person_memories WHERE person_id = ? AND memory_id = ?",
                    (row["id"], memory["id"]),
                ).fetchone()
            ]
            return {
                **person_record,
                "linked_memories": linked_memories,
                "notes": note_records,
                "conversations": note_records,
                "pinned_notes": [note for note in note_records if note["pinned"]],
                "memories": memories,
                "follow_ups": [self._follow_up(item) for item in follow_ups],
                "topics": topic_records,
                "review_sheet": self._review_sheet(
                    person_record, linked_memories, note_records, topic_records
                ),
            }

    def agenda(self, on: str | date | None = None) -> list[dict[str, object]]:
        """List every open commitment, marking it overdue, due today, or upcoming."""
        today = _iso_date(on) if on is not None else date.today().isoformat()
        with self.memories._connection() as connection:
            rows = connection.execute(
                """SELECT follow_ups.*, coalesce(people.display_name, people.name) AS person_name FROM follow_ups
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
