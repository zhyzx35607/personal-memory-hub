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
        "source_url": record.get("source_url"),
        "source_file": record.get("source_file"),
        "source_conversation_id": record.get("source_conversation_id"),
        "source_conversation_branch": record.get("source_conversation_branch"),
        "created_at": record.get("created_at"),
    }


def export_memories(
    store: Any,
    *,
    query: str = "",
    tags: Iterable[str] = (),
    after: str | date | None = None,
    before: str | date | None = None,
    source: str | None = None,
    person: str | None = None,
    project: str | None = None,
    folder: str | None = None,
    ids: Iterable[int | str] | None = None,
    date_basis: str = "capture",
    limit: int | None = 500,
) -> list[dict[str, object]]:
    """Return normalized memories matching search, metadata, date, and ID filters.

    Dates are inclusive and use the requested date basis. When IDs are supplied,
    their order is retained; otherwise store search order is retained. The default
    limit is 500, and ``None`` returns all matching records.
    """
    selected_tags = [str(tag).strip() for tag in tags if str(tag).strip()]
    search_text = str(query or "")
    records = store.search(
        search_text,
        tags=selected_tags or None,
        after=after,
        before=before,
        source=source,
        person=person,
        project=project,
        folder=folder,
        date_basis=date_basis,
        ids=ids,
        limit=limit,
    )
    return [_normalize_record(record) for record in records]


def _single_line(value: object) -> str:
    return " ".join(str(value or "").splitlines()).strip()


def _escape_markdown(value: object) -> str:
    text = _single_line(value)
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", text)


def render_markdown(
    records: Iterable[Mapping[str, object]],
    *,
    show_untagged_placeholder: bool = False,
) -> str:
    """Render normalized memory records as a readable Markdown document."""
    records = list(records)
    sections = ["# Memory Export"]
    if not records:
        sections.extend(["", "未找到符合条件的记忆。"])
        return "\n".join(sections) + "\n"

    for record in records:
        memory_id = record.get("id")
        title = _single_line(record.get("title")) or f"Untitled memory #{memory_id or '?'}"
        sections.extend(["", f"## {_escape_markdown(title)}", ""])
        sections.append(f"- **ID:** {_escape_markdown(memory_id)}")

        created_at = _single_line(record.get("created_at")) or "未记录"
        sections.append(f"- **Created:** {_escape_markdown(created_at)}")

        tags = _as_tags(record.get("tags"))
        if tags or show_untagged_placeholder:
            escaped_tags = ", ".join(_escape_markdown(tag) for tag in tags) or "无标签"
            sections.append(f"- **Tags:** {escaped_tags}")

        source_fields = (
            ("source_url", "Source URL"),
            ("source_file", "Source file"),
            ("source_conversation_id", "Source conversation"),
            ("source_conversation_branch", "Conversation branch"),
        )
        rendered_sources = False
        for field, label in source_fields:
            source = _single_line(record.get(field))
            if source:
                sections.append(f"- **{label}:** {_escape_markdown(source)}")
                rendered_sources = True
        if not rendered_sources:
            source = _single_line(record.get("source")) or "未记录"
            sections.append(f"- **Source:** {_escape_markdown(source)}")

        content = record.get("content")
        if content is None:
            content = record.get("body", "")
        if content not in (None, ""):
            sections.extend(["", "### Content", "", str(content)])

    rendered = "\n".join(sections)
    return rendered if rendered.endswith("\n") else f"{rendered}\n"


def render_topic_handoff_markdown(
    query: str,
    records: Iterable[Mapping[str, object]],
) -> str:
    """Render selected memory text with only its time and source context."""
    records = list(records)
    sections = [
        "# 主题上下文交接包",
        "",
        f"主题：{_escape_markdown(query)}",
        "",
        "以下为所选记忆原文，未生成模型摘要。",
    ]
    if not records:
        sections.extend(["", "没有找到符合条件的记忆。"])
        return "\n".join(sections) + "\n"

    source_fields = (
        ("source_url", "来源网址"),
        ("source_file", "来源文件"),
        ("source_conversation_id", "来源对话"),
        ("source_conversation_branch", "来源对话分支"),
    )
    for index, record in enumerate(records, start=1):
        title = _single_line(record.get("title")) or f"记忆条目 {index}"
        sections.extend(["", f"## {_escape_markdown(title)}", ""])
        created_at = record.get("created_at")
        if created_at not in (None, ""):
            sections.append(f"- **记录时间：** {_escape_markdown(created_at)}")

        rendered_sources = False
        for field, label in source_fields:
            source = record.get(field)
            if source not in (None, ""):
                sections.append(f"- **{label}：** {_escape_markdown(source)}")
                rendered_sources = True
        if not rendered_sources:
            source = record.get("source")
            if source not in (None, ""):
                sections.append(f"- **来源：** {_escape_markdown(source)}")
            else:
                sections.append("- **来源：** 未记录")

        content = record.get("content")
        if content is None:
            content = record.get("body", "")
        if content not in (None, ""):
            sections.extend(["", str(content)])

    return "\n".join(sections).rstrip() + "\n"


def render_json(records: Iterable[Mapping[str, object]]) -> str:
    """Serialize memory records as readable UTF-8 JSON text."""
    return json.dumps(list(records), ensure_ascii=False, indent=2) + "\n"


__all__ = [
    "export_memories",
    "render_markdown",
    "render_topic_handoff_markdown",
    "render_json",
]
