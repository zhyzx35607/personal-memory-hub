#!/usr/bin/env python3
"""通过已安装的真实 CLI 验证中文记忆写入、持久化查询和 Markdown 导出。"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


def run_cli(database: Path, *arguments: str) -> str:
    console = Path(sys.executable).with_name(
        "memory-hub.exe" if os.name == "nt" else "memory-hub"
    )
    entrypoint = [str(console)] if console.is_file() else [sys.executable, "-m", "memory_hub"]
    command = [*entrypoint, "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment["PYTHONNOUSERSITE"] = "1"
    environment["PYTHONUTF8"] = "1"
    print(f"运行命令：{shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=database.parent,
        env=environment,
        encoding="utf-8",
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败，退出码为 {result.returncode}：{shlex.join(command)}\n"
            f"标准输出：{result.stdout}\n标准错误：{result.stderr}"
        )
    return result.stdout


def main() -> int:
    query = "恢复烟测"
    title = "中文记忆恢复检查"
    content = "恢复烟测：重新打开数据库后，中文正文仍应完整。\n第二行记录导出验证结果。"
    tag = "恢复验证"
    records = (
        (title, content, tag),
        ("标签不符的记忆", "恢复烟测：此记录的标签不匹配。", "其他"),
        ("关键词不符的记忆", "这条记录只匹配标签，不应命中关键词筛选。", tag),
    )
    with tempfile.TemporaryDirectory(
        prefix="memory-hub-ci-recovery-", dir=os.environ.get("TMPDIR")
    ) as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        markdown_path = Path(temporary_directory) / "恢复记忆.md"
        added_records = []
        for record_title, record_content, record_tag in records:
            added = json.loads(
                run_cli(
                    database, "add", record_content,
                    "--title", record_title, "--tag", record_tag, "--json",
                )
            )
            if not isinstance(added, dict) or type(added.get("id")) is not int or added["id"] < 1:
                raise AssertionError(f"写入命令未返回有效记忆编号：{added!r}")
            expected_fields = {
                "title": record_title, "content": record_content, "tags": [record_tag],
            }
            for field, expected in expected_fields.items():
                if added.get(field) != expected:
                    raise AssertionError(f"写入返回的{field}不匹配：{added!r}")
            added_records.append(added)
        if len({record["id"] for record in added_records}) != len(records):
            raise AssertionError("每次写入必须返回不同的记忆编号")
        if not database.is_file() or database.stat().st_size == 0:
            raise AssertionError("写入命令未创建有效的临时数据库")
        added = added_records[0]
        filters = (query, "--tag", tag)
        matches = json.loads(run_cli(database, "search", *filters, "--json"))
        if (
            not isinstance(matches, list)
            or len(matches) != 1
            or not isinstance(matches[0], dict)
            or matches[0].get("id") != added["id"]
        ):
            raise AssertionError(f"重新打开数据库后，筛选查询应只命中目标记忆：{matches!r}")
        for field, expected in {"title": title, "content": content, "tags": [tag]}.items():
            if matches[0].get(field) != expected:
                raise AssertionError(f"查询返回的{field}不匹配：{matches[0]!r}")
        run_cli(
            database, "export", *filters, "--format", "markdown", "--out", str(markdown_path)
        )
        if not markdown_path.is_file() or markdown_path.stat().st_size == 0:
            raise AssertionError("导出命令未创建有效的 Markdown 文件")
        markdown = markdown_path.read_text(encoding="utf-8")
        markdown_lines = markdown.splitlines()
        for expected in (f"## {title}", f"- **Tags:** {tag}", f"- **ID:** {added['id']}"):
            if expected not in markdown_lines:
                raise AssertionError(f"Markdown 导出缺少预期内容：{expected!r}")
        if content not in markdown:
            raise AssertionError("Markdown 导出未完整保留中文正文和换行")
        if any(
            excluded_title in markdown or excluded_content in markdown
            for excluded_title, excluded_content, _excluded_tag in records[1:]
        ) or sum(line.startswith("## ") for line in markdown_lines) != 1:
            raise AssertionError("Markdown 导出应只包含筛选命中的目标记忆")
    print("已通过真实安装态 CLI 验证中文记忆写入、持久化查询和 Markdown 文件导出。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
