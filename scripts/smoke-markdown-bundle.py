#!/usr/bin/env python3
"""通过真实 CLI 搜索并导出本地演示库中的 Markdown 知识包。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DATABASE = ROOT / "examples" / "demo.sqlite3"
SMOKE_DIR = ROOT / ".smoke" / "markdown-bundle"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def main() -> int:
    if not SOURCE_DATABASE.is_file():
        raise FileNotFoundError(f"找不到本地演示记忆库：{SOURCE_DATABASE}")

    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    database = SMOKE_DIR / "demo-copy.sqlite3"
    destination = SMOKE_DIR / "selected-memories.md"
    shutil.copy2(SOURCE_DATABASE, database)

    search = run_cli(database, "search", "profile", "--json")
    if search.returncode:
        raise RuntimeError(f"CLI 搜索失败：{search.stderr.strip()}")
    results = json.loads(search.stdout)
    selected = [record for record in results if record.get("source_url") and record.get("tags")][:2]
    if len(selected) != 2:
        raise AssertionError("本地演示库应能通过搜索找到两条带标签和原始链接的记忆")
    selected_ids = [int(record["id"]) for record in selected]

    export_arguments = ["export-markdown", *(str(memory_id) for memory_id in selected_ids)]
    export_arguments.extend(("--out", str(destination)))
    expected_notes: list[str] = []
    for position, memory_id in enumerate(selected_ids, start=1):
        note = f"冒烟验证备注 {position}：保留这条记忆的迁移说明。"
        expected_notes.append(note)
        export_arguments.extend(("--note", f"{memory_id}={note}"))

    exported = run_cli(database, *export_arguments)
    if exported.returncode:
        raise RuntimeError(f"CLI 导出失败：{exported.stderr.strip()}")
    if not destination.is_file():
        raise AssertionError("CLI 未生成 Markdown 文件")

    markdown = destination.read_text(encoding="utf-8")
    expected_values = ["# 个人记忆知识包", *expected_notes]
    for record in selected:
        expected_values.extend((record["title"], record["source_url"], record["content"]))
        expected_values.extend(record["tags"])
    missing = [value for value in expected_values if value not in markdown]
    if missing:
        raise AssertionError(f"导出的 Markdown 缺少内容：{missing!r}")

    print(f"通过 CLI 搜索并选择 {len(selected)} 条本地记忆。")
    print(f"已生成并检查 Markdown 文件：{destination.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
