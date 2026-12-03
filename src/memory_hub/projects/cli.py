"""Command-line interface for project briefs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore, default_db_path


def _common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true", default=argparse.SUPPRESS,
                        help="print results as JSON")


def add_project_parser(subparsers: Any, name: str = "project") -> argparse.ArgumentParser:
    """Register the same project commands under memory-hub and this module."""
    project = subparsers.add_parser(name, help="organize memories into project briefs")
    add_project_actions(project)
    return project


def add_project_actions(project: argparse.ArgumentParser) -> None:
    actions = project.add_subparsers(dest="project_action", required=True)

    create = actions.add_parser("create", help="create a project")
    create.add_argument("name", help="project name")
    _common_options(create)

    link = actions.add_parser("link", help="attach an existing memory to a project")
    link.add_argument("project", help="project name or ID")
    link.add_argument("memory_id", type=int, help="existing memory ID")
    link.add_argument("--kind", required=True, choices=("decision", "question", "next_step", "next-step"))
    _common_options(link)

    note = actions.add_parser("note", help="add a project-only note")
    note.add_argument("project", help="project name or ID")
    note.add_argument("text", nargs="+", help="note text")
    _common_options(note)

    resolve = actions.add_parser("resolve", help="resolve an open question or next step")
    resolve.add_argument("project", help="project name or ID")
    resolve.add_argument("item_id", type=int, help="project item ID")
    _common_options(resolve)

    listing = actions.add_parser("list", help="list active projects")
    _common_options(listing)

    brief = actions.add_parser("brief", help="show or export a project brief")
    brief.add_argument("project", help="project name or ID")
    brief.add_argument("--format", choices=("text", "markdown"), default="text")
    brief.add_argument("--out", type=Path, help="write the brief to this file")
    _common_options(brief)

    demo = actions.add_parser("demo", help="create a real SQLite project and sample brief")
    demo.add_argument("--out", type=Path, help="write the Markdown brief to this file")
    _common_options(demo)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m memory_hub.projects",
                                     description="Organize memories into durable project briefs")
    parser.add_argument("--db", dest="db_path", default=None, help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true", default=False,
                        help="print results as JSON")
    add_project_actions(parser)
    return parser


def run_project(args: argparse.Namespace) -> int:
    action = args.project_action
    db_path = getattr(args, "db_path", None) or default_db_path()
    try:
        if action == "demo":
            _run_demo(db_path, getattr(args, "out", None))
            return 0
        store = ProjectStore(db_path)
        try:
            if action == "create":
                result = store.create(args.name)
                _print(result, args, f"Created project {result['name']} (#{result['id']}).")
            elif action == "link":
                result = store.link(args.project, args.memory_id, args.kind)
                _print(result, args,
                       f"Linked memory #{result['memory_id']} to {args.project} as {result['kind']} (item #{result['id']}).")
            elif action == "note":
                result = store.add_note(args.project, " ".join(args.text))
                _print(result, args, f"Added project note (item #{result['id']}).")
            elif action == "resolve":
                result = store.resolve(args.project, args.item_id)
                _print(result, args, f"Resolved item #{result['id']}.")
            elif action == "list":
                result = store.list_active()
                _print(result, args, "\n".join(f"#{item['id']}  {item['name']}" for item in result)
                       if result else "No active projects.")
            elif action == "brief":
                result = store.brief(args.project, format=args.format)
                if args.out:
                    args.out.expanduser().parent.mkdir(parents=True, exist_ok=True)
                    args.out.expanduser().write_text(result, encoding="utf-8")
                    if not getattr(args, "json_output", False):
                        print(f"Wrote {args.format} project brief to {args.out}.")
                _print(result, args, result)
            else:
                raise ValueError(f"unknown project action: {action}")
        finally:
            store.close()
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _print(value: object, args: argparse.Namespace, readable: str) -> None:
    if getattr(args, "json_output", False):
        print(json.dumps(value, ensure_ascii=False, indent=2))
    else:
        print(readable)


def _run_demo(db_path: str | Path, out: Path | None) -> None:
    memories = MemoryStore(db_path)
    store = ProjectStore(db_path)
    try:
        project_name = "Product launch"
        active_projects = store.list_active()
        if any(item["name"].casefold() == project_name.casefold() for item in active_projects):
            project = next(item for item in active_projects if item["name"].casefold() == project_name.casefold())
        else:
            project = store.create(project_name)

        examples = [
            ("Launch scope", "We will launch the first release to the English-speaking market."),
            ("Support coverage", "Who will cover customer support during launch week?"),
            ("Release checklist", "Confirm analytics events and finish the release checklist."),
        ]
        existing = {note["title"]: note for note in memories.search(tag="project-demo", limit=500)}
        notes: dict[str, dict[str, Any]] = {}
        for title, content in examples:
            note = existing.get(title)
            if note is None or note["content"] != content:
                note = memories.add(content, tags=["project-demo"], title=title)
            notes[title] = note

        current = store.get(project["id"])
        linked = {item["memory_id"] for item in current["items"]}
        for title, kind in (("Launch scope", "decision"), ("Support coverage", "question"),
                            ("Release checklist", "next_step")):
            if notes[title]["id"] not in linked:
                store.link(project["id"], notes[title]["id"], kind)
        current = store.get(project["id"])
        if not any(item["kind"] == "note" for item in current["items"]):
            store.add_note(project["id"], "The brief stays in SQLite and can be reopened from any CLI session.")
        markdown = store.brief(project["id"], format="markdown")
        if out:
            output = out.expanduser()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(markdown, encoding="utf-8")
            print(f"Wrote Markdown project brief to {output}.")
        print(f"Demo project #{project['id']}: {project['name']}")
        for title, note in notes.items():
            print(f"Memory #{note['id']}: {title}")
        print(markdown, end="")
    finally:
        store.close()
        memories.close()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_project(args)


if __name__ == "__main__":
    raise SystemExit(main())
