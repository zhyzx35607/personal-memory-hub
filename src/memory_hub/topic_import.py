"""Validation, preview, and import support for topic JSON packs."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

_TEXT_FIELDS = (
    "source_url",
    "source_file",
    "source_conversation_id",
    "source_conversation_branch",
)
_TIMESTAMP_FIELDS = ("created_at", "updated_at")


def load_topic_pack(path: str | Path) -> list[dict[str, object]]:
    """Load a JSON topic pack, accepting an array or a records object."""
    with Path(path).expanduser().open(encoding="utf-8") as pack_file:
        payload = json.load(pack_file)
    if isinstance(payload, Mapping):
        payload = payload.get("records")
    if not isinstance(payload, list):
        raise ValueError("主题记忆包必须是记录数组或包含 records 数组的 JSON 对象")
    if not all(isinstance(record, Mapping) for record in payload):
        raise ValueError("主题记忆包中的每条记录都必须是 JSON 对象")
    return [dict(record) for record in payload]


def _record_id(record: Mapping[str, object]) -> int | None:
    value = record.get("id")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        identifier = int(value.strip())
        return identifier if identifier > 0 else None
    return None


def _validate_timestamp(record: Mapping[str, object], field: str) -> str | None:
    value = record.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        return f"{field} 必须是 ISO-8601 时间文本或 null"
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return f"{field} 必须是 ISO-8601 时间"
    if not value.strip():
        return f"{field} 不能为空"
    return None


def _validate_record(record: Mapping[str, object]) -> list[str]:
    errors: list[str] = []
    if _record_id(record) is None:
        errors.append("id 必须是正整数")
    if not isinstance(record.get("content"), str) or not record["content"].strip():
        errors.append("content 不能为空且必须是文本")
    title = record.get("title")
    if title is not None and not isinstance(title, str):
        errors.append("title 必须是文本或 null")
    tags = record.get("tags", [])
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        errors.append("tags 必须是文本数组")
    for field in (*_TEXT_FIELDS, "source"):
        value = record.get(field)
        if value is not None and not isinstance(value, str):
            errors.append(f"{field} 必须是文本或 null")
    for field in _TIMESTAMP_FIELDS:
        if message := _validate_timestamp(record, field):
            errors.append(message)
    parent_id = record.get("supersedes_id")
    if parent_id is not None and _record_id({"id": parent_id}) is None:
        errors.append("supersedes_id 必须是正整数或 null")
    current = record.get("is_current")
    if current is not None and not isinstance(current, bool):
        errors.append("is_current 必须是布尔值或 null")
    return errors


def _clean_tags(value: object) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        values = []
    return sorted({tag.strip().casefold() for tag in values if tag.strip()})


def _stored_record(record: Mapping[str, object]) -> dict[str, object]:
    return {
        "title": str(record.get("title") or "").strip() or None,
        "content": str(record.get("content") or "").strip(),
        "tags": _clean_tags(record.get("tags")),
        "source_url": str(record.get("source_url") or "").strip() or None,
        "source_file": str(record.get("source_file") or "").strip() or None,
        "source_conversation_id": (
            str(record.get("source_conversation_id") or "").strip() or None
        ),
        "source_conversation_branch": (
            str(record.get("source_conversation_branch") or "").strip() or None
        ),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
    }


def _existing_records(store: Any, connection: sqlite3.Connection) -> list[dict[str, object]]:
    rows = connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
    return [store._note(row, connection) for row in rows]


def _same_memory(
    incoming: Mapping[str, object], existing: Mapping[str, object], parent_id: int | None
) -> bool:
    desired = _stored_record(incoming)
    found = _stored_record(existing)
    return desired == found and existing.get("supersedes_id") == parent_id


def _plan(records: Sequence[Mapping[str, object]]) -> tuple[list[dict[str, object]], list[int]]:
    results: list[dict[str, object]] = []
    id_indexes: dict[int, list[int]] = defaultdict(list)
    for index, record in enumerate(records):
        identifier = _record_id(record)
        if identifier is not None:
            id_indexes[identifier].append(index)
        results.append(
            {
                "id": record.get("id"),
                "title": record.get("title"),
                "status": "new",
                "errors": _validate_record(record),
            }
        )

    invalid_indexes: set[int] = set()
    for indexes in id_indexes.values():
        if len(indexes) > 1:
            for index in indexes:
                results[index]["status"] = "conflict"
                results[index]["errors"].append("主题包内存在重复 id")
                invalid_indexes.add(index)
    for index, item in enumerate(results):
        if item["errors"] and index not in invalid_indexes:
            item["status"] = "unimportable"
            invalid_indexes.add(index)

    valid_by_id = {
        _record_id(record): index
        for index, record in enumerate(records)
        if index not in invalid_indexes and _record_id(record) is not None
    }
    children: dict[int, list[int]] = defaultdict(list)
    indegree = [0] * len(records)
    for index, record in enumerate(records):
        if index in invalid_indexes:
            continue
        parent_id = record.get("supersedes_id")
        parent_index = valid_by_id.get(int(parent_id)) if parent_id is not None else None
        if parent_index is not None:
            children[parent_index].append(index)
            indegree[index] += 1
    for parent_index, child_indexes in children.items():
        if len(child_indexes) > 1:
            for index in child_indexes:
                results[index]["status"] = "conflict"
                results[index]["errors"].append("同一记忆不能有多个直接更正版本")
                invalid_indexes.add(index)

    queue = deque(
        index
        for index in range(len(records))
        if index not in invalid_indexes and indegree[index] == 0
    )
    order: list[int] = []
    while queue:
        index = queue.popleft()
        order.append(index)
        for child_index in children.get(index, []):
            if child_index in invalid_indexes:
                continue
            indegree[child_index] -= 1
            if indegree[child_index] == 0:
                queue.append(child_index)
    for index, degree in enumerate(indegree):
        if index not in invalid_indexes and degree:
            results[index]["status"] = "unimportable"
            results[index]["errors"].append("更正关系包含循环")
            invalid_indexes.add(index)
    order = [index for index in order if index not in invalid_indexes]
    return results, order


def _result(items: list[dict[str, object]], warnings: list[dict[str, object]]) -> dict[str, object]:
    counts = {
        "new_count": sum(item["status"] == "new" for item in items),
        "already_present_count": sum(item["status"] == "already_present" for item in items),
        "conflicting_count": sum(item["status"] == "conflict" for item in items),
        "unimportable_count": sum(item["status"] == "unimportable" for item in items),
    }
    return {"counts": counts, "records": items, "warnings": warnings}


def _import_result(
    items: list[dict[str, object]], warnings: list[dict[str, object]]
) -> dict[str, object]:
    result = _result(items, warnings)
    imported_count = sum(item["status"] == "imported" for item in items)
    result["counts"]["new_count"] = imported_count
    result["imported_count"] = imported_count
    return result


def _prepare(
    store: Any,
    records: Sequence[Mapping[str, object]],
    *,
    connection: sqlite3.Connection | None = None,
) -> tuple[list[dict[str, object]], list[int], list[dict[str, object]], list[dict[str, object]]]:
    if connection is None:
        with store._connection() as opened_connection:
            return _prepare(store, records, connection=opened_connection)

    items, order = _plan(records)
    warnings: list[dict[str, object]] = []
    if any(item["status"] in {"conflict", "unimportable"} for item in items):
        return items, order, warnings, []

    existing = _existing_records(store, connection)
    pack_ids = {_record_id(record) for record in records}
    local_mapping: dict[int, int] = {}
    candidates: list[int] = []
    for index in order:
        record = records[index]
        source_id = _record_id(record)
        if source_id is None:
            continue
        parent_source_id = record.get("supersedes_id")
        parent_target_id = (
            local_mapping.get(int(parent_source_id))
            if parent_source_id is not None and int(parent_source_id) in pack_ids
            else None
        )
        matches = [
            int(memory["id"])
            for memory in existing
            if _same_memory(record, memory, parent_target_id)
        ]
        if len(matches) == 1:
            local_mapping[source_id] = matches[0]
            items[index]["status"] = "already_present"
            items[index]["target_id"] = matches[0]
        elif len(matches) > 1:
            items[index]["status"] = "conflict"
            items[index]["errors"].append("目标库中存在多条完全相同的记忆，无法安全判定")
        else:
            candidates.append(index)
            if parent_source_id is not None and int(parent_source_id) not in pack_ids:
                warnings.append(
                    {
                        "id": record.get("id"),
                        "type": "external_supersedes_dropped",
                        "message": "前置更正版本不在主题包中；导入后此记录将作为根版本。",
                    }
                )

    if any(item["status"] == "conflict" for item in items):
        return items, order, warnings, []

    incoming_parent: dict[int, int | None] = {}
    pending = set(candidates)
    for index in order:
        if index not in pending:
            continue
        source_parent = records[index].get("supersedes_id")
        parent_target = (
            local_mapping.get(int(source_parent))
            if source_parent is not None and int(source_parent) in pack_ids
            else None
        )
        incoming_parent[index] = parent_target
        if parent_target is not None and any(
            int(memory.get("supersedes_id") or 0) == parent_target
            and int(memory["id"]) not in local_mapping.values()
            for memory in existing
        ):
            items[index]["status"] = "conflict"
            items[index]["errors"].append("目标库中该版本已有后继更正，不能覆盖或分叉")
    if any(item["status"] == "conflict" for item in items):
        return items, order, warnings, []

    return items, order, warnings, [
        {"index": index, "parent_target_id": incoming_parent.get(index)}
        for index in candidates
    ]


def preview_topic_import(store: Any, records: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return an import plan without writing to the target database."""
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("主题记忆包必须是记录数组")
    if not all(isinstance(record, Mapping) for record in records):
        raise ValueError("主题记忆包中的每条记录都必须是 JSON 对象")
    items, _, warnings, _ = _prepare(store, records)
    return _result(items, warnings)


