"""SQLite persistence and Markdown rendering for context packs."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from memory_hub.store import MemoryStore

_SECTION_LABELS = {
    "background": "Project background",
    "decisions": "Decisions",
    "constraints": "Constraints",
    "open_questions": "Open questions",
}


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sections(values: dict[str, str] | None) -> dict[str, str]:
    values = values or {}
    return {key: str(values.get(key, "")).strip() for key in _SECTION_LABELS}


def _ordered_memories(pack: dict[str, Any]) -> list[dict[str, Any]]:
    records = {int(record["id"]): record for record in pack.get("memories", []) if record.get("id")}
    identifiers = pack.get("memory_ids") or list(records)
    return [
        records.get(int(identifier), {"id": int(identifier), "title": None, "content": ""})
        for identifier in identifiers
    ]


class ContextPackStore:
    """Persist editable pack metadata alongside, but separate from, memory records."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path) if str(db_path) == ":memory:" else str(Path(db_path).expanduser())
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.memories = MemoryStore(db_path)
        self._memory_connection = sqlite3.connect(":memory:") if self.db_path == ":memory:" else None
        with self._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS context_packs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    memory_ids_json TEXT NOT NULL,
                    sections_json TEXT NOT NULL,
                    word_target INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._memory_connection or sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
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
        """Close the stores, including the retained in-memory connection."""
        self.memories.close()
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search existing memories for selection into a pack."""
        return self.memories.search(query, limit=limit)

    def save(
        self,
        name: str,
        memory_ids: list[int | str],
        sections: dict[str, str] | None,
        word_target: int = 500,
        pack_id: int | str | None = None,
    ) -> dict[str, Any]:
        """Create or update a pack, retaining memory order and user-authored sections."""
        name = name.strip()
        if not name:
            raise ValueError("pack name cannot be empty")
        if not 25 <= int(word_target) <= 10000:
            raise ValueError("word target must be between 25 and 10000")
        ordered_ids = list(dict.fromkeys(int(identifier) for identifier in memory_ids))
        missing = [identifier for identifier in ordered_ids if self.memories.get(identifier) is None]
        if missing:
            raise ValueError(f"memory not found: {', '.join(map(str, missing))}")
        content_sections = _sections(sections)
        now = _timestamp()
        with self._connection() as connection:
            if pack_id is None:
                cursor = connection.execute(
                    """INSERT INTO context_packs(name, memory_ids_json, sections_json, word_target,
                           created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)""",
                    (name, json.dumps(ordered_ids), json.dumps(content_sections, ensure_ascii=False),
                     int(word_target), now, now),
                )
                identifier = int(cursor.lastrowid)
            else:
                identifier = int(pack_id)
                cursor = connection.execute(
                    """UPDATE context_packs SET name = ?, memory_ids_json = ?, sections_json = ?,
                           word_target = ?, updated_at = ? WHERE id = ?""",
                    (name, json.dumps(ordered_ids), json.dumps(content_sections, ensure_ascii=False),
                     int(word_target), now, identifier),
                )
                if cursor.rowcount == 0:
                    raise ValueError(f"context pack not found: {pack_id}")
        return self.get(identifier)  # type: ignore[return-value]

    def get(self, pack_id_or_name: int | str) -> dict[str, Any] | None:
        """Load a pack by its ID or case-insensitive name."""
        with self._connection() as connection:
            row = None
            if str(pack_id_or_name).isdigit():
                row = connection.execute(
                    "SELECT * FROM context_packs WHERE id = ?", (int(pack_id_or_name),)
                ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT * FROM context_packs WHERE name = ? COLLATE NOCASE", (str(pack_id_or_name),)
                ).fetchone()
        if row is None:
            return None
        memory_ids = json.loads(row["memory_ids_json"])
        memories = [
            self.memories.get(identifier)
            or {"id": identifier, "title": None, "content": "", "source_url": None}
            for identifier in memory_ids
        ]
        pack = {
            "id": row["id"],
            "name": row["name"],
            "memory_ids": memory_ids,
            "memories": memories,
            "sections": json.loads(row["sections_json"]),
            "word_target": row["word_target"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        pack["markdown"] = self.render(pack)
        return pack

    def list(self) -> list[dict[str, Any]]:
        """List saved packs, most recently updated first."""
        with self._connection() as connection:
            identifiers = [row["id"] for row in connection.execute(
                "SELECT id FROM context_packs ORDER BY updated_at DESC, id DESC"
            )]
        return [pack for identifier in identifiers if (pack := self.get(identifier)) is not None]

    def render(self, pack_id_or_draft: int | str | dict[str, Any]) -> str:
        """Render saved pack data or a browser draft to its exact paste-ready Markdown."""
        if isinstance(pack_id_or_draft, dict):
            pack = pack_id_or_draft
        else:
            loaded = self.get(pack_id_or_draft)
            if loaded is None:
                raise ValueError(f"context pack not found: {pack_id_or_draft}")
            pack = loaded
        name = str(pack.get("name") or "Untitled context pack").strip()
        target = int(pack.get("word_target", 500))
        lines = [
            f"# {name}",
            "",
            f"Context pack target: about {target} words. Edited sections and source links are preserved.",
            "",
        ]
        sections = _sections(pack.get("sections"))
        for key, label in _SECTION_LABELS.items():
            lines.extend([f"## {label}", "", sections[key] or "Not specified.", ""])
        lines.extend(["## Source memories", ""])
        memories = _ordered_memories(pack)
        if memories:
            entries: list[tuple[dict[str, Any], str, str | None]] = []
            for memory in memories:
                identifier = memory.get("id")
                title = str(memory.get("title") or f"Memory #{identifier}")
                source_url = memory.get("source_url")
                entries.append((memory, title, source_url))

            # Count the complete pack without memory text. The remaining target is
            # shared fairly across source excerpts, while source links stay visible.
            fixed_lines = list(lines)
            for memory, title, source_url in entries:
                fixed_lines.append(f"- **[{title}](/records/{memory.get('id')})** —")
                if source_url:
                    fixed_lines.append(f"  - Original source: {source_url}")
            words_left = max(0, target - len("\n".join(fixed_lines).split()))
            excerpts = [
                re.sub(r"\s+", " ", str(memory.get("content") or "")).strip().split()
                for memory, _title, _source_url in entries
            ]
            lengths = [0] * len(excerpts)
            while words_left:
                active = [index for index, words in enumerate(excerpts) if lengths[index] < len(words)]
                if not active:
                    break
                share = max(1, words_left // len(active))
                for index in active:
                    take = min(share, len(excerpts[index]) - lengths[index], words_left)
                    lengths[index] += take
                    words_left -= take
                    if words_left == 0:
                        break

            for index, (memory, title, source_url) in enumerate(entries):
                identifier = memory.get("id")
                excerpt = " ".join(excerpts[index][:lengths[index]])
                if lengths[index] < len(excerpts[index]) and excerpt:
                    excerpt += " …"
                lines.append(f"- **[{title}](/records/{identifier})** — {excerpt}")
                if source_url:
                    lines.append(f"  - Original source: {source_url}")
        else:
            lines.append("No source memories selected.")
        return "\n".join(lines).rstrip() + "\n"
