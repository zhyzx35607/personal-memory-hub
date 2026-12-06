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
    _set_help_text(parser)
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS,
                        help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        default=argparse.SUPPRESS, help="以 JSON 格式输出")


def _set_help_text(parser: argparse.ArgumentParser) -> None:
    for action in parser._actions:
        if action.dest == "help":
            action.help = "显示此帮助信息并退出"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memory-hub people",
                                     description="管理人物关联记忆、会谈笔记和待办事项")
    _set_help_text(parser)
    parser.add_argument("--db", dest="db_path", default=None,
                        help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        default=False, help="以 JSON 格式输出")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="添加人物")
    add.add_argument("name", help="人物姓名")
    add.add_argument("--display-name", help="人物页面显示的姓名")
    add.add_argument("--alias", action="append", default=[], help="姓名或昵称，可重复指定")
    _add_common_options(add)

    find = commands.add_parser("find", help="按姓名或别名查找人物")
    find.add_argument("query", nargs="?", help="要查找的姓名或别名")
    _add_common_options(find)

    edit = commands.add_parser("edit", help="修改人物显示姓名或别名")
    edit.add_argument("person_id", help="人物编号、姓名或别名")
    edit.add_argument("--display-name", help="设置显示姓名")
    edit.add_argument("--clear-display-name", action="store_true", help="使用人物原始姓名")
    edit.add_argument("--alias", action="append", help="替换别名，可重复指定")
    edit.add_argument("--clear-aliases", action="store_true", help="删除所有别名")
    _add_common_options(edit)

    link = commands.add_parser("link", help="将现有记忆关联到人物")
    link.add_argument("person_id", help="人物编号、姓名或别名")
    link.add_argument("memory_id", help="现有记忆编号")
    _add_common_options(link)

    unlink = commands.add_parser("unlink", help="取消记忆与人物的关联，不删除记忆")
    unlink.add_argument("person_id", help="人物编号、姓名或别名")
    unlink.add_argument("memory_id", help="现有记忆编号")
    _add_common_options(unlink)

    note = commands.add_parser("note", help="记录人物笔记")
    note.add_argument("person_id", help="人物编号")
    note.add_argument("content", help="会谈或对话笔记")
    note.add_argument("--memory-id", action="append", type=int, default=[],
                      help="关联现有记忆，可重复指定")
    note.add_argument("--follow-up", help="承诺跟进的日期，格式为 YYYY-MM-DD")
    note.add_argument("--commitment", help="简短描述承诺的后续事项")
    note.add_argument("--pin", action="store_true", help="同时将此笔记设为置顶")
    _add_common_options(note)

    edit_note = commands.add_parser("edit-note", help="修改会谈笔记或置顶笔记")
    edit_note.add_argument("note_id", help="人物笔记编号")
    edit_note.add_argument("content", help="替换后的笔记文本")
    _add_common_options(edit_note)

    pin_note = commands.add_parser("pin-note", help="置顶人物笔记")
    pin_note.add_argument("note_id", help="人物笔记编号")
    _add_common_options(pin_note)

    unpin_note = commands.add_parser("unpin-note", help="取消置顶人物笔记")
    unpin_note.add_argument("note_id", help="人物笔记编号")
    _add_common_options(unpin_note)

    show = commands.add_parser("show", help="查看人物笔记和待办事项")
    show.add_argument("person_id", help="人物编号")
    _add_common_options(show)

    agenda = commands.add_parser("agenda", help="查看逾期和即将到期的待办事项")
    agenda.add_argument("--on", help="指定今天的日期，格式为 YYYY-MM-DD")
    _add_common_options(agenda)

    complete = commands.add_parser("complete", help="完成一项待办跟进")
    complete.add_argument("follow_up_id", help="待办事项编号")
    _add_common_options(complete)

    reschedule = commands.add_parser("reschedule", help="修改待办跟进日期")
    reschedule.add_argument("follow_up_id", help="待办事项编号")
    reschedule.add_argument("due_date", help="新日期，格式为 YYYY-MM-DD")
    _add_common_options(reschedule)
    return parser


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _format_person(person: dict[str, object]) -> str:
    lines = [f"{person['display_name']} (#{person['id']})"]
    if person["display_name"] != person["name"]:
        lines.append(f"Name: {person['name']}")
    if person["aliases"]:
        lines.append(f"Aliases: {', '.join(person['aliases'])}")
    lines.append("Linked memories")
    if person["memories"]:
        for memory in person["memories"]:
            title = f" — {memory['title']}" if memory["title"] else ""
            lines.append(f"  #{memory['id']}{title}: {memory['content']}")
            lines.append(f"  Source: {memory['source_ref']['href']}")
    else:
        lines.append("  No linked memories.")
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
            if note["pinned"]:
                lines.append("  Pinned note")
            if note["source_ref"]:
                lines.append(f"  Source: {note['source_ref']['href']}")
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
            result = store.add(args.name, display_name=args.display_name, aliases=args.alias)
            if json_output:
                _print_json(result)
            else:
                print(f"Added {result['name']} (#{result['id']}).")
        elif args.command == "find":
            result = store.find(args.query or "")
            if json_output:
                _print_json(result)
            elif result:
                for person in result:
                    aliases = f"  Aliases: {', '.join(person['aliases'])}" if person["aliases"] else ""
                    print(f"{person['display_name']} (#{person['id']}){aliases}")
            else:
                print("No people found.")
        elif args.command == "edit":
            if args.clear_display_name and args.display_name is not None:
                raise ValueError("use either --display-name or --clear-display-name")
            if args.clear_aliases and args.alias is not None:
                raise ValueError("use either --alias or --clear-aliases")
            result = store.update(
                args.person_id,
                display_name=args.display_name,
                clear_display_name=args.clear_display_name,
                aliases=[] if args.clear_aliases else args.alias,
            )
            if result is None:
                print(f"Person {args.person_id!r} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Updated {result['display_name']} (#{result['id']}).")
        elif args.command == "link":
            result = store.link_memory(args.person_id, args.memory_id)
            if result is None:
                print(f"Person {args.person_id!r} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Linked memory #{result['id']} to {args.person_id}.")
        elif args.command == "unlink":
            result = store.unlink_memory(args.person_id, args.memory_id)
            if result is None:
                print(f"Person {args.person_id!r} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json({"unlinked": result, "memory_id": int(args.memory_id)})
            else:
                print("Unlinked memory." if result else "Memory was not linked to this person.")
        elif args.command == "note":
            result = store.note(args.person_id, args.content,
                                memory_ids=args.memory_id,
                                follow_up=args.follow_up,
                                commitment=args.commitment,
                                pinned=args.pin)
            if result is None:
                print(f"Person #{args.person_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Added note #{result['note']['id']} for person #{args.person_id}.")
                if result["note"]["source_ref"]:
                    print(f"Memory source: {result['note']['source_ref']['href']}")
                if result["follow_up"]:
                    follow_up = result["follow_up"]
                    print(f"Follow-up #{follow_up['id']} due {follow_up['due_date']}.")
        elif args.command == "edit-note":
            result = store.edit_note(args.note_id, content=args.content)
            if result is None:
                print(f"Person note #{args.note_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"Updated person note #{result['id']}.")
        elif args.command in {"pin-note", "unpin-note"}:
            result = store.edit_note(args.note_id, pinned=args.command == "pin-note")
            if result is None:
                print(f"Person note #{args.note_id} was not found.", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                action = "Pinned" if result["pinned"] else "Unpinned"
                print(f"{action} person note #{result['id']}.")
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
