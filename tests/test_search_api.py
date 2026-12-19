"""Focused functional checks for timeline ranking and browser navigation."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from memory_hub.people import PeopleStore
from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def _correct_memory(database: Path, memory_id: int, content: str) -> None:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    result = subprocess.run(
        [
            sys.executable, "-m", "memory_hub", "--db", str(database),
            "correct", "--id", str(memory_id),
        ],
        cwd=ROOT,
        env=environment,
        input=f"{content}\n是\n",
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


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


def test_api_search_keeps_expired_records_and_returns_expiry_date(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "expired-search.sqlite3")
    record = store.add(
        "The archived migration decision remains searchable.",
        title="Archived migration",
        expires_on="2001-02-03",
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(
            f"http://127.0.0.1:{server.server_port}/api/search?q=archived+migration"
        ) as response:
            results = json.load(response)["results"]

        assert [result["id"] for result in results] == [record["id"]]
        assert results[0]["expires_on"] == "2001-02-03"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_api_search_returns_only_the_current_corrected_memory(tmp_path: Path) -> None:
    database = tmp_path / "corrected-search.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "North Shore trail group meets at the east entrance.",
        title="North Shore trail meetup",
    )
    store.close()
    corrected_content = "North Shore trail group meets at the west entrance."
    _correct_memory(database, int(original["id"]), corrected_content)

    store = MemoryStore(database)
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/search?q=north+shore+trail") as response:
            results = json.load(response)["results"]
        assert len(results) == 1
        assert results[0]["id"] != original["id"]
        assert results[0]["content"] == corrected_content

        with urlopen(base + "/api/search?q=east+entrance") as response:
            outdated_results = json.load(response)["results"]
        assert outdated_results == []

        with urlopen(base + "/api/timeline?q=north+shore+trail") as response:
            timeline = json.load(response)
        timeline_cards = [
            card for group in timeline["groups"] for card in group["results"]
        ]
        assert [card["id"] for card in timeline_cards] == [results[0]["id"]]
        assert all(
            neighbor["id"] != original["id"]
            for card in timeline_cards
            for neighbor in card.get("neighbors", [])
        )

        with urlopen(base + f"/api/records/{original['id']}") as response:
            historical = json.load(response)
        assert historical["content"] == (
            "North Shore trail group meets at the east entrance."
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_browser_api_and_source_record_navigation(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "browser.sqlite3")
    record = store.add(
        "Launch decision for the demo.", project="demo", people=["Ada Lovelace"]
    )
    store.add("Launch decision for another demo.", project="demo", people=["Grace Hopper"])
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(
            base + "/api/timeline?q=launch+decision&person=Ada+Lovelace"
        ) as response:
            timeline = json.load(response)
        assert [
            memory["id"]
            for group in timeline["groups"]
            for memory in group["results"]
        ] == [record["id"]]
        assert timeline["groups"][0]["results"][0]["source_action"]["href"] == f"/records/{record['id']}"

        with urlopen(base + f"/api/records/{record['id']}") as response:
            assert json.load(response)["content"] == "Launch decision for the demo."
        with urlopen(base + f"/records/{record['id']}") as response:
            assert "来源记录" in response.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_browser_duplicate_review_merge_search_and_keep(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "duplicates.sqlite3")
    first = store.add(
        "Rotate the archive backup each Friday and verify a restore from the saved copy.",
        title="Friday archive backup",
        tags=["operations"],
        source_url="https://example.com/backup-runbook",
    )
    second = store.add(
        "Each Friday, rotate the archive backup and verify restoring the saved copy.",
        title="Archive backup on Friday",
        tags=["backup"],
        source_url="https://example.com/restore-checklist",
    )
    keep_first = store.add(
        "The product review meeting is held each Monday morning in room Cedar.",
        title="Monday product review",
    )
    keep_second = store.add(
        "Every Monday morning, hold the product review meeting in room Cedar.",
        title="Product review on Monday",
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Content-Type": "application/json"}
    try:
        with urlopen(base + "/duplicates") as response:
            page = response.read().decode("utf-8")
        assert "相似记忆审阅" in page
        assert "完整原文" in page
        assert 'id="duplicate-filter-form"' in page
        assert "#duplicate-filters" not in page
        assert 'id="duplicate-search"' in page
        assert 'id="duplicate-tag"' in page
        with urlopen(base + "/api/duplicates") as response:
            groups = json.load(response)
        archive_group = next(
            group
            for group in groups
            if {record["id"] for record in group["records"]} == {first["id"], second["id"]}
        )
        archive_records = {record["id"]: record for record in archive_group["records"]}
        assert "saved copy" in archive_records[first["id"]]["content"]
        assert "restoring the saved copy" in archive_records[second["id"]]["content"]
        assert len(archive_group["similar_content"]) == 2
        assert all("saved copy" in excerpt for excerpt in archive_group["similar_content"])

        with urlopen(base + "/api/duplicates?q=archive") as response:
            searched_groups = json.load(response)
        assert searched_groups
        assert all(
            all("archive" in (record["title"] + " " + record["content"]).casefold()
                for record in group["records"])
            for group in searched_groups
        )
        with urlopen(base + "/api/duplicates?tag=operations") as response:
            tagged_groups = json.load(response)
        assert any(
            {record["id"] for record in group["records"]} == {first["id"], second["id"]}
            for group in tagged_groups
        )
        assert all(
            any("operations" in record["tags"] for record in group["records"])
            for group in tagged_groups
        )

        final_content = "Every Friday, rotate the archive backup and verify a restore from the saved copy."
        merge = Request(
            base + "/api/duplicates/merge",
            data=json.dumps({
                "keep_id": first["id"], "merge_ids": [second["id"]], "content": final_content,
            }).encode(),
            headers=headers,
        )
        with urlopen(merge) as response:
            merged = json.load(response)
        assert merged["record"]["content"] == final_content
        assert set(merged["record"]["tags"]) == {"operations", "backup"}

        with urlopen(base + f"/api/records/{first['id']}") as response:
            detail = json.load(response)
        source_text = json.dumps(detail["merged_sources"])
        assert "Rotate the archive backup each Friday" in source_text
        assert "Each Friday, rotate the archive backup" in source_text
        assert "https://example.com/backup-runbook" in source_text
        assert "https://example.com/restore-checklist" in source_text
        with urlopen(base + "/api/search?q=archive+Friday+backup") as response:
            search = json.load(response)
        assert [record["id"] for record in search["results"]] == [first["id"]]

        keep = Request(
            base + "/api/duplicates/keep",
            data=json.dumps({"ids": [keep_first["id"], keep_second["id"]]}).encode(),
            headers=headers,
        )
        with urlopen(keep) as response:
            assert json.load(response)["kept_ids"] == [keep_first["id"], keep_second["id"]]
        with urlopen(base + "/api/duplicates") as response:
            remaining = json.load(response)
        assert not any(
            {record["id"] for record in group["records"]}
            == {keep_first["id"], keep_second["id"]}
            for group in remaining
        )
        with urlopen(base + "/api/search?q=product+review+Monday+morning") as response:
            kept_search = json.load(response)
        assert {record["id"] for record in kept_search["results"]} >= {
            keep_first["id"], keep_second["id"],
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_duplicate_review_filters_keep_full_comparison_pair(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "duplicate-filters.sqlite3")
    first = store.add(
        "Every Friday, rotate the cedar archive backup and verify a restore from the saved copy.",
        title="Cedar archive rotation",
        tags=["operations"],
    )
    second = store.add(
        "Rotate the cedar archive backup each Friday, then verify restoring the saved copy.",
        title="Friday backup verification",
        tags=["runbook"],
    )
    other_first = store.add(
        "Water the balcony herbs every Wednesday and check the soil before adding more water.",
        title="Balcony herb care",
        tags=["garden"],
    )
    store.add(
        "Each Wednesday, check the balcony herb soil and water the plants only when dry.",
        title="Wednesday watering check",
        tags=["garden"],
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/duplicates") as response:
            page = response.read().decode("utf-8")
        assert 'name="q"' in page
        assert 'name="tag"' in page
        assert "snippet_left" in page and "snippet_right" in page

        filtered_groups = []
        for query in ({"q": "cedar"}, {"tag": "runbook"}):
            with urlopen(base + "/api/duplicates?" + urlencode(query)) as response:
                filtered_groups.append(json.load(response))
        expected = {first["id"], second["id"]}
        for groups in filtered_groups:
            assert len(groups) == 1
            group = groups[0]
            assert {record["id"] for record in group["records"]} == expected
            assert group["snippet_left"] and group["snippet_right"]
        assert all(other_first["id"] not in {
            record["id"] for record in groups[0]["records"]
        } for groups in filtered_groups)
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
            assert "上下文包" in response.read().decode("utf-8")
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
    assert by_person_note[0]["matched_fields"] == ["linked_context"]
    assert by_person_note[0]["snippet"] == ""
    assert [item["id"] for item in by_project_name] == [record["id"]]
    assert by_linked_filters[0]["people"] == ["Ada Lovelace"]
    assert by_linked_filters[0]["projects"] == ["Website launch"]

    server = HTTPServer(("127.0.0.1", 0), create_handler(memories))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(
            f"http://127.0.0.1:{server.server_port}/api/search?q=Redwood+migration"
        ) as response:
            result = json.load(response)["results"][0]
        assert result["id"] == record["id"]
        assert result["matched_fields"] == ["linked_context"]
        assert result["snippet"] == ""
        assert result["content"] == "The planning record is ready for review."
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
