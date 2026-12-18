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
CHANGED_TOKEN = "MarkdownSmokeChanged2026"
INVALID_DATE_TOKEN = "MarkdownSmokeInvalidDate2026"
COMMAND_TAGS = ("命令标签", "导入批次")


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


def run_cli_text(database: Path, *arguments: str, expected_exit: int = 0) -> str:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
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
    return result.stdout


def assert_database_absent(database: Path) -> None:
    sidecars = (database, Path(f"{database}-wal"), Path(f"{database}-shm"))
    existing = [str(path) for path in sidecars if path.exists()]
    assert not existing, f"预览不应创建数据库或 SQLite sidecar：{existing}"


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


def assert_search(
    database: Path,
    query: str,
    title: str,
    body: str,
    *,
    source_file: str | None = None,
    occurrence_date: str | None = None,
) -> None:
    results = run_cli(database, "search", query)
    assert len(results) == 1, f"搜索 {query!r} 应命中一条笔记：{results!r}"
    record = results[0]
    assert record["title"] == title and body in record["content"], record
    if source_file is not None:
        assert record["source_file"] == source_file, record
    if occurrence_date is not None:
        assert record["occurrence_date"] == occurrence_date, record


def assert_tag_search(
    database: Path, tags: tuple[str, ...], expected_titles: set[str]
) -> None:
    arguments = ["search"]
    for tag in tags:
        arguments.extend(("--tag", tag))
    results = run_cli(database, *arguments)
    titles = {str(result["title"]) for result in results}
    assert titles == expected_titles, (tags, results)
    for result in results:
        result_tags = {str(tag) for tag in result.get("tags", [])}
        assert set(tags) <= result_tags, (tags, result)


