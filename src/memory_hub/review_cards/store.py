"""SQLite 复习卡片存储。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from memory_hub.store import MemoryStore

_INTERVALS = (1, 3, 7, 14, 30)
_STATUSES = ("all", "due", "scheduled", "paused")


def _today(value: date | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if not isinstance(value, date):
        raise TypeError("today must be a date")
    return value


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}不能为空")
    return value.strip()


class ReviewCardStore:
    """在记忆库现有 SQLite 数据库中保存复习卡片。"""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        memory_store: MemoryStore | None = None,
    ):
        if memory_store is not None and db_path is not None:
            raise ValueError("provide either db_path or memory_store")
        self._owns_memory_store = memory_store is None
        self._memory_store = memory_store or MemoryStore(db_path)
        self.db_path = self._memory_store.db_path
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS review_cards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    excerpt TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    due_on TEXT NOT NULL,
                    interval_days INTEGER NOT NULL DEFAULT 1,
                    review_count INTEGER NOT NULL DEFAULT 0,
                    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS review_cards_due_idx
                    ON review_cards(paused, due_on, id);
                CREATE INDEX IF NOT EXISTS review_cards_note_idx
                    ON review_cards(note_id, id);
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._memory_store._memory_connection
        if connection is None:
            connection = sqlite3.connect(self.db_path, timeout=30)
            close_connection = True
        else:
            close_connection = False
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            if close_connection:
                connection.close()

    def close(self) -> None:
        """关闭内存数据库连接。"""
        if self._owns_memory_store:
            self._memory_store.close()

    @staticmethod
    def _card(
        row: sqlite3.Row, today: date, tags: list[str] | None = None
    ) -> dict[str, object]:
        due_on = row["due_on"]
        status = (
            "paused"
            if row["paused"]
            else "due"
            if due_on <= today.isoformat()
            else "scheduled"
        )
        return {
            "id": row["id"],
            "note_id": row["note_id"],
            "excerpt": row["excerpt"],
            "question": row["question"],
            "answer": row["answer"],
            "due_on": row["due_on"],
            "interval_days": row["interval_days"],
            "review_count": row["review_count"],
            "paused": bool(row["paused"]),
            "status": status,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "title": row["title"],
            "source_content": row["content"],
            "record_type": row["record_type"],
            "source_url": row["source_url"],
            "tags": tags or [],
        }

    @classmethod
    def _select(
        cls,
        connection: sqlite3.Connection,
        where: str,
        values: tuple[object, ...],
        today: date | None = None,
    ):
        rows = connection.execute(
            """SELECT review_cards.*, notes.title, notes.content, notes.record_type, notes.source_url
               FROM review_cards JOIN notes ON notes.id = review_cards.note_id """
            + where,
            values,
        ).fetchall()
        current_day = _today(today)
        note_ids = sorted({int(row["note_id"]) for row in rows})
        tags_by_note: dict[int, list[str]] = {}
        if note_ids:
            placeholders = ", ".join("?" for _ in note_ids)
            tag_rows = connection.execute(
                f"""SELECT note_tags.note_id, tags.name
                    FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                    WHERE note_tags.note_id IN ({placeholders})
                    ORDER BY tags.name COLLATE NOCASE""",
                note_ids,
            ).fetchall()
            for tag_row in tag_rows:
                tags_by_note.setdefault(int(tag_row["note_id"]), []).append(tag_row["name"])
        return [
            cls._card(row, current_day, tags_by_note.get(int(row["note_id"]), []))
            for row in rows
        ]

    @staticmethod
    def _status_where(status: str, day: str) -> tuple[str, tuple[object, ...]]:
        if status == "upcoming":
            status = "scheduled"
        if status not in _STATUSES:
            raise ValueError("status must be one of: all, due, scheduled, paused")
        if status == "due":
            return "review_cards.paused = 0 AND review_cards.due_on <= ?", (day,)
        if status == "scheduled":
            return "review_cards.paused = 0 AND review_cards.due_on > ?", (day,)
        if status == "paused":
            return "review_cards.paused = 1", ()
        return "1 = 1", ()

    def create(
        self,
        note_id: int,
        excerpt: str,
        question: str,
        answer: str,
        today: date | None = None,
    ) -> dict[str, object]:
        excerpt = _text(excerpt, "摘录")
        question = _text(question, "问题")
        answer = _text(answer, "答案")
        current_day = _today(today)
        now = _timestamp()
        with self._connection() as connection:
            note = connection.execute("SELECT id FROM notes WHERE id = ?", (note_id,)).fetchone()
            if note is None:
                raise LookupError(f"找不到编号为 {note_id} 的记忆")
            cursor = connection.execute(
                """INSERT INTO review_cards
                       (note_id, excerpt, question, answer, due_on, interval_days,
                        review_count, paused, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 1, 0, 0, ?, ?)""",
                (note_id, excerpt, question, answer, current_day.isoformat(), now, now),
            )
            return self._select(
                connection,
                "WHERE review_cards.id = ?",
                (cursor.lastrowid,),
                current_day,
            )[0]

    def get(self, card_id: int, today: date | None = None) -> dict[str, object] | None:
        with self._connection() as connection:
            cards = self._select(connection, "WHERE review_cards.id = ?", (card_id,), today)
            return cards[0] if cards else None

    def for_note(
        self,
        note_id: int,
        status: str = "all",
        today: date | None = None,
        tag: str | None = None,
    ) -> list[dict[str, object]]:
        day = _today(today)
        status_where, values = self._status_where(status, day.isoformat())
        tag_where, tag_values = self._tag_where(tag)
        with self._connection() as connection:
            return self._select(
                connection,
                f"WHERE review_cards.note_id = ? AND {status_where}{tag_where} "
                "ORDER BY review_cards.id",
                (note_id, *values, *tag_values),
                day,
            )

    def list(
        self,
        status: str = "all",
        today: date | None = None,
        tag: str | None = None,
    ) -> list[dict[str, object]]:
        """List cards by review state and, optionally, an exact source-memory tag."""
        day = _today(today)
        status_where, values = self._status_where(status, day.isoformat())
        tag_where, tag_values = self._tag_where(tag)
        with self._connection() as connection:
            return self._select(
                connection,
                f"WHERE {status_where}{tag_where} ORDER BY review_cards.due_on, review_cards.id",
                (*values, *tag_values),
                day,
            )

    @staticmethod
    def _tag_where(tag: str | None) -> tuple[str, tuple[object, ...]]:
        if tag is None or not tag.strip():
            return "", ()
        return (
            " AND EXISTS (SELECT 1 FROM note_tags "
            "JOIN tags ON tags.id = note_tags.tag_id "
            "WHERE note_tags.note_id = review_cards.note_id AND tags.name = ?)",
            (tag.strip(),),
        )

    def tags(self) -> list[str]:
        """Return tags on memories that have at least one review card."""
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT DISTINCT tags.name
                   FROM tags JOIN note_tags ON note_tags.tag_id = tags.id
                   JOIN review_cards ON review_cards.note_id = note_tags.note_id
                   ORDER BY tags.name COLLATE NOCASE"""
            ).fetchall()
            return [row["name"] for row in rows]

    def due(self, today: date | None = None) -> list[dict[str, object]]:
        return self.list("due", today)

    def count_due(self, today: date | None = None) -> int:
        day = _today(today).isoformat()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT count(*) FROM review_cards WHERE paused = 0 AND due_on <= ?", (day,)
            ).fetchone()
            return int(row[0])

    def next_due_on(self, today: date | None = None) -> str | None:
        day = _today(today).isoformat()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT min(due_on) FROM review_cards WHERE paused = 0 AND due_on > ?", (day,)
            ).fetchone()
            return row[0]

    def answer(
        self, card_id: int, remembered: bool, today: date | None = None
    ) -> dict[str, object]:
        if not isinstance(remembered, bool):
            raise TypeError("remembered must be a boolean")
        current_day = _today(today)
        now = _timestamp()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT review_count, due_on, paused FROM review_cards WHERE id = ?", (card_id,)
            ).fetchone()
            if row is None:
                raise LookupError(f"找不到编号为 {card_id} 的复习卡")
            if row["paused"] or row["due_on"] > current_day.isoformat():
                raise ValueError("只有未暂停且已到期的复习卡可以评分")
            if remembered:
                review_count = row["review_count"] + 1
                interval = _INTERVALS[min(review_count - 1, len(_INTERVALS) - 1)]
            else:
                review_count = 0
                interval = _INTERVALS[0]
            due_on = (current_day + timedelta(days=interval)).isoformat()
            connection.execute(
                """UPDATE review_cards SET due_on = ?, interval_days = ?, review_count = ?,
                       updated_at = ? WHERE id = ?""",
                (due_on, interval, review_count, now, card_id),
            )
            return self._select(
                connection, "WHERE review_cards.id = ?", (card_id,), current_day
            )[0]

    def update(
        self,
        card_id: int,
        question: str | None = None,
        answer: str | None = None,
        excerpt: str | None = None,
    ) -> dict[str, object]:
        updates: list[str] = []
        values: list[object] = []
        for field, value in (("question", question), ("answer", answer), ("excerpt", excerpt)):
            if value is not None:
                updates.append(f"{field} = ?")
                labels = {"question": "问题", "answer": "答案", "excerpt": "摘录"}
                values.append(_text(value, labels[field]))
        if updates:
            values.extend((_timestamp(), card_id))
            with self._connection() as connection:
                cursor = connection.execute(
                    f"UPDATE review_cards SET {', '.join(updates)}, updated_at = ? WHERE id = ?",
                    values,
                )
                if cursor.rowcount == 0:
                    raise LookupError(f"找不到编号为 {card_id} 的复习卡")
                return self._select(connection, "WHERE review_cards.id = ?", (card_id,))[0]
        card = self.get(card_id)
        if card is None:
            raise LookupError(f"找不到编号为 {card_id} 的复习卡")
        return card

    def set_paused(self, card_id: int, paused: bool) -> dict[str, object]:
        if not isinstance(paused, bool):
            raise TypeError("paused must be a boolean")
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE review_cards SET paused = ?, updated_at = ? WHERE id = ?",
                (int(paused), _timestamp(), card_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"找不到编号为 {card_id} 的复习卡")
            return self._select(connection, "WHERE review_cards.id = ?", (card_id,))[0]

    def delete(self, card_id: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM review_cards WHERE id = ?", (card_id,))
            return cursor.rowcount > 0
