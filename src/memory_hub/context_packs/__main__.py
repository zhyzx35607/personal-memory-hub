"""Command-line walkthrough for a persistent project context pack."""

from __future__ import annotations

import argparse
from pathlib import Path

from memory_hub.context_packs import ContextPackStore

_PROJECT = "Context Pack Demo Project"
_SYNTHETIC_MEMORIES = [
    ("Project background", "A local-first research notebook helps a small team prepare focused AI sessions.", "background"),
    ("Decision: source references", "Keep original notes unchanged and link every included fact back to its memory.", "decision"),
    ("Constraint: privacy", "Project notes stay in the local SQLite database; do not send them to third-party services.", "constraint"),
    ("Open question: sharing", "Should saved briefs support a team-shared format in a later release?", "question"),
]


def run_demo(database: Path, output: Path) -> dict[str, object]:
    """Seed, edit, restart, reopen, and export a pack from a real SQLite file."""
    database.parent.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    packs = ContextPackStore(database)
    try:
        existing = {
            str(note["title"]): note
            for note in packs.memories.search(
                "", project=_PROJECT, tags=["context-pack-demo"], limit=500
            )
        }
        selected = []
        for title, content, tag in _SYNTHETIC_MEMORIES:
            note = existing.get(title) or packs.memories.add(
                content,
                title=title,
                tags=["context-pack-demo", tag],
                project=_PROJECT,
                source_url=f"https://example.com/context-pack-demo/{tag}",
            )
            selected.append(int(note["id"]))
        existing_pack = packs.get("Context Pack Demo")
        saved = packs.save(
            "Context Pack Demo",
            selected,
            {
                "background": "The team is preparing a compact handoff for the next planning session.",
                "decisions": "",
                "constraints": "",
                "open_questions": "",
            },
            word_target=350,
            pack_id=existing_pack["id"] if existing_pack else None,
        )
        # Simulate an edit in the browser and persist that user-authored change separately.
        sections = dict(saved["sections"])
        sections["background"] = (
            "Edited project briefing: prepare a focused, source-linked handoff for the next planning session."
        )
        sections["decisions"] = "Keep the original memories intact; edit only this briefing text."
        pack_id = saved["id"]
        packs.save(saved["name"], selected, sections, word_target=350, pack_id=pack_id)
    finally:
        packs.close()

    # Recreate the stores to prove the saved pack survives an application restart.
    reopened = ContextPackStore(database)
    try:
        pack = reopened.get("Context Pack Demo")
        if pack is None:
            raise RuntimeError("demo pack did not persist")
        output.write_text(reopened.render(pack), encoding="utf-8")
        return {"database": str(database), "output": str(output), "pack": pack}
    finally:
        reopened.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m memory_hub.context_packs", description="演示上下文包的创建、修改和导出"
    )
    parser._actions[0].help = "显示此帮助信息并退出"
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="创建并导出已保存的上下文包")
    demo._actions[0].help = "显示此帮助信息并退出"
    demo.add_argument("--database", type=Path, required=True, help="SQLite 数据库路径")
    demo.add_argument("--out", type=Path, required=True, help="Markdown 输出路径")
    args = parser.parse_args(argv)
    result = run_demo(args.database, args.out)
    pack = result["pack"]
    print(f"Saved {pack['name']} (#{pack['id']}) with {len(pack['memory_ids'])} source memories")
    print(f"Database: {result['database']}")
    print(f"Exported saved Markdown: {result['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
