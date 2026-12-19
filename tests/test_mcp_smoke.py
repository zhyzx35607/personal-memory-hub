"""End-to-end smoke test using the official MCP Python client SDK."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.context_packs import ContextPackStore
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def _correct_memory(database: Path, memory_id: int, content: str) -> None:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "correct",
            "--id",
            str(memory_id),
        ],
        cwd=ROOT,
        env=environment,
        input=f"{content}\n是\n",
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _tool_json(result: object) -> object:
    content = getattr(result, "content")
    assert content and content[0].type == "text"
    try:
        return json.loads(content[0].text)
    except json.JSONDecodeError as error:
        raise AssertionError(content[0].text) from error


def test_mcp_remember_search_forget_with_real_stdio_client(tmp_path: Path) -> None:
    db_path = tmp_path / "mcp-smoke.sqlite3"
    env = os.environ.copy()
    env["MEMORY_HUB_DB"] = str(db_path)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=env,
    )

    async def exercise_tools() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                content = "MCP smoke note about local lunch plans"
                saved = _tool_json(
                    await session.call_tool(
                        "remember", {"content": content, "tags": ["smoke"]}
                    )
                )
                note_id = saved["id"]

                matches = _tool_json(
                    await session.call_tool(
                        "search", {"query": "local lunch plans", "tag": "smoke"}
                    )
                )
                match = next(note for note in matches if note["id"] == note_id)
                assert match["snippet"]
                assert match["source_action"]["tool"] == "get"
                assert match["source_action"]["note_id"] == note_id

                markdown_export = await session.call_tool(
                    "export_memories", {"query": "local lunch plans", "tags": ["smoke"]}
                )
                assert markdown_export.content[0].text.startswith("# Memory Export")
                assert content in markdown_export.content[0].text

                json_export = _tool_json(
                    await session.call_tool(
                        "export_memories",
                        {"query": "local lunch plans", "tags": ["smoke"], "format": "json"},
                    )
                )
                assert [record["id"] for record in json_export] == [note_id]

                timeline = _tool_json(
                    await session.call_tool(
                        "timeline", {"query": "local lunch plans", "tag": "smoke"}
                    )
                )
                timeline_cards = [
                    card
                    for group in timeline["groups"]
                    for card in group["results"]
                ]
                assert any(card["id"] == note_id for card in timeline_cards)

                note = _tool_json(await session.call_tool("get", {"note_id": note_id}))
                assert note["content"] == content

                forgotten = _tool_json(
                    await session.call_tool("forget", {"note_id": note_id})
                )
                assert forgotten == {"id": note_id, "deleted": True}
                remaining = _tool_json(
                    await session.call_tool(
                        "search", {"query": "local lunch plans", "tag": "smoke"}
                    )
                )
                assert all(note["id"] != note_id for note in remaining)

    asyncio.run(exercise_tools())
    assert db_path.is_file()


def test_mcp_search_and_timeline_hide_outdated_corrected_memory(tmp_path: Path) -> None:
    db_path = tmp_path / "mcp-correction.sqlite3"
    store = MemoryStore(db_path)
    original = store.add(
        "The northern route correction probe starts at East Gate.",
        title="Northern route meetup",
        tags=["correction-smoke"],
    )
    store.close()
    corrected_content = "The northern route correction probe starts at West Gate."
    _correct_memory(db_path, int(original["id"]), corrected_content)

    env = os.environ.copy()
    env["MEMORY_HUB_DB"] = str(db_path)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=env,
    )

    async def exercise_tools() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                matches = _tool_json(
                    await session.call_tool(
                        "search", {"query": "northern route correction probe"}
                    )
                )
                assert len(matches) == 1
                corrected_id = matches[0]["id"]
                assert corrected_id != original["id"]
                assert matches[0]["snippet"]
                assert corrected_content in matches[0]["snippet"]

                outdated_matches = _tool_json(
                    await session.call_tool("search", {"query": "East Gate"})
                )
                assert outdated_matches == []

                timeline = _tool_json(
                    await session.call_tool(
                        "timeline", {"query": "northern route correction probe"}
                    )
                )
                timeline_cards = [
                    card
                    for group in timeline["groups"]
                    for card in group["results"]
                ]
                assert [card["id"] for card in timeline_cards] == [corrected_id]
                assert all(
                    neighbor["id"] != original["id"]
                    for card in timeline_cards
                    for neighbor in card.get("neighbors", [])
                )

                historical = _tool_json(
                    await session.call_tool("get", {"note_id": original["id"]})
                )
                assert historical["content"] == (
                    "The northern route correction probe starts at East Gate."
                )
                current = _tool_json(
                    await session.call_tool("get", {"note_id": corrected_id})
                )
                assert current["content"] == corrected_content
                assert current["supersedes_id"] == original["id"]

                outdated_timeline = _tool_json(
                    await session.call_tool("timeline", {"query": "East Gate"})
                )
                assert outdated_timeline["count"] == 0
                assert outdated_timeline["groups"] == []

    asyncio.run(exercise_tools())
    assert db_path.is_file()


def test_mcp_returns_the_saved_context_pack_markdown(tmp_path: Path) -> None:
    db_path = tmp_path / "context-pack.sqlite3"
    packs = ContextPackStore(db_path)
    first = packs.memories.add(
        "Keep project notes local.", title="Privacy constraint", source_url="https://example.com/privacy"
    )
    second = packs.memories.add("Ship the source-linked briefing Friday.", title="Launch decision")
    saved = packs.save(
        "MCP Context", [second["id"], first["id"]],
        {"background": "An edited project briefing."}, word_target=300,
    )
    packs.close()

    env = os.environ.copy()
    env["MEMORY_HUB_DB"] = str(db_path)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=env,
    )

    async def exercise_tools() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = _tool_json(await session.call_tool("context_packs_list", {}))
                assert listed == [{
                    "id": saved["id"], "name": "MCP Context", "word_target": 300,
                    "memory_ids": [second["id"], first["id"]],
                }]
                rendered = await session.call_tool(
                    "context_pack", {"pack_id_or_name": "MCP Context"}
                )
                assert rendered.content[0].text == saved["markdown"]

    asyncio.run(exercise_tools())


def test_mcp_previews_and_saves_a_local_web_page(tmp_path: Path) -> None:
    body_text = (
        "The aurora quartz notebook keeps field observations available during remote research. "
        "This article is long enough for readable snapshot extraction."
    )

    class ArticleHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = (
                "<html><head><title>Aurora notebook</title></head><body><main><article><p>"
                f"{body_text}</p></article></main></body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    article_server = HTTPServer(("127.0.0.1", 0), ArticleHandler)
    article_thread = Thread(target=article_server.serve_forever, daemon=True)
    article_thread.start()
    article_url = f"http://127.0.0.1:{article_server.server_port}/article"
    db_path = tmp_path / "mcp-web-capture.sqlite3"
    env = os.environ.copy()
    env["MEMORY_HUB_DB"] = str(db_path)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=env,
    )

    async def exercise_tools() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                preview = _tool_json(await session.call_tool("capture_url", {
                    "url": article_url,
                    "development_mode": True,
                }))
                assert preview["saved"] is False
                assert preview["title"] == "Aurora notebook"
                assert body_text in preview["text"]

                note = "Compare with my expedition log"
                saved = _tool_json(await session.call_tool("capture_url", {
                    "url": article_url,
                    "note": note,
                    "tags": ["research"],
                    "save": True,
                    "development_mode": True,
                }))
                assert saved["source_url"] == article_url
                assert note in saved["content"]
                assert saved["tags"] == ["research"]
                records = _tool_json(await session.call_tool("search", {
                    "query": "aurora quartz notebook",
                }))
                assert any(item["id"] == saved["id"] for item in records)

    try:
        asyncio.run(exercise_tools())
    finally:
        article_server.shutdown()
        article_server.server_close()
        article_thread.join(timeout=2)
