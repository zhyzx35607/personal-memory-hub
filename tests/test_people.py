"""People CLI persistence and real MCP transport smoke coverage."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_people(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub.people", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def run_main_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub.cli", "people", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_people_cli_persists_linked_notes_for_mcp_lookup(tmp_path: Path) -> None:
    database = tmp_path / "people.sqlite3"
    memory_store = MemoryStore(database)
    ada_memory = memory_store.add("Discussed launch timing with Ada")
    grace_memory = memory_store.add("Reviewed the draft with Grace")

    ada = run_people(database, "add", "Ada Lovelace", "--json")
    grace = run_main_cli(database, "add", "Grace Hopper", "--json")
    assert ada.returncode == 0, ada.stderr
    assert grace.returncode == 0, grace.stderr
    ada_id = json.loads(ada.stdout)["id"]
    grace_id = json.loads(grace.stdout)["id"]

    ada_note = run_people(
        database,
        "note",
        str(ada_id),
        "Agreed to send Ada the launch outline",
        "--memory-id",
        str(ada_memory["id"]),
        "--follow-up",
        "2025-01-15",
        "--commitment",
        "Send launch outline",
        "--json",
    )
    grace_note = run_people(
        database,
        "note",
        str(grace_id),
        "Reviewed Grace's draft",
        "--memory-id",
        str(grace_memory["id"]),
        "--follow-up",
        "2025-01-16",
        "--commitment",
        "Share review notes",
        "--json",
    )
    assert ada_note.returncode == 0, ada_note.stderr
    assert grace_note.returncode == 0, grace_note.stderr
    ada_follow_up = json.loads(ada_note.stdout)["follow_up"]
    grace_follow_up = json.loads(grace_note.stdout)["follow_up"]

    agenda = run_people(database, "agenda", "--on", "2025-01-15", "--json")
    assert agenda.returncode == 0, agenda.stderr
    agenda_items = json.loads(agenda.stdout)
    assert [(item["id"], item["status"]) for item in agenda_items] == [
        (ada_follow_up["id"], "today"),
        (grace_follow_up["id"], "upcoming"),
    ]

    complete = run_people(database, "complete", str(ada_follow_up["id"]), "--json")
    assert complete.returncode == 0, complete.stderr
    assert json.loads(complete.stdout)["completed_at"] is not None
    show = run_people(database, "show", str(ada_id), "--json")
    assert show.returncode == 0, show.stderr
    assert json.loads(show.stdout)["notes"][0]["memories"][0]["id"] == ada_memory["id"]

    mcp_env = os.environ.copy()
    mcp_env["MEMORY_HUB_DB"] = str(database)
    params = StdioServerParameters(
        command="uv",
        args=["run", "--project", str(ROOT), "memory-hub", "mcp"],
        env=mcp_env,
    )

    async def retrieve_person() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                person_result = await session.call_tool("person", {"person_id": ada_id})
                person = json.loads(person_result.content[0].text)
                assert person["notes"][0]["content"] == "Agreed to send Ada the launch outline"
                assert person["memories"][0]["id"] == ada_memory["id"]

                agenda_result = await session.call_tool(
                    "follow_up_agenda", {"on": "2025-01-15"}
                )
                remaining = json.loads(agenda_result.content[0].text)
                assert [item["id"] for item in remaining] == [grace_follow_up["id"]]

    asyncio.run(retrieve_person())


def test_agenda_selects_overdue_and_excludes_completed_followups(tmp_path: Path) -> None:
    store = PeopleStore(tmp_path / "agenda.sqlite3")
    person = store.add("Ada Lovelace")
    overdue = store.note(
        person["id"], "Earlier promise", follow_up="2025-01-14", commitment="Send a draft"
    )["follow_up"]
    today = store.note(
        person["id"], "Today's promise", follow_up="2025-01-15", commitment="Share an update"
    )["follow_up"]
    upcoming = store.note(
        person["id"], "Later promise", follow_up="2025-01-16", commitment="Book a review"
    )["follow_up"]
    completed = store.note(
        person["id"], "Completed promise", follow_up="2025-01-13", commitment="Send a summary"
    )["follow_up"]
    store.complete(completed["id"])

    agenda = store.agenda(on="2025-01-15")

    assert [(item["id"], item["status"]) for item in agenda] == [
        (overdue["id"], "overdue"),
        (today["id"], "today"),
        (upcoming["id"], "upcoming"),
    ]
    moved = store.reschedule(upcoming["id"], "2025-01-15")
    assert moved["due_date"] == "2025-01-15"
    assert next(item for item in store.agenda("2025-01-15") if item["id"] == upcoming["id"])[
        "status"
    ] == "today"
    store.close()


def test_person_alias_search_uses_explicit_links_and_unlink_keeps_memory(tmp_path: Path) -> None:
    database = tmp_path / "person-links.sqlite3"
    memories = MemoryStore(database)
    memory = memories.add("The renewal plan is ready for review.")
    people = PeopleStore(database)
    person = people.add("Morgan Chen", aliases=["Mo"])

    linked = people.link_memory(person["id"], memory["id"])
    found = memories.search("renewal plan", person="Mo")
    page = people.show("Mo")

    assert linked["id"] == memory["id"]
    assert [item["id"] for item in found] == [memory["id"]]
    assert page["linked_memories"][0]["source_ref"]["href"] == f"/records/{memory['id']}"
    assert people.unlink_memory("Mo", memory["id"])
    assert memories.get(memory["id"])["content"] == "The renewal plan is ready for review."
    assert memories.search("renewal plan", person="Mo") == []
    people.close()
    memories.close()
