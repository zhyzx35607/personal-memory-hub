"""SQLite storage for contact context, linked memories, and conversation topics."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone

from memory_hub.store import MemoryStore


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_aliases(aliases: Iterable[str] | str | None) -> list[str]:
    if aliases is None:
        return []
    values = [aliases] if isinstance(aliases, str) else aliases
    unique = {alias.strip().casefold(): alias.strip() for alias in values if alias.strip()}
    return sorted(unique.values(), key=str.casefold)


class ContactContextStore:
    """Store manually curated contacts and their references to existing memories."""

    def __init__(self, memories: MemoryStore):
        self.memories = memories
        with self.memories._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS contact_context_contacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS contact_context_aliases (
                    alias TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    contact_id INTEGER NOT NULL REFERENCES contact_context_contacts(id)
                        ON DELETE CASCADE,
                    PRIMARY KEY (contact_id, alias)
                );
                CREATE TABLE IF NOT EXISTS contact_context_memories (
                    contact_id INTEGER NOT NULL REFERENCES contact_context_contacts(id)
                        ON DELETE CASCADE,
                    memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    linked_at TEXT NOT NULL,
                    PRIMARY KEY (contact_id, memory_id)
                );
                CREATE TABLE IF NOT EXISTS contact_context_topics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    contact_id INTEGER NOT NULL REFERENCES contact_context_contacts(id)
                        ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS contact_context_topics_by_contact
                    ON contact_context_topics(contact_id, created_at, id);
                """
            )

    @staticmethod
    def _contact_row(
        connection: sqlite3.Connection, contact_id: int | str
    ) -> sqlite3.Row | None:
        try:
            identifier = int(contact_id)
        except (TypeError, ValueError):
            return None
        return connection.execute(
            "SELECT * FROM contact_context_contacts WHERE id = ?", (identifier,)
        ).fetchone()

    @staticmethod
    def _aliases(connection: sqlite3.Connection, contact_id: int) -> list[str]:
        rows = connection.execute(
            """SELECT alias FROM contact_context_aliases
               WHERE contact_id = ? ORDER BY alias COLLATE NOCASE""",
            (contact_id,),
        ).fetchall()
        return [row["alias"] for row in rows]

    @staticmethod
    def _topics(connection: sqlite3.Connection, contact_id: int) -> list[dict[str, object]]:
        rows = connection.execute(
            """SELECT * FROM contact_context_topics WHERE contact_id = ?
               ORDER BY created_at, id""",
            (contact_id,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "text": row["text"],
                "done": row["completed_at"] is not None,
                "created_at": row["created_at"],
                "completed_at": row["completed_at"],
            }
            for row in rows
        ]

    @staticmethod
    def _memories(connection: sqlite3.Connection, contact_id: int) -> list[dict[str, object]]:
        rows = connection.execute(
            """SELECT notes.*, contact_context_memories.linked_at
               FROM notes
               JOIN contact_context_memories
                 ON contact_context_memories.memory_id = notes.id
               WHERE contact_context_memories.contact_id = ?
               ORDER BY notes.created_at DESC, notes.id DESC""",
            (contact_id,),
        ).fetchall()
        result: list[dict[str, object]] = []
        for row in rows:
            record = MemoryStore._note(row, connection)
            record["linked_at"] = row["linked_at"]
            record["source_ref"] = {
                "label": f"记忆 #{row['id']}",
                "href": f"/records/{row['id']}",
            }
            result.append(record)
        return result

    @classmethod
    def _contact(cls, row: sqlite3.Row, connection: sqlite3.Connection) -> dict[str, object]:
        contact_id = row["id"]
        return {
            "id": contact_id,
            "name": row["name"],
            "aliases": cls._aliases(connection, contact_id),
            "notes": row["notes"],
            "memories": cls._memories(connection, contact_id),
            "topics": cls._topics(connection, contact_id),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_contacts(self, query: str = "") -> list[dict[str, object]]:
        value = query.strip()
        with self.memories._connection() as connection:
            if value:
                pattern = "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                rows = connection.execute(
                    """SELECT DISTINCT contact_context_contacts.*
                       FROM contact_context_contacts
                       LEFT JOIN contact_context_aliases
                         ON contact_context_aliases.contact_id = contact_context_contacts.id
                       WHERE contact_context_contacts.name LIKE ? COLLATE NOCASE ESCAPE '!'
                          OR contact_context_contacts.notes LIKE ? COLLATE NOCASE ESCAPE '!'
                          OR contact_context_aliases.alias LIKE ? COLLATE NOCASE ESCAPE '!'
                       ORDER BY contact_context_contacts.name COLLATE NOCASE,
                                contact_context_contacts.id""",
                    (pattern, pattern, pattern),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT * FROM contact_context_contacts
                       ORDER BY name COLLATE NOCASE, id"""
                ).fetchall()
            return [self._contact(row, connection) for row in rows]

    def get_contact(self, contact_id: int | str) -> dict[str, object] | None:
        with self.memories._connection() as connection:
            row = self._contact_row(connection, contact_id)
            return self._contact(row, connection) if row is not None else None

    def create_contact(
        self, name: str, aliases: Iterable[str] | str | None = None, notes: str = ""
    ) -> dict[str, object]:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("联系人姓名不能为空")
        cleaned_notes = notes.strip()
        now = _timestamp()
        with self.memories._connection() as connection:
            cursor = connection.execute(
                """INSERT INTO contact_context_contacts(name, notes, created_at, updated_at)
                   VALUES (?, ?, ?, ?)""",
                (cleaned_name, cleaned_notes, now, now),
            )
            contact_id = cursor.lastrowid
            self._set_aliases(connection, contact_id, aliases)
            row = connection.execute(
                "SELECT * FROM contact_context_contacts WHERE id = ?", (contact_id,)
            ).fetchone()
            return self._contact(row, connection)

    def update_contact(
        self,
        contact_id: int | str,
        *,
        name: str | None = None,
        aliases: Iterable[str] | str | None = None,
        notes: str | None = None,
    ) -> dict[str, object] | None:
        with self.memories._connection() as connection:
            row = self._contact_row(connection, contact_id)
            if row is None:
                return None
            updates: list[str] = []
            values: list[object] = []
            if name is not None:
                cleaned_name = name.strip()
                if not cleaned_name:
                    raise ValueError("联系人姓名不能为空")
                updates.append("name = ?")
                values.append(cleaned_name)
            if notes is not None:
                updates.append("notes = ?")
                values.append(notes.strip())
            if updates or aliases is not None:
                updates.append("updated_at = ?")
                values.append(_timestamp())
                values.append(row["id"])
                connection.execute(
                    f"UPDATE contact_context_contacts SET {', '.join(updates)} WHERE id = ?",
                    values,
                )
            if aliases is not None:
                self._set_aliases(connection, row["id"], aliases)
            refreshed = connection.execute(
                "SELECT * FROM contact_context_contacts WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._contact(refreshed, connection)

    @staticmethod
    def _set_aliases(
        connection: sqlite3.Connection,
        contact_id: int,
        aliases: Iterable[str] | str | None,
    ) -> None:
        connection.execute(
            "DELETE FROM contact_context_aliases WHERE contact_id = ?", (contact_id,)
        )
        try:
            connection.executemany(
                "INSERT INTO contact_context_aliases(alias, contact_id) VALUES (?, ?)",
                [(alias, contact_id) for alias in _clean_aliases(aliases)],
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("别名已被其他联系人使用") from error

    def link_memory(
        self, contact_id: int | str, memory_id: int | str
    ) -> dict[str, object] | None:
        with self.memories._connection() as connection:
            contact = self._contact_row(connection, contact_id)
            if contact is None:
                return None
            try:
                identifier = int(memory_id)
            except (TypeError, ValueError) as error:
                raise ValueError("记忆编号必须是整数") from error
            exists = connection.execute("SELECT 1 FROM notes WHERE id = ?", (identifier,)).fetchone()
            if exists is None:
                raise ValueError(f"找不到记忆 #{identifier}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO contact_context_memories(contact_id, memory_id, linked_at)
                   VALUES (?, ?, ?)""",
                (contact["id"], identifier, _timestamp()),
            )
            if cursor.rowcount:
                self._touch(connection, contact["id"], _timestamp())
            return self._read_contact(connection, contact["id"])

    def unlink_memory(
        self, contact_id: int | str, memory_id: int | str
    ) -> dict[str, object] | None:
        with self.memories._connection() as connection:
            contact = self._contact_row(connection, contact_id)
            if contact is None:
                return None
            try:
                identifier = int(memory_id)
            except (TypeError, ValueError) as error:
                raise ValueError("记忆编号必须是整数") from error
            cursor = connection.execute(
                """DELETE FROM contact_context_memories
                   WHERE contact_id = ? AND memory_id = ?""",
                (contact["id"], identifier),
            )
            if cursor.rowcount:
                self._touch(connection, contact["id"], _timestamp())
            return self._read_contact(connection, contact["id"])

    def add_topic(self, contact_id: int | str, text: str) -> dict[str, object] | None:
        cleaned_text = text.strip()
        if not cleaned_text:
            raise ValueError("待聊话题不能为空")
        with self.memories._connection() as connection:
            contact = self._contact_row(connection, contact_id)
            if contact is None:
                return None
            now = _timestamp()
            connection.execute(
                """INSERT INTO contact_context_topics
                   (contact_id, text, created_at, completed_at, updated_at)
                   VALUES (?, ?, ?, NULL, ?)""",
                (contact["id"], cleaned_text, now, now),
            )
            self._touch(connection, contact["id"], now)
            return self._read_contact(connection, contact["id"])

    def update_topic(
        self,
        contact_id: int | str,
        topic_id: int | str,
        *,
        text: str | None = None,
        done: bool | None = None,
    ) -> dict[str, object] | None:
        with self.memories._connection() as connection:
            contact = self._contact_row(connection, contact_id)
            if contact is None:
                return None
            try:
                identifier = int(topic_id)
            except (TypeError, ValueError):
                return None
            topic = connection.execute(
                """SELECT * FROM contact_context_topics
                   WHERE id = ? AND contact_id = ?""",
                (identifier, contact["id"]),
            ).fetchone()
            if topic is None:
                return None
            updates: list[str] = []
            values: list[object] = []
            if text is not None:
                cleaned_text = text.strip()
                if not cleaned_text:
                    raise ValueError("待聊话题不能为空")
                updates.append("text = ?")
                values.append(cleaned_text)
            if done is not None:
                updates.append("completed_at = ?")
                values.append(_timestamp() if done else None)
            if updates:
                now = _timestamp()
                updates.append("updated_at = ?")
                values.extend((now, identifier, contact["id"]))
                connection.execute(
                    f"UPDATE contact_context_topics SET {', '.join(updates)} "
                    "WHERE id = ? AND contact_id = ?",
                    values,
                )
                self._touch(connection, contact["id"], now)
            return self._read_contact(connection, contact["id"])

    def delete_topic(self, contact_id: int | str, topic_id: int | str) -> bool | None:
        with self.memories._connection() as connection:
            contact = self._contact_row(connection, contact_id)
            if contact is None:
                return None
            try:
                identifier = int(topic_id)
            except (TypeError, ValueError):
                return False
            cursor = connection.execute(
                """DELETE FROM contact_context_topics
                   WHERE id = ? AND contact_id = ?""",
                (identifier, contact["id"]),
            )
            if cursor.rowcount:
                self._touch(connection, contact["id"], _timestamp())
            return cursor.rowcount > 0

    def brief(self, contact_id: int | str) -> str | None:
        contact = self.get_contact(contact_id)
        if contact is None:
            return None
        lines = [f"# {contact['name']}：交流前回顾"]
        if contact["aliases"]:
            lines.extend(("", f"别名：{'、'.join(contact['aliases'])}"))
        if contact["notes"]:
            lines.extend(("", "## 联系人备注", "", str(contact["notes"])))
        topics = [topic for topic in contact["topics"] if not topic["done"]]
        lines.extend(("", "## 待聊话题", ""))
        if topics:
            lines.extend(f"- [ ] {topic['text']}" for topic in topics)
        else:
            lines.append("暂无待聊话题。")
        lines.extend(("", "## 关联记忆", ""))
        memories = contact["memories"]
        if memories:
            for memory in memories:
                title = memory["title"] or f"记忆 #{memory['id']}"
                lines.extend(
                    (
                        f"### {title}（{memory['created_at'][:10]}）",
                        "",
                        str(memory["content"]),
                        "",
                        f"[查看原文]({memory['source_ref']['href']})",
                        "",
                    )
                )
            while lines and not lines[-1]:
                lines.pop()
        else:
            lines.append("暂无关联记忆。")
        return "\n".join(lines)

    @classmethod
    def _read_contact(
        cls, connection: sqlite3.Connection, contact_id: int
    ) -> dict[str, object]:
        row = connection.execute(
            "SELECT * FROM contact_context_contacts WHERE id = ?", (contact_id,)
        ).fetchone()
        return cls._contact(row, connection)

    @staticmethod
    def _touch(connection: sqlite3.Connection, contact_id: int, timestamp: str) -> None:
        connection.execute(
            "UPDATE contact_context_contacts SET updated_at = ? WHERE id = ?",
            (timestamp, contact_id),
        )
