#!/usr/bin/env python3
"""Verify pin, unpin, and pinned-list CLI behavior against isolated SQLite files."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if value
    )
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout


def run_json(database: Path, *arguments: str) -> Any:
    return json.loads(run_cli(database, *arguments, "--json"))


def listed_ids(records: Any) -> list[int]:
    assert isinstance(records, list), f"expected pinned command to return a list, got {records!r}"
    assert all(
        isinstance(record, dict)
        and {"id", "title", "content", "pinned"}.issubset(record)
        for record in records
    ), records
    return [int(record["id"]) for record in records]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memory-hub-pinned-memories-") as directory:
        primary_database = Path(directory) / "primary.sqlite3"
        isolated_database = Path(directory) / "isolated.sqlite3"

        primary_first = run_json(
            primary_database,
            "add",
            "Primary database memory one.",
            "--title",
            "Primary one",
        )
        primary_second = run_json(
            primary_database,
            "add",
            "Primary database memory two.",
            "--title",
            "Primary two",
        )
        isolated_first = run_json(
            isolated_database,
            "add",
            "Isolated database memory one.",
            "--title",
            "Isolated one",
        )
        isolated_second = run_json(
            isolated_database,
            "add",
            "Isolated database memory two.",
            "--title",
            "Isolated two",
        )

        first_id = int(primary_first["id"])
        second_id = int(primary_second["id"])
        assert [int(isolated_first["id"]), int(isolated_second["id"])] == [first_id, second_id]

        first_pin = run_json(primary_database, "pin", str(first_id))
        assert int(first_pin["id"]) == first_id
        assert first_pin["pinned"] is True
        assert first_pin["title"] == "Primary one"
        assert first_pin["content"] == "Primary database memory one."

        duplicate_pin = run_json(primary_database, "pin", str(first_id))
        assert duplicate_pin["pinned"] is True
        assert duplicate_pin["pinned_at"] == first_pin["pinned_at"]

        first_pinned_list = run_json(primary_database, "pinned")
        assert listed_ids(first_pinned_list) == [first_id]
        assert first_pinned_list[0]["title"] == "Primary one"
        assert first_pinned_list[0]["content"] == "Primary database memory one."
        assert first_pinned_list[0]["pinned"] is True

        text_listing = run_cli(primary_database, "pinned")
        assert f"#{first_id}" in text_listing, text_listing
        assert "Primary database memory one." in text_listing, text_listing

        run_json(primary_database, "pin", str(second_id))
        second_pinned_list = run_json(primary_database, "pinned")
        assert listed_ids(second_pinned_list) == [first_id, second_id]
        assert all(record["pinned"] is True for record in second_pinned_list)
        assert listed_ids(run_json(isolated_database, "pinned")) == []

        first_unpin = run_json(primary_database, "unpin", str(first_id))
        assert first_unpin["pinned"] is False
        assert first_unpin["pinned_at"] is None

        duplicate_unpin = run_json(primary_database, "unpin", str(first_id))
        assert duplicate_unpin["pinned"] is False
        assert duplicate_unpin["pinned_at"] is None

        assert listed_ids(run_json(primary_database, "pinned")) == [second_id]
        assert listed_ids(run_json(isolated_database, "pinned")) == []

        still_present = run_json(primary_database, "show", str(first_id))
        assert int(still_present["id"]) == first_id
        assert run_json(isolated_database, "show", str(first_id))["content"] == (
            "Isolated database memory one."
        )

    print("Pinned memories smoke passed against the CLI and isolated SQLite databases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
