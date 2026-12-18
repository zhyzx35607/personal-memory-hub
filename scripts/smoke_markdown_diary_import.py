#!/usr/bin/env python3
"""通过真实 CLI 冒烟验证 Markdown 日记预览、导入及来源冲突处理。"""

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


def run_cli(
    database: Path,
    *arguments: str,
    json_output: bool = True,
    expected_exit: int = 0,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database)]
    if json_output:
        command.append("--json")
    command.extend(arguments)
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
    return result


def run_json(database: Path, *arguments: str) -> object:
    result = run_cli(database, *arguments)
    return json.loads(result.stdout)


def assert_database_absent(database: Path) -> None:
    sidecars = (database, Path(f"{database}-wal"), Path(f"{database}-shm"))
    existing = [str(path) for path in sidecars if path.exists()]
    assert not existing, f"预览不应创建数据库或 SQLite sidecar：{existing}"


def source_snapshot(source: Path) -> dict[str, bytes]:
    return {
        path.relative_to(source).as_posix(): path.read_bytes()
        for path in sorted(source.rglob("*.md"))
    }


def note_count(database: Path) -> int:
    with sqlite3.connect(database) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM notes").fetchone()[0])


def assert_search(
    database: Path,
    query: str,
    *,
    title: str,
    body: str,
    source_file: str,
    occurrence_date: str | None,
) -> None:
    results = run_json(database, "search", query)
    assert isinstance(results, list) and len(results) == 1, (query, results)
    record = results[0]
    assert record["title"] == title, record
    assert body in record["content"], record
    assert record["source_file"] == source_file, record
    assert record["occurrence_date"] == occurrence_date, record


def main() -> int:
    primary_source = "DiaryPrimaryBodyMarker2026"
    secondary_source = "DiarySecondaryBodyMarker2026"
    undated_source = "DiaryUndatedBodyMarker2026"
    changed_source = "DiaryChangedBodyMarker2026"
    primary_title = "恢复演练记录"
    secondary_title = "周末观察"
    undated_title = "临时随笔"
    changed_title = "恢复演练记录更新"
    primary_file = "2026/12/2026-12-18-恢复演练.md"
    secondary_file = "2025/04/2025-04-13-周末观察.md"
    undated_file = "草稿/临时随笔.md"

    with tempfile.TemporaryDirectory(prefix="memory-markdown-diary-import-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memory.sqlite3"
        source = temporary_path / "diary"
        primary_path = source / primary_file
        secondary_path = source / secondary_file
        undated_path = source / undated_file
        for path in (primary_path, secondary_path, undated_path):
            path.parent.mkdir(parents=True, exist_ok=True)
        primary_path.write_text(
            f"# {primary_title}\n\n日记正文标记 {primary_source}。\n", encoding="utf-8"
        )
        secondary_path.write_text(
            f"# {secondary_title}\n\n日记正文标记 {secondary_source}。\n", encoding="utf-8"
        )
        undated_path.write_text(
            f"# {undated_title}\n\n日记正文标记 {undated_source}。\n", encoding="utf-8"
        )
        original_bytes = source_snapshot(source)

        previews = run_json(database, "import-markdown", str(source), "--preview-only")
        assert isinstance(previews, list) and len(previews) == 3, previews
        previews_by_source = {item["source_file"]: item for item in previews}
        expected_previews = {
            primary_file: (primary_title, "2026-12-18", primary_source),
            secondary_file: (secondary_title, "2025-04-13", secondary_source),
            undated_file: (undated_title, None, undated_source),
        }
        assert set(previews_by_source) == set(expected_previews), previews
        for source_file, (title, occurrence_date, body_marker) in expected_previews.items():
            preview = previews_by_source[source_file]
            assert preview["title"] == title, preview
            assert preview["occurrence_date"] == occurrence_date, preview
            assert body_marker in preview["content"], preview
        assert previews_by_source[undated_file]["warning"] == "无法识别日期"
        assert source_snapshot(source) == original_bytes
        assert_database_absent(database)

        human_preview = run_cli(
            database,
            "import-markdown",
            str(source),
            "--preview-only",
            json_output=False,
        )
        assert "无法识别日期，仍可按普通 Markdown 导入" in human_preview.stdout
        assert f"文件：{undated_file}" in human_preview.stdout
        assert source_snapshot(source) == original_bytes
        assert_database_absent(database)

        first_import = run_cli(
            database, "import-markdown", str(source), "--yes", json_output=False
        )
        assert "导入结果：成功 3 个，跳过 0 个，失败 0 个。" in first_import.stdout
        assert note_count(database) == 3
        assert source_snapshot(source) == original_bytes
        assert_search(
            database,
            primary_source,
            title=primary_title,
            body=primary_source,
            source_file=primary_file,
            occurrence_date="2026-12-18",
        )
        assert_search(
            database,
            secondary_source,
            title=secondary_title,
            body=secondary_source,
            source_file=secondary_file,
            occurrence_date="2025-04-13",
        )
        assert_search(
            database,
            undated_source,
            title=undated_title,
            body=undated_source,
            source_file=undated_file,
            occurrence_date=None,
        )

        repeated = run_json(database, "import-markdown", str(source), "--yes")
        assert isinstance(repeated, list) and len(repeated) == 3, repeated
        assert all(item.get("status") == "skipped" for item in repeated), repeated
        assert note_count(database) == 3
        assert source_snapshot(source) == original_bytes

        primary_path.write_text(
            f"# {changed_title}\n\n日记正文标记 {changed_source}。\n", encoding="utf-8"
        )
        changed_bytes = source_snapshot(source)
        changed_import = run_cli(
            database, "import-markdown", str(source), "--yes", json_output=False
        )
        assert "来源冲突，内容已变化；已保留原记忆" in changed_import.stdout
        assert "另存为记忆 #" in changed_import.stdout
        assert note_count(database) == 4
        assert source_snapshot(source) == changed_bytes
        assert_search(
            database,
            primary_source,
            title=primary_title,
            body=primary_source,
            source_file=primary_file,
            occurrence_date="2026-12-18",
        )
        assert_search(
            database,
            changed_source,
            title=changed_title,
            body=changed_source,
            source_file=primary_file,
            occurrence_date="2026-12-18",
        )

        with sqlite3.connect(database) as connection:
            same_source_rows = connection.execute(
                "SELECT title, content FROM notes WHERE source_file = ? ORDER BY id",
                (primary_file,),
            ).fetchall()
        assert len(same_source_rows) == 2, same_source_rows
        assert [row[0] for row in same_source_rows] == [primary_title, changed_title]

        print(
            "冒烟通过：Markdown 日记只读预览、日期/标题/正文/相对来源、"
            "未注明日期中文提示、重复导入跳过、变更来源保留旧记录且不改写源文件。"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
