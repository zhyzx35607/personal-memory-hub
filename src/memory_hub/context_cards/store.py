"""Build Markdown context cards from selected local memory records."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any


def _selected_ids(memory_ids: Iterable[int | str]) -> list[int]:
    selected: list[int] = []
    seen: set[int] = set()
    for memory_id in memory_ids:
        if isinstance(memory_id, bool) or not isinstance(memory_id, (int, str)):
            raise ValueError("记忆编号必须是正整数")
        try:
            identifier = int(memory_id)
        except ValueError as error:
            raise ValueError("记忆编号必须是正整数") from error
        if identifier < 1:
            raise ValueError("记忆编号必须是正整数")
        if identifier not in seen:
            seen.add(identifier)
            selected.append(identifier)
    if not selected:
        raise ValueError("至少选择一条记忆")
    return selected


def _single_line(value: object) -> str:
    return " ".join(str(value or "").splitlines()).strip()


def _escape_markdown(value: object) -> str:
    text = _single_line(value)
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", text)


def _values(value: object) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, Mapping):
        items = []
    elif isinstance(value, Iterable):
        items = [str(item) for item in value]
    else:
        items = []
    return [item.strip() for item in items if item.strip()]


def render_context_card(
    records: Iterable[Mapping[str, object]],
    *,
    title: str = "精选记忆上下文卡片",
) -> str:
    """Render selected memory records as readable Markdown, retaining IDs and dates."""
    card_title = _single_line(title) or "精选记忆上下文卡片"
    lines = [f"# {_escape_markdown(card_title)}"]
    has_records = False

    for record in records:
        has_records = True
        memory_id = record.get("id")
        title_text = _single_line(record.get("title")) or f"记忆 #{memory_id or '?'}"
        lines.extend(["", f"## {_escape_markdown(title_text)}", ""])
        lines.append(f"- **记忆编号：** #{_single_line(memory_id)}")

        for field, label in (
            ("created_at", "记录时间"),
            ("updated_at", "更新时间"),
            ("occurrence_date", "事件日期"),
        ):
            value = record.get(field)
            if value not in (None, ""):
                lines.append(f"- **{label}：** {_single_line(value)}")

        tags = _values(record.get("tags"))
        if tags:
            lines.append(f"- **标签：** {', '.join(_escape_markdown(tag) for tag in tags)}")

        people = _values(record.get("people"))
        if people:
            lines.append(f"- **人物：** {', '.join(_escape_markdown(person) for person in people)}")

        projects = _values(record.get("projects")) or _values(record.get("project"))
        if projects:
            lines.append(f"- **项目：** {', '.join(_escape_markdown(project) for project in projects)}")

        source_fields = (
            ("source_url", "来源网址"),
            ("source_file", "来源文件"),
            ("source_conversation_id", "来源对话"),
            ("source_conversation_branch", "对话分支"),
        )
        for field, label in source_fields:
            value = record.get(field)
            if value not in (None, ""):
                lines.append(f"- **{label}：** {_escape_markdown(value)}")

        content = record.get("content")
        if content is None:
            content = record.get("body", "")
        if content not in (None, ""):
            lines.extend(["", "### 正文", "", str(content)])

    if not has_records:
        raise ValueError("至少提供一条记忆")
    return "\n".join(lines).rstrip() + "\n"


def build_context_card(
    store: Any,
    memory_ids: Iterable[int | str],
    *,
    title: str = "精选记忆上下文卡片",
) -> str:
    """Load only the supplied memory IDs and render them in the supplied order."""
    selected_ids = _selected_ids(memory_ids)
    records = [store.get(memory_id) for memory_id in selected_ids]
    missing = [memory_id for memory_id, record in zip(selected_ids, records) if record is None]
    if missing:
        raise ValueError(f"找不到记忆：{', '.join(map(str, missing))}")
    return render_context_card(records, title=title)
