from __future__ import annotations

import pytest

from memory_hub.markdown_bundle import render_bundle
from memory_hub.store import MemoryStore


def test_bundle_keeps_selected_memory_metadata_and_export_notes() -> None:
    store = MemoryStore(":memory:")
    first = store.add(
        "A short project decision.",
        tags=["roadmap", "launch"],
        title="Project decision",
        source_url="https://example.com/decision?view=full",
    )
    second = store.add_bookmark(
        "Reference", "https://example.com/reference", folder_path="Reading/Design"
    )[0]
    store.save_bookmark_note(second["id"], "Read this before the review.")

    markdown = render_bundle(
        [store.get(first["id"]), store.get(second["id"])],
        notes={
            first["id"]: "Keep this decision visible.",
            second["id"]: "Compare this page with the checklist.",
        },
        title="Project archive",
    )

    assert markdown.startswith("# Project archive\n")
    assert "## Project decision" in markdown
    assert "标签：launch、roadmap" in markdown
    assert "原始链接：https://example.com/decision?view=full" in markdown
    assert f"记忆编号：#{first['id']}" in markdown
    assert f"记录时间：{first['created_at']}" in markdown
    assert "Keep this decision visible." in markdown
    assert "## Reference" in markdown
    assert "原始链接：https://example.com/reference" in markdown
    assert "书签文件夹：Reading/Design" in markdown
    assert "网址：https://example.com/reference" not in markdown
    assert "书签标题：Reference" not in markdown
    assert "Read this before the review." in markdown
    assert "Compare this page with the checklist." in markdown
    assert markdown.count("Read this before the review.") == 1
    assert "A short project decision." in markdown
    store.close()


def test_bundle_includes_existing_source_fields_or_says_source_was_not_recorded() -> None:
    markdown = render_bundle([
        {
            "id": 7,
            "title": "虚构会话记录",
            "content": "下周先核对示例项目的测试清单。",
            "created_at": "2026-04-03T09:15:00+00:00",
            "source_file": "sample-export.json",
            "source_conversation_id": "fictional-conversation-7",
            "source_conversation_branch": "fictional-branch-2",
        },
        {
            "id": 8,
            "title": "无来源示例",
            "content": "这是没有来源标记的虚构记忆。",
            "created_at": "2026-04-04T10:20:00+00:00",
        },
    ])

    assert "记忆编号：#7" in markdown
    assert "记录时间：2026-04-03T09:15:00+00:00" in markdown
    assert "来源文件：sample-export.json" in markdown
    assert "来源会话：fictional-conversation-7" in markdown
    assert "来源分支：fictional-branch-2" in markdown
    assert "来源：未记录" in markdown
    assert "下周先核对示例项目的测试清单。" in markdown
    assert "这是没有来源标记的虚构记忆。" in markdown


def test_resolve_selected_memories_preserves_explicit_order_and_rejects_invalid_ids() -> None:
    from memory_hub.markdown_bundle import resolve_selected_memories

    records = {1: {"id": 1}, 2: {"id": 2}}
    assert resolve_selected_memories([2, 1], records.get) == [records[2], records[1]]
    with pytest.raises(ValueError, match="不能重复"):
        resolve_selected_memories([1, 1], records.get)
    with pytest.raises(ValueError, match="正整数"):
        resolve_selected_memories([True], records.get)
    with pytest.raises(LookupError, match="找不到记忆 #3"):
        resolve_selected_memories([3], records.get)


def test_bundle_requires_at_least_one_memory() -> None:
    with pytest.raises(ValueError, match="至少选择一条记忆"):
        render_bundle([])
