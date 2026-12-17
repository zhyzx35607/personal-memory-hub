from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _start_server(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop_server(server: HTTPServer, thread: Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def _get_json(url: str) -> dict[str, object]:
    with urlopen(url) as response:
        return json.load(response)


def test_knowledge_graph_api_browses_multiple_depths(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory-graph-api.sqlite3")
    start = store.add("Start memory", title="Start")
    first = store.add("First linked memory", title="First")
    second = store.add("Second linked memory", title="Second")
    third = store.add("Third linked memory", title="Third")
    store.add_knowledge_link(start["id"], first["id"])
    store.add_knowledge_link(first["id"], second["id"])
    store.add_knowledge_link(second["id"], third["id"])
    server, thread, base = _start_server(store)
    try:
        default_result = _get_json(
            f"{base}/api/records/{start['id']}/knowledge-graph"
        )
        assert default_result["start"] == {"id": start["id"], "title": "Start"}
        assert default_result["depth"] == 2
        default_memories = {
            item["id"]: item for item in default_result["memories"]
        }
        assert set(default_memories) == {first["id"], second["id"]}
        assert default_memories[first["id"]] == {
            "id": first["id"],
            "title": "First",
            "depth": 1,
            "path": [start["id"], first["id"]],
        }
        assert default_memories[second["id"]] == {
            "id": second["id"],
            "title": "Second",
            "depth": 2,
            "path": [start["id"], first["id"], second["id"]],
        }

        deeper_result = _get_json(
            f"{base}/api/records/{start['id']}/knowledge-graph?depth=3"
        )
        assert deeper_result["depth"] == 3
        deeper_memories = {item["id"]: item for item in deeper_result["memories"]}
        assert set(deeper_memories) == {first["id"], second["id"], third["id"]}
        assert deeper_memories[third["id"]] == {
            "id": third["id"],
            "title": "Third",
            "depth": 3,
            "path": [start["id"], first["id"], second["id"], third["id"]],
        }
    finally:
        _stop_server(server, thread)
        store.close()


def test_knowledge_graph_api_empty_results_missing_start_and_invalid_depth(
    tmp_path,
) -> None:
    store = MemoryStore(tmp_path / "memory-graph-api-validation.sqlite3")
    isolated = store.add("No knowledge links", title="Isolated")
    server, thread, base = _start_server(store)
    try:
        empty_result = _get_json(
            f"{base}/api/records/{isolated['id']}/knowledge-graph"
        )
        assert empty_result == {
            "start": {"id": isolated["id"], "title": "Isolated"},
            "depth": 2,
            "memories": [],
        }

        for query in (
            "depth=invalid",
            "depth=",
            "depth=0",
            "depth=1&depth=2",
            "other=1",
        ):
            try:
                _get_json(
                    f"{base}/api/records/{isolated['id']}/knowledge-graph?{query}"
                )
            except HTTPError as error:
                assert error.code == 400
                assert "error" in json.load(error)
            else:
                raise AssertionError(f"expected bad request for {query}")

        try:
            _get_json(f"{base}/api/records/999999/knowledge-graph")
        except HTTPError as error:
            assert error.code == 404
            assert "error" in json.load(error)
        else:
            raise AssertionError("missing start memory should return HTTP 404")
    finally:
        _stop_server(server, thread)
        store.close()
