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

    capture = commands.add_parser("capture", help="quickly save an idea to the inbox")
    capture.add_argument("content", nargs="?", help="text or URL to capture; reads stdin when omitted or '-' ")
    capture.add_argument("--tag", "-t", action="append", default=[], help="tag to apply, repeatable")
    capture.add_argument("--source", help="where the capture came from, such as Slack or a meeting")
    capture.add_argument("--source-url", help="original URL for the capture")
    _add_common_options(capture)

    capture_url = commands.add_parser("capture-url", help="preview and save a public web page snapshot")
    capture_url.add_argument("url", help="public HTTP(S) article URL")
    capture_url.add_argument("--note", default="", help="personal note to save with the snapshot")
    capture_url.add_argument("--tag", "-t", action="append", default=[], help="tag to apply, repeatable")
    capture_url.add_argument("--yes", action="store_true", help="save after showing the preview")
    capture_url.add_argument("--development-mode", action="store_true",
                             help="allow loopback URLs for local development fixtures")
    _add_common_options(capture_url)

    review = commands.add_parser("review", help="review unprocessed inbox items")
    review.add_argument("--date", default="today", help="capture date to review (default: today)")
    review.add_argument("--limit", type=int, default=100, help="maximum items to show (default: 100)")
    actions = review.add_mutually_exclusive_group()
    actions.add_argument("--promote", metavar="ID", help="promote an inbox item to a searchable memory")
    actions.add_argument("--archive", metavar="ID", help="archive an inbox item")
    actions.add_argument("--edit", nargs=2, metavar=("ID", "TEXT"), help="replace an inbox item's text")
    actions.add_argument("--tag", nargs="+", metavar="ID/TAG",
                         help="replace tags: provide an item ID followed by one or more tags")
    _add_common_options(review)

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

    timeline = commands.add_parser("timeline", help="browse memories by capture or occurrence date")
    timeline.add_argument("query", nargs="?", default="", help="text to find in memories")
    timeline.add_argument("--tag", "-t", action="append", default=[], help="require this tag, repeatable")
    timeline.add_argument("--after", "--from", dest="after", help="include dates on or after YYYY-MM-DD")
    timeline.add_argument("--before", "--to", dest="before", help="include dates on or before YYYY-MM-DD")
    timeline.add_argument("--basis", choices=("capture", "occurrence"), default="capture",
                          help="group and filter by capture or occurrence date (default: capture)")
    timeline.add_argument("--format", choices=("text", "markdown", "json"), default="text",
                          help="output format (default: text)")
    timeline.add_argument("--out", type=Path, help="write Markdown to this file")
    _add_common_options(timeline)

    show = commands.add_parser("show", help="show a note by ID")
    show.add_argument("id", help="note ID")
    _add_common_options(show)

    profile = commands.add_parser("profile", help="show or export a person or project profile")
    profile.add_argument("--name", required=True, help="person or project name")
    profile.add_argument("--kind", choices=("person", "project"), help="limit lookup to this profile type")
    profile.add_argument("--export", type=Path, help="write the profile to this file")
    profile.add_argument("--format", choices=("markdown", "json"), default="markdown",
                         help="profile output format (default: markdown)")
    profile.add_argument("--alias", action="append", help="add or replace profile aliases, repeatable")
    profile.add_argument("--clear-aliases", action="store_true", help="remove all saved aliases")
    profile.add_argument("--pin", type=int, action="append", help="pin a linked memory ID, repeatable")
    profile.add_argument("--clear-pinned", action="store_true", help="remove all pinned memories")
    profile.add_argument("--hide", type=int, action="append", help="hide a linked memory ID, repeatable")
    profile.add_argument("--clear-hidden", action="store_true", help="show all hidden memories again")
    profile.add_argument("--correct", action="append", metavar="FIELD=VALUE",
                         help="correct name or summary with FIELD=VALUE (empty values clear), repeatable")
    _add_common_options(profile)

    edit = commands.add_parser("edit", help="edit a note by ID")
    edit.add_argument("id", help="note ID")
    edit.add_argument("content", nargs="?", help="replacement note text")
    edit.add_argument("--text", "--content", dest="text", help="replacement note text")
    edit.add_argument("--title", help="replacement title")
    edit.add_argument("--clear-title", action="store_true", help="remove the title")
    occurrence_date = edit.add_mutually_exclusive_group()
    occurrence_date.add_argument("--occurrence-date", help="date the event happened (YYYY-MM-DD)")
    occurrence_date.add_argument("--clear-occurrence-date", action="store_true",
                                 help="remove the saved occurrence date")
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

    chat_import = commands.add_parser(
        "import-chat", help="preview or import exported conversations"
    )
    chat_actions = chat_import.add_subparsers(dest="import_chat_action", required=True)
    chat_preview = chat_actions.add_parser("preview", help="list conversations in an export")
    chat_preview.add_argument(
        "file", help="JSONL conversations or ChatGPT conversations.json export"
    )
    _add_common_options(chat_preview)
    chat_apply = chat_actions.add_parser(
        "apply", help="save selected conversations as searchable memories"
    )
    chat_apply.add_argument("file", help="JSONL conversations or ChatGPT conversations.json export")
    chat_apply.add_argument("--conversation", action="append", required=True, dest="conversations",
                            help="conversation ID to save, repeat for multiple conversations")
    chat_apply.add_argument("--branch", action="append", default=[],
                            help="select a path as CONVERSATION_ID=BRANCH_ID, repeatable")
    _add_common_options(chat_apply)

    commands.add_parser("demo", help="run a guided example in a temporary database")

    people = commands.add_parser("people", help="manage people notes and follow-ups")
    people.add_argument("people_args", nargs=argparse.REMAINDER)

    add_project_parser(commands)

    context_packs = commands.add_parser(
        "context-pack", aliases=["context-packs"], help="build and export saved AI context packs"
    )
    context_commands = context_packs.add_subparsers(dest="context_command", required=True)
    context_commands.add_parser("list", help="list saved context packs")
    context_show = context_commands.add_parser("show", help="show a saved context pack")
    context_show.add_argument("pack", help="pack ID or name")
    context_save = context_commands.add_parser("save", help="create or update a context pack")
    context_save.add_argument("name", help="saved pack name")
    context_save.add_argument("--id", dest="pack_id", type=int, help="update this saved pack")
    context_save.add_argument("--memory-id", type=int, action="append", dest="memory_ids",
                              help="include a memory in this position; repeat to set order")
    context_save.add_argument("--background", help="edit the project background section")
    context_save.add_argument("--decisions", help="edit the decisions section")
    context_save.add_argument("--constraints", help="edit the constraints section")
    context_save.add_argument("--open-questions", help="edit the open questions section")
    context_save.add_argument("--word-target", type=int, help="target output length in words")
    context_export = context_commands.add_parser("export", help="write a saved pack as Markdown")
    context_export.add_argument("pack", help="pack ID or name")
    context_export.add_argument("--out", required=True, help="Markdown output path")
    for command_parser in (context_commands.choices["list"], context_show, context_save, context_export):
        _add_common_options(command_parser)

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
    projects = note.get("projects") or ([note["project"]] if note.get("project") else [])
    if projects:
        lines.append(f"Projects: {', '.join(str(project) for project in projects)}")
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


