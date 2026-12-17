#!/usr/bin/env python3
"""通过真实 CLI 检查 Markdown 笔记预览、导入及跨进程搜索。"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERSISTENCE_TOKEN = "MarkdownSmokePersistence2026"
FALLBACK_TOKEN = "MarkdownSmokeFallback2026"


def run_cli(database: Path, *arguments: str, expected_exit: int = 0) -> list[dict[str, object]]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        "--json",
        *arguments,
    ]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["MEMORY_HUB_DB"] = str(database)
    environment["XDG_DATA_HOME"] = str(database.parent / "xdg-data")
    environment["HOME"] = str(database.parent / "home")
    display_command = shlex.join(command).replace(str(database.parent), "<临时目录>")
    display_command = display_command.replace(sys.executable, "python")
    print(f"$ {display_command}", flush=True)
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=30,
    )
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode != expected_exit:
        raise AssertionError(
            f"CLI 退出码应为 {expected_exit}，实际为 {result.returncode}：{display_command}"
        )
    report = json.loads(result.stdout)
    assert isinstance(report, list) and all(isinstance(item, dict) for item in report), report
    return report


def assert_file_results(
    results: list[dict[str, object]], expected: dict[str, bool], context: str
) -> None:
    by_name = {result["filename"]: result for result in results}
    assert len(results) == len(expected) and set(by_name) == set(expected), (context, results)
    for name, should_fail in expected.items():
        assert bool(by_name[name].get("error")) == should_fail, (context, by_name[name])


def note_count(database: Path) -> int:
    with sqlite3.connect(database) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM notes").fetchone()[0])


def assert_search(database: Path, query: str, title: str, body: str) -> None:
    results = run_cli(database, "search", query)
    assert len(results) == 1, f"搜索 {query!r} 应命中一条笔记：{results!r}"
    record = results[0]
    assert record["title"] == title and body in record["content"], record
    assert Path(record["source_file"]).name == record["source_file"], record


def main() -> int:
    chinese_title = "中文一级标题便笺"
    chinese_body = f"正文保留中文内容，跨进程持久化验证标记 {PERSISTENCE_TOKEN}。"
    fallback_file = "无标题中文笔记.md"
    fallback_body = f"没有一级标题时使用文件名作为标题，验证标记 {FALLBACK_TOKEN}。"

    with tempfile.TemporaryDirectory(prefix="memory-markdown-note-import-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memory.sqlite3"
        notes = temporary_path / "notes"
        notes.mkdir()
        (notes / "中文标题.md").write_text(
            f"# {chinese_title}\n\n{chinese_body}\n", encoding="utf-8"
        )
        nested = notes / "子目录"
        nested.mkdir()
        (nested / fallback_file).write_text(f"## 二级标题\n\n{fallback_body}\n", encoding="utf-8")
        (notes / "忽略.txt").write_text("不是 Markdown，不应导入。", encoding="utf-8")
        (notes / "无效 UTF-8.md").write_bytes(b"# invalid UTF-8\n\xff\xfe\n")
        empty_directory = temporary_path / "empty"
        empty_directory.mkdir()

        empty_preview = run_cli(
            database, "import-markdown", str(empty_directory), "--preview-only"
        )
        assert_file_results(empty_preview, {}, "空目录预览")
        if note_count(database) != 0:
            raise AssertionError("空目录预览不应写入任何笔记")

        preview = run_cli(
            database, "import-markdown", str(notes), "--preview-only", expected_exit=1
        )
        assert_file_results(
            preview,
            {"中文标题.md": False, fallback_file: False, "无效 UTF-8.md": True},
            "Markdown 预览",
        )
        if note_count(database) != 0:
            raise AssertionError("预览模式不应写入任何笔记")

        single_preview = run_cli(
            database, "import-markdown", str(notes / "中文标题.md"), "--preview-only"
        )
        assert single_preview[0]["title"] == chinese_title, single_preview
        assert chinese_body in single_preview[0]["content"], single_preview
        assert note_count(database) == 0, "单文件预览不应写入任何笔记"

        imported = run_cli(
            database, "import-markdown", str(notes), "--yes", expected_exit=1
        )
        assert_file_results(
            imported,
            {"中文标题.md": False, fallback_file: False, "无效 UTF-8.md": True},
            "Markdown 确认导入",
        )
        if note_count(database) != 2:
            raise AssertionError(f"应只导入两条有效笔记，实际为 {note_count(database)} 条")
        successful = [result for result in imported if not result.get("error")]
        assert len({result["id"] for result in successful}) == 2, imported
        assert all(isinstance(result["id"], int) and result["id"] > 0 for result in successful)
        assert all(result["source_file"] == result["filename"] for result in successful)
        assert all("id" not in result for result in imported if result.get("error"))

        assert_search(database, PERSISTENCE_TOKEN, chinese_title, chinese_body)
        assert_search(database, FALLBACK_TOKEN, fallback_file.removesuffix(".md"), fallback_body)

        single_database = temporary_path / "single.sqlite3"
        single_import = run_cli(
            single_database, "import-markdown", str(notes / "中文标题.md"), "--yes"
        )
        assert_file_results(single_import, {"中文标题.md": False}, "单文件导入")
        assert note_count(single_database) == 1
        assert_search(single_database, PERSISTENCE_TOKEN, chinese_title, chinese_body)

        print("冒烟通过：单文件、递归目录、中文标题、文件名回退、空目录、逐文件失败、"
              "预览零写入、确认导入编号及重启后正文查询。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
