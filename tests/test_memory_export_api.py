from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_export_api_combines_ids_and_filters_before_search_limit(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory-export-api.sqlite3")
    shared_fields = {
        "tags": ["shared"],
        "people": ["Ada Lovelace"],
        "project": "Memory Hub",
        "record_type": "bookmark",
        "folder_path": "Work/Reading/Archive",
    }
    first = store.add(
        "needle archive item", title="First archived note",
        created_at="2020-01-01T00:00:00+00:00", **shared_fields,
    )
    second = store.add(
        "needle archive item", title="Second archived note",
        created_at="2020-01-02T00:00:00+00:00", **shared_fields,
    )
    for index in range(500):
        store.add(
            "needle archive item", title=f"Recent note {index}",
            created_at=f"2024-01-01T00:00:{index % 60:02d}+00:00", **shared_fields,
        )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        parameters = urlencode(
            [
                ("format", "json"),
                ("q", "needle archive item"),
                ("tag", "shared"),
                ("person", "Ada Lovelace"),
                ("project", "Memory Hub"),
                ("folder", "Work/Reading"),
                ("after", "2020-01-01"),
                ("before", "2024-12-31"),
                ("id", str(second["id"])),
                ("id", str(first["id"])),
            ]
        )
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/export?{parameters}") as response:
            records = json.load(response)

        assert [record["id"] for record in records] == [second["id"], first["id"]]
        assert [record["title"] for record in records] == [
            "Second archived note",
            "First archived note",
        ]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_export_api_source_filter_renders_markdown_and_no_match_message(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory-export-source-api.sqlite3")
    included = store.add(
        "Confirm the deployment window with the release team.",
        title="Release coordination",
        source_url="https://example.test/releases/window",
        created_at="2025-05-06T14:15:00+00:00",
    )
    store.add(
        "This note comes from another source.",
        title="Unrelated source note",
        source_file="meeting-notes.md",
        created_at="2025-05-07T14:15:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        parameters = urlencode({"format": "markdown", "source": "releases"})
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/export?{parameters}") as response:
            markdown = response.read().decode("utf-8")

        assert f"## {included['title']}" in markdown
        assert r"https://example\.test/releases/window" in markdown
        assert r"2025\-05\-06T14:15:00\+00:00" in markdown
        assert included["content"] in markdown
        assert "Unrelated source note" not in markdown

        no_match_parameters = urlencode({"format": "markdown", "source": "missing-source"})
        with urlopen(
            f"http://127.0.0.1:{server.server_port}/api/export?{no_match_parameters}"
        ) as response:
            no_match_markdown = response.read().decode("utf-8")

        assert "未找到符合条件的记忆。" in no_match_markdown
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_export_api_markdown_applies_search_and_metadata_filters_without_ids(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory-export-filter-api.sqlite3")
    matching_fields = {
        "tags": ["shared"],
        "people": ["Ada Lovelace"],
        "project": "Memory Hub",
        "record_type": "bookmark",
        "folder_path": "Work/Reading/Archive",
    }
    included = store.add(
        "needle archive item",
        title="Matching note",
        created_at="2021-06-01T00:00:00+00:00",
        **matching_fields,
    )
    decoys = [
        ("Different search text", "unrelated item", "2021-06-01T00:00:00+00:00", {}),
        ("Different tag", "needle archive item", "2021-06-01T00:00:00+00:00", {"tags": ["other"]}),
        ("Different person", "needle archive item", "2021-06-01T00:00:00+00:00", {"people": ["Grace Hopper"]}),
        ("Different project", "needle archive item", "2021-06-01T00:00:00+00:00", {"project": "Other Project"}),
        ("Different folder", "needle archive item", "2021-06-01T00:00:00+00:00", {"folder_path": "Other/Archive"}),
        ("Before date range", "needle archive item", "2020-12-31T00:00:00+00:00", {}),
        ("After date range", "needle archive item", "2022-01-02T00:00:00+00:00", {}),
    ]
    for title, content, created_at, field_overrides in decoys:
        store.add(
            content,
            title=title,
            created_at=created_at,
            **{**matching_fields, **field_overrides},
        )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        parameters = urlencode(
            {
                "format": "markdown",
                "q": "needle archive item",
                "tag": "shared",
                "person": "Ada Lovelace",
                "project": "Memory Hub",
                "folder": "Work/Reading",
                "after": "2021-01-01",
                "before": "2022-01-01",
            }
        )
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/export?{parameters}") as response:
            assert response.headers.get_content_type() == "text/markdown"
            assert response.headers["X-Memory-Export-Count"] == "1"
            markdown = response.read().decode("utf-8")

        assert f"## {included['title']}" in markdown
        assert included["content"] in markdown
        assert all(title not in markdown for title, _, _, _ in decoys)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
