"""Tests for breadth-first knowledge-link traversal in the memory store."""

from __future__ import annotations

import pytest

from memory_hub.store import MemoryStore


def test_browse_knowledge_links_returns_shortest_paths_in_stable_order() -> None:
    store = MemoryStore(":memory:")
    start = store.add("起点内容", title="起点")
    alpha = store.add("甲节点内容", title="甲节点")
    beta = store.add("乙节点内容", title="乙节点")
    common = store.add("汇合节点内容", title="汇合节点")
    far = store.add("远端节点内容", title="远端节点")

    store.add_knowledge_link(start["id"], beta["id"])
    store.add_knowledge_link(start["id"], alpha["id"])
    store.add_knowledge_link(alpha["id"], common["id"])
    store.add_knowledge_link(beta["id"], common["id"])
    store.add_knowledge_link(common["id"], far["id"])

    assert store.browse_knowledge_links(start["id"], depth=3) == [
        {"id": alpha["id"], "title": "甲节点", "depth": 1, "path": [start["id"], alpha["id"]]},
        {"id": beta["id"], "title": "乙节点", "depth": 1, "path": [start["id"], beta["id"]]},
        {
            "id": common["id"],
            "title": "汇合节点",
            "depth": 2,
            "path": [start["id"], alpha["id"], common["id"]],
        },
        {
            "id": far["id"],
            "title": "远端节点",
            "depth": 3,
            "path": [start["id"], alpha["id"], common["id"], far["id"]],
        },
    ]
    store.close()


def test_browse_knowledge_links_returns_empty_for_unlinked_or_missing_memory() -> None:
    store = MemoryStore(":memory:")
    unlinked = store.add("没有关联的记忆", title="无关联")

    assert store.browse_knowledge_links(unlinked["id"]) == []
    assert store.browse_knowledge_links(999) == []
    store.close()


@pytest.mark.parametrize("depth", [0, -1, True, False, 1.5, "2", None])
def test_browse_knowledge_links_rejects_non_positive_integer_depth(depth: object) -> None:
    store = MemoryStore(":memory:")

    with pytest.raises(ValueError, match="深度"):
        store.browse_knowledge_links(1, depth=depth)  # type: ignore[arg-type]

    store.close()
