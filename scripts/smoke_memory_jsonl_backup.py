#!/usr/bin/env python3
"""通过真实 CLI 验证 JSONL 备份、重复跳过和格式错误统计。"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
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
    if result.returncode:
        raise RuntimeError(f"CLI 命令失败：{shlex.join(command)}")
    return result


def parse_json(output: str, context: str) -> object:
    try:
        return json.loads(output)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{context}未输出有效 JSON：{output!r}") from error


def add_record(database: Path, record: dict[str, object]) -> None:
    arguments = [
        "add",
        str(record["content"]),
        "--title",
        str(record["title"]),
        "--created-at",
        str(record["created_at"]),
        "--json",
    ]
    for tag in record["tags"]:
        arguments.extend(("--tag", str(tag)))
    result = run_cli(database, *arguments)
    added = parse_json(result.stdout, "add")
    if not isinstance(added, dict) or not isinstance(added.get("id"), int):
        raise AssertionError(f"add 未返回带编号的记忆：{added!r}")


def assert_counts(value: object, expected: dict[str, int], context: str) -> None:
    if not isinstance(value, dict):
        raise AssertionError(f"{context}统计格式无效：{value!r}")
    for key, count in expected.items():
        if value.get(key) != count:
            raise AssertionError(
                f"{context}{key}应为 {count}，实际为 {value.get(key)!r}"
            )


def main() -> int:
    duplicate_record: dict[str, object] = {
        "content": "JSONL smoke duplicate baseline record.",
        "title": "JSONL smoke duplicate baseline",
        "created_at": "2026-01-02T03:04:05+00:00",
        "tags": ("smoke-jsonl",),
    }
    restored_record: dict[str, object] = {
        "content": "JSONL restore proof unique token confirms imported content.",
        "title": "JSONL smoke restored record",
        "created_at": "2026-01-03T04:05:06+00:00",
        "tags": ("smoke-jsonl", "restored"),
    }

    with tempfile.TemporaryDirectory(prefix="memory-jsonl-backup-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        source_database = temporary_path / "source.sqlite3"
        target_database = temporary_path / "target.sqlite3"
        backup_path = temporary_path / "backup.jsonl"

        add_record(source_database, duplicate_record)
        add_record(source_database, restored_record)
        add_record(target_database, duplicate_record)

        export_result = run_cli(
            source_database,
            "backup",
            "export",
            "--format",
            "jsonl",
            "--out",
            str(backup_path),
            "--json",
        )
        export_report = parse_json(export_result.stdout, "backup export")
        if not isinstance(export_report, dict) or export_report.get("exported") is not True:
            raise AssertionError(f"JSONL 导出未成功：{export_report!r}")

        lines = backup_path.read_text(encoding="utf-8").splitlines()
        if not lines or json.loads(lines[0]) != {"format": "memory-hub-jsonl", "version": 1}:
            raise AssertionError("JSONL 文件头不符合预期")
        if len(lines) != 3:
            raise AssertionError(f"导出应包含文件头和两条记录，实际 {len(lines)} 行")
        exported_records = [json.loads(line) for line in lines[1:]]
        if any(not isinstance(record, dict) for record in exported_records):
            raise AssertionError(f"JSONL 数据行必须都是 JSON 对象：{exported_records!r}")
        if [record.get("title") for record in exported_records] != [
            duplicate_record["title"],
            restored_record["title"],
        ]:
            raise AssertionError(f"JSONL 记录行内容不匹配：{exported_records!r}")
        with backup_path.open("a", encoding="utf-8") as handle:
            handle.write("{ malformed JSON\n")

        preview_result = run_cli(target_database, "backup", "preview", str(backup_path), "--json")
        preview = parse_json(preview_result.stdout, "backup preview")
        if not isinstance(preview, dict):
            raise AssertionError(f"backup preview 响应格式无效：{preview!r}")
        assert_counts(preview.get("counts"), {"new": 1, "duplicates": 1, "conflicts": 0}, "预览")
        if preview.get("format_error_count") != 1:
            raise AssertionError(f"预览应统计一条格式错误：{preview!r}")
        preview_errors = preview.get("format_errors")
        if (
            not isinstance(preview_errors, list)
            or len(preview_errors) != 1
            or not isinstance(preview_errors[0], dict)
            or preview_errors[0].get("line") != 4
        ):
            raise AssertionError(f"预览格式错误详情不匹配：{preview_errors!r}")

        restore_result = run_cli(
            target_database,
            "backup",
            "restore",
            str(backup_path),
            "--duplicates",
            "skip",
            "--conflicts",
            "skip",
            "--json",
        )
        restore_report = parse_json(restore_result.stdout, "backup restore")
        if not isinstance(restore_report, dict):
            raise AssertionError(f"backup restore 响应格式无效：{restore_report!r}")
        restore = restore_report.get("restore")
        if not isinstance(restore, dict):
            raise AssertionError(f"restore 结果缺失：{restore_report!r}")
        assert_counts(
            restore.get("counts"),
            {"added": 1, "skipped": 1, "format_errors": 1},
            "恢复",
        )
        restore_errors = restore.get("format_errors")
        if (
            not isinstance(restore_errors, list)
            or len(restore_errors) != 1
            or not isinstance(restore_errors[0], dict)
            or restore_errors[0].get("line") != 4
        ):
            raise AssertionError(f"恢复格式错误详情不匹配：{restore_errors!r}")

        repeated_preview_result = run_cli(
            target_database, "backup", "preview", str(backup_path), "--json"
        )
        repeated_preview = parse_json(repeated_preview_result.stdout, "重复 backup preview")
        if not isinstance(repeated_preview, dict):
            raise AssertionError(f"重复 backup preview 响应格式无效：{repeated_preview!r}")
        assert_counts(
            repeated_preview.get("counts"),
            {"new": 0, "duplicates": 2, "conflicts": 0},
            "重复预览",
        )
        if repeated_preview.get("format_error_count") != 1:
            raise AssertionError(f"重复预览应仍统计一条格式错误：{repeated_preview!r}")

        search_result = run_cli(
            target_database,
            "search",
            "unique",
            "--json",
        )
        matches = parse_json(search_result.stdout, "恢复后 search")
        if not isinstance(matches, list) or len(matches) != 1:
            raise AssertionError(f"恢复后搜索应命中一条记录：{matches!r}")
        match = matches[0]
        if not isinstance(match, dict):
            raise AssertionError(f"搜索结果不是 JSON 对象：{match!r}")
        for field in ("title", "content"):
            if match.get(field) != restored_record[field]:
                raise AssertionError(
                    f"恢复后 {field} 不匹配：{match.get(field)!r} != {restored_record[field]!r}"
                )

        show_result = run_cli(target_database, "show", str(match["id"]), "--json")
        shown = parse_json(show_result.stdout, "恢复后 show")
        if not isinstance(shown, dict):
            raise AssertionError(f"show 未返回记忆对象：{shown!r}")
        for field in ("title", "content"):
            if shown.get(field) != restored_record[field]:
                raise AssertionError(
                    f"show 恢复后 {field} 不匹配："
                    f"{shown.get(field)!r} != {restored_record[field]!r}"
                )

        print(
            "JSONL import preview result: verified first preview, confirmed restore, "
            "repeat preview, format error, and restored search/show"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
