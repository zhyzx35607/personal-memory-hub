"""往年今日查询的精简日期与标签覆盖。"""

from __future__ import annotations

import json
from datetime import datetime
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from memory_hub.on_this_day import on_this_day_review
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_same_month_day_groups_capture_years_and_filters_all_selected_tags(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "on-this-day.sqlite3")
    match = store.add(
        "十年前的一次旅行", tags=["旅行", "照片"],
        created_at="2016-06-12T10:00:00+00:00",
    )
    store.add("另一年的照片", tags=["照片"], created_at="2020-06-12T10:00:00+00:00")
    store.add("日期相邻但不相同", tags=["旅行", "照片"], created_at="2021-06-13T10:00:00+00:00")

    result = on_this_day_review(store, "2026-06-12", tags=["旅行", "照片"])

    assert result["count"] == 1
    group = result["groups"][0]
    assert group["year"] == 2016
    assert group["items"][0]["id"] == match["id"]
    assert group["items"][0]["effective_date"] == "2016-06-12"


def test_seven_day_window_includes_cross_year_edges_and_excludes_eighth_day(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "on-this-week.sqlite3")
    start = store.add("窗口第一天", created_at="2019-12-27T09:00:00+00:00")
    end = store.add("窗口最后一天", created_at="2020-01-02T09:00:00+00:00")
    store.add("窗口外一天", created_at="2020-01-03T09:00:00+00:00")

    result = on_this_day_review(store, "2019-12-30", mode="week")
    records = [record for group in result["groups"] for record in group["items"]]

    assert result["count"] == 2
    assert {record["id"] for record in records} == {start["id"], end["id"]}
    assert {group["year"] for group in result["groups"]} == {2019, 2020}


def test_february_29_matches_leap_day_and_week_uses_february_28_in_common_year(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "on-this-leap-day.sqlite3")
    leap_day = store.add("闰日记录", created_at="2020-02-29T10:00:00+00:00")
    february_28 = store.add("非闰年二月末", created_at="2021-02-28T10:00:00+00:00")
    march_03 = store.add("七天范围边界", created_at="2021-03-03T10:00:00+00:00")
    store.add("七天范围之外", created_at="2021-03-04T10:00:00+00:00")

    exact = on_this_day_review(store, "2024-02-29")
    assert [record["id"] for group in exact["groups"] for record in group["items"]] == [
        leap_day["id"]
    ]

    week = on_this_day_review(store, "2024-02-29", mode="week")
    week_ids = {record["id"] for group in week["groups"] for record in group["items"]}
    assert week_ids == {leap_day["id"], february_28["id"], march_03["id"]}


def test_created_at_with_offset_is_compared_as_local_date(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "on-this-day-local-date.sqlite3")
    memory = store.add(
        "时区偏移后的本地日期", created_at="2020-06-12T00:30:00+14:00"
    )

    result = on_this_day_review(store, "2020-06-11")

    items = [item for group in result["groups"] for item in group["items"]]
    assert [item["id"] for item in items] == [memory["id"]]
    assert items[0]["effective_date"] == "2020-06-11"


def test_named_timezone_controls_review_date_and_rejects_invalid_zone(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "on-this-day-timezone.sqlite3")
    memory = store.add(
        "跨时区日期", created_at="2020-06-12T00:30:00+14:00"
    )

    local = on_this_day_review(
        store, "2020-06-12", timezone_name="Pacific/Kiritimati"
    )
    utc = on_this_day_review(store, "2020-06-12", timezone_name="UTC")

    assert [item["id"] for group in local["groups"] for item in group["items"]] == [
        memory["id"]
    ]
    assert utc["count"] == 0

    with pytest.raises(ValueError, match="IANA"):
        on_this_day_review(store, "2020-06-12", timezone_name="Mars/Olympus_Mons")


def test_missing_timezone_keeps_process_local_date_default(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "on-this-day-default-timezone.sqlite3")

    result = on_this_day_review(store)

    assert result["date"] == datetime.now().astimezone().date().isoformat()


@pytest.mark.parametrize("review_date", ["20200612", "2020-W24-5", "2020-6-12"])
def test_review_date_requires_canonical_iso_format(
    tmp_path: Path, review_date: str
) -> None:
    store = MemoryStore(tmp_path / "on-this-day-date-format.sqlite3")

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        on_this_day_review(store, review_date)


def test_on_this_day_api_and_record_api_return_complete_memory_content(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "on-this-day-api.sqlite3")
    content = "完整正文片段。" * 60
    memory = store.add(
        content,
        title="往年今日完整记录",
        tags=["回看"],
        created_at="2016-06-12T10:00:00+00:00",
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        query = urlencode(
            [("date", "2026-06-12"), ("mode", "day"), ("tag", "回看")]
        )
        with urlopen(base + "/api/on-this-day?" + query) as response:
            review = json.load(response)
        assert review["count"] == 1
        item = review["groups"][0]["items"][0]
        assert item["id"] == memory["id"]
        assert item["content"] == content
        assert len(item["content"]) > len(item["snippet"])

        with urlopen(base + f"/api/records/{memory['id']}") as response:
            record = json.load(response)
        assert record["content"] == content
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
