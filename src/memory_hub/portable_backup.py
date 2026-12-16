"""Versioned export, preview, and restore helpers for portable backups."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

from memory_hub.bookmark_urls import bookmark_url_key
from memory_hub.store import MemoryStore

BACKUP_VERSION = 1
JSONL_FORMAT = "memory-hub-jsonl"
_RECORD_TYPES = {"note", "inbox", "person", "project", "conversation", "bookmark"}
_RECORD_FIELDS = (
    "title",
    "content",
    "tags",
    "people",
    "project",
    "record_type",
    "source_url",
    "source_file",
    "source_conversation_id",
    "source_conversation_branch",
    "conversation_messages",
    "folder_path",
    "bookmark_folder",
    "bookmark_folders",
    "bookmark_titles",
    "bookmark_note",
    "created_at",
    "updated_at",
    "pinned_at",
    "expires_on",
    "occurrence_date",
)
_SEMANTIC_FIELDS = tuple(
    field for field in _RECORD_FIELDS if field not in {"updated_at", "pinned_at", "expires_on"}
)


def _iso_timestamp(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be an ISO-8601 timestamp")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{name} must be an ISO-8601 timestamp") from error
    return value


def _optional_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text or null")
    return value


def _text_list(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list of strings")
    unique = {item.strip().casefold(): item.strip() for item in value if item.strip()}
    return sorted(unique.values(), key=str.casefold)


def _ordered_text_list(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list of strings")
    ordered: list[str] = []
    seen: set[str] = set()
    for item in value:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            ordered.append(cleaned)
            seen.add(cleaned)
    return ordered


def _normalize_record(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("backup records must be objects")
    origin_id = value.get("origin_id")
    if isinstance(origin_id, bool) or not isinstance(origin_id, int) or origin_id < 1:
        raise ValueError("record origin_id must be a positive integer")

    title = _optional_text(value.get("title"), "title")
    content = value.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("record content must be non-empty text")

    project = _optional_text(value.get("project"), "project")
    record_type = value.get("record_type", "note")
    if not isinstance(record_type, str) or record_type not in _RECORD_TYPES:
        raise ValueError("record_type is not supported")
    pinned_at = _optional_text(value.get("pinned_at"), "pinned_at")
    if pinned_at is not None:
        pinned_at = _iso_timestamp(pinned_at, "pinned_at")
    expires_on = _optional_text(value.get("expires_on"), "expires_on")
    if expires_on is not None:
        try:
            parsed_expiry = date.fromisoformat(expires_on)
        except ValueError as error:
            raise ValueError("expires_on must be a YYYY-MM-DD date or null") from error
        if parsed_expiry.isoformat() != expires_on:
            raise ValueError("expires_on must be a YYYY-MM-DD date or null")

    normalized: dict[str, Any] = {
        "origin_id": origin_id,
        "title": title,
        "content": content,
        "tags": _text_list(value.get("tags", []), "tags"),
        "people": _text_list(value.get("people", []), "people"),
        "project": project,
        "record_type": record_type,
        "source_url": _optional_text(value.get("source_url"), "source_url"),
        "source_file": _optional_text(value.get("source_file"), "source_file"),
        "source_conversation_id": _optional_text(
            value.get("source_conversation_id"), "source_conversation_id"
        ),
        "source_conversation_branch": _optional_text(
            value.get("source_conversation_branch"), "source_conversation_branch"
        ),
        "folder_path": value.get("folder_path", ""),
        "bookmark_folder": _optional_text(value.get("bookmark_folder"), "bookmark_folder"),
        "bookmark_folders": _ordered_text_list(
            value.get("bookmark_folders", []), "bookmark_folders"
        ),
        "bookmark_titles": _ordered_text_list(
            value.get("bookmark_titles", []), "bookmark_titles"
        ),
        "bookmark_note": value.get("bookmark_note", ""),
        "created_at": _iso_timestamp(value.get("created_at"), "created_at"),
        "updated_at": _iso_timestamp(value.get("updated_at"), "updated_at"),
        "pinned_at": pinned_at,
        "expires_on": expires_on,
        "occurrence_date": value.get("occurrence_date"),
        "conversation_messages": value.get("conversation_messages", []),
    }
    if not isinstance(normalized["folder_path"], str):
        raise ValueError("folder_path must be text")
    if not isinstance(normalized["bookmark_note"], str):
        raise ValueError("bookmark_note must be text")
    if not isinstance(normalized["conversation_messages"], list) or any(
        not isinstance(message, dict) for message in normalized["conversation_messages"]
    ):
        raise ValueError("conversation_messages must be a list of objects")
    occurrence_date = normalized["occurrence_date"]
    if occurrence_date is not None:
        if not isinstance(occurrence_date, str):
            raise ValueError("occurrence_date must be a YYYY-MM-DD date or null")
        try:
            date.fromisoformat(occurrence_date)
        except ValueError as error:
            raise ValueError("occurrence_date must be a YYYY-MM-DD date or null") from error
    try:
        json.dumps(normalized["conversation_messages"], ensure_ascii=False)
    except (TypeError, ValueError) as error:
        raise ValueError("conversation_messages must contain JSON values") from error
    return normalized


def _validate_payload(payload: object) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("backup must be a JSON object")
    version = payload.get("version")
    if isinstance(version, bool) or version != BACKUP_VERSION:
        raise ValueError(f"unsupported backup version: {version!r}")
    records = payload.get("records")
    if not isinstance(records, list):
        raise ValueError("backup records must be a list")
    errors = payload.get("format_errors", [])
    if not isinstance(errors, list):
        raise ValueError("backup format_errors must be a list")
    normalized_errors: list[dict[str, Any]] = []
    for error in errors:
        if not isinstance(error, dict):
            raise ValueError("backup format errors must be objects")
        line = error.get("line")
        reason = error.get("reason")
        if isinstance(line, bool) or not isinstance(line, int) or line < 1:
            raise ValueError("backup format error line must be a positive integer")
        if not isinstance(reason, str) or not reason:
            raise ValueError("backup format error reason must be non-empty text")
        normalized_errors.append({"line": line, "reason": reason})
    return {
        "version": BACKUP_VERSION,
        "records": [_normalize_record(item) for item in records],
        "format_errors": normalized_errors,
    }


def _record_from_memory(memory: dict[str, Any]) -> dict[str, Any]:
    record = {field: memory.get(field) for field in _RECORD_FIELDS}
    record["origin_id"] = memory["id"]
    if record["folder_path"] is None:
        record["folder_path"] = ""
    return _normalize_record(record)


def export_backup(store: MemoryStore) -> dict[str, Any]:
    """Return a versioned portable backup of every memory in ``store``."""
    with store._connection() as connection:
        rows = connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        records = [_record_from_memory(store._note(row, connection)) for row in rows]
    return {"version": BACKUP_VERSION, "records": records}


def serialize_backup_jsonl(payload: dict[str, Any]) -> str:
    """Serialize a portable backup as a versioned JSONL document."""
    backup = _validate_payload(payload)
    lines = [json.dumps(
        {"format": JSONL_FORMAT, "version": BACKUP_VERSION}, ensure_ascii=False
    )]
    lines.extend(json.dumps(record, ensure_ascii=False) for record in backup["records"])
    return "\n".join(lines) + "\n"


def _read_jsonl_backup(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    if not lines:
        return {
            "version": BACKUP_VERSION,
            "records": [],
            "format_errors": [{"line": 1, "reason": "missing JSONL header"}],
        }

    try:
        header = json.loads(lines[0])
    except json.JSONDecodeError as error:
        header = None
        header_error = f"invalid JSONL header: {error.msg}"
    else:
        header_error = "missing or invalid JSONL header"

    if not isinstance(header, dict) or header.get("format") != JSONL_FORMAT:
        return {
            "version": BACKUP_VERSION,
            "records": [],
            "format_errors": [{"line": 1, "reason": header_error}],
        }
    version = header.get("version")
    if isinstance(version, bool) or version != BACKUP_VERSION:
        return {
            "version": BACKUP_VERSION,
            "records": [],
            "format_errors": [{
                "line": 1,
                "reason": f"unsupported JSONL header version: {version!r}",
            }],
        }

    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for line_number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
            records.append(_normalize_record(value))
        except (json.JSONDecodeError, ValueError) as error:
            reason = error.msg if isinstance(error, json.JSONDecodeError) else str(error)
            errors.append({"line": line_number, "reason": reason})
    return {
        "version": BACKUP_VERSION,
        "records": records,
        "format_errors": errors,
    }


def read_backup(path: str | Path) -> dict[str, Any]:
    """Read and validate a legacy JSON or versioned JSONL backup file."""
    with Path(path).expanduser().open("r", encoding="utf-8-sig") as handle:
        text = handle.read()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and "records" in payload:
        return _validate_payload(payload)
    return _read_jsonl_backup(text)


def _semantic_key(record: dict[str, Any]) -> tuple[object, ...]:
    return tuple(
        tuple(record[field]) if field in {"tags", "people", "bookmark_folders", "bookmark_titles"}
        else json.dumps(record[field], sort_keys=True, ensure_ascii=False)
        if field == "conversation_messages"
        else record[field]
        for field in _SEMANTIC_FIELDS
    )


def _url_key(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return bookmark_url_key(value)
    except ValueError:
        return value.strip().casefold()


def _source_conflict_reason(
    incoming: dict[str, Any], existing: dict[str, Any]
) -> str | None:
    if incoming["source_url"] and _url_key(incoming["source_url"]) == _url_key(existing["source_url"]):
        return "same source URL"
    for field, reason in (
        ("source_conversation_id", "same source conversation"),
        ("source_file", "same source file"),
    ):
        value = incoming[field]
        if value and value == existing[field]:
            return reason
    return None


def _classify(
    record: dict[str, Any], existing_records: list[dict[str, Any]]
) -> tuple[str, str]:
    incoming_semantic = _semantic_key(record)
    for existing in existing_records:
        if incoming_semantic == _semantic_key(existing):
            return "duplicate", "exact semantic match"
    for existing in existing_records:
        if record["origin_id"] == existing["origin_id"]:
            return "conflict", "origin id is already occupied"
        if reason := _source_conflict_reason(record, existing):
            return "conflict", reason
    return "new", "no matching record or source identity"


def _current_records(store: MemoryStore, connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
    return [_record_from_memory(store._note(row, connection)) for row in rows]


def _preview_from_records(
    records: list[dict[str, Any]], existing_records: list[dict[str, Any]]
) -> dict[str, Any]:
    counts = {"new": 0, "duplicates": 0, "conflicts": 0}
    output: list[dict[str, Any]] = []
    considered = list(existing_records)
    for index, record in enumerate(records):
        classification, reason = _classify(record, considered)
        counts["duplicates" if classification == "duplicate" else
               "conflicts" if classification == "conflict" else "new"] += 1
        output.append({
            "index": index,
            "classification": classification,
            "reason": reason,
            "record": record,
        })
        considered.append(record)
    return {"version": BACKUP_VERSION, "counts": counts, "records": output}


def preview_backup(store: MemoryStore, payload: dict[str, Any]) -> dict[str, Any]:
    """Classify backup records against the target without changing it."""
    backup = _validate_payload(payload)
    with store._connection() as connection:
        existing = _current_records(store, connection)
    preview = _preview_from_records(backup["records"], existing)
    preview["format_errors"] = backup["format_errors"]
    preview["format_error_count"] = len(backup["format_errors"])
    return preview


def _insert_record(
    connection: sqlite3.Connection, record: dict[str, Any], *, preserve_origin_id: bool
) -> int:
    fields = (
        "title",
        "content",
        "created_at",
        "updated_at",
        "people_json",
        "project",
        "record_type",
        "source_url",
        "folder_path",
        "source_conversation_id",
        "source_conversation_branch",
        "source_file",
        "conversation_messages",
        "occurrence_date",
        "bookmark_folder",
        "bookmark_folders_json",
        "bookmark_titles_json",
        "bookmark_note",
        "pinned_at",
        "expires_on",
    )
    values: tuple[object, ...] = (
        record["title"],
        record["content"],
        record["created_at"],
        record["updated_at"],
        json.dumps(record["people"], ensure_ascii=False),
        record["project"],
        record["record_type"],
        record["source_url"],
        record["folder_path"],
        record["source_conversation_id"],
        record["source_conversation_branch"],
        record["source_file"],
        json.dumps(record["conversation_messages"], ensure_ascii=False),
        record["occurrence_date"],
        record["bookmark_folder"],
        json.dumps(record["bookmark_folders"], ensure_ascii=False),
        json.dumps(record["bookmark_titles"], ensure_ascii=False),
        record["bookmark_note"],
        record["pinned_at"],
        record["expires_on"],
    )
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    if preserve_origin_id:
        columns = f"id, {columns}"
        placeholders = f"?, {placeholders}"
        values = (record["origin_id"], *values)
    cursor = connection.execute(
        f"INSERT INTO notes ({columns}) VALUES ({placeholders})", values
    )
    note_id = int(cursor.lastrowid)
    if record["record_type"] == "bookmark":
        folders = record["bookmark_folders"]
        if not folders and record["folder_path"]:
            folders = [record["folder_path"]]
        for folder in folders:
            connection.execute(
                "INSERT OR IGNORE INTO bookmark_folders(note_id, folder_path) VALUES (?, ?)",
                (note_id, folder),
            )
    MemoryStore._save_tags(connection, note_id, record["tags"])
    return note_id


def restore_backup(
    store: MemoryStore,
    payload: dict[str, Any],
    *,
    duplicates: str | None = None,
    conflicts: str | None = None,
) -> dict[str, Any]:
    """Insert selected records from a backup without updating existing rows."""
    backup = _validate_payload(payload)
    for name, choice in (("duplicates", duplicates), ("conflicts", conflicts)):
        if choice is not None and choice not in {"skip", "keep-both"}:
            raise ValueError(f"{name} must be 'skip' or 'keep-both'")

    restored: list[dict[str, int]] = []
    skipped: list[int] = []
    with store._connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = _current_records(store, connection)
        preview = _preview_from_records(backup["records"], existing)
        for category, choice in (("duplicates", duplicates), ("conflicts", conflicts)):
            if preview["counts"][category] and choice is None:
                raise ValueError(f"explicit {category} choice required: 'skip' or 'keep-both'")

        for item in preview["records"]:
            index = item["index"]
            classification = item["classification"]
            choice = duplicates if classification == "duplicate" else conflicts
            if classification != "new" and choice == "skip":
                skipped.append(index)
                continue

            record = item["record"]
            preserve_origin_id = connection.execute(
                "SELECT 1 FROM notes WHERE id = ?", (record["origin_id"],)
            ).fetchone() is None
            note_id = _insert_record(connection, record, preserve_origin_id=preserve_origin_id)
            restored.append({"index": index, "id": note_id})

    counts = dict(preview["counts"])
    counts.update({
        "added": len(restored),
        "skipped": len(skipped),
        "format_errors": len(backup["format_errors"]),
    })
    return {
        "version": BACKUP_VERSION,
        "counts": counts,
        "records": preview["records"],
        "restored": restored,
        "skipped": skipped,
        "format_errors": backup["format_errors"],
    }
