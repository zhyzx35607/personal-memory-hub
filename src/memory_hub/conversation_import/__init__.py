"""Load normalized JSONL conversations and ChatGPT conversation exports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")
    return str(value)


def _attachment_label(value: Any) -> str | None:
    """Return a neutral label for an attachment, without exposing its payload."""
    if not isinstance(value, dict):
        return None
    content_type = str(value.get("content_type") or value.get("type") or "").casefold()
    if "image" in content_type or "image" in value or "image_asset_pointer" in value:
        return "图片"
    if any(token in content_type for token in ("audio", "sound")) or "audio" in value:
        return "音频"
    if "video" in content_type or "video" in value:
        return "视频"
    if any(token in content_type for token in ("file", "document")) or "file" in value:
        return "文件"
    if any(key in value for key in ("asset_pointer", "attachment", "attachments")):
        return "文件"
    return None


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(text for part in content if (text := _message_text(part)))
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
        return ""
    return "" if content is None else str(content)


def _normalized_message(raw: dict[str, Any]) -> dict[str, Any]:
    role = raw.get("role") or raw.get("speaker") or raw.get("author") or "unknown"
    if isinstance(role, dict):
        role = role.get("role") or role.get("name") or "unknown"
    raw_content = raw.get("content", raw.get("text", ""))
    content = _message_text(raw_content)
    attachment = _attachment_label(raw_content) if isinstance(raw_content, dict) else None
    if isinstance(raw_content, list):
        attachments = [_attachment_label(part) for part in raw_content]
        attachment = next((value for value in attachments if value), None)
    message: dict[str, Any] = {
        "role": str(role),
        "content": content,
        "has_attachments": bool(attachment),
    }
    speaker = raw.get("speaker")
    if speaker and str(speaker) != message["role"]:
        message["speaker"] = str(speaker)
    timestamp = raw.get("create_time", raw.get("timestamp", raw.get("created_at", raw.get("date"))))
    if timestamp is not None:
        message["create_time"] = _date(timestamp)
    return message


def _chatgpt_message(raw: dict[str, Any]) -> dict[str, Any] | None:
    message = raw.get("message")
    if not isinstance(message, dict):
        return None
    author = message.get("author") or {}
    if not isinstance(author, dict):
        author = {"role": author}
    role = author.get("role") or author.get("name") or "unknown"
    raw_content = message.get("content")
    parts = raw_content.get("parts", []) if isinstance(raw_content, dict) else raw_content
    content = _message_text(parts if parts is not None else "")
    attachment_values = []
    if isinstance(parts, list):
        attachment_values = [_attachment_label(part) for part in parts]
    elif isinstance(parts, dict):
        attachment_values = [_attachment_label(parts)]
    metadata = message.get("metadata")
    if isinstance(metadata, dict) and metadata.get("attachments"):
        attachment_values.append("文件")
    attachment = next((value for value in attachment_values if value), None)
    converted: dict[str, Any] = {
        "role": str(role),
        "content": content,
        "has_attachments": bool(attachment),
    }
    if author.get("name"):
        converted["speaker"] = str(author["name"])
    if message.get("create_time") is not None:
        converted["create_time"] = _date(message["create_time"])
    return converted


def _path_to(node_id: str, mapping: dict[str, Any]) -> list[str]:
    path: list[str] = []
    seen: set[str] = set()
    current: str | None = node_id
    while current in mapping and current not in seen:
        seen.add(current)
        path.append(current)
        parent = mapping[current].get("parent")
        current = str(parent) if parent is not None else None
    return list(reversed(path))


def _messages_for_path(path: list[str], mapping: dict[str, Any]) -> list[dict[str, Any]]:
    messages = []
    for node_id in path:
        node = mapping.get(node_id)
        converted = _chatgpt_message(node) if isinstance(node, dict) else None
        if converted is not None and (converted["content"].strip() or converted["has_attachments"]):
            messages.append(converted)
    return messages


def _chatgpt_conversation(raw: dict[str, Any], index: int) -> dict[str, Any]:
    mapping = raw.get("mapping")
    if not isinstance(mapping, dict):
        raise ValueError("ChatGPT conversation is missing its mapping")

    known_ids = {str(node_id) for node_id in mapping}
    leaf_ids = [
        str(node_id)
        for node_id, node in mapping.items()
        if not any(str(child) in known_ids for child in (node.get("children") or []))
    ]
    current_id = raw.get("current_node")
    if current_id is not None and str(current_id) in mapping:
        default_id = str(current_id)
    elif leaf_ids:
        default_id = leaf_ids[0]
    elif mapping:
        default_id = str(next(reversed(mapping)))
    else:
        default_id = ""

    choices: list[dict[str, Any]] = []
    seen_paths: set[tuple[str, ...]] = set()
    candidate_ids = [*leaf_ids]
    if default_id and default_id not in candidate_ids:
        candidate_ids.insert(0, default_id)
    for node_id in candidate_ids:
        path = _path_to(node_id, mapping)
        signature = tuple(path)
        if not path or signature in seen_paths:
            continue
        seen_paths.add(signature)
        choices.append({
            "id": node_id,
            "messages": _messages_for_path(path, mapping),
            "current": node_id == default_id,
        })

    default_path = _path_to(default_id, mapping) if default_id else []
    conversation: dict[str, Any] = {
        "id": str(raw.get("id") or f"conversation-{index}"),
        "title": str(raw.get("title") or "Untitled conversation"),
        "messages": _messages_for_path(default_path, mapping),
    }
    if len(choices) > 1:
        conversation["branches"] = choices
    return conversation


def _normalized_conversation(raw: dict[str, Any], index: int) -> dict[str, Any]:
    raw_messages = raw.get("messages")
    if not isinstance(raw_messages, list):
        raise ValueError("normalized conversation must have a messages array")
    conversation = {
        "id": str(raw.get("id") or f"conversation-{index}"),
        "title": str(raw.get("title") or "Untitled conversation"),
        "messages": [
            message for raw_message in raw_messages if isinstance(raw_message, dict)
            if (message := _normalized_message(raw_message))["content"].strip()
            or message["has_attachments"]
        ],
    }
    return conversation


def _records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("conversations"), list):
        value = value["conversations"]
    if isinstance(value, list):
        if not all(isinstance(item, dict) for item in value):
            raise ValueError("conversation export must contain JSON objects")
        return value
    if isinstance(value, dict):
        return [value]
    raise ValueError("conversation export must be a JSON object, array, or JSONL file")


def load_conversations(path: str | Path) -> list[dict[str, Any]]:
    """Read normalized JSONL or a ChatGPT ``conversations.json`` export.

    A ChatGPT record with several leaf paths includes every branch in its
    ``branches`` list and uses its ``current_node`` path for ``messages``.
    """
    source = Path(path)
    text = source.read_text(encoding="utf-8-sig")
    try:
        value = json.loads(text)
        records = _records(value)
    except json.JSONDecodeError:
        records = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid JSONL on line {line_number}: {error.msg}") from error
            if not isinstance(item, dict):
                raise ValueError(f"JSONL line {line_number} must contain a JSON object")
            records.append(item)

    conversations = []
    for index, record in enumerate(records, start=1):
        if isinstance(record.get("mapping"), dict):
            conversations.append(_chatgpt_conversation(record, index))
        else:
            conversations.append(_normalized_conversation(record, index))
    return conversations


__all__ = ["load_conversations"]
