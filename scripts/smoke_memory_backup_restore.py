#!/usr/bin/env python3
"""通过真实 CLI 验证 JSON 备份、预览、恢复及恢复后的查询。"""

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


def parse_json(output: str, context: str) -> object:
    try:
        return json.loads(output)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{context}未输出有效 JSON：{output!r}") from error


def add_record(database: Path, record: dict[str, object]) -> int:
    arguments = [
        "add",
        str(record["content"]),
        "--title",
        str(record["title"]),
        "--created-at",
        str(record["created_at"]),
        "--json",
    ]
    for field in ("tags", "people"):
        for value in record.get(field, []):
            arguments.extend(("--tag" if field == "tags" else "--person", str(value)))
    for field, option in (
        ("project", "--project"),
        ("source_url", "--source-url"),
        ("expires_on", "--expires-on"),
    ):
        if value := record.get(field):
            arguments.extend((option, str(value)))
    result = parse_json(run_cli(database, *arguments).stdout, "add")
    if not isinstance(result, dict) or not isinstance(result.get("id"), int):
        raise AssertionError(f"add 未返回带编号的记忆：{result!r}")
    return result["id"]


def assert_counts(value: object, expected: dict[str, int], context: str) -> None:
    if not isinstance(value, dict):
        raise AssertionError(f"{context}统计格式无效：{value!r}")
    for key, count in expected.items():
        if value.get(key) != count:
            raise AssertionError(f"{context}{key}应为 {count}，实际为 {value.get(key)!r}")


def main() -> int:
    duplicate: dict[str, object] = {
        "content": "Portable backup duplicate baseline.",
        "title": "备份重复项基准",
        "tags": ["backup-smoke"],
        "created_at": "2026-01-02T03:04:05+00:00",
        "source_url": "https://example.com/backup-duplicate",
    }
    conflict: dict[str, object] = {
        "content": "backup-restore-conflict-token source version.",
        "title": "备份冲突项",
        "created_at": "2026-01-03T03:04:05+00:00",
        "source_url": "https://example.com/backup-conflict",
    }
    restored: dict[str, object] = {
        "content": "backup-restore-smoke-token restored query proof.",
        "title": "可移植记忆恢复验证",
        "tags": ["backup-smoke", "迁移"],
        "people": ["Ada Lovelace"],
        "project": "个人记忆迁移演练",
        "created_at": "2026-01-04T03:04:05+00:00",
        "source_url": "https://example.com/backup-restored",
        "expires_on": "2030-01-02",
    }

    with tempfile.TemporaryDirectory(prefix="memory-backup-restore-") as directory:
        temporary_path = Path(directory)
        source_database = temporary_path / "source.sqlite3"
        target_database = temporary_path / "target.sqlite3"
        backup_path = temporary_path / "memory-backup.json"

        add_record(source_database, duplicate)
        add_record(source_database, conflict)
        restored_id = add_record(source_database, restored)
        run_cli(source_database, "pin", str(restored_id), "--json")

        add_record(target_database, duplicate)
        target_conflict = {**conflict, "content": "backup-restore-conflict-token target version."}
        add_record(target_database, target_conflict)

        export_report = parse_json(
            run_cli(
                source_database,
                "backup",
                "export",
                "--format",
                "json",
                "--out",
                str(backup_path),
                "--json",
            ).stdout,
            "backup export",
        )
        if not isinstance(export_report, dict) or export_report.get("exported") is not True:
            raise AssertionError(f"JSON 导出未成功：{export_report!r}")
        payload = json.loads(backup_path.read_text(encoding="utf-8"))
        if payload.get("version") != 1 or len(payload.get("records", [])) != 3:
            raise AssertionError(f"JSON 备份版本或记录数不匹配：{payload!r}")
        exported_record = payload["records"][2]
        for field in (
            "content",
            "title",
            "tags",
            "people",
            "project",
            "created_at",
            "source_url",
            "expires_on",
        ):
            if exported_record.get(field) != restored[field]:
                raise AssertionError(
                    f"JSON 备份 {field} 不匹配："
                    f"{exported_record.get(field)!r} != {restored[field]!r}"
                )
        for field in ("updated_at", "pinned_at"):
            if not exported_record.get(field):
                raise AssertionError(f"JSON 备份缺少元数据 {field}：{exported_record!r}")

        preview = parse_json(
            run_cli(target_database, "backup", "preview", str(backup_path), "--json").stdout,
            "backup preview",
        )
        if not isinstance(preview, dict):
            raise AssertionError(f"backup preview 响应格式无效：{preview!r}")
        assert_counts(preview.get("counts"), {"new": 1, "duplicates": 1, "conflicts": 1}, "预览")

        restore_report = parse_json(
            run_cli(
                target_database,
                "backup",
                "restore",
                str(backup_path),
                "--duplicates",
                "skip",
                "--conflicts",
                "keep-both",
                "--json",
            ).stdout,
            "backup restore",
        )
        if not isinstance(restore_report, dict) or not isinstance(restore_report.get("restore"), dict):
            raise AssertionError(f"backup restore 响应格式无效：{restore_report!r}")
        restore = restore_report["restore"]
        assert_counts(restore.get("counts"), {"added": 2, "skipped": 1}, "恢复")

        matches = parse_json(
            run_cli(target_database, "search", "backup-restore-smoke-token", "--json").stdout,
            "恢复后 search",
        )
        if not isinstance(matches, list) or len(matches) != 1 or not isinstance(matches[0], dict):
            raise AssertionError(f"恢复后搜索应命中唯一新增记忆：{matches!r}")
        match = matches[0]
        shown = parse_json(
            run_cli(target_database, "show", str(match["id"]), "--json").stdout,
            "恢复后 show",
        )
        if not isinstance(shown, dict):
            raise AssertionError(f"show 未返回记忆对象：{shown!r}")
        for field in (
            "content",
            "title",
            "tags",
            "people",
            "project",
            "created_at",
            "updated_at",
            "source_url",
            "pinned_at",
            "expires_on",
        ):
            if shown.get(field) != exported_record[field]:
                raise AssertionError(
                    f"恢复后 {field} 不匹配："
                    f"{shown.get(field)!r} != {exported_record[field]!r}"
                )

        conflicts = parse_json(
            run_cli(target_database, "search", "backup-restore-conflict-token", "--json").stdout,
            "冲突保留查询",
        )
        if not isinstance(conflicts, list) or len(conflicts) != 2:
            raise AssertionError(f"冲突双方应同时保留：{conflicts!r}")
        conflict_contents = {item.get("content") for item in conflicts if isinstance(item, dict)}
        if conflict_contents != {conflict["content"], target_conflict["content"]}:
            raise AssertionError(f"冲突恢复覆盖了目标记录或未保留备份记录：{conflict_contents!r}")

        print("JSON backup/restore smoke result: export, preview, restore, metadata, search, and conflict verified")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
