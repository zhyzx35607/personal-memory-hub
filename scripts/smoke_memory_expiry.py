#!/usr/bin/env python3
"""Exercise expiry dates through the real CLI and an isolated SQLite database."""

from __future__ import annotations

import json
import os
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
        capture_output=True,
        check=False,
        text=True,
        input=input_text,
        timeout=30,
    )
    return result


def run_json(database: Path, *arguments: str) -> Any:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        *arguments,
        "--json",
    ]
    result = run_cli(database, *arguments, "--json")
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(f"CLI returned invalid JSON: {result.stdout!r}") from error


def _ids(records: Any, context: str) -> list[int]:
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise AssertionError(f"{context} did not return a list of records: {records!r}")
    return [int(record["id"]) for record in records]


def main() -> int:
    today = date.today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    upcoming_content = "Upcoming expiry smoke content, full text preserved.\nSecond line stays intact."
    expired_content = "Expired expiry smoke content remains stored after its date."

    with tempfile.TemporaryDirectory(prefix="memory-hub-expiry-") as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        upcoming = run_json(
            database,
            "add",
            upcoming_content,
            "--title",
            "Upcoming expiry smoke",
            "--expires-on",
            tomorrow,
        )
        expired = run_json(
            database,
            "add",
            expired_content,
            "--title",
            "Expired expiry smoke",
            "--expires-on",
            yesterday,
        )
        upcoming_id = int(upcoming["id"])
        expired_id = int(expired["id"])
        assert upcoming["content"] == upcoming_content and upcoming["expires_on"] == tomorrow
        assert expired["content"] == expired_content and expired["expires_on"] == yesterday

        upcoming_display = run_cli(database, "show", str(upcoming_id))
        assert upcoming_display.returncode == 0, upcoming_display.stderr
        assert f"到期状态：即将到期（到期日：{tomorrow}）" in upcoming_display.stdout

        expired_search = run_cli(database, "search", "Expired expiry smoke")
        assert expired_search.returncode == 0, expired_search.stderr
        assert expired_content in expired_search.stdout
        assert f"到期状态：已过期（到期日：{yesterday}）" in expired_search.stdout

        upcoming_records = run_json(database, "expiry", "list", "--status", "upcoming")
        expired_records = run_json(database, "expiry", "list", "--status", "expired")
        assert _ids(upcoming_records, "upcoming expiry list") == [upcoming_id]
        assert _ids(expired_records, "expired expiry list") == [expired_id]
        assert upcoming_records[0]["content"] == upcoming_content
        assert upcoming_records[0]["expires_on"] == tomorrow
        assert expired_records[0]["content"] == expired_content
        assert expired_records[0]["expires_on"] == yesterday

        modified = run_json(
            database, "edit", str(upcoming_id), "--expires-on", yesterday
        )
        assert modified["id"] == upcoming_id
        assert modified["content"] == upcoming_content
        assert modified["expires_on"] == yesterday
        assert _ids(run_json(database, "expiry", "list", "--status", "upcoming"), "upcoming") == []
        assert set(_ids(run_json(database, "expiry", "list", "--status", "expired"), "expired")) == {
            upcoming_id,
            expired_id,
        }
        upcoming_cleared = run_json(
            database, "edit", str(upcoming_id), "--clear-expires-on"
        )
        assert upcoming_cleared["expires_on"] is None

        still_stored = run_json(database, "show", str(expired_id))
        assert still_stored["id"] == expired_id
        assert still_stored["content"] == expired_content
        cleared = run_json(database, "edit", str(expired_id), "--clear-expires-on")
        assert cleared["id"] == expired_id
        assert cleared["content"] == expired_content
        assert cleared["expires_on"] is None
        assert expired_id not in _ids(run_json(database, "expiry", "list"), "all expiry list")
        after_clear = run_json(database, "show", str(expired_id))
        assert after_clear["id"] == expired_id and after_clear["content"] == expired_content
        assert after_clear["expires_on"] is None

        # Reapply expiry to exercise the explicit, per-record deletion flow.
        expired_again = run_json(
            database, "edit", str(expired_id), "--expires-on", yesterday
        )
        assert expired_again["expires_on"] == yesterday
        reviewed = run_cli(
            database,
            "expiry",
            "review",
            "--status",
            "expired",
            input_text="删除\n",
        )
        assert reviewed.returncode == 0, reviewed.stderr
        assert f"已删除记忆 #{expired_id}" in reviewed.stdout, (
            f"stdout:\n{reviewed.stdout}\nstderr:\n{reviewed.stderr}"
        )
        deleted = run_cli(database, "show", str(expired_id), "--json")
        assert deleted.returncode == 1
        assert "not found" in deleted.stderr

    print("Memory expiry smoke passed against the CLI and temporary SQLite database.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
