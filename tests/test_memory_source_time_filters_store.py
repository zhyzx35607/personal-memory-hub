"""Checks combined source, tag, capture-date, and keyword search filters."""

from memory_hub.store import MemoryStore


def test_search_combines_source_tag_keyword_and_inclusive_capture_dates(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-time-filters.sqlite3")
    start = store.add(
        "Cobalt planning notes at the start boundary.",
        tags=["planning"],
        source_url="https://example.test/reports/alpha",
        created_at="2025-05-10T00:00:00+00:00",
    )
    middle = store.add(
        "Cobalt planning notes from the source file.",
        tags=["planning"],
        source_file="reports/alpha.jsonl",
        created_at="2025-05-11T12:00:00+00:00",
    )
    end = store.add(
        "Cobalt planning notes at the end boundary.",
        tags=["planning"],
        source_conversation_id="conversation:reports/alpha",
        created_at="2025-05-12T23:59:59+00:00",
    )
    store.add(
        "Cobalt planning notes before the requested range.",
        tags=["planning"],
        source_url="https://example.test/reports/alpha",
        created_at="2025-05-09T23:59:59+00:00",
    )
    store.add(
        "Cobalt planning notes after the requested range.",
        tags=["planning"],
        source_url="https://example.test/reports/alpha",
        created_at="2025-05-13T00:00:00+00:00",
    )
    store.add(
        "Cobalt planning notes from another source.",
        tags=["planning"],
        source_url="https://example.test/reports/beta",
        created_at="2025-05-11T12:00:00+00:00",
    )
    store.add(
        "Unrelated source record in the requested date range.",
        tags=["planning"],
        source_url="https://example.test/reports/alpha",
        created_at="2025-05-11T12:00:00+00:00",
    )
    store.add(
        "Cobalt planning notes with a different tag.",
        tags=["other"],
        source_url="https://example.test/reports/alpha",
        created_at="2025-05-11T12:00:00+00:00",
    )

    results = store.search(
        "cobalt",
        tags=["planning"],
        source="reports/alpha",
        after="2025-05-10",
        before="2025-05-12",
        timezone_name="UTC",
    )

    assert {int(result["id"]) for result in results} == {
        int(start["id"]),
        int(middle["id"]),
        int(end["id"]),
    }
