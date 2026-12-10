"""SQLite-backed inbox items that can be reviewed and promoted to memories."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Iterator
from urllib.parse import urlparse

from memory_hub.store import MemoryStore, _search_terms, default_db_path


def _timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _tags(tags: Iterable[str] | str | None) -> list[str]:
    if tags is None:
        return []
    values = [tags] if isinstance(tags, str) else tags
    return sorted({tag.strip().casefold() for tag in values if tag.strip()})


class InboxStore:
    """Store unprocessed captures in the same SQLite database as memories."""

    def __init__(self, db_path: str | Path | None = None):
        path = db_path if db_path is not None else default_db_path()
        self.db_path = str(path) if str(path) == ":memory:" else str(Path(path).expanduser())
        self.memories = MemoryStore(self.db_path)
        self._memory_connection = self.memories._memory_connection
        if self._memory_connection is None:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS inbox_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    source_url TEXT,
                    source TEXT,
                    status TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'archived', 'promoted')),
                    captured_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    memory_id INTEGER
                );
                CREATE TABLE IF NOT EXISTS inbox_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE
                );
                CREATE TABLE IF NOT EXISTS inbox_item_tags (
                    item_id INTEGER NOT NULL REFERENCES inbox_items(id) ON DELETE CASCADE,
                    tag_id INTEGER NOT NULL REFERENCES inbox_tags(id) ON DELETE CASCADE,
                    PRIMARY KEY (item_id, tag_id)
                );
                CREATE INDEX IF NOT EXISTS inbox_items_status_date
                    ON inbox_items(status, captured_at);
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._memory_connection or sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            if connection is not self._memory_connection:
                connection.close()

    def close(self) -> None:
        """Close the memory connection retained for an in-memory database."""
        self.memories.close()
        self._memory_connection = None

    @staticmethod
    def _serialize(row: sqlite3.Row, connection: sqlite3.Connection) -> dict[str, object]:
        tag_rows = connection.execute(
            """SELECT inbox_tags.name FROM inbox_tags
               JOIN inbox_item_tags ON inbox_item_tags.tag_id = inbox_tags.id
               WHERE inbox_item_tags.item_id = ? ORDER BY inbox_tags.name COLLATE NOCASE""",
            (row["id"],),
        ).fetchall()
        captured_at = row["captured_at"]
        return {
            "id": row["id"],
            "content": row["content"],
            "tags": [tag["name"] for tag in tag_rows],
            "source_url": row["source_url"],
            "source": row["source"],
            "status": row["status"],
            "captured_at": captured_at,
            "date": str(captured_at)[:10],
            "updated_at": row["updated_at"],
            "memory_id": row["memory_id"],
        }

    def _get(self, item_id: int | str) -> dict[str, object] | None:
        try:
            identifier = int(item_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM inbox_items WHERE id = ?", (identifier,)).fetchone()
            return self._serialize(row, connection) if row is not None else None

    def get(self, item_id: int | str) -> dict[str, object] | None:
        """Return an inbox item by ID, or None when it does not exist."""
        return self._get(item_id)

    def list_items(
        self, status: str | None = "open", limit: int = 100
    ) -> list[dict[str, object]]:
        """List captures, newest first. Pass ``all`` to include every status."""
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        selected_status = status.strip().casefold() if status else "all"
        if selected_status not in {"open", "archived", "promoted", "all"}:
            raise ValueError("status must be open, archived, promoted, or all")
        with self._connection() as connection:
            if selected_status == "all":
                rows = connection.execute(
                    "SELECT * FROM inbox_items ORDER BY captured_at DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT * FROM inbox_items WHERE status = ?
                       ORDER BY captured_at DESC, id DESC LIMIT ?""",
                    (selected_status, limit),
                ).fetchall()
            return [self._serialize(row, connection) for row in rows]

    def summary(self, limit: int = 3) -> dict[str, object]:
        """Return the open-item count and newest captures for the home page."""
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with self._connection() as connection:
            open_count = connection.execute(
                "SELECT COUNT(*) FROM inbox_items WHERE status = 'open'"
            ).fetchone()[0]
            rows = connection.execute(
                """SELECT * FROM inbox_items WHERE status = 'open'
                   ORDER BY captured_at DESC, id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return {
                "open_count": int(open_count),
                "recent": [self._serialize(row, connection) for row in rows],
            }

    @staticmethod
    def _save_tags(connection: sqlite3.Connection, item_id: int, tags: Iterable[str] | str | None) -> None:
        connection.execute("DELETE FROM inbox_item_tags WHERE item_id = ?", (item_id,))
        for tag in _tags(tags):
            connection.execute("INSERT OR IGNORE INTO inbox_tags(name) VALUES (?)", (tag,))
            tag_id = connection.execute(
                "SELECT id FROM inbox_tags WHERE name = ?", (tag,)
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO inbox_item_tags(item_id, tag_id) VALUES (?, ?)",
                (item_id, tag_id),
            )

    def capture(
        self,
        content: str,
        tags: Iterable[str] | str | None = None,
        source_url: str | None = None,
        source: str | None = None,
        captured_at: str | None = None,
    ) -> dict[str, object]:
        """Capture text or a URL, retaining optional source details and tags."""
        content = content.strip()
        if not content:
            raise ValueError("inbox content cannot be empty")
        source_url = source_url.strip() if source_url and source_url.strip() else None
        if source_url is None:
            parsed = urlparse(content)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                source_url = content
        source = source.strip() if source and source.strip() else None
        timestamp = captured_at or _timestamp()
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("captured_at must be an ISO date or timestamp") from error
        with self._connection() as connection:
            cursor = connection.execute(
                """INSERT INTO inbox_items(content, source_url, source, captured_at, updated_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (content, source_url, source, timestamp, timestamp),
            )
            item_id = int(cursor.lastrowid)
            self._save_tags(connection, item_id, tags)
            row = connection.execute("SELECT * FROM inbox_items WHERE id = ?", (item_id,)).fetchone()
            return self._serialize(row, connection)

    def review(self, on: str | date = "today", limit: int = 100) -> list[dict[str, object]]:
        """List open captures for a day, with matching searchable memories."""
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if on == "today":
            selected_date = date.today().isoformat()
        else:
            try:
                selected_date = date.fromisoformat(on).isoformat() if isinstance(on, str) else on.isoformat()
            except ValueError as error:
                raise ValueError("review dates must use YYYY-MM-DD format or 'today'") from error
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT * FROM inbox_items WHERE status = 'open'
                   AND substr(captured_at, 1, 10) = ?
                   ORDER BY captured_at, id LIMIT ?""",
                (selected_date, limit),
            ).fetchall()
            items = [self._serialize(row, connection) for row in rows]

        for item in items:
            item["related_memories"] = self._related_memories(str(item["content"]))
        return items

    def _related_memories(self, content: str, limit: int = 5) -> list[dict[str, object]]:
        terms = list(dict.fromkeys(_search_terms(content)))[:8]
        if not terms:
            return []

        suggestions: dict[int, tuple[dict[str, object], int]] = {}
        for match in self.memories.search(content, limit=20):
            if match.get("record_type") != "inbox":
                suggestions[int(match["id"])] = (match, len(terms))
        for term in terms:
            for match in self.memories.search(term, limit=20):
                if match.get("record_type") == "inbox":
                    continue
                identifier = int(match["id"])
                previous = suggestions.get(identifier)
                if previous is None:
                    suggestions[identifier] = (match, 1)
                else:
                    suggestions[identifier] = (previous[0], previous[1] + 1)

        ranked = sorted(suggestions.values(), key=lambda value: -value[1])
        return [match for match, _ in ranked[:limit]]

    def _change_open(self, item_id: int | str, *, content: str | None = None,
                     tags: Iterable[str] | str | None = None, status: str | None = None
                     ) -> dict[str, object] | None:
        try:
            identifier = int(item_id)
        except (TypeError, ValueError):
            return None
        if content is not None:
            cleaned = content.strip()
            if not cleaned:
                raise ValueError("inbox content cannot be empty")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM inbox_items WHERE id = ?", (identifier,)
            ).fetchone()
            if row is None:
                return None
            if row["status"] != "open":
                raise ValueError("only open inbox items can be changed")
            assignments = ["updated_at = ?"]
            parameters: list[object] = [_timestamp()]
            if content is not None:
                assignments.append("content = ?")
                parameters.append(cleaned)
            if status is not None:
                assignments.append("status = ?")
                parameters.append(status)
            parameters.append(identifier)
            updated = connection.execute(
                f"UPDATE inbox_items SET {', '.join(assignments)} WHERE id = ? AND status = 'open'",
                parameters,
            )
            if updated.rowcount == 0:
                return None
            if tags is not None:
                self._save_tags(connection, identifier, tags)
            row = connection.execute(
                "SELECT * FROM inbox_items WHERE id = ?", (identifier,)
            ).fetchone()
            return self._serialize(row, connection)

    def edit(self, item_id: int | str, content: str) -> dict[str, object] | None:
        """Replace the text of an open inbox item."""
        return self._change_open(item_id, content=content)

    def tag(self, item_id: int | str, tags: Iterable[str] | str | None) -> dict[str, object] | None:
        """Replace the tags on an open inbox item."""
        return self._change_open(item_id, tags=tags)

    def batch_tag(
        self, item_ids: Iterable[int | str], tags: Iterable[str] | str | None
    ) -> list[dict[str, object]]:
        """Add tags to each selected open item, keeping its existing tags."""
        identifiers = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not identifiers:
            return []
        additions = _tags(tags)
        placeholders = ", ".join("?" for _ in identifiers)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                f"SELECT * FROM inbox_items WHERE status = 'open' AND id IN ({placeholders})",
                identifiers,
            ).fetchall()
            by_id = {int(row["id"]): row for row in rows}
            updated = []
            for identifier in identifiers:
                row = by_id.get(identifier)
                if row is None:
                    continue
                existing = self._serialize(row, connection)["tags"]
                self._save_tags(connection, identifier, [*existing, *additions])
                connection.execute(
                    "UPDATE inbox_items SET updated_at = ? WHERE id = ? AND status = 'open'",
                    (_timestamp(), identifier),
                )
                updated_row = connection.execute(
                    "SELECT * FROM inbox_items WHERE id = ?", (identifier,)
                ).fetchone()
                updated.append(self._serialize(updated_row, connection))
            return updated

    def discard(self, item_id: int | str) -> bool:
        """Permanently remove an open capture and its inbox-tag links."""
        try:
            identifier = int(item_id)
        except (TypeError, ValueError):
            return False
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            result = connection.execute(
                "DELETE FROM inbox_items WHERE id = ? AND status = 'open'", (identifier,)
            )
            return result.rowcount > 0

    def archive(self, item_id: int | str) -> dict[str, object] | None:
        """Archive an open inbox item so it leaves the daily review."""
        return self._change_open(item_id, status="archived")

    def promote(
        self,
        item_id: int | str,
        title: str | None = None,
        tags: Iterable[str] | str | None = None,
    ) -> dict[str, object] | None:
        """Turn an open capture into a searchable memory and retain its link."""
        try:
            identifier = int(item_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            item = connection.execute(
                "SELECT * FROM inbox_items WHERE id = ?", (identifier,)
            ).fetchone()
            if item is None:
                return None
            if item["status"] == "promoted":
                memory_row = connection.execute(
                    "SELECT * FROM notes WHERE id = ?", (item["memory_id"],)
                ).fetchone()
                return self.memories._note(memory_row, connection) if memory_row is not None else None
            if item["status"] != "open":
                raise ValueError("only open inbox items can be promoted")

            content = str(item["content"]).strip()
            if not content:
                raise ValueError("memory content cannot be empty")
            clean_title = title.strip() if title and title.strip() else None
            now = _timestamp()
            captured_at = str(item["captured_at"])
            cursor = connection.execute(
                """INSERT INTO notes(title, content, created_at, updated_at, people_json, project,
                       record_type, source_url) VALUES (?, ?, ?, ?, '[]', NULL, 'note', ?)""",
                (clean_title, content, captured_at, now, item["source_url"]),
            )
            memory_id = int(cursor.lastrowid)
            self.memories._save_tags(
                connection,
                memory_id,
                self._serialize(item, connection)["tags"] if tags is None else tags,
            )
            connection.execute(
                """UPDATE inbox_items SET status = 'promoted', memory_id = ?, updated_at = ?
                   WHERE id = ? AND status = 'open'""",
                (memory_id, now, identifier),
            )
            memory_row = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (memory_id,)
            ).fetchone()
            return self.memories._note(memory_row, connection)
