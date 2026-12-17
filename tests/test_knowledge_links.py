"""Exercise knowledge links through the running memory-hub HTTP handler."""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_knowledge_links_are_shared_editable_and_browsable(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "knowledge-links.sqlite3")
    first = store.add("Start with the core concept.", title="Core concept")
    second = store.add("Apply the concept to a real example.", title="Real example")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def request(path: str, method: str = "GET", payload: dict[str, object] | None = None) -> object:
        data = json.dumps(payload).encode() if payload is not None else None
        message = Request(
            base + path,
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method=method,
        )
        with urlopen(message) as response:
            return json.load(response)

    try:
        created = request(
            f"/api/records/{first['id']}/knowledge-links",
            "POST",
            {"related_id": second["id"], "description": "Read the concept first."},
        )
        assert created["description"] == "Read the concept first."

        try:
            request(
                f"/api/records/{first['id']}/knowledge-links",
                "POST",
                {"related_id": second["id"], "description": "Do not replace the original."},
            )
        except HTTPError as error:
            assert error.code == 409
            assert json.load(error)["error"] == "这两条记忆已经关联"
        else:
            raise AssertionError("duplicate knowledge link POST should return HTTP 409")
        original_link = request(f"/api/records/{first['id']}/knowledge-links")["links"][0]
        assert original_link["description"] == "Read the concept first."

        try:
            request(
                f"/api/records/{first['id']}/knowledge-links",
                "POST",
                {"related_id": 999999, "description": "Missing target."},
            )
        except HTTPError as error:
            assert error.code == 404
            assert json.load(error)["error"] == "找不到记忆：999999"
        else:
            raise AssertionError("knowledge link POST with a missing memory should return HTTP 404")

        edited = request(
            f"/api/records/{second['id']}/knowledge-links/{first['id']}",
            "PATCH",
            {"description": "The example applies the core concept."},
        )
        assert edited["description"] == "The example applies the core concept."
        for memory_id, related_id, title in (
            (first["id"], second["id"], "Real example"),
            (second["id"], first["id"], "Core concept"),
        ):
            links = request(f"/api/records/{memory_id}/knowledge-links")["links"]
            assert links == [
                {
                    **links[0],
                    "related_id": related_id,
                    "title": title,
                    "description": "The example applies the core concept.",
                }
            ]

        with urlopen(f"{base}/records/{first['id']}") as response:
            page = response.read().decode()
        assert "knowledge-links" in page and "打开关联记忆" in page

        removed = request(
            f"/api/records/{second['id']}/knowledge-links/{first['id']}", "DELETE"
        )
        assert removed["deleted"] is True
        assert request(f"/api/records/{first['id']}/knowledge-links")["links"] == []
        assert request(f"/api/records/{second['id']}/knowledge-links")["links"] == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
