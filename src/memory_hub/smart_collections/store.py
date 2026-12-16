"""智能集合元数据的 SQLite 持久化。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from memory_hub.store import MemoryStore

_TEXT_FILTERS = ("after", "before", "person", "project", "folder", "source")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_filters(filters: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(filters, dict):
        raise ValueError("筛选条件必须是对象")

    unknown = set(filters) - {"q", "tag", "tags", *_TEXT_FILTERS}
    if unknown:
        raise ValueError(f"不支持的筛选条件：{', '.join(sorted(unknown))}")

    query = filters.get("q", "")
    if not isinstance(query, str):
        raise ValueError("关键词必须是文本")

    raw_tags = filters.get("tag", filters.get("tags", []))
    if isinstance(raw_tags, str):
        raw_tags = [raw_tags]
    if not isinstance(raw_tags, (list, tuple)) or not all(
        isinstance(tag, str) for tag in raw_tags
    ):
        raise ValueError("标签必须是文本列表")
    tags = list(dict.fromkeys(tag.strip().casefold() for tag in raw_tags if tag.strip()))

    cleaned: dict[str, Any] = {"q": query.strip(), "tag": tags}
    for field in _TEXT_FILTERS:
        value = filters.get(field)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} 筛选条件必须是文本")
            if value.strip():
                cleaned[field] = value.strip()
    return cleaned


class SmartCollectionStore:
    """将命名集合保存为筛选条件，每次查询仍由 MemoryStore 执行。"""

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
            connection.execute(
                """CREATE TABLE IF NOT EXISTS smart_collections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    filters_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )

    def close(self) -> None:
        """关闭本实例持有的记忆存储连接。"""
        if self._owns_memory_store:
            self.memories.close()

    @staticmethod
    def _serialize(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "filters": json.loads(row["filters_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list(self) -> list[dict[str, Any]]:
        """按最近更新顺序列出集合。"""
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM smart_collections ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        return [self._serialize(row) for row in rows]

    def get(self, collection_id: int) -> dict[str, Any] | None:
        """按编号读取集合。"""
        try:
            identifier = int(collection_id)
        except (TypeError, ValueError):
            return None
        if identifier < 1:
            return None
        with self.memories._connection() as connection:
            row = connection.execute(
                "SELECT * FROM smart_collections WHERE id = ?", (identifier,)
            ).fetchone()
        return self._serialize(row) if row is not None else None

    def create(self, name: str, filters: dict[str, Any]) -> dict[str, Any]:
        """保存集合名称及筛选条件，不保存记忆结果。"""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("集合名称不能为空")
        cleaned_filters = _clean_filters(filters)
        now = _timestamp()
        with self.memories._connection() as connection:
            cursor = connection.execute(
                """INSERT INTO smart_collections(name, filters_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?)""",
                (
                    name.strip(),
                    json.dumps(cleaned_filters, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            identifier = int(cursor.lastrowid)
        return self.get(identifier)  # type: ignore[return-value]

    def update(
        self,
        collection_id: int,
        *,
        name: str | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """更新集合名称和/或筛选条件。"""
        try:
            identifier = int(collection_id)
        except (TypeError, ValueError):
            return None
        if identifier < 1:
            return None

        updates: list[str] = []
        parameters: list[object] = []
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise ValueError("集合名称不能为空")
        if name is not None:
            updates.append("name = ?")
            parameters.append(name.strip())
        if filters is not None:
            updates.append("filters_json = ?")
            parameters.append(json.dumps(_clean_filters(filters), ensure_ascii=False))
        if not updates:
            return self.get(identifier)

        updates.append("updated_at = ?")
        parameters.extend((_timestamp(), identifier))
        with self.memories._connection() as connection:
            cursor = connection.execute(
                f"UPDATE smart_collections SET {', '.join(updates)} WHERE id = ?",
                parameters,
            )
            if not cursor.rowcount:
                return None
        return self.get(identifier)

    def delete(self, collection_id: int) -> bool:
        """删除集合元数据，不影响其匹配的记忆。"""
        try:
            identifier = int(collection_id)
        except (TypeError, ValueError):
            return False
        if identifier < 1:
            return False
        with self.memories._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM smart_collections WHERE id = ?", (identifier,)
            )
            return cursor.rowcount > 0
