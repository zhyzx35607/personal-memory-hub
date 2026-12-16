from __future__ import annotations

import json
from datetime import date, timedelta
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _request(
    url: str,
    method: str = "GET",
    body: object | None = None,
) -> tuple[int, object]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urlopen(request) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


@pytest.fixture
def expiry_api(tmp_path):
    store = MemoryStore(tmp_path / "memory-expiry-api.sqlite3")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", store
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_expiry_api_lists_by_status_and_date_range(expiry_api) -> None:
    base, store = expiry_api
    today = date.today()
    expired = store.add("Expired full content")
    due_today = store.add("Due today full content")
    due_tomorrow = store.add("Due tomorrow full content")
    due_later = store.add("Due later full content")
    store.set_expiry(expired["id"], today - timedelta(days=1))
    store.set_expiry(due_today["id"], today)
    store.set_expiry(due_tomorrow["id"], today + timedelta(days=1))
    store.set_expiry(due_later["id"], today + timedelta(days=10))

    status, all_memories = _request(base + "/api/memories/expiry")
    assert status == 200
    assert [record["id"] for record in all_memories["results"]] == [
        expired["id"], due_today["id"], due_tomorrow["id"], due_later["id"]
    ]
    assert all_memories["results"][0]["content"] == expired["content"]
    assert all_memories["results"][0]["expires_on"] == (today - timedelta(days=1)).isoformat()

    status, expired_memories = _request(
        base + "/api/memories/expiry?status=expired"
    )
    assert status == 200
    assert [record["id"] for record in expired_memories["results"]] == [expired["id"]]

    status, upcoming_memories = _request(
        base + "/api/memories/expiry?" + urlencode({"status": "upcoming", "within": "1"})
    )
    assert status == 200
    assert [record["id"] for record in upcoming_memories["results"]] == [
        due_today["id"], due_tomorrow["id"]
    ]

    date_range = urlencode(
        {
            "status": "all",
            "from": today.isoformat(),
            "to": (today + timedelta(days=1)).isoformat(),
        }
    )
    status, ranged_memories = _request(base + "/api/memories/expiry?" + date_range)
    assert status == 200
    assert [record["id"] for record in ranged_memories["results"]] == [
        due_today["id"], due_tomorrow["id"]
    ]


def test_expiry_api_updates_and_clears_dates(expiry_api) -> None:
    base, store = expiry_api
    memory = store.add("Updateable expiry memory")
    expiry_url = f"{base}/api/memories/{memory['id']}/expiry"
    new_date = date.today() + timedelta(days=4)

    status, updated = _request(expiry_url, "PATCH", {"expires_on": new_date.isoformat()})
    assert status == 200
    assert updated["id"] == memory["id"]
    assert updated["content"] == memory["content"]
    assert updated["expires_on"] == new_date.isoformat()

    status, cleared = _request(expiry_url, "PATCH", {"expires_on": None})
    assert status == 200
    assert cleared["id"] == memory["id"]
    assert cleared["expires_on"] is None
    status, listed = _request(base + "/api/memories/expiry")
    assert status == 200
    assert all(record["id"] != memory["id"] for record in listed["results"])


def test_expiry_api_rejects_invalid_filters_and_updates(expiry_api) -> None:
    base, store = expiry_api
    memory = store.add("Expiry validation memory")

    for query in (
        "status=soon",
        "from=2026-02-30",
        "within=-1",
        "status=all&status=expired",
        "unsupported=value",
    ):
        status, result = _request(base + "/api/memories/expiry?" + query)
        assert status == 400
        assert "error" in result
        assert any("\u4e00" <= character <= "\u9fff" for character in result["error"])

    for payload in (
        {"expires_on": "2026-02-30"},
        {"expires_on": "2026-02-03T00:00:00"},
        {"expires_on": None, "other": True},
    ):
        status, result = _request(
            f"{base}/api/memories/{memory['id']}/expiry", "PATCH", payload
        )
        assert status == 400
        assert any("\u4e00" <= character <= "\u9fff" for character in result["error"])

    status, missing = _request(f"{base}/api/memories/999999/expiry", "PATCH", {"expires_on": None})
    assert status == 404
    assert "找不到记忆" in missing["error"]
