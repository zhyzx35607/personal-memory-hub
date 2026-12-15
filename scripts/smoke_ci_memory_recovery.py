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
    title = "中文记忆恢复检查"
    content = "恢复烟测：重新打开数据库后，中文正文仍应完整。\n第二行记录导出验证结果。"
    tag = "恢复验证"
    excluded_title = "不应导出的记忆"
    with tempfile.TemporaryDirectory(
        prefix="memory-hub-ci-recovery-", dir=os.environ.get("TMPDIR")
    ) as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        markdown_path = Path(temporary_directory) / "恢复记忆.md"
        added = json.loads(
            run_cli(database, "add", content, "--title", title, "--tag", tag, "--json")
        )
        if not isinstance(added, dict) or not isinstance(added.get("id"), int) or added["id"] < 1:
            raise AssertionError(f"写入命令未返回有效记忆编号：{added!r}")
        if not database.is_file() or database.stat().st_size == 0:
            raise AssertionError("写入命令未创建有效的临时数据库")
        run_cli(
            database, "add", "恢复烟测：此记录的标签不匹配。",
            "--title", excluded_title, "--tag", "其他", "--json",
        )
        filters = ("恢复烟测", "--tag", tag)
        matches = json.loads(run_cli(database, "search", *filters, "--json"))
        if (
            not isinstance(matches, list)
            or len(matches) != 1
            or not isinstance(matches[0], dict)
            or matches[0].get("id") != added["id"]
        ):
            raise AssertionError(f"重新打开数据库后，筛选查询应只命中目标记忆：{matches!r}")
        for record in (added, matches[0]):
            for field, expected in {"title": title, "content": content, "tags": [tag]}.items():
                if record.get(field) != expected:
                    raise AssertionError(f"写入或查询返回的{field}不匹配：{record!r}")
        run_cli(
            database, "export", *filters, "--format", "markdown", "--out", str(markdown_path)
        )
        if not markdown_path.is_file() or markdown_path.stat().st_size == 0:
            raise AssertionError("导出命令未创建有效的 Markdown 文件")
        markdown = markdown_path.read_text(encoding="utf-8")
        for expected in (f"## {title}", content, tag, f"- **ID:** {added['id']}"):
            if expected not in markdown:
                raise AssertionError(f"Markdown 导出缺少预期内容：{expected!r}")
        if excluded_title in markdown or markdown.count("\n## ") != 1:
            raise AssertionError("Markdown 导出应只包含筛选命中的目标记忆")
    print("已通过真实安装态 CLI 验证中文记忆写入、持久化查询和 Markdown 文件导出。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
