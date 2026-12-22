#!/usr/bin/env python3
"""通过真实 CLI 验证 Markdown 记忆备份的导出、恢复和检索。"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RECORDS = (
    {
        "content": "周五傍晚准备茶会，先清点茶具并布置窗边的小桌。\n\n茶叶选择清香型绿茶，点心安排桂花糕和芝麻酥。\n\n客人到齐后先温杯，再按照人数分茶。",
        "title": "冬日茶会准备记录",
        "tags": ("恢复测试", "茶会"),
        "created_at": "2026-12-18T09:30:00+00:00",
        "source_url": "https://example.test/markdown-restore/tea",
        "source_file": "notes/tea-gathering.md",
        "source_conversation_id": "conversation-tea-gathering-2026",
        "source_conversation_branch": "branch-tea-gathering",
    },
    {
        "content": "周六上午去河堤放纸鸢，先检查风向和线轮是否顺畅。\n\n孩子们想试试蓝色的大纸鸢，起飞时要避开电线和高树。\n\n收线以后把纸鸢折好，放回门口的收纳袋。",
        "title": "春风纸鸢放飞安排",
        "tags": ("恢复测试", "纸鸢"),
        "created_at": "2026-12-19T10:45:00+00:00",
        "source_url": "https://example.test/markdown-restore/kite",
        "source_file": "plans/kite-flying.md",
        "source_conversation_id": "conversation-kite-flying-2026",
        "source_conversation_branch": "branch-kite-flying",
    },
)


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


def parse_dict(output: str, context: str) -> dict[str, object]:
    value = parse_json(output, context)
    if not isinstance(value, dict):
        raise AssertionError(f"{context}响应格式无效：{value!r}")
    return value


def parse_list(output: str, context: str) -> list[object]:
    value = parse_json(output, context)
    if not isinstance(value, list):
        raise AssertionError(f"{context}响应格式无效：{value!r}")
    return value


def assert_import_counts(value: object, added: int, skipped: int, context: str) -> None:
    if not isinstance(value, dict):
        raise AssertionError(f"{context}响应格式无效：{value!r}")
    actual = {key: value.get(key) for key in ("added", "skipped")}
    expected = {"added": added, "skipped": skipped}
    if actual != expected:
        raise AssertionError(f"{context}数量不匹配：应为 {expected!r}，实际为 {actual!r}")


def assert_import_items(
    value: dict[str, object], records: tuple[dict[str, object], ...], status: str, context: str
) -> None:
    items = value.get("items")
    if not isinstance(items, list) or len(items) != len(records) or any(
        not isinstance(item, dict) for item in items
    ):
        raise AssertionError(f"{context}应报告每条记忆的导入项目：{value!r}")
    expected_titles = {str(record["title"]) for record in records}
    actual_titles = {str(item["title"]) for item in items}
    if actual_titles != expected_titles or any(item.get("status") != status for item in items):
        raise AssertionError(f"{context}导入项目不匹配：{items!r}")


def assert_added_records(
    value: dict[str, object], records: tuple[dict[str, object], ...], context: str
) -> None:
    imported_records = value.get("records")
    if not isinstance(imported_records, list) or len(imported_records) != len(records) or any(
        not isinstance(record, dict) for record in imported_records
    ):
        raise AssertionError(f"{context}应报告两条新增记录：{value!r}")
    expected_titles = {str(record["title"]) for record in records}
    actual_titles = {str(record["title"]) for record in imported_records}
    if actual_titles != expected_titles or any(
        not isinstance(record.get("id"), int) for record in imported_records
    ):
        raise AssertionError(f"{context}新增记录不匹配：{imported_records!r}")


def verify_search(database: Path, records: tuple[dict[str, object], ...]) -> None:
    results = parse_list(
        run_cli(database, "search", "--limit", "10", "--json").stdout,
        "恢复后搜索",
    )
    if len(results) != len(records) or any(not isinstance(result, dict) for result in results):
        raise AssertionError(f"恢复后搜索应返回两条记忆：{results!r}")
    results_by_title = {str(result["title"]): result for result in results}
    expected_by_title = {str(record["title"]): record for record in records}
    if len(results_by_title) != len(results) or set(results_by_title) != set(expected_by_title):
        raise AssertionError(f"恢复后搜索标题不匹配：{results!r}")
    for title, record in expected_by_title.items():
        result = results_by_title[title]
        for field in (
            "content",
            "created_at",
            "source_url",
            "source_file",
            "source_conversation_id",
            "source_conversation_branch",
        ):
            if result.get(field) != record[field]:
                raise AssertionError(
                    f"恢复后的 {field} 不匹配：{result.get(field)!r} != {record[field]!r}"
                )
        expected_tags = sorted(str(tag).casefold() for tag in record["tags"])
        if result.get("tags") != expected_tags:
            raise AssertionError(f"恢复后的标签不匹配：{result.get('tags')!r}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-markdown-restore-") as directory:
        temporary_path = Path(directory)
        source_database = temporary_path / "source.sqlite3"
        target_database = temporary_path / "target.sqlite3"
        archive = temporary_path / "memory-backup.md"

        for record in RECORDS:
            add_arguments = [
                "add",
                str(record["content"]),
                "--title",
                str(record["title"]),
                "--created-at",
                str(record["created_at"]),
                "--source-url",
                str(record["source_url"]),
                "--source-file",
                str(record["source_file"]),
                "--source-conversation-id",
                str(record["source_conversation_id"]),
                "--source-conversation-branch",
                str(record["source_conversation_branch"]),
                "--json",
            ]
            for tag in record["tags"]:
                add_arguments.extend(("--tag", str(tag)))
            added = parse_dict(run_cli(source_database, *add_arguments).stdout, "源记忆创建")
            if not isinstance(added.get("id"), int):
                raise AssertionError(f"源记忆未返回有效编号：{added!r}")

        source_before_export = source_database.read_bytes()
        export_result = run_cli(
            source_database, "export", "--format", "markdown", "--out", str(archive)
        )
        if source_database.read_bytes() != source_before_export:
            raise AssertionError("导出不应修改源数据库")
        if "已导出 2 条记忆" not in export_result.stdout:
            raise AssertionError(f"全量导出未报告两条记忆：{export_result.stdout!r}")
        if not archive.is_file():
            raise AssertionError("正式导出未生成 Markdown 归档文件")
        markdown = archive.read_text(encoding="utf-8")
        if not markdown.startswith("# Memory Export\n"):
            raise AssertionError("导出文件不是有效的 Markdown 记忆归档")
        for record in RECORDS:
            if str(record["title"]) not in markdown or str(record["content"]) not in markdown:
                raise AssertionError(f"归档缺少记忆正文或标题：{record['title']}")

        first_import_result = run_cli(
            target_database, "import-markdown-archive", str(archive), "--json"
        )
        if source_database.read_bytes() != source_before_export:
            raise AssertionError("首次恢复不应修改源数据库")
        first_import = parse_dict(first_import_result.stdout, "首次恢复")
        assert_import_counts(first_import, added=2, skipped=0, context="首次恢复")
        assert_added_records(first_import, RECORDS, "首次恢复")
        assert_import_items(first_import, RECORDS, status="added", context="首次恢复")

        verify_search(target_database, RECORDS)

        repeated_import_result = run_cli(
            target_database, "import-markdown-archive", str(archive), "--json"
        )
        if source_database.read_bytes() != source_before_export:
            raise AssertionError("重复恢复不应修改源数据库")
        repeated_import = parse_dict(repeated_import_result.stdout, "重复恢复")
        assert_import_counts(repeated_import, added=0, skipped=2, context="重复恢复")
        if repeated_import.get("records") != []:
            raise AssertionError(f"重复恢复不应报告新增记录：{repeated_import!r}")
        assert_import_items(repeated_import, RECORDS, status="skipped", context="重复恢复")

        print("Markdown 恢复冒烟通过：两条中文多段记忆已完成导出、恢复、检索，来源字段一致且源库未变化。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
