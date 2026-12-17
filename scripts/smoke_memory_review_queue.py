#!/usr/bin/env python3
"""Smoke-check the interactive memory review queue through the real CLI."""

from __future__ import annotations

import json
import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        *arguments,
    ]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI 命令退出码为 {result.returncode}：{' '.join(command)}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def run_interactive_cli(
    database: Path,
    *arguments: str,
    input_text: str,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        *arguments,
    ]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"

    master_fd, slave_fd = pty.openpty()
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        env=environment,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)
    output = bytearray()
    deadline = time.monotonic() + 30
    try:
        os.write(master_fd, input_text.encode("utf-8"))
        while process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, 30)
            readable, _, _ = select.select([master_fd], [], [], min(0.1, remaining))
            if readable:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
        while select.select([master_fd], [], [], 0)[0]:
            try:
                chunk = os.read(master_fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            output.extend(chunk)
        returncode = process.wait(timeout=max(0.1, deadline - time.monotonic()))
    except BaseException:
        process.kill()
        process.wait()
        raise
    finally:
        os.close(master_fd)

    result = subprocess.CompletedProcess(
        command,
        returncode,
        output.decode("utf-8", errors="replace"),
        "",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI 命令退出码为 {result.returncode}：{' '.join(command)}\n"
            f"终端输出：\n{result.stdout}"
        )
    return result


def run_json(database: Path, *arguments: str) -> Any:
    result = run_cli(database, *arguments, "--json")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(f"CLI 未返回有效 JSON：{result.stdout!r}") from error


def add_record(
    database: Path,
    *,
    title: str,
    content: str,
    tags: tuple[str, ...],
    created_at: str,
) -> dict[str, Any]:
    arguments = [
        "add",
        content,
        "--title",
        title,
        "--created-at",
        created_at,
    ]
    for tag in tags:
        arguments.extend(("--tag", tag))
    record = run_json(database, *arguments)
    if not isinstance(record, dict) or "id" not in record:
        raise AssertionError(f"新增记忆响应格式异常：{record!r}")
    return record


def main() -> int:
    keep_title = "季度发布备份复核"
    keep_content = (
        "发布前由项目负责人复核迁移清单，并验证 SQLite 备份能够恢复。"
        "检索标记 queuekeepfixture。"
    )
    remove_title = "已取代的会议草案"
    remove_content = (
        "旧会议草案已被新的项目决策取代，归档时应移出待复核队列。"
        "检索标记 queueremovefixture。"
    )
    created_times = ("2025-04-11T09:30:00+00:00", "2025-04-12T14:45:00+00:00")

    with TemporaryDirectory(prefix="memory-hub-review-queue-") as directory:
        database = Path(directory) / "memories.sqlite3"
        keep_record = add_record(
            database,
            title=keep_title,
            content=keep_content,
            tags=("项目交付", "备份"),
            created_at=created_times[0],
        )
        remove_record = add_record(
            database,
            title=remove_title,
            content=remove_content,
            tags=("会议纪要", "已取代"),
            created_at=created_times[1],
        )
        keep_id = int(keep_record["id"])
        remove_id = int(remove_record["id"])

        listed = run_cli(database, "review-queue")
        for displayed_value in (
            keep_content,
            "项目交付",
            "备份",
            "2025-04-11",
            "09:30",
            remove_content,
            "会议纪要",
            "已取代",
            "2025-04-12",
            "14:45",
        ):
            assert displayed_value in listed.stdout, (
                f"复核队列列表未显示 {displayed_value!r}：\n{listed.stdout}"
            )

        reviewed = run_interactive_cli(
            database,
            "review-queue",
            input_text="保留\n删除\n",
        )
        assert keep_content in reviewed.stdout and remove_content in reviewed.stdout, reviewed.stdout
        assert reviewed.stdout.index(keep_content) < reviewed.stdout.index(remove_content), (
            f"队列没有按顺序逐条展示记录：\n{reviewed.stdout}"
        )
        assert f"已保留记忆 #{keep_id}" in reviewed.stdout, reviewed.stdout
        assert f"已删除记忆 #{remove_id}" in reviewed.stdout, reviewed.stdout

        empty = run_cli(database, "review-queue")
        assert "没有待整理的记忆" in empty.stdout, (
            f"空队列未显示中文提示：\n{empty.stdout}"
        )

        kept_results = run_json(database, "search", "queuekeepfixture")
        assert isinstance(kept_results, list), kept_results
        assert any(int(record["id"]) == keep_id for record in kept_results), kept_results

        removed_results = run_json(database, "search", "queueremovefixture")
        assert isinstance(removed_results, list), removed_results
        assert all(int(record["id"]) != remove_id for record in removed_results), removed_results

    print("记忆复核队列烟雾检查通过：列表详情、逐条保留/移除、检索状态及中文空队列提示均正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