def import_topic_pack(store: Any, records: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Atomically import new topic records, preserving metadata and correction links."""
    if getattr(store, "read_only", False):
        raise ValueError("只读记忆库不能导入主题记忆包")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("主题记忆包必须是记录数组")
    if not all(isinstance(record, Mapping) for record in records):
        raise ValueError("主题记忆包中的每条记录都必须是 JSON 对象")
    try:
        with store._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            items, order, warnings, candidates = _prepare(
                store, records, connection=connection
            )
            if any(item["status"] in {"conflict", "unimportable"} for item in items):
                return _import_result(items, warnings)

            record_indexes = {candidate["index"] for candidate in candidates}
            if not record_indexes:
                return _import_result(items, warnings)

            target_ids: dict[int, int] = {
                _record_id(record): int(item["target_id"])
                for record, item in zip(records, items)
                if item.get("status") == "already_present" and _record_id(record) is not None
            }
            for index in order:
                if index not in record_indexes:
                    continue
                record = records[index]
                source_id = _record_id(record)
                parent_source_id = record.get("supersedes_id")
                parent_target_id = (
                    target_ids.get(int(parent_source_id))
                    if parent_source_id is not None and int(parent_source_id) in target_ids
                    else None
                )
                created = store._add_with_connection(
                    connection,
                    str(record["content"]),
                    tags=record.get("tags", []),
                    title=record.get("title"),
                    source_url=record.get("source_url"),
                    source_file=record.get("source_file"),
                    source_conversation_id=record.get("source_conversation_id"),
                    source_conversation_branch=record.get("source_conversation_branch"),
                    created_at=record.get("created_at"),
                )
                target_id = int(created["id"])
                if parent_target_id is not None:
                    connection.execute(
                        "UPDATE notes SET supersedes_id = ? WHERE id = ?",
                        (parent_target_id, target_id),
                    )
                if record.get("updated_at") is not None:
                    connection.execute(
                        "UPDATE notes SET updated_at = ? WHERE id = ?",
                        (record["updated_at"], target_id),
                    )
                target_ids[source_id] = target_id
                items[index]["status"] = "imported"
                items[index]["target_id"] = target_id
    except sqlite3.IntegrityError as error:
        raise ValueError(f"主题记忆包导入失败，数据库未写入：{error}") from error
    return _import_result(items, warnings)


def apply_topic_import(store: Any, records: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Compatibility alias for importing a topic pack."""
    return import_topic_pack(store, records)


__all__ = [
    "apply_topic_import",
    "import_topic_pack",
    "load_topic_pack",
    "preview_topic_import",
]
