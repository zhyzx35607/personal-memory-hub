#!/usr/bin/env python3
"""Smoke-check topic-filtered exports, including corrected memory versions."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TOPIC = "项目"
UNKNOWN_TOPIC = "不存在的主题"
ORIGINAL_CONTENT = "项目原定在北门发布。"
CORRECTED_CONTENT = "项目已更正为在西门发布。"
UNRELATED_CONTENT = "另一个主题的内部备注。"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "personal_memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def database_snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def unescape_markdown(value: str) -> str:
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", value)


def seed_memories(database: Path) -> tuple[int, dict[str, object]]:
    from memory_hub.store import MemoryStore

    store = MemoryStore(database)
    try:
        original = store.add(
            ORIGINAL_CONTENT,
            title="项目发布安排",
            tags=[TOPIC],
            project=TOPIC,
            source_url="https://example.test/project-release",
        )
        corrected = store.create_correction(original["id"], CORRECTED_CONTENT)
        if corrected is None:
            raise RuntimeError("无法创建项目记忆的更正版本")
        store.add(
            UNRELATED_CONTENT,
            title="其他主题备注",
            tags=["其他主题"],
            project="其他主题",
            source_url="https://example.test/other-topic",
        )
        return int(original["id"]), corrected
    finally:
        store.close()


def require_success(result: subprocess.CompletedProcess[str], label: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(
            f"{label}失败（退出码 {result.returncode}）：\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def print_cli_result(label: str, result: subprocess.CompletedProcess[str]) -> None:
    print(f"[CLI] {label}（退出码 {result.returncode}）")
    print(f"stdout: {result.stdout.strip() or '（空）'}")
    print(f"stderr: {result.stderr.strip() or '（空）'}")


def print_export_file(label: str, path: Path) -> None:
    print(f"[文件] {label}（{path.name}）内容开始")
    print(path.read_text(encoding="utf-8"), end="")
    print(f"[文件] {label}内容结束")


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-topic-export-") as temporary_directory:
        root = Path(temporary_directory)
        database = root / "memories.sqlite3"
        original_id, corrected_record = seed_memories(database)
        corrected_id = int(corrected_record["id"])
        before_exports = database_snapshot(database)
        output_directory = root / "exports"
        output_directory.mkdir()

        markdown_path = output_directory / "project.md"
        markdown_result = run_cli(
            database,
            "export",
            "--topic",
            TOPIC,
            "--format",
            "markdown",
            "--output",
            str(markdown_path),
        )
        require_success(markdown_result, "Markdown 导出")
        print_cli_result("Markdown 导出", markdown_result)
        if not markdown_path.is_file():
            raise RuntimeError("Markdown 导出未创建输出文件")
        markdown = unescape_markdown(markdown_path.read_text(encoding="utf-8"))
        for expected in (
            "项目发布安排",
            CORRECTED_CONTENT,
            "https://example.test/project-release",
        ):
            if expected not in markdown:
                raise RuntimeError(f"Markdown 导出缺少预期内容：{expected}")
        for excluded in (ORIGINAL_CONTENT, UNRELATED_CONTENT, "其他主题备注"):
            if excluded in markdown:
                raise RuntimeError(f"Markdown 导出包含不应出现的内容：{excluded}")
        if f"**ID:** {original_id}" in markdown:
            raise RuntimeError("Markdown 导出包含已被更正的旧版本")
        if f"**ID:** {corrected_id}" not in markdown:
            raise RuntimeError("Markdown 导出未包含当前更正版本的 ID")
        print_export_file("Markdown", markdown_path)

        json_path = output_directory / "project.json"
        json_result = run_cli(
            database,
            "export",
            "--topic",
            TOPIC,
            "--format",
            "json",
            "--output",
            str(json_path),
        )
        require_success(json_result, "JSON 导出")
        print_cli_result("JSON 导出", json_result)
        if not json_path.is_file():
            raise RuntimeError("JSON 导出未创建输出文件")
        json_records = json.loads(json_path.read_text(encoding="utf-8"))
        if not isinstance(json_records, list) or len(json_records) != 1:
            raise RuntimeError(f"JSON 导出记录数量不符：{json_records!r}")
        record = json_records[0]
        if not isinstance(record, dict):
            raise RuntimeError(f"JSON 导出记录格式不符：{record!r}")
        if record.get("id") != corrected_id:
            raise RuntimeError("JSON 导出未只包含当前更正版本")
        if record.get("content") != CORRECTED_CONTENT:
            raise RuntimeError("JSON 导出中的更正正文不符")
        if record.get("created_at") != corrected_record.get("created_at"):
            raise RuntimeError("JSON 导出未保留更正记录的创建时间")
        if record.get("updated_at") != corrected_record.get("updated_at"):
            raise RuntimeError("JSON 导出未保留更正记录的更新时间")
        if record.get("supersedes_id") != corrected_record.get("supersedes_id"):
            raise RuntimeError("JSON 导出未保留更正记录的取代关系")
        if record.get("is_current") is not True:
            raise RuntimeError("JSON 导出未标记当前更正版本")
        if record.get("source_url") != "https://example.test/project-release":
            raise RuntimeError("JSON 导出未保留项目记忆来源")
        print_export_file("JSON", json_path)

        empty_topic_path = output_directory / "empty-topic.json"
        empty_topic_result = run_cli(
            database,
            "export",
            "--topic",
            "",
            "--format",
            "json",
            "--output",
            str(empty_topic_path),
        )
        if empty_topic_result.returncode == 0:
            raise RuntimeError("空主题导出应以失败状态退出")
        print_cli_result("空主题导出", empty_topic_result)
        empty_message = empty_topic_result.stdout + empty_topic_result.stderr
        if "不能为空" not in empty_message:
            raise RuntimeError(f"空主题失败时缺少清晰中文提示：{empty_message!r}")
        if empty_topic_path.exists():
            raise RuntimeError("空主题导出意外创建了输出文件")

        unknown_path = output_directory / "unknown-topic.json"
        unknown_result = run_cli(
            database,
            "export",
            "--topic",
            UNKNOWN_TOPIC,
            "--format",
            "json",
            "--output",
            str(unknown_path),
        )
        if unknown_result.returncode == 0:
            raise RuntimeError("未知主题导出应以失败状态退出")
        print_cli_result("不存在主题导出", unknown_result)
        message = unknown_result.stdout + unknown_result.stderr
        if not any(phrase in message for phrase in ("没有找到", "未找到", "不存在", "无匹配")):
            raise RuntimeError(f"未知主题失败时缺少清晰中文提示：{message!r}")
        if unknown_path.exists():
            raise RuntimeError("未知主题导出意外创建了输出文件")

        if database_snapshot(database) != before_exports:
            raise RuntimeError("主题导出修改了原 SQLite 数据")

        print(
            "[证据] Markdown/JSON 均只导出主题「项目」的当前更正版本；"
            f"ID={corrected_id}，supersedes_id={record['supersedes_id']}，"
            f"created_at={record['created_at']}，updated_at={record['updated_at']}，"
            f"source_url={record['source_url']}。"
        )
        print(
            "[证据] 已排除旧版本和其他主题；空主题与不存在主题均未创建文件："
            f"{not empty_topic_path.exists()}、{not unknown_path.exists()}。"
        )
        print("[证据] 导出前后原 SQLite 数据库快照一致，数据库未被修改。")


if __name__ == "__main__":
    try:
        run_smoke()
        print("主题记忆导出冒烟验证通过。")
    except Exception as error:
        print(f"主题记忆导出冒烟验证失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
