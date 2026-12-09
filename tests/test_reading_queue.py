"""Functional checks for saved records in the reading queue."""

from __future__ import annotations

from pathlib import Path

import pytest

from memory_hub.reading_queue import ReadingQueueStore
from memory_hub.store import MemoryStore


def test_queue_saved_memory_and_bookmark_with_status_progress_and_review(tmp_path: Path) -> None:
    memories = MemoryStore(tmp_path / "memory.sqlite3")
    queue = ReadingQueueStore(memory_store=memories)
    note = memories.add("Research details", title="Research")
    bookmark, _ = memories.add_bookmark("Article", "https://example.org/article")

    assert queue.list() == []
    assert queue.add(note["id"])["status"] == "todo"
    queue.add(bookmark["id"])
    queue.update(note["id"], status="reading", progress=35, review="  记下核心观点  ")

    item = queue.get(note["id"])
    assert item is not None
    assert (item["status"], item["progress"], item["review"]) == (
        "reading",
        35,
        "记下核心观点",
    )
    assert item["title"] == "Research"
    assert [row["memory_id"] for row in queue.list(status="todo")] == [bookmark["id"]]
    assert [row["memory_id"] for row in queue.list(status="reading")] == [note["id"]]

    completed = queue.update(note["id"], status="done")
    assert (completed["status"], completed["progress"]) == ("done", 100)
    assert [row["memory_id"] for row in queue.list(status="done")] == [note["id"]]

    queue.close()
    memories.close()


def test_queue_rejects_invalid_updates_and_only_accepts_saved_records(tmp_path: Path) -> None:
    memories = MemoryStore(tmp_path / "memory.sqlite3")
    queue = ReadingQueueStore(memory_store=memories)
    saved = memories.add("Saved record")

    with pytest.raises(ValueError, match="找不到编号"):
        queue.add(saved["id"] + 1)
    with pytest.raises(ValueError, match="尚未加入"):
        queue.update(saved["id"], progress=10)

    queue.add(saved["id"])
    with pytest.raises(ValueError, match="状态"):
        queue.update(saved["id"], status="paused")
    with pytest.raises(ValueError, match="0 到 100"):
        queue.update(saved["id"], progress=101)
    with pytest.raises(ValueError, match="字符"):
        queue.update(saved["id"], review="x" * 1001)
    with pytest.raises(ValueError, match="状态"):
        queue.list(status="paused")

    queue.close()
    memories.close()
