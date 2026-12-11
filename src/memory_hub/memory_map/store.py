"""从本地记忆、人物和标签关联中展开可浏览的关系图。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from memory_hub.related_memories import RelatedMemoryStore
from memory_hub.store import MemoryStore


class MemoryMapStore:
    """查询记忆关系图；不创建或推测任何持久化关联。"""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        memory_store: MemoryStore | None = None,
    ):
        self._owns_memory_store = memory_store is None
        self.memories = memory_store or MemoryStore(db_path)
        self.related = RelatedMemoryStore(memory_store=self.memories)

    def close(self) -> None:
        """关闭本实例创建的 SQLite 连接。"""
        self.related.close()
        if self._owns_memory_store:
            self.memories.close()

    @staticmethod
    def _tables(connection: Any) -> set[str]:
        return {
            str(row["name"])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }

    @staticmethod
    def _memory_node(row: Any, connection: Any) -> dict[str, Any]:
        record = MemoryStore._note(row, connection)
        title = str(record.get("title") or "").strip()
        if not title:
            title = next(iter(str(record.get("content") or "").splitlines()), "").strip()
        if not title:
            title = f"记忆 #{record['id']}"
        return {
            "id": f"memory:{record['id']}",
            "type": "memory",
            "kind": "memory",
            "entity_id": int(record["id"]),
            "title": title[:100],
            "label": title[:100],
            "href": f"/records/{record['id']}",
            "expandable": True,
            "record_type": record.get("record_type", "note"),
            "created_at": record.get("created_at"),
        }

    @staticmethod
    def _tag_node(name: str) -> dict[str, Any]:
        cleaned = name.strip()
        return {
            "id": f"tag:{cleaned.casefold()}",
            "type": "tag",
            "kind": "tag",
            "entity_id": cleaned,
            "title": f"#{cleaned}",
            "label": f"#{cleaned}",
            "href": f"/?tag={quote(cleaned)}",
            "expandable": True,
        }

    @staticmethod
    def _person_node(row: Any | None, name: str) -> dict[str, Any]:
        display = str((row["display_name"] or row["name"]) if row is not None else name).strip()
        if row is None:
            key = display.casefold()
            identifier: int | str = display
            node_id = f"person-name:{key}"
        else:
            identifier = int(row["id"])
            node_id = f"person:{identifier}"
        return {
            "id": node_id,
            "type": "person",
            "kind": "person",
            "entity_id": identifier,
            "title": display,
            "label": display,
            "href": f"/people?name={quote(display)}",
            "expandable": True,
        }

    @staticmethod
    def _person_row(connection: Any, identifier: int | str, tables: set[str]) -> Any | None:
        if "people" not in tables:
            return None
        value = str(identifier).strip()
        if value.startswith("person-name:"):
            value = value.removeprefix("person-name:")
        try:
            numeric_id = int(value)
        except ValueError:
            numeric_id = 0
        if numeric_id > 0:
            row = connection.execute("SELECT * FROM people WHERE id = ?", (numeric_id,)).fetchone()
            if row is not None:
                return row
        if not value:
            return None
        if "person_aliases" in tables:
            return connection.execute(
                """SELECT DISTINCT people.* FROM people
                   LEFT JOIN person_aliases ON person_aliases.person_id = people.id
                   WHERE people.name = ? COLLATE NOCASE
                      OR people.display_name = ? COLLATE NOCASE
                      OR person_aliases.alias = ? COLLATE NOCASE
                   ORDER BY people.id LIMIT 1""",
                (value, value, value),
            ).fetchone()
        return connection.execute(
            "SELECT * FROM people WHERE name = ? COLLATE NOCASE OR display_name = ? COLLATE NOCASE LIMIT 1",
            (value, value),
        ).fetchone()

    @classmethod
    def _person_node_for_name(cls, connection: Any, name: str, tables: set[str]) -> dict[str, Any]:
        row = cls._person_row(connection, name, tables)
        return cls._person_node(row, name)

    @staticmethod
    def _edge(source: str, target: str, kind: str, label: str = "") -> dict[str, str]:
        return {"source": source, "target": target, "type": kind, "label": label}

    @staticmethod
    def _add(nodes: dict[str, dict[str, Any]], edges: list[dict[str, str]], node: dict[str, Any], edge: dict[str, str]) -> None:
        nodes[node["id"]] = node
        if not any(
            item["source"] == edge["source"]
            and item["target"] == edge["target"]
            and item["type"] == edge["type"]
            for item in edges
        ):
            edges.append(edge)

    @staticmethod
    def _clean_limit(limit: int) -> int:
        try:
            return max(1, min(50, int(limit)))
        except (TypeError, ValueError):
            return 30

    def expand(
        self, kind: str, identifier: int | str, limit: int = 30
    ) -> dict[str, Any] | None:
        """返回一个记忆、人物或标签节点及其一跳邻居；不存在则返回 None。

        `kind` 可为 memory、person、person-name 或 tag。相关记忆由现有本地
        相关记忆查询产生，显式知识关联单独标记为 knowledge。
        """
        kind = str(kind).strip().casefold()
        if kind == "person-name":
            kind = "person"
        if kind not in {"memory", "person", "tag"}:
            return None
        limit = self._clean_limit(limit)
        with self.memories._connection() as connection:
            tables = self._tables(connection)
            if kind == "memory":
                try:
                    numeric_id = int(identifier)
                except (TypeError, ValueError):
                    return None
                if numeric_id < 1:
                    return None
                row = connection.execute("SELECT * FROM notes WHERE id = ?", (numeric_id,)).fetchone()
                if row is None:
                    return None
                focus = self._memory_node(row, connection)
                nodes = {focus["id"]: focus}
                edges: list[dict[str, str]] = []

                for tag in self.memories._note(row, connection).get("tags", []):
                    node = self._tag_node(str(tag))
                    self._add(nodes, edges, node, self._edge(focus["id"], node["id"], "tag", str(tag)))

                record = self.memories._note(row, connection)
                for name in record.get("people", []):
                    node = self._person_node_for_name(connection, str(name), tables)
                    self._add(nodes, edges, node, self._edge(focus["id"], node["id"], "person", str(name)))

                if "knowledge_links" in tables:
                    links = connection.execute(
                        """SELECT links.description, notes.* FROM knowledge_links AS links
                           JOIN notes ON notes.id = CASE WHEN links.first_note_id = ?
                               THEN links.second_note_id ELSE links.first_note_id END
                           WHERE links.first_note_id = ? OR links.second_note_id = ?
                           ORDER BY notes.created_at DESC, notes.id DESC LIMIT ?""",
                        (numeric_id, numeric_id, numeric_id, limit),
                    ).fetchall()
                    for linked in links:
                        node = self._memory_node(linked, connection)
                        self._add(nodes, edges, node, self._edge(
                            focus["id"], node["id"], "knowledge", str(linked["description"] or "明确关联")
                        ))
            elif kind == "tag":
                value = str(identifier).strip()
                if value.startswith("tag:"):
                    value = value.removeprefix("tag:")
                row = connection.execute(
                    "SELECT name FROM tags WHERE name = ? COLLATE NOCASE", (value,)
                ).fetchone()
                if row is None:
                    return None
                focus = self._tag_node(str(row["name"]))
                nodes = {focus["id"]: focus}
                edges = []
                records = connection.execute(
                    """SELECT notes.* FROM notes JOIN note_tags ON note_tags.note_id = notes.id
                       JOIN tags ON tags.id = note_tags.tag_id
                       WHERE tags.name = ? COLLATE NOCASE
                       ORDER BY notes.created_at DESC, notes.id DESC LIMIT ?""",
                    (row["name"], limit),
                ).fetchall()
                for linked in records:
                    node = self._memory_node(linked, connection)
                    self._add(nodes, edges, node, self._edge(focus["id"], node["id"], "tag", str(row["name"])))
            else:
                person = self._person_row(connection, identifier, tables)
                if person is not None:
                    focus = self._person_node(person, str(person["name"]))
                    names = {str(person["name"]).casefold(), str(person["display_name"] or "").casefold()}
                    if "person_aliases" in tables:
                        names.update(str(item["alias"]).casefold() for item in connection.execute(
                            "SELECT alias FROM person_aliases WHERE person_id = ?", (person["id"],)
                        ))
                else:
                    value = str(identifier).strip()
                    if value.startswith("person-name:"):
                        value = value.removeprefix("person-name:")
                    if not value:
                        return None
                    focus = self._person_node(None, value)
                    names = {value.casefold()}
                nodes = {focus["id"]: focus}
                edges = []
                memory_ids: set[int] = set()
                if person is not None and "person_memories" in tables:
                    memory_ids.update(int(item["memory_id"]) for item in connection.execute(
                        "SELECT memory_id FROM person_memories WHERE person_id = ?", (person["id"],)
                    ))
                if person is not None and {"person_notes", "person_note_memories"} <= tables:
                    memory_ids.update(int(item["memory_id"]) for item in connection.execute(
                        """SELECT DISTINCT person_note_memories.memory_id FROM person_notes
                           JOIN person_note_memories ON person_note_memories.person_note_id = person_notes.id
                           WHERE person_notes.person_id = ?""",
                        (person["id"],),
                    ))
                # notes.people_json 是旧版也在使用的真实人物关联，按姓名补齐。
                if names:
                    for item in connection.execute("SELECT id, people_json FROM notes"):
                        try:
                            linked_names = json.loads(item["people_json"] or "[]")
                        except (TypeError, ValueError):
                            linked_names = []
                        if any(str(name).casefold() in names for name in linked_names):
                            memory_ids.add(int(item["id"]))
                if memory_ids:
                    placeholders = ",".join("?" for _ in memory_ids)
                    records = connection.execute(
                        f"SELECT * FROM notes WHERE id IN ({placeholders}) "
                        "ORDER BY created_at DESC, id DESC LIMIT ?",
                        (*sorted(memory_ids), limit),
                    ).fetchall()
                    for linked in records:
                        node = self._memory_node(linked, connection)
                        self._add(nodes, edges, node, self._edge(focus["id"], node["id"], "person", focus["label"]))

        if kind == "memory":
            # 复用应用已有的本地相关记忆排序；这里不写入关系表。
            for related in self.related.list_for(int(identifier), limit=limit):
                related_id = int(related["id"])
                with self.memories._connection() as connection:
                    row = connection.execute("SELECT * FROM notes WHERE id = ?", (related_id,)).fetchone()
                    if row is None:
                        continue
                    node = self._memory_node(row, connection)
                label = str(related.get("summary") or "相关记忆")
                self._add(nodes, edges, node, self._edge(focus["id"], node["id"], "related", label))

        return {"focus": focus, "nodes": list(nodes.values()), "edges": edges}
