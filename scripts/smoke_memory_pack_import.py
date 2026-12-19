#!/usr/bin/env python3
"""Verify topic-pack preview and import through isolated CLI subprocesses."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
TOPIC = "pack-import-smoke"
ORIGINAL_CONTENT = "packimportsmoke original release location is North Gate."
CORRECTED_CONTENT = "packimportsmoke corrected release location is West Gate."
TARGET_CORRECTION = (
    "packimportsmoke post-import correction confirms release location is South Gate."
)
SOURCE_UNRELATED_CONTENT = "packimportsmoke source unrelated topic must remain unchanged."
TARGET_UNRELATED_CONTENT = "packimportsmoke target unrelated record must remain unchanged."
SOURCE_URL = "https://example.invalid/pack-import-source"


class SmokeFailure(RuntimeError):
    pass


def _environment(home: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["HOME"] = str(home)
    environment["USERPROFILE"] = str(home)
    environment["XDG_DATA_HOME"] = str(home / "xdg")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_cli(
    database: Path,
    home: Path,
    *arguments: str,
    stdin: str | None = None,
    label: str,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "personal_memory_hub",
        "--db",
        str(database),
        *arguments,
    ]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(home),
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SmokeFailure(f"{label} CLI 子进程未能完成：{error}") from error

    print(f"[CLI] {label}（退出码 {result.returncode}）")
    print(f"命令：{' '.join(command)}")
    print(f"stdout: {result.stdout.strip() or '（空）'}")
    print(f"stderr: {result.stderr.strip() or '（空）'}")
    if result.returncode != 0:
        raise SmokeFailure(f"{label} CLI 命令失败，退出码 {result.returncode}")
    return result


def _json_output(result: subprocess.CompletedProcess[str], label: str) -> object:
    try:
        return json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure(f"{label} CLI 未返回有效 JSON") from error


def _add_memory(
    database: Path,
    home: Path,
    content: str,
    *,
    title: str,
    label: str,
    tags: tuple[str, ...] = (),
    project: str | None = None,
    source_url: str | None = None,
) -> dict[str, object]:
    arguments = ["add", content, "--title", title]
    for tag in tags:
        arguments.extend(("--tag", tag))
    if project:
        arguments.extend(("--project", project))
    if source_url:
        arguments.extend(("--source-url", source_url))
    arguments.append("--json")
    result = _run_cli(database, home, *arguments, label=label)
    payload = _json_output(result, label)
    if not isinstance(payload, dict) or "id" not in payload:
        raise SmokeFailure(f"{label} CLI 未返回带编号的记忆对象：{payload!r}")
    return payload


def _snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def _history(
    database: Path, home: Path, memory_id: int, *, label: str
) -> list[dict[str, object]]:
    result = _run_cli(
        database,
        home,
        "history",
        str(memory_id),
        "--json",
        label=label,
    )
    payload = _json_output(result, label)
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise SmokeFailure(f"{label} CLI 历史格式异常：{payload!r}")
    return payload


def _search(
    database: Path, home: Path, query: str, *, label: str
) -> list[dict[str, object]]:
    result = _run_cli(database, home, "search", query, "--json", label=label)
    payload = _json_output(result, label)
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise SmokeFailure(f"{label} CLI 搜索结果格式异常：{payload!r}")
    return payload


def _show(database: Path, home: Path, memory_id: int, *, label: str) -> dict[str, object]:
    result = _run_cli(
        database,
        home,
        "show",
        str(memory_id),
        "--json",
        label=label,
    )
    payload = _json_output(result, label)
    if not isinstance(payload, dict):
        raise SmokeFailure(f"{label} CLI 记录格式异常：{payload!r}")
    return payload


def _record_content(record: dict[str, object]) -> object:
    return record.get("content")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-topic-pack-import-") as temporary_directory:
        root = Path(temporary_directory)
        home = root / "home"
        home.mkdir()
        source_database = root / "source.sqlite3"
        target_database = root / "target.sqlite3"
        pack_path = root / "exports" / "topic-pack.json"
        pack_path.parent.mkdir()

        source_original = _add_memory(
            source_database,
            home,
            ORIGINAL_CONTENT,
            title="Pack import smoke release plan",
            label="source seed",
            tags=(TOPIC,),
            project=TOPIC,
            source_url=SOURCE_URL,
        )
        source_original_id = int(source_original["id"])
        correction_result = _run_cli(
            source_database,
            home,
            "correct",
            "--id",
            str(source_original_id),
            stdin=f"{CORRECTED_CONTENT}\n是\n",
            label="source interactive correction",
        )
        if "更正已保存。" not in correction_result.stdout:
            raise SmokeFailure("真实 CLI 未确认源记忆更正已保存")
        source_corrected = _search(
            source_database, home, "packimportsmoke corrected", label="source corrected search"
        )
        if len(source_corrected) != 1 or _record_content(source_corrected[0]) != CORRECTED_CONTENT:
            raise SmokeFailure(f"CLI 更正后的源记忆不符合预期：{source_corrected!r}")
        source_corrected_id = int(source_corrected[0]["id"])
        source_history = _history(
            source_database,
            home,
            source_original_id,
            label="source version history",
        )
        if [_record_content(record) for record in source_history] != [
            ORIGINAL_CONTENT,
            CORRECTED_CONTENT,
        ]:
            raise SmokeFailure(f"源记忆没有预期的更正历史：{source_history!r}")

        source_unrelated = _add_memory(
            source_database,
            home,
            SOURCE_UNRELATED_CONTENT,
            title="Pack import smoke unrelated source",
            label="source unrelated seed",
            tags=("pack-import-unrelated",),
        )
        source_unrelated_id = int(source_unrelated["id"])
        source_unrelated_before = _show(
            source_database, home, source_unrelated_id, label="source unrelated baseline"
        )

        export_result = _run_cli(
            source_database,
            home,
            "export",
            "--topic",
            TOPIC,
            "--include-history",
            "--format",
            "json",
            "--output",
            str(pack_path),
            label="source topic JSON export",
        )
        if not pack_path.is_file():
            raise SmokeFailure("主题 JSON 导出未创建记忆包")
        pack_records = json.loads(pack_path.read_text(encoding="utf-8"))
        if not isinstance(pack_records, list) or not pack_records:
            raise SmokeFailure(f"主题 JSON 记忆包内容为空或格式异常：{pack_records!r}")
        if any(not isinstance(record, dict) for record in pack_records):
            raise SmokeFailure("主题 JSON 记忆包含有格式错误的记录")
        pack_records_by_id = {int(record["id"]): record for record in pack_records}
        if set(pack_records_by_id) != {source_original_id, source_corrected_id}:
            raise SmokeFailure(
                "主题 JSON 包中的记录编号与源记忆更正历史不符："
                f"{sorted(pack_records_by_id)!r}"
            )
        original_pack_record = pack_records_by_id[source_original_id]
        corrected_pack_record = pack_records_by_id[source_corrected_id]
        exported_contents = [
            _record_content(original_pack_record),
            _record_content(corrected_pack_record),
        ]
        if exported_contents != [ORIGINAL_CONTENT, CORRECTED_CONTENT]:
            raise SmokeFailure(f"主题 JSON 包未导出完整更正历史：{exported_contents!r}")
        if original_pack_record.get("is_current") is not False:
            raise SmokeFailure("主题 JSON 包未将原始版本标记为非当前版本")
        if original_pack_record.get("supersedes_id") is not None:
            raise SmokeFailure("主题 JSON 包的原始版本不应包含更正来源编号")
        if corrected_pack_record.get("is_current") is not True:
            raise SmokeFailure("主题 JSON 包未将更正版本标记为当前版本")
        if corrected_pack_record.get("supersedes_id") != source_original_id:
            raise SmokeFailure("主题 JSON 包的更正版本未引用原始版本编号")
        if corrected_pack_record.get("source_url") != SOURCE_URL:
            raise SmokeFailure("主题 JSON 包未保留来源网址")
        source_snapshot = _snapshot(source_database)

        target_unrelated = _add_memory(
            target_database,
            home,
            TARGET_UNRELATED_CONTENT,
            title="Pack import smoke unrelated target",
            label="target unrelated seed",
            tags=("target-only",),
        )
        target_unrelated_id = int(target_unrelated["id"])
        target_unrelated_before = _show(
            target_database, home, target_unrelated_id, label="target unrelated baseline"
        )
        target_before_preview = _snapshot(target_database)

        preview_result = _run_cli(
            target_database,
            home,
            "import-topic",
            "preview",
            str(pack_path),
            "--json",
            label="topic pack preview",
        )
        preview = _json_output(preview_result, "topic pack preview")
        if not isinstance(preview, dict):
            raise SmokeFailure(f"导入预览结果格式异常：{preview!r}")
        preview_counts = preview.get("counts")
        preview_records = preview.get("records")
        if not isinstance(preview_counts, dict) or not isinstance(preview_records, list):
            raise SmokeFailure(f"导入预览缺少计数或记录状态：{preview!r}")
        if preview_counts.get("new_count") != len(pack_records):
            raise SmokeFailure(f"导入预览未将包内记录标记为新记录：{preview!r}")
        if len(preview_records) != len(pack_records) or any(
            not isinstance(record, dict) or record.get("status") != "new"
            for record in preview_records
        ):
            raise SmokeFailure(f"导入预览的记录状态与预期不符：{preview_records!r}")
        if _snapshot(target_database) != target_before_preview:
            raise SmokeFailure("导入预览修改了目标 SQLite 数据")

        _run_cli(
            target_database,
            home,
            "import-topic",
            "apply",
            str(pack_path),
            "--json",
            label="topic pack apply",
        )
        imported = _search(
            target_database,
            home,
            "packimportsmoke corrected",
            label="imported corrected search",
        )
        if len(imported) != 1 or _record_content(imported[0]) != CORRECTED_CONTENT:
            raise SmokeFailure(f"导入后的更正正文无法在目标数据库搜索到：{imported!r}")
        imported_id = int(imported[0]["id"])
        if imported_id == target_unrelated_id:
            raise SmokeFailure("导入记忆意外复用了目标无关记录的编号")
        imported_history = _history(
            target_database, home, imported_id, label="imported version history"
        )
        if [_record_content(record) for record in imported_history] != exported_contents:
            raise SmokeFailure(
                "导入后的版本历史与记忆包不符："
                f"expected={exported_contents!r}, actual={imported_history!r}"
            )
        imported_snapshot = _snapshot(target_database)

        _run_cli(
            target_database,
            home,
            "import-topic",
            "apply",
            str(pack_path),
            "--json",
            label="topic pack idempotent re-apply",
        )
        if _snapshot(target_database) != imported_snapshot:
            raise SmokeFailure("重复导入改变了目标 SQLite 数据，导入不具备幂等性")

        conflict_pack_path = root / "exports" / "conflicting-topic-pack.json"
        conflict_pack_path.write_text(
            json.dumps([*pack_records, dict(pack_records[0])], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        before_conflict_report = _snapshot(target_database)
        conflict_result = _run_cli(
            target_database,
            home,
            "import-topic",
            "apply",
            str(conflict_pack_path),
            label="topic pack conflict report",
        )
        if (
            "冲突 2 条" not in conflict_result.stdout
            or "冲突和无法导入记录详情：" not in conflict_result.stdout
            or "主题包内存在重复 id" not in conflict_result.stdout
        ):
            raise SmokeFailure(f"CLI 未输出包含冲突原因的报告：{conflict_result.stdout!r}")
        if _snapshot(target_database) != before_conflict_report:
            raise SmokeFailure("冲突主题包在报告期间修改了目标 SQLite 数据")

        latest_imported = _search(
            target_database,
            home,
            "packimportsmoke release location",
            label="default search returns imported latest version",
        )
        if len(latest_imported) != 1 or _record_content(latest_imported[0]) != CORRECTED_CONTENT:
            raise SmokeFailure(f"默认检索未只返回导入后的最新版本：{latest_imported!r}")
        superseded_search = _search(
            target_database,
            home,
            "packimportsmoke original",
            label="default search excludes superseded version",
        )
        if superseded_search:
            raise SmokeFailure(f"默认检索仍返回已被更正的旧版本：{superseded_search!r}")

        target_correction_result = _run_cli(
            target_database,
            home,
            "correct",
            "--id",
            str(imported_id),
            stdin=f"{TARGET_CORRECTION}\n是\n",
            label="target imported-memory correction",
        )
        if "更正已保存。" not in target_correction_result.stdout:
            raise SmokeFailure("真实 CLI 未确认目标导入记忆更正已保存")
        corrected_target = _search(
            target_database,
            home,
            "packimportsmoke post-import correction",
            label="target post-import corrected search",
        )
        if len(corrected_target) != 1 or _record_content(corrected_target[0]) != TARGET_CORRECTION:
            raise SmokeFailure(f"导入后更正未持久化或无法跨进程搜索：{corrected_target!r}")
        latest_after_correction = _search(
            target_database,
            home,
            "packimportsmoke release location",
            label="default search returns post-import correction",
        )
        if (
            len(latest_after_correction) != 1
            or _record_content(latest_after_correction[0]) != TARGET_CORRECTION
        ):
            raise SmokeFailure(
                f"导入后再次更正后默认检索未返回最新版本：{latest_after_correction!r}"
            )
        final_target_history = _history(
            target_database,
            home,
            imported_id,
            label="target corrected import history",
        )
        if [_record_content(record) for record in final_target_history] != [
            *exported_contents,
            TARGET_CORRECTION,
        ]:
            raise SmokeFailure(f"目标导入记忆的后续更正历史异常：{final_target_history!r}")

        target_unrelated_after = _show(
            target_database, home, target_unrelated_id, label="target unrelated verification"
        )
        source_unrelated_after = _show(
            source_database, home, source_unrelated_id, label="source unrelated verification"
        )
        if target_unrelated_after != target_unrelated_before:
            raise SmokeFailure("目标数据库中的无关记录在预览或导入后发生变化")
        if source_unrelated_after != source_unrelated_before:
            raise SmokeFailure("源数据库中的无关主题记录发生变化")
        if _snapshot(source_database) != source_snapshot:
            raise SmokeFailure("主题导出或目标导入期间源 SQLite 数据库发生变化")

        print(
            "[证据] 主题包记录正文："
            f"{exported_contents!r}；源更正历史 2 个版本，导入编号 #{imported_id}。"
        )
        print("[证据] 预览前后目标数据库快照一致；重复导入后目标快照一致。")
        print("[证据] 冲突导入返回重复 ID 详情且没有改写目标数据库。")
        print("[证据] 默认检索排除旧版本，并在导入后再次更正后切换至新正文。")
        print("[证据] 导入后可搜索、更正并读取版本历史；两侧无关记录和源数据库均未变。")
        print(f"[证据] 导出命令：{export_result.stdout.strip() or '（仅生成文件）'}")


if __name__ == "__main__":
    try:
        run_smoke()
        print("主题记忆包导入冒烟验证通过。")
    except Exception as error:
        print(f"主题记忆包导入冒烟验证失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