def _timeline_markdown(
    value: dict[str, object], after: str | None, before: str | None
) -> str:
    basis = str(value.get("basis", "capture"))
    basis_label = "occurrence date" if basis == "occurrence" else "capture date"
    lines = [f"# Personal Timeline by {basis_label}"]
    if after or before:
        lines.extend(["", f"Date range: {after or 'earliest'} through {before or 'latest'}"])
    count = int(value.get("count", 0))
    lines.extend(["", f"{count} memor{'y' if count == 1 else 'ies'}"])
    for group in value.get("groups", []):
        lines.extend(["", f"## {group.get('date', 'Undated')}"])
        for record in group.get("results", []):
            identifier = record.get("id")
            title = str(record.get("title") or f"Memory #{identifier}")
            link_title = title.replace("\\", "\\\\").replace("]", "\\]")
            lines.extend(["", f"### [{link_title}](/records/{identifier})"])
            captured = str(record.get("created_at", ""))[:10]
            lines.append(f"Captured {captured}" if captured else "Capture date unavailable")
            occurrence = record.get("occurrence_date")
            if occurrence:
                lines.append(f"Occurred {occurrence}")
            elif basis == "occurrence":
                lines.append("Occurrence date not set, shown by capture date")
            tags = record.get("tags") or []
            if tags:
                lines.append(f"Tags: {', '.join(str(tag) for tag in tags)}")
            content = str(record.get("content", "")).strip()
            if content:
                lines.extend(["", content])
    return "\n".join(lines).rstrip() + "\n"


