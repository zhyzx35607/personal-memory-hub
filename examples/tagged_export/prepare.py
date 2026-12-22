#!/usr/bin/env python3
"""Generate retained Markdown and JSON examples of a multi-tag export."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "output"
PROJECT_TAG = "项目"
RELEASE_TAG = "发布"
SOURCE_URL = "https://example.org/trails/release-checklist"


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
    *,
    title: str,
    content: str,
    tags: tuple[str, ...],
    created_at: str,
    source_url: str | None = None,
) -> dict[str, object]:
    arguments = ["add", content, "--title", title, "--created-at", created_at]
    for tag in tags:
        arguments.extend(("--tag", tag))
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    record = json.loads(run_cli(database, *arguments, "--json").stdout)
    if not isinstance(record, dict):
        raise AssertionError(f"CLI 未返回记忆对象：{record!r}")
    return record


def generate(output_directory: Path) -> tuple[Path, Path]:
    output_directory.mkdir(parents=True, exist_ok=True)
    markdown_destination = output_directory / "project-release-memories.md"
    json_destination = output_directory / "project-release-memories.json"

    with TemporaryDirectory(prefix="memory-tagged-export-example-") as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        matching = add_memory(
            database,
            title="城市步道地图发布检查",
            content="发布前确认地图图例、无障碍路线和开放数据说明均已校对。",
            tags=(PROJECT_TAG, RELEASE_TAG),
            created_at="2026-06-18T10:30:00+00:00",
            source_url=SOURCE_URL,
        )
        project_only = add_memory(
            database,
            title="地图项目色彩规范",
            content="主地图使用高对比配色，步道等级以线型辅助区分。",
            tags=(PROJECT_TAG,),
            created_at="2026-06-17T15:00:00+00:00",
        )
        release_only = add_memory(
            database,
            title="社区发布会场地确认",
            content="发布会安排在周六上午，现场提供地图纸本和无障碍路线说明。",
            tags=(RELEASE_TAG,),
            created_at="2026-06-16T09:00:00+00:00",
        )

        run_cli(
            database,
            "export",
            "--tag",
            PROJECT_TAG,
            "--tag",
            RELEASE_TAG,
            "--format",
            "markdown",
            "--out",
            str(markdown_destination),
        )
        run_cli(
            database,
            "export",
            "--tag",
            PROJECT_TAG,
            "--tag",
            RELEASE_TAG,
            "--format",
            "json",
            "--out",
            str(json_destination),
        )

        markdown = markdown_destination.read_text(encoding="utf-8")
        if (
            f"## {matching['title']}" not in markdown
            or str(matching["content"]) not in markdown
            or str(project_only["title"]) in markdown
            or str(release_only["title"]) in markdown
        ):
            raise AssertionError(f"多标签 Markdown 样例内容与预期不符：{markdown!r}")

        records = json.loads(json_destination.read_text(encoding="utf-8"))
        if not isinstance(records, list) or len(records) != 1:
            raise AssertionError(f"多标签 JSON 样例应只有一条匹配记录：{records!r}")
        exported = records[0]
        if (
            exported["id"] != matching["id"]
            or exported["title"] != matching["title"]
            or exported["content"] != matching["content"]
            or set(exported["tags"]) != {PROJECT_TAG, RELEASE_TAG}
            or exported["source_url"] != SOURCE_URL
        ):
            raise AssertionError(f"JSON 样例未保留匹配记录的内容与元数据：{exported!r}")

    return markdown_destination, json_destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="导出文件目录（默认：examples/tagged_export/output）",
    )
    arguments = parser.parse_args()
    markdown_path, json_path = generate(arguments.output_dir.expanduser().resolve())
    print(f"已生成 Markdown 样例：{markdown_path}")
    print(f"已生成 JSON 样例：{json_path}")
    print("临时 SQLite 数据库已清理。")


if __name__ == "__main__":
    main()
