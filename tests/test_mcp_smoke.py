"""End-to-end smoke test using the official MCP Python client SDK."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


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