def _run_timeline(
    args: argparse.Namespace, store: MemoryStore, parser: argparse.ArgumentParser
) -> int:
    if args.out and args.format != "markdown":
        parser.error("--out requires --format markdown")
    if args.out and args.json_output:
        parser.error("--out cannot be combined with --json")
    timeline = store.timeline(
        args.query,
        tags=args.tag,
        after=args.after,
        before=args.before,
        basis=args.basis,
    )
    if args.json_output or args.format == "json":
        _print_json(timeline)
    elif args.format == "markdown":
        markdown = _timeline_markdown(timeline, args.after, args.before)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(markdown, encoding="utf-8")
            print(f"Wrote timeline Markdown to {args.out}.")
        else:
            print(markdown, end="")
    else:
        basis_label = "occurrence date" if args.basis == "occurrence" else "capture date"
        print(f"Timeline by {basis_label}: {timeline['count']} memories")
        for group in timeline["groups"]:
            print(f"\n{group['date']}")
            for record in group["results"]:
                print(_format_note(record))
                print(f"Open: /records/{record['id']}\n")
    return 0


def _format_chat_message(message: dict[str, object]) -> str:
    role = str(message.get("speaker") or message.get("role") or "Unknown")
    content = str(message.get("content") or "")
    timestamp = message.get("create_time")
    heading = f"[{timestamp}] {role}" if timestamp is not None and timestamp != "" else role
    return f"{heading}:\n{content}"


def _format_chat_content(
    conversation: dict[str, object], messages: list[dict[str, object]], branch_id: str | None = None
) -> str:
    lines = [f"Conversation ID: {conversation['id']}"]
    if branch_id:
        lines.append(f"Branch: {branch_id}")
    lines.extend(["", "\n\n".join(_format_chat_message(message) for message in messages)])
    return "\n".join(lines)


def _chat_branch_map(values: list[str]) -> dict[str, str]:
    branches: dict[str, str] = {}
    for value in values:
        conversation_id, separator, branch_id = value.partition("=")
        if not separator or not conversation_id.strip() or not branch_id.strip():
            raise ValueError(f"invalid --branch {value!r}, expected CONVERSATION_ID=BRANCH_ID")
        branches[conversation_id.strip()] = branch_id.strip()
    return branches


def _run_chat_preview(path: str, json_output: bool) -> int:
    from memory_hub.conversation_import import load_conversations

    conversations = load_conversations(path)
    if json_output:
        _print_json(conversations)
        return 0
    if not conversations:
        print("No conversations found.")
        return 0
    for conversation in conversations:
        messages = conversation.get("messages", [])
        title = conversation.get("title") or "(untitled)"
        print(f"{conversation['id']}  {title}  ({len(messages)} messages)")
        for message in messages[:2]:
            role = str(message.get("speaker") or message.get("role") or "Unknown")
            timestamp = message.get("create_time")
            date_label = (
                f" [{timestamp}]" if timestamp is not None and timestamp != "" else ""
            )
            preview = " ".join(str(message.get("content") or "").split())
            if len(preview) > 180:
                preview = preview[:177] + "…"
            print(f"    {role}{date_label}: {preview}")
        for branch in conversation.get("branches", []):
            branch_messages = branch.get("messages", [])
            current = " (current)" if branch.get("current") else ""
            print(f"  branch {branch['id']}{current}  ({len(branch_messages)} messages)")
    print("\nSave selected items with import-chat apply FILE --conversation ID.")
    print("Choose an alternate path with --branch CONVERSATION_ID=BRANCH_ID.")
    return 0


