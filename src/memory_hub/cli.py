"""Command-line interface for Memory Hub."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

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
    add.add_argument("--person", action="append", default=[], help="link a person, repeatable")
    add.add_argument("--project", help="link a project")
    add.add_argument("--inbox", action="store_true", help="save as an inbox item")
    add.add_argument("--source-url", help="original source URL")
    _add_common_options(add)

    search = commands.add_parser("search", help="search memories and show their source context")
    search.add_argument("query", nargs="?", default="", help="natural-language phrase or keywords to find")
    search.add_argument("--tag", "-t", action="append", default=[], help="require this tag, repeatable")
    search.add_argument("--person", help="filter by linked person")
    search.add_argument("--project", help="filter by linked project")
    search.add_argument("--after", "--from", "--date-from", dest="after",
                        help="include memories on or after YYYY-MM-DD")
    search.add_argument("--before", "--to", "--date-to", dest="before",
                        help="include memories on or before YYYY-MM-DD")
    search.add_argument("--timeline", action="store_true",
                        help="group results by date and include neighboring events")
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

    commands.add_parser("demo", help="run a guided example in a temporary database")

    people = commands.add_parser("people", help="manage people notes and follow-ups")
    people.add_argument("people_args", nargs=argparse.REMAINDER)

    add_project_parser(commands)

    mcp = commands.add_parser("mcp", help="serve the memory tools over MCP stdio")
    mcp.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite database path")

    serve = commands.add_parser("serve", help="open the browser search and API")
    serve.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="port to bind (default: 8000)")
    serve.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite database path")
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
    if note.get("record_type") and note["record_type"] != "note":
        lines.append(f"Type: {note['record_type']}")
    if note.get("people"):
        lines.append(f"People: {', '.join(str(person) for person in note['people'])}")
    if note.get("project"):
        lines.append(f"Project: {note['project']}")
    if note.get("source_url"):
        lines.append(f"Original source: {note['source_url']}")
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


def _format_search_card(card: dict[str, object]) -> str:
    """Render an enriched search result while retaining the familiar note layout."""
    note = _format_note(card)
    details: list[str] = []
    matched_terms = card.get("matched_terms")
    if matched_terms:
        details.append(f"Matched: {', '.join(str(term) for term in matched_terms)}")
    people = card.get("people")
    if people:
        names = [str(person.get("name", person)) if isinstance(person, dict) else str(person)
                 for person in people]
        details.append(f"People: {', '.join(names)}")
    project = card.get("project")
    if project:
        details.append(f"Project: {project.get('name', project) if isinstance(project, dict) else project}")
    source_action = card.get("source_action")
    if source_action:
        if isinstance(source_action, dict):
            label = source_action.get("label", "Open source record")
            href = source_action.get("href")
            details.append(f"Source: {label}" + (f" ({href})" if href else ""))
        else:
            details.append(f"Source: {source_action}")
    snippet = card.get("snippet")
    if snippet and snippet != card.get("content"):
        details.append(f"Match: {snippet}")
    neighbors = card.get("neighbors")
    if neighbors:
        nearby = []
        for event in neighbors:
            label = event.get("title") or f"Memory #{event.get('id')}"
            nearby.append(f"  {str(event.get('created_at', ''))[:16]}  {label}")
        details.append("Nearby events:\n" + "\n".join(nearby))
    return "\n".join([*details, note]) if details else note


def _print_search_result(value: object, json_output: bool, timeline: bool) -> None:
    if json_output:
        _print_json(value)
        return
    if timeline and isinstance(value, dict) and isinstance(value.get("groups"), list):
        groups = value["groups"]
        if not groups:
            print("No memories found.")
            return
        sections = []
        for group in groups:
            cards = group.get("results", [])
            rendered = [f"{group.get('date', 'Undated')}"]
            rendered.extend(_format_search_card(card) for card in cards)
            sections.append("\n\n".join(rendered))
        print("\n\n".join(sections))
        return
    if isinstance(value, list):
        if not value:
            print("No memories found.")
            return
        print("\n\n".join(_format_search_card(card) for card in value))
        return
    _print_result(value, False)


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
    if args.command == "serve":
        try:
            from memory_hub.web import run_server
        except ImportError as error:
            print(f"error: web support could not be loaded: {error}", file=sys.stderr)
            return 2
        run_server(db_path, host=args.host, port=args.port)
        return 0

    store = MemoryStore(db_path)
    try:
        if args.command == "add":
            result = store.add(
                args.content,
                tags=args.tag,
                title=args.title,
                people=args.person,
                project=args.project,
                record_type="inbox" if args.inbox else "note",
                source_url=args.source_url,
            )
            _print_result(result, args.json_output)
        elif args.command == "search":
            search_method = store.search_timeline if args.timeline else store.search
            filters = {
                "tags": args.tag,
                "after": args.after,
                "before": args.before,
                "limit": args.limit,
            }
            if args.person:
                filters["person"] = args.person
            if args.project:
                filters["project"] = args.project
            result = search_method(args.query, **filters)
            _print_search_result(result, args.json_output, args.timeline)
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
