"""Focused functional checks for timeline ranking and browser navigation."""

from __future__ import annotations

import json
import sqlite3
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from memory_hub.people import PeopleStore
from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_phrase_ranking_date_range_and_linked_filters(tmp_path: Path) -> None:
    database = tmp_path / "search.sqlite3"
    store = MemoryStore(database)
    broad = store.add(
        "We debated the launch plan extensively before choosing a decision.",
        project="demo",
        people=["Ada Lovelace"],
        record_type="inbox",
    )
    exact = store.add(
        "Launch decision approved for the demo.",
        project="demo",
        people=["Ada Lovelace"],
    )
    store.add("Launch decision for another project.", project="other")
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE notes SET created_at = '2025-03-04T12:00:00+00:00' WHERE id = ?", (broad["id"],))
        connection.execute("UPDATE notes SET created_at = '2025-03-05T12:00:00+00:00' WHERE id = ?", (exact["id"],))

    ranked = store.search("launch decision", project="demo", person="ada lovelace")
    assert [record["id"] for record in ranked] == [exact["id"], broad["id"]]
    assert ranked[0]["matched_fields"] == ["content"]
    assert ranked[0]["matched_terms"] == ["launch", "decision"]
    assert [record["id"] for record in store.search(
        "What was the launch decision?", project="demo"
    )] == [exact["id"], broad["id"]]

    filtered = store.search(
        "launch decision", project="DEMO", person="Ada Lovelace",
        after="2025-03-05", before="2025-03-05",
    )
    assert [record["id"] for record in filtered] == [exact["id"]]
    timeline = store.search_timeline(
        "launch decision", project="demo", person="Ada Lovelace",
        after="2025-03-05", before="2025-03-05",
    )
    card = timeline["groups"][0]["results"][0]
    assert card["neighbors"][0]["id"] == broad["id"]


def test_browser_api_and_source_record_navigation(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "browser.sqlite3")
    record = store.add("Launch decision for the demo.", project="demo")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/timeline?q=launch+decision&project=demo") as response:
            timeline = json.load(response)
        assert timeline["groups"][0]["results"][0]["source_action"]["href"] == f"/records/{record['id']}"

        with urlopen(base + f"/api/records/{record['id']}") as response:
            assert json.load(response)["content"] == "Launch decision for the demo."
        with urlopen(base + f"/records/{record['id']}") as response:
            assert "Source record" in response.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_browser_context_pack_preview_save_and_markdown_export(tmp_path: Path) -> None:
    database = tmp_path / "browser-context-pack.sqlite3"
    store = MemoryStore(database)
    first = store.add("First project memory.", title="First", source_url="https://example.com/first")
    second = store.add("Second project memory.", title="Second")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    payload = {
        "name": "Browser brief",
        "memory_ids": [second["id"], first["id"]],
        "sections": {"background": "Edited browser background."},
        "word_target": 250,
    }
    headers = {"Content-Type": "application/json"}
    try:
        with urlopen(base + "/") as response:
            assert "Context packs" in response.read().decode("utf-8")
        preview_request = Request(
            base + "/api/context-packs/preview", data=json.dumps(payload).encode(), headers=headers
        )
        with urlopen(preview_request) as response:
            preview = json.load(response)["markdown"]
        assert preview.index("[Second](/records/") < preview.index("[First](/records/")

        save_request = Request(
            base + "/api/context-packs", data=json.dumps(payload).encode(), headers=headers
        )
        with urlopen(save_request) as response:
            saved = json.load(response)
        with urlopen(base + f"/api/context-packs/{saved['id']}/markdown") as response:
            exported = response.read().decode("utf-8")
        assert saved["markdown"] == preview == exported
        assert "Edited browser background." in exported
        assert "https://example.com/first" in exported
        assert store.get(first["id"])["content"] == "First project memory."
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_search_follows_existing_person_and_project_links(tmp_path: Path) -> None:
    database = tmp_path / "linked-records.sqlite3"
    memories = MemoryStore(database)
    record = memories.add("The planning record is ready for review.")
    people = PeopleStore(database)
    person = people.add("Ada Lovelace")
    people.note(person["id"], "We discussed the Redwood migration decision.", memory_ids=[record["id"]])
    projects = ProjectStore(database)
    project = projects.create("Website launch")
    projects.link(project["id"], record["id"], "decision")

    by_person_name = memories.search("Ada Lovelace")
    by_person_note = memories.search("Redwood migration")
    by_project_name = memories.search("Website launch")
    by_linked_filters = memories.search(
        "planning review", person="ada lovelace", project="website launch"
    )

    assert [item["id"] for item in by_person_name] == [record["id"]]
    assert by_person_note[0]["snippet"].startswith("Context: Ada Lovelace:")
    assert [item["id"] for item in by_project_name] == [record["id"]]
    assert by_linked_filters[0]["people"] == ["Ada Lovelace"]
    assert by_linked_filters[0]["projects"] == ["Website launch"]
