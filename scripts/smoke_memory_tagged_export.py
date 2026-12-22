#!/usr/bin/env python3
"""通过真实 CLI 验证多标签导出、元数据和无副作用。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
TAG_ALPHA = "冒烟甲"
TAG_BETA = "冒烟乙"
TAG_GAMMA = "冒烟丙"
SOURCE_URL = "https://example.org/launch-checklist"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{' '.join(arguments)}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def add_memory(
    database: Path,
    title: str,
    content: str,
    tags: tuple[str, ...] = (),
    *,
    source_url: str | None = None,
) -> dict[str, object]:
    arguments = ["add", content, "--title", title]
    for tag in tags:
        arguments.extend(("--tag", tag))
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    result = run_cli(database, *arguments, "--json")
    record = json.loads(result.stdout)
    if not isinstance(record, dict):
        raise AssertionError(f"CLI 未返回记忆对象：{record!r}")
    return record


def database_snapshot(database: Path) -> tuple[bytes, tuple[str, ...]]:
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        dump = tuple(connection.iterdump())
    return database.read_bytes(), dump


def assert_tag_filter_output(
    result: subprocess.CompletedProcess[str], destination: Path, count: int
) -> None:
    expected_filter = (
        f"筛选条件：记忆须同时包含全部标签：「{TAG_ALPHA}」、「{TAG_BETA}」"
    )
    if expected_filter not in result.stdout:
        raise AssertionError(f"CLI 未展示多标签筛选条件：{result.stdout!r}")
    expected_export = f"已导出 {count} 条记忆到：{destination}"
    if expected_export not in result.stdout:
        raise AssertionError(f"CLI 未展示导出结果：{result.stdout!r}")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-tagged-export-") as temporary_directory:
        root = Path(temporary_directory)
        database = root / "memories.sqlite3"
        matching = add_memory(
            database,
            "多标签导出目标",
            "Keep the launch checklist and review notes together.",
            (TAG_ALPHA, TAG_BETA),
            source_url=SOURCE_URL,
        )
        alpha_only = add_memory(
            database,
            "甲标签对照",
            "This record must not match the combined tag filter.",
            (TAG_ALPHA,),
        )
        beta_only = add_memory(
            database,
            "乙标签对照",
            "This record must not match the combined tag filter either.",
            (TAG_BETA,),
        )
        untagged = add_memory(
            database,
            "无标签记录",
            "This memory has no tags or recorded source.",
        )

        before_export = database_snapshot(database)

        markdown_destination = root / "exports" / "tagged-memories.md"
        markdown_export = run_cli(
            database,
            "export",
            "--tag",
            TAG_ALPHA,
            "--tag",
            TAG_BETA,
            "--format",
            "markdown",
            "--out",
            str(markdown_destination),
        )
        if not markdown_destination.is_file():
            raise AssertionError(f"Markdown 导出文件未创建：{markdown_destination}")
        markdown = markdown_destination.read_text(encoding="utf-8")
        expected_source = SOURCE_URL.replace(".", r"\.").replace("-", r"\-")
        if (
            f"## {matching['title']}" not in markdown
            or matching["content"] not in markdown
            or TAG_ALPHA not in markdown
            or TAG_BETA not in markdown
            or expected_source not in markdown
            or str(alpha_only["title"]) in markdown
            or str(beta_only["title"]) in markdown
            or str(untagged["title"]) in markdown
        ):
            raise AssertionError(f"多标签 Markdown 导出内容与预期不符：{markdown!r}")
        assert_tag_filter_output(markdown_export, markdown_destination, 1)

        json_destination = root / "exports" / "tagged-memories.json"
        json_export = run_cli(
            database,
            "export",
            "--tag",
            TAG_ALPHA,
            "--tag",
            TAG_BETA,
            "--format",
            "json",
            "--out",
            str(json_destination),
        )
        if not json_destination.is_file():
            raise AssertionError(f"JSON 导出文件未创建：{json_destination}")
        records = json.loads(json_destination.read_text(encoding="utf-8"))
        if not isinstance(records, list) or len(records) != 1:
            raise AssertionError(f"多标签 JSON 导出应只有一条记录：{records!r}")
        exported = records[0]
        if (
            exported["id"] != matching["id"]
            or exported["title"] != matching["title"]
            or exported["content"] != matching["content"]
            or set(exported["tags"]) != {TAG_ALPHA, TAG_BETA}
            or exported["source_url"] != SOURCE_URL
            or exported["source"] != SOURCE_URL
        ):
            raise AssertionError(f"JSON 未保留匹配记忆的标签、来源和正文：{exported!r}")
        assert_tag_filter_output(json_export, json_destination, 1)

        markdown_all_destination = root / "exports" / "all-memories.md"
        run_cli(
            database,
            "export",
            "--format",
            "markdown",
            "--show-untagged-placeholder",
            "--out",
            str(markdown_all_destination),
        )
        all_markdown = markdown_all_destination.read_text(encoding="utf-8")
        untagged_section = all_markdown.split(f"## {untagged['title']}", maxsplit=1)[1]
        untagged_section = untagged_section.split("\n## ", maxsplit=1)[0]
        if "- **Tags:** 无标签" not in untagged_section:
            raise AssertionError(f"无标签记忆的 Markdown 标签说明不正确：{untagged_section!r}")
        if "- **Source:** 未记录" not in untagged_section:
            raise AssertionError(f"无来源记忆的 Markdown 来源说明不正确：{untagged_section!r}")
        if TAG_ALPHA in untagged_section or TAG_BETA in untagged_section:
            raise AssertionError(f"无标签记忆被错误地分配标签：{untagged_section!r}")

        all_json_stdout = run_cli(database, "export", "--format", "json")
        all_json_records = json.loads(all_json_stdout.stdout)
        json_untagged = next(
            record for record in all_json_records if record["id"] == untagged["id"]
        )
        if json_untagged["tags"] != [] or json_untagged["source"] is not None:
            raise AssertionError(f"无标签 JSON 记录包含虚构元数据：{json_untagged!r}")

        missing_markdown_destination = root / "exports" / "no-match.md"
        no_markdown_match = run_cli(
            database,
            "export",
            "--tag",
            TAG_ALPHA,
            "--tag",
            TAG_BETA,
            "--tag",
            TAG_GAMMA,
            "--format",
            "markdown",
            "--out",
            str(missing_markdown_destination),
        )
        notice = "没有找到符合条件的记忆。"
        if notice not in no_markdown_match.stderr:
            raise AssertionError(f"无匹配 Markdown 提示缺失：{no_markdown_match.stderr!r}")
        if not missing_markdown_destination.is_file():
            raise AssertionError("无匹配 Markdown 导出应创建说明文件")
        empty_markdown = missing_markdown_destination.read_text(encoding="utf-8")
        if "未找到符合条件的记忆。" not in empty_markdown:
            raise AssertionError(f"无匹配 Markdown 文件缺少空结果说明：{empty_markdown!r}")
        if f"已导出 0 条记忆到：{missing_markdown_destination}" not in no_markdown_match.stdout:
            raise AssertionError(f"CLI 未展示 Markdown 空导出结果：{no_markdown_match.stdout!r}")

        missing_json_destination = root / "exports" / "no-match.json"
        no_json_match = run_cli(
            database,
            "export",
            "--tag",
            TAG_ALPHA,
            "--tag",
            TAG_BETA,
            "--tag",
            TAG_GAMMA,
            "--format",
            "json",
            "--out",
            str(missing_json_destination),
        )
        if notice not in no_json_match.stderr:
            raise AssertionError(f"无匹配 JSON 提示缺失：{no_json_match.stderr!r}")
        if missing_json_destination.exists():
            raise AssertionError("无匹配 JSON 导出不应创建文件")
        if "已导出 0 条记忆" in no_json_match.stdout:
            raise AssertionError(f"JSON 空结果 stdout 中出现虚假导出计数：{no_json_match.stdout!r}")

        if database_snapshot(database) != before_export:
            raise AssertionError("导出修改了 SQLite 文件字节或数据库内容")

        print("通过：真实 CLI 使用重复 --tag 执行 AND 筛选，并导出含来源的 Markdown 和 JSON。")
        print("通过：全量导出保留无标签状态，且 JSON stdout 是有效 JSON。")
        print("通过：Markdown 空结果有说明文件，JSON 空结果提示但不创建文件。")
        print("通过：导出前后 SQLite 文件字节和完整数据库转储保持不变。")


if __name__ == "__main__":
    run_smoke()
