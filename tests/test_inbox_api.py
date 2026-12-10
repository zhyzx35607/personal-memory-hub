"""Functional checks for the inbox HTTP and MCP surfaces."""

from __future__ import annotations

import asyncio
import json
import os
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.inbox import InboxStore
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def _json_request(url: str, method: str = "GET", body: object | None = None) -> object:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with urlopen(request) as response:
        return json.load(response)


def test_inbox_http_capture_review_and_promote(tmp_path: Path) -> None:
    database = tmp_path / "inbox-api.sqlite3"
    store = MemoryStore(database)
    memories = store.add("Decide on the new backup policy", tags=["work"])
    inbox = InboxStore(database)
    server = HTTPServer(("127.0.0.1", 0), create_handler(store, inbox=inbox))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        item = _json_request(
            base + "/api/inbox",
            "POST",
            {
                "content": "Decide on the new backup policy",
                "tags": ["work"],
                "source": "meeting",
                "source_url": "https://example.com/backup-policy",
            },
        )
        assert item["source"] == "meeting"
        assert item["source_url"] == "https://example.com/backup-policy"
        assert item["status"] == "open"

        link_item = _json_request(
            base + "/api/inbox", "POST", {"content": "https://example.com/quick-capture"}
        )
        assert link_item["source_url"] == "https://example.com/quick-capture"
        summary = _json_request(base + "/api/inbox/summary?limit=1")
        assert summary["open_count"] == 2
        assert summary["recent"][0]["id"] == link_item["id"]

        review = _json_request(base + "/api/inbox?date=today")
        match = next(value for value in review if value["id"] == item["id"])
        assert any(value["id"] == memories["id"] for value in match["related_memories"])
        open_items = _json_request(base + "/api/inbox?status=open&limit=3")
        assert any(value["id"] == item["id"] for value in open_items)

        edited = _json_request(
            base + f"/api/inbox/{item['id']}/edit", "POST",
            {"content": "Decide on the new backup policy for weekly snapshots"},
        )
        assert edited["content"].endswith("weekly snapshots")
        tagged = _json_request(base + f"/api/inbox/{item['id']}/tag", "POST", {"tags": ["work", "decision"]})
        assert tagged["tags"] == ["decision", "work"]

        memory = _json_request(base + f"/api/inbox/{item['id']}/promote", "POST", {})
        assert memory["content"] == edited["content"]
        assert memory["source_url"] == "https://example.com/backup-policy"
        assert any(
            result["id"] == memory["id"]
            for result in _json_request(base + "/api/search?q=weekly+snapshots")["results"]
        )

        archived = _json_request(
            base + "/api/inbox", "POST", {"content": "Archive this reminder"}
        )
        result = _json_request(base + f"/api/inbox/{archived['id']}/archive", "POST", {})
        assert result["status"] == "archived"

        discard_one = _json_request(base + "/api/inbox", "POST", {"content": "First batch item"})
        discard_two = _json_request(base + "/api/inbox", "POST", {"content": "Second batch item"})
        tagged_items = _json_request(
            base + "/api/inbox/batch-tag", "POST",
            {"ids": [discard_one["id"], discard_two["id"]], "tags": ["triage"]},
        )
        assert len(tagged_items) == 2
        assert all("triage" in value["tags"] for value in tagged_items)
        discarded = _json_request(base + f"/api/inbox/{discard_one['id']}/discard", "POST", {})
        assert discarded == {"deleted": True}
        try:
            _json_request(base + f"/api/inbox/{discard_one['id']}")
        except HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError("discarded inbox item should not be found")
        page = urlopen(base + "/inbox").read().decode("utf-8")
        assert "快速收集箱" in page
        assert "立即保存" in page
        assert 'id="batch-tag"' in page
        home = urlopen(base + "/").read().decode("utf-8")
        assert 'id="quick-inbox-form"' in home
        assert 'id="inbox-open-count"' in home
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        inbox.close()
        store.close()


def _tool_json(result: object) -> object:
    content = getattr(result, "content")
    assert content and content[0].type == "text"
    return json.loads(content[0].text)


def test_inbox_mcp_capture_review_and_promote(tmp_path: Path) -> None:
    database = tmp_path / "inbox-mcp.sqlite3"
    env = os.environ.copy()
    env["MEMORY_HUB_DB"] = str(database)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=env,
    )

    async def exercise_tools() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                item = _tool_json(
                    await session.call_tool(
                        "capture", {"content": "Capture MCP review action", "tags": ["mcp"]}
                    )
                )
                review = _tool_json(await session.call_tool("review_inbox", {"on": "today"}))
                assert any(value["id"] == item["id"] for value in review)
                edited = _tool_json(
                    await session.call_tool(
                        "edit_inbox",
                        {"item_id": item["id"], "content": "Capture an edited MCP review action"},
                    )
                )
                assert edited["content"] == "Capture an edited MCP review action"
                tagged = _tool_json(
                    await session.call_tool(
                        "tag_inbox", {"item_id": item["id"], "tags": ["mcp", "work"]}
                    )
                )
                assert tagged["tags"] == ["mcp", "work"]
                memory = _tool_json(
                    await session.call_tool("promote_inbox", {"item_id": item["id"]})
                )
                assert memory["content"] == edited["content"]
                matches = _tool_json(
                    await session.call_tool("search", {"query": "MCP review action"})
                )
                assert any(value["id"] == memory["id"] for value in matches)
                archived_item = _tool_json(
                    await session.call_tool("capture", {"content": "Archive MCP review action"})
                )
                archived = _tool_json(
                    await session.call_tool("archive_inbox", {"item_id": archived_item["id"]})
                )
                assert archived["status"] == "archived"

    asyncio.run(exercise_tools())
    assert database.is_file()
