"""Read Markdown archives produced by the memory export command."""

from __future__ import annotations

import re
from pathlib import Path

_HEADER = "# Memory Export"
_RECORD_START = re.compile(r"^## .+$")
_ID_LINE = re.compile(r"- \*\*ID:\*\* (\d+)$")
_METADATA_LINE = re.compile(r"- \*\*(Created|Tags|Source URL|Source file|Source conversation|Conversation branch|Source):\*\*(?: (.*))?$")
_ESCAPED_MARKDOWN = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>])")


def _unescape(value: str) -> str:
    return _ESCAPED_MARKDOWN.sub(r"\1", value)


def _record_starts(lines: list[str]) -> list[int]:
    return [
        index
        for index, line in enumerate(lines[:-2])
        if _RECORD_START.fullmatch(line)
        and lines[index + 1] == ""
        and _ID_LINE.fullmatch(lines[index + 2])
    ]


def read_markdown_archive(path: str | Path) -> list[dict[str, object]]:
    """Parse memory records from a Markdown file created by ``memory-hub export``."""
    text = Path(path).expanduser().read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != _HEADER:
        raise ValueError("文件不是有效的 Markdown 记忆归档（缺少 # Memory Export 标题）。")

    starts = _record_starts(lines)
    records: list[dict[str, object]] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        section = lines[start:end]
        archive_id = _ID_LINE.fullmatch(section[2])
        if archive_id is None:
            continue
        archive_id_value = int(archive_id.group(1))
        title = _unescape(section[0][3:])
        if title == f"Untitled memory #{archive_id_value}":
            title = ""
        record: dict[str, object] = {
            "id": archive_id_value,
            "title": title,
            "tags": [],
        }
        cursor = 3
        while cursor < len(section):
            match = _METADATA_LINE.fullmatch(section[cursor])
            if match is None:
                break
            label, raw_value = match.groups()
            value = _unescape(raw_value or "")
            if label == "Created":
                if value != "未记录":
                    record["created_at"] = value
            elif label == "Tags":
                if value != "无标签":
                    record["tags"] = [
                        _unescape(tag.strip()) for tag in value.split(",") if tag.strip()
                    ]
            elif label == "Source URL":
                record["source_url"] = value
            elif label == "Source file":
                record["source_file"] = value
            elif label == "Source conversation":
                record["source_conversation_id"] = value
            elif label == "Conversation branch":
                record["source_conversation_branch"] = value
            elif label == "Source":
                if value != "未记录":
                    record["source"] = value
            cursor += 1

        if cursor < len(section) and section[cursor] == "":
            cursor += 1
        if cursor >= len(section) or section[cursor] != "### Content":
            continue
        cursor += 1
        if cursor < len(section) and section[cursor] == "":
            cursor += 1
        content = "\n".join(section[cursor:]).strip()
        if content:
            record["content"] = content
            records.append(record)
    return records


__all__ = ["read_markdown_archive"]
