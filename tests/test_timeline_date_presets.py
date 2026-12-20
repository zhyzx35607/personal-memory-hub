"""API coverage for recent capture-date timeline presets."""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_last_seven_days_uses_requested_timezone_and_inclusive_local_dates(
    tmp_path: Path,
) -> None:
    timezone_name = "Pacific/Kiritimati"
    local_timezone = ZoneInfo(timezone_name)
    today = datetime.now(local_timezone).date()
    store = MemoryStore(tmp_path / "timeline-presets.sqlite3")

    def add_for_day(day_offset: int, title: str) -> dict[str, object]:
        capture_day = today + timedelta(days=day_offset)
        created_at = datetime.combine(
            capture_day,
            time(hour=12),
            tzinfo=local_timezone,
        ).isoformat()
        return store.add(
            title,
            tags=["review"],
            people=["Ada Lovelace"],
            created_at=created_at,
        )

    first_day = add_for_day(-6, "First day in the review window")
    today_record = add_for_day(0, "Today in the review window")
    earlier_today = store.add(
        "Earlier today in the review window",
        tags=["review"],
        people=["Ada Lovelace"],
        created_at=datetime.combine(
            today,
            time(hour=8),
            tzinfo=local_timezone,
        ).isoformat(),
    )
    add_for_day(-7, "One day before the review window")
    add_for_day(1, "One day after the review window")

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        query = urlencode(
            {
                "range": "last-seven-days",
                "timezone": timezone_name,
                "tag": "review",
                "person": "Ada Lovelace",
            }
        )
        with urlopen(base + "/api/timeline?" + query) as response:
            timeline = json.load(response)

        assert timeline["basis"] == "capture"
        assert timeline["count"] == 3
        assert [group["date"] for group in timeline["groups"]] == [
            today.isoformat(),
            (today - timedelta(days=6)).isoformat(),
        ]
        assert [
            record["id"]
            for group in timeline["groups"]
            for record in group["results"]
        ] == [today_record["id"], earlier_today["id"], first_day["id"]]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_timeline_date_presets_reject_ambiguous_or_unsupported_options(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "timeline-presets-validation.sqlite3")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        invalid_queries = [
            {"range": "yesterday"},
            {"range": "today", "after": "2024-01-01"},
            {"range": "today", "basis": "occurrence"},
            {"range": "today", "timezone": "Mars/Olympus_Mons"},
        ]
        for parameters in invalid_queries:
            query = urlencode(parameters)
            try:
                urlopen(base + "/api/timeline?" + query)
            except HTTPError as error:
                assert error.code == 400
                assert json.load(error)["error"]
            else:
                raise AssertionError(f"Expected HTTP 400 for {parameters!r}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
