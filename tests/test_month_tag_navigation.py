"""Integration coverage for month navigation with combined timeline filters."""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _timeline_and_export(base: str, filters: dict[str, str]) -> tuple[dict, list]:
    query = urlencode(filters)
    with urlopen(base + "/api/timeline?" + query) as response:
        timeline = json.load(response)
    with urlopen(base + "/api/export?format=json&" + query) as response:
        exported = json.load(response)
    return timeline, exported


def test_month_navigation_combines_chinese_query_tag_and_date_boundaries(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "month-tag-navigation.sqlite3")
    first_day = store.add(
        "人工智能 一月末研讨会补记",
        tags=["研究"],
        created_at="2024-02-01T00:00:00+00:00",
    )
    store.set_occurrence_date(first_day["id"], "2024-01-31")
    last_day = store.add(
        "人工智能 三月初研讨会预告",
        tags=["研究"],
        created_at="2024-02-29T23:59:59+00:00",
    )
    store.set_occurrence_date(last_day["id"], "2024-03-01")
    first_event = store.add(
        "人工智能 二月初研讨会预告",
        tags=["研究"],
        created_at="2024-01-31T23:59:59+00:00",
    )
    store.set_occurrence_date(first_event["id"], "2024-02-01")
    last_event = store.add(
        "人工智能 二月末研讨会补记",
        tags=["研究"],
        created_at="2024-03-01T00:00:00+00:00",
    )
    store.set_occurrence_date(last_event["id"], "2024-02-29")
    store.add(
        "旅行 月中记录",
        tags=["研究"],
        created_at="2024-02-15T12:00:00+00:00",
    )
    store.add(
        "人工智能 月中阅读记录",
        tags=["阅读"],
        created_at="2024-02-16T12:00:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/timeline?month=2024-02") as response:
            page = response.read().decode("utf-8")
        assert 'id="timeline-month"' in page
        assert "monthField.value = initialParameters.get('month') || '';" in page
        assert "form.elements.after.value = `${monthField.value}-01`;" in page
        assert "new Date(year, month, 0).getDate()" in page

        filters = {
            "q": "人工智能",
            "tag": "研究",
            "after": "2024-02-01",
            "before": "2024-02-29",
        }
        timeline, exported = _timeline_and_export(base, filters)
        timeline_ids = [
            record["id"]
            for group in timeline["groups"]
            for record in group["results"]
        ]
        assert timeline["basis"] == "capture"
        assert timeline["count"] == 2
        assert timeline_ids == [first_day["id"], last_day["id"]]
        assert {record["id"] for record in exported} == set(timeline_ids)

        event_filters = {**filters, "basis": "occurrence"}
        events, event_export = _timeline_and_export(base, event_filters)
        event_ids = [
            record["id"]
            for group in events["groups"]
            for record in group["results"]
        ]
        assert events["basis"] == "occurrence"
        assert [group["date"] for group in events["groups"]] == ["2024-02-01", "2024-02-29"]
        assert event_ids == [first_event["id"], last_event["id"]]
        assert sorted(record["id"] for record in event_export) == sorted(event_ids)

        empty, empty_export = _timeline_and_export(base, {**event_filters, "tag": "未匹配"})
        assert empty["count"] == 0
        assert empty["groups"] == []
        assert empty_export == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
