"""按时间范围汇总网页收藏和笔记。"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timezone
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
    *,
    include_all_types: bool = False,
) -> dict[str, object]:
    """读取指定日期范围内的记忆，可按类型及标签筛选。

    日期首尾均包含。标签采用“全部匹配”语义，与记忆搜索保持一致。
    默认只纳入网页收藏和笔记；设置 ``include_all_types=True`` 时会纳入所有记忆类型。
    设置 ``record_type`` 后可进一步限定其一。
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
    elif not include_all_types:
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

    tag_counts: dict[str, int] = {}
    people_by_key: dict[str, dict[str, object]] = {}
    for item in items:
        for tag in item.get("tags", []):
            name = str(tag).strip()
            if name:
                tag_counts[name.casefold()] = tag_counts.get(name.casefold(), 0) + 1
        for person in item.get("people", []):
            name = str(person).strip()
            if name:
                key = name.casefold()
                aggregate = people_by_key.setdefault(key, {"name": name, "count": 0})
                aggregate["count"] = int(aggregate["count"]) + 1

    tag_summary = [
        {"name": name, "count": count}
        for name, count in sorted(tag_counts.items(), key=lambda entry: (-entry[1], entry[0]))
    ]
    people_summary = sorted(
        people_by_key.values(),
        key=lambda entry: (-int(entry["count"]), str(entry["name"]).casefold()),
    )
    return {
        "after": start,
        "before": end,
        "record_type": selected_type or "all",
        "tags": selected_tags,
        "count": len(items),
        "items": items,
        "tag_summary": tag_summary,
        "people_summary": people_summary,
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
        lines.append(f"- 原记忆：[打开记忆详情](/records/{record.get('id')})")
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


def _ensure_report_tables(connection: sqlite3.Connection) -> None:
    """Create the compact report tables when weekly reports are first used."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS weekly_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            after_date TEXT NOT NULL,
            before_date TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (after_date, before_date)
        );
        CREATE TABLE IF NOT EXISTS weekly_report_entries (
            report_id INTEGER NOT NULL REFERENCES weekly_reports(id) ON DELETE CASCADE,
            memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            PRIMARY KEY (report_id, memory_id),
            UNIQUE (report_id, position)
        );
        """
    )


def _report_entry_ids(memory_ids: Iterable[int | str] | None) -> list[int]:
    if memory_ids is None:
        return []
    identifiers: list[int] = []
    for value in memory_ids:
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("周报记忆编号必须是正整数")
        try:
            identifier = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError("周报记忆编号必须是正整数") from error
        if identifier < 1:
            raise ValueError("周报记忆编号必须是正整数")
        if identifier not in identifiers:
            identifiers.append(identifier)
    return identifiers


def save_weekly_report(
    store: MemoryStore,
    after: str | date,
    before: str | date,
    content: str,
    memory_ids: Iterable[int | str] | None = (),
    title: str | None = None,
) -> dict[str, object]:
    """Save or replace one editable report for a date range and selected memories."""
    start, end = _parse_date(after, "起始"), _parse_date(before, "结束")
    if start > end:
        raise ValueError("起始日期不能晚于结束日期")
    if not isinstance(content, str):
        raise ValueError("周报内容必须是文本")
    cleaned_title = (title or f"个人知识周报（{start} 至 {end}）").strip()
    if not cleaned_title:
        raise ValueError("周报标题不能为空")
    identifiers = _report_entry_ids(memory_ids)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with store._connection() as connection:
        _ensure_report_tables(connection)
        valid_ids: set[int] = set()
        if identifiers:
            placeholders = ", ".join("?" for _ in identifiers)
            rows = connection.execute(
                "SELECT id FROM notes WHERE id IN (" + placeholders + ") "
                "AND substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) <= ?",
                (*identifiers, start, end),
            ).fetchall()
            valid_ids = {int(row["id"]) for row in rows}
            missing = [identifier for identifier in identifiers if identifier not in valid_ids]
            if missing:
                raise ValueError("所选记忆不存在或不在周报日期范围内：" + ", ".join(map(str, missing)))

        connection.execute(
            """INSERT INTO weekly_reports(after_date, before_date, title, content, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(after_date, before_date) DO UPDATE SET
                   title = excluded.title, content = excluded.content, updated_at = excluded.updated_at""",
            (start, end, cleaned_title, content, now, now),
        )
        report_row = connection.execute(
            "SELECT * FROM weekly_reports WHERE after_date = ? AND before_date = ?",
            (start, end),
        ).fetchone()
        report_id = int(report_row["id"])
        connection.execute("DELETE FROM weekly_report_entries WHERE report_id = ?", (report_id,))
        connection.executemany(
            "INSERT INTO weekly_report_entries(report_id, memory_id, position) VALUES (?, ?, ?)",
            [(report_id, identifier, position) for position, identifier in enumerate(identifiers)],
        )
        return _read_report_row(connection, report_row)


def _read_report_row(
    connection: sqlite3.Connection, report_row: sqlite3.Row
) -> dict[str, object]:
    memory_ids = [
        int(row["memory_id"])
        for row in connection.execute(
            "SELECT memory_id FROM weekly_report_entries WHERE report_id = ? ORDER BY position",
            (report_row["id"],),
        ).fetchall()
    ]
    entries: list[dict[str, object]] = []
    for memory_id in memory_ids:
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (memory_id,)).fetchone()
        if row is not None:
            entries.append(MemoryStore._note(row, connection))
    return {
        "id": int(report_row["id"]),
        "after": str(report_row["after_date"]),
        "before": str(report_row["before_date"]),
        "title": str(report_row["title"]),
        "content": str(report_row["content"]),
        "memory_ids": memory_ids,
        "entries": entries,
        "created_at": str(report_row["created_at"]),
        "updated_at": str(report_row["updated_at"]),
    }


def get_weekly_report(
    store: MemoryStore, after: str | date, before: str | date
) -> dict[str, object] | None:
    """Load the saved report for an exact date range, if one exists."""
    start, end = _parse_date(after, "起始"), _parse_date(before, "结束")
    if start > end:
        raise ValueError("起始日期不能晚于结束日期")
    with store._connection() as connection:
        _ensure_report_tables(connection)
        report_row = connection.execute(
            "SELECT * FROM weekly_reports WHERE after_date = ? AND before_date = ?",
            (start, end),
        ).fetchone()
        return _read_report_row(connection, report_row) if report_row is not None else None


build_digest = generate_weekly_digest

__all__ = [
    "build_digest",
    "generate_weekly_digest",
    "get_weekly_report",
    "render_markdown",
    "save_weekly_report",
]
