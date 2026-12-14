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
