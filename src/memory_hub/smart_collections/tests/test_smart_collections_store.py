"""智能集合的持久化功能检查。"""

from pathlib import Path

from memory_hub.smart_collections import SmartCollectionStore
from memory_hub.store import MemoryStore


def test_collection_conditions_survive_restart_and_delete_keeps_memories(tmp_path: Path) -> None:
    db_path = tmp_path / "memory.sqlite3"
    memories = MemoryStore(db_path)
    saved_memory = memories.add("包含模型关键词的研究记忆", title="研究")
    collections = SmartCollectionStore(memory_store=memories)
    collection = collections.create(
        "机器学习",
        {"q": "模型", "tags": ["研究", "技术", "研究"], "after": "2025-01-01"},
    )
    identifier = collection["id"]
    assert collection["filters"] == {
        "q": "模型",
        "tag": ["研究", "技术"],
        "after": "2025-01-01",
    }
    collections.close()
    memories.close()

    reopened = SmartCollectionStore(db_path)
    updated = reopened.update(
        identifier,
        name="模型研究",
        filters={
            "q": "向量",
            "tag": ["研究"],
            "project": "基础设施",
            "source": "paper.pdf",
        },
    )
    assert updated is not None
    assert updated["name"] == "模型研究"
    assert updated["filters"] == {
        "q": "向量",
        "tag": ["研究"],
        "project": "基础设施",
        "source": "paper.pdf",
    }
    assert reopened.delete(identifier)
    assert reopened.get(identifier) is None
    assert not reopened.delete(identifier)
    assert reopened.memories.get(saved_memory["id"]) is not None
    reopened.close()
