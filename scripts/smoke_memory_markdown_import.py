#!/usr/bin/env python3
"""通过真实 CLI 验证 Markdown 记忆归档导入及原有记录保留。"""

from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_TITLE = "跨设备恢复测试记忆"
ARCHIVE_CONTENT = "Markdown 归档恢复标记 MemoryArchiveImport2026。\n正文保留第二行。"
ARCHIVE_TAGS = ("迁移测试", "归档")
ARCHIVE_SOURCE_URL = "https://example.test/memory-archive"
ARCHIVE_CREATED_AT = "2026-12-15T09:30:00+00:00"
EXISTING_TITLE = "目标库已有记忆"
EXISTING_CONTENT = "ExistingMemoryMustRemain2026。"


def run_cli(
    database: Path,
    *arguments: str,
    expected_exit: int = 0,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    print(f"exit: {result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode != expected_exit:
        raise RuntimeError(
            f"CLI 命令退出码应为 {expected_exit}，实际为 {result.returncode}："
            f"{shlex.join(command)}"
        )
    return result


def read_rows(database: Path) -> list[tuple[object, ...]]:
    with sqlite3.connect(database) as connection:
        return connection.execute(
            """SELECT id, title, content, created_at, source_url, source_file,
                      source_conversation_id, source_conversation_branch
               FROM notes ORDER BY id"""
        ).fetchall()


def read_tags(database: Path, memory_id: int) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT tags.name FROM tags
               JOIN note_tags ON note_tags.tag_id = tags.id
               WHERE note_tags.note_id = ? ORDER BY tags.name""",
            (memory_id,),
        ).fetchall()
    return tuple(str(row[0]) for row in rows)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-import-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        source_database = temporary_path / "source.sqlite3"
        target_database = temporary_path / "target.sqlite3"
        archive = temporary_path / "memory-export.md"
        empty_archive = temporary_path / "empty-export.md"

        run_cli(
            source_database,
            "add",
            ARCHIVE_CONTENT,
            "--title",
            ARCHIVE_TITLE,
            "--tag",
            ARCHIVE_TAGS[0],
            "--tag",
            ARCHIVE_TAGS[1],
            "--source-url",
            ARCHIVE_SOURCE_URL,
            "--created-at",
            ARCHIVE_CREATED_AT,
        )
        run_cli(source_database, "export", "--format", "markdown", "--out", str(archive))

        run_cli(
            target_database,
            "add",
            EXISTING_CONTENT,
            "--title",
            EXISTING_TITLE,
            "--tag",
            "已有标签",
            "--created-at",
            "2026-12-14T08:00:00+00:00",
        )
        before_import = read_rows(target_database)
        before_tags = read_tags(target_database, int(before_import[0][0]))

        imported = run_cli(target_database, "import-markdown-archive", str(archive))
        if "新增 1 条记忆" not in imported.stdout:
            raise AssertionError(f"导入结果未报告新增数量：{imported.stdout!r}")

        after_import = read_rows(target_database)
        if len(after_import) != 2:
            raise AssertionError(f"目标库应保留原记录并新增一条，实际共 {len(after_import)} 条")
        if after_import[0] != before_import[0]:
            raise AssertionError("导入不得更改目标数据库中原有记忆")
        if read_tags(target_database, int(after_import[0][0])) != before_tags:
            raise AssertionError("导入不得更改原有记忆的标签")

        restored = after_import[1]
        if restored[1] != ARCHIVE_TITLE or restored[2] != ARCHIVE_CONTENT:
            raise AssertionError("SQLite 中的导入标题或正文与归档不一致")
        if restored[3] != ARCHIVE_CREATED_AT or restored[4] != ARCHIVE_SOURCE_URL:
            raise AssertionError("SQLite 中的导入时间或来源与归档不一致")
        if read_tags(target_database, int(restored[0])) != tuple(sorted(ARCHIVE_TAGS)):
            raise AssertionError("SQLite 中的导入标签与归档不一致")

        empty_database = temporary_path / "empty.sqlite3"
        run_cli(empty_database, "export", "--format", "markdown", "--out", str(empty_archive))
        empty_import = run_cli(target_database, "import-markdown-archive", str(empty_archive))
        if "归档中没有可导入的有效记忆" not in empty_import.stdout:
            raise AssertionError(f"空归档缺少简体中文提示：{empty_import.stdout!r}")
        if len(read_rows(target_database)) != 2:
            raise AssertionError("导入空归档不应新增或更改记忆")

        print("冒烟通过：真实 CLI 导出并导入归档、SQLite 字段与标签核对、已有记录保留、空归档提示。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
