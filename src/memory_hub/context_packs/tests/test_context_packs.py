from __future__ import annotations

from pathlib import Path

from memory_hub.context_packs import ContextPackStore
from memory_hub.context_packs.__main__ import run_demo
from memory_hub.store import MemoryStore


def test_ordered_sources_and_manual_edits_survive_restart(tmp_path: Path) -> None:
    database = tmp_path / "packs.sqlite3"
    memories = MemoryStore(database)
    first = memories.add(
        "The first synthetic project fact.",
        title="First fact",
        project="Sample",
        source_url="https://example.com/first",
    )
    second = memories.add(
        "The second synthetic project fact.",
        title="Second fact",
        project="Sample",
    )
    pack_store = ContextPackStore(database)
    original = pack_store.save(
        "Sample brief",
        [second["id"], first["id"]],
        {"background": "Original memory text remains in its own record."},
        word_target=275,
    )
    sections = dict(original["sections"])
    sections["background"] = "My edited project background."
    sections["open_questions"] = "Can the next release support export?"
    pack_store.save(original["name"], original["memory_ids"], sections, 275, original["id"])
    pack_store.close()
    memories.close()

    reopened = ContextPackStore(database)
    try:
        saved = reopened.get("Sample brief")
        assert saved is not None
        assert saved["memory_ids"] == [second["id"], first["id"]]
        assert saved["sections"]["background"] == "My edited project background."
        assert saved["sections"]["open_questions"] == "Can the next release support export?"
        assert saved["word_target"] == 275
        assert saved["memories"][0]["content"] == "The second synthetic project fact."
        markdown = reopened.render(saved)
        assert markdown.index("[Second fact](/records/") < markdown.index("[First fact](/records/")
        assert "https://example.com/first" in markdown
        assert "target: about 275 words" in markdown
        assert reopened.memories.get(first["id"])["content"] == "The first synthetic project fact."
        short = reopened.save(saved["name"], saved["memory_ids"], saved["sections"], 25, saved["id"])
        compact_markdown = short["markdown"]
        assert "[Second fact](/records/" in compact_markdown
        assert "[First fact](/records/" in compact_markdown
        assert "The second synthetic project fact." not in compact_markdown
        assert "My edited project background." in compact_markdown
    finally:
        reopened.close()


def test_demo_exports_the_reopened_saved_pack(tmp_path: Path) -> None:
    database = tmp_path / "demo.sqlite"
    output = tmp_path / "project-context.md"
    result = run_demo(database, output)
    second_run = run_demo(database, output)

    assert database.is_file()
    assert output.read_text(encoding="utf-8") == second_run["pack"]["markdown"]
    assert second_run["pack"]["sections"]["background"].startswith("Edited project briefing:")
    assert result["pack"]["id"] == second_run["pack"]["id"]
    assert len(second_run["pack"]["memory_ids"]) == 4
    assert "Original source: https://example.com/context-pack-demo/decision" in output.read_text(
        encoding="utf-8"
    )
