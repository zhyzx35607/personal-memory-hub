from __future__ import annotations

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

    promoted = inbox.promote(captured["id"])
    assert promoted is not None
    assert promoted["tags"] == ["decision", "work"]
    assert inbox.get(captured["id"])["status"] == "promoted"
    assert inbox.get(captured["id"])["memory_id"] == promoted["id"]
    assert any(item["id"] == promoted["id"] for item in inbox.memories.search("backup policy"))

    archived = inbox.capture("An item to set aside")
    inbox.archive(archived["id"])
    assert inbox.get(archived["id"])["status"] == "archived"
    assert archived["id"] not in [item["id"] for item in inbox.review("today")]
    inbox.close()


def test_capture_url_and_in_memory_database() -> None:
    inbox = InboxStore(":memory:")
    item = inbox.capture("https://example.com/decision", source="browser")
    assert item["source_url"] == "https://example.com/decision"
    assert item["source"] == "browser"
    assert inbox.review("today")[0]["id"] == item["id"]
    inbox.close()
