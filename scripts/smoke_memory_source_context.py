#!/usr/bin/env python3
"""通过正式 CLI 验证搜索命中后展开同来源记忆上下文。"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
SHARED_SOURCE = "https://example.org/source-context/trail-notice"
OTHER_SOURCE = "https://example.org/source-context/visitor-center"
SINGLE_SOURCE = "https://example.org/source-context/single-note"
QUERY = "青杉步道开放决策词"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result


def run_logged_command(
    command: Sequence[str], *, cwd: Path, environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        list(command),
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    print(f"$ {shlex.join(command)}")
    print(f"exit code: {result.returncode}")
    for label, output in (("stdout", result.stdout), ("stderr", result.stderr)):
        print(f"{label}:")
        if output:
            print(output, end="" if output.endswith("\n") else "\n")
        else:
            print("(empty)")
    return result


def require_logged_success(
    result: subprocess.CompletedProcess[str], command: str
) -> str:
    if result.returncode:
        raise RuntimeError(f"命令失败（{command}，退出码 {result.returncode}）。")
    return result.stdout


def add_memory(
    database: Path,
    content: str,
    *,
    source_url: str | None = None,
    created_at: str = "2026-12-07T08:00:00+00:00",
) -> int:
    arguments = ["add", content, "--created-at", created_at, "--json"]
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    result = run_cli(database, *arguments)
    if result.returncode:
        raise RuntimeError(
            f"CLI 新增记忆失败：\n{result.stdout}{result.stderr}"
        )
    return int(json.loads(result.stdout)["id"])


def database_snapshot(database: Path) -> tuple[object, ...]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            )
        )
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        rows = []
        for (table_name,) in tables:
            quoted_name = str(table_name).replace('"', '""')
            table_rows = connection.execute(f'SELECT * FROM "{quoted_name}"').fetchall()
            rows.append(
                (table_name, tuple(sorted((tuple(row) for row in table_rows), key=repr)))
            )
        return schema, *rows
    finally:
        connection.close()


def require_success(result: subprocess.CompletedProcess[str], command: str) -> str:
    if result.returncode:
        raise RuntimeError(
            f"CLI 命令失败（{command}，退出码 {result.returncode}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result.stdout


def verify_context(
    database: Path,
    memory_id: int,
    expected_content_order: tuple[str, ...],
    *,
    target_content: str,
    forbidden_content: tuple[str, ...] = (),
    message: str | None = None,
) -> str:
    output = require_success(
        run_cli(database, "source-context", str(memory_id)),
        f"source-context {memory_id}",
    )
    assert f"来源上下文（记忆 #{memory_id}）" in output, output
    assert "来源字段：source_url" in output, output
    assert f"来源值：{SHARED_SOURCE}" in output, output
    marker = f"【当前命中项】 #{memory_id}"
    assert output.count(marker) == 1, output
    marker_position = output.index(marker)
    record_start = output.rfind("\n\n", 0, marker_position) + 2
    record_end = output.find("\n\n", marker_position)
    if record_end == -1:
        record_end = len(output)
    assert target_content in output[record_start:record_end], output
    for content in expected_content_order:
        assert content in output, f"缺少记忆正文 {content!r}：\n{output}"
    assert [output.index(content) for content in expected_content_order] == sorted(
        output.index(content) for content in expected_content_order
    ), output
    for content in forbidden_content:
        assert content not in output, f"同源上下文混入了异源内容 {content!r}：\n{output}"
    if message:
        assert message in output, output
    return output


def run_smoke() -> None:
    temporary_root = os.environ.get("TMPDIR")
    with TemporaryDirectory(
        prefix="memory-hub-source-context-",
        dir=temporary_root or None,
    ) as directory:
        database = Path(directory) / "memories.sqlite3"
        earlier_content = "步道通知：停车场入口在南侧。"
        hit_content = f"步道通知：{QUERY}，东门早上八点开放。"
        later_content = "步道通知：东门外新增一处饮水点。"
        other_source_content = "游客中心通知：服务台在一楼。"
        singleton_content = "单条通知：访客中心周一闭馆。"
        no_source_content = "未标注来源的独立备忘。"

        earlier_id = add_memory(
            database,
            earlier_content,
            source_url=SHARED_SOURCE,
            created_at="2026-12-07T08:00:00+00:00",
        )
        hit_id = add_memory(
            database,
            hit_content,
            source_url=SHARED_SOURCE,
            created_at="2026-12-07T09:00:00+00:00",
        )
        later_id = add_memory(
            database,
            later_content,
            source_url=SHARED_SOURCE,
            created_at="2026-12-07T10:00:00+00:00",
        )
        add_memory(database, other_source_content, source_url=OTHER_SOURCE)
        singleton_id = add_memory(
            database,
            singleton_content,
            source_url=SINGLE_SOURCE,
        )
        no_source_id = add_memory(database, no_source_content)

        search_output = require_success(
            run_cli(database, "search", QUERY),
            f"search {QUERY}",
        )
        assert f"#{hit_id}" in search_output, search_output
        assert f"查看来源上下文：memory-hub source-context {hit_id}" in search_output
        print("=== 正式 CLI 搜索 ===")
        print(search_output.rstrip())

        before_context_queries = database_snapshot(database)
        middle_output = verify_context(
            database,
            hit_id,
            (later_content, hit_content, earlier_content),
            target_content=hit_content,
            forbidden_content=(other_source_content, singleton_content, no_source_content),
        )
        assert middle_output.index(later_content) < middle_output.index(hit_content)
        assert middle_output.index(hit_content) < middle_output.index(earlier_content)
        print("=== 正式 CLI 展开（命中项位于来源中间） ===")
        print(middle_output.rstrip())

        head_output = verify_context(
            database,
            later_id,
            (later_content, hit_content, earlier_content),
            target_content=later_content,
            forbidden_content=(other_source_content, singleton_content, no_source_content),
        )
        assert head_output.index(later_content) < head_output.index(hit_content)

        tail_output = verify_context(
            database,
            earlier_id,
            (later_content, hit_content, earlier_content),
            target_content=earlier_content,
            forbidden_content=(other_source_content, singleton_content, no_source_content),
        )
        assert tail_output.index(hit_content) < tail_output.index(earlier_content)

        singleton_output = require_success(
            run_cli(database, "source-context", str(singleton_id)),
            f"source-context {singleton_id}",
        )
        assert "该来源仅有当前记忆，没有同源前后记录。" in singleton_output
        assert singleton_content in singleton_output
        assert earlier_content not in singleton_output
        assert other_source_content not in singleton_output

        no_source_output = require_success(
            run_cli(database, "source-context", str(no_source_id)),
            f"source-context {no_source_id}",
        )
        assert "该记忆没有来源信息，无法查找同源记录。" in no_source_output
        assert no_source_content in no_source_output
        assert earlier_content not in no_source_output

        missing_result = run_cli(database, "source-context", "999999")
        assert missing_result.returncode == 1, missing_result
        assert "未找到编号为 999999 的记忆。" in missing_result.stderr
        assert database_snapshot(database) == before_context_queries, (
            "source-context 查询改变了 SQLite 结构或数据"
        )

    assert not Path(directory).exists(), "临时数据库目录未清理"


def run_cold_start_smoke() -> None:
    temporary_root = os.environ.get("TMPDIR")
    with TemporaryDirectory(
        prefix="memory-hub-source-context-cold-start-",
        dir=temporary_root or None,
    ) as directory:
        temporary_directory = Path(directory)
        database = temporary_directory / "memories.sqlite3"
        fixture_directory = temporary_directory / "markdown-sources"
        trail_directory = fixture_directory / "trail"
        visitor_directory = fixture_directory / "visitor-center"
        trail_directory.mkdir(parents=True)
        visitor_directory.mkdir(parents=True)

        trail_file = trail_directory / "2026-12-22-trail-notice.md"
        visitor_file = visitor_directory / "2026-12-22-visitor-notice.md"
        trail_content = f"# 步道通知\n\n步道来源记录包含搜索词：{QUERY}，东门早上八点开放。"
        visitor_content = f"# 游客中心通知\n\n游客中心来源记录包含搜索词：{QUERY}，服务台在一楼。"
        trail_file.write_text(f"{trail_content}\n", encoding="utf-8")
        visitor_file.write_text(
            f"{visitor_content}\n", encoding="utf-8"
        )

        virtual_environment = temporary_directory / "venv"
        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "1"
        environment["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
        create_environment = run_logged_command(
            [sys.executable, "-m", "venv", str(virtual_environment)],
            cwd=ROOT,
            environment=environment,
        )
        require_logged_success(create_environment, "python -m venv")

        if os.name == "nt":
            virtual_python = virtual_environment / "Scripts" / "python.exe"
            entry_point = virtual_environment / "Scripts" / "memory-hub.exe"
        else:
            virtual_python = virtual_environment / "bin" / "python"
            entry_point = virtual_environment / "bin" / "memory-hub"

        install_result = run_logged_command(
            [
                str(virtual_python),
                "-m",
                "pip",
                "install",
                "--no-deps",
                str(ROOT),
            ],
            cwd=ROOT,
            environment=environment,
        )
        require_logged_success(install_result, "pip install memory-hub")
        assert entry_point.is_file(), f"未安装 memory-hub 命令入口：{entry_point}"

        import_result = run_logged_command(
            [
                str(entry_point),
                "--db",
                str(database),
                "import-markdown",
                str(fixture_directory),
                "--yes",
                "--json",
            ],
            cwd=ROOT,
            environment=environment,
        )
        imported_records = json.loads(
            require_logged_success(import_result, "import-markdown")
        )
        assert isinstance(imported_records, list) and len(imported_records) == 2, (
            imported_records
        )
        expected_sources = {
            "trail/2026-12-22-trail-notice.md": trail_content,
            "visitor-center/2026-12-22-visitor-notice.md": visitor_content,
        }
        for source_file, content in expected_sources.items():
            records = [
                record
                for record in imported_records
                if record.get("source_file") == source_file
            ]
            assert len(records) == 1, imported_records
            assert records[0].get("content") == content, imported_records
            assert records[0].get("status") == "added", imported_records

        search_result = run_logged_command(
            [str(entry_point), "--db", str(database), "search", QUERY, "--json"],
            cwd=ROOT,
            environment=environment,
        )
        search_records = json.loads(
            require_logged_success(search_result, f"search {QUERY}")
        )
        assert isinstance(search_records, list) and len(search_records) == 2, (
            search_records
        )
        for source_file, content in expected_sources.items():
            matching_records = [
                record
                for record in search_records
                if record.get("source_file") == source_file
                and record.get("content") == content
            ]
            assert len(matching_records) == 1, search_records

        hit = search_records[0]
        hit_id = int(hit["id"])
        hit_source = str(hit["source_file"])
        other_source_content = next(
            content for source, content in expected_sources.items() if source != hit_source
        )
        context_result = run_logged_command(
            [str(entry_point), "--db", str(database), "source-context", str(hit_id)],
            cwd=ROOT,
            environment=environment,
        )
        context_output = require_logged_success(
            context_result, f"source-context {hit_id}"
        )
        assert f"来源上下文（记忆 #{hit_id}）" in context_output, context_output
        assert "来源字段：source_file" in context_output, context_output
        assert f"来源值：{hit_source}" in context_output, context_output
        assert f"【当前命中项】 #{hit_id}" in context_output, context_output
        assert str(hit["content"]) in context_output, context_output
        assert other_source_content not in context_output, context_output

        legacy_content = "没有来源信息的旧式独立备忘。"
        add_result = run_logged_command(
            [
                str(entry_point),
                "--db",
                str(database),
                "add",
                legacy_content,
                "--json",
            ],
            cwd=ROOT,
            environment=environment,
        )
        legacy_record = json.loads(require_logged_success(add_result, "add legacy note"))
        legacy_id = int(legacy_record["id"])
        legacy_context_result = run_logged_command(
            [
                str(entry_point),
                "--db",
                str(database),
                "source-context",
                str(legacy_id),
            ],
            cwd=ROOT,
            environment=environment,
        )
        legacy_context = require_logged_success(
            legacy_context_result, f"source-context {legacy_id}"
        )
        assert "该记忆没有来源信息，无法查找同源记录。" in legacy_context
        assert legacy_content in legacy_context

    assert not Path(directory).exists(), "冷启动临时目录未清理"


if __name__ == "__main__":
    import argparse

    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument(
        "--cold-start",
        action="store_true",
        help="在 TMPDIR 下创建虚拟环境并测试已安装的 CLI 入口",
    )
    arguments = argument_parser.parse_args()
    if arguments.cold_start:
        run_cold_start_smoke()
        print("记忆同来源上下文冷启动 CLI 冒烟验证通过。")
    else:
        run_smoke()
        print("记忆同来源上下文真实 CLI 冒烟验证通过。")
