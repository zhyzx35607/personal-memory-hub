"""Command-line interface for people notes and follow-ups."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime

from memory_hub.people import PeopleStore
from memory_hub.store import default_db_path


def _add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS,
                        help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        default=argparse.SUPPRESS, help="print results as JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memory-hub people",
                                     description="Keep notes and follow-ups for people")
    parser.add_argument("--db", dest="db_path", default=None,
                        help="SQLite database path")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        default=False, help="print results as JSON")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="add a person")
    add.add_argument("name", help="person's name")
    _add_common_options(add)

    note = commands.add_parser("note", help="record a note about a person")
    note.add_argument("person_id", help="person ID")
    note.add_argument("content", help="meeting or conversation note")
    note.add_argument("--memory-id", action="append", type=int, default=[],
                      help="link an existing memory, repeatable")
    note.add_argument("--follow-up", help="promised follow-up date in YYYY-MM-DD format")
    note.add_argument("--commitment", help="short description of the promised follow-up")
    _add_common_options(note)

    show = commands.add_parser("show", help="show a person's notes and commitments")
    show.add_argument("person_id", help="person ID")
    _add_common_options(show)

    agenda = commands.add_parser("agenda", help="show overdue and upcoming commitments")
    agenda.add_argument("--on", help="treat this YYYY-MM-DD as today")
    _add_common_options(agenda)

    complete = commands.add_parser("complete", help="complete a follow-up")
    complete.add_argument("follow_up_id", help="follow-up ID")
    _add_common_options(complete)

    reschedule = commands.add_parser("reschedule", help="change a follow-up date")
    reschedule.add_argument("follow_up_id", help="follow-up ID")
    reschedule.add_argument("due_date", help="new date in YYYY-MM-DD format")
    _add_common_options(reschedule)
    return parser


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _format_person(person: dict[str, object]) -> str:
    lines = [f"{person['name']} (#{person['id']})"]
    notes = person["notes"]
    if notes:
        lines.append("Notes")
        for note in notes:
            try:
                created = datetime.fromisoformat(str(note["created_at"])).astimezone().strftime(
                    "%Y-%m-%d %H:%M %Z"
                )
            except ValueError:
                created = str(note["created_at"])
            lines.extend([f"  #{note['id']}  {created}", f"  {note['content']}"])
            for memory in note["memories"]:
                title = f" — {memory['title']}" if memory["title"] else ""
                lines.append(f"  Linked memory #{memory['id']}{title}: {memory['content']}")
    else:
        lines.append("No notes yet.")
    follow_ups = person["follow_ups"]
    if follow_ups:
        lines.append("Follow-ups")
        for follow_up in follow_ups:
            status = "completed" if follow_up["completed_at"] else "open"
            lines.append(
                f"  #{follow_up['id']}  {follow_up['due_date']}  [{status}] {follow_up['content']}"
            )
    return "\n".join(lines)


def _format_agenda(items: list[dict[str, object]]) -> str:
    if not items:
        return "No open follow-ups."
    lines = []
    labels = (("overdue", "Overdue"), ("today", "Today"), ("upcoming", "Upcoming"))
    for status, label in labels:
        matching = [item for item in items if item["status"] == status]
        if matching:
            lines.append(label)
            for item in matching:
                lines.append(
                    f"  #{item['id']}  {item['due_date']}  {item['person_name']} — {item['content']}"
                )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    database = getattr(args, "db_path", None) or default_db_path()
    json_output = getattr(args, "json_output", False)
    store = PeopleStore(database)
    try:
        if args.command == "add":
            result = store.add(args.name)
            if json_output:
                _print_json(result)
            else:
                print(f"Added {result['name']} (#{result['id']}).")
        elif args.command == "note":
            result = store.note(args.person_id, args.content,
                                memory_ids=args.memory_id,
                                follow_up=args.follow_up,
                                commitment=args.commitment)
            if result is None:
                print(f"Person #{args.person_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Added note #{result['note']['id']} for person #{args.person_id}.")
                if result["follow_up"]:
                    follow_up = result["follow_up"]
                    print(f"Follow-up #{follow_up['id']} due {follow_up['due_date']}.")
        elif args.command == "show":
            result = store.show(args.person_id)
            if result is None:
                print(f"Person #{args.person_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(_format_person(result))
        elif args.command == "agenda":
            result = store.agenda(args.on)
            if json_output:
                _print_json(result)
            else:
                print(_format_agenda(result))
        elif args.command == "complete":
            result = store.complete(args.follow_up_id)
            if result is None:
                print(f"Follow-up #{args.follow_up_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Completed follow-up #{result['id']}.")
        elif args.command == "reschedule":
            result = store.reschedule(args.follow_up_id, args.due_date)
            if result is None:
                print(f"Follow-up #{args.follow_up_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Rescheduled follow-up #{result['id']} to {result['due_date']}.")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
