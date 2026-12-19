#!/usr/bin/env python3
"""通过真实 CLI 在同一临时库验证 Markdown 与历史版本恢复。"""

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
INCORRECT_CONTENT = "RestoreMarkdownSmoke2026：误改后的临时正文。"
CREATED_AT = "2026-12-18T09:30:00+00:00"
SOURCE_URL = "https://example.test/markdown-restore"
TAGS = ("恢复测试", "Markdown")


def run_cli(
    database: Path,
    *arguments: str,
    stdin: str | None = None,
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
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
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


def read_history(database: Path, note_id: int) -> list[dict[str, object]]:
    payload = json.loads(run_cli(database, "history", str(note_id), "--json").stdout)
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise AssertionError("历史查询未返回有效版本列表")
    return payload


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-restore-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memory.sqlite3"
        backup = temporary_path / "memory-backup.md"

        added = parse_json(
            run_cli(
                database,
                "add",
                CONTENT,
                "--title",
                TITLE,
                "--created-at",
                CREATED_AT,
                "--source-url",
                SOURCE_URL,
                *(argument for tag in TAGS for argument in ("--tag", tag)),
                "--json",
            ).stdout,
            "源记忆创建",
        )
        note_id = added.get("id")
        if not isinstance(note_id, int):
            raise AssertionError(f"源记忆未返回有效编号：{added!r}")

        run_cli(database, "export", "--format", "markdown", "--out", str(backup))
        markdown = backup.read_text(encoding="utf-8")
        if not markdown.startswith("# Memory Export\n"):
            raise AssertionError("CLI 未生成有效的 Markdown 记忆备份")

        deletion = parse_json(run_cli(database, "delete", str(note_id), "--json").stdout, "源记忆删除")
        if deletion.get("deleted") is not True or deletion.get("id") != note_id:
            raise AssertionError("无法在导回前通过 CLI 删除临时记忆")

        first_import = parse_json(
            run_cli(database, "import-markdown-archive", str(backup), "--json").stdout,
            "首次恢复",
        )
        assert_counts(first_import, added=1, skipped=0, context="首次恢复")
        imported_records = first_import.get("records")
        if (
            not isinstance(imported_records, list)
            or len(imported_records) != 1
            or not isinstance(imported_records[0], dict)
            or not isinstance(imported_records[0].get("id"), int)
        ):
            raise AssertionError("Markdown 导回结果缺少记忆编号")
        imported_id = int(imported_records[0]["id"])

        repeated_import = parse_json(
            run_cli(database, "import-markdown-archive", str(backup), "--json").stdout,
            "重复恢复",
        )
        assert_counts(repeated_import, added=0, skipped=1, context="重复恢复")

        record, tags = read_restored_record(database)
        expected = (
            TITLE,
            CONTENT,
            CREATED_AT,
            SOURCE_URL,
            None,
            None,
            None,
        )
        if record[1:] != expected:
            raise AssertionError(f"恢复后的记忆内容或来源元数据不匹配：{record[1:]!r}")
        if tags != tuple(sorted(tag.casefold() for tag in TAGS)):
            raise AssertionError(f"恢复后的标签不匹配：{tags!r}")

        history_before_correction = read_history(database, imported_id)
        if len(history_before_correction) != 1 or history_before_correction[0].get("content") != CONTENT:
            raise AssertionError("导回后没有保留原始正文历史")

        correction = run_cli(
            database,
            "correct",
            "--id",
            str(imported_id),
            stdin=f"{INCORRECT_CONTENT}\n是\n",
        )
        if "更正已保存。" not in correction.stdout:
            raise AssertionError("真实 CLI 未确认更正已保存")
        corrected_history = read_history(database, imported_id)
        if len(corrected_history) != 2 or [item.get("content") for item in corrected_history] != [
            CONTENT,
            INCORRECT_CONTENT,
        ]:
            raise AssertionError("更正后未保留原始版本和误改版本")
        first_version_id = int(corrected_history[0]["id"])
        current_version_id = int(corrected_history[1]["id"])

        restored = run_cli(
            database,
            "restore-version",
            "--id",
            str(current_version_id),
            "--version",
            str(first_version_id),
            stdin="是\n",
        )
        if "恢复已保存。" not in restored.stdout:
            raise AssertionError("真实 CLI 未确认指定历史版本恢复成功")

        restored_history = read_history(database, imported_id)
        if [item.get("content") for item in restored_history] != [
            CONTENT,
            INCORRECT_CONTENT,
            CONTENT,
        ]:
            raise AssertionError("恢复操作未保留原历史并追加恢复版本")
        if [item.get("supersedes_id") for item in restored_history] != [
            None,
            first_version_id,
            current_version_id,
        ]:
            raise AssertionError("恢复版本未按原更正链追加")
        if [item.get("is_current") for item in restored_history] != [False, False, True]:
            raise AssertionError("恢复后当前版本标记异常")
        if any(item.get("source_url") != SOURCE_URL for item in restored_history):
            raise AssertionError("历史版本未保留 Markdown 中的来源网址")

        search = json.loads(run_cli(database, "search", "RestoreMarkdownSmoke2026", "--json").stdout)
        if (
            not isinstance(search, list)
            or len(search) != 1
            or search[0].get("content") != CONTENT
            or search[0].get("source_url") != SOURCE_URL
            or search[0].get("id") != restored_history[-1].get("id")
        ):
            raise AssertionError("恢复后查询没有返回带有原来源的恢复正文")
        stale_search = json.loads(run_cli(database, "search", "误改后的临时正文", "--json").stdout)
        if stale_search != []:
            raise AssertionError("普通查询仍返回已被恢复取代的误改正文")

        print("同一临时 SQLite 库验收通过：写入、导出、删除后导回、指定历史恢复、正文/来源/查询/三版历史均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
