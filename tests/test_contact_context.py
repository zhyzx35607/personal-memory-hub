"""Focused browser API coverage for manually curated contact context."""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_contact_context_api_isolated_and_copyable_after_reload(tmp_path: Path) -> None:
    database = tmp_path / "contacts.sqlite3"
    memories = MemoryStore(database)
    coast = memories.add("林岚提出 coastplan 的无障碍演示步骤。")
    projector = memories.add("周野确认 projectorx 的投影设备清单。")

    def start_server(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
        server = HTTPServer(("127.0.0.1", 0), create_handler(store))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_port}"

    def call(base: str, path: str, payload: dict[str, object] | None = None) -> object:
        request = Request(
            base + path,
            data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"} if payload is not None else {},
        )
        with urlopen(request) as response:
            return json.load(response)

    server, thread, base = start_server(memories)
    try:
        lan = call(base, "/api/contacts", {
            "name": "林岚", "aliases": ["岚岚"], "notes": "先确认演示安排。",
        })
        ye = call(base, "/api/contacts", {"name": "周野", "aliases": ["阿野"]})
        call(base, f"/api/contacts/{lan['id']}", {
            "name": "林岚", "aliases": ["岚岚", "Lan"], "notes": "先看无障碍流程。",
        })
        assert [item["id"] for item in call(base, "/api/contacts?q=Lan")] == [lan["id"]]

        coast_result = call(base, "/api/search?q=coastplan")
        projector_result = call(base, "/api/search?q=projectorx")
        assert [item["id"] for item in coast_result["results"]] == [coast["id"]]
        assert [item["id"] for item in projector_result["results"]] == [projector["id"]]
        call(base, f"/api/contacts/{lan['id']}/memories", {"memory_id": coast["id"]})
        call(base, f"/api/contacts/{ye['id']}/memories", {"memory_id": projector["id"]})
        topic = call(base, f"/api/contacts/{lan['id']}/topics", {"text": "确认演示时长"})
        topic_id = topic["topics"][0]["id"]
        call(base, f"/api/contacts/{lan['id']}/topics/{topic_id}", {"done": True})

        lan_page = call(base, f"/api/contacts/{lan['id']}")
        ye_page = call(base, f"/api/contacts/{ye['id']}")
        assert lan_page["notes"] == "先看无障碍流程。"
        assert set(lan_page["aliases"]) == {"岚岚", "Lan"}
        assert [item["id"] for item in lan_page["memories"]] == [coast["id"]]
        assert [item["id"] for item in ye_page["memories"]] == [projector["id"]]
        assert lan_page["memories"][0]["source_ref"]["href"] == f"/records/{coast['id']}"
        assert lan_page["topics"][0]["done"] is True
        brief = call(base, f"/api/contacts/{lan['id']}/brief")["markdown"]
        assert "先看无障碍流程。" in brief
        assert "coastplan" in brief and f"/records/{coast['id']}" in brief
        assert "确认演示时长" not in brief
        assert "projectorx" not in brief
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    memories.close()
    reopened = MemoryStore(database)
    server, thread, base = start_server(reopened)
    try:
        page = call(base, f"/api/contacts/{lan['id']}")
        assert page["notes"] == "先看无障碍流程。"
        assert [item["id"] for item in page["memories"]] == [coast["id"]]
        status, html = _read(base + f"/contacts/{lan['id']}")
        assert status == 200
        assert "复制回顾单" in html
        assert "navigator.clipboard.writeText(value)" in html
        assert "document.execCommand('copy')" in html
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        reopened.close()


def _read(url: str) -> tuple[int, str]:
    with urlopen(url) as response:
        return response.status, response.read().decode("utf-8")
