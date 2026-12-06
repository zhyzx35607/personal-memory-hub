"""Functional coverage for profile CLI, web routes, and MCP tools."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_profile_cli_export_and_non_destructive_corrections(tmp_path: Path) -> None:
    database = tmp_path / "profiles.sqlite3"
    memories = MemoryStore(database)
    visible = memories.add(
        "Ada approved the Orion launch plan.",
        title="Orion launch decision",
        people=["Ada Chen"],
        tags=["launch", "decision"],
        source_url="https://example.test/orion-decision",
    )
    hidden = memories.add("Ada will review the launch checklist.", people=["Ada Chen"])

    updated = run_cli(
        database,
        "profile", "--name", "Ada Chen", "--alias", "Ada", "--pin", str(visible["id"]),
        "--hide", str(hidden["id"]), "--correct", "name=Ada C.", "--correct", "summary=Launch lead",
        "--json",
    )
    assert updated.returncode == 0, updated.stderr
    profile = json.loads(updated.stdout)
    assert profile["name"] == "Ada C."
    assert profile["aliases"] == ["Ada"]
    assert profile["pinned_memory_ids"] == [visible["id"]]
    assert profile["hidden_memory_ids"] == [hidden["id"]]
    assert [memory["id"] for memory in profile["facts"]] == [visible["id"]]

    destination = tmp_path / "build" / "ada.md"
    exported = run_cli(database, "profile", "--name", "Ada Chen", "--export", str(destination))
    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "Orion launch decision" in markdown
    assert f"/records/{visible['id']}" in markdown
    assert "https://example.test/orion-decision" in markdown
    assert memories.get(visible["id"])["content"] == "Ada approved the Orion launch plan."
    assert memories.get(hidden["id"])["content"] == "Ada will review the launch checklist."


def test_profile_browser_lookup_update_and_export(tmp_path: Path) -> None:
    database = tmp_path / "browser-profiles.sqlite3"
    store = MemoryStore(database)
    note = store.add("Ada owns the launch checklist.", title="Checklist owner", people=["Ada Chen"])
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/") as response:
            page = response.read().decode("utf-8")
        assert "profileLink" in page
        assert "更正资料信息" in page
        assert "别名" in page
        assert "置顶记忆编号" in page
        assert "别名，使用逗号分隔" in page
        assert "已置顶" in page
        with urlopen(base + "/profiles/person/Ada%20Chen") as response:
            assert "profileMatch" in response.read().decode("utf-8")

        query = urlencode({"name": "Ada Chen", "kind": "person"})
        with urlopen(base + "/api/profiles?" + query) as response:
            profile = json.load(response)
        assert [memory["id"] for memory in profile["facts"]] == [note["id"]]
        assert profile["facts"][0]["source_ref"]["href"] == f"/records/{note['id']}"

        payload = json.dumps({
            "name": "Ada Chen",
            "kind": "person",
            "aliases": ["Ada"],
            "pinned": [note["id"]],
            "hidden": [],
            "corrections": {"name": "Ada C.", "summary": "Owns launch readiness."},
        }).encode("utf-8")
        request = Request(base + "/api/profiles", data=payload, headers={"Content-Type": "application/json"})
        with urlopen(request) as response:
            saved = json.load(response)
        assert saved["name"] == "Ada C."
        assert saved["aliases"] == ["Ada"]
        assert saved["pinned_memory_ids"] == [note["id"]]
        assert saved["facts"][0]["pinned"] is True
        assert store.get(note["id"])["content"] == "Ada owns the launch checklist."

        export_query = urlencode({"name": "Ada Chen", "kind": "person", "format": "markdown"})
        with urlopen(base + "/api/profiles/export?" + export_query) as response:
            briefing = response.read().decode("utf-8")
        assert "Checklist owner" in briefing
        assert f"/records/{note['id']}" in briefing
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_profile_and_export_mcp_tools(tmp_path: Path) -> None:
    database = tmp_path / "mcp-profiles.sqlite3"
    store = MemoryStore(database)
    note = store.add("Ada presented the search-to-profile workflow.", people=["Ada Chen"])
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    def tool_json(result: object) -> object:
        content = getattr(result, "content")
        assert content and content[0].type == "text"
        return json.loads(content[0].text)

    async def exercise() -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "memory_hub", "--db", str(database), "mcp"],
            env=environment,
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                profile = tool_json(await session.call_tool("profile", {"name": "Ada Chen"}))
                assert profile["facts"][0]["id"] == note["id"]
                exported = await session.call_tool("export_profile", {"name": "Ada Chen"})
                assert exported.content[0].text.startswith("# Person: Ada Chen")
                exported_json = tool_json(await session.call_tool(
                    "export_profile", {"name": "Ada Chen", "format": "json"}
                ))
                assert exported_json["facts"][0]["id"] == note["id"]
                changed = tool_json(await session.call_tool("profile", {
                    "name": "Ada Chen", "corrections": {"summary": "Search project lead"}
                }))
                assert changed["summary"] == "Search project lead"

    asyncio.run(exercise())
