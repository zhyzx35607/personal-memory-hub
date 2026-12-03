"""Functional coverage for persistent project briefs and their MCP tools."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore


ROOT = Path(__file__).resolve().parents[1]


def _cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub.projects", *arguments, "--db", str(database)],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_links_existing_memory_and_survives_reopening_store(tmp_path: Path) -> None:
    database = tmp_path / "projects.sqlite3"
    memories = MemoryStore(database)
    original = memories.add("The launch is limited to existing customers.", title="Launch scope")
    projects = ProjectStore(database)
    project = projects.create("Customer launch")
    linked = projects.link(project["id"], original["id"], "decision")
    assert linked["memory_id"] == original["id"]
    projects.close()

    reopened = ProjectStore(database)
    persisted = reopened.get("Customer launch")
    assert persisted["items"][0]["memory_content"] == original["content"]
    assert [note["id"] for note in memories.search("launch", limit=10)] == [original["id"]]
    assert [item["id"] for item in reopened.list_active()] == [project["id"]]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    cli_brief = subprocess.run(
        [sys.executable, "-m", "memory_hub.cli", "--db", str(database),
         "project", "brief", "Customer launch"],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert cli_brief.returncode == 0, cli_brief.stderr
    assert f"Memory #{original['id']}" in cli_brief.stdout
    reopened.close()
    memories.close()


def test_resolved_items_leave_open_brief_and_markdown_links_source_ids(tmp_path: Path) -> None:
    database = tmp_path / "brief.sqlite3"
    memories = MemoryStore(database)
    decision = memories.add("Use the blue-green deployment.", title="Rollout")
    question = memories.add("Who owns the launch dashboard?", title="Dashboard owner")
    next_step = memories.add("Schedule the final readiness review.")
    projects = ProjectStore(database)
    project = projects.create("Release")
    projects.link(project["id"], decision["id"], "decision")
    question_item = projects.link(project["id"], question["id"], "question")
    step_item = projects.link(project["id"], next_step["id"], "next-step")
    projects.add_note(project["id"], "Target date is next month.")

    projects.resolve(project["id"], question_item["id"])
    readable = projects.brief("Release")
    markdown = projects.brief(project["id"], format="markdown")
    assert "Who owns the launch dashboard?" not in readable
    assert "Schedule the final readiness review." in readable
    assert "Target date is next month." in readable
    assert f"[Memory #{decision['id']}](memory-hub://memory/{decision['id']})" in markdown
    assert "## Open questions\n_None._" in markdown
    assert "## Next steps" in markdown
    projects.resolve(project["id"], step_item["id"])
    assert "Schedule the final readiness review." not in projects.brief("Release")
    projects.close()
    memories.close()


def test_demo_restart_resolution_and_real_mcp_project_tools(tmp_path: Path) -> None:
    database = tmp_path / "demo.sqlite"
    output = tmp_path / "project-brief.md"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    demo = subprocess.run(
        [sys.executable, "-m", "memory_hub.projects", "demo", "--db", str(database), "--out", str(output)],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert demo.returncode == 0, demo.stderr
    assert output.is_file()
    assert "## Open questions" in output.read_text(encoding="utf-8")

    # This process reopens the same database and resolves the durable project item.
    projects = ProjectStore(database)
    question = next(item for item in projects.get("Product launch")["items"] if item["kind"] == "question")
    question_text = question["memory_content"]
    projects.close()
    resolved = _cli(database, "resolve", "Product launch", str(question["id"]))
    assert resolved.returncode == 0, resolved.stderr
    refreshed = _cli(database, "brief", "Product launch", "--format", "markdown", "--out", str(output))
    assert refreshed.returncode == 0, refreshed.stderr
    assert question_text not in output.read_text(encoding="utf-8")

    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env={**os.environ, "MEMORY_HUB_DB": str(database)},
    )

    async def verify_mcp() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                assert {"project_link", "project_brief"} <= names
                brief = await session.call_tool("project_brief", {"project": "Product launch"})
                assert brief.content and brief.content[0].type == "text"
                assert question_text not in brief.content[0].text
                extra_store = MemoryStore(database)
                extra = extra_store.add("The launch dashboard opens Monday.", title="Dashboard")
                extra_store.close()
                linked = await session.call_tool(
                    "project_link",
                    {"project": "Product launch", "memory_id": extra["id"], "kind": "decision"},
                )
                link_data = json.loads(linked.content[0].text)
                assert link_data["memory_id"] == extra["id"]
                updated = await session.call_tool("project_brief", {"project": "Product launch"})
                assert f"memory-hub://memory/{extra['id']}" in updated.content[0].text

    asyncio.run(verify_mcp())
