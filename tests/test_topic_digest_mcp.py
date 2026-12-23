"""MCP coverage for editable topic digests."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def _tool_json(result: object) -> object:
    content = getattr(result, "content")
    assert content and content[0].type == "text"
    try:
        return json.loads(content[0].text)
    except json.JSONDecodeError as error:
        raise AssertionError(content[0].text) from error


def test_mcp_topic_digest_lifecycle(tmp_path: Path) -> None:
    db_path = tmp_path / "topic-digest-mcp.sqlite3"
    store = MemoryStore(db_path)
    first = store.add("The first launch decision.", title="First decision")
    second = store.add("The second launch decision.", title="Second decision")
    store.close()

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
                created = _tool_json(
                    await session.call_tool(
                        "topic_digest_create",
                        {
                            "title": "Launch decisions",
                            "body": "A short launch summary.",
                            "memory_ids": [second["id"], first["id"], second["id"]],
                        },
                    )
                )
                assert created["title"] == "Launch decisions"
                assert created["body"] == "A short launch summary."
                assert created["memory_ids"] == [second["id"], first["id"]]
                assert [memory["id"] for memory in created["memories"]] == [
                    second["id"],
                    first["id"],
                ]

                digest_id = created["id"]
                listed = _tool_json(await session.call_tool("topic_digests_list", {}))
                assert [digest["id"] for digest in listed] == [digest_id]

                filtered = _tool_json(
                    await session.call_tool("topic_digests_list", {"query": "summary"})
                )
                assert [digest["id"] for digest in filtered] == [digest_id]

                retrieved = _tool_json(
                    await session.call_tool("topic_digest", {"digest_id": digest_id})
                )
                assert retrieved == created

                updated = _tool_json(
                    await session.call_tool(
                        "topic_digest_update",
                        {
                            "digest_id": digest_id,
                            "title": "Updated launch decisions",
                            "body": "The reordered launch summary.",
                            "memory_ids": [first["id"]],
                        },
                    )
                )
                assert updated["title"] == "Updated launch decisions"
                assert updated["body"] == "The reordered launch summary."
                assert updated["memory_ids"] == [first["id"]]

                missing = _tool_json(
                    await session.call_tool("topic_digest", {"digest_id": 9999})
                )
                assert missing["error"]

                invalid = _tool_json(
                    await session.call_tool(
                        "topic_digest_create",
                        {"title": "Invalid", "body": "", "memory_ids": [9999]},
                    )
                )
                assert "error" in invalid

    asyncio.run(exercise_tools())
    assert db_path.is_file()