def _run_chat_apply(args: argparse.Namespace, store: MemoryStore, json_output: bool) -> int:
    from memory_hub.conversation_import import load_conversations

    conversations = load_conversations(args.file)
    by_id = {str(conversation["id"]): conversation for conversation in conversations}
    selected_ids = list(dict.fromkeys(args.conversations))
    missing_ids = [
        conversation_id for conversation_id in selected_ids if conversation_id not in by_id
    ]
    if missing_ids:
        raise ValueError(f"conversation ID not found: {', '.join(missing_ids)}")

    branches = _chat_branch_map(args.branch)
    unselected_branches = sorted(set(branches) - set(selected_ids))
    if unselected_branches:
        raise ValueError(
            "branch selection requires a selected conversation: "
            f"{', '.join(unselected_branches)}"
        )

    selections = []
    for conversation_id in selected_ids:
        conversation = by_id[conversation_id]
        branch_id = branches.get(conversation_id)
        messages = conversation.get("messages", [])
        if branch_id:
            branch_options = {
                str(branch["id"]): branch for branch in conversation.get("branches", [])
            }
            if branch_id not in branch_options:
                available = ", ".join(branch_options) or "none"
                raise ValueError(
                    f"branch {branch_id!r} not found for conversation {conversation_id!r}; "
                    f"available branches: {available}"
                )
            messages = branch_options[branch_id].get("messages", [])
        if not messages:
            raise ValueError(f"conversation {conversation_id!r} has no messages to import")
        title = str(conversation.get("title") or f"Conversation {conversation_id}")
        selections.append((conversation, conversation_id, branch_id, messages, title))

    imported = []
    for conversation, conversation_id, branch_id, messages, title in selections:
        note = store.add(
            _format_chat_content(conversation, messages, branch_id),
            title=title,
            tags=["conversation", "imported"],
        )
        imported.append({
            "conversation_id": conversation_id,
            "branch_id": branch_id,
            "title": title,
            "memory_id": note["id"],
        })

    summary = {"imported_count": len(imported), "conversations": imported}
    if json_output:
        _print_json(summary)
    else:
        print(f"Imported {len(imported)} conversation{'s' if len(imported) != 1 else ''}.")
        for item in imported:
            print(
                f"#{item['memory_id']}  {item['title']}  "
                f"(conversation {item['conversation_id']})"
            )
        print(
            "Use memory-hub search to find them and memory-hub show ID "
            "to open the full conversation."
        )
    return 0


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


def _format_inbox_item(item: dict[str, object]) -> str:
    tags = item.get("tags") or []
    lines = [f"Inbox #{item['id']}  {item.get('captured_at', '')}"]
    lines.append(f"Tags: {', '.join(str(tag) for tag in tags) if tags else 'none'}")
    if item.get("source"):
        lines.append(f"Source: {item['source']}")
    if item.get("source_url"):
        lines.append(f"Original URL: {item['source_url']}")
    lines.extend(["", str(item["content"])])
    related = item.get("related_memories") or []
    if related:
        lines.append("Related memories:")
        for memory in related:
            label = memory.get("title") or f"Memory #{memory.get('id')}"
            snippet = memory.get("snippet") or memory.get("content", "")
            lines.append(f"  #{memory.get('id')} {label}: {snippet}")
    return "\n".join(lines)


def _review_action(inbox, item_id: str, action: str, value: object = None) -> tuple[str, object] | None:
    """Apply a review action and return its label and result, or None for a missing item."""
    if action == "promote":
        result = inbox.promote(item_id)
        return ("promoted", {"action": "promoted", "inbox_id": int(item_id), "memory": result}) if result else None
    if action == "archive":
        result = inbox.archive(item_id)
        return ("archived", result) if result else None
    if action == "edit":
        result = inbox.edit(item_id, str(value))
        return ("updated", result) if result else None
    if action == "tag":
        result = inbox.tag(item_id, value)
        return ("updated", result) if result else None
    return None


def _run_interactive_review(inbox, items: list[dict[str, object]], json_output: bool) -> None:
    """Offer one lightweight action prompt for each item during an interactive review."""
    for item in items:
        answer = input(f"Action for #{item['id']} [p]romote, [e]dit, [t]ag, [a]rchive, enter to skip: ")
        action = answer.strip().casefold()
        if action in {"p", "promote"}:
            result = _review_action(inbox, str(item["id"]), "promote")
        elif action in {"a", "archive"}:
            result = _review_action(inbox, str(item["id"]), "archive")
        elif action in {"e", "edit"}:
            result = _review_action(inbox, str(item["id"]), "edit", input("Replacement text: "))
        elif action in {"t", "tag"}:
            tags = input("Tags (comma-separated): ").split(",")
            result = _review_action(inbox, str(item["id"]), "tag", tags)
        else:
            continue
        if result is None:
            print(f"Inbox item #{item['id']} was not found.", file=sys.stderr)
        elif json_output:
            _print_json(result[1])
        elif result[0] == "promoted":
            memory = result[1]["memory"]
            print(f"Promoted inbox item #{item['id']} to memory #{memory['id']}.")
        else:
            print(f"{result[0].capitalize()} inbox item #{item['id']}.")


