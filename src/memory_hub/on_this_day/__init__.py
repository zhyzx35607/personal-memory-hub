"""按记录日期重新发现往年记忆。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from memory_hub.store import MemoryStore


def _review_timezone(timezone_name: str | None) -> ZoneInfo | None:
    if timezone_name is None:
        return None
    try:
        return ZoneInfo(timezone_name)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("时区必须是有效的 IANA 时区名称") from error


def _review_date(value: date | str | None, timezone: ZoneInfo | None) -> date:
    if value is None:
        now = datetime.now(timezone) if timezone else datetime.now().astimezone()
        return now.date()
    if isinstance(value, datetime):
        if value.tzinfo:
            return value.astimezone(timezone).date() if timezone else value.astimezone().date()
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("回顾日期必须是 YYYY-MM-DD 格式") from error


def _selected_tags(tags: Iterable[str] | str | None) -> list[str]:
    if tags is None:
        return []
    values = [tags] if isinstance(tags, str) else tags
    return sorted({str(tag).strip().casefold() for tag in values if str(tag).strip()})


def _annual_days(selected_date: date, mode: str) -> set[str]:
    # 以闰年作为共同参考，让 2 月 29 日可以参与七天窗口；普通年份里
    # 不存在的那一天自然不会匹配任何记录。
    center = date(2000, selected_date.month, selected_date.day)
    radius = 3 if mode == "week" else 0
    return {
        (center + timedelta(days=offset)).strftime("%m-%d")
        for offset in range(-radius, radius + 1)
    }


def on_this_day_review(
    store: MemoryStore,
    review_date: date | str | None = None,
    *,
    mode: str = "day",
    tags: Iterable[str] | str | None = None,
    timezone_name: str | None = None,
) -> dict[str, object]:
    """Return matching memories grouped by capture year.

    ``created_at`` is converted to ``timezone_name`` when supplied, or the
    process's local timezone otherwise, before matching.
    ``day`` compares the local month and day across every year. ``week`` compares
    the seven inclusive, recurring calendar dates centered on the selected date,
    including dates that cross a calendar-year boundary. February 29 uses a leap
    reference year, so non-leap years simply have no February 29 match. The
    selected date defaults to the process's local date.
    """
    timezone = _review_timezone(timezone_name)
    selected_date = _review_date(review_date, timezone)
    normalized_mode = mode.strip().casefold()
    if normalized_mode not in {"day", "week"}:
        raise ValueError("回顾范围必须是 day（往年今日）或 week（相邻七天）")
    selected_tags = _selected_tags(tags)
    annual_days = _annual_days(selected_date, normalized_mode)
    # Timestamps can carry UTC or another explicit offset. Search a small buffer
    # around the recurring days in SQL, then apply the exact local-date match.
    candidate_days: set[str] = set()
    for month_day in annual_days:
        month, day = (int(part) for part in month_day.split("-"))
        candidate = date(2000, month, day)
        candidate_days.update(
            (candidate + timedelta(days=offset)).strftime("%m-%d")
            for offset in range(-2, 3)
        )

    conditions: list[str] = []
    parameters: list[object] = []
    with store._connection() as connection:
        placeholders = ", ".join("?" for _ in candidate_days)
        conditions.append(f"substr(notes.created_at, 6, 5) IN ({placeholders})")
        parameters.extend(sorted(candidate_days))

        if selected_tags:
            placeholders = ", ".join("?" for _ in selected_tags)
            conditions.append(
                "notes.id IN (SELECT note_tags.note_id FROM note_tags "
                "JOIN tags ON tags.id = note_tags.tag_id "
                f"WHERE tags.name IN ({placeholders}) GROUP BY note_tags.note_id "
                "HAVING count(DISTINCT tags.name) = ?)"
            )
            parameters.extend((*selected_tags, len(selected_tags)))

        where = " AND ".join(conditions)
        rows = connection.execute(
            f"SELECT notes.* FROM notes WHERE {where} "
            "ORDER BY notes.created_at DESC, notes.id DESC",
            parameters,
        ).fetchall()
        records = [store._note(row, connection) for row in rows]

    grouped: dict[int, list[dict[str, object]]] = {}
    for record in records:
        created_at = str(record["created_at"])
        timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if timestamp.tzinfo:
            local_date = (
                timestamp.astimezone(timezone).date()
                if timezone
                else timestamp.astimezone().date()
            )
        else:
            local_date = timestamp.date()
        if local_date.strftime("%m-%d") not in annual_days:
            continue
        content = str(record["content"] or "").strip()
        snippet = content[:180] + ("…" if len(content) > 180 else "")
        year = local_date.year
        item = {
            "id": record["id"],
            "title": record["title"],
            "content": record["content"],
            "snippet": snippet,
            "tags": record["tags"],
            "created_at": record["created_at"],
            "effective_date": local_date.isoformat(),
            "source_url": record["source_url"],
            "record_type": record["record_type"],
        }
        grouped.setdefault(year, []).append(item)

    return {
        "date": selected_date.isoformat(),
        "mode": normalized_mode,
        "count": sum(len(items) for items in grouped.values()),
        "groups": [
            {"year": year, "items": items}
            for year, items in sorted(grouped.items(), reverse=True)
        ],
    }


__all__ = ["on_this_day_review"]
