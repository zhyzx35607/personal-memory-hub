"""Read-only filtering and rendering for portable memory context packs."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime

from memory_hub.store import MemoryStore

_RECORD_FIELDS = (
    "id",
    "title",
    "content",
    "tags",
    "record_type",
    "source",
    "source_url",
    "source_file",
    "source_conversation_id",
    "source_conversation_branch",
    "created_at",
    "updated_at",
    "expires_on",
)
_SOURCE_FIELDS = (
    ("source_url", "网址"),
    ("source_file", "文件"),
    ("source_conversation_id", "对话"),
    ("source_conversation_branch", "对话分支"),
)


def _date_filter(value: str | date | None, name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise TypeError(f"{name}必须是日期或 YYYY-MM-DD 字符串")
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        raise TypeError(f"{name}必须是日期或 YYYY-MM-DD 字符串")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{name}格式须为 YYYY-MM-DD") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{name}格式须为 YYYY-MM-DD")
    return parsed.isoformat()


def _source(record: Mapping[str, object]) -> str | None:
    for field, _ in _SOURCE_FIELDS:
        value = record.get(field)
        if value not in (None, ""):
            return str(value)
    return None


def _normalize_record(record: Mapping[str, object]) -> dict[str, object]:
    normalized = {field: record.get(field) for field in _RECORD_FIELDS}
    normalized["title"] = str(record.get("title") or "")
    normalized["content"] = str(record.get("content") or "")
    tags = record.get("tags")
    if isinstance(tags, str):
        normalized["tags"] = [tags] if tags.strip() else []
    elif isinstance(tags, Iterable):
        normalized["tags"] = [str(tag) for tag in tags if str(tag).strip()]
    else:
        normalized["tags"] = []
    normalized["source"] = _source(record)
    return normalized


def filter_memories(
    store: MemoryStore,
    *,
    keyword: str = "",
    tag: str | None = None,
    source: str | None = None,
    expires_from: str | date | None = None,
    expires_to: str | date | None = None,
    limit: int = 20,
) -> list[dict[str, object]]:
    """Select existing memories by text and metadata without changing the store.

    Expiration bounds are inclusive. Supplying either bound excludes records
    without an expiration date. Results follow the store's search ordering.
    """
    if not isinstance(keyword, str):
        raise TypeError("关键词必须是字符串")
    if not 1 <= limit <= 500:
        raise ValueError("结果数量必须在 1 到 500 之间")
    start = _date_filter(expires_from, "到期起始日期")
    end = _date_filter(expires_to, "到期结束日期")
    if start and end and start > end:
        raise ValueError("到期起始日期不能晚于结束日期")

    matches = store.search(
        keyword.strip(),
        tag=tag,
        source=source,
        expires_after=start,
        expires_before=end,
        limit=limit,
    )
    return [_normalize_record(record) for record in matches]


def _escape_markdown(value: object) -> str:
    text = " ".join(str(value or "").splitlines()).strip()
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", text)


def render_memory_context_pack(
    memories: Iterable[Mapping[str, object]],
    output_format: str = "markdown",
) -> str:
    """Render selected memory records as Markdown or deterministic JSON."""
    format_name = output_format.strip().casefold()
    if format_name not in {"markdown", "json"}:
        raise ValueError("输出格式须为 markdown 或 json")
    records = [_normalize_record(record) for record in memories]
    if format_name == "json":
        return json.dumps(records, ensure_ascii=False, indent=2) + "\n"

    lines = ["# 记忆上下文包", ""]
    if not records:
        return "\n".join([*lines, "没有找到符合条件的记忆。", ""])
    for index, record in enumerate(records):
        memory_id = record.get("id")
        title = str(record.get("title") or f"未命名记忆 #{memory_id or '?'}")
        lines.extend([f"## {_escape_markdown(title)}", ""])
        lines.append(f"- **ID：** {_escape_markdown(memory_id)}")
        lines.append(f"- **更新时间：** {_escape_markdown(record.get('updated_at') or '未记录')}")
        lines.append(f"- **到期日期：** {_escape_markdown(record.get('expires_on') or '未设置')}")
        has_source = False
        for field, label in _SOURCE_FIELDS:
            value = record.get(field)
            if value not in (None, ""):
                has_source = True
                lines.append(f"- **来源（{label}）：** {_escape_markdown(value)}")
        if not has_source:
            lines.append("- **来源：** 未记录")
        tags = record.get("tags")
        if isinstance(tags, list) and tags:
            lines.append(f"- **标签：** {', '.join(_escape_markdown(tag) for tag in tags)}")
        content = str(record.get("content") or "")
        if content:
            lines.extend(["", content])
        if index < len(records) - 1:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_memory_context_pack(
    store: MemoryStore,
    *,
    keyword: str = "",
    tag: str | None = None,
    source: str | None = None,
    expires_from: str | date | None = None,
    expires_to: str | date | None = None,
    limit: int = 20,
    output_format: str = "markdown",
) -> str:
    """Filter and render a context pack from memories already in ``store``."""
    records = filter_memories(
        store,
        keyword=keyword,
        tag=tag,
        source=source,
        expires_from=expires_from,
        expires_to=expires_to,
        limit=limit,
    )
    return render_memory_context_pack(records, output_format)


__all__ = [
    "build_memory_context_pack",
    "filter_memories",
    "render_memory_context_pack",
]
