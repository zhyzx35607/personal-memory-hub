"""联系人记忆、沟通笔记与待聊话题的命令行入口。"""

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
                                     description="管理联系人关联记忆、沟通笔记和待聊话题")
    _set_help_text(parser)
    parser.add_argument("--db", dest="db_path", default=None,
                        help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        default=False, help="以 JSON 格式输出")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="添加联系人")
    add.add_argument("name", help="联系人姓名")
    add.add_argument("--display-name", help="联系人页面显示的姓名")
    add.add_argument("--alias", action="append", default=[], help="姓名或昵称，可重复指定")
    add.add_argument("--remarks", default="", help="联系人备注")
    _add_common_options(add)

    find = commands.add_parser("find", help="按姓名或别名查找联系人")
    find.add_argument("query", nargs="?", help="要查找的姓名或别名")
    _add_common_options(find)

    edit = commands.add_parser("edit", help="修改联系人显示姓名、别名或备注")
    edit.add_argument("person_id", help="联系人编号、姓名或别名")
    edit.add_argument("--display-name", help="设置显示姓名")
    edit.add_argument("--clear-display-name", action="store_true", help="恢复使用联系人原始姓名")
    edit.add_argument("--alias", action="append", help="替换别名，可重复指定")
    edit.add_argument("--clear-aliases", action="store_true", help="删除所有别名")
    edit.add_argument("--remarks", help="设置联系人备注，传入空文本可清空")
    _add_common_options(edit)

    link = commands.add_parser("link", help="将现有记忆关联到联系人")
    link.add_argument("person_id", help="联系人编号、姓名或别名")
    link.add_argument("memory_id", help="现有记忆编号")
    _add_common_options(link)

    unlink = commands.add_parser("unlink", help="取消记忆与联系人的关联，不删除记忆")
    unlink.add_argument("person_id", help="联系人编号、姓名或别名")
    unlink.add_argument("memory_id", help="现有记忆编号")
    _add_common_options(unlink)

    note = commands.add_parser("note", help="记录联系人沟通笔记")
    note.add_argument("person_id", help="联系人编号")
    note.add_argument("content", help="沟通笔记内容")
    note.add_argument("--memory-id", action="append", type=int, default=[],
                      help="关联现有记忆，可重复指定")
    note.add_argument("--follow-up", help="承诺跟进的日期，格式为 YYYY-MM-DD")
    note.add_argument("--commitment", help="简短描述承诺的后续事项")
    note.add_argument("--pin", action="store_true", help="同时将此笔记设为置顶")
    _add_common_options(note)

    edit_note = commands.add_parser("edit-note", help="修改沟通笔记")
    edit_note.add_argument("note_id", help="联系人笔记编号")
    edit_note.add_argument("content", help="替换后的笔记文本")
    _add_common_options(edit_note)

    pin_note = commands.add_parser("pin-note", help="置顶联系人笔记")
    pin_note.add_argument("note_id", help="联系人笔记编号")
    _add_common_options(pin_note)

    unpin_note = commands.add_parser("unpin-note", help="取消置顶联系人笔记")
    unpin_note.add_argument("note_id", help="联系人笔记编号")
    _add_common_options(unpin_note)

    show = commands.add_parser("show", help="查看联系人记忆和沟通记录")
    show.add_argument("person_id", help="联系人编号、姓名或别名")
    _add_common_options(show)

    topic = commands.add_parser("topic", help="为联系人添加待聊话题")
    topic.add_argument("person_id", help="联系人编号、姓名或别名")
    topic.add_argument("content", help="下次交流时想聊的内容")
    _add_common_options(topic)

    edit_topic = commands.add_parser("edit-topic", help="修改联系人待聊话题")
    edit_topic.add_argument("person_id", help="联系人编号、姓名或别名")
    edit_topic.add_argument("topic_id", help="待聊话题编号")
    edit_topic.add_argument("content", help="修改后的话题内容")
    _add_common_options(edit_topic)

    complete_topic = commands.add_parser("complete-topic", help="标记待聊话题已聊")
    complete_topic.add_argument("person_id", help="联系人编号、姓名或别名")
    complete_topic.add_argument("topic_id", help="待聊话题编号")
    _add_common_options(complete_topic)

    review = commands.add_parser("review", help="生成可复制的交流前回顾单")
    review.add_argument("person_id", help="联系人编号、姓名或别名")
    _add_common_options(review)

    agenda = commands.add_parser("agenda", help="查看逾期和即将到期的跟进事项")
    agenda.add_argument("--on", help="指定当前日期，格式为 YYYY-MM-DD")
    _add_common_options(agenda)

    complete = commands.add_parser("complete", help="完成一项跟进事项")
    complete.add_argument("follow_up_id", help="跟进事项编号")
    _add_common_options(complete)

    reschedule = commands.add_parser("reschedule", help="修改跟进事项日期")
    reschedule.add_argument("follow_up_id", help="跟进事项编号")
    reschedule.add_argument("due_date", help="新日期，格式为 YYYY-MM-DD")
    _add_common_options(reschedule)
    return parser


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _format_person(person: dict[str, object]) -> str:
    lines = [f"{person['display_name']} (#{person['id']})"]
    if person["display_name"] != person["name"]:
        lines.append(f"姓名：{person['name']}")
    if person["aliases"]:
        lines.append(f"别名：{', '.join(person['aliases'])}")
    if person["remarks"]:
        lines.extend(["备注", f"  {person['remarks']}"])
    lines.append("关联记忆")
    if person["memories"]:
        for memory in person["memories"]:
            title = f" — {memory['title']}" if memory["title"] else ""
            lines.append(f"  #{memory['id']}{title}: {memory['content']}")
            lines.append(f"  原文：{memory['source_ref']['href']}")
    else:
        lines.append("  暂无关联记忆。")
    notes = person["notes"]
    if notes:
        lines.append("沟通笔记")
        for note in notes:
            try:
                created = datetime.fromisoformat(str(note["created_at"])).astimezone().strftime(
                    "%Y-%m-%d %H:%M %Z"
                )
            except ValueError:
                created = str(note["created_at"])
            lines.extend([f"  #{note['id']}  {created}", f"  {note['content']}"])
            if note["pinned"]:
                lines.append("  已置顶")
            if note["source_ref"]:
                lines.append(f"  原文：{note['source_ref']['href']}")
            for memory in note["memories"]:
                title = f" — {memory['title']}" if memory["title"] else ""
                lines.append(f"  关联记忆 #{memory['id']}{title}：{memory['content']}")
    else:
        lines.append("暂无沟通笔记。")
    topics = person["topics"]
    if topics:
        lines.append("待聊话题")
        for topic in topics:
            status = "已聊" if topic["completed_at"] else "待聊"
            lines.append(f"  #{topic['id']}  [{status}] {topic['content']}")
    follow_ups = person["follow_ups"]
    if follow_ups:
        lines.append("待办跟进")
        for follow_up in follow_ups:
            status = "已完成" if follow_up["completed_at"] else "待完成"
            lines.append(
                f"  #{follow_up['id']}  {follow_up['due_date']}  [{status}] {follow_up['content']}"
            )
    return "\n".join(lines)


