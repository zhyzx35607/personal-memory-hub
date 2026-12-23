"""Command-line interface for Memory Hub."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
import textwrap
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from memory_hub.daily_review import generate_weekly_review, render_weekly_review_markdown
from memory_hub.projects.cli import add_project_parser, run_project
from memory_hub.store import MemoryStore, default_db_path


class _ChineseArgumentParser(argparse.ArgumentParser):
    """Keep argparse's built-in help headings and action in Chinese."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._positionals.title = "位置参数"
        self._optionals.title = "选项"
        for action in self._actions:
            if action.option_strings == ["-h", "--help"]:
                action.help = "显示此帮助信息并退出"

    def format_usage(self) -> str:
        return super().format_usage().replace("usage:", "用法：", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "用法：", 1)


_READING_STATUS_VALUES = {
    "todo": "todo",
    "reading": "reading",
    "done": "done",
    "待读": "todo",
    "阅读中": "reading",
    "已读": "done",
}


def _parse_reading_status(value: str) -> str:
    status = _READING_STATUS_VALUES.get(value.strip().casefold())
    if status is None:
        raise argparse.ArgumentTypeError(
            "状态必须是 todo（待读）、reading（阅读中）或 done（已读）"
        )
    return status


def _parse_memory_note(value: str) -> tuple[int, str]:
    memory_id, separator, note = value.partition("=")
    if not separator or not memory_id.isdigit() or int(memory_id) < 1:
        raise argparse.ArgumentTypeError("备注格式必须是 ID=备注")
    return int(memory_id), note


def _parse_positive_id(value: str) -> int:
    try:
        memory_id = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("记忆编号必须是正整数") from error
    if memory_id < 1:
        raise argparse.ArgumentTypeError("记忆编号必须是正整数")
    return memory_id


def _parse_positive_limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "展示数量必须是 1 到 500 之间的整数"
        ) from error
    if not 1 <= limit <= 500:
        raise argparse.ArgumentTypeError("展示数量必须是 1 到 500 之间的整数")
    return limit


