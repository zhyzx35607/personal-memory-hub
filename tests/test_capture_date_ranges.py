"""Capture-date range filtering and grouping across time zones."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from memory_hub.on_this_day import on_this_day_review
from memory_hub.store import MemoryStore


def test_search_date_range_uses_timezone_and_inclusive_bounds(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "search-date-range.sqlite3")
    outside_before = store.add(
        "Captured before the range",
        created_at="2023-12-30T23:59:00+00:00",
    )
    first_boundary = store.add(
        "Offset timestamp whose UTC date is the lower bound",
        created_at="2024-01-01T00:30:00+14:00",
    )
    second_boundary = store.add(
        "Offset timestamp on the upper bound",
        created_at="2024-01-01T00:30:00-10:00",
    )
    outside_after = store.add(
        "Captured after the range",
        created_at="2024-01-02T00:00:00+00:00",
    )

    matches = store.search(
        after="2023-12-31",
        before="2024-01-01",
        timezone_name="UTC",
    )

    matched_ids = {result["id"] for result in matches}
    assert matched_ids == {first_boundary["id"], second_boundary["id"]}
    assert outside_before["id"] not in matched_ids
    assert outside_after["id"] not in matched_ids


def test_timeline_uses_local_capture_dates_and_stable_tie_order(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "timeline-timezone.sqlite3")
    early_id = store.add(
        "First memory captured at the same instant",
        created_at="2024-01-01T00:30:00-08:00",
    )
    late_id = store.add(
        "Second memory captured at the same instant",
        created_at="2024-01-01T00:30:00-08:00",
    )
    later_local_day = store.add(
        "Captured later on the same local day",
        created_at="2024-01-01T01:30:00-08:00",
    )
    prior_local_day = store.add(
        "Captured on the prior local date",
        created_at="2024-01-01T07:30:00+00:00",
    )

    timeline = store.timeline(
        after="2023-12-31",
        before="2024-01-01",
        timezone_name="America/Los_Angeles",
    )

    groups = timeline["groups"]
    assert [group["date"] for group in groups] == ["2023-12-31", "2024-01-01"]
    assert [result["id"] for result in groups[0]["results"]] == [prior_local_day["id"]]
    assert [result["id"] for result in groups[1]["results"]] == [
        early_id["id"], late_id["id"], later_local_day["id"]
    ]
    assert all(
        result["effective_date"] == group["date"]
        for group in groups
        for result in group["results"]
    )


def test_naive_capture_dates_are_local_before_named_timezone_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not hasattr(time, "tzset"):
        pytest.skip("changing the process timezone requires time.tzset")

    previous_timezone = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        store = MemoryStore(tmp_path / "naive-capture-date.sqlite3")
        memory = store.add(
            "Naive timestamp interpreted in process-local time",
            created_at="2020-06-12T00:30:00",
        )

        search = store.search(
            after="2020-06-11",
            before="2020-06-11",
            timezone_name="America/Los_Angeles",
        )
        timeline = store.timeline(
            after="2020-06-11",
            before="2020-06-11",
            timezone_name="America/Los_Angeles",
        )
        annual_review = on_this_day_review(
            store,
            "2020-06-11",
            timezone_name="America/Los_Angeles",
        )

        assert [result["id"] for result in search] == [memory["id"]]
        assert timeline["groups"][0]["date"] == "2020-06-11"
        assert annual_review["groups"][0]["items"][0]["id"] == memory["id"]
        assert annual_review["groups"][0]["items"][0]["effective_date"] == "2020-06-11"
    finally:
        if previous_timezone is None:
            monkeypatch.delenv("TZ", raising=False)
        else:
            monkeypatch.setenv("TZ", previous_timezone)
        time.tzset()


def test_on_this_day_accepts_compact_and_iso_week_capture_dates(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "alternate-capture-date-formats.sqlite3")
    compact = store.add(
        "Compact ISO timestamp",
        created_at="20200612T00:30:00+00:00",
    )
    week_date = store.add(
        "ISO week-date timestamp",
        created_at="2020-W24-5T00:30:00+00:00",
    )

    result = on_this_day_review(store, "2020-06-12", timezone_name="UTC")
    items = [item for group in result["groups"] for item in group["items"]]

    assert {item["id"] for item in items} == {compact["id"], week_date["id"]}
    assert {item["effective_date"] for item in items} == {"2020-06-12"}
