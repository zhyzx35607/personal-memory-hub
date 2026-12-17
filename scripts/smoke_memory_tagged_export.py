#!/usr/bin/env python3
"""通过真实 CLI 验证多标签记忆导出及无副作用。"""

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


def add_memory(database: Path, title: str, content: str, tags: tuple[str, ...]) -> dict[str, object]:
    arguments = ["add", content, "--title", title]
    for tag in tags:
        arguments.extend(("--tag", tag))
    result = run_cli(database, *arguments, "--json")
    record = json.loads(result.stdout)
    if not isinstance(record, dict):
        raise AssertionError(f"CLI 未返回记忆对象：{record!r}")
    return record


def database_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        return tuple(
            tuple(tuple(row) for row in connection.execute(query).fetchall())
            for query in (
                "SELECT * FROM notes ORDER BY id",
                "SELECT * FROM tags ORDER BY id",
                "SELECT * FROM note_tags ORDER BY note_id, tag_id",
            )
        )


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-tagged-export-") as temporary_directory:
        root = Path(temporary_directory)
        database = root / "memories.sqlite3"
        matching = add_memory(
            database,
            "多标签导出目标",
            "Keep the launch checklist and review notes together.",
            (TAG_ALPHA, TAG_BETA),
        )
        add_memory(
            database,
            "甲标签对照",
            "This record must not match the combined tag filter.",
            (TAG_ALPHA,),
        )
        add_memory(
            database,
            "乙标签对照",
            "This record must not match the combined tag filter either.",
            (TAG_BETA,),
        )

        before_export = database_snapshot(database)
        destination = root / "exports" / "tagged-memories.md"
        multi_match = run_cli(
            database,
            "export",
            "--tag",
            TAG_ALPHA,
            "--tag",
            TAG_BETA,
            "--format",
            "markdown",
            "--out",
            str(destination),
        )
        if not destination.is_file():
            raise AssertionError(f"导出文件未创建：{destination}")
        markdown = destination.read_text(encoding="utf-8")
        if (
            f"## {matching['title']}" not in markdown
            or matching["content"] not in markdown
            or TAG_ALPHA not in markdown
            or TAG_BETA not in markdown
            or "甲标签对照" in markdown
            or "乙标签对照" in markdown
        ):
            raise AssertionError(f"多标签 Markdown 导出内容与预期不符：{markdown!r}")
        if f"筛选条件：记忆须同时包含全部标签：「{TAG_ALPHA}」、「{TAG_BETA}」" not in multi_match.stdout:
            raise AssertionError(f"CLI 未展示筛选条件：{multi_match.stdout!r}")
        if f"已导出 1 条记忆到：{destination}" not in multi_match.stdout:
            raise AssertionError(f"CLI 未展示导出结果：{multi_match.stdout!r}")

        missing_destination = root / "exports" / "no-match.md"
        no_match = run_cli(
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
            str(missing_destination),
        )
        if "没有找到符合条件的记忆。" not in no_match.stderr:
            raise AssertionError(f"无匹配提示缺失：{no_match.stderr!r}")
        if not missing_destination.is_file():
            raise AssertionError("无匹配 Markdown 导出应创建说明文件")
        if "未找到符合条件的记忆。" not in missing_destination.read_text(encoding="utf-8"):
            raise AssertionError("无匹配 Markdown 文件缺少空结果说明")
        if f"已导出 0 条记忆到：{missing_destination}" not in no_match.stdout:
            raise AssertionError(f"CLI 未展示空导出结果：{no_match.stdout!r}")
        if database_snapshot(database) != before_export:
            raise AssertionError("导出修改了原有记忆或标签数据")

        print("通过：真实 CLI 根据重复 --tag 按全部标签筛选，并生成可读取的 Markdown。")
        print(multi_match.stdout.strip())
        print("通过：无匹配时提示并生成可读取的 Markdown 空结果说明。")
        print(no_match.stdout.strip())
        print(no_match.stderr.strip())
        print("通过：导出前后 SQLite 记忆和标签数据保持不变。")


if __name__ == "__main__":
    run_smoke()
