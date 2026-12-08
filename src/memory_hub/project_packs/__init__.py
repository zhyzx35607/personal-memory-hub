"""Editable, durable project handover packs built from memory snapshots."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from memory_hub.store import MemoryStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _markdown_text(value: object) -> str:
    return str(value or "").strip()


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", value).strip(" .-")
    return cleaned[:70] or "未命名记忆"


class ProjectPackStore:
    """Persist editable project handover pages in the existing memory database."""

    def __init__(self, db_path: str | Path | None = None):
        self.memories = MemoryStore(db_path)
        with self.memories._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS project_packs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    description TEXT NOT NULL DEFAULT '',
                    background TEXT NOT NULL DEFAULT '',
                    decisions TEXT NOT NULL DEFAULT '',
                    next_steps TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_pack_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pack_id INTEGER NOT NULL REFERENCES project_packs(id) ON DELETE CASCADE,
                    memory_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    memory_date TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    source_detail TEXT NOT NULL DEFAULT '{}',
                    content TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    position INTEGER NOT NULL,
                    source_updated_at TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    refreshed_at TEXT NOT NULL,
                    UNIQUE (pack_id, memory_id)
                );
                CREATE INDEX IF NOT EXISTS project_pack_memories_order
                    ON project_pack_memories(pack_id, position, id);
                """
            )

    def close(self) -> None:
        """Close the underlying memory store."""
        self.memories.close()

    @staticmethod
    def _pack_row(connection: sqlite3.Connection, pack: str | int) -> sqlite3.Row:
        if isinstance(pack, int):
            row = connection.execute("SELECT * FROM project_packs WHERE id = ?", (pack,)).fetchone()
        else:
            value = str(pack).strip()
            row = connection.execute(
                "SELECT * FROM project_packs WHERE name = ? COLLATE NOCASE", (value,)
            ).fetchone()
            if row is None:
                try:
                    identifier = int(value)
                except ValueError:
                    identifier = None
                if identifier is not None:
                    row = connection.execute(
                        "SELECT * FROM project_packs WHERE id = ?", (identifier,)
                    ).fetchone()
        if row is None:
            raise ValueError(f"项目资料包不存在：{pack}")
        return row

    @staticmethod
    def _pack(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "background": row["background"],
            "decisions": row["decisions"],
            "next_steps": row["next_steps"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _reference_rows(connection: sqlite3.Connection, pack_id: int) -> list[sqlite3.Row]:
        return connection.execute(
            """SELECT project_pack_memories.*,
                      notes.updated_at AS current_updated_at,
                      notes.title AS current_title,
                      notes.content AS current_content,
                      notes.occurrence_date AS current_occurrence_date,
                      notes.created_at AS current_created_at,
                      notes.source_url AS current_source_url,
                      notes.source_file AS current_source_file,
                      notes.source_conversation_id AS current_source_conversation_id,
                      notes.source_conversation_branch AS current_source_conversation_branch,
                      notes.record_type AS current_record_type
               FROM project_pack_memories
               LEFT JOIN notes ON notes.id = project_pack_memories.memory_id
               WHERE project_pack_memories.pack_id = ?
               ORDER BY project_pack_memories.position, project_pack_memories.id""",
            (pack_id,),
        ).fetchall()

    @staticmethod
    def _reference_row(connection: sqlite3.Connection, reference_id: int) -> sqlite3.Row:
        return connection.execute(
            """SELECT project_pack_memories.*,
                      notes.updated_at AS current_updated_at,
                      notes.title AS current_title,
                      notes.content AS current_content,
                      notes.occurrence_date AS current_occurrence_date,
                      notes.created_at AS current_created_at,
                      notes.source_url AS current_source_url,
                      notes.source_file AS current_source_file,
                      notes.source_conversation_id AS current_source_conversation_id,
                      notes.source_conversation_branch AS current_source_conversation_branch,
                      notes.record_type AS current_record_type
               FROM project_pack_memories
               LEFT JOIN notes ON notes.id = project_pack_memories.memory_id
               WHERE project_pack_memories.id = ?""",
            (reference_id,),
        ).fetchone()

    @staticmethod
    def _reference(row: sqlite3.Row) -> dict[str, Any]:
        try:
            source_detail = json.loads(row["source_detail"] or "{}")
        except (TypeError, json.JSONDecodeError):
            source_detail = {}
        current_updated_at = row["current_updated_at"]
        current_title = row["current_title"]
        if current_updated_at is None:
            changed = True
        else:
            current_source_detail = {
                "record_type": row["current_record_type"],
                "source_url": row["current_source_url"],
                "source_file": row["current_source_file"],
                "source_conversation_id": row["current_source_conversation_id"],
                "source_conversation_branch": row["current_source_conversation_branch"],
            }
            changed = any(
                (
                    current_updated_at != row["source_updated_at"],
                    (str(current_title or "").strip() or f"无标题记忆 #{row['memory_id']}")
                    != row["title"],
                    row["current_content"] != row["content"],
                    str(row["current_occurrence_date"] or row["current_created_at"] or "")[:10]
                    != row["memory_date"],
                    current_source_detail != source_detail,
                )
            )
        return {
            "id": row["id"],
            "memory_id": row["memory_id"],
            "title": row["title"],
            "memory_date": row["memory_date"],
            "source": row["source"],
            "source_detail": source_detail,
            "content": row["content"],
            "note": row["note"],
            "position": row["position"],
            "source_updated_at": row["source_updated_at"],
            "current_updated_at": current_updated_at,
            "changed": changed,
        }

    def create(self, name: str, description: str = "") -> dict[str, Any]:
        """Create an empty project pack."""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("项目名称不能为空")
        now = _now()
        with self.memories._connection() as connection:
            try:
                cursor = connection.execute(
                    """INSERT INTO project_packs(name, description, created_at, updated_at)
                       VALUES (?, ?, ?, ?)""",
                    (cleaned_name, description.strip(), now, now),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError(f"项目资料包已存在：{cleaned_name}") from error
            return self._pack(
                connection.execute(
                    "SELECT * FROM project_packs WHERE id = ?", (cursor.lastrowid,)
                ).fetchone()
            )

    def list(self) -> list[dict[str, Any]]:
        """List project packs by most recently updated first."""
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM project_packs ORDER BY updated_at DESC, name COLLATE NOCASE"
            ).fetchall()
            return [self._pack(row) for row in rows]

    def get(self, pack: str | int) -> dict[str, Any]:
        """Read a project pack and its ordered memory snapshots."""
        with self.memories._connection() as connection:
            row = self._pack_row(connection, pack)
            result = self._pack(row)
            result["items"] = [
                self._reference(item) for item in self._reference_rows(connection, row["id"])
            ]
            return result

    def save(
        self,
        pack: str | int,
        *,
        name: str | None = None,
        description: str | None = None,
        background: str | None = None,
        decisions: str | None = None,
        next_steps: str | None = None,
    ) -> dict[str, Any]:
        """Save supplied editable fields while leaving omitted fields unchanged."""
        values = {
            "name": name.strip() if name is not None else None,
            "description": description.strip() if description is not None else None,
            "background": background.strip() if background is not None else None,
            "decisions": decisions.strip() if decisions is not None else None,
            "next_steps": next_steps.strip() if next_steps is not None else None,
        }
        if values["name"] == "":
            raise ValueError("项目名称不能为空")
        with self.memories._connection() as connection:
            row = self._pack_row(connection, pack)
            assignments = [f"{field} = ?" for field, value in values.items() if value is not None]
            parameters = [value for value in values.values() if value is not None]
            if assignments:
                assignments.append("updated_at = ?")
                parameters.extend((_now(), row["id"]))
                try:
                    connection.execute(
                        f"UPDATE project_packs SET {', '.join(assignments)} WHERE id = ?",
                        parameters,
                    )
                except sqlite3.IntegrityError as error:
                    raise ValueError(f"项目资料包已存在：{values['name']}") from error
            updated = connection.execute(
                "SELECT * FROM project_packs WHERE id = ?", (row["id"],)
            ).fetchone()
            result = self._pack(updated)
            result["items"] = [
                self._reference(item)
                for item in self._reference_rows(connection, row["id"])
            ]
            return result

    @staticmethod
    def _source_details(memory: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        details = {
            key: memory.get(key)
            for key in (
                "record_type",
                "source_url",
                "source_file",
                "source_conversation_id",
                "source_conversation_branch",
            )
        }
        source_url = details["source_url"]
        source_file = details["source_file"]
        conversation_id = details["source_conversation_id"]
        if source_url:
            source = str(source_url)
        elif source_file:
            source = f"文件：{source_file}"
        elif conversation_id:
            source = f"对话：{conversation_id}"
            if details["source_conversation_branch"]:
                source += f"（{details['source_conversation_branch']}）"
        else:
            source = f"记忆库记录 #{memory['id']}"
        return source, details

    def add_memory(
        self,
        pack: str | int,
        memory_id: int,
        note: str = "",
        position: int | None = None,
    ) -> dict[str, Any]:
        """Add one memory as a frozen snapshot at the selected position."""
        with self.memories._connection() as connection:
            pack_row = self._pack_row(connection, pack)
            memory_row = connection.execute("SELECT * FROM notes WHERE id = ?", (memory_id,)).fetchone()
            if memory_row is None:
                raise ValueError(f"记忆不存在：{memory_id}")
            duplicate = connection.execute(
                "SELECT 1 FROM project_pack_memories WHERE pack_id = ? AND memory_id = ?",
                (pack_row["id"], memory_id),
            ).fetchone()
            if duplicate:
                raise ValueError(f"记忆 #{memory_id} 已在此项目资料包中")
            memory = MemoryStore._note(memory_row, connection)
            count = connection.execute(
                "SELECT count(*) AS total FROM project_pack_memories WHERE pack_id = ?",
                (pack_row["id"],),
            ).fetchone()["total"]
            target = count if position is None else max(0, min(int(position), count))
            connection.execute(
                "UPDATE project_pack_memories SET position = position + 1 "
                "WHERE pack_id = ? AND position >= ?",
                (pack_row["id"], target),
            )
            source, source_detail = self._source_details(memory)
            captured_date = str(memory.get("occurrence_date") or memory.get("created_at") or "")[:10]
            title = str(memory.get("title") or "").strip() or f"无标题记忆 #{memory_id}"
            now = _now()
            cursor = connection.execute(
                """INSERT INTO project_pack_memories
                   (pack_id, memory_id, title, memory_date, source, source_detail, content, note,
                    position, source_updated_at, added_at, refreshed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pack_row["id"],
                    memory_id,
                    title,
                    captured_date,
                    source,
                    json.dumps(source_detail, ensure_ascii=False),
                    str(memory["content"]),
                    note.strip(),
                    target,
                    str(memory["updated_at"]),
                    now,
                    now,
                ),
            )
            connection.execute(
                "UPDATE project_packs SET updated_at = ? WHERE id = ?", (now, pack_row["id"])
            )
            row = self._reference_row(connection, cursor.lastrowid)
            return self._reference(row)

    def update_reference(self, reference_id: int, *, note: str) -> dict[str, Any]:
        """Edit the user-authored note attached to a memory snapshot."""
        now = _now()
        with self.memories._connection() as connection:
            row = connection.execute(
                "SELECT * FROM project_pack_memories WHERE id = ?", (reference_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"项目资料引用不存在：{reference_id}")
            connection.execute(
                "UPDATE project_pack_memories SET note = ? WHERE id = ?", (note.strip(), reference_id)
            )
            connection.execute(
                "UPDATE project_packs SET updated_at = ? WHERE id = ?", (now, row["pack_id"])
            )
            updated = self._reference_row(connection, reference_id)
            return self._reference(updated)

    def remove_reference(self, reference_id: int) -> bool:
        """Remove a snapshot from the pack without changing its source memory."""
        now = _now()
        with self.memories._connection() as connection:
            row = connection.execute(
                "SELECT pack_id FROM project_pack_memories WHERE id = ?", (reference_id,)
            ).fetchone()
            if row is None:
                return False
            connection.execute("DELETE FROM project_pack_memories WHERE id = ?", (reference_id,))
            # The deleted row is gone, so normalize positions to keep a compact stable order.
            remaining = self._reference_rows(connection, row["pack_id"])
            for index, remaining_row in enumerate(remaining):
                if remaining_row["position"] != index:
                    connection.execute(
                        "UPDATE project_pack_memories SET position = ? WHERE id = ?",
                        (index, remaining_row["id"]),
                    )
            connection.execute(
                "UPDATE project_packs SET updated_at = ? WHERE id = ?", (now, row["pack_id"])
            )
            return True

    def reorder(self, pack: str | int, reference_ids: Sequence[int]) -> dict[str, Any]:
        """Set the explicit order of every current reference in a pack."""
        with self.memories._connection() as connection:
            pack_row = self._pack_row(connection, pack)
            rows = self._reference_rows(connection, pack_row["id"])
            current = {row["id"] for row in rows}
            if len(reference_ids) != len(current) or set(reference_ids) != current:
                raise ValueError("排序必须包含此资料包中的每条引用，且不能重复")
            for position, reference_id in enumerate(reference_ids):
                connection.execute(
                    "UPDATE project_pack_memories SET position = ? WHERE id = ?",
                    (position, reference_id),
                )
            connection.execute(
                "UPDATE project_packs SET updated_at = ? WHERE id = ?",
                (_now(), pack_row["id"]),
            )
        return self.get(pack_row["id"])

    def refresh_reference(self, reference_id: int) -> dict[str, Any]:
        """Explicitly replace a reference snapshot with the memory's latest version."""
        with self.memories._connection() as connection:
            row = connection.execute(
                "SELECT * FROM project_pack_memories WHERE id = ?", (reference_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"项目资料引用不存在：{reference_id}")
            memory_row = connection.execute(
                "SELECT * FROM notes WHERE id = ?", (row["memory_id"],)
            ).fetchone()
            if memory_row is None:
                raise ValueError(f"原始记忆 #{row['memory_id']} 已不存在，无法刷新")
            memory = MemoryStore._note(memory_row, connection)
            source, source_detail = self._source_details(memory)
            captured_date = str(memory.get("occurrence_date") or memory.get("created_at") or "")[:10]
            title = str(memory.get("title") or "").strip() or f"无标题记忆 #{row['memory_id']}"
            now = _now()
            connection.execute(
                """UPDATE project_pack_memories
                   SET title = ?, memory_date = ?, source = ?, source_detail = ?, content = ?,
                       source_updated_at = ?, refreshed_at = ?
                   WHERE id = ?""",
                (
                    title,
                    captured_date,
                    source,
                    json.dumps(source_detail, ensure_ascii=False),
                    str(memory["content"]),
                    str(memory["updated_at"]),
                    now,
                    reference_id,
                ),
            )
            connection.execute(
                "UPDATE project_packs SET updated_at = ? WHERE id = ?", (now, row["pack_id"])
            )
            refreshed = self._reference_row(connection, reference_id)
            return self._reference(refreshed)

    def changed_references(self, pack: str | int) -> list[dict[str, Any]]:
        """Return snapshots whose source changed or was removed after they were captured."""
        result = self.get(pack)
        return [item for item in result["items"] if item["changed"]]

    def export_zip(self, pack: str | int) -> bytes:
        """Export an offline Markdown archive containing this pack's exact snapshots."""
        result = self.get(pack)
        output = io.BytesIO()
        filenames: list[str] = []
        for number, item in enumerate(result["items"], start=1):
            filename = f"引用记忆/{number:02d}-{_safe_filename(item['title'])}.md"
            filenames.append(filename)
        lines = [
            f"# {result['name']}",
            "",
            f"> 导出时间：{_now()}  ",
            "> 本资料包按保存时的引用快照导出。来源记忆后续变动时，请在资料包中主动刷新后重新导出。",
            "",
        ]
        if result["description"]:
            lines.extend((result["description"], ""))
        for heading, field in (
            ("背景", "background"),
            ("已做决定", "decisions"),
            ("待处理事项", "next_steps"),
        ):
            lines.extend((f"## {heading}", "", _markdown_text(result[field]) or "_暂无内容。_", ""))
        lines.extend(("## 引用记忆", ""))
        if not result["items"]:
            lines.extend(("_暂无引用记忆。_", ""))
        else:
            for item, filename in zip(result["items"], filenames):
                lines.append(
                    f"{item['position'] + 1}. [{item['title']}]({filename}) — "
                    f"{item['memory_date'] or '日期未知'}；来源：{item['source']}"
                )
                if item["note"]:
                    lines.append(f"   - 用户备注：{item['note'].replace(chr(10), ' ')}")
            lines.append("")
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("项目资料总览.md", "\n".join(lines) + "\n")
            for number, (item, filename) in enumerate(zip(result["items"], filenames), start=1):
                body = [
                    f"# {item['title']}",
                    "",
                    f"- 原始记忆编号：#{item['memory_id']}",
                    f"- 日期：{item['memory_date'] or '未知'}",
                    f"- 原始来源：{item['source']}",
                    f"- 快照更新于：{item['source_updated_at']}",
                    "",
                    "## 用户备注",
                    "",
                    _markdown_text(item["note"]) or "_暂无备注。_",
                    "",
                    "## 原始记忆正文",
                    "",
                    _markdown_text(item["content"]),
                    "",
                ]
                details = item["source_detail"]
                if details.get("source_url"):
                    body.extend((f"原始链接：{details['source_url']}", ""))
                archive.writestr(filename, "\n".join(body))
        return output.getvalue()


__all__ = ["ProjectPackStore"]
