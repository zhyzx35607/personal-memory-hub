"""Parse Markdown memory exports and import their records into a store."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_METADATA_LINE = re.compile(r"^- \*\*(ID|Created|Tags|Source):\*\* (.*)$")
_HEADING_LINE = re.compile(r"^## (.+)$")
_ESCAPED_CHARACTER = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>])")
_METADATA_ORDER = {"ID": 0, "Created": 1, "Tags": 2, "Source": 3}
_BUNDLE_SECTIONS = {"个人备注", "书签备注", "本次导出备注", "内容"}
_BUNDLE_METADATA = {
    "标签：": "tags",
    "原始链接：": "source",
    "书签文件夹：": "folder_path",
}


def _unescape_markdown(value: str) -> str:
    return _ESCAPED_CHARACTER.sub(r"\1", value)


def _line_text(line: str) -> str:
    return line.rstrip("\r\n")


def _line_offsets(lines: list[str]) -> list[int]:
    offsets: list[int] = []
    offset = 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    return offsets


def _metadata_block(
    lines: list[str], heading_index: int
) -> tuple[dict[str, str], int] | None:
    if not _HEADING_LINE.fullmatch(_line_text(lines[heading_index])):
        return None
    metadata_index = heading_index + 1
    if metadata_index >= len(lines) or _line_text(lines[metadata_index]) != "":
        return None

    metadata: dict[str, str] = {}
    previous_order = -1
    metadata_index += 1
    while metadata_index < len(lines):
        match = _METADATA_LINE.fullmatch(_line_text(lines[metadata_index]))
        if match is None:
            break
        name, value = match.groups()
        order = _METADATA_ORDER[name]
        if name in metadata or order <= previous_order:
            return None
        metadata[name] = value
        previous_order = order
        metadata_index += 1

    if "ID" not in metadata:
        return None
    if not _unescape_markdown(metadata["ID"]).strip():
        return None
    return metadata, metadata_index


def _candidate_records(lines: list[str]) -> dict[int, tuple[dict[str, str], int]]:
    candidates: dict[int, tuple[dict[str, str], int]] = {}
    for index, line in enumerate(lines):
        if not _HEADING_LINE.fullmatch(_line_text(line)):
            continue
        parsed = _metadata_block(lines, index)
        if parsed is not None:
            candidates[index] = parsed
    return candidates


def _record_content(
    markdown: str,
    lines: list[str],
    offsets: list[int],
    metadata_end: int,
    next_candidate_index: int | None,
    candidates: Mapping[int, tuple[dict[str, str], int]],
) -> str:
    if metadata_end >= len(lines):
        return ""
    if _line_text(lines[metadata_end]) != "":
        raise ValueError("Malformed Markdown export: expected a blank line after metadata")

    following_index = metadata_end + 1
    if following_index >= len(lines) or following_index in candidates:
        return ""
    if _line_text(lines[following_index]) != "### Content":
        raise ValueError("Malformed Markdown export: expected a '### Content' section")
    if following_index + 1 >= len(lines) or _line_text(lines[following_index + 1]) != "":
        raise ValueError("Malformed Markdown export: expected a blank line after '### Content'")

    content_start_index = following_index + 2
    content_start = (
        offsets[content_start_index]
        if content_start_index < len(offsets)
        else len(markdown)
    )

    if next_candidate_index is None:
        content_end = len(markdown)
        if markdown.endswith("\r\n"):
            content_end -= 2
        elif markdown.endswith("\n"):
            content_end -= 1
    else:
        content_end = offsets[next_candidate_index]
        prefix = markdown[:content_end]
        if prefix.endswith("\r\n\r\n"):
            content_end -= 4
        elif prefix.endswith("\n\n"):
            content_end -= 2
        else:
            raise ValueError("Malformed Markdown export: records must be separated by a blank line")

    if content_end < content_start:
        raise ValueError("Malformed Markdown export: content section is empty")
    return markdown[content_start:content_end]


def _parse_memory_export(markdown: str, lines: list[str]) -> list[dict[str, object]]:
    candidates = _candidate_records(lines)
    if not candidates:
        has_record_heading = any(_HEADING_LINE.fullmatch(_line_text(line)) for line in lines)
        if has_record_heading:
            raise ValueError("Malformed Markdown export: records must include an ID metadata line")
        raise ValueError("Markdown export contains no memory records")

    for index, line in enumerate(lines):
        if _HEADING_LINE.fullmatch(_line_text(line)) and index not in candidates:
            if index + 2 < len(lines) and _line_text(lines[index + 1]) == "":
                if _line_text(lines[index + 2]).startswith("- **"):
                    raise ValueError("Malformed Markdown export: invalid record metadata")

    offsets = _line_offsets(lines)
    candidate_indexes = list(candidates)
    records: list[dict[str, object]] = []
    for position, heading_index in enumerate(candidate_indexes):
        metadata, metadata_end = candidates[heading_index]
        next_heading_index = (
            candidate_indexes[position + 1]
            if position + 1 < len(candidate_indexes)
            else None
        )
        content = _record_content(
            markdown,
            lines,
            offsets,
            metadata_end,
            next_heading_index,
            candidates,
        )
        title_match = _HEADING_LINE.fullmatch(_line_text(lines[heading_index]))
        assert title_match is not None
        tags = [
            _unescape_markdown(tag.strip())
            for tag in metadata.get("Tags", "").split(", ")
            if tag.strip()
        ]
        record: dict[str, object] = {
            "id": _unescape_markdown(metadata["ID"]),
            "title": _unescape_markdown(title_match.group(1)),
            "content": content,
            "tags": tags,
        }
        if "Created" in metadata:
            record["created_at"] = _unescape_markdown(metadata["Created"])
        if "Source" in metadata:
            record["source"] = _unescape_markdown(metadata["Source"])
        records.append(record)

    return records


def _bundle_candidate_indexes(lines: list[str]) -> list[int]:
    candidates: list[int] = []
    for index, line in enumerate(lines):
        title_match = _HEADING_LINE.fullmatch(_line_text(line))
        if title_match is None:
            continue

        following_index = index + 1
        if following_index < len(lines) and any(
            _line_text(lines[following_index]).startswith(prefix)
            for prefix in _BUNDLE_METADATA
        ):
            candidates.append(index)
            continue

        if following_index < len(lines) and _line_text(lines[following_index]) == "":
            following_index += 1
            if following_index >= len(lines):
                candidates.append(index)
                continue
            following_text = _line_text(lines[following_index])
            if _HEADING_LINE.fullmatch(following_text) or following_text in {
                f"### {section}" for section in _BUNDLE_SECTIONS
            }:
                candidates.append(index)

    return candidates


def _strip_trailing_separator(markdown: str, end: int, at_eof: bool) -> int:
    prefix = markdown[:end]
    if at_eof:
        if prefix.endswith("\r\n"):
            return end - 2
        if prefix.endswith("\n"):
            return end - 1
    else:
        if prefix.endswith("\r\n\r\n"):
            return end - 4
        if prefix.endswith("\n\n"):
            return end - 2
    return end


def _parse_bundle_record(
    markdown: str,
    lines: list[str],
    offsets: list[int],
    heading_index: int,
    next_heading_index: int | None,
) -> dict[str, object]:
    title_match = _HEADING_LINE.fullmatch(_line_text(lines[heading_index]))
    assert title_match is not None
    title = title_match.group(1)
    block_end = next_heading_index if next_heading_index is not None else len(lines)
    if next_heading_index is not None:
        separator_end = offsets[next_heading_index]
        content_end = _strip_trailing_separator(markdown, separator_end, at_eof=False)
    else:
        content_end = _strip_trailing_separator(markdown, len(markdown), at_eof=True)

    tags: list[str] = []
    source: str | None = None
    folder_path: str | None = None
    section_indexes: list[tuple[int, str]] = []
    metadata_open = True
    for index in range(heading_index + 1, block_end):
        text = _line_text(lines[index])
        if text.startswith("### "):
            metadata_open = False
            section_name = text[4:]
            if section_name in _BUNDLE_SECTIONS:
                if index + 1 >= block_end or _line_text(lines[index + 1]) != "":
                    raise ValueError(
                        f"Malformed Markdown bundle: expected a blank line after '### {section_name}'"
                    )
                section_indexes.append((index, section_name))
        elif metadata_open:
            for prefix, key in _BUNDLE_METADATA.items():
                if text.startswith(prefix):
                    value = text[len(prefix):].strip()
                    if key == "tags":
                        tags = [item.strip() for item in value.split("、") if item.strip()]
                    elif key == "source":
                        source = value or None
                    else:
                        folder_path = value or None
                    break

    content_sections: list[str] = []
    for section_position, (section_index, section_name) in enumerate(section_indexes):
        body_start_index = section_index + 2
        body_start = offsets[body_start_index] if body_start_index < len(offsets) else len(markdown)
        if section_position + 1 < len(section_indexes):
            next_section_index = section_indexes[section_position + 1][0]
            body_end = _strip_trailing_separator(markdown, offsets[next_section_index], at_eof=False)
        else:
            body_end = content_end
        if body_end < body_start:
            raise ValueError("Malformed Markdown bundle: section content is invalid")
        section_content = markdown[body_start:body_end]
        if section_content:
            if section_name == "内容":
                content_sections.append(section_content)
            else:
                content_sections.append(f"### {section_name}\n\n{section_content}")

    record: dict[str, object] = {
        "title": title,
        "content": "\n\n".join(content_sections),
        "tags": tags,
    }
    if source is not None:
        record["source"] = source
    if folder_path is not None:
        record["folder_path"] = folder_path
    return record


def _parse_markdown_bundle(lines: list[str], markdown: str) -> list[dict[str, object]]:
    candidates = _bundle_candidate_indexes(lines)
    if not candidates:
        raise ValueError("Markdown bundle contains no memory records")

    offsets = _line_offsets(lines)
    return [
        _parse_bundle_record(
            markdown,
            lines,
            offsets,
            heading_index,
            candidates[position + 1] if position + 1 < len(candidates) else None,
        )
        for position, heading_index in enumerate(candidates)
    ]


def parse_markdown(markdown: str) -> list[dict[str, object]]:
    """Parse Markdown created by the memory export and bundle renderers.

    Standard export record headings require their ID metadata block, while
    bundle headings require the bundle's metadata or section structure. The
    parsed export ``id`` is informational; imports create new store IDs.
    """
    if not isinstance(markdown, str):
        raise TypeError("Markdown export must be text")
    if not markdown.strip():
        raise ValueError("Markdown export is empty")

    lines = markdown.splitlines(keepends=True)
    if not lines:
        raise ValueError("Markdown export is empty")
    first_line = _line_text(lines[0]).lstrip("\ufeff")
    if first_line == "# Memory Export":
        return _parse_memory_export(markdown, lines)
    if first_line.startswith("# ") and not first_line.startswith("## "):
        return _parse_markdown_bundle(lines, markdown)
    raise ValueError("Malformed Markdown export: expected a memory export or bundle header")


def _source_fields(record: Mapping[str, object]) -> tuple[str | None, str | None]:
    source = record.get("source")
    if source in (None, ""):
        if record.get("source_url") not in (None, ""):
            return str(record["source_url"]), None
        if record.get("source_file") not in (None, ""):
            return None, str(record["source_file"])
        return None, None

    source_text = str(source)
    if re.match(r"^https?://", source_text, flags=re.IGNORECASE):
        return source_text, None
    return None, source_text


def import_memories(store: Any, records: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Add parsed records to ``store`` and return the count and newly assigned IDs."""
    if isinstance(records, (str, bytes)):
        raise TypeError("records must be an iterable of memory records")
    selected_records = list(records)
    if not selected_records:
        raise ValueError("No memories to import")
    if any(not isinstance(record, Mapping) for record in selected_records):
        raise ValueError("Each memory to import must be a record mapping")

    new_ids: list[object] = []
    for record in selected_records:
        source_url, source_file = _source_fields(record)
        content = str(record.get("content") or "").strip()
        if not content:
            content = str(
                record.get("source")
                or record.get("source_url")
                or record.get("source_file")
                or record.get("title")
                or ""
            ).strip()
        if not content:
            raise ValueError("Memory content cannot be empty")
        created_at = record.get("created_at")
        added = store.add(
            content,
            tags=record.get("tags") or (),
            title=str(record.get("title") or "") or None,
            source_url=source_url,
            folder_path=(
                str(record["folder_path"]) if record.get("folder_path") not in (None, "") else None
            ),
            source_file=source_file,
            created_at=str(created_at) if created_at not in (None, "") else None,
        )
        new_ids.append(added["id"])

    return {"count": len(new_ids), "ids": new_ids}


__all__ = ["parse_markdown", "import_memories"]
