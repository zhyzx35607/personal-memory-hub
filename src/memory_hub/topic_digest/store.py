"""SQLite storage for editable topic summaries and their source memories."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from memory_hub.store import MemoryStore


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TopicDigestStore:
    """Persist Markdown summaries with ordered, navigable memory citations."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        memory_store: MemoryStore | None = None,
    ):
        self._owns_memory_store = memory_store is None
        self.memories = memory_store or MemoryStore(db_path)
        self.db_path = self.memories.db_path
        with self.memories._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS topic_digests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS topic_digest_memories (
                    digest_id INTEGER NOT NULL REFERENCES topic_digests(id) ON DELETE CASCADE,
                    memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    PRIMARY KEY (digest_id, memory_id),
                    UNIQUE (digest_id, position)
                );
                CREATE INDEX IF NOT EXISTS topic_digests_updated
                    ON topic_digests(updated_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS topic_digest_memories_memory
                    ON topic_digest_memories(memory_id);
                """
            )

    def close(self) -> None:
        """Close the retained in-memory database connection, when owned here."""
        if self._owns_memory_store:
            self.memories.close()

    @staticmethod
    def _identifier(value: int | str) -> int:
        if isinstance(value, bool):
            raise ValueError("摘要编号必须是正整数")
        if isinstance(value, str) and value.isascii() and value.isdigit():
            identifier = int(value)
        elif isinstance(value, int):
            identifier = value
        else:
            raise ValueError("摘要编号必须是正整数")
        if identifier < 1:
            raise ValueError("摘要编号必须是正整数")
        return identifier

    @staticmethod
    def _clean_memory_ids(memory_ids: Iterable[int | str]) -> list[int]:
        if isinstance(memory_ids, (str, bytes)):
            raise ValueError("引用记忆编号必须是列表")
        selected: list[int] = []
        for value in memory_ids:
            if isinstance(value, bool):
                raise ValueError("记忆编号必须是正整数")
            if isinstance(value, str) and value.isascii() and value.isdigit():
                identifier = int(value)
            elif isinstance(value, int):
                identifier = value
            else:
                raise ValueError("记忆编号必须是正整数")
            if identifier < 1:
                raise ValueError("记忆编号必须是正整数")
            if identifier not in selected:
                selected.append(identifier)
        return selected

    @staticmethod
    def _title(value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("摘要标题不能为空")
        return value.strip()

    def _save_memories(
        self, connection: sqlite3.Connection, digest_id: int, memory_ids: list[int]
    ) -> None:
        if memory_ids:
            placeholders = ",".join("?" for _ in memory_ids)
            found = {
                row["id"]
                for row in connection.execute(
                    f"SELECT id FROM notes WHERE id IN ({placeholders})", memory_ids
                )
            }
            missing = [identifier for identifier in memory_ids if identifier not in found]
            if missing:
                raise ValueError("找不到记忆 " + ", ".join(f"#{item}" for item in missing))
        connection.execute("DELETE FROM topic_digest_memories WHERE digest_id = ?", (digest_id,))
        connection.executemany(
            """INSERT INTO topic_digest_memories(digest_id, memory_id, position)
               VALUES (?, ?, ?)""",
            [(digest_id, memory_id, position) for position, memory_id in enumerate(memory_ids)],
        )

    @staticmethod
    def _digest_row(connection: sqlite3.Connection, digest_id: int) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM topic_digests WHERE id = ?", (digest_id,)
        ).fetchone()

    @staticmethod
    def _digest(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, object]:
        memories = []
        for link in connection.execute(
            """SELECT notes.* FROM topic_digest_memories
               JOIN notes ON notes.id = topic_digest_memories.memory_id
               WHERE topic_digest_memories.digest_id = ?
               ORDER BY topic_digest_memories.position""",
            (row["id"],),
        ):
            memory = MemoryStore._note(link, connection)
            memory["href"] = f"/records/{memory['id']}"
            memories.append(memory)
        return {
            "id": row["id"],
            "title": row["title"],
            "body": row["body"],
            "memory_ids": [memory["id"] for memory in memories],
            "memories": memories,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create(self, title: str, body: str, memory_ids: Iterable[int | str]) -> dict[str, object]:
        """Create a digest and preserve the supplied source-memory order."""
        title = self._title(title)
        if not isinstance(body, str):
            raise ValueError("摘要正文必须是文本")
        selected = self._clean_memory_ids(memory_ids)
        now = _timestamp()
        with self.memories._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO topic_digests(title, body, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, body, now, now),
            )
            digest_id = int(cursor.lastrowid)
            self._save_memories(connection, digest_id, selected)
            row = self._digest_row(connection, digest_id)
            return self._digest(connection, row)

    def get(self, digest_id: int | str) -> dict[str, object] | None:
        """Return a digest with current source-memory details, or None if missing."""
        try:
            identifier = self._identifier(digest_id)
        except ValueError:
            return None
        with self.memories._connection() as connection:
            row = self._digest_row(connection, identifier)
            return self._digest(connection, row) if row is not None else None

    def update(
        self,
        digest_id: int | str,
        *,
        title: str | None = None,
        body: str | None = None,
        memory_ids: Iterable[int | str] | None = None,
    ) -> dict[str, object] | None:
        """Update supplied editable fields and optionally replace citations."""
        identifier = self._identifier(digest_id)
        if title is not None:
            title = self._title(title)
        if body is not None and not isinstance(body, str):
            raise ValueError("摘要正文必须是文本")
        selected = self._clean_memory_ids(memory_ids) if memory_ids is not None else None
        with self.memories._connection() as connection:
            row = self._digest_row(connection, identifier)
            if row is None:
                return None
            if title is not None or body is not None:
                connection.execute(
                    "UPDATE topic_digests SET title = ?, body = ?, updated_at = ? WHERE id = ?",
                    (
                        title if title is not None else row["title"],
                        body if body is not None else row["body"],
                        _timestamp(),
                        identifier,
                    ),
                )
            if selected is not None:
                self._save_memories(connection, identifier, selected)
                connection.execute(
                    "UPDATE topic_digests SET updated_at = ? WHERE id = ?",
                    (_timestamp(), identifier),
                )
            updated = self._digest_row(connection, identifier)
            return self._digest(connection, updated)

    @staticmethod
    def _limit(value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 500:
            raise ValueError("摘要数量必须在 1 到 500 之间")
        return value

    def list(self, limit: int = 50) -> list[dict[str, object]]:
        """List most recently edited digests first."""
        selected_limit = self._limit(limit)
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM topic_digests ORDER BY updated_at DESC, id DESC LIMIT ?",
                (selected_limit,),
            ).fetchall()
            return [self._digest(connection, row) for row in rows]

    def search(self, query: str, limit: int = 20) -> list[dict[str, object]]:
        """Search digest titles and Markdown bodies by literal text."""
        selected_limit = self._limit(limit)
        text = query.strip() if isinstance(query, str) else ""
        if not text:
            return []
        with self.memories._connection() as connection:
            rows = connection.execute(
                """SELECT * FROM topic_digests
                   WHERE title LIKE ? COLLATE NOCASE OR body LIKE ? COLLATE NOCASE
                   ORDER BY updated_at DESC, id DESC LIMIT ?""",
                (f"%{text}%", f"%{text}%", selected_limit),
            ).fetchall()
            return [self._digest(connection, row) for row in rows]