def main() -> int:
    chinese_title = "中文一级标题便笺"
    chinese_body = f"正文保留中文内容，跨进程持久化验证标记 {PERSISTENCE_TOKEN}。"
    dated_file = "2025-04-13-中文标题.md"
    fallback_file = "无标题中文笔记.md"
    fallback_body = f"没有一级标题时使用文件名作为标题，验证标记 {FALLBACK_TOKEN}。"
    invalid_date_file = "2025-02-30-无效日期.md"
    invalid_date_body = f"无效日历日期仍作为普通 Markdown 导入，验证标记 {INVALID_DATE_TOKEN}。"

    with tempfile.TemporaryDirectory(prefix="memory-markdown-note-import-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memory.sqlite3"
        notes = temporary_path / "notes"
        notes.mkdir()
        dated_notes = notes / "2025" / "04"
        dated_notes.mkdir(parents=True)
        (dated_notes / dated_file).write_text(
            "---\n"
            "tags: [日记, 备份]\n"
            "---\n"
            f"# {chinese_title}\n\n{chinese_body}\n",
            encoding="utf-8",
        )
        nested = notes / "子目录"
        nested.mkdir()
        (nested / fallback_file).write_text(
            "---\n"
            "tags:\n"
            "  - 备份\n"
            "  - 回退\n"
            "---\n"
            f"## 二级标题\n\n{fallback_body}\n",
            encoding="utf-8",
        )
        (notes / "忽略.txt").write_text("不是 Markdown，不应导入。", encoding="utf-8")
        (notes / invalid_date_file).write_text(
            f"# 无效日期仍可导入\n\n{invalid_date_body}\n", encoding="utf-8"
        )
        (notes / "无效 UTF-8.md").write_bytes(b"# invalid UTF-8\n\xff\xfe\n")
        empty_directory = temporary_path / "empty"
        empty_directory.mkdir()

        empty_preview = run_cli(
            database, "import-markdown", str(empty_directory), "--preview-only"
        )
        assert_file_results(empty_preview, {}, "空目录预览")
        assert_database_absent(database)

        human_preview = run_cli_text(
            database, "import-markdown", str(notes), "--preview-only", expected_exit=1
        )
        assert dated_file in human_preview and invalid_date_file in human_preview
        assert "2025-04-13" in human_preview
        assert "无法识别日期，仍可按普通 Markdown 导入" in human_preview
        assert "无效 UTF-8.md" in human_preview
        assert_database_absent(database)

        preview = run_cli(
            database, "import-markdown", str(notes), "--preview-only", expected_exit=1
        )
        assert_file_results(
            preview,
            {
                dated_file: False,
                fallback_file: False,
                invalid_date_file: False,
                "无效 UTF-8.md": True,
            },
            "Markdown 预览",
        )
        preview_by_name = {result["filename"]: result for result in preview}
        dated_preview = preview_by_name[dated_file]
        assert dated_preview["occurrence_date"] == "2025-04-13", dated_preview
        assert dated_preview["importable"] is True and dated_preview.get("warning") is None
        assert dated_preview["title"] == chinese_title, dated_preview
        assert chinese_body in dated_preview["content"], dated_preview
        assert "tags:" not in dated_preview["content"] and "---" not in dated_preview["content"]
        dated_result = preview_by_name[dated_file]
        assert dated_result["source_file"] == f"2025/04/{dated_file}", dated_result
        fallback_preview = preview_by_name[fallback_file]
        assert fallback_preview["occurrence_date"] is None, fallback_preview
        assert fallback_preview["importable"] is False, fallback_preview
        assert fallback_preview["warning"] == "无法识别日期", fallback_preview
        assert fallback_preview["title"] == fallback_file.removesuffix(".md"), fallback_preview
        assert fallback_body in fallback_preview["content"], fallback_preview
        assert "tags:" not in fallback_preview["content"] and "---" not in fallback_preview["content"]
        invalid_date_preview = preview_by_name[invalid_date_file]
        assert invalid_date_preview["occurrence_date"] is None, invalid_date_preview
        assert invalid_date_preview["importable"] is False, invalid_date_preview
        assert invalid_date_preview["warning"] == "无法识别日期", invalid_date_preview
        assert invalid_date_body in invalid_date_preview["content"], invalid_date_preview
        assert_database_absent(database)

        single_preview = run_cli(
            database, "import-markdown", str(dated_notes / dated_file), "--preview-only"
        )
        assert single_preview[0]["title"] == chinese_title, single_preview
        assert chinese_body in single_preview[0]["content"], single_preview
        assert single_preview[0]["occurrence_date"] == "2025-04-13", single_preview
        assert_database_absent(database)

        structured_database = temporary_path / "structured.sqlite3"
        structured_import = run_cli(
            structured_database,
            "import-markdown",
            str(notes),
            "--yes",
            "--tag",
            COMMAND_TAGS[0],
            "--tag",
            COMMAND_TAGS[1],
            expected_exit=1,
        )
        assert_file_results(
            structured_import,
            {
                dated_file: False,
                fallback_file: False,
                invalid_date_file: False,
                "无效 UTF-8.md": True,
            },
            "结构化 Markdown 确认导入",
        )
        structured_successful = [
            result for result in structured_import if not result.get("error")
        ]
        assert len({result["id"] for result in structured_successful}) == 3, structured_import
        assert all(
            isinstance(result["id"], int) and result["id"] > 0
            for result in structured_successful
        ), structured_import
        assert all(result.get("status") == "added" for result in structured_successful), (
            structured_import
        )
        structured_by_name = {
            result["filename"]: result for result in structured_successful
        }
        assert structured_by_name[dated_file]["source_file"] == f"2025/04/{dated_file}"
        assert structured_by_name[dated_file]["occurrence_date"] == "2025-04-13"
        assert set(structured_by_name[dated_file]["tags"]) == {
            "日记",
            "备份",
            *COMMAND_TAGS,
        }
        assert structured_by_name[fallback_file]["source_file"] == f"子目录/{fallback_file}"
        assert structured_by_name[fallback_file]["occurrence_date"] is None
        assert set(structured_by_name[fallback_file]["tags"]) == {
            "备份",
            "回退",
            *COMMAND_TAGS,
        }
        assert structured_by_name[invalid_date_file]["source_file"] == invalid_date_file
        assert structured_by_name[invalid_date_file]["occurrence_date"] is None
        assert structured_by_name[invalid_date_file]["warning"] == "无法识别日期"
        assert all("id" not in result for result in structured_import if result.get("error"))

        import_output = run_cli_text(
            database,
            "import-markdown",
            str(notes),
            "--yes",
            "--tag",
            COMMAND_TAGS[0],
            "--tag",
            COMMAND_TAGS[1],
            expected_exit=1,
        )
        assert "成功 3 个" in import_output and "失败 1 个" in import_output
        assert dated_file in import_output and fallback_file in import_output
        assert invalid_date_file in import_output and "无效 UTF-8.md" in import_output
        if note_count(database) != 3:
            raise AssertionError(f"应只导入三条有效笔记，实际为 {note_count(database)} 条")

        assert_search(
            database,
            PERSISTENCE_TOKEN,
            chinese_title,
            chinese_body,
            source_file=f"2025/04/{dated_file}",
            occurrence_date="2025-04-13",
        )
        assert_search(
            database,
            FALLBACK_TOKEN,
            fallback_file.removesuffix(".md"),
            fallback_body,
            source_file=f"子目录/{fallback_file}",
        )
        assert_search(
            database,
            INVALID_DATE_TOKEN,
            "无效日期仍可导入",
            invalid_date_body,
            source_file=invalid_date_file,
        )
        assert_tag_search(database, ("日记", COMMAND_TAGS[0]), {chinese_title})

        single_database = temporary_path / "single.sqlite3"
        single_import = run_cli(
            single_database,
            "import-markdown",
            str(dated_notes / dated_file),
            "--yes",
            "--tag",
            COMMAND_TAGS[0],
            "--tag",
            COMMAND_TAGS[1],
        )
        assert_file_results(single_import, {dated_file: False}, "单文件导入")
        assert note_count(single_database) == 1
        assert single_import[0]["source_file"] == dated_file, single_import
        assert single_import[0]["occurrence_date"] == "2025-04-13", single_import
        assert_search(
            single_database,
            PERSISTENCE_TOKEN,
            chinese_title,
            chinese_body,
            source_file=dated_file,
        )

        repeated_output = run_cli_text(
            database,
            "import-markdown",
            str(notes),
            "--yes",
            "--tag",
            COMMAND_TAGS[0],
            "--tag",
            COMMAND_TAGS[1],
            expected_exit=1,
        )
        assert "成功 0 个，跳过 3 个，失败 1 个" in repeated_output
        assert "已跳过" in repeated_output
        assert note_count(database) == 3, "未变化的 Markdown 重复导入不应新增笔记"

        changed_body = f"内容发生变化，验证标记 {CHANGED_TOKEN}。"
        (dated_notes / dated_file).write_text(
            "---\n"
            "tags: [日记, 备份]\n"
            "---\n"
            f"# {chinese_title}\n\n{changed_body}\n",
            encoding="utf-8",
        )
        changed_output = run_cli_text(
            database,
            "import-markdown",
            str(notes),
            "--yes",
            "--tag",
            COMMAND_TAGS[0],
            "--tag",
            COMMAND_TAGS[1],
            expected_exit=1,
        )
        assert "来源冲突" in changed_output and "已保留原记忆" in changed_output
        assert "成功 1 个，跳过 2 个，失败 1 个" in changed_output
        assert note_count(database) == 4, "来源冲突应新增版本但保留原记忆"
        assert_search(
            database,
            PERSISTENCE_TOKEN,
            chinese_title,
            chinese_body,
            source_file=f"2025/04/{dated_file}",
            occurrence_date="2025-04-13",
        )
        assert_search(
            database,
            CHANGED_TOKEN,
            chinese_title,
            changed_body,
            source_file=f"2025/04/{dated_file}",
            occurrence_date="2025-04-13",
        )

        print(
            "冒烟通过：单文件、递归目录、中文标题、front matter 标签、日期元数据、"
            "文件名回退、空目录、逐文件失败、预览零写入、标签查询、幂等导入、"
            "来源冲突后保留原记录及重启后正文查询。"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
