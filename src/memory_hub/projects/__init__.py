"""Projects that organize existing memories into durable briefs."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from memory_hub.store import MemoryStore


LINK_KINDS = ("decision", "question", "next_step")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProjectStore:
    """Store project organization and status alongside the existing memories."""

    def __init__(self, db_path: str | Path | None = None):
        # MemoryStore owns the existing notes schema and connection behavior.
        self.memories = MemoryStore(db_path)
        with self.memories._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'archived')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    memory_id INTEGER REFERENCES notes(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL CHECK (kind IN ('decision', 'question', 'next_step', 'note')),
                    content TEXT,
                    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    CHECK (
                        (kind = 'note' AND memory_id IS NULL AND content IS NOT NULL)
                        OR (kind != 'note' AND memory_id IS NOT NULL AND content IS NULL)
                    ),
                    UNIQUE (project_id, memory_id)
                );
                """
            )

    def close(self) -> None:
        self.memories.close()

    def _project_row(self, connection: sqlite3.Connection, project: str | int) -> sqlite3.Row:
        if isinstance(project, int):
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project,)).fetchone()
        else:
            row = connection.execute(
                "SELECT * FROM projects WHERE name = ? COLLATE NOCASE", (project.strip(),)
            ).fetchone()
            if row is None:
                try:
                    identifier = int(project)
                except (TypeError, ValueError):
                    identifier = None
                if identifier is not None:
                    row = connection.execute("SELECT * FROM projects WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise ValueError(f"project not found: {project}")
        return row

    @staticmethod
    def _item_rows(connection: sqlite3.Connection, project_id: int) -> list[sqlite3.Row]:
        return connection.execute(
            """
            SELECT project_items.*, notes.title AS memory_title, notes.content AS memory_content
            FROM project_items
            LEFT JOIN notes ON notes.id = project_items.memory_id
            WHERE project_items.project_id = ?
            ORDER BY project_items.id
            """,
            (project_id,),
        ).fetchall()

    @staticmethod
    def _item(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "memory_id": row["memory_id"],
            "kind": row["kind"],
            "content": row["content"],
            "status": row["status"],
            "memory_title": row["memory_title"],
            "memory_content": row["memory_content"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _project(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create(self, name: str) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise ValueError("project name cannot be empty")
        now = _now()
        with self.memories._connection() as connection:
            try:
                cursor = connection.execute(
                    "INSERT INTO projects(name, created_at, updated_at) VALUES (?, ?, ?)",
                    (name, now, now),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError(f"project already exists: {name}") from error
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return self._project(row)

    def get(self, project: str | int) -> dict[str, Any]:
        with self.memories._connection() as connection:
            row = self._project_row(connection, project)
            result = self._project(row)
            result["items"] = [self._item(item) for item in self._item_rows(connection, row["id"])]
            return result

    def list_active(self) -> list[dict[str, Any]]:
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM projects WHERE status = 'active' ORDER BY name COLLATE NOCASE"
            ).fetchall()
            return [self._project(row) for row in rows]

    def link(self, project: str | int, memory_id: int, kind: str) -> dict[str, Any]:
        kind = kind.replace("-", "_").strip().casefold()
        if kind not in LINK_KINDS:
            raise ValueError(f"kind must be one of: {', '.join(LINK_KINDS)}")
        if self.memories.get(memory_id) is None:
            raise ValueError(f"memory not found: {memory_id}")
        now = _now()
        with self.memories._connection() as connection:
            project_row = self._project_row(connection, project)
            try:
                cursor = connection.execute(
                    """INSERT INTO project_items
                       (project_id, memory_id, kind, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (project_row["id"], memory_id, kind, now, now),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError(f"memory #{memory_id} is already linked to this project") from error
            connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_row["id"]))
            row = connection.execute(
                """SELECT project_items.*, notes.title AS memory_title,
                          notes.content AS memory_content
                   FROM project_items JOIN notes ON notes.id = project_items.memory_id
                   WHERE project_items.id = ?""",
                (cursor.lastrowid,),
            ).fetchone()
            return self._item(row)

    def add_note(self, project: str | int, content: str) -> dict[str, Any]:
        content = content.strip()
        if not content:
            raise ValueError("project note cannot be empty")
        now = _now()
        with self.memories._connection() as connection:
            project_row = self._project_row(connection, project)
            cursor = connection.execute(
                """INSERT INTO project_items
                   (project_id, kind, content, created_at, updated_at)
                   VALUES (?, 'note', ?, ?, ?)""",
                (project_row["id"], content, now, now),
            )
            connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_row["id"]))
            row = connection.execute(
                """SELECT project_items.*, NULL AS memory_title, NULL AS memory_content
                   FROM project_items WHERE project_items.id = ?""",
                (cursor.lastrowid,),
            ).fetchone()
            return self._item(row)

    def resolve(self, project: str | int, item_id: int) -> dict[str, Any]:
        now = _now()
        with self.memories._connection() as connection:
            project_row = self._project_row(connection, project)
            row = connection.execute(
                "SELECT * FROM project_items WHERE id = ? AND project_id = ?",
                (item_id, project_row["id"]),
            ).fetchone()
            if row is None:
                raise ValueError(f"project item not found: {item_id}")
            if row["kind"] not in ("question", "next_step"):
                raise ValueError("only questions and next steps can be resolved")
            connection.execute(
                "UPDATE project_items SET status = 'resolved', updated_at = ? WHERE id = ?",
                (now, item_id),
            )
            connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_row["id"]))
            item = connection.execute(
                """SELECT project_items.*, notes.title AS memory_title,
                          notes.content AS memory_content
                   FROM project_items LEFT JOIN notes ON notes.id = project_items.memory_id
                   WHERE project_items.id = ?""",
                (item_id,),
            ).fetchone()
            return self._item(item)

    def brief(self, project: str | int, format: str = "text") -> str:
        if format not in ("text", "markdown"):
            raise ValueError("format must be text or markdown")
        details = self.get(project)
        items = details["items"]
        sections: list[tuple[str, list[dict[str, Any]]]] = [
            ("Decisions", [item for item in items if item["kind"] == "decision"]),
            ("Open questions", [item for item in items if item["kind"] == "question" and item["status"] == "open"]),
            ("Next steps", [item for item in items if item["kind"] == "next_step" and item["status"] == "open"]),
            ("Project notes", [item for item in items if item["kind"] == "note"]),
        ]
        lines = [f"# Project: {details['name']}" if format == "markdown" else f"Project: {details['name']}"]
        for heading, section_items in sections:
            lines.extend(("", f"## {heading}" if format == "markdown" else heading))
            if not section_items:
                lines.append("_None._" if format == "markdown" else "None.")
                continue
            for item in section_items:
                if item["kind"] == "note":
                    lines.append(f"- {item['content']}")
                    continue
                memory_id = item["memory_id"]
                title = item["memory_title"]
                content = " ".join(str(item["memory_content"]).split())
                if format == "markdown":
                    source = f"[Memory #{memory_id}](memory-hub://memory/{memory_id})"
                    summary = f" **{title}**" if title else ""
                    lines.append(f"- {source}{summary}: {content}")
                else:
                    summary = f" — {title}" if title else ""
                    lines.append(f"- Memory #{memory_id}{summary}: {content}")
        return "\n".join(lines) + "\n"


__all__ = ["ProjectStore"]
