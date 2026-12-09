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


def test_bundle_requires_at_least_one_memory() -> None:
    with pytest.raises(ValueError, match="至少选择一条记忆"):
        render_bundle([])
