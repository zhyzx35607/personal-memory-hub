#!/usr/bin/env python3
"""通过真实 CLI 验证 Markdown 备份恢复及重复导入跳过。"""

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
TITLE = "Markdown 备份恢复验证"
CONTENT = "RestoreMarkdownSmoke2026：恢复正文第一行。\n第二行也应保留。"
CREATED_AT = "2026-12-18T09:30:00+00:00"
SOURCE_METADATA = {
    "source_url": "https://example.test/markdown-restore",
    "source_file": "meeting-notes/restore-check.md",
    "source_conversation_id": "conversation-restore-smoke-2026",
    "source_conversation_branch": "branch-restore-smoke-2026",
}
TAGS = ("恢复测试", "Markdown")


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command, cwd=ROOT, env=environment, text=True, capture_output=True, check=False
    )
    print(f"exit: {result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"CLI 命令失败：{shlex.join(command)}")
    return result


def parse_json(output: str, context: str) -> dict[str, object]:
    try:
        value = json.loads(output)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{context}未输出有效 JSON：{output!r}") from error
    if not isinstance(value, dict):
        raise AssertionError(f"{context}响应格式无效：{value!r}")
    return value


def assert_counts(result: dict[str, object], added: int, skipped: int, context: str) -> None:
    actual = {key: result.get(key) for key in ("added", "skipped")}
    expected = {"added": added, "skipped": skipped}
    if actual != expected:
        raise AssertionError(f"{context}数量不匹配：应为 {expected!r}，实际为 {actual!r}")


def read_restored_record(database: Path) -> tuple[tuple[object, ...], tuple[str, ...]]:
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT id, title, content, created_at, source_url, source_file,
                      source_conversation_id, source_conversation_branch
               FROM notes ORDER BY id"""
        ).fetchall()
        if len(rows) != 1:
            raise AssertionError(f"目标库应只有一条已恢复记忆，实际有 {len(rows)} 条")
        tags = connection.execute(
            """SELECT tags.name FROM tags
               JOIN note_tags ON note_tags.tag_id = tags.id
               WHERE note_tags.note_id = ? ORDER BY tags.name""",
            (rows[0][0],),
        ).fetchall()
    return rows[0], tuple(str(row[0]) for row in tags)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-restore-") as directory:
        temporary_path = Path(directory)
        source_database = temporary_path / "source.sqlite3"
        target_database = temporary_path / "target.sqlite3"
        backup = temporary_path / "memory-backup.md"

        added = parse_json(
            run_cli(
                source_database,
                "add",
                CONTENT,
                "--title",
                TITLE,
                "--created-at",
                CREATED_AT,
                "--source-url",
                SOURCE_METADATA["source_url"],
                *(argument for tag in TAGS for argument in ("--tag", tag)),
                "--json",
            ).stdout,
            "源记忆创建",
        )
        note_id = added.get("id")
        if not isinstance(note_id, int):
            raise AssertionError(f"源记忆未返回有效编号：{added!r}")

        with sqlite3.connect(source_database) as connection:
            connection.execute(
                """UPDATE notes SET source_file = ?, source_conversation_id = ?,
                   source_conversation_branch = ? WHERE id = ?""",
                (
                    SOURCE_METADATA["source_file"],
                    SOURCE_METADATA["source_conversation_id"],
                    SOURCE_METADATA["source_conversation_branch"],
                    note_id,
                ),
            )

        run_cli(source_database, "export", "--format", "markdown", "--out", str(backup))
        markdown = backup.read_text(encoding="utf-8")
        if not markdown.startswith("# Memory Export\n"):
            raise AssertionError("CLI 未生成有效的 Markdown 记忆备份")

        first_import = parse_json(
            run_cli(target_database, "import-markdown-archive", str(backup), "--json").stdout,
            "首次恢复",
        )
        assert_counts(first_import, added=1, skipped=0, context="首次恢复")

        repeated_import = parse_json(
            run_cli(target_database, "import-markdown-archive", str(backup), "--json").stdout,
            "重复恢复",
        )
        assert_counts(repeated_import, added=0, skipped=1, context="重复恢复")

        record, tags = read_restored_record(target_database)
        expected = (
            TITLE,
            CONTENT,
            CREATED_AT,
            SOURCE_METADATA["source_url"],
            SOURCE_METADATA["source_file"],
            SOURCE_METADATA["source_conversation_id"],
            SOURCE_METADATA["source_conversation_branch"],
        )
        if record[1:] != expected:
            raise AssertionError(f"恢复后的记忆内容或来源元数据不匹配：{record[1:]!r}")
        if tags != tuple(sorted(tag.casefold() for tag in TAGS)):
            raise AssertionError(f"恢复后的标签不匹配：{tags!r}")

        print("Markdown 恢复冒烟通过：导出、首次新增、重复跳过、正文及来源元数据均已核对。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
