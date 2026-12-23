"""SQLite storage for personal notes and full-text search."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from difflib import unified_diff
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from memory_hub.bookmark_urls import bookmark_url_key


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


def _clean_people(people: Iterable[str] | str | None) -> list[str]:
    if people is None:
        return []
    values = [people] if isinstance(people, str) else people
    unique = {person.strip().casefold(): person.strip() for person in values if person.strip()}
    return sorted(unique.values(), key=str.casefold)


def _search_terms(query: str) -> list[str]:
    stop_words = {
        "a", "an", "and", "are", "as", "at", "be", "by", "did", "do", "does", "for",
        "from", "how", "i", "in", "is", "it", "me", "of", "on", "or", "please", "that",
        "the", "this", "to", "was", "what", "when", "where", "which", "who", "with", "would",
    }
    return [
        token for token in re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        if token.casefold() not in stop_words
    ]


def _fts_query(query: str) -> str:
    # Match meaningful search words, while boosting an exact phrase when present.
    tokens = _search_terms(query)
    if not tokens:
        return ""
    terms = " AND ".join(f'"{token}"' for token in tokens)
    if len(tokens) > 1:
        phrase = '"' + " ".join(tokens) + '"'
        return f"{phrase} OR ({terms})"
    return terms


class MemoryStore:
    """A small SQLite-backed collection of searchable memory records."""

    def __init__(self, db_path: str | Path | None = None, *, read_only: bool = False):
        path = db_path if db_path is not None else default_db_path()
        self.db_path = str(path) if str(path) == ":memory:" else str(Path(path).expanduser())
        self.read_only = read_only
        if self.read_only and self.db_path == ":memory:":
            raise ValueError("只读模式仅支持现有 SQLite 文件，请通过 --db 指定数据库路径。")
        self._memory_connection = (
            sqlite3.connect(":memory:", timeout=30)
            if self.db_path == ":memory:" and not self.read_only
            else None
        )
        if self.read_only:
            if not Path(self.db_path).is_file():
                raise ValueError(f"记忆数据库不存在：{self.db_path}")
            self._validate_read_only_schema()
            return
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
                    updated_at TEXT NOT NULL,
                    people_json TEXT NOT NULL DEFAULT '[]',
                    project TEXT,
                    record_type TEXT NOT NULL DEFAULT 'note',
                    source_url TEXT,
                    folder_path TEXT NOT NULL DEFAULT '',
                    source_conversation_id TEXT,
                    source_conversation_branch TEXT,
                    source_file TEXT,
                    conversation_messages TEXT NOT NULL DEFAULT '[]',
                    occurrence_date TEXT,
                    bookmark_folder TEXT,
                    bookmark_folders_json TEXT NOT NULL DEFAULT '[]',
                    bookmark_titles_json TEXT NOT NULL DEFAULT '[]',
                    bookmark_note TEXT NOT NULL DEFAULT '',
                    pinned_at TEXT,
                    expires_on TEXT,
                    reviewed_at TEXT,
                    archived_at TEXT,
                    supersedes_id INTEGER REFERENCES notes(id) ON DELETE SET NULL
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
                CREATE TABLE IF NOT EXISTS bookmark_folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    folder_path TEXT NOT NULL,
                    UNIQUE (note_id, folder_path)
                );
                CREATE TABLE IF NOT EXISTS knowledge_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    first_note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    second_note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    CHECK (first_note_id < second_note_id),
                    UNIQUE (first_note_id, second_note_id)
                );
                CREATE INDEX IF NOT EXISTS knowledge_links_second_note
                    ON knowledge_links(second_note_id);
                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(notes)")}
            for name, declaration in (
                ("people_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("project", "TEXT"),
                ("record_type", "TEXT NOT NULL DEFAULT 'note'"),
                ("source_url", "TEXT"),
                ("folder_path", "TEXT NOT NULL DEFAULT ''"),
                ("source_conversation_id", "TEXT"),
                ("source_conversation_branch", "TEXT"),
                ("source_file", "TEXT"),
                ("conversation_messages", "TEXT NOT NULL DEFAULT '[]'"),
                ("occurrence_date", "TEXT"),
                ("bookmark_folder", "TEXT"),
                ("bookmark_folders_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("bookmark_titles_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("bookmark_note", "TEXT NOT NULL DEFAULT ''"),
                ("pinned_at", "TEXT"),
                ("expires_on", "TEXT"),
                ("reviewed_at", "TEXT"),
                ("archived_at", "TEXT"),
                ("supersedes_id", "INTEGER REFERENCES notes(id) ON DELETE SET NULL"),
            ):
                if name not in columns:
                    connection.execute(f"ALTER TABLE notes ADD COLUMN {name} {declaration}")
            connection.execute("CREATE INDEX IF NOT EXISTS notes_expires_on ON notes(expires_on)")
            connection.execute("CREATE INDEX IF NOT EXISTS notes_archived_at ON notes(archived_at)")
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS notes_supersedes_unique "
                "ON notes(supersedes_id) WHERE supersedes_id IS NOT NULL"
            )

            bookmark_migration_changed = self._migrate_bookmarks(connection)

            expected_fts_columns = {
                "title", "content", "people", "project", "record_type", "folder_path"
            }
            fts_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(notes_fts)")
            }
            rebuild_fts = fts_columns != expected_fts_columns or bookmark_migration_changed
            trigger_sql = {
                "notes_fts_insert": """
                    CREATE TRIGGER notes_fts_insert AFTER INSERT ON notes BEGIN
                        INSERT INTO notes_fts(rowid, title, content, people, project, record_type, folder_path)
                        VALUES (new.id, coalesce(new.title, ''), new.content, new.people_json,
                                coalesce(new.project, ''), new.record_type, new.folder_path);
                    END;
                """,
                "notes_fts_delete": """
                    CREATE TRIGGER notes_fts_delete AFTER DELETE ON notes BEGIN
                        DELETE FROM notes_fts WHERE rowid = old.id;
                    END;
                """,
                "notes_fts_update": """
                    CREATE TRIGGER notes_fts_update AFTER UPDATE OF title, content, people_json, project, record_type, folder_path ON notes BEGIN
                        DELETE FROM notes_fts WHERE rowid = old.id;
                        INSERT INTO notes_fts(rowid, title, content, people, project, record_type, folder_path)
                        VALUES (new.id, coalesce(new.title, ''), new.content, new.people_json,
                                coalesce(new.project, ''), new.record_type, new.folder_path);
                    END;
                """,
            }
            if rebuild_fts:
                for trigger_name in trigger_sql:
                    connection.execute(f"DROP TRIGGER IF EXISTS {trigger_name}")
                connection.execute("DROP TABLE IF EXISTS notes_fts")
                connection.execute(
                    "CREATE VIRTUAL TABLE notes_fts USING fts5(title, content, people, project, record_type, folder_path)"
                )
                connection.execute(
                    """INSERT INTO notes_fts(rowid, title, content, people, project, record_type, folder_path)
                       SELECT id, coalesce(title, ''), content, people_json, coalesce(project, ''), record_type,
                              folder_path
                       FROM notes"""
                )
            connection.execute("DROP INDEX IF EXISTS notes_bookmark_url_unique")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS notes_bookmark_url_lookup "
                "ON notes(source_url) WHERE record_type = 'bookmark' AND source_url IS NOT NULL"
            )
            trigger_rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ).fetchall()
            existing_triggers = {row["name"] for row in trigger_rows}
            for trigger_name, statement in trigger_sql.items():
                if trigger_name not in existing_triggers:
                    connection.execute(statement)

    def _validate_read_only_schema(self) -> None:
        required_columns = {
            "notes": {
                "id", "title", "content", "created_at", "updated_at", "people_json",
                "project", "record_type", "source_url", "folder_path",
                "source_conversation_id", "source_conversation_branch", "source_file",
                "conversation_messages", "occurrence_date", "bookmark_folder",
                "bookmark_folders_json", "bookmark_titles_json", "bookmark_note",
                "pinned_at", "expires_on", "reviewed_at", "archived_at", "supersedes_id",
            },
            "tags": {"id", "name"},
            "note_tags": {"note_id", "tag_id"},
            "bookmark_folders": {"note_id", "folder_path"},
            "notes_fts": {"title", "content", "people", "project", "record_type", "folder_path"},
        }
        with self._connection() as connection:
            missing: list[str] = []
            for table, expected_columns in required_columns.items():
                columns = {
                    str(row["name"])
                    for row in connection.execute(f"PRAGMA table_info({table})")
                }
                missing.extend(
                    f"{table}.{column}" for column in sorted(expected_columns - columns)
                )
        if missing:
            details = "、".join(missing)
            raise ValueError(
                f"记忆数据库结构不兼容，缺少必要字段：{details}。"
                "请先使用常规记忆命令完成数据库升级。"
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._memory_connection is not None:
            connection = self._memory_connection
        elif self.read_only:
            uri = f"{Path(self.db_path).resolve().as_uri()}?mode=ro"
            connection = sqlite3.connect(uri, timeout=30, uri=True)
        else:
            connection = sqlite3.connect(self.db_path, timeout=30)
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
    def _json_values(value: object) -> list[str]:
        """Decode a legacy bookmark list, ignoring malformed values."""
        if not value:
            return []
        try:
            decoded = json.loads(value) if isinstance(value, str) else value
        except (TypeError, ValueError):
            return []
        if not isinstance(decoded, list):
            return []
        values: list[str] = []
        for item in decoded:
            text = str(item).strip()
            if text and text not in values:
                values.append(text)
        return values

    @classmethod
    def _bookmark_metadata(
        cls, row: sqlite3.Row, connection: sqlite3.Connection
    ) -> tuple[list[str], list[str]]:
        """Return canonical folder and title lists for old and new bookmark rows."""
        folders = [
            str(item["folder_path"])
            for item in connection.execute(
                "SELECT folder_path FROM bookmark_folders WHERE note_id = ? ORDER BY id",
                (row["id"],),
            ).fetchall()
            if str(item["folder_path"]).strip()
        ]
        for value in (
            row["folder_path"],
            row["bookmark_folder"],
            *cls._json_values(row["bookmark_folders_json"]),
        ):
            for folder in str(value or "").splitlines():
                folder = "/".join(part.strip() for part in folder.split("/") if part.strip())
                if folder and folder not in folders:
                    folders.append(folder)
        titles = cls._json_values(row["bookmark_titles_json"])
        title = str(row["title"] or "").strip()
        if title and title not in titles:
            titles.insert(0, title)
        return folders, titles

    @classmethod
    def _migrate_bookmarks(cls, connection: sqlite3.Connection) -> bool:
        """Move legacy bookmark columns into the normalized folder and metadata fields."""
        changed = False
        rows = connection.execute(
            "SELECT * FROM notes WHERE record_type = 'bookmark'"
        ).fetchall()
        for row in rows:
            folders, titles = cls._bookmark_metadata(row, connection)
            for folder in folders:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                    (row["id"], folder),
                )
                changed |= cursor.rowcount > 0
            note = str(row["bookmark_note"] or "").strip()
            content = str(row["content"] or "")
            if not note and content and not content.startswith("网址："):
                note = content
            canonical_content = cls._bookmark_content(
                str(row["source_url"] or ""), folders, titles, note
            )
            values = (
                "\n".join(folders),
                folders[0] if folders else None,
                json.dumps(folders, ensure_ascii=False),
                json.dumps(titles, ensure_ascii=False),
                note,
                canonical_content,
            )
            if (
                row["folder_path"] != values[0]
                or row["bookmark_folder"] != values[1]
                or row["bookmark_folders_json"] != values[2]
                or row["bookmark_titles_json"] != values[3]
                or (row["bookmark_note"] or "") != note
                or row["content"] != canonical_content
            ):
                connection.execute(
                    """UPDATE notes SET folder_path = ?, bookmark_folder = ?,
                           bookmark_folders_json = ?, bookmark_titles_json = ?,
                           bookmark_note = ?, content = ? WHERE id = ?""",
                    (*values, row["id"]),
                )
                changed = True
        return changed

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
        tables = {
            item["name"]
            for item in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        merged_sources = []
        if "duplicate_review_sources" in tables:
            merged_sources = [
                json.loads(item["source_json"])
                for item in connection.execute(
                    "SELECT source_json FROM duplicate_review_sources "
                    "WHERE note_id = ? ORDER BY position",
                    (row["id"],),
                )
            ]
        people = json.loads(row["people_json"])
        if row["record_type"] == "bookmark":
            folder_paths, bookmark_titles = MemoryStore._bookmark_metadata(row, connection)
        else:
            folder_paths, bookmark_titles = [], []
        folder_path = folder_paths[0] if folder_paths else row["folder_path"]
        linked_context: list[str] = []
        if {"people", "person_notes", "person_note_memories"} <= tables:
            person_rows = connection.execute(
                """SELECT DISTINCT people.name, person_notes.content FROM people
                   JOIN person_notes ON person_notes.person_id = people.id
                   JOIN person_note_memories ON person_note_memories.person_note_id = person_notes.id
                   WHERE person_note_memories.memory_id = ?
                   ORDER BY people.name COLLATE NOCASE, person_notes.id""",
                (row["id"],),
            ).fetchall()
            people = _clean_people([*people, *(item["name"] for item in person_rows)])
            linked_context = [f"{item['name']}: {item['content']}" for item in person_rows]
        if {"people", "person_memories"} <= tables:
            person_rows = connection.execute(
                """SELECT people.name FROM people
                   JOIN person_memories ON person_memories.person_id = people.id
                   WHERE person_memories.memory_id = ?
                   ORDER BY people.name COLLATE NOCASE""",
                (row["id"],),
            ).fetchall()
            people = _clean_people([*people, *(item["name"] for item in person_rows)])
        projects = [row["project"]] if row["project"] else []
        if {"projects", "project_items"} <= tables:
            linked_projects = connection.execute(
                """SELECT DISTINCT projects.name FROM projects
                   JOIN project_items ON project_items.project_id = projects.id
                   WHERE project_items.memory_id = ?
                   ORDER BY projects.name COLLATE NOCASE""",
                (row["id"],),
            ).fetchall()
            projects = list(dict.fromkeys([*projects, *(item["name"] for item in linked_projects)]))
        return {
            "id": row["id"],
            "title": row["title"],
            "content": row["content"],
            "tags": [tag["name"] for tag in tag_rows],
            "people": people,
            "project": projects[0] if projects else None,
            "projects": projects,
            "linked_context": linked_context,
            "record_type": row["record_type"],
            "source_url": row["source_url"],
            "folder_path": folder_path,
            "folder_paths": folder_paths,
            "source_conversation_id": row["source_conversation_id"],
            "source_conversation_branch": row["source_conversation_branch"],
            "source_file": row["source_file"],
            "conversation_messages": json.loads(row["conversation_messages"] or "[]"),
            "occurrence_date": row["occurrence_date"],
            "bookmark_folder": row["bookmark_folder"],
            "bookmark_folders": folder_paths,
            "bookmark_titles": bookmark_titles,
            "bookmark_note": row["bookmark_note"] or "",
            "pinned": row["pinned_at"] is not None,
            "pinned_at": row["pinned_at"],
            "expires_on": row["expires_on"],
            "reviewed_at": row["reviewed_at"],
            "archived_at": row["archived_at"],
            "supersedes_id": row["supersedes_id"],
            "merged_sources": merged_sources,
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

    def add_tags(
        self, note_id: int | str, tags: Iterable[str] | str | None
    ) -> dict[str, object] | None:
        """Add tags to a note and return its updated record."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        selected_tags = _clean_tags(tags)
        with self._connection() as connection:
            row = connection.execute("SELECT id FROM notes WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return None
            existing_tags = [
                item["name"]
                for item in connection.execute(
                    "SELECT tags.name FROM tags JOIN note_tags ON note_tags.tag_id = tags.id "
                    "WHERE note_tags.note_id = ?",
                    (identifier,),
                ).fetchall()
            ]
            self._save_tags(connection, identifier, [*existing_tags, *selected_tags])
            connection.execute(
                "UPDATE notes SET updated_at = ? WHERE id = ?", (_timestamp(), identifier)
            )
            updated_row = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            return self._note(updated_row, connection)

    def remove_tags(
        self, note_id: int | str, tags: Iterable[str] | str | None
    ) -> dict[str, object] | None:
        """Remove selected tags from a note and return its updated record."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        selected_tags = set(_clean_tags(tags))
        with self._connection() as connection:
            row = connection.execute("SELECT id FROM notes WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return None
            existing_tags = [
                item["name"]
                for item in connection.execute(
                    "SELECT tags.name FROM tags JOIN note_tags ON note_tags.tag_id = tags.id "
                    "WHERE note_tags.note_id = ?",
                    (identifier,),
                ).fetchall()
            ]
            remaining_tags = [
                tag for tag in _clean_tags(existing_tags) if tag not in selected_tags
            ]
            self._save_tags(connection, identifier, remaining_tags)
            connection.execute(
                "UPDATE notes SET updated_at = ? WHERE id = ?", (_timestamp(), identifier)
            )
            updated_row = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            return self._note(updated_row, connection)

    def list_tags(self) -> list[str]:
        """Return tags currently assigned to at least one memory."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT tags.name FROM tags "
                "JOIN note_tags ON note_tags.tag_id = tags.id "
                "ORDER BY tags.name COLLATE NOCASE, tags.name"
            ).fetchall()
            return [str(row["name"]) for row in rows]

    def add(
        self,
        content: str,
        tags: Iterable[str] | str | None = (),
        title: str | None = None,
        *,
        people: Iterable[str] | str | None = (),
        project: str | None = None,
        record_type: str = "note",
        source_url: str | None = None,
        folder_path: str | None = None,
        created_at: str | None = None,
        source_conversation_id: str | None = None,
        source_conversation_branch: str | None = None,
        source_file: str | None = None,
        conversation_messages: Iterable[dict[str, object]] | None = None,
        expires_on: str | date | None = None,
        occurrence_date: str | date | None = None,
    ) -> dict[str, object]:
        """Add a note and return its serialized record."""
        with self._connection() as connection:
            return self._add_with_connection(
                connection,
                content,
                tags=tags,
                title=title,
                people=people,
                project=project,
                record_type=record_type,
                source_url=source_url,
                folder_path=folder_path,
                created_at=created_at,
                source_conversation_id=source_conversation_id,
                source_conversation_branch=source_conversation_branch,
                source_file=source_file,
                conversation_messages=conversation_messages,
                expires_on=expires_on,
                occurrence_date=occurrence_date,
            )

    def add_many(self, records: Iterable[dict[str, object]]) -> list[dict[str, object]]:
        """Add multiple notes atomically and return their serialized records."""
        with self._connection() as connection:
            return [self._add_with_connection(connection, **record) for record in records]

    def import_markdown_archive(
        self, records: Iterable[dict[str, object]]
    ) -> list[dict[str, object]]:
        """Restore exported Markdown records without duplicating exact matches.

        Generic ``Source`` values are not persisted because the notes schema only
        stores structured source fields. Archive IDs are informational and are
        never reused in the target database.
        """

        def optional_text(value: object) -> str | None:
            return value.strip() if isinstance(value, str) and value.strip() else None

        def match_key(
            content: object,
            title: object,
            tags: Iterable[str] | str | None,
            created_at: object,
            source_url: object,
            source_file: object,
            source_conversation_id: object,
            source_conversation_branch: object,
        ) -> tuple[object, ...]:
            return (
                str(content or "").strip(),
                optional_text(title),
                tuple(_clean_tags(tags)),
                optional_text(created_at),
                optional_text(source_url),
                optional_text(source_file),
                optional_text(source_conversation_id),
                optional_text(source_conversation_branch),
            )

        matches: dict[tuple[object, ...], deque[tuple[int, str | None]]] = defaultdict(deque)
        results: list[dict[str, object]] = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            note_rows = connection.execute(
                """SELECT id, title, content, created_at, source_url, source_file,
                          source_conversation_id, source_conversation_branch
                   FROM notes ORDER BY id"""
            ).fetchall()
            tag_rows = connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name COLLATE NOCASE"""
            ).fetchall()
            tags_by_note: dict[int, list[str]] = defaultdict(list)
            for tag_row in tag_rows:
                tags_by_note[int(tag_row["note_id"])].append(str(tag_row["name"]))
            for row in note_rows:
                note_id = int(row["id"])
                key = match_key(
                    row["content"],
                    row["title"],
                    tags_by_note[note_id],
                    row["created_at"],
                    row["source_url"],
                    row["source_file"],
                    row["source_conversation_id"],
                    row["source_conversation_branch"],
                )
                matches[key].append((note_id, row["title"]))

            for record in records:
                content = record.get("content")
                if not isinstance(content, str) or not content.strip():
                    continue
                title = optional_text(record.get("title"))
                tags = record.get("tags", [])
                created_at = record.get("created_at")
                source_url = record.get("source_url")
                source_file = record.get("source_file")
                source_conversation_id = record.get("source_conversation_id")
                source_conversation_branch = record.get("source_conversation_branch")
                key = match_key(
                    content,
                    title,
                    tags,
                    created_at,
                    source_url,
                    source_file,
                    source_conversation_id,
                    source_conversation_branch,
                )
                if matches[key]:
                    note_id, matched_title = matches[key].popleft()
                    results.append({
                        "status": "skipped",
                        "id": note_id,
                        "title": matched_title,
                    })
                    continue

                added = self._add_with_connection(
                    connection,
                    content,
                    tags=tags,
                    title=title,
                    created_at=created_at,
                    source_url=source_url,
                    source_file=source_file,
                    source_conversation_id=source_conversation_id,
                    source_conversation_branch=source_conversation_branch,
                )
                results.append({
                    "status": "added",
                    "id": added["id"],
                    "title": added["title"],
                })
        return results

    def _add_with_connection(
        self,
        connection: sqlite3.Connection,
        content: str,
        tags: Iterable[str] | str | None = (),
        title: str | None = None,
        *,
        people: Iterable[str] | str | None = (),
        project: str | None = None,
        record_type: str = "note",
        source_url: str | None = None,
        folder_path: str | None = None,
        created_at: str | None = None,
        source_conversation_id: str | None = None,
        source_conversation_branch: str | None = None,
        source_file: str | None = None,
        conversation_messages: Iterable[dict[str, object]] | None = None,
        expires_on: str | date | None = None,
        occurrence_date: str | date | None = None,
    ) -> dict[str, object]:
        normalized_expires_on = self._expiry_date_filter(expires_on)
        normalized_occurrence_date = self._date_filter(occurrence_date)
        content = content.strip()
        if not content:
            raise ValueError("note content cannot be empty")
        title = title.strip() if title and title.strip() else None
        selected_people = _clean_people(people)
        project = project.strip() if project and project.strip() else None
        record_type = record_type.strip().casefold()
        if record_type not in {"note", "inbox", "person", "project", "conversation", "bookmark"}:
            raise ValueError("record type must be note, inbox, person, project, conversation, or bookmark")
        source_url = source_url.strip() if source_url and source_url.strip() else None
        folder_path = "/".join(part.strip() for part in (folder_path or "").split("/") if part.strip())
        source_conversation_id = (
            source_conversation_id.strip()
            if source_conversation_id and source_conversation_id.strip() else None
        )
        source_conversation_branch = (
            source_conversation_branch.strip()
            if source_conversation_branch and source_conversation_branch.strip() else None
        )
        source_file = source_file.strip() if source_file and source_file.strip() else None
        messages_json = json.dumps(list(conversation_messages or []), ensure_ascii=False)
        now = _timestamp()
        if created_at is None:
            captured_at = now
        else:
            if not isinstance(created_at, str):
                raise TypeError("created_at must be an ISO-8601 string")
            created_at = created_at.strip()
            if not created_at:
                captured_at = now
            else:
                try:
                    datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                except ValueError as error:
                    raise ValueError("created_at must be an ISO-8601 timestamp") from error
                captured_at = created_at
        cursor = connection.execute(
            """INSERT INTO notes(title, content, created_at, updated_at, people_json, project,
                   record_type, source_url, folder_path, source_conversation_id, source_conversation_branch,
                   source_file, conversation_messages, occurrence_date, expires_on)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, content, captured_at, now, json.dumps(selected_people, ensure_ascii=False), project,
             record_type, source_url, folder_path, source_conversation_id, source_conversation_branch,
             source_file, messages_json, normalized_occurrence_date, normalized_expires_on),
        )
        note_id = cursor.lastrowid
        if record_type == "bookmark" and folder_path:
            connection.execute(
                "INSERT OR IGNORE INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                (note_id, folder_path),
            )
        self._save_tags(connection, note_id, tags)
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return self._note(row, connection)

    @staticmethod
    def _bookmark_content(
        url: str, folder_paths: Iterable[str], titles: Iterable[str], note: str = ""
    ) -> str:
        parts = [f"网址：{url}"]
        parts.extend(f"文件夹：{path}" for path in dict.fromkeys(folder_paths) if path)
        parts.extend(f"书签标题：{title}" for title in dict.fromkeys(titles) if title)
        if note:
            parts.append(f"备注：{note}")
        return "\n".join(parts)

    def add_bookmark(
        self, title: str, url: str, folder_path: str = ""
    ) -> tuple[dict[str, object], bool]:
        """Save one browser bookmark, reusing an existing bookmark with the same URL."""
        result = self.import_bookmarks(
            [{"title": title, "url": url, "folder_path": folder_path}]
        )
        item = result["items"][0]
        record = self.get(item["id"])
        if record is None:
            raise RuntimeError("bookmark import did not return a record")
        return record, result["added"] == 1

    def save_bookmark_note(self, note_id: int | str, note: str) -> dict[str, object] | None:
        """Replace a bookmark's personal note while keeping its imported metadata searchable."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        if not isinstance(note, str):
            raise ValueError("备注必须是文本")
        cleaned_note = note.strip()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM notes WHERE id = ? AND record_type = 'bookmark'", (identifier,)
            ).fetchone()
            if row is None:
                return None
            folders, titles = self._bookmark_metadata(row, connection)
            content = self._bookmark_content(str(row["source_url"] or ""), folders, titles, cleaned_note)
            connection.execute(
                "UPDATE notes SET bookmark_note = ?, content = ?, updated_at = ? WHERE id = ?",
                (cleaned_note, content, _timestamp(), identifier),
            )
            updated = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(updated, connection)

    def set_bookmark_note(self, note_id: int | str, note: str) -> dict[str, object] | None:
        """Compatibility alias for saving a bookmark's personal note."""
        return self.save_bookmark_note(note_id, note)

    def existing_conversation_ids(self, conversation_ids: Iterable[str]) -> set[str]:
        """Return imported source conversation IDs already present in this memory store."""
        ids = list(dict.fromkeys(str(value) for value in conversation_ids if str(value)))
        if not ids:
            return set()
        found: set[str] = set()
        with self._connection() as connection:
            for start in range(0, len(ids), 900):
                batch = ids[start : start + 900]
                placeholders = ", ".join("?" for _ in batch)
                rows = connection.execute(
                    "SELECT DISTINCT source_conversation_id FROM notes "
                    f"WHERE source_conversation_id IN ({placeholders})",
                    batch,
                ).fetchall()
                found.update(str(row["source_conversation_id"]) for row in rows)
        return found

    @staticmethod
    def _bookmark_ids_by_url(connection: sqlite3.Connection) -> dict[str, int]:
        known: dict[str, int] = {}
        for row in connection.execute(
            "SELECT id, source_url FROM notes WHERE record_type = 'bookmark'"
        ):
            try:
                known[bookmark_url_key(str(row["source_url"]))] = int(row["id"])
            except ValueError:
                continue
        return known

    def bookmark_ids_by_url(self) -> dict[str, int]:
        with self._connection() as connection:
            return self._bookmark_ids_by_url(connection)

    def import_bookmarks(
        self,
        records: Iterable[dict[str, object]],
        tags: Iterable[str] | str | None = None,
        *,
        skip_existing: bool = False,
    ) -> dict[str, object]:
        """Import bookmark entries once per URL, preserving existing records and notes."""
        entries = list(records)
        bookmark_tags = _clean_tags(tags)
        added = 0
        existing = 0
        skipped_existing = 0
        ids: list[int] = []
        results: list[dict[str, object]] = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            known = self._bookmark_ids_by_url(connection)
            preexisting = set(known) if skip_existing else set()
            now = _timestamp()
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("bookmark entries must be objects")
                url = str(entry.get("url") or "").strip()
                key = bookmark_url_key(url)
                if key in preexisting:
                    ids.append(known[key])
                    skipped_existing += 1
                    continue
                title = str(entry.get("title") or url).strip() or url
                raw_folder_path = entry.get("folder_path")
                if raw_folder_path is None:
                    folders = entry.get("folders") or []
                    raw_folder_path = (
                        "/".join(str(folder) for folder in folders)
                        if isinstance(folders, (list, tuple))
                        else str(folders)
                    )
                folder_path = "/".join(
                    part.strip() for part in str(raw_folder_path).split("/") if part.strip()
                )
                if key in known:
                    note_id = known[key]
                    ids.append(note_id)
                    row = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
                    folders, titles = self._bookmark_metadata(row, connection)
                    if folder_path and folder_path not in folders:
                        folders.append(folder_path)
                        connection.execute(
                            "INSERT OR IGNORE INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                            (note_id, folder_path),
                        )
                    if title not in titles:
                        titles.append(title)
                    note = str(row["bookmark_note"] or "").strip()
                    if not note and row["content"] and not str(row["content"]).startswith("网址："):
                        note = str(row["content"]).strip()
                    connection.execute(
                        """UPDATE notes SET title = ?, folder_path = ?, bookmark_folder = ?,
                               bookmark_folders_json = ?, bookmark_titles_json = ?, bookmark_note = ?,
                               content = ?, updated_at = ? WHERE id = ?""",
                        (
                            row["title"] or title,
                            "\n".join(folders),
                            folders[0] if folders else None,
                            json.dumps(folders, ensure_ascii=False),
                            json.dumps(titles, ensure_ascii=False),
                            note,
                            self._bookmark_content(str(row["source_url"] or url), folders, titles, note),
                            _timestamp(),
                            note_id,
                        ),
                    )
                    if bookmark_tags:
                        existing_tags = [
                            str(tag_row["name"])
                            for tag_row in connection.execute(
                                "SELECT tags.name FROM tags "
                                "JOIN note_tags ON note_tags.tag_id = tags.id "
                                "WHERE note_tags.note_id = ?",
                                (note_id,),
                            )
                        ]
                        self._save_tags(connection, note_id, [*existing_tags, *bookmark_tags])
                    existing += 1
                    results.append({
                        "id": note_id, "title": title, "url": url,
                        "folder_path": folder_path, "status": "existing",
                    })
                    continue
                cursor = connection.execute(
                    """INSERT INTO notes(title, content, created_at, updated_at, record_type,
                           source_url, folder_path, bookmark_folder, bookmark_folders_json,
                           bookmark_titles_json, bookmark_note)
                       VALUES (?, ?, ?, ?, 'bookmark', ?, ?, ?, ?, ?, '')""",
                    (
                        title,
                        self._bookmark_content(url, [folder_path], [title]),
                        now,
                        now,
                        url,
                        folder_path,
                        folder_path or None,
                        json.dumps([folder_path] if folder_path else [], ensure_ascii=False),
                        json.dumps([title], ensure_ascii=False),
                    ),
                )
                note_id = int(cursor.lastrowid)
                known[key] = note_id
                ids.append(note_id)
                if folder_path:
                    connection.execute(
                        "INSERT INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                        (note_id, folder_path),
                    )
                if bookmark_tags:
                    self._save_tags(connection, note_id, bookmark_tags)
                added += 1
                results.append({
                    "id": note_id, "title": title, "url": url,
                    "folder_path": folder_path, "status": "added",
                })
        return {
            "added": added,
            "existing": existing + skipped_existing,
            "skipped_existing": skipped_existing,
            "ids": list(dict.fromkeys(ids)),
            "items": results,
        }

    def search(
        self,
        query: str = "",
        tag: str | None = None,
        limit: int | None = 10,
        *,
        tags: Iterable[str] | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
        person: str | None = None,
        project: str | None = None,
        folder: str | None = None,
        source: str | None = None,
        date_basis: str = "capture",
        ids: Iterable[int | str] | None = None,
        timezone_name: str | None = None,
        expires_after: str | date | None = None,
        expires_before: str | date | None = None,
        archive_status: str = "active",
        include_superseded: bool = False,
    ) -> list[dict[str, object]]:
        """Find memory records with relevance ranking and optional metadata filters."""
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
        ):
            raise ValueError("展示数量必须是 1 到 500 之间的整数")
        normalized_date_basis = date_basis.strip().casefold()
        if normalized_date_basis not in {"capture", "occurrence"}:
            raise ValueError("日期依据必须是 capture（记录日期）或 occurrence（事件日期）")
        normalized_archive_status = archive_status.strip().casefold()
        if normalized_archive_status not in {"active", "archived", "all"}:
            raise ValueError("archive_status must be active, archived, or all")
        selected_timezone = self._timezone_filter(timezone_name)
        selected_tags = _clean_tags(tags)
        if tag is not None:
            selected_tags.extend(name for name in _clean_tags(tag) if name not in selected_tags)
        selected_ids: list[int] | None = None
        if ids is not None:
            selected_ids = []
            seen_ids: set[int] = set()
            for memory_id in ids:
                try:
                    normalized_id = int(memory_id)
                except (TypeError, ValueError):
                    continue
                if normalized_id not in seen_ids:
                    seen_ids.add(normalized_id)
                    selected_ids.append(normalized_id)
            if not selected_ids:
                return []
        after_text = self._date_filter(after)
        before_text = self._date_filter(before)
        if after_text is not None and before_text is not None and after_text > before_text:
            raise ValueError("开始日期不能晚于结束日期")
        expires_after_text = self._expiry_date_filter(expires_after)
        expires_before_text = self._expiry_date_filter(expires_before)
        if (
            expires_after_text is not None
            and expires_before_text is not None
            and expires_after_text > expires_before_text
        ):
            raise ValueError("expiry start date cannot be later than end date")
        date_filter_ids: list[int] | None = None
        if after_text or before_text:
            with self._connection() as connection:
                date_rows = connection.execute(
                    "SELECT id, created_at, occurrence_date FROM notes"
                ).fetchall()
            date_filter_ids = []
            for row in date_rows:
                occurrence_date = row["occurrence_date"]
                effective_date = (
                    str(occurrence_date)
                    if normalized_date_basis == "occurrence" and occurrence_date
                    else self._capture_date(str(row["created_at"]), selected_timezone).isoformat()
                )
                if (after_text is None or effective_date >= after_text) and (
                    before_text is None or effective_date <= before_text
                ):
                    date_filter_ids.append(int(row["id"]))
            if not date_filter_ids:
                return []
        match = _fts_query(query)
        if query.strip() and not match:
            return []

        with self._connection() as connection:
            tables = {
                row["name"]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }

        filters: list[str] = []
        filter_parameters: list[object] = []
        if not include_superseded:
            filters.append(
                "NOT EXISTS (SELECT 1 FROM notes AS successor "
                "WHERE successor.supersedes_id = notes.id)"
            )
        if normalized_archive_status == "active":
            filters.append("notes.archived_at IS NULL")
        elif normalized_archive_status == "archived":
            filters.append("notes.archived_at IS NOT NULL")
        if selected_ids is not None:
            filters.append(
                "notes.id IN (SELECT CAST(value AS INTEGER) FROM json_each(?))"
            )
            filter_parameters.append(json.dumps(selected_ids))
        if expires_after_text is not None or expires_before_text is not None:
            filters.append("notes.expires_on IS NOT NULL")
            if expires_after_text is not None:
                filters.append("notes.expires_on >= ?")
                filter_parameters.append(expires_after_text)
            if expires_before_text is not None:
                filters.append("notes.expires_on <= ?")
                filter_parameters.append(expires_before_text)
        if date_filter_ids is not None:
            filters.append("notes.id IN (SELECT CAST(value AS INTEGER) FROM json_each(?))")
            filter_parameters.append(json.dumps(date_filter_ids))
        else:
            date_expression = (
                "CASE WHEN NULLIF(notes.occurrence_date, '') IS NOT NULL "
                "THEN notes.occurrence_date "
                "ELSE substr(notes.created_at, 1, 10) END"
                if normalized_date_basis == "occurrence"
                else "substr(notes.created_at, 1, 10)"
            )
            if after_text:
                filters.append(f"{date_expression} >= ?")
                filter_parameters.append(after_text)
            if before_text:
                filters.append(f"{date_expression} <= ?")
                filter_parameters.append(before_text)
        if person:
            person_filter = (
                "EXISTS (SELECT 1 FROM json_each(notes.people_json) "
                "WHERE lower(json_each.value) = lower(?))"
            )
            person_parameters: list[object] = [person.strip()]
            if {"people", "person_memories"} <= tables:
                person_filter = (
                    "(" + person_filter + " OR EXISTS (SELECT 1 FROM people "
                    "JOIN person_memories ON person_memories.person_id = people.id "
                    "LEFT JOIN person_aliases ON person_aliases.person_id = people.id "
                    "WHERE person_memories.memory_id = notes.id AND ("
                    "lower(people.name) = lower(?) OR lower(coalesce(people.display_name, '')) = lower(?) "
                    "OR lower(person_aliases.alias) = lower(?))))"
                )
                person_parameters.extend((person.strip(), person.strip(), person.strip()))
            if {"people", "person_notes", "person_note_memories", "person_aliases"} <= tables:
                person_filter = (
                    "(" + person_filter + " OR EXISTS (SELECT 1 FROM people "
                    "JOIN person_notes ON person_notes.person_id = people.id "
                    "JOIN person_note_memories ON person_note_memories.person_note_id = person_notes.id "
                    "LEFT JOIN person_aliases ON person_aliases.person_id = people.id "
                    "WHERE person_note_memories.memory_id = notes.id AND ("
                    "lower(people.name) = lower(?) OR "
                    "lower(coalesce(people.display_name, '')) = lower(?) OR "
                    "lower(person_aliases.alias) = lower(?))))"
                )
                person_parameters.extend((person.strip(), person.strip(), person.strip()))
            elif {"people", "person_notes", "person_note_memories"} <= tables:
                person_filter = (
                    "(" + person_filter + " OR EXISTS (SELECT 1 FROM people "
                    "JOIN person_notes ON person_notes.person_id = people.id "
                    "JOIN person_note_memories ON person_note_memories.person_note_id = person_notes.id "
                    "WHERE person_note_memories.memory_id = notes.id AND lower(people.name) = lower(?)))"
                )
                person_parameters.append(person.strip())
            filters.append(person_filter)
            filter_parameters.extend(person_parameters)
        if project:
            project_filter = "lower(notes.project) = lower(?)"
            project_parameters: list[object] = [project.strip()]
            if {"projects", "project_items"} <= tables:
                project_filter = (
                    "(" + project_filter + " OR EXISTS (SELECT 1 FROM projects "
                    "JOIN project_items ON project_items.project_id = projects.id "
                    "WHERE project_items.memory_id = notes.id AND lower(projects.name) = lower(?)))"
                )
                project_parameters.append(project.strip())
            filters.append(project_filter)
            filter_parameters.extend(project_parameters)
        if folder and folder.strip():
            folder_value = "/".join(part.strip() for part in folder.split("/") if part.strip())
            if "/" in folder.strip("/"):
                filters.append(
                    "(notes.record_type = 'bookmark' AND "
                    "EXISTS (SELECT 1 FROM bookmark_folders "
                    "WHERE bookmark_folders.note_id = notes.id AND "
                    "(lower(bookmark_folders.folder_path) = lower(?) OR "
                    "substr(lower(bookmark_folders.folder_path), 1, length(?) + 1) = lower(?) || '/')))"
                )
                filter_parameters.extend((folder_value, folder_value, folder_value))
            else:
                filters.append(
                    "(notes.record_type = 'bookmark' AND "
                    "EXISTS (SELECT 1 FROM bookmark_folders "
                    "WHERE bookmark_folders.note_id = notes.id AND "
                    "instr('/' || lower(bookmark_folders.folder_path) || '/', '/' || lower(?) || '/') > 0))"
                )
                filter_parameters.append(folder_value)
        if source and source.strip():
            source_fields = (
                "source_url",
                "source_file",
                "source_conversation_id",
                "source_conversation_branch",
            )
            filters.append(
                "(" + " OR ".join(
                    f"instr(lower(coalesce(notes.{field}, '')), lower(?)) > 0"
                    for field in source_fields
                ) + ")"
            )
            filter_parameters.extend([source.strip()] * len(source_fields))
        if selected_tags:
            placeholders = ", ".join("?" for _ in selected_tags)
            filters.append(
                "notes.id IN (SELECT note_tags.note_id FROM note_tags "
                "JOIN tags ON tags.id = note_tags.tag_id "
                f"WHERE tags.name IN ({placeholders}) GROUP BY note_tags.note_id "
                "HAVING count(DISTINCT tags.name) = ?)"
            )
            filter_parameters.extend(selected_tags)
            filter_parameters.append(len(selected_tags))
        filter_where = f"WHERE {' AND '.join(filters)}" if filters else ""
        if selected_ids is not None:
            result_limit = (
                max(limit, len(selected_ids)) if limit is not None else len(selected_ids)
            )
        else:
            result_limit = limit
        limit_clause = " LIMIT ?" if result_limit is not None else ""
        limit_parameters: tuple[int, ...] = (
            (result_limit,) if result_limit is not None else ()
        )

        related_clauses: list[str] = []
        related_parameters: list[object] = []
        if match:
            like_terms = [f"%{term.casefold()}%" for term in _search_terms(query)]
            tag_match = " AND ".join(
                "EXISTS (SELECT 1 FROM note_tags "
                "JOIN tags ON tags.id = note_tags.tag_id "
                "WHERE note_tags.note_id = notes.id AND lower(tags.name) LIKE ?)"
                for _ in like_terms
            )
            related_clauses.append(f"({tag_match})")
            related_parameters.extend(like_terms)
            if any("\u3400" <= character <= "\u9fff" for character in query):
                note_text_match = " AND ".join(
                    "(lower(coalesce(notes.title, '')) LIKE ? OR lower(notes.content) LIKE ?)"
                    for _ in like_terms
                )
                related_clauses.append(f"({note_text_match})")
                for like_term in like_terms:
                    related_parameters.extend((like_term, like_term))
                bookmark_title_match = " AND ".join(
                    "(lower(notes.title) LIKE ? OR lower(notes.content) LIKE ? "
                    "OR lower(notes.folder_path) LIKE ? OR lower(coalesce(notes.source_url, '')) LIKE ?)"
                    for _ in like_terms
                )
                related_clauses.append(
                    "(notes.record_type = 'bookmark' AND "
                    f"{bookmark_title_match})"
                )
                for like_term in like_terms:
                    related_parameters.extend((like_term, like_term, like_term, like_term))
            if {"people", "person_memories"} <= tables:
                person_name_match = " AND ".join(
                    "(lower(people.name) LIKE ? OR lower(coalesce(people.display_name, '')) LIKE ? "
                    "OR lower(coalesce(person_aliases.alias, '')) LIKE ?)"
                    for _ in like_terms
                )
                related_clauses.append(
                    "EXISTS (SELECT 1 FROM people "
                    "JOIN person_memories ON person_memories.person_id = people.id "
                    "LEFT JOIN person_aliases ON person_aliases.person_id = people.id "
                    "WHERE person_memories.memory_id = notes.id AND notes.record_type <> 'person' AND ("
                    f"{person_name_match}))"
                )
                for like_term in like_terms:
                    related_parameters.extend((like_term, like_term, like_term))
            if {"people", "person_notes", "person_note_memories"} <= tables:
                person_name_match = " AND ".join("lower(people.name) LIKE ?" for _ in like_terms)
                related_clauses.append(
                    "EXISTS (SELECT 1 FROM people "
                    "JOIN person_notes ON person_notes.person_id = people.id "
                    "JOIN person_note_memories ON person_note_memories.person_note_id = person_notes.id "
                    "WHERE person_note_memories.memory_id = notes.id AND ("
                    f"{person_name_match}))"
                )
                related_parameters.extend(like_terms)
                person_note_match = " AND ".join(
                    "lower(person_notes.content) LIKE ?" for _ in like_terms
                )
                related_clauses.append(
                    "EXISTS (SELECT 1 FROM person_note_memories "
                    "JOIN person_notes ON person_notes.id = person_note_memories.person_note_id "
                    "WHERE person_note_memories.memory_id = notes.id AND ("
                    f"{person_note_match}))"
                )
                related_parameters.extend(like_terms)
            if {"projects", "project_items"} <= tables:
                project_name_match = " AND ".join(
                    "lower(projects.name) LIKE ?" for _ in like_terms
                )
                related_clauses.append(
                    "EXISTS (SELECT 1 FROM projects "
                    "JOIN project_items ON project_items.project_id = projects.id "
                    "WHERE project_items.memory_id = notes.id AND ("
                    f"{project_name_match}))"
                )
                related_parameters.extend(like_terms)

        with self._connection() as connection:
            if match:
                direct_rows = connection.execute(
                    f"""
                    SELECT notes.* FROM notes_fts
                    JOIN notes ON notes.id = notes_fts.rowid
                    WHERE notes_fts MATCH ?
                    {' AND ' + ' AND '.join(filters) if filters else ''}
                    ORDER BY bm25(notes_fts, 8.0, 1.0, 3.0, 5.0, 4.0, 2.0), notes.created_at DESC, notes.id DESC
                    {limit_clause}
                    """,
                    (match, *filter_parameters, *limit_parameters),
                ).fetchall()
                notes = [self._note(row, connection) for row in direct_rows]
                if related_clauses and (
                    result_limit is None or len(notes) < result_limit
                ):
                    excluded_ids = [int(note["id"]) for note in notes]
                    exclusion = ""
                    exclusion_parameters: list[object] = []
                    if excluded_ids:
                        exclusion = (
                            " AND notes.id NOT IN "
                            "(SELECT CAST(value AS INTEGER) FROM json_each(?))"
                        )
                        exclusion_parameters.append(json.dumps(excluded_ids))
                    related_limit = (
                        result_limit - len(notes) if result_limit is not None else None
                    )
                    related_limit_clause = (
                        " LIMIT ?" if related_limit is not None else ""
                    )
                    related_limit_parameters = (
                        (related_limit,) if related_limit is not None else ()
                    )
                    related_rows = connection.execute(
                        f"""SELECT notes.* FROM notes
                            WHERE ({' OR '.join(related_clauses)})
                            {' AND ' + ' AND '.join(filters) if filters else ''}
                            {exclusion}
                            ORDER BY notes.created_at DESC, notes.id DESC{related_limit_clause}""",
                        (
                            *related_parameters,
                            *filter_parameters,
                            *exclusion_parameters,
                            *related_limit_parameters,
                        ),
                    ).fetchall()
                    related_notes = [self._note(row, connection) for row in related_rows]
                    context_notes = [note for note in related_notes if note["linked_context"]]
                    if context_notes and any(note["record_type"] == "person" for note in notes):
                        context_ids = {note["id"] for note in context_notes}
                        remaining_notes = [
                            note for note in related_notes if note["id"] not in context_ids
                        ]
                        notes = [*context_notes, *remaining_notes, *notes]
                    else:
                        notes.extend(related_notes)
            else:
                rows = connection.execute(
                    f"SELECT notes.* FROM notes {filter_where} "
                    f"ORDER BY notes.created_at DESC, notes.id DESC{limit_clause}",
                    (*filter_parameters, *limit_parameters),
                ).fetchall()
                notes = [self._note(row, connection) for row in rows]
            results = [self._search_card(note, query) for note in notes]
            if selected_ids is None:
                return results
            results_by_id = {int(result["id"]): result for result in results}
            return [results_by_id[memory_id] for memory_id in selected_ids if memory_id in results_by_id]

    @staticmethod
    def _search_card(note: dict[str, object], query: str) -> dict[str, object]:
        terms = list(dict.fromkeys(_search_terms(query)))
        fields = {
            "title": str(note["title"] or ""),
            "content": str(note["content"] or ""),
            "folder_path": "\n".join(str(value) for value in note.get("folder_paths", []))
            or str(note.get("folder_path") or ""),
            "people": ", ".join(str(value) for value in note["people"]),
            "project": str(note["project"] or ""),
            "projects": ", ".join(str(value) for value in note["projects"]),
            "tags": ", ".join(str(value) for value in note["tags"]),
            "linked_context": "\n".join(str(value) for value in note["linked_context"]),
            "record_type": str(note["record_type"] or ""),
        }
        matched_fields = [
            name for name, value in fields.items()
            if any(re.search(re.escape(term), value, re.IGNORECASE) for term in terms)
        ]
        matched_terms = [
            term for term in terms
            if any(re.search(re.escape(term), value, re.IGNORECASE) for value in fields.values())
        ]
        content = str(note["content"])
        content_terms = [
            term for term in matched_terms
            if re.search(re.escape(term), content, re.IGNORECASE)
        ]
        if content_terms or not terms:
            first_content_match = min(
                (
                    match.start()
                    for term in content_terms
                    if (match := re.search(re.escape(term), content, re.IGNORECASE))
                ),
                default=0,
            )
            start = max(0, first_content_match - 90)
            end = min(len(content), first_content_match + 180)
            snippet = content[start:end]
            if start:
                snippet = "…" + snippet
            if end < len(content):
                snippet += "…"
        else:
            field = next(
                (
                    name for name in (
                        "title", "tags", "people", "projects", "project", "folder_path",
                        "record_type",
                    )
                    if name in matched_fields
                ),
                None,
            )
            if field is None:
                snippet = ""
            else:
                prefix = {
                    "title": "标题", "tags": "标签", "people": "人物", "projects": "项目",
                    "project": "项目", "folder_path": "文件夹", "record_type": "类型",
                }[field]
                snippet = f"{prefix}：{fields[field]}"
        source_href = f"/records/{note['id']}"
        if note["record_type"] == "conversation":
            for index, message in enumerate(note["conversation_messages"]):
                message_content = str(message.get("content") or "")
                if any(re.search(re.escape(term), message_content, re.IGNORECASE) for term in terms):
                    source_href += f"#message-{index}"
                    break
        return {
            **note,
            "snippet": snippet,
            "matched_terms": matched_terms,
            "matched_fields": matched_fields,
            "source_action": {"label": "打开来源记录", "href": source_href},
        }

    def search_timeline(
        self,
        query: str = "",
        tag: str | None = None,
        limit: int = 10,
        *,
        tags: Iterable[str] | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
        person: str | None = None,
        project: str | None = None,
        folder: str | None = None,
        source: str | None = None,
        neighbors: int = 1,
        timezone_name: str | None = None,
        archive_status: str = "active",
    ) -> dict[str, object]:
        """Group search cards by date and attach immediately adjacent records."""
        if not 0 <= neighbors <= 5:
            raise ValueError("neighbors must be between 0 and 5")
        selected_timezone = self._timezone_filter(timezone_name)
        results = self.search(
            query, tag=tag, limit=limit, tags=tags, after=after, before=before,
            person=person, project=project, folder=folder, source=source,
            timezone_name=timezone_name, archive_status=archive_status,
        )
        for result in results:
            result["neighbors"] = self._neighbors(
                int(result["id"]), neighbors, query, archive_status=archive_status
            )
        grouped: dict[str, list[dict[str, object]]] = {}
        for result in results:
            day = self._capture_date(
                str(result["created_at"]), selected_timezone
            ).isoformat()
            grouped.setdefault(day, []).append(result)
        for records in grouped.values():
            records.sort(
                key=lambda result: (
                    datetime.fromisoformat(
                        str(result["created_at"]).replace("Z", "+00:00")
                    ).astimezone(timezone.utc),
                    int(result["id"]),
                ),
                reverse=True,
            )
        return {
            "query": query,
            "count": len(results),
            "groups": [{"date": day, "results": items} for day, items in sorted(grouped.items(), reverse=True)],
        }

    def timeline(
        self,
        query: str = "",
        *,
        tags: Iterable[str] | None = None,
        person: str | None = None,
        project: str | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
        source: str | None = None,
        basis: str = "capture",
        limit: int | None = 500,
        timezone_name: str | None = None,
    ) -> dict[str, object]:
        """Return chronologically grouped memories using capture or occurrence dates.

        Memories without an occurrence date use their capture date in occurrence mode.
        """
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
        ):
            raise ValueError("展示数量必须是 1 到 500 之间的整数")
        normalized_basis = basis.strip().casefold()
        normalized_basis = {
            "captured": "capture",
            "occurred": "occurrence",
        }.get(normalized_basis, normalized_basis)
        if normalized_basis not in {"capture", "occurrence"}:
            raise ValueError("日期依据必须是 capture（记录日期）或 occurrence（事件日期）")
        selected_timezone = self._timezone_filter(timezone_name)
        results = self.search(
            query,
            tags=tags,
            person=person,
            project=project,
            after=after,
            before=before,
            source=source,
            limit=limit,
            date_basis=normalized_basis,
            timezone_name=timezone_name,
        )
        filtered: list[dict[str, object]] = []
        for result in results:
            capture_date = self._capture_date(
                str(result["created_at"]), selected_timezone
            ).isoformat()
            occurrence_date = result.get("occurrence_date")
            has_occurrence_date = bool(occurrence_date)
            effective_date = (
                str(occurrence_date) if normalized_basis == "occurrence" and has_occurrence_date
                else capture_date
            )
            filtered.append({
                **result,
                "effective_date": effective_date,
                "timeline_date_source": (
                    "occurrence" if normalized_basis == "occurrence" and has_occurrence_date
                    else "capture"
                ),
            })
        filtered.sort(key=lambda item: (
            str(item["effective_date"]),
            datetime.fromisoformat(str(item["created_at"]).replace("Z", "+00:00")).astimezone(
                timezone.utc
            ),
            int(item["id"]),
        ))
        grouped: dict[str, list[dict[str, object]]] = {}
        for result in filtered:
            grouped.setdefault(str(result["effective_date"]), []).append(result)
        return {
            "query": query,
            "basis": normalized_basis,
            "count": len(filtered),
            "groups": [
                {"date": day, "results": items}
                for day, items in sorted(grouped.items())
            ],
        }

    def _neighbors(
        self, note_id: int, count: int, query: str, *, archive_status: str = "active"
    ) -> list[dict[str, object]]:
        if count == 0:
            return []
        status_filter = {
            "active": "archived_at IS NULL",
            "archived": "archived_at IS NOT NULL",
            "all": "1",
        }[archive_status.strip().casefold()]
        with self._connection() as connection:
            current = connection.execute("SELECT created_at FROM notes WHERE id = ?", (note_id,)).fetchone()
            if current is None:
                return []
            before = connection.execute(
                "SELECT * FROM notes WHERE (created_at < ? OR (created_at = ? AND id < ?)) "
                f"AND {status_filter} AND NOT EXISTS ("
                "SELECT 1 FROM notes AS successor "
                "WHERE successor.supersedes_id = notes.id) "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (current["created_at"], current["created_at"], note_id, count),
            ).fetchall()
            after = connection.execute(
                "SELECT * FROM notes WHERE (created_at > ? OR (created_at = ? AND id > ?)) "
                f"AND {status_filter} AND NOT EXISTS ("
                "SELECT 1 FROM notes AS successor "
                "WHERE successor.supersedes_id = notes.id) "
                "ORDER BY created_at ASC, id ASC LIMIT ?",
                (current["created_at"], current["created_at"], note_id, count),
            ).fetchall()
            neighbors = [self._note(row, connection) for row in (*before, *after)]
        neighbors.sort(key=lambda item: (str(item["created_at"]), int(item["id"])))
        return [self._search_card(item, "") for item in neighbors]

    @staticmethod
    def _date_filter(value: str | date | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = value if isinstance(value, date) else date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("日期格式须为 YYYY-MM-DD") from error
        return parsed.isoformat()

    @staticmethod
    def _expiry_date_filter(value: str | date | None) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            raise TypeError("expiry date must be a date or an ISO YYYY-MM-DD string")
        if isinstance(value, date):
            return value.isoformat()
        if not isinstance(value, str):
            raise TypeError("expiry date must be a date or an ISO YYYY-MM-DD string")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("expiry date must use ISO YYYY-MM-DD format") from error
        if parsed.isoformat() != value:
            raise ValueError("expiry date must use ISO YYYY-MM-DD format")
        return parsed.isoformat()

    @staticmethod
    def _timezone_filter(timezone_name: str | None) -> ZoneInfo | None:
        if timezone_name is None:
            return None
        try:
            return ZoneInfo(timezone_name)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("时区必须是有效的 IANA 时区名称") from error

    @staticmethod
    def _capture_date(created_at: str, timezone: ZoneInfo | None) -> date:
        timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        timestamp = timestamp.astimezone(timezone) if timezone else timestamp.astimezone()
        return timestamp.date()

    def get(self, note_id: int | str) -> dict[str, object] | None:
        """Return one note by its direct identifier, or None when missing."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def create_correction(
        self, note_id: int | str, content: str
    ) -> dict[str, object] | None:
        """Create a corrected version of the current note without changing its history."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        if not isinstance(content, str):
            raise ValueError("更正正文必须是文本")
        cleaned_content = content.strip()
        if not cleaned_content:
            raise ValueError("更正正文不能为空")

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            original = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            if original is None:
                return None
            successor = connection.execute(
                "SELECT id FROM notes WHERE supersedes_id = ?", (identifier,)
            ).fetchone()
            if successor is not None:
                raise ValueError("只能更正当前版本；该记录已被取代")

            tags = [
                str(row["name"])
                for row in connection.execute(
                    "SELECT tags.name FROM tags "
                    "JOIN note_tags ON note_tags.tag_id = tags.id "
                    "WHERE note_tags.note_id = ? ORDER BY tags.name COLLATE NOCASE",
                    (identifier,),
                ).fetchall()
            ]
            bookmark_folders: list[str] = []
            bookmark_titles: list[str] = []
            bookmark_note = str(original["bookmark_note"] or "")
            corrected_content = cleaned_content
            folder_path = str(original["folder_path"] or "")
            if original["record_type"] == "bookmark":
                bookmark_folders, bookmark_titles = self._bookmark_metadata(original, connection)
                bookmark_note = cleaned_content
                corrected_content = self._bookmark_content(
                    str(original["source_url"] or ""),
                    bookmark_folders,
                    bookmark_titles,
                    bookmark_note,
                )
                folder_path = "\n".join(bookmark_folders)

            now = _timestamp()
            cursor = connection.execute(
                """INSERT INTO notes(
                       title, content, created_at, updated_at, people_json, project,
                       record_type, source_url, folder_path, source_conversation_id,
                       source_conversation_branch, source_file, conversation_messages,
                       occurrence_date, bookmark_folder, bookmark_folders_json,
                       bookmark_titles_json, bookmark_note, pinned_at, expires_on,
                       reviewed_at, archived_at, supersedes_id
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    original["title"],
                    corrected_content,
                    now,
                    now,
                    original["people_json"],
                    original["project"],
                    original["record_type"],
                    original["source_url"],
                    folder_path,
                    original["source_conversation_id"],
                    original["source_conversation_branch"],
                    original["source_file"],
                    original["conversation_messages"],
                    original["occurrence_date"],
                    bookmark_folders[0] if bookmark_folders else original["bookmark_folder"],
                    json.dumps(
                        bookmark_folders, ensure_ascii=False
                    ) if original["record_type"] == "bookmark" else original["bookmark_folders_json"],
                    json.dumps(
                        bookmark_titles, ensure_ascii=False
                    ) if original["record_type"] == "bookmark" else original["bookmark_titles_json"],
                    bookmark_note,
                    original["pinned_at"],
                    original["expires_on"],
                    original["reviewed_at"],
                    original["archived_at"],
                    identifier,
                ),
            )
            corrected_id = int(cursor.lastrowid)
            if original["record_type"] == "bookmark":
                for folder in bookmark_folders:
                    connection.execute(
                        "INSERT OR IGNORE INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                        (corrected_id, folder),
                    )
            self._save_tags(connection, corrected_id, tags)
            corrected = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (corrected_id,)
            ).fetchone()
            return self._note(corrected, connection)

    @staticmethod
    def _clone_version(
        connection: sqlite3.Connection, source_id: int, supersedes_id: int
    ) -> dict[str, object] | None:
        now = _timestamp()
        cursor = connection.execute(
            """INSERT INTO notes(
                   title, content, created_at, updated_at, people_json, project,
                   record_type, source_url, folder_path, source_conversation_id,
                   source_conversation_branch, source_file, conversation_messages,
                   occurrence_date, bookmark_folder, bookmark_folders_json,
                   bookmark_titles_json, bookmark_note, pinned_at, expires_on,
                   reviewed_at, archived_at, supersedes_id
               )
               SELECT title, content, ?, ?, people_json, project, record_type,
                      source_url, folder_path, source_conversation_id,
                      source_conversation_branch, source_file, conversation_messages,
                      occurrence_date, bookmark_folder, bookmark_folders_json,
                      bookmark_titles_json, bookmark_note, pinned_at, expires_on,
                      reviewed_at, archived_at, ?
               FROM notes WHERE id = ?""",
            (now, now, supersedes_id, source_id),
        )
        if cursor.rowcount == 0:
            return None
        restored_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO note_tags(note_id, tag_id) "
            "SELECT ?, tag_id FROM note_tags WHERE note_id = ?",
            (restored_id, source_id),
        )
        connection.execute(
            "INSERT INTO bookmark_folders(note_id, folder_path) "
            "SELECT ?, folder_path FROM bookmark_folders WHERE note_id = ? ORDER BY id",
            (restored_id, source_id),
        )
        restored = connection.execute(
            "SELECT * FROM notes WHERE id = ?", (restored_id,)
        ).fetchone()
        return MemoryStore._note(restored, connection)

    def restore_version(
        self, current_id: int | str, source_version_id: int | str
    ) -> dict[str, object] | None:
        """Append a new current version by restoring a version from its history."""
        try:
            current_identifier = int(current_id)
            source_identifier = int(source_version_id)
        except (TypeError, ValueError):
            return None

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT id, supersedes_id FROM notes WHERE id = ?",
                (current_identifier,),
            ).fetchone()
            source = connection.execute(
                "SELECT id FROM notes WHERE id = ?", (source_identifier,)
            ).fetchone()
            if current is None or source is None:
                return None
            successor = connection.execute(
                "SELECT id FROM notes WHERE supersedes_id = ?",
                (current_identifier,),
            ).fetchone()
            if successor is not None:
                raise ValueError("只能从当前版本恢复；该记录已被取代")

            chain_ids: set[int] = set()
            ancestor = current
            while ancestor is not None:
                ancestor_id = int(ancestor["id"])
                if ancestor_id in chain_ids:
                    raise ValueError("记忆更正链无效，无法恢复版本")
                chain_ids.add(ancestor_id)
                parent_id = ancestor["supersedes_id"]
                if parent_id is None:
                    break
                ancestor = connection.execute(
                    "SELECT id, supersedes_id FROM notes WHERE id = ?",
                    (int(parent_id),),
                ).fetchone()
            if source_identifier not in chain_ids:
                raise ValueError("只能恢复同一条记忆更正链中的版本")

            return self._clone_version(
                connection, source_identifier, current_identifier
            )

    def version_history(self, note_id: int | str) -> list[dict[str, object]]:
        """Return a note's complete correction chain, ordered from oldest to newest."""
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return []
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, supersedes_id FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            if row is None:
                return []

            root_id = identifier
            ancestors = {identifier}
            while row["supersedes_id"] is not None:
                parent_id = int(row["supersedes_id"])
                if parent_id in ancestors:
                    break
                ancestors.add(parent_id)
                root_id = parent_id
                row = connection.execute(
                    "SELECT id, supersedes_id FROM notes WHERE id = ?", (root_id,)
                ).fetchone()
                if row is None:
                    break

            history: list[dict[str, object]] = []
            seen: set[int] = set()
            current_id = root_id
            current_version_id: int | None = None
            while current_id not in seen:
                seen.add(current_id)
                current = connection.execute(
                    "SELECT * FROM notes WHERE id = ?", (current_id,)
                ).fetchone()
                if current is None:
                    break
                history.append(self._note(current, connection))
                current_version_id = current_id
                successor = connection.execute(
                    "SELECT id FROM notes WHERE supersedes_id = ?",
                    (current_id,),
                ).fetchone()
                if successor is None:
                    break
                current_id = int(successor["id"])
            for version in history:
                version["is_current"] = int(version["id"]) == current_version_id
            return history

    def version_diff(
        self, old_id: int | str, new_id: int | str
    ) -> dict[str, object] | None:
        """Compare two versions in one correction chain without changing either."""
        try:
            old_identifier = int(old_id)
            new_identifier = int(new_id)
        except (TypeError, ValueError):
            return None

        history = self.version_history(old_identifier)
        if not history:
            return None
        versions = {int(version["id"]): version for version in history}
        if new_identifier not in versions:
            if self.get(new_identifier) is None:
                return None
            raise ValueError("只能比较同一条记忆更正链中的版本。")

        before = versions[old_identifier]
        after = versions[new_identifier]
        before_content = str(before["content"])
        after_content = str(after["content"])
        diff = [
            line.removesuffix("\n").replace("\r", "\\r")
            for line in unified_diff(
                before_content.splitlines(keepends=True),
                after_content.splitlines(keepends=True),
                fromfile=f"#{old_identifier}",
                tofile=f"#{new_identifier}",
                lineterm="",
            )
        ]
        current = next(version for version in history if version["is_current"])
        return {
            "before": before,
            "after": after,
            "current": current,
            "changed": before_content != after_content,
            "unified_diff": diff,
        }

    def archive_memories(
        self,
        query: str = "",
        tags: Iterable[str] | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
    ) -> list[dict[str, object]]:
        """Archive matching active memories and return only records newly archived."""
        selected_tags = _clean_tags(tags)
        if not query.strip() and not selected_tags and after is None and before is None:
            raise ValueError("archiving memories requires at least one filter")
        after_text = self._date_filter(after)
        before_text = self._date_filter(before)
        if after_text is not None and before_text is not None and after_text > before_text:
            raise ValueError("开始日期不能晚于结束日期")
        matches = self.search(
            query,
            limit=None,
            tags=selected_tags,
            after=after_text,
            before=before_text,
            archive_status="active",
        )
        if not matches:
            return []
        memory_ids = [int(memory["id"]) for memory in matches]
        archived_at = _timestamp()
        archived: list[dict[str, object]] = []
        with self._connection() as connection:
            for memory_id in memory_ids:
                cursor = connection.execute(
                    "UPDATE notes SET archived_at = ? WHERE id = ? AND archived_at IS NULL",
                    (archived_at, memory_id),
                )
                if cursor.rowcount:
                    row = connection.execute(
                        "SELECT * FROM notes WHERE id = ?", (memory_id,)
                    ).fetchone()
                    if row is not None:
                        archived.append(self._note(row, connection))
        return archived

    def list_archived(
        self,
        query: str = "",
        tags: Iterable[str] | None = None,
        after: str | date | None = None,
        before: str | date | None = None,
        limit: int | None = 100,
    ) -> list[dict[str, object]]:
        """List archived memories using the normal search filters."""
        return self.search(
            query,
            limit=limit,
            tags=tags,
            after=after,
            before=before,
            archive_status="archived",
        )

    def restore_memories(self, ids: Iterable[int | str]) -> list[dict[str, object]]:
        """Restore archived memories by identifier and return only restored records."""
        selected_ids: list[int] = []
        seen_ids: set[int] = set()
        for memory_id in ids:
            try:
                identifier = int(memory_id)
            except (TypeError, ValueError):
                continue
            if identifier not in seen_ids:
                seen_ids.add(identifier)
                selected_ids.append(identifier)
        if not selected_ids:
            return []

        restored: list[dict[str, object]] = []
        with self._connection() as connection:
            for identifier in selected_ids:
                cursor = connection.execute(
                    "UPDATE notes SET archived_at = NULL WHERE id = ? AND archived_at IS NOT NULL",
                    (identifier,),
                )
                if cursor.rowcount:
                    row = connection.execute(
                        "SELECT * FROM notes WHERE id = ?", (identifier,)
                    ).fetchone()
                    if row is not None:
                        restored.append(self._note(row, connection))
        return restored

    def list_unreviewed_memories(
        self, limit: int | None = None
    ) -> list[dict[str, object]]:
        """Return pending memories in insertion order, with their normal record data."""
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int)):
            raise TypeError("limit must be an integer or None")
        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative")
        limit_clause = " LIMIT ?" if limit is not None else ""
        parameters = (limit,) if limit is not None else ()
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM notes WHERE reviewed_at IS NULL ORDER BY id ASC" + limit_clause,
                parameters,
            ).fetchall()
            return [self._note(row, connection) for row in rows]

    def mark_memory_reviewed(self, memory_id: int | str) -> dict[str, object] | None:
        """Mark a memory reviewed and return its record, or None when missing."""
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE notes SET reviewed_at = COALESCE(reviewed_at, ?) WHERE id = ?",
                (_timestamp(), identifier),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def set_expiry(
        self, note_id: int | str, expires_on: str | date | None
    ) -> dict[str, object] | None:
        """Set or clear a memory's optional expiry date."""
        normalized_expires_on = self._expiry_date_filter(expires_on)
        try:
            identifier = int(note_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            connection.execute(
                "UPDATE notes SET expires_on = ?, updated_at = ? WHERE id = ?",
                (normalized_expires_on, _timestamp(), identifier),
            )
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def list_by_expiry(
        self,
        status: str = "all",
        after: str | date | None = None,
        before: str | date | None = None,
        within: int | None = None,
        today: str | date | None = None,
    ) -> list[dict[str, object]]:
        """List expiring memories, optionally filtered by date range and status."""
        if status not in {"all", "upcoming", "expired"}:
            raise ValueError("status must be all, upcoming, or expired")
        normalized_after = self._expiry_date_filter(after)
        normalized_before = self._expiry_date_filter(before)
        normalized_today = self._expiry_date_filter(today) or date.today().isoformat()
        if within is None:
            window = 30
        elif isinstance(within, bool) or not isinstance(within, int):
            raise TypeError("within must be a non-negative integer")
        elif within < 0:
            raise ValueError("within must be a non-negative integer")
        else:
            window = within

        clauses = ["expires_on IS NOT NULL"]
        parameters: list[object] = []
        if status == "upcoming":
            current_date = date.fromisoformat(normalized_today)
            if window > (date.max - current_date).days:
                raise ValueError("within exceeds the supported date range")
            clauses.extend(("expires_on >= ?", "expires_on <= ?"))
            end_date = current_date + timedelta(days=window)
            parameters.extend((normalized_today, end_date.isoformat()))
        elif status == "expired":
            clauses.append("expires_on < ?")
            parameters.append(normalized_today)
        if normalized_after is not None:
            clauses.append("expires_on >= ?")
            parameters.append(normalized_after)
        if normalized_before is not None:
            clauses.append("expires_on <= ?")
            parameters.append(normalized_before)

        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM notes WHERE {' AND '.join(clauses)} "
                "ORDER BY expires_on ASC, id ASC",
                parameters,
            ).fetchall()
            return [self._note(row, connection) for row in rows]

    def pin_memory(self, memory_id: int | str) -> dict[str, object] | None:
        """Pin a memory and return its serialized record, or None when missing."""
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE notes SET pinned_at = COALESCE(pinned_at, ?) WHERE id = ?",
                (_timestamp(), identifier),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def unpin_memory(self, memory_id: int | str) -> dict[str, object] | None:
        """Unpin a memory and return its serialized record, or None when missing."""
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return None
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE notes SET pinned_at = NULL WHERE id = ?", (identifier,)
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
            return self._note(row, connection) if row is not None else None

    def list_pinned_memories(self) -> list[dict[str, object]]:
        """Return pinned memories in the order they were first pinned."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM notes WHERE pinned_at IS NOT NULL ORDER BY pinned_at, id"
            ).fetchall()
            return [self._note(row, connection) for row in rows]

    def source_context(
        self, memory_id: int | str, limit: int | None = None
    ) -> dict[str, object] | None:
        """Return a memory and records with the same nonempty source identifier."""
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
        ):
            raise ValueError("展示数量必须是 1 到 500 之间的整数")
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return None

        with self._connection() as connection:
            hit = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (identifier,)
            ).fetchone()
            if hit is None:
                return None

            source_field = next(
                (
                    field
                    for field in ("source_url", "source_conversation_id", "source_file")
                    if hit[field] is not None and str(hit[field]).strip()
                ),
                None,
            )
            source_value = hit[source_field] if source_field is not None else None
            if source_field is None:
                rows = [hit]
            else:
                order = "ORDER BY created_at DESC, id DESC"
                if limit is None:
                    rows = connection.execute(
                        f"SELECT * FROM notes WHERE {source_field} = ? {order}",
                        (source_value,),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        f"SELECT * FROM notes WHERE {source_field} = ? AND id != ? "
                        f"{order} LIMIT ?",
                        (source_value, identifier, limit - 1),
                    ).fetchall()
                    rows.append(hit)
                    rows.sort(
                        key=lambda row: (row["created_at"], row["id"]),
                        reverse=True,
                    )

            return {
                "source_field": source_field,
                "source_value": source_value,
                "records": [self._note(row, connection) for row in rows],
            }

    @staticmethod
    def _local_source_relocation_roots(
        old_root: str | Path, new_root: str | Path
    ) -> tuple[Path, Path]:
        if not str(old_root).strip() or not str(new_root).strip():
            raise ValueError("请提供旧目录和新目录")
        try:
            return (
                Path(os.path.abspath(Path(old_root).expanduser())),
                Path(os.path.abspath(Path(new_root).expanduser())),
            )
        except (TypeError, ValueError) as error:
            raise ValueError("旧目录和新目录必须是有效路径") from error

    @staticmethod
    def _local_source_relocation_target(
        source_file: str, old_root: Path, new_root: Path
    ) -> tuple[Path | None, str | None, str]:
        if source_file.casefold().startswith(("https://", "http://")):
            return None, "网页来源不属于本地来源，未迁移", "web"
        source_path = Path(source_file)
        if source_path.is_absolute():
            try:
                relative_path = source_path.relative_to(old_root)
            except ValueError:
                return None, "来源路径不在旧目录内", "absolute"
            if ".." in relative_path.parts:
                return None, "来源路径包含越界组件", "absolute"
            relative_parts = relative_path.parts
            source_path_kind = "absolute"
        else:
            windows_path = PureWindowsPath(source_file)
            if windows_path.drive or windows_path.root:
                return None, "Windows 路径格式暂不支持迁移", "unsupported_windows"
            relative_path = PurePosixPath(source_file)
            if relative_path.is_absolute() or not relative_path.parts:
                return None, "来源相对路径无效", "relative_identifier"
            if ".." in relative_path.parts:
                return None, "来源相对路径包含 ..", "relative_identifier"
            relative_parts = relative_path.parts
            source_path_kind = "relative_identifier"

        return new_root.joinpath(*relative_parts), None, source_path_kind

    @classmethod
    def _local_source_relocation_plan(
        cls,
        connection: sqlite3.Connection,
        old_root: Path,
        new_root: Path,
    ) -> list[dict[str, object]]:
        rows = connection.execute(
            "SELECT id, source_file, source_url FROM notes "
            "WHERE (source_file IS NOT NULL AND trim(source_file) <> '') "
            "OR (source_url IS NOT NULL AND trim(source_url) <> '') ORDER BY id"
        ).fetchall()
        plan: list[dict[str, object]] = []
        for row in rows:
            source_file = str(row["source_file"] or "")
            source_url = str(row["source_url"] or "")
            if source_url.strip():
                plan.append({
                    "id": int(row["id"]),
                    "source_file": source_file or None,
                    "source_url": source_url,
                    "source_path_kind": "web",
                    "target_file": None,
                    "target_exists": None,
                    "status": "skipped",
                    "reason": "网页来源不属于本地来源，未迁移",
                })
                continue
            if not source_file.strip():
                continue
            target_path, reason, source_path_kind = cls._local_source_relocation_target(
                source_file, old_root, new_root
            )
            if target_path is None or reason is not None:
                plan.append({
                    "id": int(row["id"]),
                    "source_file": source_file,
                    "source_path_kind": source_path_kind,
                    "target_file": None,
                    "target_exists": None,
                    "status": "skipped",
                    "reason": reason,
                })
                continue

            target_file = str(target_path)
            target_exists = target_path.is_file()
            item: dict[str, object] = {
                "id": int(row["id"]),
                "source_file": source_file,
                "source_path_kind": source_path_kind,
                "target_file": target_file,
                "target_exists": target_exists,
                "status": "ready" if target_exists else "missing",
                "reason": None if target_exists else "目标文件不存在",
            }
            plan.append(item)
        return plan

    def preview_local_source_relocation(
        self, old_root: str | Path, new_root: str | Path
    ) -> list[dict[str, object]]:
        """Preview source paths matched beneath an old root.

        Absolute paths must be component-wise inside ``old_root``. Relative
        source identifiers are treated as legacy paths rooted at ``old_root``;
        their original values are retained in the plan. Web sources and paths
        outside the supported scope appear as skipped entries and are never
        relocated.
        """
        old_root_path, new_root_path = self._local_source_relocation_roots(
            old_root, new_root
        )
        with self._connection() as connection:
            return self._local_source_relocation_plan(
                connection, old_root_path, new_root_path
            )

    def apply_local_source_relocation(
        self, old_root: str | Path, new_root: str | Path
    ) -> list[dict[str, object]]:
        """Update local source paths whose corresponding target files exist."""
        if self.read_only:
            raise ValueError("只读模式下无法应用来源路径搬迁")
        old_root_path, new_root_path = self._local_source_relocation_roots(
            old_root, new_root
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            report = self._local_source_relocation_plan(
                connection, old_root_path, new_root_path
            )
            for item in report:
                if item["status"] == "missing":
                    item["reason"] = "目标文件不存在，未更新"
                    continue
                if item["status"] != "ready":
                    continue
                connection.execute(
                    "UPDATE notes SET source_file = ? WHERE id = ?",
                    (item["target_file"], item["id"]),
                )
                item["status"] = "updated"
                item["reason"] = "已更新"
            return report

    @staticmethod
    def _knowledge_link_ids(memory_id: int | str, related_id: int | str) -> tuple[int, int]:
        try:
            memory = int(memory_id)
            related = int(related_id)
        except (TypeError, ValueError) as error:
            raise ValueError("记忆编号必须是正整数") from error
        if memory < 1 or related < 1:
            raise ValueError("记忆编号必须是正整数")
        if memory == related:
            raise ValueError("不能把记忆关联到自身")
        return min(memory, related), max(memory, related)

    @staticmethod
    def _clean_link_description(description: str) -> str:
        if not isinstance(description, str):
            raise ValueError("关联说明必须是文本")
        cleaned = description.strip()
        if len(cleaned) > 300:
            raise ValueError("关联说明不能超过 300 个字符")
        return cleaned

    @staticmethod
    def _knowledge_link_row(
        row: sqlite3.Row, memory_id: int
    ) -> dict[str, object]:
        """Shape one shared relation from the current memory's point of view."""
        return {
            "id": int(row["link_id"]),
            "link_id": int(row["link_id"]),
            "source_id": int(row["source_id"]),
            "target_id": int(row["target_id"]),
            "memory_id": memory_id,
            "related_id": int(row["related_id"]),
            "description": row["description"],
            "link_created_at": row["link_created_at"],
            "link_updated_at": row["link_updated_at"],
            "title": row["title"],
            "content": row["content"],
            "record_type": row["record_type"],
            "source_url": row["source_url"],
            "note_created_at": row["note_created_at"],
        }

    @staticmethod
    def _knowledge_link_select() -> str:
        return """
            SELECT links.id AS link_id, links.first_note_id AS source_id,
                   links.second_note_id AS target_id, links.description,
                   links.created_at AS link_created_at,
                   links.updated_at AS link_updated_at,
                   related.id AS related_id, related.title, related.content,
                   related.record_type, related.source_url,
                   related.created_at AS note_created_at
            FROM knowledge_links AS links
            JOIN notes AS related ON related.id = CASE
                WHEN links.first_note_id = ? THEN links.second_note_id
                ELSE links.first_note_id END
            WHERE links.first_note_id = ? OR links.second_note_id = ?
            ORDER BY related.created_at DESC, related.id DESC
        """

    def list_knowledge_links(self, memory_id: int | str) -> list[dict[str, object]]:
        """List linked memories from either endpoint, with the shared explanation."""
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return []
        if identifier < 1:
            return []
        with self._connection() as connection:
            rows = connection.execute(
                self._knowledge_link_select(), (identifier, identifier, identifier)
            ).fetchall()
            return [self._knowledge_link_row(row, identifier) for row in rows]

    def browse_knowledge_links(
        self, memory_id: int | str, depth: int = 2
    ) -> list[dict[str, object]]:
        """Browse linked memories breadth-first, returning each shortest path once."""
        if isinstance(depth, bool) or not isinstance(depth, int) or depth < 1:
            raise ValueError("遍历深度必须是正整数")
        try:
            identifier = int(memory_id)
        except (TypeError, ValueError):
            return []
        if identifier < 1:
            return []

        paths = {identifier: [identifier]}
        queue = [identifier]
        results: list[dict[str, object]] = []
        with self._connection() as connection:
            if connection.execute(
                "SELECT 1 FROM notes WHERE id = ?", (identifier,)
            ).fetchone() is None:
                return []
            position = 0
            while position < len(queue):
                current_id = queue[position]
                position += 1
                current_path = paths[current_id]
                current_depth = len(current_path) - 1
                if current_depth >= depth:
                    continue
                rows = connection.execute(
                    """SELECT related.id, related.title
                       FROM knowledge_links AS links
                       JOIN notes AS related ON related.id = CASE
                           WHEN links.first_note_id = ? THEN links.second_note_id
                           ELSE links.first_note_id END
                       WHERE links.first_note_id = ? OR links.second_note_id = ?
                       ORDER BY related.id""",
                    (current_id, current_id, current_id),
                ).fetchall()
                for row in rows:
                    related_id = int(row["id"])
                    if related_id in paths:
                        continue
                    path = [*current_path, related_id]
                    paths[related_id] = path
                    queue.append(related_id)
                    results.append(
                        {
                            "id": related_id,
                            "title": row["title"],
                            "depth": current_depth + 1,
                            "path": path,
                        }
                    )
        results.sort(key=lambda item: (item["depth"], item["id"]))
        return results

    def add_knowledge_link(
        self, memory_id: int | str, related_id: int | str, description: str = ""
    ) -> dict[str, object] | None:
        """Create a symmetric link; return None if either memory is missing."""
        first, second = self._knowledge_link_ids(memory_id, related_id)
        cleaned = self._clean_link_description(description)
        now = _timestamp()
        with self._connection() as connection:
            count = connection.execute(
                "SELECT count(*) FROM notes WHERE id IN (?, ?)", (first, second)
            ).fetchone()[0]
            if count != 2:
                return None
            cursor = connection.execute(
                """INSERT INTO knowledge_links(first_note_id, second_note_id, description,
                       created_at, updated_at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(first_note_id, second_note_id) DO NOTHING""",
                (first, second, cleaned, now, now),
            )
            if not cursor.rowcount:
                raise ValueError("这两条记忆已经关联")
            row = connection.execute(
                self._knowledge_link_select(), (int(memory_id), int(memory_id), int(memory_id))
            )
            for item in row.fetchall():
                if int(item["related_id"]) == int(related_id):
                    return self._knowledge_link_row(item, int(memory_id))
        return None

    def update_knowledge_link(
        self, memory_id: int | str, related_id: int | str, description: str
    ) -> dict[str, object] | None:
        """Edit a shared link explanation from either memory endpoint."""
        first, second = self._knowledge_link_ids(memory_id, related_id)
        cleaned = self._clean_link_description(description)
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE knowledge_links SET description = ?, updated_at = ? "
                "WHERE first_note_id = ? AND second_note_id = ?",
                (cleaned, _timestamp(), first, second),
            )
            if not cursor.rowcount:
                return None
            rows = connection.execute(
                self._knowledge_link_select(), (int(memory_id), int(memory_id), int(memory_id))
            ).fetchall()
            for row in rows:
                if int(row["related_id"]) == int(related_id):
                    return self._knowledge_link_row(row, int(memory_id))
        return None

    def remove_knowledge_link(self, memory_id: int | str, related_id: int | str) -> bool:
        """Remove the symmetric link between two memories, regardless of endpoint order."""
        first, second = self._knowledge_link_ids(memory_id, related_id)
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM knowledge_links WHERE first_note_id = ? AND second_note_id = ?",
                (first, second),
            )
            return cursor.rowcount > 0

    def edit(
        self,
        note_id: int | str,
        *,
        content: str | None = None,
        tags: Iterable[str] | str | None = None,
        title: str | None = None,
        clear_title: bool = False,
        occurrence_date: str | date | None = None,
        clear_occurrence_date: bool = False,
        expires_on: str | date | None = None,
        clear_expires_on: bool = False,
    ) -> dict[str, object] | None:
        """Update supplied note fields and return the updated record."""
        if occurrence_date is not None and clear_occurrence_date:
            raise ValueError("provide an occurrence date or clear it, not both")
        if expires_on is not None and clear_expires_on:
            raise ValueError("provide an expiry date or clear it, not both")
        normalized_occurrence_date = self._date_filter(occurrence_date)
        normalized_expires_on = self._expiry_date_filter(expires_on)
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
        if normalized_occurrence_date is not None:
            assignments.append("occurrence_date = ?")
            parameters.append(normalized_occurrence_date)
        elif clear_occurrence_date:
            assignments.append("occurrence_date = NULL")
        if normalized_expires_on is not None:
            assignments.append("expires_on = ?")
            parameters.append(normalized_expires_on)
        elif clear_expires_on:
            assignments.append("expires_on = NULL")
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

    def set_occurrence_date(
        self, note_id: int | str, occurrence_date: str | date | None
    ) -> dict[str, object] | None:
        """Set or clear a memory's optional occurrence date without changing capture time."""
        if occurrence_date is None:
            return self.edit(note_id, clear_occurrence_date=True)
        return self.edit(note_id, occurrence_date=occurrence_date)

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
        self,
        path: str | Path,
        tags: Iterable[str] | str | None = (),
        *,
        require_date: bool = False,
    ) -> list[dict[str, object]]:
        """Import Markdown files and return one result per file.

        A file's path relative to the requested directory is used as its source
        identifier.  Re-importing an unchanged source returns a ``skipped``
        result, while a changed source creates a new record and returns
        ``changed``.  Date parsing is intentionally optional so this API remains
        compatible with general Markdown notes.  Callers importing diary files
        can set ``require_date`` to reject files whose names do not begin with a
        valid ISO date.
        """
        markdown_sources = self._markdown_sources(path)
        shared_tags = _clean_tags(tags)
        results: list[dict[str, object]] = []
        with self._connection() as connection:
            for markdown_file, source_file in markdown_sources:
                filename = markdown_file.name
                common = {
                    "filename": filename,
                    "source_file": source_file,
                }
                try:
                    text = markdown_file.read_text(encoding="utf-8")
                    metadata, content = self._split_frontmatter(text)
                    title = self._markdown_title(content) or markdown_file.stem
                    file_tags = _clean_tags(metadata.get("tags", []))
                    occurrence_date = self._markdown_occurrence_date(filename)
                except (OSError, UnicodeError) as error:
                    results.append({
                        **common,
                        "importable": False,
                        "occurrence_date": None,
                        "error": self._markdown_read_error(error),
                    })
                    continue

                importable = occurrence_date is not None
                warning = None if importable else "无法识别日期"
                if require_date and not importable:
                    results.append({
                        **common,
                        "title": title,
                        "content": content,
                        "occurrence_date": None,
                        "importable": False,
                        "warning": warning,
                        "error": warning,
                    })
                    continue

                selected_tags = shared_tags + file_tags
                try:
                    existing_row = connection.execute(
                        "SELECT * FROM notes WHERE source_file = ? "
                        "ORDER BY id DESC LIMIT 1",
                        (source_file,),
                    ).fetchone()
                    if existing_row is not None and self._markdown_record_matches(
                        existing_row,
                        connection,
                        content=content,
                        title=title,
                        tags=selected_tags,
                        occurrence_date=occurrence_date,
                    ):
                        record = self._note(existing_row, connection)
                        status = "skipped"
                    else:
                        record = self._add_with_connection(
                            connection,
                            content or title,
                            selected_tags,
                            title=title,
                            source_file=source_file,
                            occurrence_date=occurrence_date,
                        )
                        status = "changed" if existing_row is not None else "added"
                except (sqlite3.Error, ValueError, TypeError):
                    results.append({
                        **common,
                        "occurrence_date": occurrence_date,
                        "importable": importable,
                        "warning": warning,
                        "error": "无法写入记忆库",
                    })
                    continue

                results.append({
                    **record,
                    **common,
                    "status": status,
                    "importable": importable,
                    "warning": warning,
                })
        return results

    def preview_markdown(
        self, path: str | Path, *, require_date: bool = False
    ) -> list[dict[str, object]]:
        """Preview a Markdown file or all Markdown files under a directory."""
        previews: list[dict[str, object]] = []
        for markdown_file, source_file in self._markdown_sources(path):
            filename = markdown_file.name
            try:
                text = markdown_file.read_text(encoding="utf-8")
                _, content = self._split_frontmatter(text)
                title = self._markdown_title(content) or markdown_file.stem
            except (OSError, UnicodeError) as error:
                previews.append({
                    "filename": filename,
                    "source_file": source_file,
                    "title": None,
                    "content": None,
                    "occurrence_date": None,
                    "importable": False,
                    "error": self._markdown_read_error(error),
                })
            else:
                occurrence_date = self._markdown_occurrence_date(filename)
                importable = occurrence_date is not None
                warning = None if importable else "无法识别日期"
                previews.append({
                    "filename": filename,
                    "source_file": source_file,
                    "title": title,
                    "content": content,
                    "occurrence_date": occurrence_date,
                    "importable": importable,
                    "warning": warning,
                    "error": warning if require_date and not importable else None,
                })
        return previews

    @staticmethod
    def _markdown_sources(path: str | Path) -> list[tuple[Path, str]]:
        """Return Markdown paths and source identifiers relative to ``path``.

        Directory imports use the directory itself as the root, preserving
        nested subdirectories in POSIX form.  Single-file imports use the
        containing directory as the root, so the source identifier is the file
        name for backwards compatibility.
        """
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise ValueError("请提供 Markdown 文件或包含 Markdown 文件的目录")
        try:
            source = Path(path).expanduser()
        except (TypeError, ValueError) as error:
            raise ValueError(
                "请提供 Markdown 文件或包含 Markdown 文件的目录"
            ) from error
        markdown_files = MemoryStore._markdown_files(source)
        root = source if source.is_dir() else source.parent
        return [
            (markdown_file, markdown_file.relative_to(root).as_posix())
            for markdown_file in markdown_files
        ]

    @staticmethod
    def _markdown_occurrence_date(filename: str) -> str | None:
        """Extract a valid ``YYYY-MM-DD`` prefix from a Markdown filename."""
        match = re.match(r"^(\d{4}-\d{2}-\d{2})", filename)
        if match is None:
            return None
        candidate = match.group(1)
        try:
            parsed = date.fromisoformat(candidate)
        except ValueError:
            return None
        return parsed.isoformat() if parsed.isoformat() == candidate else None

    @staticmethod
    def _markdown_record_matches(
        row: sqlite3.Row,
        connection: sqlite3.Connection,
        *,
        content: str,
        title: str,
        tags: Iterable[str] | str | None,
        occurrence_date: str | None,
    ) -> bool:
        existing_tags = [
            item["name"]
            for item in connection.execute(
                "SELECT tags.name FROM tags JOIN note_tags ON note_tags.tag_id = tags.id "
                "WHERE note_tags.note_id = ?",
                (row["id"],),
            ).fetchall()
        ]
        return (
            str(row["content"] or "") == content.strip()
            and str(row["title"] or "") == title.strip()
            and (row["occurrence_date"] or None) == occurrence_date
            and _clean_tags(existing_tags) == _clean_tags(tags)
        )

    @staticmethod
    def _markdown_files(path: str | Path) -> list[Path]:
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise ValueError("请提供 Markdown 文件或包含 Markdown 文件的目录")
        try:
            source = Path(path).expanduser()
        except (TypeError, ValueError) as error:
            raise ValueError(
                "请提供 Markdown 文件或包含 Markdown 文件的目录"
            ) from error
        if source.is_dir():
            return sorted(
                item for item in source.rglob("*")
                if item.is_file() and item.suffix.lower() == ".md"
            )
        if source.is_file() and source.suffix.lower() == ".md":
            return [source]
        raise ValueError("请提供 Markdown 文件或包含 Markdown 文件的目录")

    @staticmethod
    def _markdown_read_error(error: OSError | UnicodeError) -> str:
        if isinstance(error, UnicodeError):
            return "无法读取 Markdown 文件：文件不是有效的 UTF-8 编码"
        if isinstance(error, PermissionError):
            return "无法读取 Markdown 文件：权限不足"
        if isinstance(error, FileNotFoundError):
            return "无法读取 Markdown 文件：文件已不存在"
        return "无法读取 Markdown 文件"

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
            match = re.match(r"^ {0,3}#(?!#)\s+(.+?)\s*#*\s*$", line)
            if match:
                title = match.group(1).strip()
                if title:
                    return title
        return None
