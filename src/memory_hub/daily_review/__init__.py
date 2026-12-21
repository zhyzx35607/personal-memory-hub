"""按日浏览记忆，并提供每日快速整理与周主题回顾。"""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from memory_hub.store import MemoryStore

_REVIEW_SECTION_KEYS = {"recent", "unorganized", "older"}


def _parse_date(value: str | date, name: str) -> date:
    try:
        return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name}日期必须使用 YYYY-MM-DD 格式") from error


def _with_record_href(item: dict[str, object]) -> dict[str, object]:
    return {**item, "record_href": f"/records/{item['id']}"}


def _review_day(value: str | date | None) -> date:
    if value is None:
        return datetime.now(timezone.utc).date()
    return _parse_date(value, "回顾")


def _ensure_review_table(store: MemoryStore) -> None:
    with store._connection() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS daily_review_entries (
                   note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                   review_date TEXT NOT NULL,
                   note TEXT NOT NULL DEFAULT '',
                   reviewed_at TEXT,
                   section_key TEXT,
                   PRIMARY KEY (note_id, review_date)
               )"""
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(daily_review_entries)")}
        if "section_key" not in columns:
            connection.execute("ALTER TABLE daily_review_entries ADD COLUMN section_key TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS daily_review_entries_date "
            "ON daily_review_entries(review_date, reviewed_at)"
        )


def _section_items(
    store: MemoryStore, where: str, parameters: tuple[object, ...], order_by: str, limit: int
) -> list[dict[str, object]]:
    if limit <= 0:
        return []
    with store._connection() as connection:
        rows = connection.execute(
            f"SELECT notes.* FROM notes WHERE {where} ORDER BY {order_by} LIMIT ?",
            (*parameters, limit),
        ).fetchall()
        return [_with_record_href(store._note(row, connection)) for row in rows]


def get_today_review(
    store: MemoryStore,
    day: str | date | None = None,
    *,
    recent_limit: int = 5,
    unorganized_limit: int = 5,
    old_limit: int = 3,
) -> dict[str, object]:
    """Build a compact daily review from recent, neglected, and older memories.

    Recent memories are those captured in the last seven calendar days. An older
    memory is unorganized when it has no tags or has not been updated for at
    least thirty days. The rediscovery sample contains older, tagged memories
    updated within the last thirty days. A day-specific seed keeps the sample
    stable while the page is refreshed.
    """
    if min(recent_limit, unorganized_limit, old_limit) < 0:
        raise ValueError("回顾条数不能小于零")
    selected_day = _review_day(day)
    day_text = selected_day.isoformat()
    recent_start = (selected_day - timedelta(days=6)).isoformat()
    recent_end = (selected_day + timedelta(days=1)).isoformat()
    stale_before = (selected_day - timedelta(days=30)).isoformat()
    _ensure_review_table(store)

    recent = _section_items(
        store,
        "substr(notes.created_at, 1, 10) >= ? AND substr(notes.created_at, 1, 10) < ? "
        "AND notes.record_type <> 'inbox'",
        (recent_start, recent_end),
        "notes.created_at DESC, notes.id DESC",
        recent_limit,
    )
    unorganized = _section_items(
        store,
        "substr(notes.created_at, 1, 10) < ? AND notes.record_type <> 'inbox' "
        "AND (NOT EXISTS (SELECT 1 FROM note_tags WHERE note_tags.note_id = notes.id) "
        "OR substr(notes.updated_at, 1, 10) <= ?)",
        ((selected_day - timedelta(days=6)).isoformat(), stale_before),
        "notes.updated_at ASC, notes.created_at ASC, notes.id ASC",
        unorganized_limit,
    )
    with store._connection() as connection:
        old_rows = connection.execute(
            "SELECT notes.* FROM notes WHERE substr(notes.created_at, 1, 10) < ? "
            "AND notes.record_type <> 'inbox' "
            "AND EXISTS (SELECT 1 FROM note_tags WHERE note_tags.note_id = notes.id) "
            "AND substr(notes.updated_at, 1, 10) > ? ORDER BY notes.id",
            ((selected_day - timedelta(days=6)).isoformat(), stale_before),
        ).fetchall()
        old_candidates = [_with_record_href(store._note(row, connection)) for row in old_rows]
    random.Random(day_text).shuffle(old_candidates)
    older = old_candidates[:old_limit]

    sections = [
        {"key": "recent", "label": "最近新增", "count": len(recent), "items": recent},
        {
            "key": "unorganized",
            "label": "久未整理",
            "count": len(unorganized),
            "items": unorganized,
        },
        {"key": "older", "label": "重新发现", "count": len(older), "items": older},
    ]
    sections_by_key = {str(section["key"]): section for section in sections}
    items_by_id: dict[int, dict[str, object]] = {}
    locations_by_id: dict[int, str] = {}
    for section in sections:
        section_key = str(section["key"])
        for item in section["items"]:
            note_id = int(item["id"])
            item["review_section"] = section_key
            items_by_id[note_id] = item
            locations_by_id[note_id] = section_key

    with store._connection() as connection:
        state_rows = connection.execute(
            "SELECT entries.note_id, entries.note AS review_note, entries.reviewed_at, "
            "entries.section_key, notes.* FROM daily_review_entries AS entries "
            "JOIN notes ON notes.id = entries.note_id "
            "WHERE entries.review_date = ? ORDER BY entries.note_id",
            (day_text,),
        ).fetchall()
        states = {int(row["note_id"]): row for row in state_rows}

        for state in state_rows:
            note_id = int(state["note_id"])
            section_key = state["section_key"]
            if section_key not in _REVIEW_SECTION_KEYS:
                continue

            previous_section = locations_by_id.get(note_id)
            if previous_section == section_key:
                item = items_by_id[note_id]
            else:
                if previous_section is not None:
                    previous_items = sections_by_key[previous_section]["items"]
                    previous_items[:] = [
                        existing for existing in previous_items if int(existing["id"]) != note_id
                    ]
                item = items_by_id.get(note_id)
                if item is None:
                    item = _with_record_href(store._note(state, connection))
                    items_by_id[note_id] = item
                target_items = sections_by_key[str(section_key)]["items"]
                if all(int(existing["id"]) != note_id for existing in target_items):
                    target_items.append(item)
                locations_by_id[note_id] = str(section_key)
            item["review_section"] = str(section_key)

    completed_count = 0
    for section in sections:
        section_key = str(section["key"])
        section["count"] = len(section["items"])
        for item in section["items"]:
            state = states.get(int(item["id"]))
            item["review_note"] = str(state["review_note"]) if state else ""
            item["reviewed"] = bool(state and state["reviewed_at"] is not None)
            item["reviewed_at"] = state["reviewed_at"] if state else None
            item.setdefault("review_section", section_key)
            if item["reviewed"]:
                completed_count += 1

    total_count = sum(int(section["count"]) for section in sections)
    return {
        "date": day_text,
        "completed_count": completed_count,
        "total_count": total_count,
        "sections": sections,
    }


def update_today_review(
    store: MemoryStore,
    note_id: int | str,
    *,
    day: str | date | None = None,
    tags: Iterable[str] | str | None = None,
    note: str | None = None,
    reviewed: bool | None = None,
    section_key: str | None = None,
) -> dict[str, object] | None:
    """Save a memory's global tags and its note/review state for one day."""
    try:
        identifier = int(note_id)
    except (TypeError, ValueError):
        return None
    if identifier < 1:
        return None
    if note is not None and not isinstance(note, str):
        raise ValueError("回顾备注必须是文本")
    if reviewed is not None and not isinstance(reviewed, bool):
        raise ValueError("已回顾状态必须是布尔值")
    if section_key is not None and section_key not in _REVIEW_SECTION_KEYS:
        raise ValueError("回顾分组无效")

    selected_day = _review_day(day).isoformat()
    _ensure_review_table(store)
    with store._connection() as connection:
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
        state = connection.execute(
            "SELECT note, reviewed_at, section_key FROM daily_review_entries "
            "WHERE note_id = ? AND review_date = ?",
            (identifier, selected_day),
        ).fetchone()
    if row is None:
        return None

    resolved_section_key = section_key or (str(state["section_key"]) if state and state["section_key"] else None)
    if resolved_section_key is None:
        review = get_today_review(store, selected_day)
        for section in review["sections"]:
            if any(int(item["id"]) == identifier for item in section["items"]):
                resolved_section_key = str(section["key"])
                break

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with store._connection() as connection:
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            return None
        if tags is not None:
            store._save_tags(connection, identifier, tags)
            connection.execute(
                "UPDATE notes SET updated_at = ? WHERE id = ?", (now, identifier)
            )

        saved_note = note.strip() if note is not None else (str(state["note"]) if state else "")
        if reviewed is True:
            reviewed_at: str | None = now
        elif reviewed is False:
            reviewed_at = None
        else:
            reviewed_at = state["reviewed_at"] if state else None
        if note is not None or reviewed is not None or resolved_section_key is not None:
            connection.execute(
                """INSERT INTO daily_review_entries(
                       note_id, review_date, note, reviewed_at, section_key
                   ) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(note_id, review_date) DO UPDATE SET
                       note = excluded.note,
                       reviewed_at = excluded.reviewed_at,
                       section_key = coalesce(
                           excluded.section_key, daily_review_entries.section_key
                       )""",
                (identifier, selected_day, saved_note, reviewed_at, resolved_section_key),
            )
        saved_row = connection.execute("SELECT * FROM notes WHERE id = ?", (identifier,)).fetchone()
        item = _with_record_href(store._note(saved_row, connection))
        item["review_note"] = saved_note
        item["reviewed"] = reviewed_at is not None
        item["reviewed_at"] = reviewed_at
        item["review_section"] = resolved_section_key
        return item


