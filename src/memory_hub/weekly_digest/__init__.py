"""按时间范围汇总网页收藏和笔记。"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Iterable
from urllib.parse import quote

from memory_hub.store import MemoryStore

_DIGEST_TYPES = {"bookmark", "note"}
_TYPE_LABELS = {"bookmark": "网页收藏", "note": "笔记"}


def _parse_date(value: str | date, name: str) -> str:
    try:
        parsed = value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name}日期必须使用 YYYY-MM-DD 格式") from error
    return parsed.isoformat()


def _clean_tags(tags: Iterable[str] | str | None) -> list[str]:
    if tags is None:
        return []
    values = [tags] if isinstance(tags, str) else tags
    return sorted({str(tag).strip().casefold() for tag in values if str(tag).strip()})


def generate_weekly_digest(
    store: MemoryStore,
    after: str | date,
    before: str | date,
    record_type: str | None = "all",
    tags: Iterable[str] | str | None = (),
) -> dict[str, object]:
    """读取指定日期范围内的网页收藏和笔记，可按类型及标签筛选。

    日期首尾均包含。标签采用“全部匹配”语义，与记忆搜索保持一致。
    默认只纳入网页收藏和笔记；设置 ``record_type`` 后可进一步限定其一。
    """
    start, end = _parse_date(after, "起始"), _parse_date(before, "结束")
    if start > end:
        raise ValueError("起始日期不能晚于结束日期")
    requested_type = record_type.strip().casefold() if record_type else "all"
    selected_type = None if requested_type == "all" else requested_type
    if selected_type is not None and selected_type not in _DIGEST_TYPES:
        raise ValueError("类型必须是 bookmark（网页收藏）或 note（笔记）")
    selected_tags = _clean_tags(tags)

    conditions = ["substr(notes.created_at, 1, 10) >= ?", "substr(notes.created_at, 1, 10) <= ?"]
    parameters: list[object] = [start, end]
    if selected_type:
        conditions.append("notes.record_type = ?")
        parameters.append(selected_type)
    else:
        conditions.append("notes.record_type IN ('bookmark', 'note')")
    if selected_tags:
        placeholders = ", ".join("?" for _ in selected_tags)
        conditions.append(
            "notes.id IN (SELECT note_tags.note_id FROM note_tags "
            "JOIN tags ON tags.id = note_tags.tag_id "
            f"WHERE tags.name IN ({placeholders}) GROUP BY note_tags.note_id "
            "HAVING count(DISTINCT tags.name) = ?)"
        )
        parameters.extend(selected_tags)
        parameters.append(len(selected_tags))

    # MemoryStore.search intentionally caps search results at 500. A digest is a
    # complete export, so query its backing table directly and reuse the store's
    # serializer to retain canonical tags and legacy bookmark metadata.
    with store._connection() as connection:
        rows = connection.execute(
            "SELECT notes.* FROM notes WHERE " + " AND ".join(conditions) +
            " ORDER BY notes.created_at ASC, notes.id ASC",
            parameters,
        ).fetchall()
        items = [store._note(row, connection) for row in rows]

    return {
        "after": start,
        "before": end,
        "record_type": selected_type or "all",
        "tags": selected_tags,
        "count": len(items),
        "items": items,
    }


def _escape_heading(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", value)


def _source_link(url: str) -> str:
    # Angle-bracket destinations handle common URL parentheses; quote whitespace
    # and angle brackets so one unusual URL cannot break the exported link.
    destination = quote(url, safe=":/?#[]@!$&'()*+,;=%-._~")
    destination = destination.replace("<", "%3C").replace(">", "%3E")
    return f"[打开原始链接](<{destination}>)"


def render_markdown(digest: dict[str, object]) -> str:
    """将 ``generate_weekly_digest`` 的结果渲染为可分享的 Markdown。"""
    after = str(digest["after"])
    before = str(digest["before"])
    items = list(digest.get("items", []))
    lines = [f"# 个人知识周报（{after} 至 {before}）", "", f"共 {len(items)} 条记忆。", ""]
    if not items:
        lines.extend(["此日期范围内没有符合条件的网页收藏或笔记。", ""])
        return "\n".join(lines)

    for item in items:
        record = item  # generated items are serialized MemoryStore records
        kind = str(record.get("record_type") or "note")
        title = str(record.get("title") or "未命名记忆")
        lines.extend([f"## {_escape_heading(title)}", ""])
        lines.append(f"- 日期：{str(record.get('created_at') or '')[:10]}")
        lines.append(f"- 类型：{_TYPE_LABELS.get(kind, kind)}")
        record_tags = [str(tag) for tag in record.get("tags", [])]
        if record_tags:
            lines.append(f"- 标签：{', '.join(record_tags)}")
        if url := str(record.get("source_url") or "").strip():
            lines.append(f"- 来源：{_source_link(url)}")

        note = (
            str(record.get("bookmark_note") or "").strip()
            if kind == "bookmark"
            else str(record.get("content") or "").strip()
        )
        if note:
            lines.extend(["", "个人备注：", "", note])
        lines.append("")
    return "\n".join(lines)


build_digest = generate_weekly_digest

__all__ = ["build_digest", "generate_weekly_digest", "render_markdown"]
