"""SQLite storage for personal notes and full-text search."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
import re
import sqlite3
import os
from typing import Iterable, Iterator


def default_db_path() -> Path:
    """Return the local database location, honoring the XDG data directory."""
    if db_path := os.environ.get("MEMORY_HUB_DB"):
        return Path(db_path).expanduser()
    data_home = Path.home() / ".local" / "share"
    if xdg_home := os.environ.get("XDG_DATA_HOME"):
        data_home = Path(xdg_home).expanduser()
    return data_home / "memory-hub" / "memory.db"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_tags(tags: Iterable[str] | str | None) -> list[str]:
    if tags is None:
        return []
    values = [tags] if isinstance(tags, str) else tags
    cleaned = {tag.strip().casefold() for tag in values if tag.strip()}
    return sorted(cleaned)


def _fts_query(query: str) -> str:
    # Quoting each token keeps ordinary punctuation from becoming FTS syntax.
    tokens = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
    return " AND ".join(f'"{token}"' for token in tokens)


class MemoryStore:
    """A small SQLite-backed collection of notes."""

    def __init__(self, db_path: str | Path | None = None):
        path = db_path if db_path is not None else default_db_path()
        self.db_path = str(path) if str(path) == ":memory:" else str(Path(path).expanduser())
        self._memory_connection = (
            sqlite3.connect(":memory:", timeout=30) if self.db_path == ":memory:" else None
        )
        if self._memory_connection is None:
            Path(self.db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE
                );
                CREATE TABLE IF NOT EXISTS note_tags (
                    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                    PRIMARY KEY (note_id, tag_id)
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(title, content);
                CREATE TRIGGER IF NOT EXISTS notes_fts_insert AFTER INSERT ON notes BEGIN
                    INSERT INTO notes_fts(rowid, title, content)
                    VALUES (new.id, coalesce(new.title, ''), new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS notes_fts_delete AFTER DELETE ON notes BEGIN
                    DELETE FROM notes_fts WHERE rowid = old.id;
                END;
                CREATE TRIGGER IF NOT EXISTS notes_fts_update AFTER UPDATE OF title, content ON notes BEGIN
                    DELETE FROM notes_fts WHERE rowid = old.id;
                    INSERT INTO notes_fts(rowid, title, content)
                    VALUES (new.id, coalesce(new.title, ''), new.content);
                END;
                """
            )
            connection.row_factory = sqlite3.Row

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
        """Close the retained connection used by an in-memory store."""
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None

    @staticmethod
    def _note(row: sqlite3.Row, connection: sqlite3.Connection) -> dict[str, object]:
        tag_rows = connection.execute(
            """
            SELECT tags.name
            FROM tags JOIN note_tags ON note_tags.tag_id = tags.id
            WHERE note_tags.note_id = ?
            ORDER BY tags.name COLLATE NOCASE
            """,
            (row["id"],),
        ).fetchall()
        return {
            "id": row["id"],
            "title": row["title"],
            "content": row["content"],
            "tags": [tag["name"] for tag in tag_rows],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _save_tags(connection: sqlite3.Connection, note_id: int, tags: Iterable[str] | str | None) -> None:
        connection.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
        for tag in _clean_tags(tags):
            connection.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (tag,))
            tag_id = connection.execute("SELECT id FROM tags WHERE name = ?", (tag,)).fetchone()["id"]
            connection.execute(
                "INSERT INTO note_tags(note_id, tag_id) VALUES (?, ?)", (note_id, tag_id)
            )

    def add(
        self,
        content: str,
        tags: Iterable[str] | str | None = (),
        title: str | None = None,
    ) -> dict[str, object]:
        """Add a note and return its serialized record."""
        content = content.strip()
        if not content:
            raise ValueError("note content cannot be empty")
        title = title.strip() if title and title.strip() else None
        now = _timestamp()
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, content, now, now),
            )
            note_id = cursor.lastrowid
            self._save_tags(connection, note_id, tags)
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
            return self._note(row, connection)

    def search(
        self,
        query: str = "",
        tag: str | None = None,
        limit: int = 10,
        *,
        tags: Iterable[str] | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
    ) -> list[dict[str, object]]:
        """Find notes using FTS5, optional tags, and inclusive date filters."""
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        selected_tags = _clean_tags(tags)
        if tag is not None:
            selected_tags.extend(name for name in _clean_tags(tag) if name not in selected_tags)
        after_text = self._date_filter(after)
        before_text = self._date_filter(before)
        match = _fts_query(query)
        if query.strip() and not match:
            return []

        conditions: list[str] = []
        parameters: list[object] = []
        if match:
            conditions.append("notes_fts MATCH ?")
            parameters.append(match)
        if after_text:
            conditions.append("substr(notes.created_at, 1, 10) >= ?")
            parameters.append(after_text)
        if before_text:
            conditions.append("substr(notes.created_at, 1, 10) <= ?")
            parameters.append(before_text)
        if selected_tags:
            placeholders = ", ".join("?" for _ in selected_tags)
            conditions.append(
                "notes.id IN (SELECT note_tags.note_id FROM note_tags "
                "JOIN tags ON tags.id = note_tags.tag_id "
                f"WHERE tags.name IN ({placeholders}) GROUP BY note_tags.note_id "
                "HAVING count(DISTINCT tags.name) = ?)"
            )
            parameters.extend(selected_tags)
            parameters.append(len(selected_tags))
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        with self._connection() as connection:
            if match:
                rows = connection.execute(
                    f"""
                    SELECT notes.* FROM notes_fts
                    JOIN notes ON notes.id = notes_fts.rowid
                    {where}
                    ORDER BY bm25(notes_fts), notes.created_at DESC
                    LIMIT ?
                    """,
                    (*parameters, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT notes.* FROM notes {where} "
                    "ORDER BY notes.created_at DESC LIMIT ?",
                    (*parameters, limit),
                ).fetchall()
            return [self._note(row, connection) for row in rows]

    @staticmethod
    def _date_filter(value: str | date | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = value if isinstance(value, date) else date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("dates must use YYYY-MM-DD format") from error
        return parsed.isoformat()

    def get(self, note_id: int | str) -> dict[str, object] | None:
        """Return one note by its direct identifier, or None when missing."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def edit(
        self,
        note_id: int | str,
        *,
        content: str | None = None,
        tags: Iterable[str] | str | None = None,
        title: str | None = None,
        clear_title: bool = False,
    ) -> dict[str, object] | None:
        """Update supplied note fields and return the updated record."""
        note = self.get(note_id)
        if note is None:
            return None
        assignments: list[str] = []
        parameters: list[object] = []
        if content is not None:
            cleaned_content = content.strip()
            if not cleaned_content:
                raise ValueError("note content cannot be empty")
            assignments.append("content = ?")
            parameters.append(cleaned_content)
        if title is not None:
            assignments.append("title = ?")
            parameters.append(title.strip() or None)
        elif clear_title:
            assignments.append("title = NULL")
        with self._connection() as connection:
            if assignments or tags is not None:
                assignments.append("updated_at = ?")
                parameters.extend((_timestamp(), int(note_id)))
                connection.execute(
                    f"UPDATE notes SET {', '.join(assignments)} WHERE id = ?", parameters
                )
            if tags is not None:
                self._save_tags(connection, int(note_id), tags)
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (int(note_id),)).fetchone()
            return self._note(row, connection)

    def delete(self, note_id: int | str) -> bool:
        """Delete a note, returning whether an identifier existed."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return False
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM notes WHERE id = ?", (identifier,))
            return cursor.rowcount > 0

    def import_markdown(
        self, path: str | Path, tags: Iterable[str] | str | None = ()
    ) -> list[dict[str, object]]:
        """Import a Markdown file or every Markdown file under a directory."""
        source = Path(path).expanduser()
        if source.is_dir():
            markdown_files = sorted(item for item in source.rglob("*") if item.is_file() and item.suffix.lower() == ".md")
        elif source.is_file() and source.suffix.lower() == ".md":
            markdown_files = [source]
        else:
            raise ValueError("provide a Markdown file or a directory containing Markdown files")
        if not markdown_files:
            raise ValueError("no Markdown files found")

        imported: list[dict[str, object]] = []
        for markdown_file in markdown_files:
            text = markdown_file.read_text(encoding="utf-8")
            frontmatter, content = self._split_frontmatter(text)
            title = frontmatter.get("title") or self._markdown_title(content) or markdown_file.stem
            file_tags = frontmatter.get("tags", [])
            combined_tags = _clean_tags(tags) + _clean_tags(file_tags)
            imported.append(self.add(content or title, combined_tags, title=title))
        return imported

    @staticmethod
    def _split_frontmatter(text: str) -> tuple[dict[str, object], str]:
        lines = text.splitlines()
        if not lines or lines[0].strip() != "---":
            return {}, text.strip()
        closing = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
        if closing is None:
            return {}, text.strip()

        metadata: dict[str, object] = {}
        frontmatter_lines = lines[1:closing]
        index = 0
        while index < len(frontmatter_lines):
            line = frontmatter_lines[index]
            if ":" not in line:
                index += 1
                continue
            key, value = line.split(":", 1)
            key = key.strip().lower()
            value = value.strip()
            if key == "tags":
                if value.startswith("[") and value.endswith("]"):
                    metadata[key] = [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
                elif value:
                    metadata[key] = [item.strip().strip("'\"") for item in value.split(",") if item.strip()]
                else:
                    tag_values: list[str] = []
                    index += 1
                    while index < len(frontmatter_lines) and frontmatter_lines[index].lstrip().startswith("-"):
                        tag_values.append(frontmatter_lines[index].lstrip()[1:].strip().strip("'\""))
                        index += 1
                    metadata[key] = tag_values
                    continue
            elif key == "title":
                metadata[key] = value.strip("'\"")
            index += 1
        return metadata, "\n".join(lines[closing + 1 :]).strip()

    @staticmethod
    def _markdown_title(content: str) -> str | None:
        for line in content.splitlines():
            match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
            if match:
                return match.group(1).strip()
        return None
