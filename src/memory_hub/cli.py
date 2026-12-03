"""Command-line interface for Memory Hub."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

from memory_hub.projects.cli import add_project_parser, run_project
from memory_hub.store import MemoryStore, default_db_path


def _add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true", default=argparse.SUPPRESS,
                        help="print results as JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memory-hub", description="Capture and search local personal memories")
    parser.add_argument("--db", dest="db_path", default=None, help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true", default=False,
                        help="print results as JSON")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="save a note")
    add.add_argument("content", help="note text")
    add.add_argument("--title", help="optional note title")
    add.add_argument("--tag", "-t", action="append", default=[], help="tag to apply, repeatable")
    _add_common_options(add)

    search = commands.add_parser("search", help="search notes or list recent notes")
    search.add_argument("query", nargs="?", default="", help="words to find")
    search.add_argument("--tag", "-t", action="append", default=[], help="require this tag, repeatable")
    search.add_argument("--after", help="include notes created on or after YYYY-MM-DD")
    search.add_argument("--before", help="include notes created on or before YYYY-MM-DD")
    search.add_argument("--limit", type=int, default=20, help="maximum results (default: 20)")
    _add_common_options(search)

    show = commands.add_parser("show", help="show a note by ID")
    show.add_argument("id", help="note ID")
    _add_common_options(show)

    edit = commands.add_parser("edit", help="edit a note by ID")
    edit.add_argument("id", help="note ID")
    edit.add_argument("content", nargs="?", help="replacement note text")
    edit.add_argument("--text", "--content", dest="text", help="replacement note text")
    edit.add_argument("--title", help="replacement title")
    edit.add_argument("--clear-title", action="store_true", help="remove the title")
    edit.add_argument("--tag", "-t", action="append", default=None,
                      help="replace tags with these tags, repeatable")
    edit.add_argument("--clear-tags", action="store_true", help="remove all tags")
    _add_common_options(edit)

    delete = commands.add_parser("delete", help="delete a note by ID")
    delete.add_argument("id", help="note ID")
    _add_common_options(delete)

    markdown_import = commands.add_parser("import-markdown", aliases=["import"], help="import Markdown file(s)")
    markdown_import.add_argument("path", help="Markdown file or directory")
    markdown_import.add_argument("--tag", "-t", action="append", default=[], help="tag to add to every imported note")
    _add_common_options(markdown_import)

    demo = commands.add_parser("demo", help="run a guided example in a temporary database")

    people = commands.add_parser("people", help="manage people notes and follow-ups")
    people.add_argument("people_args", nargs=argparse.REMAINDER)

    add_project_parser(commands)

    mcp = commands.add_parser("mcp", help="serve the memory tools over MCP stdio")
    mcp.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite database path")
    return parser


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _format_note(note: dict[str, object]) -> str:
    tags = note["tags"]
    created = str(note["created_at"])
    try:
        created = datetime.fromisoformat(created).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    except ValueError:
        pass
    lines = [f"#{note['id']}  {created}"]
    if note["title"]:
        lines.append(f"Title: {note['title']}")
    lines.append(f"Tags: {', '.join(tags) if tags else 'none'}")
    lines.append("")
    lines.append(str(note["content"]))
    return "\n".join(lines)


def _print_result(value: object, json_output: bool) -> None:
    if json_output:
        _print_json(value)
    elif isinstance(value, dict):
        print(_format_note(value))
    elif isinstance(value, list):
        if not value:
            print("No notes found.")
            return
        print("\n\n".join(_format_note(note) for note in value))
    else:
        print(value)


def _run_demo() -> None:
    with tempfile.TemporaryDirectory(prefix="memory-hub-demo-") as directory:
        database = Path(directory) / "demo.sqlite3"
        store = MemoryStore(database)
        print("Memory Hub guided demo")
        print(f"Temporary SQLite database: {database}")
        print("\n1. Capture a useful detail")
        note = store.add("The staging deploy window is Tuesday at 10", tags=["work"])
        print(_format_note(note))
        print("\n2. Find it with full-text search")
        found = store.search("staging deploy")
        _print_result(found, False)
        print("\n3. Correct the note")
        edited = store.edit(note["id"], content="The staging deploy window is Tuesday at 10:30", tags=["work"])
        if edited:
            print(_format_note(edited))
        print("\n4. Remove the demo note")
        print(f"Deleted note #{note['id']}: {store.delete(note['id'])}")
        print("The temporary database will be removed when the demo ends.")


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "people":
        from memory_hub.people.__main__ import main as people_main

        return people_main(arguments[1:])

    parser = build_parser()
    args = parser.parse_args(arguments)
    if args.command == "demo":
        _run_demo()
        return 0
    if args.command == "people":
        from memory_hub.people.__main__ import main as people_main

        people_args = list(args.people_args)
        if args.db_path:
            people_args[:0] = ["--db", args.db_path]
        if args.json_output:
            people_args.insert(0, "--json")
        return people_main(people_args)
    db_path = getattr(args, "db_path", None) or default_db_path()
    if args.command == "mcp":
        try:
            from memory_hub.mcp_server import run_server
        except ImportError as error:
            print(f"error: MCP support could not be loaded: {error}", file=sys.stderr)
            return 2
        run_server(db_path)
        return 0
    if args.command == "project":
        return run_project(args)

    store = MemoryStore(db_path)
    try:
        if args.command == "add":
            result = store.add(args.content, tags=args.tag, title=args.title)
            _print_result(result, args.json_output)
        elif args.command == "search":
            result = store.search(args.query, tags=args.tag, after=args.after, before=args.before, limit=args.limit)
            _print_result(result, args.json_output)
        elif args.command == "show":
            result = store.get(args.id)
            if result is None:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
        elif args.command == "edit":
            if args.content is not None and args.text is not None:
                parser.error("provide replacement text either positionally or with --text, not both")
            content = args.text if args.text is not None else args.content
            if args.clear_tags and args.tag is not None:
                parser.error("use either --tag or --clear-tags")
            tags = [] if args.clear_tags else args.tag
            if content is None and args.title is None and not args.clear_title and tags is None:
                parser.error("provide content, --title, --tag, --clear-tags, or --clear-title")
            result = store.edit(args.id, content=content, tags=tags, title=args.title,
                                clear_title=args.clear_title)
            if result is None:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
        elif args.command == "delete":
            deleted = store.delete(args.id)
            if not deleted:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result({"id": int(args.id), "deleted": True}, args.json_output)
            if not args.json_output:
                print(f"Deleted note #{args.id}.")
        elif args.command in ("import-markdown", "import"):
            result = store.import_markdown(args.path, tags=args.tag)
            _print_result(result, args.json_output)
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