def _run_inbox_command(args: argparse.Namespace, db_path: str) -> int:
    from memory_hub.inbox import InboxStore

    inbox = InboxStore(db_path)
    try:
        if args.command == "capture":
            content = args.content
            if content is None or content == "-":
                content = sys.stdin.read()
            item = inbox.capture(
                content,
                tags=args.tag,
                source_url=args.source_url,
                source=args.source,
            )
            if args.json_output:
                _print_json(item)
            else:
                print(f"Captured inbox item #{item['id']}.")
                print(str(item["content"]))
            return 0

        action = None
        item_id = None
        value: object = None
        if args.promote is not None:
            action, item_id = "promote", args.promote
        elif args.archive is not None:
            action, item_id = "archive", args.archive
        elif args.edit is not None:
            action, item_id = "edit", args.edit[0]
            value = args.edit[1]
        elif args.tag is not None:
            if len(args.tag) < 2:
                print("error: --tag requires an item ID followed by at least one tag", file=sys.stderr)
                return 2
            action, item_id = "tag", args.tag[0]
            value = args.tag[1:]

        if action:
            result = _review_action(inbox, item_id, action, value)
            if result is None:
                print(f"Inbox item #{item_id} was not found.", file=sys.stderr)
                return 1
            if args.json_output:
                _print_json(result[1])
            elif action == "promote":
                memory = result[1]["memory"]
                print(f"Promoted inbox item #{item_id} to memory #{memory['id']}.")
            else:
                print(f"{result[0].capitalize()} inbox item #{item_id}.")
            return 0

        items = inbox.review(on=args.date, limit=args.limit)
        if args.json_output:
            _print_json(items)
        elif not items:
            print(f"No inbox items to review for {args.date}.")
        else:
            print(f"Inbox review for {args.date}: {len(items)} item(s)")
            print("\n\n".join(_format_inbox_item(item) for item in items))
            print("\nActions: memory-hub review --date today --promote ID | --edit ID TEXT | --tag ID TAG... | --archive ID")
            if sys.stdin.isatty() and not args.json_output:
                _run_interactive_review(inbox, items, args.json_output)
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _run_capture_url(args: argparse.Namespace, db_path: str) -> int:
    from memory_hub.web_capture import capture_url, save_page

    try:
        page = capture_url(args.url, allow_local=args.development_mode)
        preview = {
            "title": page["title"],
            "text": page["text"],
            "source_url": page["source_url"],
            "captured_at": page["captured_at"],
        }
        if args.json_output:
            print(f"Preview before saving:\n{page['title']}\n\n{page['text']}", file=sys.stderr)
        else:
            print(f"Preview: {page['title']}\nSource: {page['source_url']}\n"
                  f"Captured: {page['captured_at']}\n\n{page['text']}\n")

        should_save = args.yes
        if not should_save and not args.json_output and sys.stdin.isatty():
            should_save = input("Save this page snapshot? [y/N] ").strip().casefold() in {"y", "yes"}
        if not should_save:
            result = {"preview": preview, "saved": False}
            if args.json_output:
                _print_json(result)
            else:
                print("Preview only; re-run with --yes to save.")
            return 0

        store = MemoryStore(db_path)
        try:
            memory = save_page(store, page, note=args.note, tags=args.tag)
        finally:
            store.close()
        result = {"preview": preview, "saved": True, "memory": memory}
        if args.json_output:
            _print_json(result)
        else:
            print(f"Saved memory #{memory['id']} as a web page snapshot.")
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _run_context_pack(args: argparse.Namespace, db_path: str | Path, parser: argparse.ArgumentParser) -> int:
    from memory_hub.context_packs import ContextPackStore

    try:
        packs = ContextPackStore(db_path)
        if args.context_command == "list":
            result = packs.list()
        elif args.context_command == "show":
            result = packs.get(args.pack)
            if result is None:
                print(f"Context pack {args.pack!r} was not found.", file=sys.stderr)
                return 1
        elif args.context_command == "save":
            existing = packs.get(args.pack_id) if args.pack_id else None
            if args.pack_id and existing is None:
                print(f"Context pack #{args.pack_id} was not found.", file=sys.stderr)
                return 1
            if not args.pack_id and not args.memory_ids:
                parser.error("context-pack save requires at least one --memory-id")
            previous_sections = existing["sections"] if existing else {}
            sections = {
                "background": args.background if args.background is not None else previous_sections.get("background", ""),
                "decisions": args.decisions if args.decisions is not None else previous_sections.get("decisions", ""),
                "constraints": args.constraints if args.constraints is not None else previous_sections.get("constraints", ""),
                "open_questions": args.open_questions if args.open_questions is not None else previous_sections.get("open_questions", ""),
            }
            result = packs.save(
                args.name,
                args.memory_ids if args.memory_ids is not None else (existing["memory_ids"] if existing else []),
                sections,
                word_target=args.word_target if args.word_target is not None else (existing["word_target"] if existing else 500),
                pack_id=args.pack_id,
            )
        else:
            pack = packs.get(args.pack)
            if pack is None:
                print(f"Context pack {args.pack!r} was not found.", file=sys.stderr)
                return 1
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(pack["markdown"], encoding="utf-8")
            result = {"name": pack["name"], "path": str(output), "word_target": pack["word_target"]}
        if args.json_output:
            _print_json(result)
        elif args.context_command == "list":
            if not result:
                print("No saved context packs.")
            else:
                for pack in result:
                    print(f"#{pack['id']}  {pack['name']} ({pack['word_target']} words)")
        elif args.context_command in {"show", "save"}:
            print(result["markdown"])
        else:
            print(f"Exported {result['name']} to {result['path']}")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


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
    if args.command == "capture-url":
        return _run_capture_url(args, str(db_path))
    if args.command in {"capture", "review"}:
        return _run_inbox_command(args, str(db_path))
    if args.command == "profile":
        from memory_hub.profiles import ProfileStore

        corrections = None
        if args.correct:
            corrections = {}
            for entry in args.correct:
                field, separator, value = entry.partition("=")
                if not separator or not field.strip():
                    parser.error("--correct values must use FIELD=VALUE")
                corrections[field.strip()] = value if value else None
        if args.clear_aliases and args.alias is not None:
            parser.error("use either --alias or --clear-aliases")
        if args.clear_pinned and args.pin is not None:
            parser.error("use either --pin or --clear-pinned")
        if args.clear_hidden and args.hide is not None:
            parser.error("use either --hide or --clear-hidden")
        aliases = [] if args.clear_aliases else args.alias
        pinned = [] if args.clear_pinned else args.pin
        hidden = [] if args.clear_hidden else args.hide
        profiles = ProfileStore(db_path)
        try:
            changed = any(value is not None for value in (aliases, pinned, hidden, corrections))
            if changed:
                profile = profiles.update(
                    args.name,
                    args.kind,
                    aliases=aliases,
                    pinned=pinned,
                    hidden=hidden,
                    corrections=corrections,
                )
            else:
                profile = profiles.get(args.name, args.kind)
            if profile is None:
                print(f"No profile found for {args.name!r}.", file=sys.stderr)
                return 1
            output = profiles.export(args.name, args.kind, format=args.format)
            if output is None:
                print(f"No profile found for {args.name!r}.", file=sys.stderr)
                return 1
            if args.export:
                destination = args.export.expanduser()
                destination.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(output, dict):
                    output_text = json.dumps(output, ensure_ascii=False, indent=2)
                else:
                    output_text = output
                destination.write_text(output_text, encoding="utf-8")
                if not args.json_output:
                    print(f"Wrote {args.format} profile to {destination}.")
            elif args.json_output:
                _print_json(profile)
            elif isinstance(output, str):
                print(output, end="" if output.endswith("\n") else "\n")
            else:
                _print_json(output)
            return 0
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        finally:
            profiles.close()
    if args.command in {"context-pack", "context-packs"}:
        return _run_context_pack(args, db_path, parser)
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
    if args.command == "import-chat" and args.import_chat_action == "preview":
        try:
            return _run_chat_preview(args.file, args.json_output)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    store = MemoryStore(db_path)
    try:
        if args.command == "timeline":
            return _run_timeline(args, store, parser)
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
            if (content is None and args.title is None and not args.clear_title and tags is None
                    and args.occurrence_date is None and not args.clear_occurrence_date):
                parser.error("provide content, --title, --tag, --clear-tags, --clear-title, or an occurrence-date option")
            result = store.edit(args.id, content=content, tags=tags, title=args.title,
                                clear_title=args.clear_title,
                                occurrence_date=args.occurrence_date,
                                clear_occurrence_date=args.clear_occurrence_date)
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
        elif args.command == "import-chat":
            return _run_chat_apply(args, store, args.json_output)
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