def _parse_non_negative_days(value: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("天数必须是非负整数")
    days = int(value)
    if days < 0:
        raise argparse.ArgumentTypeError("天数必须是非负整数")
    return days


def _parse_export_date(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as error:
        raise argparse.ArgumentTypeError("日期必须采用 YYYY-MM-DD 格式") from error
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("日期必须采用 YYYY-MM-DD 格式")
    return value


def _parse_export_format(value: str) -> str:
    if value not in {"markdown", "json", "csv"}:
        raise argparse.ArgumentTypeError("格式必须是 markdown、json 或 csv")
    return value


_EXPORT_CSV_FIELDS = (
    "id",
    "title",
    "content",
    "tags",
    "source",
    "source_url",
    "source_file",
    "source_conversation_id",
    "source_conversation_branch",
    "created_at",
)


def _render_export_csv(records: Iterable[Mapping[str, object]]) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=_EXPORT_CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for record in records:
        row = dict(record)
        row["tags"] = json.dumps(row.get("tags") or [], ensure_ascii=False)
        writer.writerow(row)
    return output.getvalue()


def _export_destination_is_database(destination: Path, db_path: str | Path) -> bool:
    if str(db_path) == ":memory:":
        return False

    database = Path(db_path).expanduser()
    destination = destination.expanduser()
    try:
        if destination.resolve() == database.resolve():
            return True
    except (OSError, RuntimeError):
        pass
    try:
        return destination.samefile(database)
    except OSError:
        return False


def _add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true", default=argparse.SUPPRESS,
                        help="以 JSON 格式输出结果")


def build_parser() -> argparse.ArgumentParser:
    parser = _ChineseArgumentParser(prog="memory-hub", description="在本地记录和搜索个人记忆")
    parser.add_argument("--db", dest="db_path", default=None, help="SQLite 数据库路径")
    parser.add_argument("--json", dest="json_output", action="store_true", default=False,
                        help="以 JSON 格式输出结果")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="保存一条记忆")
    add.add_argument("content", help="记忆正文")
    add.add_argument("--title", help="可选标题")
    add.add_argument("--tag", "-t", action="append", default=[], help="添加标签，可重复指定")
    add.add_argument("--person", action="append", default=[], help="关联人物，可重复指定")
    add.add_argument("--project", help="关联项目")
    add.add_argument("--inbox", action="store_true", help="保存为待整理事项")
    add.add_argument("--source-url", help="来源网址")
    add.add_argument("--source-file", help="来源文件")
    add.add_argument("--source-conversation-id", help="来源对话标识")
    add.add_argument("--source-conversation-branch", help="来源对话分支")
    add.add_argument("--created-at", help="记忆记录时间（ISO-8601；省略时使用当前时间）")
    add.add_argument("--expires-on", type=_parse_export_date, help="记忆到期日期（YYYY-MM-DD）")
    _add_common_options(add)

    capture = commands.add_parser("capture", help="快速记录想法到收件箱")
    capture.add_argument("content", nargs="?", help="要记录的文本或网址；省略或使用 - 时从标准输入读取")
    capture.add_argument("--tag", "-t", action="append", default=[], help="添加标签，可重复指定")
    capture.add_argument("--source", help="记录来源，例如 Slack 或会议")
    capture.add_argument("--source-url", help="来源网址")
    _add_common_options(capture)

    review = commands.add_parser("review", help="整理尚未处理的收件箱事项")
    review.add_argument("--date", default="today", help="要整理的记录日期（默认：today）")
    review.add_argument("--limit", type=int, default=100, help="最多显示数量（默认：100）")
    actions = review.add_mutually_exclusive_group()
    actions.add_argument("--promote", metavar="ID", help="将收件箱事项提升为可搜索记忆")
    actions.add_argument("--archive", metavar="ID", help="归档收件箱事项")
    actions.add_argument("--edit", nargs=2, metavar=("ID", "TEXT"), help="替换事项正文")
    actions.add_argument("--tag", nargs="+", metavar="ID/TAG",
                         help="替换标签：先提供事项编号，再提供一个或多个标签")
    _add_common_options(review)

    review_queue = commands.add_parser(
        "review-queue", help="整理尚未确认的记忆"
    )
    review_queue.add_argument(
        "--limit", type=_parse_positive_limit, help="最多显示数量；默认显示全部"
    )
    _add_common_options(review_queue)

    search = commands.add_parser(
        "search",
        help="搜索标题、正文和标签，结果展示完整正文；可组合多个标签筛选",
        description=(
            "在记忆标题、正文和标签中搜索，文本结果卡片展示完整正文；"
            "可重复指定 --tag 组合筛选，结果须同时包含全部指定标签。"
        ),
    )
    search.add_argument(
        "query", nargs="?", default="", help="要在标题、正文和标签中查找的短语或关键词"
    )
    search.add_argument(
        "--tag", "-t", action="append", default=[],
        help="按标签筛选；可重复指定多个标签，结果须同时包含全部标签",
    )
    search.add_argument("--person", help="按关联人物筛选")
    search.add_argument("--project", help="按关联项目筛选")
    search.add_argument("--source", help="按来源筛选")
    search.add_argument(
        "--folder",
        help="按书签文件夹筛选；文件夹名可匹配任一层，完整路径会包含子目录，例如 工作/资料",
    )
    search.add_argument("--after", "--from", "--date-from", dest="after", type=_parse_export_date,
                        help="包含此日期及之后的记忆（YYYY-MM-DD）")
    search.add_argument("--before", "--to", "--date-to", dest="before", type=_parse_export_date,
                        help="包含此日期及之前的记忆（YYYY-MM-DD）")
    search.add_argument("--timeline", action="store_true",
                        help="按日期分组结果并显示相邻事件")
    search.add_argument("--limit", type=int, default=20, help="最多返回数量（默认：20）")
    search.add_argument(
        "--archive-status", choices=("active", "archived", "all"), default="active",
        help="筛选记忆状态：active（未归档，默认）、archived（已归档）或 all（全部）",
    )
    _add_common_options(search)

    archive = commands.add_parser("archive", help="按条件批量归档尚未归档的记忆")
    archive.add_argument("--keyword", help="按标题、正文或标签中的关键词筛选")
    archive.add_argument("--tag", "-t", action="append", default=[],
                         help="按标签筛选；可重复指定多个标签")
    archive.add_argument("--after", type=_parse_export_date,
                         help="包含此日期及之后的记忆（YYYY-MM-DD）")
    archive.add_argument("--before", type=_parse_export_date,
                         help="包含此日期及之前的记忆（YYYY-MM-DD）")
    _add_common_options(archive)

    archived = commands.add_parser("archived", help="列出已归档的记忆")
    archived.add_argument("--keyword", help="按标题、正文或标签中的关键词筛选")
    archived.add_argument("--tag", "-t", action="append", default=[],
                          help="按标签筛选；可重复指定多个标签")
    archived.add_argument("--after", type=_parse_export_date,
                          help="包含此日期及之后的记忆（YYYY-MM-DD）")
    archived.add_argument("--before", type=_parse_export_date,
                          help="包含此日期及之前的记忆（YYYY-MM-DD）")
    archived.add_argument("--limit", type=_parse_positive_limit, default=100,
                          help="最多返回数量（默认：100）")
    _add_common_options(archived)

    restore = commands.add_parser("restore", help="恢复已归档的记忆")
    restore.add_argument("ids", nargs="+", type=_parse_positive_id, metavar="ID",
                         help="要恢复的记忆编号，可提供一个或多个")
    _add_common_options(restore)

    tag = commands.add_parser("tag", help="管理已有记忆的标签")
    tag_actions = tag.add_subparsers(dest="tag_action", required=True)
    tag_list = tag_actions.add_parser("list", help="列出当前使用的标签")
    _add_common_options(tag_list)
    tag_add = tag_actions.add_parser("add", help="为记忆添加一个或多个标签")
    tag_add.add_argument("id", type=_parse_positive_id, metavar="ID", help="记忆编号")
    tag_add.add_argument("tags", nargs="+", metavar="标签", help="要添加的一个或多个标签")
    _add_common_options(tag_add)
    tag_remove = tag_actions.add_parser("remove", help="从记忆移除一个或多个标签")
    tag_remove.add_argument("id", type=_parse_positive_id, metavar="ID", help="记忆编号")
    tag_remove.add_argument("tags", nargs="+", metavar="标签", help="要移除的一个或多个标签")
    _add_common_options(tag_remove)

    export = commands.add_parser(
        "export", help="按关键词、标签、人物、项目、来源、文件夹、日期或编号导出记忆",
        description="筛选记忆并导出为 Markdown、JSON 或 CSV，省略 --out 时输出到标准输出。",
    )
    export.add_argument("query", nargs="?", default=None, help="可选关键词")
    export.add_argument("--query", dest="query_option", help="可选关键词（与位置参数二选一）")
    export.add_argument(
        "--id", dest="ids", type=_parse_positive_id, action="append", nargs="+",
        metavar="ID", help="按记忆编号筛选，可提供一个或多个编号；可重复指定",
    )
    export.add_argument(
        "--tag", "-t", action="append", default=[],
        help="按标签筛选；可重复指定多个标签，结果须同时包含全部标签",
    )
    export.add_argument("--person", help="按关联人物筛选")
    export.add_argument("--project", help="按关联项目筛选")
    export.add_argument("--source", help="按来源筛选")
    export.add_argument("--folder", help="按书签文件夹筛选；文件夹名可匹配任一层，完整路径会包含子目录")
    export.add_argument("--after", type=_parse_export_date,
                        help="包含此日期及之后的记忆（YYYY-MM-DD）")
    export.add_argument("--before", type=_parse_export_date,
                        help="包含此日期及之前的记忆（YYYY-MM-DD）")
    export.add_argument("--topic", help="按完全匹配的主题标签导出；需要指定 --out/--output")
    export.add_argument(
        "--include-history",
        action="store_true",
        help="在 JSON 主题导出中包含已被更正的历史版本",
    )
    export.add_argument("--format", type=_parse_export_format, choices=("markdown", "json", "csv"),
                        default="markdown",
                        help="导出格式可选 markdown、json 或 csv，默认使用 markdown")
    export.add_argument(
        "--show-untagged-placeholder",
        action="store_true",
        help="在 Markdown 中为无标签记忆显示“无标签”占位",
    )
    export.add_argument("--out", "--output", dest="out", type=Path,
                        help="导出文件路径；省略时输出到标准输出")
    export.add_argument("--confirm", action="store_true",
                        help="先预览 Markdown 导出内容并确认后再写入文件")
    export.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite 数据库路径")

    backup = commands.add_parser("backup", help="导出、预览或恢复便携备份")
    backup_actions = backup.add_subparsers(dest="backup_action", required=True)
    backup_export = backup_actions.add_parser("export", help="导出便携备份到 JSON 或 JSONL 文件")
    backup_export.add_argument("--out", type=Path, required=True, help="备份文件保存路径")
    backup_export.add_argument(
        "--format", choices=("jsonl", "json"), default="jsonl",
        help="导出格式：jsonl（默认）或兼容格式 json",
    )
    _add_common_options(backup_export)
    backup_preview = backup_actions.add_parser("preview", help="预览备份将新增、重复或冲突的记忆")
    backup_preview.add_argument("path", type=Path, help="便携备份文件路径")
    _add_common_options(backup_preview)
    backup_restore = backup_actions.add_parser("restore", help="预览并恢复便携备份")
    backup_restore.add_argument("path", type=Path, help="便携备份文件路径")
    backup_restore.add_argument(
        "--duplicates", choices=("skip", "keep-both"),
        help="重复项处理方式：跳过或同时保留",
    )
    backup_restore.add_argument(
        "--conflicts", choices=("skip", "keep-both"),
        help="冲突项处理方式：跳过或同时保留",
    )
    _add_common_options(backup_restore)

    duplicates = commands.add_parser("duplicates", help="并排审阅相似记忆，选择合并或保留")
    duplicate_actions = duplicates.add_subparsers(dest="duplicates_action")
    duplicate_list = duplicate_actions.add_parser("list", help="列出相似记忆组及原文来源")
    duplicate_list.add_argument("--threshold", type=float, default=0.48,
                                help="相似度阈值（默认：0.48）")
    duplicate_list.add_argument(
        "--entity", help="仅审阅关联到此人物或项目的记忆",
    )
    _add_common_options(duplicate_list)
    duplicate_find = duplicate_actions.add_parser(
        "find", help="查找与给定文本相似的记忆"
    )
    duplicate_find.add_argument("text", help="用于查找相似记忆的文本")
    duplicate_find.add_argument(
        "--threshold", type=float, default=0.30,
        help="相似度阈值（默认：0.30）",
    )
    duplicate_find.add_argument(
        "--limit", type=_parse_positive_limit, default=10,
        help="最多显示数量（默认：10）",
    )
    _add_common_options(duplicate_find)
    duplicate_keep = duplicate_actions.add_parser("keep", help="确认所列记忆分别保留")
    duplicate_keep.add_argument("ids", nargs="+", type=int, help="要分别保留的记忆编号")
    _add_common_options(duplicate_keep)
    duplicate_merge = duplicate_actions.add_parser("merge", help="将若干条记忆合并到指定主条目")
    duplicate_merge.add_argument("keep_id", type=int, help="合并后保留的主记忆编号")
    duplicate_merge.add_argument("merge_ids", nargs="+", type=int,
                                 help="要并入主条目的记忆编号")
    duplicate_merge.add_argument("--content", required=True, help="确认后的完整合并正文")
    _add_common_options(duplicate_merge)
    duplicates.set_defaults(duplicates_action="list")
    _add_common_options(duplicates)

    timeline = commands.add_parser(
        "timeline", help="按记录日期或事件日期浏览记忆",
        description=(
            "只读浏览个人记忆，不调用外部模型。日期范围包含首尾；"
            "按单日回看时，将 --after 和 --before 设为同一天。"
        ),
    )
    timeline.add_argument("query", nargs="?", default="", help="要查找的记忆文本")
    timeline.add_argument("--tag", "-t", action="append", default=[], help="按标签筛选，可重复指定")
    timeline.add_argument("--source", help="按来源筛选")
    timeline.add_argument(
        "--after", "--from", dest="after", type=_parse_export_date,
        help="包含此日期及之后的记录（YYYY-MM-DD）",
    )
    timeline.add_argument(
        "--before", "--to", dest="before", type=_parse_export_date,
        help="包含此日期及之前的记录（YYYY-MM-DD）",
    )
    timeline_ranges = timeline.add_mutually_exclusive_group()
    timeline_ranges.add_argument(
        "--today", dest="date_range", action="store_const", const="today",
        help="只显示所选时区今天的记忆",
    )
    timeline_ranges.add_argument(
        "--last-seven-days", dest="date_range", action="store_const", const="last-seven-days",
        help="显示所选时区最近七个日历日（含今天）的记忆",
    )
    timeline.add_argument("--basis", choices=("capture", "occurrence"), default="capture",
                          help="按记录日期或事件日期分组筛选（默认：capture）")
    timeline.add_argument(
        "--timezone", dest="timezone_name", metavar="IANA",
        help="筛选、分组和显示记录时间时使用的 IANA 时区；省略时使用本地时区",
    )
    timeline.add_argument("--format", choices=("text", "markdown", "json"), default="text",
                          help="输出格式（默认：text）")
    timeline.add_argument("--out", type=Path, help="将 Markdown 写入此文件")
    _add_common_options(timeline)

    weekly_review = commands.add_parser(
        "weekly-review", help="按自然周回顾记忆并导出 Markdown"
    )
    weekly_review.add_argument(
        "--week", type=_parse_export_date,
        help="目标自然周中的任意日期（YYYY-MM-DD）；省略时回顾上一完整周",
    )
    weekly_review.add_argument(
        "--timezone", dest="timezone_name",
        help="计算周范围和记录日期时使用的 IANA 时区；省略时使用本地时区",
    )
    weekly_review.add_argument("--out", type=Path, help="将 Markdown 写入此文件")
    _add_common_options(weekly_review)

    period_review = commands.add_parser(
        "period-review", help="按自然周或自定义日期范围回顾记忆"
    )
    period_review.add_argument("query", nargs="?", default="", help="要查找的记忆文本")
    period_review.add_argument(
        "--week", type=_parse_export_date,
        help="目标自然周中的任意日期（YYYY-MM-DD）；省略时回顾上一完整周",
    )
    period_review.add_argument(
        "--from", "--after", dest="period_from", type=_parse_export_date,
        help="自定义范围起始日期（包含，YYYY-MM-DD）",
    )
    period_review.add_argument(
        "--to", "--before", dest="period_to", type=_parse_export_date,
        help="自定义范围结束日期（包含，YYYY-MM-DD）",
    )
    period_review.add_argument("--tag", "-t", action="append", default=[], help="按标签筛选，可重复指定")
    period_review.add_argument("--source", help="按来源筛选")
    period_review.add_argument(
        "--basis", choices=("capture", "occurrence"), default="capture",
        help="按记录日期或事件日期筛选和分组（默认：capture）",
    )
    period_review.add_argument(
        "--timezone", dest="timezone_name",
        help="计算周期范围和记录日期时使用的 IANA 时区；省略时使用本地时区",
    )
    period_review.add_argument(
        "--format", choices=("text", "markdown", "json"), default="text",
        help="输出格式（默认：text）",
    )
    period_review.add_argument("--out", "-o", type=Path, help="将 Markdown 写入此文件")
    _add_common_options(period_review)

    topic_pack = commands.add_parser(
        "topic-pack", help="预览主题记忆并导出明确选择的交接包"
    )
    topic_pack.add_argument("query", help="主题关键词")
    topic_pack.add_argument(
        "--id", dest="memory_ids", type=_parse_positive_id, action="append", default=[],
        metavar="ID", help="选择要导出的记忆编号；可重复指定",
    )
    topic_pack.add_argument("--out", type=Path, help="Markdown 交接包输出路径；仅导出时需要")
    _add_common_options(topic_pack)

    on_this_day = commands.add_parser(
        "on-this-day", help="按记录日期重新发现往年同日的记忆"
    )
    on_this_day.add_argument(
        "--date", dest="review_date", type=_parse_export_date,
        help="回顾日期（YYYY-MM-DD）；省略时使用本地今天",
    )
    on_this_day.add_argument(
        "--tag", "-t", action="append", default=[],
        help="按标签筛选；可重复指定多个标签，结果须同时包含全部标签",
    )
    on_this_day.add_argument(
        "--timezone", dest="timezone_name",
        help="用于换算记录日期的 IANA 时区名称；省略时使用本地时区",
    )
    _add_common_options(on_this_day)

    weekly_digest = commands.add_parser(
        "weekly-digest", help="按日期范围汇总新收藏并导出个人知识周报"
    )
    weekly_digest.add_argument(
        "--from", "--after", dest="after", required=True,
        help="起始日期（含，YYYY-MM-DD）",
    )
    weekly_digest.add_argument(
        "--to", "--before", dest="before", required=True,
        help="结束日期（含，YYYY-MM-DD）",
    )
    weekly_digest.add_argument(
        "--type", dest="record_type", choices=("note", "bookmark"),
        help="按类型筛选：note（笔记）或 bookmark（网页收藏）；默认两种都包含",
    )
    weekly_digest.add_argument(
        "--tag", "-t", action="append", default=[], help="按标签筛选，可重复指定"
    )
    weekly_digest.add_argument("--out", type=Path, help="将周报导出到此 Markdown 文件")
    _add_common_options(weekly_digest)

    show = commands.add_parser("show", help="按编号查看记忆")
    show.add_argument("id", help="记忆编号")
    _add_common_options(show)

    expiry = commands.add_parser("expiry", help="查看和管理记忆到期日期")
    expiry_actions = expiry.add_subparsers(dest="expiry_action", required=True)
    expiry_list = expiry_actions.add_parser("list", help="按到期日期列出记忆")
    expiry_list.add_argument(
        "--status", choices=("all", "upcoming", "expired"), default="all",
        help="到期状态：all（全部）、upcoming（未到期）、expired（已到期；默认：all）",
    )
    expiry_list.add_argument(
        "--from", dest="after", type=_parse_export_date,
        help="包含此到期日期及之后的记忆（YYYY-MM-DD）",
    )
    expiry_list.add_argument(
        "--to", dest="before", type=_parse_export_date,
        help="包含此到期日期及之前的记忆（YYYY-MM-DD）",
    )
    expiry_list.add_argument(
        "--within", type=_parse_non_negative_days, metavar="天数",
        help="只显示未来指定天数内到期的记忆",
    )
    _add_common_options(expiry_list)

    expiry_review = expiry_actions.add_parser("review", help="逐条复核并处理到期记忆")
    expiry_review.add_argument(
        "--status", choices=("all", "upcoming", "expired"), default="upcoming",
        help="到期状态：upcoming（未来 30 天内；默认）、all（全部）、expired（已到期）",
    )
    expiry_review.add_argument(
        "--from", dest="after", type=_parse_export_date,
        help="包含此到期日期及之后的记忆（YYYY-MM-DD）",
    )
    expiry_review.add_argument(
        "--to", dest="before", type=_parse_export_date,
        help="包含此到期日期及之前的记忆（YYYY-MM-DD）",
    )
    expiry_review.add_argument(
        "--within", type=_parse_non_negative_days, metavar="天数",
        help="只显示未来指定天数内到期的记忆",
    )
    _add_common_options(expiry_review)

    pin = commands.add_parser("pin", help="固定一条记忆")
    pin.add_argument("id", type=_parse_positive_id, metavar="ID", help="记忆编号")
    _add_common_options(pin)

    unpin = commands.add_parser("unpin", help="取消固定一条记忆")
    unpin.add_argument("id", type=_parse_positive_id, metavar="ID", help="记忆编号")
    _add_common_options(unpin)

    pinned = commands.add_parser("pinned", help="列出已固定的记忆")
    _add_common_options(pinned)

    source_context = commands.add_parser(
        "source-context", help="按编号查看记忆的来源上下文"
    )
    source_context.add_argument(
        "id", type=_parse_positive_id, metavar="记忆编号", help="要查看来源上下文的记忆编号"
    )
    source_context.add_argument(
        "--limit", type=_parse_positive_limit, default=None, metavar="数量",
        help="最多显示同源记忆数量（1 到 500；默认：全部）",
    )
    _add_common_options(source_context)

    relocate_sources = commands.add_parser(
        "relocate-sources", help="预览或迁移本地来源文件路径"
    )
    relocate_sources.add_argument("--old-root", type=Path, required=True, help="原本地来源根目录")
    relocate_sources.add_argument("--new-root", type=Path, required=True, help="新的本地来源根目录")
    relocate_sources.add_argument(
        "--confirm", action="store_true", help="明确确认迁移并写入数据库；省略时只预览"
    )
    _add_common_options(relocate_sources)

    markdown_export = commands.add_parser(
        "export-markdown", help="将选中的记忆打包导出为 Markdown"
    )
    markdown_export.add_argument("ids", nargs="+", type=int, help="要导出的记忆编号，可提供多个")
    markdown_export.add_argument("--out", type=Path, required=True, help="Markdown 文件保存路径")
    markdown_export.add_argument("--title", default="个人记忆知识包", help="知识包标题（默认：个人记忆知识包）")
    markdown_export.add_argument(
        "--note", action="append", type=_parse_memory_note, default=[],
        help="为某条记忆添加个人备注，格式为 ID=备注，可重复指定",
    )
    _add_common_options(markdown_export)

    profile = commands.add_parser("profile", help="查看或导出人物/项目档案")
    profile.add_argument("--name", required=True, help="人物或项目名称")
    profile.add_argument("--kind", choices=("person", "project"), help="限制档案类型")
    profile.add_argument("--export", type=Path, help="将档案写入此文件")
    profile.add_argument("--format", choices=("markdown", "json"), default="markdown",
                         help="档案输出格式（默认：markdown）")
    profile.add_argument("--alias", action="append", help="添加或替换档案别名，可重复指定")
    profile.add_argument("--clear-aliases", action="store_true", help="清除所有已保存别名")
    profile.add_argument("--pin", type=int, action="append", help="固定关联记忆编号，可重复指定")
    profile.add_argument("--clear-pinned", action="store_true", help="取消固定所有记忆")
    profile.add_argument("--hide", type=int, action="append", help="隐藏关联记忆编号，可重复指定")
    profile.add_argument("--clear-hidden", action="store_true", help="重新显示所有已隐藏记忆")
    profile.add_argument("--correct", action="append", metavar="FIELD=VALUE",
                         help="更正名称或摘要，格式为 FIELD=VALUE；空值表示清除，可重复指定")
    _add_common_options(profile)

    edit = commands.add_parser("edit", help="按编号修改记忆")
    edit.add_argument("id", help="记忆编号")
    edit.add_argument("content", nargs="?", help="替换后的记忆正文")
    edit.add_argument("--text", "--content", dest="text", help="替换后的记忆正文")
    edit.add_argument("--title", help="替换后的标题")
    edit.add_argument("--clear-title", action="store_true", help="清除标题")
    occurrence_date = edit.add_mutually_exclusive_group()
    occurrence_date.add_argument("--occurrence-date", help="事件发生日期（YYYY-MM-DD）")
    occurrence_date.add_argument("--clear-occurrence-date", action="store_true",
                                 help="清除已保存的事件日期")
    expiry_date = edit.add_mutually_exclusive_group()
    expiry_date.add_argument("--expires-on", type=_parse_export_date,
                             help="设置记忆到期日期（YYYY-MM-DD）")
    expiry_date.add_argument("--clear-expires-on", action="store_true",
                             help="清除已保存的到期日期")
    edit.add_argument("--tag", "-t", action="append", default=None,
                      help="替换标签，可重复指定")
    edit.add_argument("--clear-tags", action="store_true", help="清除所有标签")
    _add_common_options(edit)

    correct = commands.add_parser(
        "correct", help="按搜索结果或编号更正记忆，并保留历史版本"
    )
    correct.add_argument("query", nargs="?", help="用于查找待更正记忆的关键词")
    correct.add_argument(
        "--id", type=_parse_positive_id, dest="memory_id", help="直接指定要更正的记忆编号"
    )
    _add_common_options(correct)

    history = commands.add_parser("history", help="查看记忆的历史版本、更正关系和来源")
    history.add_argument("id", type=_parse_positive_id, help="记忆编号")
    _add_common_options(history)

    diff = commands.add_parser(
        "diff",
        help="只读比较同一记忆两个历史版本的正文和来源变化",
        description="按指定版本编号只读比较同一条记忆的正文逐行差异和来源变化；不会写入、恢复或新建版本。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "完整操作示例（请将编号替换为 history 输出中的实际编号）：\n"
            "  memory-hub --db ./memory.sqlite3 add \"周三下午三点开会。\" "
            "--title \"项目会议\" --source-url https://example.org/meeting\n"
            "  memory-hub --db ./memory.sqlite3 correct --id 120\n"
            "  memory-hub --db ./memory.sqlite3 history 120\n"
            "  memory-hub --db ./memory.sqlite3 diff 120 121 123\n"
            "命令参数依次为记忆编号、对比前版本编号和对比后版本编号。\n"
            "差异中 - 表示删除，+ 表示新增，行首空格表示未变化的上下文。\n"
            "更正时按提示输入新正文并确认；版本编号以 history 实际输出为准。"
        ),
    )
    diff.add_argument("memory_id", type=_parse_positive_id, help="记忆编号（history 输出中的任一版本）")
    diff.add_argument("old_id", type=_parse_positive_id, help="对比前版本编号（history 输出）")
    diff.add_argument("new_id", type=_parse_positive_id, help="对比后版本编号（history 输出）")
    _add_common_options(diff)

    restore_version = commands.add_parser(
        "restore-version",
        help="预览差异并恢复记忆的指定历史版本",
        description="先只读预览当前版本与来源版本的正文差异；仅在确认提示中输入“是”后写入新版本。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "完整操作示例（请将编号替换为同一数据库 history 输出中的编号）：\n"
            "  memory-hub --db ./memory.sqlite3 history 120\n"
            "  memory-hub --db ./memory.sqlite3 diff 120 121 123\n"
            "  memory-hub --db ./memory.sqlite3 restore-version --id 123 --version 121\n"
            "恢复命令会先显示预览；确认无误后输入“是”才会追加新版本。"
        ),
    )
    restore_version.add_argument(
        "--id", required=True, type=_parse_positive_id, dest="current_id",
        metavar="CURRENT", help="要恢复的当前版本编号",
    )
    restore_version.add_argument(
        "--version", required=True, type=_parse_positive_id,
        dest="source_version_id", metavar="SOURCE",
        help="同一更正链中要恢复的来源版本编号",
    )
    _add_common_options(restore_version)

    delete = commands.add_parser("delete", help="按编号删除记忆")
    delete.add_argument("id", help="记忆编号")
    _add_common_options(delete)

    markdown_import = commands.add_parser(
        "import-markdown",
        aliases=["import"],
        help="预览并导入 Markdown 文件",
        description="先预览 Markdown 文件，再确认导入；也可只预览或使用 --yes 明确确认。",
    )
    markdown_import.add_argument("path", help="Markdown 文件或目录")
    markdown_import.add_argument("--tag", "-t", action="append", default=[], help="为每条导入记忆添加标签")
    markdown_import_actions = markdown_import.add_mutually_exclusive_group()
    markdown_import_actions.add_argument(
        "--preview-only", action="store_true", help="只显示预览，不写入记忆库"
    )
    markdown_import_actions.add_argument(
        "--yes", action="store_true", help="明确确认导入，无需交互确认"
    )
    _add_common_options(markdown_import)

    markdown_archive_import = commands.add_parser(
        "import-markdown-archive",
        help="将记忆 Markdown 归档导入本地记忆库",
        description="导入由 memory-hub export 生成的 Markdown 记忆归档，不覆盖现有记忆。",
    )
    markdown_archive_import.add_argument("path", help="Markdown 记忆归档文件")
    _add_common_options(markdown_archive_import)

    bookmark_import = commands.add_parser(
        "bookmark-import", help="兼容旧用法：预览或导入浏览器导出的书签 HTML"
    )
    bookmark_import.add_argument("file", help="浏览器导出的 Netscape 书签 HTML 文件")
    bookmark_import.add_argument("--preview", action="store_true", help="只预览书签，不写入记忆库")
    _add_common_options(bookmark_import)

    chat_import = commands.add_parser(
        "import-chat", help="预览或导入导出的对话"
    )
    chat_actions = chat_import.add_subparsers(dest="import_chat_action", required=True)
    chat_preview = chat_actions.add_parser("preview", help="列出导出文件中的会话")
    chat_preview.add_argument(
        "file", help="JSONL 会话文件或 ChatGPT conversations.json 导出文件"
    )
    _add_common_options(chat_preview)
    chat_apply = chat_actions.add_parser(
        "apply", help="将选定会话保存为可搜索记忆"
    )
    chat_apply.add_argument("file", help="JSONL 会话文件或 ChatGPT conversations.json 导出文件")
    chat_apply.add_argument("--conversation", action="append", required=True, dest="conversations",
                            help="要保存的会话编号，可重复指定多个会话")
    chat_apply.add_argument("--branch", action="append", default=[],
                            help="选择对话路径，格式为 会话编号=分支编号，可重复指定")
    _add_common_options(chat_apply)

    chatgpt = commands.add_parser(
        "import-chatgpt", help="导入 ChatGPT 导出的对话并建立可搜索上下文"
    )
    chatgpt.add_argument("file", help="ChatGPT 导出的 conversations.json 文件")
    chatgpt_actions = chatgpt.add_mutually_exclusive_group()
    chatgpt_actions.add_argument("--preview", action="store_true", help="只预览会话数量和内容，不写入记忆库")
    chatgpt_actions.add_argument("--apply", action="store_true", help="执行导入；默认行为，可用于明确指定")
    chatgpt.add_argument("--skip-existing", action="store_true", help="跳过来源会话标识已导入的会话")
    chatgpt.add_argument("--conversation", action="append", default=[], dest="conversations",
                         help="只导入此会话 ID，可重复指定；默认导入全部会话")
    chatgpt.add_argument("--branch", action="append", default=[],
                         help="选择会话分支，格式为 会话ID=分支ID，可重复指定")
    _add_common_options(chatgpt)

    bookmark_import = commands.add_parser(
        "import-bookmarks",
        help="预览或导入浏览器书签",
        description=(
            "导入浏览器导出的 Netscape 书签 HTML。先预览标题与文件夹层级，再确认写入；"
            "只导入 HTTP 或 HTTPS 网址，无效网址会跳过，相同网址只保存一条。"
        ),
        epilog=(
            "示例：\n"
            "  memory-hub import-bookmarks preview examples/bookmark_import/bookmarks.html\n"
            "  memory-hub import-bookmarks preview examples/bookmark_import/bookmarks.html --json\n"
            "  memory-hub import-bookmarks apply examples/bookmark_import/bookmarks.html\n"
            "  memory-hub search Python --folder 学习资料\n"
            "  memory-hub search Python --folder \"学习资料/网页开发\""
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    bookmark_actions = bookmark_import.add_subparsers(
        dest="bookmark_action", required=True
    )
    bookmark_preview = bookmark_actions.add_parser(
        "preview", help="预览书签标题和文件夹层级，不写入记忆库"
    )
    bookmark_preview.add_argument("file", help="浏览器导出的 Netscape 书签 HTML 文件")
    _add_common_options(bookmark_preview)
    bookmark_apply = bookmark_actions.add_parser(
        "apply", help="导入书签并合并已存在的网址"
    )
    bookmark_apply.add_argument("file", help="浏览器导出的 Netscape 书签 HTML 文件")
    _add_common_options(bookmark_apply)

    topic_import = commands.add_parser(
        "import-topic", help="预览或导入主题记忆包"
    )
    topic_import_actions = topic_import.add_subparsers(
        dest="topic_import_action", required=True
    )
    topic_import_preview = topic_import_actions.add_parser(
        "preview", help="预览主题记忆包，不写入记忆库"
    )
    topic_import_preview.add_argument("file", help="主题记忆包 JSON 文件")
    _add_common_options(topic_import_preview)
    topic_import_apply = topic_import_actions.add_parser(
        "apply", help="导入主题记忆包"
    )
    topic_import_apply.add_argument("file", help="主题记忆包 JSON 文件")
    _add_common_options(topic_import_apply)

    commands.add_parser("demo", help="在临时数据库中运行交互示例")

    def add_memory_pack_arguments(memory_pack: argparse.ArgumentParser) -> None:
        memory_pack.description = (
            "只读搜索已有记忆；默认在终端预览可复制的 Markdown，"
            "也可用 --out 保存为 Markdown 或 JSON。"
        )
        memory_pack.add_argument("--keyword", help="按关键词筛选")
        memory_pack.add_argument("--tag", help="按标签筛选")
        memory_pack.add_argument("--source", help="按来源筛选")
        memory_pack.add_argument("--expires-from", type=_parse_export_date,
                                 help="包含此到期日期及之后的记忆（YYYY-MM-DD）")
        memory_pack.add_argument("--expires-to", type=_parse_export_date,
                                 help="包含此到期日期及之前的记忆（YYYY-MM-DD）")
        memory_pack.add_argument("--limit", type=int, help="最多返回数量（1 到 500；默认：20）")
        memory_pack.add_argument("--format", dest="output_format", type=_parse_export_format,
                                 choices=("markdown", "json"), help="输出格式（默认：markdown）")
        memory_pack.add_argument("--out", type=Path, help="输出文件路径；省略时输出到标准输出")
        memory_pack.add_argument("--load-config", type=Path, help="从 JSON 文件载入筛选条件")
        memory_pack.add_argument("--save-config", type=Path, help="将当前筛选条件保存为 JSON 文件")
        _add_common_options(memory_pack)

    memory_pack = commands.add_parser("pack", help="按条件生成记忆上下文包")
    add_memory_pack_arguments(memory_pack)

    memory = commands.add_parser("memory", help="筛选和导出已有记忆")
    memory_commands = memory.add_subparsers(dest="memory_action", required=True)
    memory_pack = memory_commands.add_parser("pack", help="按条件生成记忆上下文包")
    add_memory_pack_arguments(memory_pack)

    people = commands.add_parser("people", help="管理人物笔记和后续事项")
    people.add_argument("people_args", nargs=argparse.REMAINDER)

    add_project_parser(commands)

    context_packs = commands.add_parser(
        "context-pack", aliases=["context-packs"], help="创建和导出已保存的 AI 上下文包"
    )
    context_commands = context_packs.add_subparsers(dest="context_command", required=True)
    context_commands.add_parser("list", help="列出已保存的上下文包")
    context_show = context_commands.add_parser("show", help="查看已保存的上下文包")
    context_show.add_argument("pack", help="上下文包编号或名称")
    context_save = context_commands.add_parser("save", help="创建或更新上下文包")
    context_save.add_argument("name", help="上下文包名称")
    context_save.add_argument("--id", dest="pack_id", type=int, help="要更新的上下文包编号")
    context_save.add_argument("--memory-id", type=int, action="append", dest="memory_ids",
                              help="按此顺序加入记忆；重复指定可设置顺序")
    context_save.add_argument("--background", help="编辑项目背景部分")
    context_save.add_argument("--decisions", help="编辑决策部分")
    context_save.add_argument("--constraints", help="编辑约束部分")
    context_save.add_argument("--open-questions", help="编辑待解答问题部分")
    context_save.add_argument("--word-target", type=int, help="目标字数")
    context_export = context_commands.add_parser("export", help="将已保存的上下文包导出为 Markdown")
    context_export.add_argument("pack", help="上下文包编号或名称")
    context_export.add_argument("--out", required=True, help="Markdown 输出路径")
    for command_parser in (context_commands.choices["list"], context_show, context_save, context_export):
        _add_common_options(command_parser)

    context_card = commands.add_parser(
        "context-card",
        help="从选中的记忆生成 Markdown 上下文卡片",
        description="搜索并按编号选择记忆，预览完整内容后确认导出。",
    )
    context_card.add_argument("query", nargs="?", help="可选搜索词，用于查找候选记忆")
    context_card.add_argument(
        "--id", dest="memory_ids", type=_parse_positive_id, action="append",
        metavar="编号", help="按指定顺序选择记忆编号，可重复指定",
    )
    context_card.add_argument("--title", default="精选记忆上下文卡片", help="上下文卡片标题")
    context_card.add_argument("--out", type=Path, required=True, help="Markdown 文件保存路径")
    context_card.add_argument("--limit", type=int, default=20, help="搜索候选数量（默认：20）")
    context_card.add_argument("--yes", action="store_true", help="确认导出，无需交互提示")
    _add_common_options(context_card)

    project_packs = commands.add_parser(
        "project-pack", aliases=["project-packs"], help="整理并导出可交接的项目资料包"
    )
    project_pack_commands = project_packs.add_subparsers(dest="project_pack_command", required=True)
    project_pack_commands.add_parser("list", help="列出已保存的项目资料包")
    project_pack_create = project_pack_commands.add_parser("create", help="新建项目资料包")
    project_pack_create.add_argument("name", help="项目名称")
    project_pack_create.add_argument("--description", default="", help="项目说明")
    project_pack_show = project_pack_commands.add_parser("show", help="查看资料包及来源变更提示")
    project_pack_show.add_argument("pack", help="资料包编号或名称")
    project_pack_edit = project_pack_commands.add_parser("edit", help="编辑项目说明和资料章节")
    project_pack_edit.add_argument("pack", help="资料包编号或名称")
    project_pack_edit.add_argument("--name", help="修改项目名称")
    project_pack_edit.add_argument("--description", help="修改项目说明")
    project_pack_edit.add_argument("--background", help="编辑项目背景")
    project_pack_edit.add_argument("--decisions", help="编辑已做决定")
    project_pack_edit.add_argument("--next-steps", dest="next_steps", help="编辑待处理事项")
    project_pack_add = project_pack_commands.add_parser("add", help="从已有记忆加入一条引用")
    project_pack_add.add_argument("pack", help="资料包编号或名称")
    project_pack_add.add_argument("memory_id", type=int, help="搜索结果中的记忆编号")
    project_pack_add.add_argument("--note", default="", help="单独保存的用户备注")
    project_pack_add.add_argument("--position", type=int, help="资料顺序（从 1 开始；省略时放在末尾）")
    project_pack_note = project_pack_commands.add_parser("note", help="修改某条引用的用户备注")
    project_pack_note.add_argument("pack", help="资料包编号或名称")
    project_pack_note.add_argument("reference_id", type=int, help="引用编号")
    project_pack_note.add_argument("text", help="新的用户备注；传空字符串可清除")
    project_pack_remove = project_pack_commands.add_parser("remove", help="从资料包移除一条引用")
    project_pack_remove.add_argument("pack", help="资料包编号或名称")
    project_pack_remove.add_argument("reference_id", type=int, help="引用编号，不会删除源记忆")
    project_pack_order = project_pack_commands.add_parser("order", help="按指定顺序排列资料引用")
    project_pack_order.add_argument("pack", help="资料包编号或名称")
    project_pack_order.add_argument("reference_ids", nargs="+", type=int, help="全部引用编号，按目标顺序排列")
    project_pack_refresh = project_pack_commands.add_parser("refresh", help="主动刷新一条引用的记忆快照")
    project_pack_refresh.add_argument("pack", help="资料包编号或名称")
    project_pack_refresh.add_argument("reference_id", type=int, help="引用编号")
    project_pack_export = project_pack_commands.add_parser("export", help="导出离线 Markdown ZIP 资料包")
    project_pack_export.add_argument("pack", help="资料包编号或名称")
    project_pack_export.add_argument("--out", required=True, type=Path, help="ZIP 输出路径")
    for command_parser in project_pack_commands.choices.values():
        _add_common_options(command_parser)

    interval_help = (
        "固定间隔规则：选择“记住了”后，复习间隔依次为 1、3、7、14、30 天，之后每隔 30 天；"
        "选择“再看一次”会重置进度并安排在次日复习。新卡会在创建当天进入今日队列，"
        "暂停的卡片不会进入到期队列。"
    )
    cards = commands.add_parser(
        "cards", help="查看复习卡和今日到期内容", epilog=interval_help
    )
    card_commands = cards.add_subparsers(dest="cards_command", required=True)
    cards_today = card_commands.add_parser(
        "today", help="查看今日到期的复习卡", epilog=interval_help
    )
    cards_today.add_argument("--date", help="查看指定日期到期的卡片（YYYY-MM-DD，默认今天）")
    _add_common_options(cards_today)
    cards_add = card_commands.add_parser("add", help="从已有记忆创建复习卡")
    cards_add.add_argument("memory_id", type=int, help="来源记忆编号")
    cards_add.add_argument("--question", required=True, help="卡片问题")
    cards_add.add_argument("--answer", required=True, help="卡片答案")
    cards_add.add_argument("--excerpt", help="来源摘录；省略时使用记忆正文")
    _add_common_options(cards_add)
    cards_pause = card_commands.add_parser("pause", help="暂停或恢复复习卡")
    cards_pause.add_argument("card_id", type=int, help="复习卡编号")
    pause_action = cards_pause.add_mutually_exclusive_group(required=True)
    pause_action.add_argument("--pause", dest="paused", action="store_true", help="暂停此卡")
    pause_action.add_argument("--resume", dest="paused", action="store_false", help="恢复此卡")
    _add_common_options(cards_pause)

    cards_list = card_commands.add_parser("list", help="按复习状态查看卡片")
    cards_list.add_argument(
        "--status", default="all",
        choices=("all", "due", "scheduled", "upcoming", "paused", "全部", "待复习", "已安排", "未到期", "已暂停"),
        help="筛选状态：全部、待复习、已安排或已暂停（默认：全部）",
    )
    cards_list.add_argument("--date", help="按此日期筛选到期状态（YYYY-MM-DD，默认今天）")
    _add_common_options(cards_list)

    cards_create = card_commands.add_parser("create", help="从一条记忆创建复习卡")
    cards_create.add_argument("note_id", type=int, help="来源记忆编号")
    cards_create.add_argument("question", help="要自测的问题")
    cards_create.add_argument("answer", help="问题答案")
    cards_create.add_argument("--excerpt", help="来源摘录；省略时使用答案")
    _add_common_options(cards_create)

    cards_show = card_commands.add_parser("show", help="查看复习卡问题、答案和来源")
    cards_show.add_argument("card_id", type=int, help="复习卡编号")
    _add_common_options(cards_show)

    cards_edit = card_commands.add_parser("edit", help="修改复习卡内容")
    cards_edit.add_argument("card_id", type=int, help="复习卡编号")
    cards_edit.add_argument("--question", help="修改问题")
    cards_edit.add_argument("--answer", help="修改答案")
    cards_edit.add_argument("--excerpt", help="修改来源摘录")
    _add_common_options(cards_edit)

    cards_answer = card_commands.add_parser("answer", help="记录一次复习结果")
    cards_answer.add_argument("card_id", type=int, help="复习卡编号")
    rating = cards_answer.add_mutually_exclusive_group(required=True)
    rating.add_argument("--remembered", dest="remembered", action="store_true", help="标记为记住了")
    rating.add_argument("--again", dest="remembered", action="store_false", help="标记为再看一次")
    _add_common_options(cards_answer)

    cards_delete = card_commands.add_parser("delete", help="删除复习卡")
    cards_delete.add_argument("card_id", type=int, help="复习卡编号")
    _add_common_options(cards_delete)

    reading = commands.add_parser(
        "reading", aliases=["reading-queue"], help="管理待读资料和阅读进度"
    )
    reading_commands = reading.add_subparsers(dest="reading_command", required=True)
    reading_add = reading_commands.add_parser("add", help="将已有记忆加入待读清单")
    reading_add.add_argument("memory_id", type=int, help="已有记忆编号")
    _add_common_options(reading_add)
    reading_list = reading_commands.add_parser("list", help="查看待读清单")
    reading_list.add_argument("--status", type=_parse_reading_status, metavar="状态",
                              help="按状态筛选：待读/todo、阅读中/reading、已读/done")
    _add_common_options(reading_list)
    reading_update = reading_commands.add_parser("update", help="更新阅读状态、进度或短评")
    reading_update.add_argument("memory_id", type=int, help="清单中的记忆编号")
    reading_update.add_argument("--status", type=_parse_reading_status, metavar="状态",
                                help="阅读状态：待读/todo、阅读中/reading、已读/done")
    reading_update.add_argument("--progress", type=int, help="阅读进度（0 到 100）")
    reading_update.add_argument("--review", help="保存个人短评；传入空文本可清除")
    _add_common_options(reading_update)

    links = commands.add_parser("links", help="浏览和管理记忆之间的知识关联")
    link_commands = links.add_subparsers(dest="links_command", required=True)
    link_add = link_commands.add_parser("add", help="关联两条记忆并添加说明")
    link_add.add_argument("memory_id", type=int, help="第一条记忆编号")
    link_add.add_argument("related_id", type=int, help="要关联的记忆编号")
    link_add.add_argument("--description", default="", help="简短的关联说明")
    _add_common_options(link_add)
    link_list = link_commands.add_parser("list", help="查看一条记忆的所有双向关联")
    link_list.add_argument("memory_id", type=int, help="记忆编号")
    _add_common_options(link_list)
    link_browse = link_commands.add_parser("browse", help="按层级浏览关联记忆图")
    link_browse.add_argument("memory_id", type=_parse_positive_id, metavar="起点编号",
                             help="图遍历起点记忆编号")
    link_browse.add_argument("--depth", type=int, default=2, help="最大浏览层级（默认：2）")
    _add_common_options(link_browse)
    link_edit = link_commands.add_parser("edit", help="修改两条记忆之间的关联说明")
    link_edit.add_argument("memory_id", type=int, help="第一条记忆编号")
    link_edit.add_argument("related_id", type=int, help="已关联的记忆编号")
    link_edit.add_argument("--description", required=True, help="新的简短关联说明")
    _add_common_options(link_edit)
    link_remove = link_commands.add_parser("remove", help="移除两条记忆之间的关联")
    link_remove.add_argument("memory_id", type=int, help="第一条记忆编号")
    link_remove.add_argument("related_id", type=int, help="要取消关联的记忆编号")
    _add_common_options(link_remove)

    mcp = commands.add_parser("mcp", help="通过 MCP 标准输入/输出提供记忆工具")
    mcp.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite 数据库路径")

    serve = commands.add_parser("serve", help="启动浏览器搜索页面和 API")
    serve.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    serve.add_argument("--port", type=int, default=8000, help="监听端口（默认：8000）")
    serve.add_argument("--db", dest="db_path", default=argparse.SUPPRESS, help="SQLite 数据库路径")
    return parser


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _print_local_source_relocation_plan(
    plan: list[dict[str, object]],
    *,
    heading: str,
    old_root: Path,
    new_root: Path,
    applied: bool = False,
) -> None:
    count = sum(item["status"] == ("updated" if applied else "ready") for item in plan)
    action = "已更新" if applied else "可迁移"
    untouched = "未更新" if applied else "未迁移"
    print(f"{heading}：{action} {count} 条，{untouched} {len(plan) - count} 条。")
    print(f"迁移范围：{old_root} → {new_root}")
    for item in plan:
        source = item.get("source_url") or item["source_file"]
        target = item["target_file"]
        target_exists = item["target_exists"]
        if target_exists is True:
            existence = "是"
        elif target_exists is False:
            existence = "否"
        else:
            existence = "不适用"
        status_text = {
            "ready": "可迁移",
            "missing": "目标缺失",
            "skipped": "跳过",
            "updated": "已更新",
        }[item["status"]]
        line = f"- 记忆 #{item['id']}：原来源：{source}；目标存在：{existence}"
        if target is not None:
            line += f"；目标来源：{target}"
        line += f"；状态：{status_text}"
        if item["reason"] and item["status"] != "updated":
            line += f"；失败原因：{item['reason']}"
        print(line)


def _run_local_source_relocation(
    args: argparse.Namespace, db_path: str | Path
) -> int:
    old_root = Path(os.path.abspath(args.old_root.expanduser()))
    new_root = Path(os.path.abspath(args.new_root.expanduser()))
    preview_store = MemoryStore(db_path, read_only=True)
    try:
        preview = preview_store.preview_local_source_relocation(old_root, new_root)
    finally:
        preview_store.close()

    if args.json_output:
        output: dict[str, object] = {
            "preview": preview,
            "old_root": str(old_root),
            "new_root": str(new_root),
            "confirmed": bool(args.confirm),
            "scope_note": (
                "绝对路径仅迁移旧目录内的本地来源；相对来源标识按旧目录下的相对路径解释。"
                "范围外绝对路径、网页来源和不支持的 Windows 路径会列为跳过并保持不变。"
            ),
            "relative_source_note": (
                "相对 source_file 按 --old-root 下的相对路径解释并映射到 --new-root；"
                "预览保留数据库中的原始 source_file 值。"
            ),
        }
        if not args.confirm:
            _print_json(output)
            return 0
    else:
        _print_local_source_relocation_plan(
            preview,
            heading="本地来源迁移预览",
            old_root=old_root,
            new_root=new_root,
        )
        print(
            "绝对路径仅迁移旧目录内的本地来源；相对来源标识按旧目录下的相对路径解释。"
            "范围外绝对路径、网页来源和不支持的 Windows 路径会列为跳过且不会修改。"
        )
        if not args.confirm:
            print("当前为纯预览，数据库未修改；如确认迁移，请添加 --confirm。")
            return 0
        count = sum(item["status"] == "ready" for item in preview)
        print(f"将按 --confirm 明确授权迁移 {count} 条记忆。")

    store = MemoryStore(db_path)
    try:
        result = store.apply_local_source_relocation(old_root, new_root)
    finally:
        store.close()

    if args.json_output:
        output["result"] = result
        _print_json(output)
    else:
        _print_local_source_relocation_plan(
            result, heading="迁移结果", old_root=old_root, new_root=new_root, applied=True
        )
    return 0


def _markdown_filename_date(filename: object) -> str | None:
    """Return the canonical date prefix from a Markdown filename, if valid.

    The importer stores the parsed date on imported records.  Keeping this
    small check in the CLI lets previews explain why an older, undated note
    has no occurrence date while remaining compatible with the generic
    Markdown importer.
    """
    value = str(filename or "")
    prefix = value[:10]
    if len(prefix) != 10 or prefix[4] != "-" or prefix[7] != "-":
        return None
    if not (prefix[:4].isdigit() and prefix[5:7].isdigit() and prefix[8:10].isdigit()):
        return None
    try:
        parsed = datetime.strptime(prefix, "%Y-%m-%d").date()
    except ValueError:
        return None
    return parsed.isoformat()


def _markdown_item_date(item: Mapping[str, object]) -> str | None:
    value = item.get("occurrence_date")
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and value:
        return value
    return _markdown_filename_date(item.get("filename") or item.get("source_file"))


def _print_markdown_preview(
    previews: list[dict[str, object]], *, file: TextIO | None = None
) -> None:
    if not previews:
        print("没有可导入 Markdown。", file=file)
        return

    print(f"导入预览（{len(previews)} 个 Markdown 文件）：", file=file)
    for preview in previews:
        source_file = preview.get("source_file") or preview.get("filename", "（未知文件）")
        print(f"\n文件：{source_file}", file=file)
        if preview.get("error"):
            print(f"  预览失败：{preview['error']}", file=file)
            continue
        occurrence_date = _markdown_item_date(preview)
        if occurrence_date:
            print(f"  日期：{occurrence_date}", file=file)
        else:
            print("  日期：无法识别日期，仍可按普通 Markdown 导入。", file=file)
        print(f"  标题：{preview.get('title') or '（无标题）'}", file=file)
        content = str(preview.get("content") or "（空内容）")
        print("  正文预览：", file=file)
        print(textwrap.indent(content, "    "), file=file)


def _print_markdown_import_results(results: list[dict[str, object]]) -> None:
    failures = [result for result in results if result.get("error")]
    skipped = [
        result for result in results
        if not result.get("error")
        and (
            result.get("skipped")
            or result.get("duplicate")
            or result.get("status") in {"skipped", "duplicate"}
        )
    ]
    successes = [result for result in results if not result.get("error") and result not in skipped]
    print(
        f"导入结果：成功 {len(successes)} 个，"
        f"跳过 {len(skipped)} 个，失败 {len(failures)} 个。"
    )
    for result in results:
        filename = result.get("source_file") or result.get("filename", "（未知文件）")
        if result.get("error"):
            print(f"- {filename}：导入失败：{result['error']}")
        elif result in skipped:
            reason = result.get("reason") or result.get("message") or "重复内容"
            print(f"- {filename}：已跳过：{reason}。")
        elif result.get("changed") or result.get("status") == "changed":
            print(
                f"- {filename}：来源冲突，内容已变化；已保留原记忆，"
                f"另存为记忆 #{result['id']}。"
            )
        else:
            print(f"- {filename}：已导入为记忆 #{result['id']}。")


def _run_markdown_import(args: argparse.Namespace, store: MemoryStore) -> int:
    previews = store.preview_markdown(args.path)
    preview_failed = any(preview.get("error") for preview in previews)
    output = sys.stderr if args.json_output else sys.stdout

    if args.preview_only or not previews:
        if args.json_output:
            if not previews:
                print("没有可导入 Markdown。", file=sys.stderr)
            _print_json(previews)
        else:
            _print_markdown_preview(previews)
        return 1 if preview_failed else 0

    _print_markdown_preview(previews, file=output)

    if not args.yes:
        if sys.stdin.isatty():
            print(
                "确认导入以上 Markdown？请输入“是”确认；其他输入取消：[y/N] ",
                end="", file=output, flush=True,
            )
            try:
                answer = input().strip()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            message = "已取消导入。"
        else:
            answer = ""
            message = "非交互模式未确认导入，已取消；如需写入请使用 --yes。"
        if answer.casefold() not in {"y", "yes", "是"}:
            print(message, file=output)
            if args.json_output:
                _print_json({"cancelled": True, "preview": previews})
            return 1 if preview_failed else 0

    results = store.import_markdown(args.path, tags=args.tag)
    if args.json_output:
        _print_json(results)
    else:
        _print_markdown_import_results(results)
    return 1 if preview_failed or any(result.get("error") for result in results) else 0


def _run_markdown_archive_import(args: argparse.Namespace, store: MemoryStore) -> int:
    from memory_hub.markdown_archive import read_markdown_archive

    records = read_markdown_archive(args.path)
    results = store.import_markdown_archive(records)
    added = [result for result in results if result.get("status") == "added"]
    skipped = sum(result.get("status") == "skipped" for result in results)

    if args.json_output:
        output = {
            "added": len(added),
            "skipped": skipped,
            "records": [{"id": result["id"], "title": result["title"]} for result in added],
            "items": results,
        }
        if not results:
            output["message"] = "归档中没有可导入的有效记忆，新增记忆 0 条，跳过 0 条。"
        _print_json(output)
    else:
        if not results:
            print("归档中没有可导入的有效记忆，新增记忆 0 条，跳过 0 条。")
            return 0
        print(f"Markdown 归档导入完成：新增 {len(added)} 条记忆，跳过 {skipped} 条。")
        for record in added:
            title = record["title"] or "（无标题）"
            print(f"- {title}：记忆 #{record['id']}")
    return 0


def _print_backup_preview(preview: object) -> None:
    if not isinstance(preview, dict):
        print(f"备份预览：{preview}")
        return

    categories = (
        ("new", "新增"),
        ("duplicate", "重复"),
        ("conflict", "冲突"),
    )
    counts = preview.get("counts", {})
    records = preview.get("records", [])
    if not isinstance(counts, dict):
        counts = {}
    if not isinstance(records, list):
        records = []
    format_errors = preview.get("format_errors", [])
    if not isinstance(format_errors, list):
        format_errors = []
    invalid_count = preview.get("format_error_count", len(format_errors))
    if isinstance(invalid_count, bool) or not isinstance(invalid_count, int):
        invalid_count = len(format_errors)
    print(
        "备份预览："
        + "，".join(
            f"{label} {counts.get(key, 0)} 条"
            for key, label in (
                ("new", "新增"),
                ("duplicates", "重复"),
                ("conflicts", "冲突"),
            )
        )
        + f"，无效 {invalid_count} 条"
    )
    for key, label in categories:
        items = [
            item for item in records
            if isinstance(item, dict) and item.get("classification") == key
        ]
        if not items:
            continue
        print(f"{label}项目：")
        for position, item in enumerate(items, start=1):
            record = item.get("record", {})
            if not isinstance(record, dict):
                record = {}
            index = item.get("index", position - 1)
            title = record.get("title") or "（无标题）"
            source = (
                record.get("source_url")
                or record.get("source_file")
                or record.get("source_conversation_id")
                or "（无来源）"
            )
            content = " ".join(str(record.get("content") or "").split())
            if len(content) > 160:
                content = content[:157] + "..."
            tags = "、".join(record.get("tags", [])) or "（无标签）"
            reason = item.get("reason", "（未提供原因）")
            print(
                f"- 索引 {index}：{title}；来源：{source}；标签：{tags}；"
                f"正文：{content}；原因：{reason}"
            )


def _run_backup(args: argparse.Namespace, db_path: str | Path) -> int:
    try:
        from memory_hub.portable_backup import (
            export_backup,
            preview_backup,
            read_backup,
            restore_backup,
            serialize_backup_jsonl,
        )
    except ImportError as error:
        print(f"错误：便携备份功能无法加载：{error}", file=sys.stderr)
        return 2

    store = MemoryStore(db_path)
    try:
        if args.backup_action == "export":
            payload = export_backup(store)
            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            if args.format == "jsonl":
                if not isinstance(payload, dict):
                    raise ValueError("JSONL 导出需要便携备份对象")
                backup_text = serialize_backup_jsonl(payload)
            elif isinstance(payload, bytes):
                backup_text = payload.decode("utf-8")
            elif isinstance(payload, str):
                backup_text = payload
            else:
                backup_text = json.dumps(payload, ensure_ascii=False, indent=2)
            destination.write_text(backup_text, encoding="utf-8")
            if args.json_output:
                _print_json({"path": str(destination), "exported": True})
            else:
                print(f"便携备份已导出到：{destination}")
            return 0

        payload = read_backup(args.path)
        preview = preview_backup(store, payload)
        if args.backup_action == "preview":
            if args.json_output:
                _print_json(preview)
            else:
                _print_backup_preview(preview)
            return 0

        if not args.json_output:
            _print_backup_preview(preview)
        result = restore_backup(
            store,
            payload,
            duplicates=args.duplicates,
            conflicts=args.conflicts,
        )
        format_errors = result.get("format_errors", [])
        if not isinstance(format_errors, list):
            format_errors = []
        counts = result.get("counts", {})
        if not isinstance(counts, dict):
            counts = {}
        added = counts.get("added", len(result.get("restored", [])))
        skipped = counts.get("skipped", len(result.get("skipped", [])))
        if args.json_output:
            _print_json({"preview": preview, "restore": result})
        else:
            for error in format_errors:
                if isinstance(error, dict):
                    print(f"格式错误：第 {error.get('line', '?')} 行：{error.get('reason', '未知原因')}")
            print(
                "备份恢复完成："
                f"新增 {added} 条，"
                f"跳过 {skipped} 条，"
                f"格式错误 {len(format_errors)} 条。"
            )
        return 0
    except (OSError, sqlite3.Error, TypeError, ValueError) as error:
        print(f"错误：便携备份操作失败：{error}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _format_reading_item(item: dict[str, object]) -> str:
    status = {"todo": "待读", "reading": "阅读中", "done": "已读"}.get(
        str(item["status"]), str(item["status"])
    )
    title = item.get("title") or "（无标题）"
    content = str(item.get("content") or "").strip()
    lines = [f"#{item['memory_id']}  {title}", f"状态：{status}  进度：{item['progress']}%"]
    if item.get("source_url"):
        lines.append(f"网址：{item['source_url']}")
    if item.get("review"):
        lines.append(f"短评：{item['review']}")
    if content:
        lines.append(content)
    return "\n".join(lines)


def _run_reading_command(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.reading_queue import ReadingQueueStore

    queue = ReadingQueueStore(db_path)
    try:
        if args.reading_command == "add":
            result = queue.add(args.memory_id)
        elif args.reading_command == "list":
            result = queue.list(status=args.status)
        else:
            if args.status is None and args.progress is None and args.review is None:
                print("错误：请至少指定 --status、--progress 或 --review", file=sys.stderr)
                return 2
            result = queue.update(
                args.memory_id,
                status=args.status,
                progress=args.progress,
                review=args.review,
            )

        if args.json_output:
            _print_json(result)
        elif isinstance(result, list):
            if not result:
                print("清单为空。")
            else:
                print("\n\n".join(_format_reading_item(item) for item in result))
        else:
            print(_format_reading_item(result))
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        queue.close()


def _format_knowledge_link(item: dict[str, object]) -> str:
    title = str(item.get("title") or "（无标题）")
    content = str(item.get("content") or "").strip().replace("\n", " ")
    if len(content) > 180:
        content = content[:177] + "…"
    lines = [f"#{item['related_id']}  {title}"]
    if item.get("description"):
        lines.append(f"关联说明：{item['description']}")
    if content:
        lines.append(content)
    if item.get("source_url"):
        lines.append(f"网址：{item['source_url']}")
    return "\n".join(lines)


def _format_knowledge_graph_item(item: dict[str, object]) -> str:
    depth = int(item["depth"])
    title = str(item.get("title") or "（无标题）")
    path = " → ".join(f"#{memory_id}" for memory_id in item["path"])
    indent = "  " * (depth - 1)
    return f"{indent}#{item['id']}  {title}（第 {depth} 层；路径：{path}）"


def _run_links_command(args: argparse.Namespace, db_path: str | Path) -> int:
    store = MemoryStore(db_path)
    try:
        action = args.links_command
        if action == "add":
            if store.get(args.memory_id) is None:
                print(f"错误：没有找到记忆 #{args.memory_id}。", file=sys.stderr)
                return 1
            if store.get(args.related_id) is None:
                print(f"错误：没有找到记忆 #{args.related_id}。", file=sys.stderr)
                return 1
            result = store.add_knowledge_link(args.memory_id, args.related_id, args.description)
            if result is None:
                print("错误：请确认两条记忆都存在。", file=sys.stderr)
                return 1
        elif action == "edit":
            result = store.update_knowledge_link(
                args.memory_id, args.related_id, args.description
            )
            if result is None:
                print("错误：没有找到这两条记忆之间的关联。", file=sys.stderr)
                return 1
        elif action == "remove":
            removed = store.remove_knowledge_link(args.memory_id, args.related_id)
            if not removed:
                print("错误：没有找到这两条记忆之间的关联。", file=sys.stderr)
                return 1
            result = {"memory_id": args.memory_id, "related_id": args.related_id, "removed": True}
        elif action == "browse":
            if store.get(args.memory_id) is None:
                print(f"错误：没有找到记忆 #{args.memory_id}。", file=sys.stderr)
                return 1
            result = store.browse_knowledge_links(args.memory_id, depth=args.depth)
        else:
            if store.get(args.memory_id) is None:
                print(f"错误：没有找到记忆 #{args.memory_id}。", file=sys.stderr)
                return 1
            result = store.list_knowledge_links(args.memory_id)

        if args.json_output:
            _print_json(result)
        elif isinstance(result, list):
            if not result:
                if action == "browse":
                    print(f"记忆 #{args.memory_id} 在 {args.depth} 层内没有关联记忆。")
                else:
                    print("尚无关联记忆。")
            elif action == "browse":
                print("\n".join(_format_knowledge_graph_item(item) for item in result))
            else:
                print("\n\n".join(_format_knowledge_link(item) for item in result))
        elif action == "remove":
            print(f"已移除记忆 #{args.memory_id} 与 #{args.related_id} 之间的关联。")
        else:
            print(
                f"记忆 #{args.memory_id} 已关联记忆 #{result['related_id']}。"
                if action == "add" else
                f"已更新记忆 #{args.memory_id} 与 #{result['related_id']} 的关联说明。"
            )
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _print_bookmark_folders(folders: list[dict[str, object]], depth: int = 0) -> None:
    for folder in folders:
        indent = "  " * depth
        print(f"{indent}文件夹：{folder['name']}（{folder['bookmark_count']} 条书签）")
        _print_bookmark_folders(folder["children"], depth + 1)  # type: ignore[arg-type]


def _run_bookmark_preview(file: str, json_output: bool) -> int:
    from memory_hub.bookmark_import import preview_bookmarks

    preview = preview_bookmarks(file)
    if json_output:
        _print_json({
            **preview,
            "preview_count": preview["count"],
            "bookmarks": preview["items"],
        })
        return 0
    valid_count = preview.get("valid_count", preview["count"])
    invalid_url_count = preview.get("invalid_url_count", 0)
    print(
        f"书签预览：共发现 {preview['count']} 条，有效 {valid_count} 条，"
        f"无效网址 {invalid_url_count} 条；包含 {preview['unique_url_count']} 个不同网址。"
    )
    print(
        f"重复网址 {preview['duplicate_url_group_count']} 组，"
        f"多出 {preview['duplicate_bookmark_count']} 条重复收藏。"
    )

    _print_bookmark_folders(preview["folders"])  # type: ignore[arg-type]
    for item in preview["items"]:
        folder_path = item.get("folder_path") or item.get("folders") or []
        if isinstance(folder_path, (list, tuple)):
            folder_label = " / ".join(str(part) for part in folder_path)
        else:
            folder_label = str(folder_path)
        title = str(item.get("title") or item.get("url") or "（无标题）")
        print(f"  [{folder_label or '未分类'}] {title}")
        print(f"    {item['url']}")
    return 0


def _run_bookmark_apply(file: str, store: MemoryStore, json_output: bool) -> int:
    from memory_hub.bookmark_import import import_bookmarks

    result = import_bookmarks(store, file)
    if json_output:
        _print_json(result)
    else:
        skipped = result.get("skipped", 0)
        print(
            f"书签导入完成：新增 {result['added']} 条，已存在 {result['existing']} 条，"
            f"跳过 {skipped} 条。"
        )
    return 0


def _expiry_status(expires_on: str) -> str:
    days_until_expiry = (date.fromisoformat(expires_on) - date.today()).days
    if days_until_expiry < 0:
        return "已过期"
    if days_until_expiry == 0:
        return "今日到期"
    if days_until_expiry <= 30:
        return "即将到期"
    return "未到期"


def _format_note(note: dict[str, object]) -> str:
    tags = note["tags"]
    created = str(note["created_at"])
    try:
        created = datetime.fromisoformat(created).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    except ValueError:
        pass
    lines = [f"#{note['id']}  {created}"]
    if note["title"]:
        lines.append(f"标题：{note['title']}")
    lines.append(f"标签：{'、'.join(tags) if tags else '无'}")
    if note.get("record_type") and note["record_type"] != "note":
        record_type = {
            "conversation": "对话",
            "bookmark": "书签",
            "person": "人物",
            "project": "项目",
            "inbox": "收件箱条目",
        }.get(str(note["record_type"]), note["record_type"])
        lines.append(f"类型：{record_type}")
    folder_paths = note.get("folder_paths") or (
        [note["folder_path"]] if note.get("folder_path") else []
    )
    if folder_paths:
        lines.append(f"文件夹：{'、'.join(str(path) for path in folder_paths)}")
    if note.get("people"):
        lines.append(f"人物：{'、'.join(str(person) for person in note['people'])}")
    projects = note.get("projects") or ([note["project"]] if note.get("project") else [])
    if projects:
        lines.append(f"项目：{'、'.join(str(project) for project in projects)}")
    if note.get("source_url"):
        lines.append(f"原始来源：{note['source_url']}")
    expires_on = note.get("expires_on")
    if expires_on:
        lines.append(
            f"到期状态：{_expiry_status(str(expires_on))}（到期日：{expires_on}）"
        )
    lines.append("")
    lines.append(str(note["content"]))
    return "\n".join(lines)


def _run_expiry_review(args: argparse.Namespace, store: MemoryStore) -> int:
    if args.json_output:
        print("错误：交互式到期复核命令不支持 --json。", file=sys.stderr)
        return 2

    records = store.list_by_expiry(
        status=args.status,
        after=args.after,
        before=args.before,
        within=args.within,
    )
    if not records:
        print("暂无符合条件的记忆。")
        return 0

    print(f"到期复核候选（{len(records)} 条）：")
    for record in records:
        print(
            f"  #{record['id']}  到期日：{record['expires_on']}  "
            f"标题：{record.get('title') or '（无标题）'}"
        )

    actions = {
        "k": "keep", "keep": "keep", "保留": "keep",
        "d": "delete", "delete": "delete", "删除": "delete",
        "s": "skip", "skip": "skip", "跳过": "skip",
        "q": "quit", "quit": "quit", "退出": "quit",
    }
    for record in records:
        memory_id = record["id"]
        print(f"\n待复核记忆 #{memory_id}：")
        print(_format_note(record))
        print(f"到期日期：{record['expires_on']}")

        while True:
            try:
                answer = input("操作：[k]保留 / [d]删除 / [s]跳过 / [q]退出：")
            except EOFError:
                print("输入结束，到期复核已退出。")
                return 0
            action = actions.get(answer.strip().casefold())
            if action is None:
                print("无效选项，请选择 k（保留）、d（删除）、s（跳过）或 q（退出）。")
                continue

            if action == "quit":
                print("到期复核已退出。")
                return 0
            if action == "keep":
                updated = store.edit(memory_id, clear_expires_on=True)
                if updated is None:
                    print(f"记忆 #{memory_id} 已不存在，未作更改。")
                else:
                    print(f"已保留记忆 #{memory_id}，并清除到期日期。")
            elif action == "delete":
                if store.delete(memory_id):
                    print(f"已删除记忆 #{memory_id}。")
                else:
                    print(f"记忆 #{memory_id} 已不存在，未作更改。")
            else:
                print(f"已跳过记忆 #{memory_id}。")
            break

    print("到期复核完成。")
    return 0


def _run_duplicates(args: argparse.Namespace, store: MemoryStore) -> int:
    from memory_hub.duplicate_review import find_groups, mark_kept, merge_records

    action = args.duplicates_action
    if action == "list":
        entity = getattr(args, "entity", None)
        threshold = getattr(args, "threshold", 0.48)
        groups = find_groups(
            store,
            threshold=threshold,
            entity=entity,
        )
        if args.json_output:
            _print_json(groups)
        elif not groups:
            if entity is None:
                print("没有找到达到相似度阈值的记忆组。")
            else:
                entity_records = {
                    int(record["id"])
                    for record in store.search(
                        limit=None,
                        archive_status="all",
                        include_superseded=True,
                    )
                    if record["record_type"] == "note"
                    and entity.strip().casefold() in {
                        str(value).strip().casefold()
                        for value in [
                            *(record.get("people") or []),
                            *(record.get("projects") or []),
                        ]
                    }
                }
                if not entity_records:
                    print(f"没有找到关联实体“{entity}”的记忆。")
                else:
                    print(
                        f"实体“{entity}”有 {len(entity_records)} 条关联记忆，"
                        "但没有找到达到相似度阈值的疑似重复或冲突组。"
                    )
        else:
            for group in groups:
                if entity is None:
                    print(f"相似记忆组（相似度 {float(group['score']):.2f}）：")
                else:
                    signal_labels = {
                        "repeated": "重复",
                        "possible_conflict": "疑似冲突",
                        "overwritten": "有覆盖关系",
                        "needs_review": "需人工复核",
                    }
                    reasons = "、".join(
                        signal_labels[signal]
                        for signal in group.get("signals", [])
                        if signal in signal_labels
                    ) or "文本相似、需人工复核"
                    print(
                        f"实体“{entity}”的疑似重复/冲突组（需人工复核；"
                        f"相似度 {float(group['score']):.2f}；阈值 {threshold:.2f}；"
                        f"候选原因（仅为疑似线索，非确定结论）：{reasons}）："
                    )
                for record in group["records"]:
                    if entity is None:
                        print(_format_note(record))
                        if record.get("source_file"):
                            print(f"来源文件：{record['source_file']}")
                        if record.get("source_conversation_id"):
                            print(f"来源对话：{record['source_conversation_id']}")
                    else:
                        print(f"记忆 #{record['id']}")
                        print(f"创建时间：{record.get('created_at') or '（未知时间）'}")
                        print(f"标题：{record.get('title') or '（无标题）'}")
                        print(f"正文：{record.get('content') or ''}")
                        for field, label in (
                            ("source", "来源"),
                            ("source_url", "来源网址"),
                            ("source_file", "来源文件"),
                            ("source_conversation_id", "来源对话"),
                            ("source_conversation_branch", "来源对话分支"),
                        ):
                            if record.get(field):
                                print(f"{label}：{record[field]}")
                    print()
        return 0
    if action == "find":
        from memory_hub.duplicate_review import find_similar_records

        candidates = find_similar_records(
            store,
            args.text,
            threshold=args.threshold,
            limit=args.limit,
        )
        if args.json_output:
            _print_json(candidates)
        elif not candidates:
            print("没有找到达到相似度阈值的相似记忆。")
        else:
            for candidate in candidates:
                record = candidate.get("record", candidate)
                score = float(candidate["score"])
                print(f"相似度：{score:.2f}")
                print(f"记忆 #{record['id']}")
                print(f"创建时间：{record.get('created_at') or '（未知时间）'}")
                print(f"标题：{record.get('title') or '（无标题）'}")
                if record.get("content"):
                    print(f"正文：{record['content']}")
                for field, label in (
                    ("source", "来源"),
                    ("source_url", "来源网址"),
                    ("source_file", "来源文件"),
                    ("folder_path", "来源文件夹"),
                    ("source_conversation_id", "来源对话"),
                    ("source_conversation_branch", "来源对话分支"),
                ):
                    if record.get(field):
                        print(f"{label}：{record[field]}")
                print()
        return 0
    if action == "keep":
        records = [store.get(note_id) for note_id in args.ids]
        if any(record is None for record in records):
            missing = [note_id for note_id, record in zip(args.ids, records) if record is None]
            raise ValueError(f"找不到记忆编号：{', '.join(map(str, missing))}")
        mark_kept(store, args.ids)
        result = {"decision": "keep", "kept": records}
        if args.json_output:
            _print_json(result)
        else:
            print("已确认分别保留以下记忆：")
            for record in records:
                print(_format_note(record))
        return 0
    if action == "merge":
        result = merge_records(store, args.keep_id, args.merge_ids, args.content)
        if args.json_output:
            _print_json(result)
        else:
            record = result.get("record", result) if isinstance(result, dict) else result
            _print_result(record, False)
            merged_sources = result.get("merged_sources", []) if isinstance(result, dict) else []
            _print_merged_sources(merged_sources)
            print("合并完成，更新后的记忆已可搜索。")
        return 0
    raise ValueError(f"未知的相似记忆操作：{action}")


def _print_merged_sources(sources: object) -> None:
    if not isinstance(sources, list) or not sources:
        return
    print("合并前的原始条目：")
    for source in sources:
        if not isinstance(source, dict):
            print(f"  {source}")
            continue
        print(f"  #{source.get('id')} {source.get('title') or '（无标题）'}")
        for field, label in (("source_url", "网址"), ("source_file", "文件"),
                             ("source_conversation_id", "来源对话")):
            if source.get(field):
                print(f"    {label}：{source[field]}")
        if source.get("content"):
            print(f"    原文：{source['content']}")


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


def _format_archived_note(note: dict[str, object]) -> str:
    formatted = _format_note(note)
    archived_at = note.get("archived_at")
    if archived_at:
        lines = formatted.splitlines()
        lines.insert(1, f"归档时间：{archived_at}")
        return "\n".join(lines)
    return formatted


def _run_archive_command(args: argparse.Namespace, store: MemoryStore) -> int:
    records = store.archive_memories(
        query=(args.keyword or ""),
        tags=args.tag,
        after=args.after,
        before=args.before,
    )
    result = {"count": len(records), "records": records}
    if args.json_output:
        _print_json(result)
    elif not records:
        print("没有记忆被归档（0 条）；可能没有符合条件的记忆，或这些记忆已经归档。")
    else:
        print(f"已归档 {len(records)} 条记忆：")
        print("\n\n".join(_format_archived_note(record) for record in records))
    return 0


def _run_archived_command(args: argparse.Namespace, store: MemoryStore) -> int:
    records = store.list_archived(
        query=(args.keyword or ""),
        tags=args.tag,
        after=args.after,
        before=args.before,
        limit=args.limit,
    )
    result = {"count": len(records), "records": records}
    if args.json_output:
        _print_json(result)
    elif not records:
        print("没有找到符合条件的已归档记忆（0 条）。")
    else:
        print(f"已归档记忆（{len(records)} 条）：")
        print("\n\n".join(_format_archived_note(record) for record in records))
    return 0


def _run_restore_command(args: argparse.Namespace, store: MemoryStore) -> int:
    ids = list(dict.fromkeys(args.ids))
    records = store.restore_memories(ids)
    result = {"count": len(records), "records": records}
    if args.json_output:
        _print_json(result)
    elif not records:
        print("没有记忆被恢复（0 条）；可能编号不存在，或这些记忆已经处于未归档状态。")
    else:
        print(f"已恢复 {len(records)} 条记忆：")
        print("\n\n".join(_format_note(record) for record in records))
    return 0


def _format_search_card(card: dict[str, object], *, timeline: bool = False) -> str:
    """Render an enriched search result while retaining the familiar note layout."""
    note = dict(card)
    rendered = [_format_note(note).rstrip()]
    if timeline:
        for source_line in _timeline_source_lines(card):
            if source_line not in rendered[0]:
                rendered.append(source_line)
        rendered.append(f"最近更新时间：{card.get('updated_at') or '（未知）'}")
        rendered.append(f"版本历史：memory-hub history {card.get('id')}")
    matched_terms = card.get("matched_terms")
    if matched_terms:
        rendered.append(f"命中词：{'、'.join(str(term) for term in matched_terms)}")
    rendered.append(f"查看全文：memory-hub show {card.get('id')}")
    if any(card.get(field) for field in (
        "source_url", "source_file", "source_conversation_id"
    )):
        rendered.append(f"查看来源上下文：memory-hub source-context {card.get('id')}")
    source_action = card.get("source_action")
    if source_action:
        if isinstance(source_action, dict):
            label = source_action.get("label", "打开来源记录")
            href = source_action.get("href")
            rendered.append(f"来源：{label}" + (f"（{href}）" if href else ""))
        else:
            rendered.append(f"来源：{source_action}")
    neighbors = card.get("neighbors")
    if neighbors:
        nearby = []
        for event in neighbors:
            label = event.get("title") or f"Memory #{event.get('id')}"
            nearby.append(f"  {str(event.get('created_at', ''))[:16]}  {label}")
        rendered.append("相邻事件：\n" + "\n".join(nearby))
    return "\n".join(rendered)


def _source_context_not_found(memory_id: int) -> int:
    print(f"未找到编号为 {memory_id} 的记忆。", file=sys.stderr)
    return 1


def _run_source_context(args: argparse.Namespace, store: MemoryStore) -> int:
    context = store.source_context(args.id, limit=getattr(args, "limit", None))
    if context is None:
        return _source_context_not_found(args.id)

    source_field = context.get("source_field")
    source_value = context.get("source_value")
    records = context.get("records", [])
    has_source = bool(source_field) and source_value not in (None, "") and bool(records)
    message = None
    if not has_source:
        message = "该记忆没有来源信息，无法查找同源记录。"
    elif len(records) == 1:
        message = "该来源仅有当前记忆，没有同源前后记录。"

    if args.json_output:
        _print_json({**context, "message": message} if message else context)
        return 0

    if has_source:
        print(f"来源上下文（记忆 #{args.id}）")
        print(f"来源字段：{source_field}")
        print(f"来源值：{source_value}")
    if message:
        print(message)
    for record in records:
        marker = "【当前命中项】 " if record.get("id") == args.id else ""
        print(f"\n{marker}#{record.get('id')}")
        print(f"时间：{record.get('created_at') or '（未知）'}")
        if record.get("title"):
            print(f"标题：{record['title']}")
        print(f"正文：{record.get('content') or ''}")
        print(f"详情：memory-hub show {record.get('id')}")
    return 0


def _print_search_result(
    value: object, json_output: bool, timeline: bool, tags: list[str] | None = None
) -> None:
    if json_output:
        _print_json(value)
        return
    empty_message = (
        "没有找到符合所选标签及其他搜索条件的记忆。"
        if tags
        else "没有找到符合当前搜索条件的记忆。"
    )
    if timeline and isinstance(value, dict) and isinstance(value.get("groups"), list):
        groups = value["groups"]
        if not groups:
            print(empty_message)
            return
        sections = []
        for group in groups:
            cards = group.get("results", [])
            rendered = [f"{group.get('date', 'Undated')}"]
            rendered.extend(_format_search_card(card, timeline=True) for card in cards)
            sections.append("\n\n".join(rendered))
        print("\n\n".join(sections))
        return
    if isinstance(value, list):
        if not value:
            print(empty_message)
            return
        print("\n\n".join(_format_search_card(card) for card in value))
        return
    _print_result(value, False)


def _correction_metadata(record: dict[str, object]) -> list[str]:
    lines = []
    if record.get("source_url"):
        lines.append(f"来源网址：{record['source_url']}")
    if record.get("source_file"):
        lines.append(f"来源文件：{record['source_file']}")
    if record.get("source_conversation_id"):
        branch = record.get("source_conversation_branch")
        source = str(record["source_conversation_id"])
        lines.append(f"来源对话：{source}" + (f"（分支：{branch}）" if branch else ""))
    if not any(record.get(key) for key in ("source_url", "source_file", "source_conversation_id")):
        lines.append("来源：（无来源）")
    tags = record.get("tags") or []
    lines.append(f"标签：{'、'.join(str(tag) for tag in tags) if tags else '（无标签）'}")
    return lines


def _print_correction_record(
    label: str, record: dict[str, object], *, file: TextIO | None = None,
) -> None:
    title = record.get("title") or "（无标题）"
    print(f"{label} #{record['id']}：{title}", file=file)
    time_label = "更正时间" if record.get("supersedes_id") is not None else "创建时间"
    print(f"{time_label}：{record.get('created_at') or '（未知）'}", file=file)
    print(f"最近更新时间：{record.get('updated_at') or '（未知）'}", file=file)
    print(f"正文：{record.get('content') or ''}", file=file)
    for line in _correction_metadata(record):
        print(line, file=file)


def _run_correction(args: argparse.Namespace, store: MemoryStore) -> int:
    query = args.query
    if args.memory_id is not None:
        selected = store.get(args.memory_id)
        if selected is None:
            print(f"未找到记忆 #{args.memory_id}，无法更正。", file=sys.stderr)
            return 1
        history = store.version_history(selected["id"])
        current = next(
            (version for version in history if version.get("is_current") is True),
            None,
        )
        if current is not None and current["id"] != selected["id"]:
            current_id = current["id"]
            print(
                f"无法更正记忆 #{selected['id']}：该版本已被取代；"
                f"请更正当前版本 #{current_id}。",
                file=sys.stderr,
            )
            return 1
    else:
        results = store.search(query, limit=20)
        if not results:
            print(f"没有找到与“{query}”匹配的记忆。")
            return 0

        print(f"搜索结果（{len(results)} 条）：")
        for position, record in enumerate(results, start=1):
            title = record.get("title") or "（无标题）"
            snippet = record.get("snippet") or record.get("content") or ""
            source = record.get("source_url") or record.get("source_file") or record.get(
                "source_conversation_id"
            ) or "（无来源）"
            tags = record.get("tags") or []
            tag_text = "、".join(str(tag) for tag in tags) if tags else "（无标签）"
            print(f"[{position}] #{record['id']} {title}")
            print(f"    预览：{snippet}")
            print(f"    来源：{source}；标签：{tag_text}")

        try:
            selection = input("请输入要更正的结果编号：").strip()
        except EOFError:
            print("未选择记录，已取消更正。")
            return 0
        if not selection.isdigit() or not 1 <= int(selection) <= len(results):
            print("编号无效，已取消更正。")
            return 0

        selected = store.get(results[int(selection) - 1]["id"])
        if selected is None:
            print("所选记忆已不存在，无法更正。", file=sys.stderr)
            return 1

    _print_correction_record("原文预览", selected)

    try:
        candidate = input("请输入更正后的正文：").strip()
    except EOFError:
        print("未提供更正正文，已取消更正。")
        return 0
    if not candidate:
        print("更正正文不能为空，已取消更正。")
        return 0

    print("候选更正预览：")
    print(f"正文：{candidate}")
    print("以下来源和标签将保留：")
    for line in _correction_metadata(selected):
        print(line)
    try:
        confirmation = input("确认保存请输入“是”；其他输入或直接回车将取消：").strip()
    except EOFError:
        confirmation = ""
    if confirmation != "是":
        print("已取消更正，记忆未修改。")
        return 0

    try:
        updated = store.create_correction(selected["id"], candidate)
    except ValueError as error:
        print(f"无法更正记忆：{error}", file=sys.stderr)
        return 1
    if updated is None:
        print("所选记忆已不存在，无法保存更正。", file=sys.stderr)
        return 1

    print("更正已保存。")
    if query is not None:
        print("现在按原关键词重新搜索：")
        refreshed = store.search(query, limit=20)
        print(f"重新搜索找到 {len(refreshed)} 条记忆。")
        if any(record.get("id") == updated["id"] for record in refreshed):
            print(f"已在搜索结果中找到更正后的记忆 #{updated['id']}。")
        else:
            print(f"更正后的记忆 #{updated['id']} 不匹配搜索词“{query}”。")
    _print_correction_record("更新后的记录", updated)
    return 0


def _run_history(args: argparse.Namespace, store: MemoryStore) -> int:
    history = store.version_history(args.id)
    if not history:
        print(f"未找到记忆 #{args.id}。", file=sys.stderr)
        return 1
    if args.json_output:
        _print_json(history)
        return 0

    print(f"记忆 #{args.id} 的版本历史（{len(history)} 个版本，按更正顺序从旧到新）：")
    successors = {
        int(record["supersedes_id"]): record
        for record in history
        if record.get("supersedes_id") is not None
    }
    for position, record in enumerate(history, start=1):
        is_current = record.get("is_current") is True
        status = "当前版本" if is_current else "已被取代"
        print(f"\n版本 {position}/{len(history)}（{status}）：")
        _print_correction_record("历史版本", record)
        supersedes_id = record.get("supersedes_id")
        origin = f"更正自 #{supersedes_id}" if supersedes_id is not None else "初始版本"
        if is_current:
            relation = "当前版本"
        else:
            next_version = successors.get(int(record["id"]))
            relation = (
                f"后续由 #{next_version['id']} 更正"
                if next_version is not None
                else "后续更正版本不可用"
            )
        print(f"更正关系：{origin}；{relation}。")
    return 0


def _version_sources(record: dict[str, object]) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    for field, label in (
        ("source_url", "来源网址"),
        ("source_file", "来源文件"),
    ):
        value = record.get(field)
        if value:
            sources.append({"field": field, "label": label, "value": str(value)})
    conversation_id = record.get("source_conversation_id")
    if conversation_id:
        branch = record.get("source_conversation_branch")
        value = str(conversation_id)
        if branch:
            value += f"（分支：{branch}）"
        sources.append(
            {"field": "source_conversation_id", "label": "来源对话", "value": value}
        )
    return sources


def _run_diff(args: argparse.Namespace, store: MemoryStore) -> int:
    history = store.version_history(args.memory_id)
    if not history:
        print(f"未找到记忆 #{args.memory_id}，无法比较版本。", file=sys.stderr)
        return 1

    version_ids = {int(version["id"]) for version in history}
    selected_ids = (args.old_id, args.new_id)
    for version_id in selected_ids:
        if store.get(version_id) is None:
            print(f"未找到版本 #{version_id}，无法比较。", file=sys.stderr)
            return 1
    for version_id in selected_ids:
        if version_id not in version_ids:
            print(
                f"版本 #{version_id} 不属于指定记忆 #{args.memory_id}，无法比较。"
                "只能比较同一条记忆更正链中的版本。",
                file=sys.stderr,
            )
            return 1

    result = store.version_diff(args.old_id, args.new_id)
    if result is None:
        print("未找到要比较的记忆版本。", file=sys.stderr)
        return 1
    result["memory_id"] = args.memory_id
    before_sources = _version_sources(result["before"])
    after_sources = _version_sources(result["after"])
    removed_sources = [source for source in before_sources if source not in after_sources]
    added_sources = [source for source in after_sources if source not in before_sources]
    result["source_changes"] = {
        "removed": removed_sources,
        "added": added_sources,
    }
    if args.json_output:
        _print_json(result)
        return 0

    current_id = result["current"]["id"]
    print(f"记忆正文差异：#{args.old_id} → #{args.new_id}")
    print(f"记忆编号：#{args.memory_id}")
    print(f"当前版本：#{current_id}")
    for label, version_id in (("对比前", args.old_id), ("对比后", args.new_id)):
        status = "当前版本" if version_id == current_id else "已被取代"
        print(f"{label}：#{version_id}（{status}）")
        version = result["before"] if version_id == args.old_id else result["after"]
        time_label = "更正时间" if version.get("supersedes_id") is not None else "创建时间"
        print(f"{label}{time_label}：{version.get('created_at') or '（未知）'}")
        print(f"{label}最近更新时间：{version.get('updated_at') or '（未知）'}")

    print("来源变化：")
    for source in removed_sources:
        print(f"- {source['label']}：{source['value']}")
    for source in added_sources:
        print(f"+ {source['label']}：{source['value']}")
    if not removed_sources and not added_sources:
        print("来源无变化。")
    if not result["unified_diff"]:
        print("两个版本的正文相同，没有差异。")
        if not removed_sources and not added_sources:
            print("两个版本完全相同，无变化。")
        return 0

    print("差异标记：- 为对比前正文，+ 为对比后正文。行首空格表示未变化的上下文。")
    print("\n".join(result["unified_diff"]))
    return 0


def _run_restore_version(args: argparse.Namespace, db_path: str | Path) -> int:
    try:
        preview_store = MemoryStore(db_path, read_only=True)
        try:
            history = preview_store.version_history(args.current_id)
            if not history:
                print(f"未找到当前记忆版本 #{args.current_id}。", file=sys.stderr)
                return 1

            current = next(
                (version for version in history if version.get("is_current") is True),
                None,
            )
            if current is None:
                print("记忆更正链无效，无法恢复版本。", file=sys.stderr)
                return 1
            if int(current["id"]) != args.current_id:
                print(
                    f"记忆 #{args.current_id} 已被取代；请使用当前版本 #{current['id']}。",
                    file=sys.stderr,
                )
                return 1

            source = next(
                (
                    version
                    for version in history
                    if int(version["id"]) == args.source_version_id
                ),
                None,
            )
            if source is None:
                if preview_store.get(args.source_version_id) is None:
                    print(f"未找到来源版本 #{args.source_version_id}。", file=sys.stderr)
                else:
                    print("来源版本必须属于当前记忆的同一条更正链。", file=sys.stderr)
                return 1

            preview = preview_store.version_diff(args.current_id, args.source_version_id)
            if preview is None:
                print("未找到要恢复的记忆版本。", file=sys.stderr)
                return 1
        finally:
            preview_store.close()
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2

    output = sys.stderr if args.json_output else sys.stdout
    print(
        f"恢复预览：当前版本 #{args.current_id} → 来源版本 #{args.source_version_id}",
        file=output,
    )
    _print_correction_record("恢复来源版本", source, file=output)
    if not preview["unified_diff"]:
        print("两个版本的正文相同，没有差异。", file=output)
    else:
        print("差异标记：- 为当前版本正文，+ 为恢复来源版本正文。", file=output)
        print("\n".join(preview["unified_diff"]), file=output)

    print(
        "确认恢复请输入“是”；其他输入或直接回车将取消：",
        end="",
        file=output,
        flush=True,
    )
    try:
        confirmation = input().strip()
    except (EOFError, KeyboardInterrupt):
        confirmation = ""
    preview_result = {
        "current_id": args.current_id,
        "source_version_id": args.source_version_id,
        "diff": preview,
    }
    if confirmation != "是":
        if args.json_output:
            print("已取消恢复，记忆未修改。", file=sys.stderr)
            _print_json({"cancelled": True, "preview": preview_result})
        else:
            print("已取消恢复，记忆未修改。")
        return 0

    try:
        store = MemoryStore(db_path)
        try:
            restored = store.restore_version(args.current_id, args.source_version_id)
        finally:
            store.close()
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：无法恢复版本：{error}", file=sys.stderr)
        return 2
    if restored is None:
        print("所选版本已不存在，无法恢复。", file=sys.stderr)
        return 1

    result = {
        "restored": True,
        "current_id": args.current_id,
        "source_version_id": args.source_version_id,
        "new_version_id": restored["id"],
        "record": restored,
        "preview": preview_result,
    }
    if args.json_output:
        _print_json(result)
    else:
        print(
            f"恢复已保存。已从来源版本 #{args.source_version_id} 恢复记忆 #{args.current_id}；"
            f"新当前版本编号为 #{restored['id']}。"
        )
    return 0


def _timeline_markdown(
    value: dict[str, object], after: str | None, before: str | None,
    timezone_name: str | None = None,
) -> str:
    basis_label = "事件日期" if value.get("basis") == "occurrence" else "记录日期"
    output_timezone = (
        timezone_name
        or _local_timezone_name()
        or f"系统本地时区（{datetime.now().astimezone().tzinfo}）"
    )
    lines = [
        f"# 记忆时间线（按{basis_label}）",
        "",
        f"日期范围：{after or '最早'} 至 {before or '最近'}（含首尾）",
        f"时区：{output_timezone}",
    ]
    count = int(value.get("count", 0))
    lines.extend(["", f"共 {count} 条记忆"])
    for group in value.get("groups", []):
        lines.extend(["", f"## {group.get('date', '日期未知')}"])
        for record in group.get("results", []):
            identifier = record.get("id")
            title = str(record.get("title") or f"记忆 #{identifier}")
            link_title = title.replace("\\", "\\\\").replace("]", "\\]")
            lines.extend(["", f"### [{link_title}](/records/{identifier})"])
            lines.append(
                f"记录时间：{_timeline_created_at(record, timezone_name)} · 编号：{identifier}"
            )
            lines.append(f"最近更新时间：{record.get('updated_at') or '（未知）'}")
            lines.append(f"版本历史：memory-hub history {identifier}")
            lines.extend(_timeline_source_lines(record))
            content = str(record.get("content") or "").strip()
            lines.extend(["", "正文：", "", content or "（正文为空）"])
    if count == 0:
        lines.extend(["", "未找到匹配的记忆。"])
    return "\n".join(lines).rstrip() + "\n"


def _timeline_created_at(
    record: dict[str, object], timezone_name: str | None = None
) -> str:
    created_at = str(record.get("created_at") or "")
    if not created_at:
        return "记录时间不可用"
    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return created_at
    selected_timezone = ZoneInfo(timezone_name) if timezone_name is not None else None
    return parsed.astimezone(selected_timezone).isoformat(sep=" ", timespec="seconds")


def _timeline_source_lines(record: dict[str, object]) -> list[str]:
    lines = []
    for field, label in (
        ("source_url", "来源网址"),
        ("source_file", "来源文件"),
        ("source_conversation_id", "来源对话"),
    ):
        value = record.get(field)
        if value:
            lines.append(f"{label}：{value}")
    branch = record.get("source_conversation_branch")
    if branch:
        lines.append(f"来源对话分支：{branch}")
    if not lines:
        lines.append(f"来源：{record.get('source') or '（无来源）'}")
    return lines


def _local_timezone_name() -> str | None:
    configured = os.environ.get("TZ", "").lstrip(":")
    if configured:
        try:
            ZoneInfo(configured)
        except (ValueError, ZoneInfoNotFoundError):
            pass
        else:
            return configured

    localtime_path = Path("/etc/localtime")
    try:
        resolved_path = localtime_path.resolve(strict=True)
        zoneinfo_root = Path("/usr/share/zoneinfo").resolve(strict=True)
        return resolved_path.relative_to(zoneinfo_root).as_posix()
    except (OSError, ValueError):
        return None


def _timeline_date_bounds(
    args: argparse.Namespace, timezone_name: str | None
) -> tuple[str | None, str | None]:
    if args.date_range is None:
        return args.after, args.before

    local_today = (
        datetime.now(ZoneInfo(timezone_name)).date()
        if timezone_name is not None
        else datetime.now().astimezone().date()
    )
    after = local_today
    if args.date_range == "last-seven-days":
        after -= timedelta(days=6)
    return after.isoformat(), local_today.isoformat()


def _validate_timeline_arguments(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> None:
    if args.after and args.before and args.after > args.before:
        parser.error("起始日期 --after 不能晚于结束日期 --before")
    if args.date_range and (args.after is not None or args.before is not None):
        parser.error("--today 和 --last-seven-days 不能与 --after 或 --before 同时使用")
    if args.out and args.format != "markdown":
        parser.error("使用 --out 时必须指定 --format markdown")
    if args.out and args.json_output:
        parser.error("--out 不能与 --json 同时使用")
    if args.timezone_name is not None:
        try:
            ZoneInfo(args.timezone_name)
        except (ValueError, ZoneInfoNotFoundError):
            parser.error("时区必须是有效的 IANA 时区名称")


def _run_timeline(
    args: argparse.Namespace, store: MemoryStore, parser: argparse.ArgumentParser
) -> int:
    _validate_timeline_arguments(args, parser)
    timezone_name = args.timezone_name or _local_timezone_name()
    after, before = _timeline_date_bounds(args, timezone_name)
    timeline = store.timeline(
        args.query,
        tags=args.tag,
        after=after,
        before=before,
        source=args.source,
        basis=args.basis,
        timezone_name=timezone_name,
    )
    if args.json_output or args.format == "json":
        _print_json(timeline)
    elif args.format == "markdown":
        markdown = _timeline_markdown(timeline, after, before, timezone_name)
        if args.out:
            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(markdown, encoding="utf-8")
            print(f"已将时间线 Markdown 写入：{destination}")
        else:
            print(markdown, end="")
    else:
        basis_label = "事件日期" if args.basis == "occurrence" else "记录日期"
        print(f"按{basis_label}排列：共 {timeline['count']} 条记忆")
        print(f"日期范围：{after or '最早'} 至 {before or '最近'}（含首尾）")
        output_timezone = (
            timezone_name
            or f"系统本地时区（{datetime.now().astimezone().tzinfo}）"
        )
        print(f"时区：{output_timezone}")
        if not timeline["count"]:
            print("未找到匹配的记忆。")
        for group in timeline["groups"]:
            print(f"\n{group['date']}")
            for record in group["results"]:
                identifier = record.get("id")
                title = str(record.get("title") or f"记忆 #{identifier}")
                print(f"#{identifier}  {_timeline_created_at(record, timezone_name)}  {title}")
                for source_line in _timeline_source_lines(record):
                    print(f"  {source_line}")
                print(f"  最近更新时间：{record.get('updated_at') or '（未知）'}")
                print(f"  版本历史：memory-hub history {identifier}")
                print("  正文：")
                content = str(record.get("content") or "")
                print("\n".join(f"  {line}" for line in content.splitlines()) or "  （正文为空）")
                print()
    return 0


def _weekly_review_markdown(value: dict[str, object], timezone_name: str) -> str:
    markdown = render_weekly_review_markdown(value)
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("回顾日期："):
            lines.insert(index + 1, f"时区：{timezone_name}")
            break
    rendered = "\n".join(lines)
    return rendered if rendered.endswith("\n") else f"{rendered}\n"


def _weekly_review_local_date(
    record: Mapping[str, object], selected_timezone: ZoneInfo | None
) -> date:
    created_at = str(record.get("created_at") or "")
    timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    return timestamp.astimezone(selected_timezone).date()


def _run_weekly_review(
    args: argparse.Namespace, store: MemoryStore, parser: argparse.ArgumentParser
) -> int:
    timezone_name = args.timezone_name or _local_timezone_name()
    selected_timezone = None
    if timezone_name:
        try:
            selected_timezone = ZoneInfo(timezone_name)
        except (ValueError, ZoneInfoNotFoundError):
            parser.error("时区必须是有效的 IANA 时区名称")
    if args.week is None:
        local_today = (
            datetime.now(selected_timezone).date()
            if selected_timezone is not None
            else datetime.now().astimezone().date()
        )
        week_end = local_today - timedelta(days=local_today.weekday() + 1)
        week_start = week_end - timedelta(days=6)
    else:
        anchor = date.fromisoformat(args.week)
        week_start = anchor - timedelta(days=anchor.weekday())
        week_end = week_start + timedelta(days=6)
    output_timezone = (
        timezone_name
        or _local_timezone_name()
        or f"系统本地时区（{datetime.now().astimezone().tzinfo}）"
    )
    if args.out and args.json_output:
        parser.error("使用 --out 时不能同时指定 --json")

    review = generate_weekly_review(
        store,
        week_start - timedelta(days=1),
        week_end + timedelta(days=1),
    )
    target_start = week_start.isoformat()
    target_end = week_end.isoformat()
    selected_ids = {
        int(item["id"])
        for item in review.get("items", [])
        if week_start <= _weekly_review_local_date(item, selected_timezone) <= week_end
    }
    items = [
        item for item in review.get("items", []) if int(item["id"]) in selected_ids
    ]
    groups = []
    for group in review.get("groups", []):
        group_items = [
            item for item in group.get("items", []) if int(item["id"]) in selected_ids
        ]
        if group_items:
            groups.append({**group, "count": len(group_items), "items": group_items})
    review = {
        **review,
        "after": target_start,
        "before": target_end,
        "count": len(items),
        "groups": groups,
        "items": items,
        "week_start": target_start,
        "week_end": target_end,
        "timezone": output_timezone,
    }
    if args.json_output:
        _print_json(review)
        return 0

    markdown = _weekly_review_markdown(review, output_timezone)
    if args.out:
        destination = args.out.expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(markdown, encoding="utf-8")
        print(f"已将每周回顾 Markdown 写入：{destination}")
    else:
        print(markdown, end="")
    return 0


def _period_review_markdown(
    value: dict[str, object],
    period_start: date,
    period_end: date,
    timezone_name: str,
    *,
    period_type: str,
    query: str,
    tags: list[str],
    source: str | None,
) -> str:
    basis_label = "事件日期" if value.get("basis") == "occurrence" else "记录日期"
    count = int(value.get("count", 0))
    period_label = "自然周" if period_type == "week" else "自定义日期范围"
    lines = [
        f"# 记忆周期回顾（按{basis_label}）",
        "",
        f"周期类型：{period_label}",
        f"日期范围：{period_start.isoformat()} 至 {period_end.isoformat()}",
        f"时区：{timezone_name}",
    ]
    if query:
        lines.append(f"关键词：{query}")
    if tags:
        lines.append(f"标签筛选：{'、'.join(tags)}")
    if source:
        lines.append(f"来源筛选：{source}")
    lines.append(f"共 {count} 条记忆")
    for group in value.get("groups", []):
        lines.extend(["", f"## {group.get('date', '日期未知')}"])
        for record in group.get("results", []):
            identifier = record.get("id")
            title = str(record.get("title") or f"记忆 #{identifier}")
            link_title = title.replace("\\", "\\\\").replace("]", "\\]")
            created_at = str(record.get("created_at") or "记录时间不可用")
            record_tags = record.get("tags") or []
            tag_text = "、".join(str(tag) for tag in record_tags) if record_tags else "（无标签）"
            lines.extend([
                "",
                f"### [{link_title}](/records/{identifier})",
                f"记录编号：{identifier}",
                f"记录时间：{created_at}",
                f"标签：{tag_text}",
                *_timeline_source_lines(record),
                "",
                "正文：",
                "",
                str(record.get("content") or "（正文为空）"),
            ])
    if count == 0:
        lines.extend(["", "未找到匹配的记忆。"])
    return "\n".join(lines).rstrip() + "\n"


def _run_period_review(
    args: argparse.Namespace, store: MemoryStore, parser: argparse.ArgumentParser
) -> int:
    custom_range = args.period_from is not None or args.period_to is not None
    if args.week is not None and custom_range:
        parser.error("--week 不能与 --from/--to（或 --after/--before）同时使用")
    if custom_range and (args.period_from is None or args.period_to is None):
        parser.error("自定义周期必须同时指定 --from 和 --to")
    if args.out and args.json_output:
        parser.error("--out 不能与 --json 同时使用")
    if args.out and args.format != "markdown":
        parser.error("使用 --out 时必须指定 --format markdown")

    timezone_name = args.timezone_name or _local_timezone_name()
    selected_timezone = None
    if timezone_name:
        try:
            selected_timezone = ZoneInfo(timezone_name)
        except (ValueError, ZoneInfoNotFoundError):
            parser.error("时区必须是有效的 IANA 时区名称")

    period_type = "week"
    if args.week is not None:
        anchor = date.fromisoformat(args.week)
        period_start = anchor - timedelta(days=anchor.weekday())
        period_end = period_start + timedelta(days=6)
    elif custom_range:
        period_type = "custom"
        period_start = date.fromisoformat(args.period_from)
        period_end = date.fromisoformat(args.period_to)
        if period_start > period_end:
            parser.error("起始日期 --from 不能晚于结束日期 --to")
    else:
        local_today = (
            datetime.now(selected_timezone).date()
            if selected_timezone is not None
            else datetime.now().astimezone().date()
        )
        period_end = local_today - timedelta(days=local_today.weekday() + 1)
        period_start = period_end - timedelta(days=6)

    output_timezone = (
        timezone_name
        or _local_timezone_name()
        or f"系统本地时区（{datetime.now().astimezone().tzinfo}）"
    )
    timeline = store.timeline(
        args.query,
        tags=args.tag,
        after=period_start.isoformat(),
        before=period_end.isoformat(),
        source=args.source,
        basis=args.basis,
        limit=None,
        timezone_name=timezone_name,
    )
    review: dict[str, object] = {
        "period_type": period_type,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "timezone": output_timezone,
        "basis": args.basis,
        "query": args.query,
        "tags": args.tag,
        "source": args.source,
        "count": timeline["count"],
        "groups": timeline["groups"],
    }
    if period_type == "week":
        review["week_start"] = period_start.isoformat()
        review["week_end"] = period_end.isoformat()

    if args.json_output or args.format == "json":
        _print_json(review)
    elif args.format == "markdown":
        markdown = _period_review_markdown(
            timeline,
            period_start,
            period_end,
            output_timezone,
            period_type=period_type,
            query=args.query,
            tags=args.tag,
            source=args.source,
        )
        if args.out:
            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(markdown, encoding="utf-8")
            print(f"已将周期回顾 Markdown 写入：{destination}")
        else:
            print(markdown, end="")
    else:
        basis_label = "事件日期" if args.basis == "occurrence" else "记录日期"
        print(f"按{basis_label}回顾：{period_start.isoformat()} 至 {period_end.isoformat()}（{output_timezone}）")
        print(f"共 {timeline['count']} 条记忆")
        if not timeline["count"]:
            print("未找到匹配的记忆。")
        for group in timeline["groups"]:
            print(f"\n{group['date']}")
            for record in group["results"]:
                identifier = record.get("id")
                title = str(record.get("title") or f"记忆 #{identifier}")
                print(f"#{identifier}  {_timeline_created_at(record)}  {title}")
                tags = record.get("tags") or []
                print(f"  标签：{'、'.join(str(tag) for tag in tags) if tags else '（无标签）'}")
                for source_line in _timeline_source_lines(record):
                    print(f"  {source_line}")
                print("  正文：")
                content = str(record.get("content") or "")
                print("\n".join(f"  {line}" for line in content.splitlines()) or "  （正文为空）")
                print()
    return 0


def _run_on_this_day(args: argparse.Namespace, store: MemoryStore) -> int:
    from memory_hub.on_this_day import on_this_day_review

    review = on_this_day_review(
        store,
        args.review_date,
        mode="day",
        tags=args.tag,
        timezone_name=args.timezone_name,
    )

    review_year = int(str(review["date"])[:4])
    historical_groups: list[dict[str, object]] = []
    for group in review["groups"]:
        if int(group["year"]) >= review_year:
            continue
        items: list[dict[str, object]] = []
        for item in group["items"]:
            items.append(
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "effective_date": item.get("effective_date"),
                    "snippet": item.get("snippet"),
                    "tags": item.get("tags") or [],
                }
            )
        if items:
            historical_groups.append({"year": group["year"], "items": items})
    review = {
        "date": review["date"],
        "count": sum(len(group["items"]) for group in historical_groups),
        "groups": historical_groups,
    }

    if args.json_output:
        _print_json(review)
        return 0

    print(f"往年今日：{review['date']}，共 {review['count']} 条记忆")
    if not review["count"]:
        print(f"未找到 {review['date']} 之前年份的往年今日记忆。")
        return 0

    for group in review["groups"]:
        print(f"\n{group['year']} 年")
        for item in group["items"]:
            identifier = item.get("id")
            title = str(item.get("title") or "（无标题）")
            effective_date = item.get("effective_date") or review["date"]
            print(f"#{identifier}  {effective_date}  {title}")
            tags = item.get("tags") or []
            print(f"  标签：{'、'.join(str(tag) for tag in tags) if tags else '无'}")
            snippet = str(item.get("snippet") or "")
            print(f"  摘要：{snippet or '（正文为空）'}")
            print(f"  详情：memory-hub show {identifier}")
            print()
    return 0


def _format_chat_message(message: dict[str, object]) -> str:
    role = str(message.get("speaker") or message.get("role") or "Unknown")
    content = str(message.get("content") or "")
    if message.get("has_attachments"):
        attachment_note = "包含附件，附件内容未导入"
        content = f"{content}\n{attachment_note}" if content else attachment_note
    timestamp = message.get("create_time")
    heading = f"[{timestamp}] {role}" if timestamp is not None and timestamp != "" else role
    return f"{heading}:\n{content}"


def _format_chat_content(
    conversation: dict[str, object], messages: list[dict[str, object]], branch_id: str | None = None
) -> str:
    lines = [f"会话标识：{conversation['id']}"]
    if branch_id:
        lines.append(f"所选分支：{branch_id}")
    lines.extend(["", "\n\n".join(_format_chat_message(message) for message in messages)])
    return "\n".join(lines)


def _selected_chat_conversations(
    conversations: list[dict[str, object]], selected_ids: list[str], branch_values: list[str]
) -> list[tuple[dict[str, object], str, str | None, list[dict[str, object]], str]]:
    by_id = {str(conversation["id"]): conversation for conversation in conversations}
    selected = list(dict.fromkeys(selected_ids)) if selected_ids else list(by_id)
    missing = [conversation_id for conversation_id in selected if conversation_id not in by_id]
    if missing:
        raise ValueError(f"找不到会话 ID：{', '.join(missing)}")
    branches = _chat_branch_map(branch_values)
    unselected = sorted(set(branches) - set(selected))
    if unselected:
        raise ValueError(f"分支选择对应的会话未被选中：{', '.join(unselected)}")
    selections = []
    for conversation_id in selected:
        conversation = by_id[conversation_id]
        branch_id = branches.get(conversation_id)
        messages = conversation.get("messages", [])
        if branch_id:
            options = {str(branch["id"]): branch for branch in conversation.get("branches", [])}
            if branch_id not in options:
                available = ", ".join(options) or "无"
                raise ValueError(
                    f"会话 {conversation_id!r} 中找不到分支 {branch_id!r}；可选分支：{available}"
                )
            messages = options[branch_id].get("messages", [])
        title = str(conversation.get("title") or f"会话 {conversation_id}")
        selections.append((conversation, conversation_id, branch_id, messages, title))
    return selections


def _chat_preview_payload(
    selections: list[tuple[dict[str, object], str, str | None, list[dict[str, object]], str]],
    source_file: str,
) -> dict[str, object]:
    return {
        "preview_count": len(selections),
        "source_file": source_file,
        "conversations": [
            {
                "conversation_id": conversation_id,
                "title": title,
                "message_count": len(messages),
                "branch_id": branch_id,
                "branches": [
                    {
                        "id": str(branch["id"]),
                        "message_count": len(branch.get("messages", [])),
                        "current": bool(branch.get("current")),
                    }
                    for branch in conversation.get("branches", [])
                ],
            }
            for conversation, conversation_id, branch_id, messages, title in selections
        ],
    }


def _run_chatgpt_import(
    args: argparse.Namespace, store: MemoryStore | None, json_output: bool
) -> int:
    from memory_hub.conversation_import import load_conversations

    conversations = load_conversations(args.file)
    selections = _selected_chat_conversations(conversations, args.conversations, args.branch)
    source_file = Path(args.file).name
    preview = _chat_preview_payload(selections, source_file)
    if args.preview:
        if json_output:
            _print_json(preview)
        else:
            print(f"预览：将处理 {preview['preview_count']} 个会话（来源文件：{source_file}）")
            for item in preview["conversations"]:
                branch = f"，分支 {item['branch_id']}" if item["branch_id"] else ""
                print(f"{item['conversation_id']}  {item['title']}  （{item['message_count']} 条消息{branch}）")
                for option in item["branches"]:
                    current = "（当前）" if option["current"] else ""
                    print(f"  分支 {option['id']}{current}：{option['message_count']} 条消息")
        return 0

    existing = (
        store.existing_conversation_ids(conversation_id for _, conversation_id, *_ in selections)
        if args.skip_existing and store is not None else set()
    )
    imported = []
    skipped = []
    for conversation, conversation_id, branch_id, messages, title in selections:
        if conversation_id in existing:
            skipped.append(conversation_id)
            continue
        assert store is not None
        note = store.add(
            _format_chat_content(conversation, messages, branch_id),
            title=title,
            tags=["conversation", "imported"],
            record_type="conversation",
            source_conversation_id=conversation_id,
            source_conversation_branch=branch_id,
            source_file=source_file,
            conversation_messages=messages,
        )
        imported.append({
            "conversation_id": conversation_id,
            "branch_id": branch_id,
            "title": title,
            "memory_id": note["id"],
        })

    summary = {
        "selected_count": len(selections),
        "imported_count": len(imported),
        "skipped_count": len(skipped),
        "conversations": imported,
        "skipped_conversations": skipped,
    }
    if json_output:
        _print_json(summary)
    else:
        print(
            f"处理完成：共选择 {len(selections)} 个会话，导入 {len(imported)} 个，"
            f"跳过 {len(skipped)} 个已有会话。"
        )
        for item in imported:
            print(f"#{item['memory_id']}  {item['title']}（会话 {item['conversation_id']}）")
    return 0


def _run_bookmark_import(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.bookmark_import import preview_bookmarks

    source = Path(args.file)
    if args.preview:
        preview = preview_bookmarks(source)
        bookmarks = preview["items"]
        result = {
            "preview_count": preview["count"],
            "valid_count": preview.get("valid_count", preview["count"]),
            "invalid_url_count": preview.get("invalid_url_count", 0),
            "unique_url_count": preview["unique_url_count"],
            "duplicate_url_group_count": preview["duplicate_url_group_count"],
            "duplicate_bookmark_count": preview["duplicate_bookmark_count"],
            "source_file": source.name,
            "bookmarks": bookmarks,
            "folders": preview["folders"],
        }
        if args.json_output:
            _print_json(result)
        else:
            print(
                f"书签预览：共 {len(bookmarks)} 条，有效 {preview.get('valid_count', len(bookmarks))} 条，"
                f"无效网址 {preview.get('invalid_url_count', 0)} 条，"
                f"含 {preview['unique_url_count']} 个不同网址，"
                f"重复网址 {preview['duplicate_url_group_count']} 组，"
                f"多出 {preview['duplicate_bookmark_count']} 条重复收藏（{source.name}）"
            )
            _print_bookmark_folders(preview["folders"])  # type: ignore[arg-type]
            for bookmark in bookmarks:
                folder_path = bookmark.get("folder_path") or "（根目录）"
                print(f"- {bookmark.get('title') or '（无标题）'}")
                print(f"  文件夹：{folder_path}")
                print(f"  网址：{bookmark.get('url', '')}")
        return 0

    store = MemoryStore(db_path)
    try:
        return _run_bookmark_apply(str(source), store, args.json_output)
    finally:
        store.close()


def _chat_branch_map(values: list[str]) -> dict[str, str]:
    branches: dict[str, str] = {}
    for value in values:
        conversation_id, separator, branch_id = value.partition("=")
        if not separator or not conversation_id.strip() or not branch_id.strip():
            raise ValueError(f"--branch 格式错误：{value!r}，应为 会话ID=分支ID")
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
            record_type="conversation",
            source_conversation_id=conversation_id,
            source_conversation_branch=branch_id,
            source_file=Path(args.file).name,
            conversation_messages=messages,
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


def _run_memory_review_queue(args: argparse.Namespace, store: MemoryStore) -> int:
    memories = store.list_unreviewed_memories(limit=args.limit)
    if args.json_output:
        _print_json(memories)
        return 0
    if not memories:
        print("没有待整理的记忆。")
        return 0

    def display(memory: Mapping[str, object]) -> None:
        tags = memory.get("tags") or []
        tag_text = ", ".join(str(tag) for tag in tags) if tags else "（无）"
        print(f"记忆 #{memory['id']}")
        print(f"正文：{memory.get('content') or ''}")
        print(f"标签：{tag_text}")
        print(f"创建时间：{memory.get('created_at') or '（未知）'}")

    if not sys.stdin.isatty():
        for memory in memories:
            display(memory)
            print()
        return 0

    for memory in memories:
        display(memory)
        try:
            answer = input("操作：[k]保留并标记已复核，[r]删除，回车跳过： ")
        except EOFError:
            break
        action = answer.strip().casefold()
        memory_id = memory["id"]
        if action in {"k", "keep", "保留"}:
            result = store.mark_memory_reviewed(memory_id)
            if result is None or result is False:
                print(f"未能标记记忆 #{memory_id}，它可能已不存在。", file=sys.stderr)
            else:
                print(f"已保留记忆 #{memory_id}，并标记为已复核。")
        elif action in {"r", "remove", "删除"}:
            if store.delete(memory_id):
                print(f"已删除记忆 #{memory_id}。")
            else:
                print(f"未能删除记忆 #{memory_id}，它可能已不存在。", file=sys.stderr)
        else:
            print(f"已跳过记忆 #{memory_id}。")
        print()
    return 0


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


_MEMORY_PACK_CONFIG_FIELDS = {
    "keyword", "tag", "source", "expires_from", "expires_to", "limit",
}


def _read_memory_pack_config(path: Path) -> dict[str, object]:
    try:
        contents = path.expanduser().read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取筛选条件文件：{path}") from error
    except UnicodeError as error:
        raise ValueError("筛选条件文件必须使用 UTF-8 编码") from error
    try:
        value = json.loads(contents)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"筛选条件文件不是有效的 JSON（第 {error.lineno} 行，第 {error.colno} 列）"
        ) from error
    if not isinstance(value, dict):
        raise ValueError("筛选条件文件必须是 JSON 对象")
    unknown = set(value) - _MEMORY_PACK_CONFIG_FIELDS
    if unknown:
        raise ValueError("筛选条件文件包含不支持的字段：" + "、".join(sorted(unknown)))

    validated: dict[str, object] = {}
    for field in ("keyword", "tag", "source"):
        if field not in value:
            continue
        item = value[field]
        if field == "keyword":
            if not isinstance(item, str):
                raise ValueError("筛选条件 keyword 必须是字符串")
            validated[field] = item
        elif item is None:
            validated[field] = None
        elif isinstance(item, str) and item.strip():
            validated[field] = item.strip()
        else:
            raise ValueError(f"筛选条件 {field} 必须是非空字符串或 null")

    for field in ("expires_from", "expires_to"):
        if field not in value:
            continue
        item = value[field]
        if item is None:
            validated[field] = None
            continue
        if not isinstance(item, str):
            raise ValueError(f"筛选条件 {field} 必须是 YYYY-MM-DD 字符串或 null")
        try:
            validated[field] = _parse_export_date(item)
        except argparse.ArgumentTypeError as error:
            raise ValueError(f"筛选条件 {field} {error}") from error

    if "limit" in value:
        limit = value["limit"]
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("筛选条件 limit 必须是 1 到 500 之间的整数")
        validated["limit"] = limit
    return validated


def _run_memory_pack(args: argparse.Namespace, store: MemoryStore, db_path: str | Path) -> int:
    from memory_hub.memory_context_pack import build_memory_context_pack

    try:
        config = _read_memory_pack_config(args.load_config) if args.load_config else {}
        filters: dict[str, object] = {
            "keyword": config.get("keyword", ""),
            "tag": config.get("tag"),
            "source": config.get("source"),
            "expires_from": config.get("expires_from"),
            "expires_to": config.get("expires_to"),
            "limit": config.get("limit", 20),
        }
        for field in ("keyword", "tag", "source", "limit"):
            argument = getattr(args, field)
            if argument is not None:
                filters[field] = argument
        if args.expires_from is not None:
            filters["expires_from"] = args.expires_from
        if args.expires_to is not None:
            filters["expires_to"] = args.expires_to

        for field in ("tag", "source"):
            value = filters[field]
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} 筛选条件不能为空")
                filters[field] = value.strip()
        keyword = filters["keyword"]
        if not isinstance(keyword, str):
            raise ValueError("keyword 筛选条件必须是字符串")
        filters["keyword"] = keyword.strip()
        limit = filters["limit"]
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("结果数量必须在 1 到 500 之间")

        output_format = args.output_format or ("json" if args.json_output else "markdown")
        if args.out and _export_destination_is_database(args.out, db_path):
            raise ValueError("输出文件不能与 SQLite 数据库相同")
        if args.out:
            output_path = args.out.expanduser().resolve()
            for config_path in (args.load_config, args.save_config):
                if config_path and output_path == config_path.expanduser().resolve():
                    raise ValueError("输出文件不能与筛选条件文件相同")

        rendered = build_memory_context_pack(
            store,
            keyword=str(filters["keyword"]),
            tag=filters["tag"],
            source=filters["source"],
            expires_from=filters["expires_from"],
            expires_to=filters["expires_to"],
            limit=limit,
            output_format=output_format,
        )
        if output_format == "json" and rendered == "[]\n":
            print("没有找到符合条件的记忆。", file=sys.stderr)
        if args.save_config:
            destination = args.save_config.expanduser()
            if _export_destination_is_database(destination, db_path):
                raise ValueError("筛选条件文件不能与 SQLite 数据库相同")
            saved_config = {field: filters[field] for field in sorted(_MEMORY_PACK_CONFIG_FIELDS)}
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(
                json.dumps(saved_config, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if args.out:
            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(rendered, encoding="utf-8")
            print(f"已导出记忆上下文包到：{destination}")
        else:
            print(rendered, end="" if rendered.endswith("\n") else "\n")
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _run_topic_export(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.topic_export import (
        export_topic_memories,
        render_topic_json,
        render_topic_markdown,
    )

    destination = args.out.expanduser()
    if _export_destination_is_database(destination, db_path):
        print("错误：导出文件不能与 SQLite 数据库相同。", file=sys.stderr)
        return 2

    try:
        store = MemoryStore(db_path, read_only=True)
        try:
            records = export_topic_memories(
                store, args.topic, include_history=args.include_history
            )
            if not records:
                print(f"主题「{args.topic}」下没有找到匹配的记忆。", file=sys.stderr)
                return 1

            if args.format == "json":
                rendered = render_topic_json(records)
            else:
                rendered = render_topic_markdown(args.topic, records)

            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(rendered, encoding="utf-8")
            print(f"已导出主题「{args.topic}」的 {len(records)} 条记忆到：{destination}")
            return 0
        finally:
            store.close()
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _run_export(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.export import export_memories, render_json, render_markdown

    query = args.query if args.query is not None else args.query_option or ""
    ids = tuple(memory_id for group in (args.ids or []) for memory_id in group)
    unique_tags = tuple(dict.fromkeys(tag.strip() for tag in args.tag))
    unlimited_markdown_archive = (
        args.format == "markdown"
        and args.out is not None
        and not query.strip()
        and not ids
        and len(unique_tags) <= 1
        and not any(
            (
                args.person,
                args.project,
                args.source,
                args.folder,
                args.after,
                args.before,
            )
        )
    )

    has_other_filters = bool(
        query.strip()
        or ids
        or any(
            (
                args.person,
                args.project,
                args.source,
                args.folder,
                args.after,
                args.before,
            )
        )
    )
    if not unique_tags and not has_other_filters:
        print("未指定标签，导出符合其他筛选条件的记忆。", file=sys.stderr)

    store: MemoryStore | None = None
    try:
        database_path = str(db_path)
        if database_path == ":memory:" or not Path(database_path).expanduser().exists():
            store = MemoryStore(":memory:")
        else:
            store = MemoryStore(db_path, read_only=True)
        records = export_memories(
            store,
            query=query,
            tags=unique_tags,
            after=args.after,
            before=args.before,
            person=args.person,
            project=args.project,
            source=args.source,
            folder=args.folder,
            ids=ids or None,
            limit=(
                None
                if args.confirm
                or unlimited_markdown_archive
                or (unique_tags and args.format in {"markdown", "json"})
                else 500
            ),
        )
        if args.out is not None and unique_tags:
            tag_conditions = "、".join(f"「{tag}」" for tag in unique_tags)
            print(f"筛选条件：记忆须同时包含全部标签：{tag_conditions}")

        if args.format == "json":
            rendered = render_json(records)
        elif args.format == "csv":
            rendered = _render_export_csv(records)
        else:
            rendered = render_markdown(
                records,
                show_untagged_placeholder=args.show_untagged_placeholder,
            )

        if not records:
            print("没有找到符合条件的记忆。", file=sys.stderr)
            if args.confirm:
                print("筛选结果为空，未创建导出文件。")
                return 0
            if args.out and args.format == "json":
                return 0
        if args.out:
            destination = args.out.expanduser()
            if args.confirm:
                print(f"导出预览：共 {len(records)} 条记忆；目标文件：{destination}")
                source_fields = (
                    ("source_url", "网址"),
                    ("source_file", "文件"),
                    ("source_conversation_id", "来源对话"),
                    ("source_conversation_branch", "对话分支"),
                )
                for record in records:
                    title = " ".join(str(record.get("title") or "（无标题）").splitlines())
                    created_at = str(record.get("created_at") or "")
                    print(f"- 标题：{title}")
                    print(f"  日期：{created_at or '未知'}")
                    tags = record.get("tags")
                    if tags:
                        print(f"  标签：{'、'.join(str(tag) for tag in tags)}")
                    rendered_sources = False
                    for field, label in source_fields:
                        source = record.get(field)
                        if source not in (None, ""):
                            source_text = " ".join(str(source).splitlines()).strip()
                            print(f"  来源（{label}）：{source_text}")
                            rendered_sources = True
                    if not rendered_sources:
                        source = record.get("source")
                        source_text = (
                            " ".join(str(source).splitlines()).strip()
                            if source not in (None, "")
                            else "未记录"
                        )
                        print(f"  来源：{source_text}")
                    print(f"  稳定 ID：#{record.get('id')}")
                    print("  正文：")
                    content_lines = str(record.get("content") or "").splitlines()
                    if content_lines:
                        for line in content_lines:
                            print(f"    {line}")
                    else:
                        print("    （无正文）")
                try:
                    confirmation = input("确认写入该 Markdown 文件？请输入 y 或 是（默认拒绝）：")
                except (EOFError, KeyboardInterrupt):
                    print()
                    confirmation = ""
                if confirmation.strip().casefold() not in {"y", "是"}:
                    print("已取消导出；未写入文件。")
                    return 0
            destination.parent.mkdir(parents=True, exist_ok=True)
            if args.confirm and _export_destination_is_database(destination, db_path):
                print("错误：导出文件不能与 SQLite 数据库相同。", file=sys.stderr)
                return 2
            destination.write_text(rendered, encoding="utf-8")
            print(f"已导出 {len(records)} 条记忆到：{destination}")
        else:
            print(rendered, end="" if rendered.endswith("\n") else "\n")
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        if store is not None:
            store.close()


def _topic_import_counts(result: Mapping[str, object]) -> dict[str, int]:
    count_sources = result.get("counts", result)
    if not isinstance(count_sources, Mapping):
        count_sources = result

    fields = {
        "新记录": ("new_count", "new", "new_records", "to_import_count"),
        "已存在": (
            "already_present_count", "already_present", "already_imported",
            "existing_count", "existing",
        ),
        "冲突": ("conflicting_count", "conflicting", "conflict_count", "conflicts"),
        "无法导入": ("unimportable_count", "unimportable", "invalid_count", "invalid"),
    }
    counts: dict[str, int] = {}
    for label, keys in fields.items():
        value = next((count_sources[key] for key in keys if key in count_sources), 0)
        if isinstance(value, Mapping):
            counts[label] = len(value)
        elif isinstance(value, (list, tuple, set)):
            counts[label] = len(value)
        else:
            counts[label] = int(value) if isinstance(value, int) else 0
    return counts


def _print_topic_import_records(
    result: Mapping[str, object],
    source_records: list[dict[str, object]],
    *,
    include_all: bool,
) -> None:
    records = result.get("records")
    if not isinstance(records, list):
        return

    labels = {
        "new": "新记录",
        "imported": "已导入",
        "already_present": "已存在",
        "conflict": "冲突",
        "unimportable": "无法导入",
    }
    selected = [
        (index, item)
        for index, item in enumerate(records)
        if isinstance(item, Mapping)
        and (
            include_all
            or item.get("status") in {"conflict", "unimportable"}
        )
    ]
    if not selected:
        return

    print("记录详情：" if include_all else "冲突和无法导入记录详情：")
    for index, item in selected:
        source_index = item.get("index", index)
        source_record: Mapping[str, object] = {}
        if isinstance(source_index, int) and 0 <= source_index < len(source_records):
            source_record = source_records[source_index]
        elif isinstance(item.get("record"), Mapping):
            source_record = item["record"]

        memory_id = source_record.get("id", item.get("id", "?"))
        title = source_record.get("title") or item.get("title") or "（无标题）"
        status = str(item.get("status", item.get("classification", "未知")))
        print(f"- #{memory_id} [{labels.get(status, status)}] {title}")

        content = source_record.get("content")
        if content is not None:
            print("  正文：")
            print(textwrap.indent(str(content) if str(content) else "（空）", "    "))

        tags = source_record.get("tags")
        if tags:
            if isinstance(tags, str):
                rendered_tags = tags
            elif isinstance(tags, (list, tuple)):
                rendered_tags = ", ".join(str(tag) for tag in tags)
            else:
                rendered_tags = str(tags)
            print(f"  标签：{rendered_tags}")

        sources = [
            str(source_record[field])
            for field in (
                "source_url",
                "source_file",
                "source_conversation_id",
                "source_conversation_branch",
                "source",
            )
            if source_record.get(field) not in (None, "")
        ]
        if sources:
            print(f"  来源：{'；'.join(sources)}")

        errors = item.get("errors", item.get("reason"))
        if errors:
            if isinstance(errors, (list, tuple)):
                rendered_errors = "；".join(str(error) for error in errors)
            else:
                rendered_errors = str(errors)
            print(f"  说明：{rendered_errors}")


def _run_topic_import(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.topic_import import (
        apply_topic_import,
        load_topic_pack,
        preview_topic_import,
    )

    records = load_topic_pack(args.file)
    is_preview = args.topic_import_action == "preview"
    if is_preview and str(db_path) != ":memory:" and not Path(db_path).expanduser().exists():
        store = MemoryStore(":memory:")
    else:
        store = MemoryStore(db_path, read_only=is_preview)
    try:
        result = (
            preview_topic_import(store, records)
            if is_preview
            else apply_topic_import(store, records)
        )
    finally:
        store.close()

    if args.json_output:
        result_records = result.get("records")
        if isinstance(result_records, list):
            result = {
                **result,
                "records": [
                    {**item, "record": records[index]}
                    if isinstance(item, Mapping) and index < len(records)
                    else item
                    for index, item in enumerate(result_records)
                ],
            }
        _print_json(result)
        return 0

    counts = _topic_import_counts(result)
    action = "主题记忆包预览" if is_preview else "主题记忆包导入完成"
    print(
        f"{action}：新记录 {counts['新记录']} 条，已存在 {counts['已存在']} 条，"
        f"冲突 {counts['冲突']} 条，无法导入 {counts['无法导入']} 条。"
    )
    _print_topic_import_records(result, records, include_all=is_preview)
    return 0


def _run_topic_pack(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.export import export_memories, render_topic_handoff_markdown

    try:
        store = MemoryStore(db_path, read_only=True)
        try:
            candidates = store.search(args.query, limit=None)
            if not candidates:
                print("没有找到符合条件的记忆。可尝试更换主题关键词后重试。")
                return 0

            print(f"主题「{args.query}」的候选记忆（{len(candidates)} 条）：")
            for memory in candidates:
                title = str(memory.get("title") or f"记忆 #{memory['id']}")
                snippet = str(memory.get("snippet") or "").strip()
                print(f"- #{memory['id']} {title}")
                if snippet:
                    print(f"  匹配片段（检索摘录，非摘要）：{snippet}")
                if memory.get("created_at"):
                    print(f"  记录时间：{memory['created_at']}")
                for field, label in (
                    ("source_url", "来源网址"),
                    ("source_file", "来源文件"),
                    ("source_conversation_id", "来源对话"),
                    ("source_conversation_branch", "来源对话分支"),
                ):
                    if memory.get(field):
                        print(f"  {label}：{memory[field]}")

            selected_ids = list(dict.fromkeys(args.memory_ids))
            if not selected_ids:
                print("请根据编号使用 --id 选择要导出的记忆；尚未创建输出文件。")
                return 0

            candidate_ids = {int(memory["id"]) for memory in candidates}
            invalid_ids = [memory_id for memory_id in selected_ids if memory_id not in candidate_ids]
            if invalid_ids:
                invalid_list = "、".join(str(memory_id) for memory_id in invalid_ids)
                print(
                    f"错误：所选记忆编号不属于当前主题候选：{invalid_list}",
                    file=sys.stderr,
                )
                return 2

            if args.out is None:
                print("错误：选择记忆后，请使用 --out 指定 Markdown 输出文件。", file=sys.stderr)
                return 2
            if _export_destination_is_database(args.out, db_path):
                print("错误：输出文件不能与 SQLite 数据库相同。", file=sys.stderr)
                return 2

            records = export_memories(
                store,
                query=args.query,
                ids=selected_ids,
                limit=None,
            )
            if [int(record["id"]) for record in records] != selected_ids:
                print("错误：主题候选已发生变化，请重新预览后选择。", file=sys.stderr)
                return 2

            rendered = render_topic_handoff_markdown(args.query, records)
            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(rendered, encoding="utf-8")
            print(f"已导出 {len(records)} 条记忆到：{destination}")
            return 0
        finally:
            store.close()
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _run_context_card(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.context_cards import build_context_card

    if not args.query and not args.memory_ids:
        print("错误：请提供搜索词或至少一个 --id。", file=sys.stderr)
        return 2
    if args.json_output and not args.yes:
        print("错误：JSON 模式导出时必须明确指定 --yes。", file=sys.stderr)
        return 2
    if not args.memory_ids and (args.json_output or not sys.stdin.isatty()):
        print("错误：非交互模式请使用 --id 指定记忆编号。", file=sys.stderr)
        return 2

    store = MemoryStore(db_path)
    try:
        matches: list[dict[str, object]] = []
        if args.query:
            matches = store.search(args.query, limit=args.limit)
            if not matches and not args.memory_ids:
                if args.json_output:
                    _print_json({"matches": [], "exported": False})
                else:
                    print("没有找到符合条件的记忆。")
                return 0

            if not args.json_output:
                print("搜索结果：" if matches else "没有找到符合条件的记忆。")
                for index, memory in enumerate(matches, start=1):
                    title = str(memory.get("title") or f"记忆 #{memory['id']}")
                    snippet = str(memory.get("snippet") or memory.get("content") or "")
                    if len(snippet) > 160:
                        snippet = snippet[:157] + "…"
                    print(f"{index}. #{memory['id']}  {title}")
                    if snippet:
                        print(f"   {snippet}")

        memory_ids = list(args.memory_ids or [])
        if not memory_ids:
            selection = input("请输入要加入卡片的结果编号（可用逗号分隔，顺序即卡片顺序）：")
            try:
                positions = [
                    int(value)
                    for value in selection.replace("，", ",").replace(" ", ",").split(",")
                    if value.strip()
                ]
            except ValueError:
                print("错误：请选择有效的结果编号。", file=sys.stderr)
                return 2
            if not positions:
                print("没有选择记忆，已取消导出。")
                return 0
            if any(position < 1 or position > len(matches) for position in positions):
                print("错误：所选编号不在搜索结果范围内。", file=sys.stderr)
                return 2
            memory_ids = [int(matches[position - 1]["id"]) for position in positions]

        markdown = build_context_card(store, memory_ids, title=args.title)
        selected_ids = list(dict.fromkeys(memory_ids))
        output = args.out.expanduser()
        if not args.json_output:
            print("\n将导出的完整上下文卡片预览：\n")
            print(markdown, end="" if markdown.endswith("\n") else "\n")
            if not args.yes:
                if not sys.stdin.isatty():
                    print("错误：非交互模式必须使用 --yes 确认导出。", file=sys.stderr)
                    return 2
                answer = input(f"确认导出 {len(selected_ids)} 条记忆到 {output}？[y/N] ")
                if answer.strip().casefold() not in {"y", "yes", "是"}:
                    print("已取消导出。")
                    return 0

        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
        result = {
            "memory_ids": selected_ids,
            "title": args.title,
            "path": str(output),
            "exported": True,
            "markdown": markdown,
        }
        if args.json_output:
            if matches:
                result["matches"] = matches
            _print_json(result)
        else:
            print(f"已导出上下文卡片：{output}")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：上下文卡片导出失败：{error}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _run_project_pack(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.project_packs import ProjectPackStore

    try:
        packs = ProjectPackStore(db_path)
        try:
            action = args.project_pack_command
            if action in {"note", "remove", "refresh"}:
                parent_pack = packs.get(args.pack)
                if parent_pack is None:
                    print(f"未找到项目资料包：{args.pack}", file=sys.stderr)
                    return 1
                if not any(item["id"] == args.reference_id for item in parent_pack["items"]):
                    print(f"引用 #{args.reference_id} 不属于项目资料包 {args.pack}。", file=sys.stderr)
                    return 1
            if action == "list":
                result = packs.list()
            elif action == "create":
                result = packs.create(args.name, description=args.description)
            elif action == "show":
                result = packs.get(args.pack)
                if result is None:
                    print(f"未找到项目资料包：{args.pack}", file=sys.stderr)
                    return 1
            elif action == "edit":
                result = packs.save(
                    args.pack,
                    name=args.name,
                    description=args.description,
                    background=args.background,
                    decisions=args.decisions,
                    next_steps=args.next_steps,
                )
            elif action == "add":
                if args.position is not None and args.position < 1:
                    raise ValueError("资料顺序必须从 1 开始")
                result = packs.add_memory(
                    args.pack,
                    args.memory_id,
                    note=args.note,
                    position=args.position - 1 if args.position is not None else None,
                )
            elif action == "note":
                result = packs.update_reference(args.reference_id, note=args.text)
            elif action == "remove":
                result = packs.remove_reference(args.reference_id)
            elif action == "order":
                result = packs.reorder(args.pack, args.reference_ids)
            elif action == "refresh":
                result = packs.refresh_reference(args.reference_id)
            elif action == "export":
                result = packs.get(args.pack)
                if result is None:
                    print(f"未找到项目资料包：{args.pack}", file=sys.stderr)
                    return 1
                output = args.out.expanduser()
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(packs.export_zip(args.pack))
                result = {"id": result["id"], "name": result["name"], "path": str(output)}
            else:
                raise ValueError(f"未知的项目资料包操作：{action}")

            if action == "show":
                changed = packs.changed_references(args.pack)
                result["changed_references"] = changed

            if args.json_output:
                _print_json(result)
            elif action == "list":
                if not result:
                    print("还没有保存的项目资料包。")
                else:
                    for pack in result:
                        print(f"#{pack['id']}  {pack['name']}")
            elif action == "show":
                changed = result["changed_references"]
                print(f"项目资料包 #{result['id']}：{result['name']}")
                if result.get("description"):
                    print(f"说明：{result['description']}")
                for label, key in (("项目背景", "background"), ("已做决定", "decisions"), ("待处理事项", "next_steps")):
                    print(f"\n{label}：")
                    print(result.get(key) or "（空）")
                if changed:
                    print("\n来源记忆已变化；如需更新快照，请对相应引用执行 refresh。")
                    for reference in changed:
                        print(f"引用 #{reference['id']}：记忆 #{reference.get('memory_id')} 已变化")
                references = result.get("items", result.get("references", []))
                print("\n引用记忆：")
                for index, reference in enumerate(references, 1):
                    title = reference.get("title") or "（无标题）"
                    memory_id = reference.get("memory_id")
                    date = reference.get("memory_date") or "日期未知"
                    print(f"{index}. 引用 #{reference['id']} · 记忆 #{memory_id} · {title}（{date}）")
                    if reference.get("source"):
                        source = reference["source"]
                        print(f"   来源：{source}")
                    if reference.get("content"):
                        print(f"   原文：{reference['content']}")
                    if reference.get("note"):
                        print(f"   备注：{reference['note']}")
            elif action == "create":
                print(f"已创建项目资料包 #{result['id']}：{result['name']}")
            elif action == "edit":
                print(f"已保存项目资料包：{result['name']}")
            elif action == "add":
                print(f"已将记忆 #{args.memory_id} 加入项目资料包，引用编号：{result['id']}。")
            elif action == "note":
                print(f"已更新引用 #{args.reference_id} 的备注。")
            elif action == "remove":
                print(f"已从资料包移除引用 #{args.reference_id}；源记忆仍保留。")
            elif action == "order":
                print("已保存资料顺序。")
            elif action == "refresh":
                print(f"已主动刷新引用 #{args.reference_id} 的来源快照。")
            else:
                print(f"已导出项目资料包：{result['path']}")
            return 0
        finally:
            packs.close()
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _run_review_cards_today(args: argparse.Namespace, db_path: str | Path) -> int:
    from datetime import date

    from memory_hub.review_cards import ReviewCardStore

    cards = None
    try:
        today = date.fromisoformat(args.date) if args.date else date.today()
        cards = ReviewCardStore(db_path)
        due = cards.due(today)
        next_due_on = cards.next_due_on(today)
        result = {"date": today.isoformat(), "due_count": len(due),
                  "next_due_on": next_due_on, "cards": due}
        if args.json_output:
            _print_json(result)
        elif not due:
            print(f"{today.isoformat()} 没有到期复习卡。")
            print(f"待复习数量：0；下次复习日期：{next_due_on or '暂无'}")
        else:
            print(f"{today.isoformat()} 今日待复习 {len(due)} 张")
            for card in due:
                title = card.get("title") or "无标题"
                print(f"\n卡片 #{card['id']} · 来源记忆 #{card['note_id']}《{title}》")
                print(f"问题：{card['question']}")
                print(f"到期日期：{card['due_on']}")
                print(f"来源：/records/{card['note_id']}")
            print(f"\n下次复习日期：{next_due_on or '暂无'}")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        if cards is not None:
            cards.close()


def _run_review_cards_command(args: argparse.Namespace, db_path: str | Path) -> int:
    from datetime import date

    from memory_hub.review_cards import ReviewCardStore

    if args.cards_command == "today":
        return _run_review_cards_today(args, db_path)
    cards = None
    try:
        cards = ReviewCardStore(db_path)
        if args.cards_command == "list":
            today = date.fromisoformat(args.date) if args.date else date.today()
            status = {
                "全部": "all", "待复习": "due", "已安排": "scheduled",
                "未到期": "scheduled", "upcoming": "scheduled", "已暂停": "paused",
            }.get(args.status, args.status)
            values = cards.list(status=status, today=today)
            result = {"status": status, "count": len(values), "cards": values}
            if args.json_output:
                _print_json(result)
            elif not values:
                print("没有符合条件的复习卡。")
            else:
                label = {"all": "全部", "due": "待复习", "scheduled": "已安排", "paused": "已暂停"}[status]
                print(f"{label}：{len(values)} 张复习卡（日期：{today.isoformat()}）")
                for card in values:
                    title = card.get("title") or "无标题"
                    state = "已暂停" if card.get("paused") else (
                        "待复习" if card.get("due_on", "9999") <= today.isoformat() else "已安排"
                    )
                    print(f"\n卡片 #{card['id']} · {state} · 来源记忆 #{card['note_id']}《{title}》")
                    print(f"问题：{card['question']} · 到期日期：{card['due_on']}")
                    print(f"来源：/records/{card['note_id']}")
            return 0
        if args.cards_command == "add":
            source_store = MemoryStore(db_path)
            try:
                note = source_store.get(args.memory_id)
            finally:
                source_store.close()
            if note is None:
                raise LookupError(f"找不到编号为 {args.memory_id} 的记忆")
            excerpt = args.excerpt if args.excerpt is not None else note["content"]
            card = cards.create(args.memory_id, excerpt, args.question, args.answer)
            if args.json_output:
                _print_json(card)
            else:
                print(f"已创建复习卡 #{card['id']}，关联来源记忆 #{card['note_id']}。")
            return 0
        if args.cards_command == "create":
            card = cards.create(args.note_id, args.excerpt or args.answer, args.question, args.answer)
            if args.json_output:
                _print_json(card)
            else:
                print(f"已创建复习卡 #{card['id']}，关联来源记忆 #{card['note_id']}。")
            return 0
        if args.cards_command == "show":
            card = cards.get(args.card_id)
            if card is None:
                raise LookupError(f"找不到编号为 {args.card_id} 的复习卡")
            if args.json_output:
                _print_json(card)
            else:
                print(f"复习卡 #{card['id']} · 来源记忆 #{card['note_id']}《{card.get('title') or '无标题'}》")
                print(f"问题：{card['question']}\n答案：{card['answer']}\n来源摘录：{card['excerpt']}")
                print(f"到期日期：{card['due_on']} · 已复习 {card['review_count']} 次")
                print(f"来源：/records/{card['note_id']}")
            return 0
        if args.cards_command == "edit":
            if not any((args.question, args.answer, args.excerpt)):
                raise ValueError("请至少提供 --question、--answer 或 --excerpt")
            card = cards.update(args.card_id, question=args.question, answer=args.answer,
                                excerpt=args.excerpt)
            if args.json_output:
                _print_json(card)
            else:
                print(f"已更新复习卡 #{card['id']}。")
            return 0
        if args.cards_command == "answer":
            card = cards.answer(args.card_id, bool(args.remembered))
            if args.json_output:
                _print_json(card)
            else:
                rating = "记住了" if args.remembered else "再看一次"
                print(f"已记录“{rating}”：复习卡 #{card['id']}，下次复习日期 {card['due_on']}。")
            return 0
        if args.cards_command == "delete":
            deleted = cards.delete(args.card_id)
            if not deleted:
                raise LookupError(f"找不到编号为 {args.card_id} 的复习卡")
            if args.json_output:
                _print_json({"id": args.card_id, "deleted": True})
            else:
                print(f"已删除复习卡 #{args.card_id}。")
            return 0
        if args.cards_command == "pause":
            card = cards.set_paused(args.card_id, args.paused)
            if args.json_output:
                _print_json(card)
            else:
                state = "已暂停" if args.paused else "已恢复"
                print(f"复习卡 #{card['id']}{state}。")
            return 0
        return 2
    except (OSError, sqlite3.Error, ValueError, LookupError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        if cards is not None:
            cards.close()


def _run_review_cards(args: argparse.Namespace, db_path: str | Path) -> int:
    from memory_hub.review_cards import ReviewCardStore

    if args.cards_command == "today":
        return _run_review_cards_today(args, db_path)

    cards = ReviewCardStore(db_path)
    try:
        action = args.cards_command
        if action == "add":
            source_store = MemoryStore(db_path)
            try:
                note = source_store.get(args.memory_id)
            finally:
                source_store.close()
            if note is None:
                print(f"找不到编号为 {args.memory_id} 的记忆。", file=sys.stderr)
                return 1
            excerpt = args.excerpt if args.excerpt is not None else note["content"]
            result = cards.create(args.memory_id, excerpt, args.question, args.answer)
            if args.json_output:
                _print_json(result)
            else:
                print(f"已创建复习卡 #{result['id']}，来源记忆 #{args.memory_id}。")
            return 0

        if action == "list":
            result = cards.list(args.status)
            if args.json_output:
                _print_json(result)
            elif not result:
                print("没有符合条件的复习卡。")
            else:
                labels = {"all": "全部", "due": "待复习", "scheduled": "已安排", "paused": "已暂停"}
                print(f"{labels[args.status]}复习卡：{len(result)} 张")
                for card in result:
                    title = card.get("title") or "无标题"
                    print(f"\n卡片 #{card['id']} · 来源记忆 #{card['note_id']}《{title}》")
                    print(f"问题：{card['question']}")
                    print(f"状态：{labels[card['status']]} · 下次复习：{card['due_on']}")
            return 0

        if action == "show":
            result = cards.get(args.card_id)
            if result is None:
                print(f"找不到编号为 {args.card_id} 的复习卡。", file=sys.stderr)
                return 1
            if args.json_output:
                _print_json(result)
            else:
                title = result.get("title") or "无标题"
                print(f"复习卡 #{result['id']} · 来源记忆 #{result['note_id']}《{title}》")
                print(f"问题：{result['question']}\n答案：{result['answer']}")
                print(f"来源摘录：{result['excerpt']}")
                print(f"来源正文：{result['source_content']}")
                print(f"状态：{result['status']} · 下次复习：{result['due_on']} · 已复习 {result['review_count']} 次")
            return 0

        if action == "answer":
            result = cards.answer(args.card_id, args.remembered)
            if args.json_output:
                _print_json(result)
            else:
                outcome = "记住了" if args.remembered else "安排再次复习"
                print(f"已记录复习卡 #{result['id']}：{outcome}；下次复习日期：{result['due_on']}。")
            return 0

        if action == "edit":
            if not any(value is not None for value in (args.question, args.answer, args.excerpt)):
                print("请至少指定 --question、--answer 或 --excerpt。", file=sys.stderr)
                return 2
            result = cards.update(
                args.card_id, question=args.question, answer=args.answer, excerpt=args.excerpt
            )
            if args.json_output:
                _print_json(result)
            else:
                print(f"已更新复习卡 #{result['id']}。")
            return 0

        if action == "delete":
            if not cards.delete(args.card_id):
                print(f"找不到编号为 {args.card_id} 的复习卡。", file=sys.stderr)
                return 1
            if args.json_output:
                _print_json({"deleted": True, "id": args.card_id})
            else:
                print(f"已删除复习卡 #{args.card_id}。")
            return 0

        if action == "pause":
            result = cards.set_paused(args.card_id, args.paused)
            if args.json_output:
                _print_json(result)
            else:
                state = "已暂停" if args.paused else "已恢复"
                print(f"复习卡 #{args.card_id}{state}。")
            return 0
        return 2
    except (OSError, sqlite3.Error, ValueError, LookupError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        cards.close()


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "people":
        from memory_hub.people.__main__ import main as people_main

        return people_main(arguments[1:])

    parser = build_parser()
    args = parser.parse_args(arguments)
    if args.command == "timeline":
        _validate_timeline_arguments(args, parser)
    if args.command == "search" and args.after and args.before and args.after > args.before:
        parser.error("起始日期 --after 不能晚于结束日期 --before")
    if (args.command == "export" and args.query is not None
            and args.query_option is not None):
        parser.error("关键词只能使用位置参数或 --query 指定一次")
    if args.command == "export" and any(not tag.strip() for tag in args.tag):
        parser.error("--tag 不能为空")
    if args.command == "export" and args.show_untagged_placeholder:
        if args.topic is not None:
            parser.error("--show-untagged-placeholder 不适用于主题导出")
        if args.format != "markdown":
            parser.error("--show-untagged-placeholder 仅支持 Markdown 格式")
    if args.command == "export" and args.topic is not None:
        if not args.topic.strip():
            parser.error("--topic 不能为空")
        if args.out is None:
            parser.error("主题导出需要同时指定 --out 或 --output")
        if args.format not in {"markdown", "json"}:
            parser.error("主题导出仅支持 Markdown 或 JSON 格式")
        if args.include_history and args.format != "json":
            parser.error("--include-history 仅支持 JSON 主题导出")
        if args.confirm:
            parser.error("主题导出不支持 --confirm")
        if any((
            args.query is not None,
            args.query_option is not None,
            bool(args.ids),
            bool(args.tag),
            args.person,
            args.project,
            args.source,
            args.folder,
            args.after,
            args.before,
        )):
            parser.error("--topic 不能与其他导出筛选条件组合使用")
    if args.command == "export" and args.include_history and args.topic is None:
        parser.error("--include-history 仅支持 JSON 主题导出")
    if args.command == "export" and args.confirm:
        if args.out is None:
            parser.error("--confirm 需要同时指定 --out")
        if args.format != "markdown":
            parser.error("--confirm 仅支持 Markdown 格式")
    if args.command == "archive" and not any((
        bool((args.keyword or "").strip()),
        any(tag.strip() for tag in args.tag),
        args.after,
        args.before,
    )):
        print("错误：批量归档至少需要指定 --keyword、--tag、--after 或 --before。", file=sys.stderr)
        return 2
    if (args.command in {"archive", "archived"}
            and args.after and args.before and args.after > args.before):
        parser.error("起始日期 --after 不能晚于结束日期 --before")
    if args.command == "correct":
        if (args.query is None) == (args.memory_id is None):
            parser.error("请提供搜索关键词或 --id 编号，且只能选择一种方式")
        if args.json_output:
            parser.error("交互式更正命令不支持 --json")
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
    if args.command == "import-topic":
        try:
            return _run_topic_import(args, db_path)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2
    if args.command == "topic-pack":
        return _run_topic_pack(args, db_path)
    if args.command in {"reading", "reading-queue"}:
        return _run_reading_command(args, db_path)
    if args.command == "links":
        return _run_links_command(args, db_path)
    if args.command == "bookmark-import":
        try:
            return _run_bookmark_import(args, db_path)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2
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
    if args.command == "context-card":
        return _run_context_card(args, db_path)
    if args.command in {"project-pack", "project-packs"}:
        return _run_project_pack(args, db_path)
    if args.command == "cards":
        return _run_review_cards_command(args, db_path)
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
    if args.command == "import-chatgpt" and args.preview:
        try:
            return _run_chatgpt_import(args, None, args.json_output)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2
    if args.command == "import-chat" and args.import_chat_action == "preview":
        try:
            return _run_chat_preview(args.file, args.json_output)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    if args.command == "import-bookmarks" and args.bookmark_action == "preview":
        try:
            return _run_bookmark_preview(args.file, args.json_output)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2
    if args.command == "backup":
        return _run_backup(args, db_path)
    if args.command == "relocate-sources":
        try:
            return _run_local_source_relocation(args, db_path)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2

    if (args.command in {"export", "timeline", "weekly-review", "period-review"}
            and args.out is not None
            and _export_destination_is_database(args.out, db_path)):
        print("错误：导出文件不能与 SQLite 数据库相同。", file=sys.stderr)
        return 2

    if args.command == "export" and args.topic is not None:
        return _run_topic_export(args, db_path)
    if args.command == "export":
        return _run_export(args, db_path)

    if args.command in {"import-markdown", "import"} and args.preview_only:
        preview_store = MemoryStore(":memory:")
        try:
            return _run_markdown_import(args, preview_store)
        finally:
            preview_store.close()

    if args.command == "restore-version":
        return _run_restore_version(args, db_path)

    if args.command in {"timeline", "period-review", "source-context", "history", "diff"}:
        try:
            if args.command == "source-context" and (
                str(db_path) == ":memory:" or not Path(db_path).expanduser().exists()
            ):
                return _source_context_not_found(args.id)
            store = MemoryStore(db_path, read_only=True)
            try:
                if args.command == "timeline":
                    return _run_timeline(args, store, parser)
                if args.command == "source-context":
                    return _run_source_context(args, store)
                if args.command == "history":
                    return _run_history(args, store)
                if args.command == "diff":
                    return _run_diff(args, store)
                return _run_period_review(args, store, parser)
            finally:
                store.close()
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2

    if args.command == "duplicates" and (
        args.duplicates_action == "find"
        or (
            args.duplicates_action == "list"
            and getattr(args, "entity", None) is not None
        )
    ):
        try:
            if str(db_path) == ":memory:" or not Path(db_path).expanduser().exists():
                store = MemoryStore(":memory:")
            else:
                store = MemoryStore(db_path, read_only=True)
            try:
                return _run_duplicates(args, store)
            finally:
                store.close()
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2

    store = MemoryStore(db_path)
    try:
        if args.command == "review-queue":
            return _run_memory_review_queue(args, store)
        if args.command == "pack" or (args.command == "memory" and args.memory_action == "pack"):
            return _run_memory_pack(args, store, db_path)
        if args.command == "export-markdown":
            from memory_hub.markdown_bundle import render_bundle

            notes = dict(args.note)
            selected_ids = set(args.ids)
            unselected_notes = notes.keys() - selected_ids
            if unselected_notes:
                identifiers = ", ".join(str(value) for value in sorted(unselected_notes))
                print(f"备注对应的记忆未包含在导出列表中：{identifiers}", file=sys.stderr)
                return 2

            records = []
            for memory_id in args.ids:
                record = store.get(memory_id)
                if record is None:
                    print(f"找不到编号为 {memory_id} 的记忆。", file=sys.stderr)
                    return 1
                records.append(record)

            destination = args.out.expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(
                render_bundle(records, notes=notes, title=args.title), encoding="utf-8"
            )
            if args.json_output:
                _print_json({"path": str(destination), "ids": args.ids, "count": len(records)})
            else:
                print(f"已将 {len(records)} 条记忆导出到 {destination}")
            return 0
        if args.command == "weekly-review":
            return _run_weekly_review(args, store, parser)
        if args.command == "on-this-day":
            return _run_on_this_day(args, store)
        if args.command == "weekly-digest":
            from memory_hub.weekly_digest import build_digest, render_markdown

            digest = build_digest(
                store,
                args.after,
                args.before,
                record_type=args.record_type,
                tags=args.tag,
            )
            if args.out:
                destination = args.out.expanduser()
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(render_markdown(digest), encoding="utf-8")
                if args.json_output:
                    _print_json(digest)
                else:
                    print(f"周报已导出到 {destination}（{digest['count']} 条记忆）")
            elif args.json_output:
                _print_json(digest)
            else:
                print(render_markdown(digest), end="")
            return 0
        if args.command == "add":
            result = store.add(
                args.content,
                tags=args.tag,
                title=args.title,
                people=args.person,
                project=args.project,
                record_type="inbox" if args.inbox else "note",
                source_url=args.source_url,
                source_file=args.source_file,
                source_conversation_id=args.source_conversation_id,
                source_conversation_branch=args.source_conversation_branch,
                created_at=args.created_at,
                expires_on=args.expires_on,
            )
            _print_result(result, args.json_output)
        elif args.command == "archive":
            return _run_archive_command(args, store)
        elif args.command == "archived":
            return _run_archived_command(args, store)
        elif args.command == "restore":
            return _run_restore_command(args, store)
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
            if args.source:
                filters["source"] = args.source
            if args.folder:
                filters["folder"] = args.folder
            filters["archive_status"] = args.archive_status
            result = search_method(args.query, **filters)
            _print_search_result(result, args.json_output, args.timeline, args.tag)
        elif args.command == "tag":
            if args.tag_action == "list":
                tags = store.list_tags()
                if args.json_output:
                    _print_json(tags)
                elif tags:
                    print("当前使用的标签：")
                    for tag in tags:
                        print(f"- {tag}")
                else:
                    print("当前没有使用的标签。")
                return 0
            update_tags = store.add_tags if args.tag_action == "add" else store.remove_tags
            result = update_tags(args.id, args.tags)
            if result is None:
                print(f"未找到记忆 #{args.id}。", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
        elif args.command == "duplicates":
            return _run_duplicates(args, store)
        elif args.command == "show":
            result = store.get(args.id)
            if result is None:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
            if not args.json_output:
                _print_merged_sources(result.get("merged_sources"))
        elif args.command == "expiry":
            if args.expiry_action == "review":
                return _run_expiry_review(args, store)
            records = store.list_by_expiry(
                status=args.status,
                after=args.after,
                before=args.before,
                within=args.within,
            )
            if args.json_output:
                _print_json(records)
            elif not records:
                print("暂无符合条件的记忆。")
            else:
                print("\n\n".join(
                    f"#{record['id']}  {_expiry_status(record['expires_on'])}  "
                    f"到期日：{record['expires_on']}\n"
                    f"标题：{record.get('title') or '（无标题）'}\n"
                    f"正文：{record['content']}"
                    for record in records
                ))
        elif args.command in {"pin", "unpin"}:
            update = store.pin_memory if args.command == "pin" else store.unpin_memory
            result = update(args.id)
            if result is None:
                print(f"未找到记忆 #{args.id}。", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
            if not args.json_output:
                action = "已固定" if args.command == "pin" else "已取消固定"
                print(f"{action}记忆 #{result['id']}。")
        elif args.command == "pinned":
            records = store.list_pinned_memories()
            if args.json_output:
                _print_json(records)
            elif not records:
                print("暂无已固定的记忆。")
            else:
                for record in records:
                    print(f"#{record['id']} {record['content']}")
        elif args.command == "edit":
            if args.content is not None and args.text is not None:
                parser.error("provide replacement text either positionally or with --text, not both")
            content = args.text if args.text is not None else args.content
            if args.clear_tags and args.tag is not None:
                parser.error("use either --tag or --clear-tags")
            tags = [] if args.clear_tags else args.tag
            if (content is None and args.title is None and not args.clear_title and tags is None
                    and args.occurrence_date is None and not args.clear_occurrence_date
                    and args.expires_on is None and not args.clear_expires_on):
                parser.error("请提供正文、标题、标签或要修改的日期选项")
            result = store.edit(args.id, content=content, tags=tags, title=args.title,
                                clear_title=args.clear_title,
                                occurrence_date=args.occurrence_date,
                                clear_occurrence_date=args.clear_occurrence_date,
                                expires_on=args.expires_on,
                                clear_expires_on=args.clear_expires_on)
            if result is None:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result(result, args.json_output)
        elif args.command == "correct":
            return _run_correction(args, store)
        elif args.command == "delete":
            deleted = store.delete(args.id)
            if not deleted:
                print(f"Note #{args.id} was not found.", file=sys.stderr)
                return 1
            _print_result({"id": int(args.id), "deleted": True}, args.json_output)
            if not args.json_output:
                print(f"Deleted note #{args.id}.")
        elif args.command in ("import-markdown", "import"):
            return _run_markdown_import(args, store)
        elif args.command == "import-markdown-archive":
            return _run_markdown_archive_import(args, store)
        elif args.command == "import-chat":
            return _run_chat_apply(args, store, args.json_output)
        elif args.command == "import-chatgpt":
            return _run_chatgpt_import(args, store, args.json_output)
        elif args.command == "import-bookmarks":
            return _run_bookmark_apply(args.file, store, args.json_output)
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        if args.command in {"import-markdown", "import", "import-markdown-archive"}:
            print(f"错误：{error}", file=sys.stderr)
        else:
            prefix = "错误：" if args.command in {
                "archive", "archived", "export", "export-markdown", "import-bookmarks",
                "restore", "weekly-digest", "on-this-day",
            } else "error: "
            print(f"{prefix}{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
