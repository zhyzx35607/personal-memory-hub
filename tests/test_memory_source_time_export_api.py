from __future__ import annotations

import csv
import io
import json
from http.server import HTTPServer
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_search_and_json_csv_export_combine_source_and_inclusive_dates(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-time-export.sqlite3")
    first = store.add(
        "Prepare the launch plan, with comma, and verify the release checklist.\nSecond line.",
        title="Launch at lower date boundary",
        tags=["release", "work, planning"],
        source_url="https://example.test/releases/launch",
        created_at="2025-06-01T00:00:00+00:00",
    )
    last = store.add(
        "Review the launch checklist with the team.",
        title="Launch at upper date boundary",
        tags=["release"],
        source_file="releases/launch-meeting.md",
        created_at="2025-06-03T23:59:59+00:00",
    )
    store.add(
        "Prepare the launch plan from another source.",
        source_url="https://example.test/other",
        created_at="2025-06-02T12:00:00+00:00",
    )
    store.add(
        "Prepare the launch plan after the requested range.",
        source_url="https://example.test/releases/launch",
        created_at="2025-06-04T00:00:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    filters = {
        "q": "launch",
        "source": "releases",
        "after": "2025-06-01",
        "before": "2025-06-03",
    }
    try:
        with urlopen(f"{base}/api/search?{urlencode(filters)}") as response:
            search = json.load(response)
        assert {record["id"] for record in search["results"]} == {first["id"], last["id"]}

        no_match_filters = {**filters, "source": "missing"}
        with urlopen(f"{base}/api/search?{urlencode(no_match_filters)}") as response:
            no_match_search = json.load(response)
        assert no_match_search["results"] == []
        assert no_match_search["message"] == "没有找到符合搜索条件的记忆。"

        with urlopen(
            f"{base}/api/search?{urlencode({**no_match_filters, 'timeline': '1'})}"
        ) as response:
            no_match_timeline = json.load(response)
        assert no_match_timeline["groups"] == []
        assert no_match_timeline["message"] == "没有找到符合搜索条件的记忆。"

        with urlopen(
            f"{base}/api/export?{urlencode({**filters, 'format': 'json'})}"
        ) as response:
            assert response.headers.get_content_type() == "application/json"
            assert response.headers["X-Memory-Export-Count"] == "2"
            json_records = json.load(response)
        assert {record["id"] for record in json_records} == {first["id"], last["id"]}
        first_export = next(record for record in json_records if record["id"] == first["id"])
        assert first_export["content"] == first["content"]
        assert first_export["source"] == first["source_url"]
        assert first_export["source_url"] == first["source_url"]
        assert set(first_export["tags"]) == set(first["tags"])
        assert first_export["created_at"] == first["created_at"]

        with urlopen(
            f"{base}/api/export?{urlencode({**filters, 'format': 'csv'})}"
        ) as response:
            assert response.headers.get_content_type() == "text/csv"
            assert response.headers["X-Memory-Export-Count"] == "2"
            assert "memory-export.csv" in response.headers["Content-Disposition"]
            csv_text = response.read().decode("utf-8")
        reader = csv.DictReader(io.StringIO(csv_text))
        csv_records = list(reader)
        assert reader.fieldnames == [
            "id",
            "title",
            "content",
            "tags",
            "source",
            "source_url",
            "source_file",
            "source_conversation_id",
            "source_conversation_branch",
            "created_at",
        ]
        assert {int(record["id"]) for record in csv_records} == {first["id"], last["id"]}
        first_csv = next(record for record in csv_records if int(record["id"]) == first["id"])
        assert first_csv["content"] == first["content"]
        assert first_csv["source"] == first["source_url"]
        assert first_csv["created_at"] == first["created_at"]
        assert set(json.loads(first_csv["tags"])) == set(first["tags"])

        with urlopen(
            f"{base}/api/export?{urlencode({**no_match_filters, 'format': 'json'})}"
        ) as response:
            assert response.headers["X-Memory-Export-Count"] == "0"
            assert json.load(response) == []
        with urlopen(
            f"{base}/api/export?{urlencode({**no_match_filters, 'format': 'csv'})}"
        ) as response:
            assert response.headers["X-Memory-Export-Count"] == "0"
            empty_reader = csv.DictReader(io.StringIO(response.read().decode("utf-8")))
            assert empty_reader.fieldnames is not None
            assert list(empty_reader) == []
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
