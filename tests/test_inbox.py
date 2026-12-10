from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from memory_hub.inbox import InboxStore


def test_capture_review_promote_and_archive_share_searchable_sqlite(tmp_path) -> None:
    database = tmp_path / "inbox.sqlite3"
    inbox = InboxStore(database)
    regular_memory = inbox.memories.add("Decide on the new backup policy", tags=["work"])
    inbox.memories.add("Decide on the new backup policy", record_type="inbox")
    captured = inbox.capture(
        "Decide on the new backup policy",
        tags=["Work", "decision"],
        source="meeting",
        captured_at=f"{date.today().isoformat()}T09:00:00+00:00",
    )

    review = inbox.review("today")
    assert [item["id"] for item in review] == [captured["id"]]
    assert review[0]["tags"] == ["decision", "work"]
    assert [item["id"] for item in review[0]["related_memories"]] == [regular_memory["id"]]

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: inbox.promote(captured["id"]), range(2)))
    promoted = results[0]
    assert promoted is not None
    assert results[1]["id"] == promoted["id"]
    assert promoted["tags"] == ["decision", "work"]
    assert inbox.get(captured["id"])["status"] == "promoted"
    assert inbox.get(captured["id"])["memory_id"] == promoted["id"]
    assert any(item["id"] == promoted["id"] for item in inbox.memories.search("backup policy"))

    archived = inbox.capture("An item to set aside")
    inbox.archive(archived["id"])
    assert inbox.get(archived["id"])["status"] == "archived"
    assert archived["id"] not in [item["id"] for item in inbox.review("today")]
    inbox.close()


def test_related_memories_match_shared_terms(tmp_path) -> None:
    inbox = InboxStore(tmp_path / "related.sqlite3")
    memory = inbox.memories.add("Backup schedule approved by finance.")
    inbox.capture("Should we revise the backup schedule?")

    review = inbox.review("today")

    suggestions = review[0]["related_memories"]
    assert any(item["id"] == memory["id"] for item in suggestions)
    inbox.close()


def test_capture_url_and_in_memory_database() -> None:
    inbox = InboxStore(":memory:")
    item = inbox.capture("https://example.com/decision", source="browser")
    assert item["source_url"] == "https://example.com/decision"
    assert item["source"] == "browser"
    assert inbox.review("today")[0]["id"] == item["id"]
    inbox.close()


def test_promotion_preserves_capture_date_for_search() -> None:
    inbox = InboxStore(":memory:")
    item = inbox.capture(
        "Decide on the backup policy",
        tags=["work"],
        captured_at="2024-02-03T09:30:00+00:00",
    )

    memory = inbox.promote(item["id"])

    assert memory is not None
    assert memory["created_at"] == "2024-02-03T09:30:00+00:00"
    assert memory["tags"] == ["work"]
    matches = inbox.memories.search("backup policy", after="2024-02-03", before="2024-02-03")
    assert [result["id"] for result in matches] == [memory["id"]]
    inbox.close()


def test_list_batch_tag_and_discard_open_captures() -> None:
    inbox = InboxStore(":memory:")
    first = inbox.capture("First quick thought", tags=["idea"])
    second = inbox.capture("https://example.com/quick-link")
    with inbox._connection() as connection:
        connection.execute(
            "UPDATE inbox_items SET updated_at = '2000-01-01T00:00:00+00:00'"
        )

    listed = inbox.list_items()
    assert [item["id"] for item in listed] == [second["id"], first["id"]]
    assert inbox.summary() == {"open_count": 2, "recent": listed[:3]}
    tagged = inbox.batch_tag([first["id"], second["id"]], ["later", "idea"])
    assert {item["id"]: item["tags"] for item in tagged} == {
        first["id"]: ["idea", "later"],
        second["id"]: ["idea", "later"],
    }
    assert all(item["updated_at"] > "2000-01-01T00:00:00+00:00" for item in tagged)
    assert inbox.discard(second["id"])
    assert not inbox.discard(second["id"])
    assert [item["id"] for item in inbox.list_items()] == [first["id"]]
    inbox.close()
