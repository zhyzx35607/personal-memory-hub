#!/usr/bin/env python3
"""通过真实 CLI 和临时 SQLite 冒烟验证到期记忆复核。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
    expected_returncode: int = 0,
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
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        input=input_text,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode != expected_returncode:
        raise RuntimeError(
            f"CLI 命令退出码为 {result.returncode}（期望 {expected_returncode}）："
            f"{' '.join(command)}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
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
    title: str,
    content: str,
    expires_on: str | None = None,
) -> dict[str, Any]:
    arguments = ["add", content, "--title", title]
    if expires_on is not None:
        arguments.extend(("--expires-on", expires_on))
    record = run_json(database, *arguments)
    if not isinstance(record, dict) or "id" not in record:
        raise AssertionError(f"新增记忆响应格式异常：{record!r}")
    return record


def show_record(database: Path, record_id: int) -> dict[str, Any]:
    record = run_json(database, "show", str(record_id))
    if not isinstance(record, dict):
        raise AssertionError(f"记忆 #{record_id} 响应格式异常：{record!r}")
    return record


def main() -> int:
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    outside_range = (today + timedelta(days=31)).isoformat()

    keep_title = "到期复核冒烟-保留"
    keep_content = "保留正文第一行。\n保留正文第二行也必须完整留下。"
    delete_title = "到期复核冒烟-删除"
    delete_content = "该条记录由复核流程删除。"
    outside_title = "到期复核冒烟-范围外"
    outside_content = "范围以外的记录不能被改动。"
    no_expiry_title = "到期复核冒烟-无到期日"
    no_expiry_content = "无到期日的记录不能进入复核。"

    with tempfile.TemporaryDirectory(prefix="memory-hub-expiry-review-") as directory:
        database = Path(directory) / "memories.sqlite3"
        keep_record = add_record(database, keep_title, keep_content, yesterday)
        delete_record = add_record(database, delete_title, delete_content, tomorrow)
        outside_record = add_record(database, outside_title, outside_content, outside_range)
        no_expiry_record = add_record(database, no_expiry_title, no_expiry_content)

        keep_id = int(keep_record["id"])
        delete_id = int(delete_record["id"])
        outside_id = int(outside_record["id"])
        no_expiry_id = int(no_expiry_record["id"])

        review = run_cli(
            database,
            "expiry",
            "review",
            "--status",
            "all",
            "--from",
            yesterday,
            "--to",
            tomorrow,
            input_text="k\nd\n",
        )
        candidate_ids = [
            int(value)
            for value in re.findall(r"^  #(\d+)  到期日：", review.stdout, flags=re.MULTILINE)
        ]
        assert candidate_ids == [keep_id, delete_id], (
            f"复核筛选未仅命中范围内记录：{candidate_ids!r}\n{review.stdout}"
        )
        assert keep_title in review.stdout and delete_title in review.stdout
        assert outside_title not in review.stdout and no_expiry_title not in review.stdout
        assert f"已保留记忆 #{keep_id}，并清除到期日期。" in review.stdout
        assert f"已删除记忆 #{delete_id}。" in review.stdout

        kept = show_record(database, keep_id)
        assert kept["content"] == keep_content
        assert kept["expires_on"] is None

        missing = run_cli(database, "show", str(delete_id), expected_returncode=1)
        assert "not found" in missing.stderr.lower(), missing.stderr

        outside_after = show_record(database, outside_id)
        assert outside_after["content"] == outside_content
        assert outside_after["expires_on"] == outside_range
        no_expiry_after = show_record(database, no_expiry_id)
        assert no_expiry_after["content"] == no_expiry_content
        assert no_expiry_after["expires_on"] is None

        remaining_in_range = run_json(
            database,
            "expiry",
            "list",
            "--from",
            yesterday,
            "--to",
            tomorrow,
        )
        assert remaining_in_range == [], remaining_in_range

    print("到期复核冒烟通过：筛选、保留、删除及无关记录保护均正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