def get_daily_review(
    store: MemoryStore,
    day: str | date,
    query: str = "",
    limit: int = 500,
) -> dict[str, object]:
    """读取某天的记忆，可按标题、内容或元数据搜索。"""
    selected_day = _parse_date(day, "回顾").isoformat()
    items = store.search(query, after=selected_day, before=selected_day, limit=limit)
    if not query.strip():
        items.sort(key=lambda item: (str(item.get("created_at") or ""), int(item["id"])))
    records = [_with_record_href(item) for item in items]
    return {"date": selected_day, "query": query, "count": len(records), "items": records}


def generate_weekly_review(
    store: MemoryStore,
    after: str | date,
    before: str | date,
) -> dict[str, object]:
    """读取含首尾日期的完整周回顾，并按标签或项目分组。"""
    start = _parse_date(after, "起始")
    end = _parse_date(before, "结束")
    if start > end:
        raise ValueError("起始日期不能晚于结束日期")

    with store._connection() as connection:
        rows = connection.execute(
            "SELECT notes.* FROM notes "
            "WHERE substr(notes.created_at, 1, 10) >= ? "
            "AND substr(notes.created_at, 1, 10) <= ? "
            "ORDER BY notes.created_at ASC, notes.id ASC",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        items = [_with_record_href(store._note(row, connection)) for row in rows]

    grouped: dict[str, list[dict[str, object]]] = {}
    for item in items:
        tags = [str(tag) for tag in item.get("tags", []) if str(tag).strip()]
        themes = tags or ([f"项目：{item['project']}"] if item.get("project") else ["未分类"])
        for theme in themes:
            grouped.setdefault(theme, []).append(item)

    groups = [
        {"theme": theme, "count": len(records), "items": records}
        for theme, records in sorted(grouped.items(), key=lambda group: group[0].casefold())
    ]
    return {
        "after": start.isoformat(),
        "before": end.isoformat(),
        "count": len(items),
        "groups": groups,
        "items": items,
    }


def daily_entries(
    store: MemoryStore,
    day: str | date,
    query: str = "",
) -> dict[str, object]:
    """兼容网页入口的按日记忆查询函数。"""
    return get_daily_review(store, day, query)


def weekly_review(store: MemoryStore, week_start: str | date) -> dict[str, object]:
    """以传入日期为起点，生成连续七天的周回顾。"""
    start = _parse_date(week_start, "周起始")
    return generate_weekly_review(store, start, start + timedelta(days=6))


def render_weekly_review_markdown(review: dict[str, object]) -> str:
    """将周回顾渲染为保留原记忆正文的 Markdown 文档。"""
    after = str(review.get("after") or "")
    before = str(review.get("before") or "")
    count = int(review.get("count", 0))
    lines = [
        "# 每周记忆回顾",
        "",
        f"回顾日期：{after} 至 {before}（含首尾）",
        f"共 {count} 条记忆",
    ]

    for group in review.get("groups", []):
        theme = str(group.get("theme") or "未分类")
        group_count = int(group.get("count", 0))
        lines.extend(["", f"## {theme} · {group_count}"])
        for record in group.get("items", []):
            identifier = record.get("id")
            title = str(record.get("title") or f"记忆 #{identifier}")
            created_at = record.get("created_at")
            created_text = str(created_at) if created_at not in (None, "") else "（未知）"
            tags = record.get("tags") or []
            if isinstance(tags, str):
                tags = [tags]
            tag_text = "、".join(str(tag) for tag in tags if str(tag)) or "（无标签）"

            lines.extend(
                [
                    "",
                    f"### {title}",
                    f"- **ID：** {identifier}",
                    f"- **原记忆：** [打开原记忆详情](/records/{identifier})",
                    f"- **记录时间：** {created_text}",
                    f"- **标签：** {tag_text}",
                ]
            )
            for field, label in (
                ("source_url", "来源网址"),
                ("source_file", "来源文件"),
                ("source_conversation_id", "来源对话"),
                ("source_conversation_branch", "来源对话分支"),
            ):
                value = record.get(field)
                if value not in (None, ""):
                    lines.append(f"- **{label}：** {value}")

            content = record.get("content")
            if content is None:
                content = ""
            lines.extend(["", "正文：", "", str(content)])

    if count == 0:
        lines.extend(["", "本周没有找到匹配的记忆。"])

    markdown = "\n".join(lines)
    return markdown if markdown.endswith("\n") else f"{markdown}\n"


__all__ = [
    "daily_entries",
    "generate_weekly_review",
    "get_daily_review",
    "get_today_review",
    "render_weekly_review_markdown",
    "update_today_review",
    "weekly_review",
]
