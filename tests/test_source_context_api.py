"""Functional checks for the source-context HTTP API."""

from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_source_context_api_returns_related_records_without_crossing_sources(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-api.sqlite3")
    source_url = "https://example.org/shared-source"
    first = store.add("First record from the source.", source_url=source_url)
    second = store.add("Second record from the source.", source_url=source_url)
    store.add("A record from a different source.", source_url="https://example.org/other")
    no_source = store.add("A record without a source.")
    unrelated_no_source = store.add("Another record without a source.")

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + f"/api/memories/{first['id']}/source-context") as response:
            assert response.status == 200
            assert response.headers.get_content_type() == "application/json"
            context = json.load(response)

        assert context["source_field"] == "source_url"
        assert context["source_value"] == source_url
        assert {record["id"] for record in context["records"]} == {
            first["id"], second["id"]
        }

        with urlopen(base + f"/api/memories/{no_source['id']}/source-context") as response:
            no_source_context = json.load(response)

        assert no_source_context["source_field"] is None
        assert no_source_context["source_value"] is None
        assert no_source_context["message"] == "该记忆没有来源信息，无法查找同源记录。"
        assert [record["id"] for record in no_source_context["records"]] == [no_source["id"]]
        assert unrelated_no_source["id"] not in {
            record["id"] for record in no_source_context["records"]
        }

        try:
            urlopen(base + "/api/memories/999999/source-context")
        except HTTPError as error:
            assert error.code == 404
            assert json.load(error) == {"error": "找不到记忆"}
        else:
            raise AssertionError("a missing memory should return 404")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_source_context_api_honors_limit_and_rejects_invalid_limits(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-api-limit.sqlite3")
    source_url = "https://example.org/limited-source"
    oldest = store.add(
        "Oldest record from the source.",
        source_url=source_url,
        created_at="2026-05-01T09:00:00+00:00",
    )
    middle = store.add(
        "Middle record from the source.",
        source_url=source_url,
        created_at="2026-05-01T09:30:00+00:00",
    )
    newest = store.add(
        "Newest record from the source.",
        source_url=source_url,
        created_at="2026-05-01T10:00:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(
            base + f"/api/memories/{oldest['id']}/source-context?limit=2"
        ) as response:
            assert response.status == 200
            context = json.load(response)

        assert context["source_field"] == "source_url"
        assert context["source_value"] == source_url
        assert [record["id"] for record in context["records"]] == [
            newest["id"], oldest["id"],
        ]

        for raw_limit, expected_error in (
            ("0", "展示数量必须是 1 到 500 之间的整数"),
            ("501", "展示数量必须是 1 到 500 之间的整数"),
            ("", "展示数量必须是 1 到 500 之间的整数"),
            ("not-a-number", "展示数量必须是 1 到 500 之间的整数"),
        ):
            try:
                urlopen(
                    base
                    + f"/api/memories/{oldest['id']}/source-context?limit={raw_limit}"
                )
            except HTTPError as error:
                assert error.code == 400
                assert json.load(error) == {"error": expected_error}
            else:
                raise AssertionError(
                    f"limit={raw_limit} should return a validation error"
                )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_search_and_timeline_results_link_to_source_context(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-search-api.sqlite3")
    source_url = "https://example.org/search-result-source"
    hit = store.add(
        "sourcecontextsearchtoken hit record.",
        source_url=source_url,
    )
    sibling = store.add("Sibling record omitted by the keyword search.", source_url=source_url)
    no_source = store.add("sourcecontextsearchtoken no source record.")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        result_endpoints = [
            ("/api/search?q=sourcecontextsearchtoken", False),
            ("/api/search?q=sourcecontextsearchtoken&timeline=1", True),
            ("/api/timeline?q=sourcecontextsearchtoken", True),
        ]
        for endpoint, grouped in result_endpoints:
            with urlopen(base + endpoint) as response:
                payload = json.load(response)
            results = (
                [
                    record
                    for group in payload["groups"]
                    for record in group["results"]
                ]
                if grouped
                else payload["results"]
            )
            hit_result = next(result for result in results if result["id"] == hit["id"])
            action = hit_result["source_context_action"]
            assert action == {
                "label": "查看同源记录",
                "href": f"/api/memories/{hit['id']}/source-context",
            }
            no_source_result = next(
                result for result in results if result["id"] == no_source["id"]
            )
            assert "source_context_action" not in no_source_result

        with urlopen(base + action["href"]) as response:
            context = json.load(response)
        assert {record["id"] for record in context["records"]} == {
            hit["id"], sibling["id"]
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
