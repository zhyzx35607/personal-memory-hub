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
        timeout=30,
    )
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

    print("Memory expiry smoke passed against the CLI and temporary SQLite database.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
