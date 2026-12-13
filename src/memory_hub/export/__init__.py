"""Export selected memory records as portable Markdown or JSON."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any


def _as_tags(value: object) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, Iterable):
        values = value
    else:
        values = []
    return [str(tag) for tag in values if str(tag).strip()]


def _normalize_record(record: Mapping[str, object]) -> dict[str, object]:
    content = record.get("content")
    if content is None:
        content = record.get("body", "")
    source = record.get("source")
    if source is None or source == "":
        source = next(
            (
                record.get(field)
                for field in ("source_url", "source_file", "source_conversation_id")
                if record.get(field) not in (None, "")
            ),
            None,
        )
    return {
        "id": record.get("id"),
        "title": str(record.get("title") or ""),
        "content": str(content or ""),
        "tags": _as_tags(record.get("tags")),
        "source": source,
        "created_at": record.get("created_at"),
    }


def _date_text(value: str | date | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Date format must be YYYY-MM-DD") from error
    return parsed.isoformat()


def _matches_record(
    record: Mapping[str, object],
    *,
    query: str,
    tags: list[str],
    after: str | None,
    before: str | None,
) -> bool:
    record_tags = {tag.casefold() for tag in _as_tags(record.get("tags"))}
    if any(tag.casefold() not in record_tags for tag in tags):
        return False

    created_at = str(record.get("created_at") or "")[:10]
    if after and created_at < after:
        return False
    if before and created_at > before:
        return False

    terms = re.findall(r"[^\W_]+", query.casefold(), flags=re.UNICODE)
    if not terms:
        return True
    searchable = " ".join(
        str(record.get(field) or "")
        for field in (
            "title",
            "content",
            "body",
            "tags",
            "source",
            "source_url",
            "source_file",
            "source_conversation_id",
            "record_type",
            "people",
            "project",
            "projects",
            "linked_context",
        )
    ).casefold()
    return all(term in searchable for term in terms)


def export_memories(
    store: Any,
    *,
    query: str = "",
    tags: Iterable[str] = (),
    after: str | date | None = None,
    before: str | date | None = None,
    ids: Iterable[int | str] | None = None,
) -> list[dict[str, object]]:
    """Return normalized memories matching keyword, tag, date, and ID filters.

    Dates are inclusive and compared against each memory's ``created_at`` date.
    When IDs are supplied, their order is retained; otherwise store search order
    is retained.
    """
    selected_tags = [str(tag).strip() for tag in tags if str(tag).strip()]
    after_text = _date_text(after)
    before_text = _date_text(before)
    search_text = str(query or "")

    if ids is None:
        records = store.search(
            search_text,
            tags=selected_tags or None,
            after=after,
            before=before,
            limit=500,
        )
        return [_normalize_record(record) for record in records]

    requested_ids: list[int] = []
    seen_ids: set[int] = set()
    for memory_id in ids:
        try:
            normalized_id = int(memory_id)
        except (TypeError, ValueError):
            continue
        if normalized_id not in seen_ids:
            seen_ids.add(normalized_id)
            requested_ids.append(normalized_id)

    exported: list[dict[str, object]] = []
    for memory_id in requested_ids:
        record = store.get(memory_id)
        if record is not None and _matches_record(
            record,
            query=search_text,
            tags=selected_tags,
            after=after_text,
            before=before_text,
        ):
            exported.append(_normalize_record(record))
    return exported


def _single_line(value: object) -> str:
    return " ".join(str(value or "").splitlines()).strip()


def _escape_markdown(value: object) -> str:
    text = _single_line(value)
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", text)


def render_markdown(records: Iterable[Mapping[str, object]]) -> str:
    """Render normalized memory records as a readable Markdown document."""
    sections = ["# Memory Export"]
    for record in records:
        memory_id = record.get("id")
        title = _single_line(record.get("title")) or f"Untitled memory #{memory_id or '?'}"
        sections.extend(["", f"## {_escape_markdown(title)}", ""])
        sections.append(f"- **ID:** {_escape_markdown(memory_id)}")

        created_at = record.get("created_at")
        if created_at not in (None, ""):
            sections.append(f"- **Created:** {_escape_markdown(created_at)}")

        tags = _as_tags(record.get("tags"))
        if tags:
            escaped_tags = ", ".join(_escape_markdown(tag) for tag in tags)
            sections.append(f"- **Tags:** {escaped_tags}")

        source = record.get("source")
        if source not in (None, ""):
            sections.append(f"- **Source:** {_escape_markdown(source)}")

        content = record.get("content")
        if content is None:
            content = record.get("body", "")
        if content not in (None, ""):
            sections.extend(["", "### Content", "", str(content)])

    return "\n".join(sections).rstrip() + "\n"


def render_json(records: Iterable[Mapping[str, object]]) -> str:
    """Serialize memory records as readable UTF-8 JSON text."""
    return json.dumps(list(records), ensure_ascii=False, indent=2) + "\n"


__all__ = ["export_memories", "render_markdown", "render_json"]
