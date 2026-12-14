#!/usr/bin/env python3
"""Smoke-test Markdown memory export, preview, import, and persisted reads."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MEMORIES = (
    {
        "title": "Quartz observatory field note",
        "content": "The quartz observatory keeps an amber map beside the north telescope.",
        "query": "quartz observatory",
    },
    {
        "title": "Copper fern garden note",
        "content": "A copper fern marks the quiet path behind the glasshouse.",
        "query": "copper fern",
    },
)


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        *arguments,
    ]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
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
        raise RuntimeError(f"CLI command failed: {shlex.join(command)}")
    return result


def records_from_payload(payload: object) -> list[dict[str, object]]:
    if isinstance(payload, list) and all(isinstance(item, dict) for item in payload):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "records", "memories", "imported", "preview"):
            value = payload.get(key)
            if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                return value
            if isinstance(value, dict):
                try:
                    return records_from_payload(value)
                except AssertionError:
                    pass
    raise AssertionError("CLI JSON did not contain a list of memory records")


def assert_payload_count(payload: object, expected: int, label: str) -> list[dict[str, object]]:
    records = records_from_payload(payload)
    count = len(records)
    if isinstance(payload, dict):
        for key in ("preview_count", "imported_count", "result_count", "count"):
            value = payload.get(key)
            if isinstance(value, int):
                count = value
                break
    if count != expected or len(records) != expected:
        raise AssertionError(
            f"{label} should report {expected} records; count={count}, records={len(records)}"
        )
    return records


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    with tempfile.TemporaryDirectory(
        prefix="memory-hub-markdown-import-",
        dir=temporary_root,
    ) as directory:
        temporary_path = Path(directory)
        source_database = temporary_path / "source.sqlite3"
        restored_database = temporary_path / "restored.sqlite3"
        markdown_path = temporary_path / "memories.md"

        source_ids: list[int] = []
        for memory in MEMORIES:
            added = run_cli(
                source_database,
                "add",
                memory["content"],
                "--title",
                memory["title"],
                "--tag",
                "markdown-smoke",
                "--json",
            )
            source_ids.append(int(json.loads(added.stdout)["id"]))

        run_cli(
            source_database,
            "export",
            "--id",
            *(str(memory_id) for memory_id in source_ids),
            "--format",
            "markdown",
            "--out",
            str(markdown_path),
        )
        if not markdown_path.is_file():
            raise AssertionError("Markdown export did not create its output file")

        preview = run_cli(restored_database, "import-markdown", str(markdown_path), "--json")
        preview_payload = json.loads(preview.stdout)
        preview_records = assert_payload_count(preview_payload, len(MEMORIES), "Preview")
        preview_text = json.dumps(preview_records, ensure_ascii=False)
        for memory in MEMORIES:
            if memory["title"] not in preview_text or memory["content"] not in preview_text:
                raise AssertionError(f"Preview did not recognize {memory['title']!r}")
        print(f"Preview result: recognized {len(preview_records)} exported memories")

        imported = run_cli(
            restored_database,
            "import-markdown",
            str(markdown_path),
            "--yes",
            "--json",
        )
        imported_payload = json.loads(imported.stdout)
        imported_records = assert_payload_count(imported_payload, len(MEMORIES), "Import")
        print(f"Import result: restored {len(imported_records)} memories")

        search = run_cli(
            restored_database,
            "search",
            MEMORIES[0]["query"],
            "--json",
        )
        search_records = records_from_payload(json.loads(search.stdout))
        matched = next(
            (
                record
                for record in search_records
                if record.get("title") == MEMORIES[0]["title"]
                and MEMORIES[0]["content"] in str(record.get("content", ""))
            ),
            None,
        )
        if matched is None:
            raise AssertionError("CLI search could not find the restored memory content")

        reopened = run_cli(restored_database, "show", str(matched["id"]), "--json")
        reopened_record = json.loads(reopened.stdout)
        if (
            reopened_record.get("title") != MEMORIES[0]["title"]
            or reopened_record.get("content") != MEMORIES[0]["content"]
        ):
            raise AssertionError("A separate CLI read did not return the restored memory")
        print("Persistence result: search and a separate CLI read verified restored content")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