def _format_agenda(items: list[dict[str, object]]) -> str:
    if not items:
        return "暂无未完成的跟进事项。"
    lines = []
    labels = (("overdue", "已逾期"), ("today", "今天到期"), ("upcoming", "即将到期"))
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
            result = store.add(
                args.name,
                display_name=args.display_name,
                aliases=args.alias,
                remarks=args.remarks,
            )
            if json_output:
                _print_json(result)
            else:
                print(f"已添加联系人 {result['name']} (#{result['id']})。")
        elif args.command == "find":
            result = store.find(args.query or "")
            if json_output:
                _print_json(result)
            elif result:
                for person in result:
                    aliases = f"  别名：{', '.join(person['aliases'])}" if person["aliases"] else ""
                    print(f"{person['display_name']} (#{person['id']}){aliases}")
            else:
                print("没有找到联系人。")
        elif args.command == "edit":
            if args.clear_display_name and args.display_name is not None:
                raise ValueError("--display-name 和 --clear-display-name 不能同时使用")
            if args.clear_aliases and args.alias is not None:
                raise ValueError("--alias 和 --clear-aliases 不能同时使用")
            result = store.update(
                args.person_id,
                display_name=args.display_name,
                clear_display_name=args.clear_display_name,
                aliases=[] if args.clear_aliases else args.alias,
                remarks=args.remarks,
            )
            if result is None:
                print(f"没有找到联系人 {args.person_id!r}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已更新联系人 {result['display_name']} (#{result['id']})。")
        elif args.command == "link":
            result = store.link_memory(args.person_id, args.memory_id)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已将记忆 #{result['id']} 关联到联系人 {args.person_id}。")
        elif args.command == "unlink":
            result = store.unlink_memory(args.person_id, args.memory_id)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json({"unlinked": result, "memory_id": int(args.memory_id)})
            else:
                print("已取消记忆关联。" if result else "这条记忆尚未关联到该联系人。")
        elif args.command == "note":
            result = store.note(args.person_id, args.content,
                                memory_ids=args.memory_id,
                                follow_up=args.follow_up,
                                commitment=args.commitment,
                                pinned=args.pin)
            if result is None:
                print(f"没有找到联系人 #{args.person_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已为联系人 #{args.person_id} 添加笔记 #{result['note']['id']}。")
                if result["note"]["source_ref"]:
                    print(f"记忆原文：{result['note']['source_ref']['href']}")
                if result["follow_up"]:
                    follow_up = result["follow_up"]
                    print(f"跟进事项 #{follow_up['id']} 的日期为 {follow_up['due_date']}。")
        elif args.command == "edit-note":
            result = store.edit_note(args.note_id, content=args.content)
            if result is None:
                print(f"没有找到联系人笔记 #{args.note_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已更新联系人笔记 #{result['id']}。")
        elif args.command in {"pin-note", "unpin-note"}:
            result = store.edit_note(args.note_id, pinned=args.command == "pin-note")
            if result is None:
                print(f"没有找到联系人笔记 #{args.note_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                action = "已置顶" if result["pinned"] else "已取消置顶"
                print(f"{action}联系人笔记 #{result['id']}。")
        elif args.command == "show":
            result = store.show(args.person_id)
            if result is None:
                print(f"没有找到联系人 #{args.person_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(_format_person(result))
        elif args.command == "topic":
            result = store.add_topic(args.person_id, args.content)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已为联系人 {args.person_id} 添加待聊话题 #{result['id']}。")
        elif args.command == "edit-topic":
            result = store.edit_topic(args.person_id, args.topic_id, args.content)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r} 的待聊话题 #{args.topic_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已更新待聊话题 #{result['id']}。")
        elif args.command == "complete-topic":
            result = store.complete_topic(args.person_id, args.topic_id)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r} 的待聊话题 #{args.topic_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已将待聊话题 #{result['id']} 标记为已聊。")
        elif args.command == "review":
            result = store.show(args.person_id)
            if result is None:
                print(f"没有找到联系人 {args.person_id!r}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json({"review_sheet": result["review_sheet"]})
            else:
                print(result["review_sheet"])
        elif args.command == "agenda":
            result = store.agenda(args.on)
            if json_output:
                _print_json(result)
            else:
                print(_format_agenda(result))
        elif args.command == "complete":
            result = store.complete(args.follow_up_id)
            if result is None:
                print(f"没有找到跟进事项 #{args.follow_up_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已完成跟进事项 #{result['id']}。")
        elif args.command == "reschedule":
            result = store.reschedule(args.follow_up_id, args.due_date)
            if result is None:
                print(f"没有找到跟进事项 #{args.follow_up_id}。", file=sys.stderr)
                return 1
            if json_output:
                _print_json(result)
            else:
                print(f"已将跟进事项 #{result['id']} 改到 {result['due_date']}。")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
