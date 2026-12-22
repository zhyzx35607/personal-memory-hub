"""Checks source-based context lookup in the memory store."""

import pytest

from memory_hub.store import MemoryStore


def test_source_context_groups_exact_source_and_sorts_records(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context.sqlite3")
    source_url = "https://example.com/article"
    hit = store.add(
        "Original memory.",
        title="Original",
        source_url=source_url,
        created_at="2026-10-01T09:00:00+00:00",
    )
    older_tie = store.add(
        "First memory at the later timestamp.",
        source_url=source_url,
        created_at="2026-10-03T09:00:00+00:00",
    )
    newer_tie = store.add(
        "Second memory at the later timestamp.",
        source_url=source_url,
        created_at="2026-10-03T09:00:00+00:00",
    )
    store.add(
        "Different source URL.",
        source_url=f"{source_url}?view=full",
        created_at="2026-10-04T09:00:00+00:00",
    )
    store.add(
        "Same text in a different source field.",
        source_file=source_url,
        created_at="2026-10-05T09:00:00+00:00",
    )

    context = store.source_context(hit["id"])

    assert context is not None
    assert context["source_field"] == "source_url"
    assert context["source_value"] == source_url
    records = context["records"]
    assert [record["id"] for record in records] == [newer_tie["id"], older_tie["id"], hit["id"]]
    assert records == [store.get(memory["id"]) for memory in (newer_tie, older_tie, hit)]

    limited_context = store.source_context(hit["id"], limit=2)

    assert limited_context is not None
    assert [record["id"] for record in limited_context["records"]] == [
        newer_tie["id"], hit["id"]
    ]
    single_record_context = store.source_context(hit["id"], limit=1)
    assert single_record_context is not None
    assert [record["id"] for record in single_record_context["records"]] == [
        hit["id"]
    ]
    store.close()


def test_source_context_without_source_returns_only_the_hit(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-empty.sqlite3")
    hit = store.add("Memory without a source.", title="No source")
    store.add("Another memory without a source.")
    empty_source = store.add("Legacy record with an empty source value.")
    whitespace_source = store.add("Legacy record with a whitespace source value.")
    with store._connection() as connection:
        connection.execute(
            "UPDATE notes SET source_url = '' WHERE id = ?", (empty_source["id"],)
        )
        connection.execute(
            "UPDATE notes SET source_file = '   ' WHERE id = ?", (whitespace_source["id"],)
        )

    context = store.source_context(hit["id"])
    empty_context = store.source_context(empty_source["id"])
    whitespace_context = store.source_context(whitespace_source["id"])
    limited_context = store.source_context(hit["id"], limit=1)

    assert context == {
        "source_field": None,
        "source_value": None,
        "records": [store.get(hit["id"])],
    }
    assert empty_context == {
        "source_field": None,
        "source_value": None,
        "records": [store.get(empty_source["id"])],
    }
    assert whitespace_context == {
        "source_field": None,
        "source_value": None,
        "records": [store.get(whitespace_source["id"])],
    }
    assert limited_context == context
    store.close()


def test_source_context_uses_conversation_id_before_shared_export_file(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-conversations.sqlite3")
    source_file = "conversation-export.jsonl"
    hit = store.add(
        "First memory from one conversation.",
        source_file=source_file,
        source_conversation_id="conversation-a",
    )
    same_conversation = store.add(
        "Second memory from the same conversation.",
        source_file=source_file,
        source_conversation_id="conversation-a",
    )
    store.add(
        "Memory from another conversation in the same file.",
        source_file=source_file,
        source_conversation_id="conversation-b",
    )

    context = store.source_context(hit["id"])

    assert context is not None
    assert context["source_field"] == "source_conversation_id"
    assert context["source_value"] == "conversation-a"
    assert [record["id"] for record in context["records"]] == [
        same_conversation["id"], hit["id"]
    ]
    store.close()


def test_source_context_returns_none_for_missing_id(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-missing.sqlite3")

    assert store.source_context(100) is None
    assert store.source_context("not-a-memory-id") is None
    store.close()


def test_source_context_rejects_limits_outside_supported_range(tmp_path) -> None:
    store = MemoryStore(tmp_path / "source-context-limit.sqlite3")
    hit = store.add("Memory with a source.", source_url="https://example.com")

    with pytest.raises(ValueError):
        store.source_context(hit["id"], limit=0)
    with pytest.raises(ValueError):
        store.source_context(hit["id"], limit=501)
    store.close()
