"""SQLite persistence for the reading queue."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from memory_hub.store import MemoryStore

STATUSES = ("todo", "reading", "done")
MAX_REVIEW_LENGTH = 1000


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReadingQueueStore:
    """Store reading status and notes for records already saved in MemoryStore."""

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
                CREATE TABLE IF NOT EXISTS reading_queue (
                    memory_id INTEGER PRIMARY KEY REFERENCES notes(id) ON DELETE CASCADE,
                    status TEXT NOT NULL DEFAULT 'todo'
                        CHECK (status IN ('todo', 'reading', 'done')),
                    progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
                    review TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS reading_queue_status_updated
                    ON reading_queue(status, updated_at DESC);
                """
            )

    def close(self) -> None:
        """Close a retained in-memory database connection, if present."""
        if self._owns_memory_store:
            self.memories.close()

    @staticmethod
    def _memory_id(value: int | str) -> int:
        try:
            identifier = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError("记忆编号必须是正整数") from error
        if identifier < 1:
            raise ValueError("记忆编号必须是正整数")
        return identifier

    @staticmethod
    def _serialize(row: sqlite3.Row) -> dict[str, object]:
        return {
            "memory_id": row["memory_id"],
            "status": row["status"],
            "progress": row["progress"],
            "review": row["review"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "title": row["title"],
            "content": row["content"],
            "record_type": row["record_type"],
            "source_url": row["source_url"],
        }

    @staticmethod
    def _joined_select() -> str:
        return """SELECT reading_queue.memory_id, reading_queue.status, reading_queue.progress,
                         reading_queue.review, reading_queue.created_at, reading_queue.updated_at,
                         notes.title, notes.content, notes.record_type, notes.source_url
                  FROM reading_queue JOIN notes ON notes.id = reading_queue.memory_id"""

    def add(self, memory_id: int | str) -> dict[str, object]:
        """Add a saved record once and return its current queue entry."""
        identifier = self._memory_id(memory_id)
        now = _timestamp()
        with self.memories._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            if exists is None:
                raise ValueError(f"找不到编号为 {identifier} 的记忆")
            connection.execute(
                "INSERT OR IGNORE INTO reading_queue(memory_id, created_at, updated_at) VALUES (?, ?, ?)",
                (identifier, now, now),
            )
            row = connection.execute(
                f"{self._joined_select()} WHERE reading_queue.memory_id = ?", (identifier,)
            ).fetchone()
            return self._serialize(row)

    def get(self, memory_id: int | str) -> dict[str, object] | None:
        """Return a queue entry by saved record ID, or None when it is not queued."""
        try:
            identifier = self._memory_id(memory_id)
        except ValueError:
            return None
        with self.memories._connection() as connection:
            row = connection.execute(
                f"{self._joined_select()} WHERE reading_queue.memory_id = ?", (identifier,)
            ).fetchone()
            return self._serialize(row) if row is not None else None

    def list(self, status: str | None = None) -> list[dict[str, object]]:
        """List queued records, optionally filtered by todo, reading, or done."""
        if status is not None:
            status = status.strip().casefold()
            if status not in STATUSES:
                raise ValueError("状态必须是 todo、reading 或 done")
        query = self._joined_select()
        parameters: tuple[object, ...] = ()
        if status is not None:
            query += " WHERE reading_queue.status = ?"
            parameters = (status,)
        query += " ORDER BY reading_queue.updated_at DESC, reading_queue.memory_id DESC"
        with self.memories._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
            return [self._serialize(row) for row in rows]

    def update(
        self,
        memory_id: int | str,
        *,
        status: str | None = None,
        progress: int | None = None,
        review: str | None = None,
    ) -> dict[str, object]:
        """Update supplied queue fields and return the changed entry."""
        identifier = self._memory_id(memory_id)
        if status is not None:
            status = status.strip().casefold()
            if status not in STATUSES:
                raise ValueError("状态必须是 todo、reading 或 done")
        if progress is not None and (
            isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 100
        ):
            raise ValueError("阅读进度必须是 0 到 100 的整数")
        if review is not None:
            if not isinstance(review, str):
                raise ValueError("短评必须是文本")
            review = review.strip()
            if len(review) > MAX_REVIEW_LENGTH:
                raise ValueError(f"短评不能超过 {MAX_REVIEW_LENGTH} 个字符")

        with self.memories._connection() as connection:
            row = connection.execute(
                f"{self._joined_select()} WHERE reading_queue.memory_id = ?", (identifier,)
            ).fetchone()
            if row is None:
                memory_exists = connection.execute(
                    "SELECT 1 FROM notes WHERE id = ?", (identifier,)
                ).fetchone()
                if memory_exists is None:
                    raise ValueError(f"找不到编号为 {identifier} 的记忆")
                raise ValueError(f"编号为 {identifier} 的记忆尚未加入待读清单")

            new_status = status if status is not None else row["status"]
            new_progress = progress if progress is not None else row["progress"]
            if new_status == "done" and progress is None:
                new_progress = 100
            new_review = review if review is not None else row["review"]
            connection.execute(
                """UPDATE reading_queue SET status = ?, progress = ?, review = ?, updated_at = ?
                   WHERE memory_id = ?""",
                (new_status, new_progress, new_review, _timestamp(), identifier),
            )
            updated = connection.execute(
                f"{self._joined_select()} WHERE reading_queue.memory_id = ?", (identifier,)
            ).fetchone()
            return self._serialize(updated)
