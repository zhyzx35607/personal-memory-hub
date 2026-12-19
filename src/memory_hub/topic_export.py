"""Read-only export of memories tagged with a topic."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any


def _as_tags(value: object) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, Iterable):
        values = value
    else:
        values = []
    return [str(tag) for tag in values if str(tag).strip()]


def _source(record: Mapping[str, object]) -> str | None:
    for field in (
        "source_url",
        "source_file",
        "source_conversation_id",
        "source_conversation_branch",
    ):
        value = record.get(field)
        if value not in (None, ""):
            return str(value)
    return None


def _normalize_record(
    record: Mapping[str, object], *, is_current: bool = True
) -> dict[str, object]:
    content = record.get("content")
    if content is None:
        content = record.get("body", "")
    return {
        "id": record.get("id"),
        "title": str(record.get("title") or ""),
        "content": str(content or ""),
        "tags": _as_tags(record.get("tags")),
        "source": record.get("source") or _source(record),
        "source_url": record.get("source_url"),
        "source_file": record.get("source_file"),
        "source_conversation_id": record.get("source_conversation_id"),
        "source_conversation_branch": record.get("source_conversation_branch"),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "supersedes_id": record.get("supersedes_id"),
        "is_current": is_current,
    }


def export_topic_memories(
    store: Any, topic: str, *, include_history: bool = False
) -> list[dict[str, object]]:
    """Return records with an exact topic tag, without changing the store."""
    selected_topic = str(topic or "").strip()
    if not selected_topic:
        raise ValueError("主题不能为空")

    records = store.search(
        "", tags=[selected_topic], limit=None, include_superseded=include_history
    )
    if not include_history:
        return [_normalize_record(record) for record in records]

    current_ids = {
        record.get("id")
        for record in store.search("", tags=[selected_topic], limit=None)
    }
    return [
        _normalize_record(record, is_current=record.get("id") in current_ids)
        for record in records
    ]


def _single_line(value: object) -> str:
    return " ".join(str(value or "").splitlines()).strip()


def _escape_markdown(value: object) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", _single_line(value))


def render_topic_markdown(
    topic: str,
    records: Iterable[Mapping[str, object]],
) -> str:
    """Render topic records as a Markdown document with source and time metadata."""
    selected_records = list(records)
    sections = ["# 主题记忆导出", "", f"主题：{_escape_markdown(topic)}"]
    if not selected_records:
        sections.extend(["", "没有找到符合条件的记忆。"])
        return "\n".join(sections) + "\n"

    for record in selected_records:
        memory_id = record.get("id")
        title = _single_line(record.get("title")) or f"记忆条目 #{memory_id or '?'}"
        sections.extend(["", f"## {_escape_markdown(title)}", ""])
        sections.append(f"- **ID:** {_single_line(memory_id)}")
        for field, label in (
            ("created_at", "记录时间"),
            ("updated_at", "更新时间"),
            ("supersedes_id", "更正自"),
        ):
            value = record.get(field)
            if value not in (None, ""):
                sections.append(f"- **{label}：** {_single_line(value)}")
        if record.get("is_current") is True:
            sections.append("- **状态：** 当前版本")

        tags = _as_tags(record.get("tags"))
        if tags:
            sections.append(f"- **标签：** {', '.join(_escape_markdown(tag) for tag in tags)}")

        for field, label in (
            ("source_url", "来源网址"),
            ("source_file", "来源文件"),
            ("source_conversation_id", "来源对话"),
            ("source_conversation_branch", "来源对话分支"),
        ):
            value = record.get(field)
            if value not in (None, ""):
                sections.append(f"- **{label}：** {_single_line(value)}")
        if not any(
            record.get(field) not in (None, "")
            for field in (
                "source_url",
                "source_file",
                "source_conversation_id",
                "source_conversation_branch",
            )
        ) and record.get("source") not in (None, ""):
            sections.append(f"- **来源：** {_single_line(record['source'])}")

        content = record.get("content")
        if content is None:
            content = record.get("body", "")
        if content not in (None, ""):
            sections.extend(["", "### 正文", "", str(content)])

    return "\n".join(sections).rstrip() + "\n"


def render_topic_json(records: Iterable[Mapping[str, object]]) -> str:
    """Serialize topic records as readable UTF-8 JSON text."""
    return json.dumps(list(records), ensure_ascii=False, indent=2) + "\n"


__all__ = [
    "export_topic_memories",
    "render_topic_markdown",
    "render_topic_json",
]
