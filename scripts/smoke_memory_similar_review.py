"""Smoke-check similar-memory lookup through the real CLI and a temporary database."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def snapshot_database(database: Path) -> tuple[str, ...]:
    connection = sqlite3.connect(database)
    try:
        return tuple(connection.iterdump())
    finally:
        connection.close()


def records_from_json(output: str) -> list[dict[str, object]]:
    candidates = json.loads(output)
    assert isinstance(candidates, list), candidates
    records = []
    for candidate in candidates:
        assert isinstance(candidate, dict), candidate
        record = candidate.get("record", candidate)
        assert isinstance(record, dict), candidate
        records.append(record)
    return records


def find(database: Path, query: str) -> list[dict[str, object]]:
    output = run_cli(
        database,
        "duplicates",
        "find",
        query,
        "--threshold",
        "0.30",
        "--limit",
        "10",
        "--json",
    )
    return records_from_json(output)


def run_smoke() -> None:
    fixtures = (
        {
            "content": "Bluejay cobalt protocol",
            "title": "Bluejay protocol",
            "created_at": "2025-05-11T09:15:00+00:00",
            "source_file": "smoke-bluejay-notes.md",
        },
        {
            "content": "Cobalt protocol ledger",
            "title": "Protocol ledger",
            "created_at": "2025-05-12T10:20:00+00:00",
            "source_url": "https://example.org/smoke-protocol",
        },
        {
            "content": "Maple orchard weather report",
            "title": "Orchard weather",
            "created_at": "2025-05-13T11:25:00+00:00",
        },
    )

    with TemporaryDirectory(prefix="memory-hub-similar-review-") as directory:
        database = Path(directory) / "memories.sqlite3"
        for fixture in fixtures:
            run_cli(
                database,
                "add",
                fixture["content"],
                "--title",
                fixture["title"],
                "--created-at",
                fixture["created_at"],
                *(
                    ["--source-file", fixture["source_file"]]
                    if fixture.get("source_file")
                    else []
                ),
                *(
                    ["--source-url", fixture["source_url"]]
                    if fixture.get("source_url")
                    else []
                ),
            )

        before_snapshot = snapshot_database(database)
        no_candidates = find(database, "unobtainium")
        assert no_candidates == [], no_candidates

        one_candidate = find(database, "bluejay")
        assert len(one_candidate) == 1, one_candidate
        assert one_candidate[0].get("title") == "Bluejay protocol", one_candidate
        assert one_candidate[0].get("created_at") == fixtures[0]["created_at"], one_candidate
        assert one_candidate[0].get("source_file") == fixtures[0]["source_file"], one_candidate

        multiple_candidates = find(database, "cobalt protocol")
        assert len(multiple_candidates) == 2, multiple_candidates
        assert {record.get("title") for record in multiple_candidates} == {
            "Bluejay protocol",
            "Protocol ledger",
        }, multiple_candidates

        text_output = run_cli(
            database,
            "duplicates",
            "find",
            "bluejay",
            "--threshold",
            "0.30",
            "--limit",
            "10",
        )
        assert "2025-05-11T09:15:00+00:00" in text_output, text_output
        assert "来源文件：smoke-bluejay-notes.md" in text_output, text_output

        after_snapshot = snapshot_database(database)
        assert after_snapshot == before_snapshot, {
            "before": before_snapshot,
            "after": after_snapshot,
        }

    assert not Path(directory).exists(), "temporary database directory was not removed"


if __name__ == "__main__":
    run_smoke()
    print("相似记忆查找冒烟验证通过。")
