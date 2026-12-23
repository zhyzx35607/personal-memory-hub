from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _start_server(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def test_timeline_api_combines_filters_inclusively_and_returns_source_fields(
    tmp_path,
) -> None:
    store = MemoryStore(tmp_path / "timeline-filters.sqlite3")
    lower_boundary = store.add(
        "timelinefiltertoken lower-bound record",
        tags=["review", "planning"],
        people=["Ada Lovelace"],
        source_url="https://example.test/timeline-source-token/lower",
        created_at="2025-06-01T00:00:00+00:00",
    )
    upper_boundary = store.add(
        "timelinefiltertoken upper-bound record",
        tags=["review", "planning"],
        people=["Ada Lovelace"],
        source_file="meetings/timeline-source-token.md",
        created_at="2025-06-03T23:59:59+00:00",
    )
    store.add(
        "timelinefiltertoken missing-tag record",
        tags=["review"],
        people=["Ada Lovelace"],
        source_url="https://example.test/timeline-source-token/missing-tag",
        created_at="2025-06-02T12:00:00+00:00",
    )
    store.add(
        "timelinefiltertoken wrong-person record",
        tags=["review", "planning"],
        people=["Grace Hopper"],
        source_url="https://example.test/timeline-source-token/wrong-person",
        created_at="2025-06-02T12:00:00+00:00",
    )
    store.add(
        "timelinefiltertoken outside-range record",
        tags=["review", "planning"],
        people=["Ada Lovelace"],
        source_url="https://example.test/timeline-source-token/outside",
        created_at="2025-05-31T23:59:59+00:00",
    )
    store.add(
        "timelinefiltertoken wrong-source record",
        tags=["review", "planning"],
        people=["Ada Lovelace"],
        source_url="https://example.test/unrelated",
        created_at="2025-06-02T12:00:00+00:00",
    )

    server, thread, base = _start_server(store)
    query = urlencode(
        [
            ("q", "timelinefiltertoken"),
            ("tag", "review"),
            ("tag", "planning"),
            ("person", "Ada Lovelace"),
            ("source", "timeline-source-token"),
            ("after", "2025-06-01"),
            ("before", "2025-06-03"),
        ]
    )
    try:
        with urlopen(f"{base}/api/timeline?{query}") as response:
            timeline = json.load(response)

        records = [record for group in timeline["groups"] for record in group["results"]]
        records_by_id = {record["id"]: record for record in records}
        assert set(records_by_id) == {lower_boundary["id"], upper_boundary["id"]}
        assert timeline["count"] == 2
        assert records_by_id[lower_boundary["id"]]["source_url"] == (
            "https://example.test/timeline-source-token/lower"
        )
        assert records_by_id[upper_boundary["id"]]["source_file"] == (
            "meetings/timeline-source-token.md"
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_timeline_api_filters_linked_project_memories_inclusively(
    tmp_path,
) -> None:
    database = tmp_path / "timeline-project-filter.sqlite3"
    store = MemoryStore(database)
    first_boundary = store.add(
        "projectfiltertoken first boundary",
        created_at="2025-06-01T00:00:00+00:00",
    )
    last_boundary = store.add(
        "projectfiltertoken last boundary",
        created_at="2025-06-03T23:59:59+00:00",
    )
    other_project_memory = store.add(
        "projectfiltertoken other project",
        created_at="2025-06-02T12:00:00+00:00",
    )
    unlinked_memory = store.add(
        "projectfiltertoken unlinked",
        created_at="2025-06-02T12:00:00+00:00",
    )
    projects = ProjectStore(database)
    orion = projects.create("Orion")
    apollo = projects.create("Apollo")
    projects.link(orion["id"], first_boundary["id"], "decision")
    projects.link(orion["id"], last_boundary["id"], "next-step")
    projects.link(apollo["id"], other_project_memory["id"], "decision")

    server, thread, base = _start_server(store)
    try:
        query = urlencode(
            {
                "q": "projectfiltertoken",
                "project": "Orion",
                "after": "2025-06-01",
                "before": "2025-06-03",
            }
        )
        with urlopen(f"{base}/api/timeline?{query}") as response:
            timeline = json.load(response)

        records = [record for group in timeline["groups"] for record in group["results"]]
        assert [record["id"] for record in records] == [last_boundary["id"], first_boundary["id"]]
        assert timeline["count"] == 2

        empty_query = urlencode(
            {
                "q": "projectfiltertoken",
                "project": "Orion",
                "after": "2025-06-02",
                "before": "2025-06-02",
            }
        )
        with urlopen(f"{base}/api/timeline?{empty_query}") as response:
            empty_timeline = json.load(response)
        assert empty_timeline["count"] == 0
        assert empty_timeline["groups"] == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        projects.close()
        store.close()


@pytest.mark.parametrize(
    "parameters",
    [
        {"date": "not-a-date"},
        {"after": "2025-02-30"},
    ],
)
def test_timeline_api_rejects_invalid_dates(tmp_path, parameters: dict[str, str]) -> None:
    store = MemoryStore(tmp_path / "timeline-invalid-date.sqlite3")
    server, thread, base = _start_server(store)
    try:
        try:
            urlopen(f"{base}/api/timeline?{urlencode(parameters)}")
        except HTTPError as error:
            assert error.code == 400
            assert json.load(error)["error"]
        else:
            raise AssertionError(f"Expected HTTP 400 for {parameters!r}")

        with urlopen(f"{base}/api/timeline?{urlencode({'after': '2099-01-01'})}") as response:
            empty_timeline = json.load(response)
        assert empty_timeline["count"] == 0
        assert empty_timeline["groups"] == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_search_api_uses_tag_specific_empty_result_message(tmp_path) -> None:
    store = MemoryStore(tmp_path / "tag-empty-message.sqlite3")
    store.add("tagmessagetoken record", tags=["present"])
    server, thread, base = _start_server(store)
    try:
        for timeline in (False, True):
            parameters = {"q": "tagmessagetoken", "tag": "missing"}
            if timeline:
                parameters["timeline"] = "1"
            with urlopen(f"{base}/api/search?{urlencode(parameters)}") as response:
                payload = json.load(response)

            if timeline:
                assert payload["groups"] == []
            else:
                assert payload["results"] == []
            assert payload["message"] == "没有找到符合所选标签及其他搜索条件的记忆。"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_search_timeline_api_sorts_records_newest_first_within_day(tmp_path) -> None:
    store = MemoryStore(tmp_path / "search-timeline-order.sqlite3")
    query = "timelineordertoken"
    older = store.add(
        query,
        title=query,
        created_at="2025-06-02T08:00:00+00:00",
    )
    newer = store.add(
        query,
        title="Newer matching record",
        created_at="2025-06-02T20:00:00+00:00",
    )
    server, thread, base = _start_server(store)
    try:
        with urlopen(
            f"{base}/api/search?{urlencode({'q': query, 'timeline': '1'})}"
        ) as response:
            timeline = json.load(response)

        assert [
            record["id"]
            for group in timeline["groups"]
            for record in group["results"]
        ] == [newer["id"], older["id"]]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
