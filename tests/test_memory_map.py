"""针对记忆关系图的 SQLite 关联查询冒烟测试。"""

from __future__ import annotations

from pathlib import Path

from memory_hub.memory_map import MemoryMapStore
from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore


def _node(graph: dict[str, object], kind: str, entity_id: int | str) -> dict[str, object]:
    return next(
        node
        for node in graph["nodes"]  # type: ignore[union-attr]
        if node["type"] == kind and node["entity_id"] == entity_id
    )


def test_memory_map_expands_saved_links_and_survives_reopen(tmp_path: Path) -> None:
    database = tmp_path / "memory-map.sqlite3"
    memories = MemoryStore(database)
    start = memories.add("整理设计讨论", title="设计讨论", tags=["共同方案", "回顾"])
    shared = memories.add("保存设计草案", title="设计草案", tags=["共同方案"])
    person_note_target = memories.add("记录交付日期", title="交付日期", tags=["日程"])
    knowledge_target = memories.add("记录独立的发布检查", title="发布检查", tags=["发布"])
    unrelated = memories.add("记录阳台植物浇水", title="植物养护", tags=["园艺"])

    people = PeopleStore(database)
    person = people.add("林晓")
    people.link_memory(person["id"], start["id"])
    people.link_memory(person["id"], shared["id"])
    people.note(person["id"], "确认交付日期", memory_ids=[person_note_target["id"]])
    memories.add_knowledge_link(start["id"], knowledge_target["id"], "后续发布检查")

    maps = MemoryMapStore(database)
    graph = maps.expand("memory", start["id"])
    assert graph is not None
    assert graph["focus"]["entity_id"] == start["id"]  # type: ignore[index]
    assert _node(graph, "tag", "共同方案")["href"] == "/?tag=%E5%85%B1%E5%90%8C%E6%96%B9%E6%A1%88"
    person_node = _node(graph, "person", person["id"])
    assert person_node["href"] == "/people?name=%E6%9E%97%E6%99%93"
    assert _node(graph, "memory", knowledge_target["id"])["href"] == (
        f"/records/{knowledge_target['id']}"
    )
    assert not any(
        node["type"] == "memory" and node["entity_id"] == unrelated["id"]
        for node in graph["nodes"]  # type: ignore[union-attr]
    )

    edge_types = {
        (edge["type"], edge["source"], edge["target"])
        for edge in graph["edges"]  # type: ignore[union-attr]
    }
    assert (
        ("related", f"memory:{start['id']}", f"memory:{shared['id']}") in edge_types
        and any(
            node["id"] == f"memory:{shared['id']}"
            for node in graph["nodes"]  # type: ignore[union-attr]
        )
    )
    assert ("tag", "memory:" + str(start["id"]), "tag:共同方案") in edge_types
    assert ("person", "memory:" + str(start["id"]), f"person:{person['id']}") in edge_types
    assert (
        "knowledge",
        "memory:" + str(start["id"]),
        "memory:" + str(knowledge_target["id"]),
    ) in edge_types

    tag_graph = maps.expand("tag", "共同方案")
    assert tag_graph is not None
    assert {
        node["entity_id"]
        for node in tag_graph["nodes"]  # type: ignore[union-attr]
        if node["type"] == "memory"
    } == {start["id"], shared["id"]}

    person_graph = maps.expand("person", person["id"])
    assert person_graph is not None
    person_memory_ids = {
        node["entity_id"]
        for node in person_graph["nodes"]  # type: ignore[union-attr]
        if node["type"] == "memory"
    }
    assert {start["id"], shared["id"], person_note_target["id"]} <= person_memory_ids

    maps.close()
    reopened = MemoryMapStore(database)
    restored = reopened.expand("memory", start["id"])
    assert restored is not None
    assert {node["id"] for node in restored["nodes"]} == {
        node["id"] for node in graph["nodes"]  # type: ignore[union-attr]
    }
    assert {
        (edge["source"], edge["target"], edge["type"])
        for edge in restored["edges"]  # type: ignore[union-attr]
    } == {(source, target, kind) for kind, source, target in edge_types}
    reopened.close()
    people.memories.close()
    memories.close()
