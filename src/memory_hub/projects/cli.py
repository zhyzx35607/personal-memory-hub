"""Command-line interface for project briefs."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore, default_db_path


def _common_options(parser: argparse.ArgumentParser) -> None:
    _set_help_text(parser)
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true", default=argparse.SUPPRESS,
                        help="以 JSON 格式输出")


def _set_help_text(parser: argparse.ArgumentParser) -> None:
    for action in parser._actions:
        if action.dest == "help":
            action.help = "显示此帮助信息并退出"


def add_project_parser(subparsers: Any, name: str = "project") -> argparse.ArgumentParser:
    """Register the same project commands under memory-hub and this module."""
    project = subparsers.add_parser(name, help="将记忆整理为项目简报")
    _set_help_text(project)
    add_project_actions(project)
    return project


def add_project_actions(project: argparse.ArgumentParser) -> None:
    actions = project.add_subparsers(dest="project_action", required=True)

    create = actions.add_parser("create", help="创建项目")
    create.add_argument("name", help="项目名称")
    _common_options(create)

    link = actions.add_parser("link", help="将现有记忆关联到项目")
    link.add_argument("project", help="项目名称或编号")
    link.add_argument("memory_id", type=int, help="现有记忆编号")
    link.add_argument("--kind", required=True, choices=("decision", "question", "next_step", "next-step"))
    _common_options(link)

    note = actions.add_parser("note", help="添加项目专属笔记")
    note.add_argument("project", help="项目名称或编号")
    note.add_argument("text", nargs="+", help="笔记文本")
    _common_options(note)

    resolve = actions.add_parser("resolve", help="解决一个待答问题或下一步事项")
    resolve.add_argument("project", help="项目名称或编号")
    resolve.add_argument("item_id", type=int, help="项目事项编号")
    _common_options(resolve)

    listing = actions.add_parser("list", help="列出进行中的项目")
    _common_options(listing)

    brief = actions.add_parser("brief", help="查看或导出项目简报")
    brief.add_argument("project", help="项目名称或编号")
    brief.add_argument("--format", choices=("text", "markdown"), default="text")
    brief.add_argument("--out", type=Path, help="将简报写入此文件")
    _common_options(brief)

    demo = actions.add_parser("demo", help="创建示例项目和简报并保存到 SQLite")
    demo.add_argument("--out", type=Path, help="将 Markdown 简报写入此文件")
    _common_options(demo)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m memory_hub.projects",
                                     description="将记忆整理为持久保存的项目简报")
    _set_help_text(parser)
    parser.add_argument("--db", dest="db_path", default=None, help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true", default=False,
                        help="以 JSON 格式输出")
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
