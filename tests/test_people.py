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

    ada = run_people(database, "add", "Ada Lovelace", "--alias", "Lady Ada", "--json")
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
    ada_page = json.loads(show.stdout)
    assert ada_page["notes"][0]["memories"][0]["id"] == ada_memory["id"]
    assert "Ada Lovelace" in ada_page["notes"][0]["source_memory"]["people"]
    alias_search = memory_store.search("launch timing", person="Lady Ada")
    assert [item["id"] for item in alias_search] == [ada_memory["id"]]
    alias_show = run_people(database, "show", "Lady Ada", "--json")
    assert alias_show.returncode == 0, alias_show.stderr
    assert json.loads(alias_show.stdout)["id"] == ada_id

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

                added_result = await session.call_tool(
                    "people_add",
                    {"name": "Katherine Johnson", "aliases": ["KJ"]},
                )
                added_person = json.loads(added_result.content[0].text)
                assert added_person["aliases"] == ["KJ"]
                matches_result = await session.call_tool("people_find", {"query": "KJ"})
                matches = json.loads(matches_result.content[0].text)
                assert [person["id"] for person in matches] == [added_person["id"]]
                note_result = await session.call_tool(
                    "person_note",
                    {
                        "person_id": added_person["id"],
                        "content": "Discussed next quarter's review",
                        "memory_ids": [grace_memory["id"]],
                    },
                )
                meeting_note = json.loads(note_result.content[0].text)["note"]
                assert meeting_note["source_ref"]["href"].startswith("/records/")
                lookup_result = await session.call_tool(
                    "person_lookup", {"name": "KJ"}
                )
                page = json.loads(lookup_result.content[0].text)
                assert page["notes"][0]["content"] == "Discussed next quarter's review"
                assert page["linked_memories"][0]["id"] == meeting_note["source_memory"]["id"]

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


def test_contact_remarks_and_topics_stay_with_person_after_reopen(tmp_path: Path) -> None:
    database = tmp_path / "contact-topics.sqlite3"
    people = PeopleStore(database)
    morgan = people.add("Morgan Chen", aliases=["Mo"], remarks="Prefers a short written agenda.")
    ada = people.add("Ada Lovelace")
    morgan_topic = people.add_topic(morgan["id"], "Ask how the new team is settling in")
    ada_topic = people.add_topic(ada["id"], "Follow up on the lecture notes")

    assert morgan_topic["completed"] is False
    assert ada_topic["completed"] is False
    assert people.complete_topic(morgan["id"], morgan_topic["id"])["completed"] is True
    assert people.complete_topic(ada["id"], morgan_topic["id"]) is None
    people.update("Mo", remarks="Ask before sharing the agenda.")
    people.close()

    reopened = PeopleStore(database)
    morgan_page = reopened.show("Mo")
    ada_page = reopened.show(ada["id"])

    assert morgan_page["remarks"] == "Ask before sharing the agenda."
    assert [(topic["content"], topic["completed"]) for topic in morgan_page["topics"]] == [
        ("Ask how the new team is settling in", True)
    ]
    assert [(topic["content"], topic["completed"]) for topic in ada_page["topics"]] == [
        ("Follow up on the lecture notes", False)
    ]
    reopened.close()
