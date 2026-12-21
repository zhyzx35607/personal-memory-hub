#!/usr/bin/env python3
"""Smoke-check weekly review selection and Markdown output through the real CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

TAG = "weeklyreview-smoke"
SECOND_TAG = "boundarycheck"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    print(f"exit: {result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def add_fixture(
    database: Path,
    *,
    key: str,
    title: str,
    created_at: str,
    tags: tuple[str, ...] = (TAG,),
) -> dict[str, int | str]:
    content = f"Weekly review smoke content for {key}."
    arguments = [
        "add",
        content,
        "--title",
        title,
        "--created-at",
        created_at,
        "--json",
    ]
    for tag in tags:
        arguments.extend(("--tag", tag))
    result = run_cli(database, *arguments)
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
        raise AssertionError(f"CLI add returned an unexpected JSON payload: {payload!r}")
    return {"id": int(payload["id"]), "title": title, "content": content}


def add_fixtures(database: Path, week_start: date) -> dict[str, dict[str, int | str]]:
    monday = week_start
    sunday = monday + timedelta(days=6)
    fixtures: dict[str, dict[str, int | str]] = {}
    fixtures["before"] = add_fixture(
        database,
        key="before",
        title="Outside before weekly review",
        created_at=f"{monday - timedelta(days=1)}T23:59:59+00:00",
    )
    fixtures["monday"] = add_fixture(
        database,
        key="monday boundary",
        title="Weekly Monday boundary",
        created_at=f"{monday}T00:00:00+00:00",
        tags=(TAG, SECOND_TAG),
    )
    fixtures["middle"] = add_fixture(
        database,
        key="midweek",
        title="Weekly middle entry",
        created_at=f"{monday + timedelta(days=3)}T12:34:56+00:00",
    )
    fixtures["sunday"] = add_fixture(
        database,
        key="sunday boundary",
        title="Weekly Sunday boundary",
        created_at=f"{sunday}T23:59:59+00:00",
        tags=(TAG, SECOND_TAG),
    )
    fixtures["after"] = add_fixture(
        database,
        key="after",
        title="Outside after weekly review",
        created_at=f"{sunday + timedelta(days=1)}T00:00:00+00:00",
    )
    return fixtures


def database_snapshot(database: Path) -> tuple[object, ...]:
    with sqlite3.connect(database) as connection:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            )
        )
        rows = tuple(
            (
                table,
                tuple(tuple(row) for row in connection.execute(f'SELECT * FROM "{table}"')),
            )
            for table in (
                "notes",
                "tags",
                "note_tags",
                "bookmark_folders",
                "knowledge_links",
                "notes_fts",
                "sqlite_sequence",
            )
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
        )
    return schema, rows


def markdown_ids(markdown: str) -> set[int]:
    return {
        int(identifier)
        for match in re.finditer(
            r"(?im)(?:\bID\b|编号)\s*\**\s*[：:#]?\s*\**\s*#?(\d+)\b|#(\d+)\b",
            markdown,
        )
        for identifier in match.groups()
        if identifier is not None
    }


def assert_week_records(
    text: str,
    fixtures: dict[str, dict[str, int | str]],
    *,
    context: str,
    check_ids: bool,
) -> None:
    expected_records = [fixtures[key] for key in ("monday", "middle", "sunday")]
    for record in expected_records:
        title = str(record["title"])
        if title not in text:
            raise AssertionError(f"{context} is missing expected record {title!r}")
        content = str(record["content"])
        if content not in text:
            raise AssertionError(f"{context} is missing content for {title!r}")
    for key in ("before", "after"):
        title = str(fixtures[key]["title"])
        if title in text:
            raise AssertionError(f"{context} unexpectedly includes {title!r}")
    if check_ids:
        expected_ids = {int(record["id"]) for record in expected_records}
        actual_ids = markdown_ids(text)
        if actual_ids != expected_ids:
            raise AssertionError(
                f"{context} IDs do not match the selected week's fixtures: "
                f"{actual_ids!r} != {expected_ids!r}"
            )


def run_smoke() -> None:
    today_utc = datetime.now(timezone.utc).date()
    current_week_monday = today_utc - timedelta(days=today_utc.weekday())
    previous_week_monday = current_week_monday - timedelta(days=7)
    previous_week_sunday = previous_week_monday + timedelta(days=6)
    empty_week_monday = previous_week_monday + timedelta(days=14)

    with TemporaryDirectory(prefix="memory-weekly-review-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        fixtures = add_fixtures(database, previous_week_monday)
        before_review = database_snapshot(database)

        displayed = run_cli(
            database,
            "weekly-review",
            "--week",
            previous_week_monday.isoformat(),
            "--timezone",
            "UTC",
        )
        assert_week_records(
            displayed.stdout,
            fixtures,
            context="指定周终端回顾",
            check_ids=True,
        )
        if "共 3 条记忆" not in displayed.stdout:
            raise AssertionError("Weekly review terminal output has an incorrect record count")

        destination = temporary_path / "exports" / "weekly-review.md"
        run_cli(
            database,
            "weekly-review",
            "--week",
            previous_week_monday.isoformat(),
            "--timezone",
            "UTC",
            "--out",
            str(destination),
        )
        if not destination.is_file():
            raise AssertionError(f"Weekly review Markdown file was not created: {destination}")
        markdown = destination.read_text(encoding="utf-8")
        if not markdown.strip():
            raise AssertionError("Weekly review Markdown file is empty")
        assert_week_records(markdown, fixtures, context="指定周 Markdown", check_ids=True)
        if TAG not in markdown or SECOND_TAG not in markdown:
            raise AssertionError("Weekly review Markdown is missing fixture tags")
        for expected_date in (previous_week_monday.isoformat(), previous_week_sunday.isoformat()):
            if expected_date not in markdown:
                raise AssertionError(f"Weekly review Markdown is missing week boundary {expected_date}")

        default_destination = temporary_path / "exports" / "default-weekly-review.md"
        run_cli(
            database,
            "weekly-review",
            "--timezone",
            "UTC",
            "--out",
            str(default_destination),
        )
        if not default_destination.is_file():
            raise AssertionError(f"Default weekly review Markdown file was not created: {default_destination}")
        default_markdown = default_destination.read_text(encoding="utf-8")
        assert_week_records(
            default_markdown,
            fixtures,
            context="默认上一完整周 Markdown",
            check_ids=True,
        )
        for expected_date in (previous_week_monday.isoformat(), previous_week_sunday.isoformat()):
            if expected_date not in default_markdown:
                raise AssertionError(f"Default weekly review Markdown is missing {expected_date}")

        empty_result = run_cli(
            database,
            "weekly-review",
            "--week",
            empty_week_monday.isoformat(),
            "--timezone",
            "UTC",
        )
        empty_output = f"{empty_result.stdout}\n{empty_result.stderr}"
        if not re.search(r"(?:没有|无).{0,16}(?:记忆|结果|内容)", empty_output):
            raise AssertionError(f"Empty weekly review is missing its Chinese no-results notice: {empty_output!r}")
        if markdown_ids(empty_result.stdout):
            raise AssertionError("Empty weekly review unexpectedly returned memory IDs")

        if database_snapshot(database) != before_review:
            raise AssertionError("Weekly review changed notes, tags, or note_tags in SQLite")


def run_external_smoke(
    database: Path,
    week: date,
    timezone_name: str,
    markdown_output: Path,
    expected_in: list[str],
    expected_out: list[str],
    expected_links: list[int],
) -> None:
    if not database.is_file():
        raise FileNotFoundError(f"隔离数据库不存在：{database}")
    if not expected_in or not expected_out or not expected_links:
        raise ValueError("外部数据库验证必须同时提供范围内、范围外文本和原文编号")
    if len(expected_in) != len(expected_links):
        raise ValueError("范围内文本与原文编号必须按顺序一一对应")

    run_cli(
        database,
        "weekly-review",
        "--week",
        week.isoformat(),
        "--timezone",
        timezone_name,
        "--out",
        str(markdown_output),
    )
    markdown = markdown_output.read_text(encoding="utf-8")
    for expected in expected_in:
        if expected not in markdown:
            raise AssertionError(f"周报缺少范围内样例：{expected!r}")
        print(f"范围内核验通过：{expected}")
    for excluded in expected_out:
        if excluded in markdown:
            raise AssertionError(f"周报意外包含范围外样例：{excluded!r}")
        print(f"范围外排除通过：{excluded}")
    actual_ids = markdown_ids(markdown)
    if actual_ids != set(expected_links):
        raise AssertionError(
            f"周报编号与预期不一致：实际 {sorted(actual_ids)}，预期 {sorted(expected_links)}"
        )
    record_sections = re.split(r"(?m)^### ", markdown)[1:]
    for record_id, expected in zip(expected_links, expected_in, strict=True):
        source_link = f"/records/{record_id}"
        if source_link not in markdown:
            raise AssertionError(f"周报缺少原记忆详情入口：{source_link}")
        section = next(
            (
                candidate
                for candidate in record_sections
                if re.search(rf"(?m)^- \*\*ID：\*\* {record_id}$", candidate)
            ),
            None,
        )
        if section is None or expected not in section:
            raise AssertionError(f"周报编号与对应原文不匹配：#{record_id}，样例：{expected}")
        detail = run_cli(database, "show", str(record_id), "--json")
        payload = json.loads(detail.stdout)
        if not isinstance(payload, dict) or int(payload.get("id", 0)) != record_id:
            raise AssertionError(f"无法按周报编号回查原文：{record_id}")
        source_text = f"{payload.get('title') or ''}\n{payload.get('content') or ''}"
        if expected not in source_text:
            raise AssertionError(f"原记忆正文与范围内样例不匹配：{record_id}")
        print(f"原文出处回查通过：#{record_id} {source_link}，匹配样例：{expected}")
    print(f"真实周报 Markdown 已保存：{markdown_output}")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="验证周报边界、导出及来源回查。")
    parser.add_argument("--database", type=Path, help="复用指定的隔离 SQLite 数据库")
    parser.add_argument("--week", type=date.fromisoformat, help="外部数据库验证的周内锚点")
    parser.add_argument("--timezone", default="UTC", help="周报时区（默认：UTC）")
    parser.add_argument("--markdown-output", type=Path, help="保存真实周报 Markdown")
    parser.add_argument(
        "--expect-in", action="append", default=[], help="必须出现在周报中的标题或正文，可重复指定"
    )
    parser.add_argument(
        "--expect-out", action="append", default=[], help="不得出现在周报中的标题或正文，可重复指定"
    )
    parser.add_argument(
        "--expect-link", action="append", type=int, default=[], help="必须有详情链接的原记忆编号，可重复指定"
    )
    arguments = parser.parse_args()
    external_options = (
        arguments.week,
        arguments.markdown_output,
        arguments.expect_in,
        arguments.expect_out,
        arguments.expect_link,
    )
    if arguments.database is None:
        if any(external_options) or arguments.timezone != "UTC":
            parser.error("外部验证参数必须与 --database 一起使用")
    elif arguments.week is None or arguments.markdown_output is None:
        parser.error("外部验证必须同时提供 --week 和 --markdown-output")
    return arguments


if __name__ == "__main__":
    arguments = parse_arguments()
    if arguments.database is None:
        run_smoke()
    else:
        run_external_smoke(
            arguments.database,
            arguments.week,
            arguments.timezone,
            arguments.markdown_output,
            arguments.expect_in,
            arguments.expect_out,
            arguments.expect_link,
        )
    print("每周回顾冒烟验证通过。")
