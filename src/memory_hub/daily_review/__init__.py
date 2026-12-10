"""按日浏览记忆并按标签主题汇总一周内容。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from memory_hub.store import MemoryStore


def _parse_date(value: str | date, name: str) -> date:
    try:
        return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name}日期必须使用 YYYY-MM-DD 格式") from error


def _with_record_href(item: dict[str, object]) -> dict[str, object]:
    return {**item, "record_href": f"/records/{item['id']}"}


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


__all__ = [
    "daily_entries",
    "generate_weekly_review",
    "get_daily_review",
    "weekly_review",
]
