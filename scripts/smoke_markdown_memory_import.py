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
        "title": "Quartz observatory / field-note #1",
        "content": "The quartz observatory keeps an amber map beside the north telescope.",
        "query": "quartz observatory",
        "tags": ["Markdown-Smoke", "night sky"],
        "source_url": "https://example.test/observatory/field-note-1",
        "created_at": "2024-02-03T04:05:06+00:00",
    },
    {
        "title": "Copper fern garden note",
        "content": "A copper fern marks the quiet path behind the glasshouse.",
        "query": "copper fern",
        "tags": ["Markdown-Smoke", "garden notes"],
        "source_url": "https://example.test/garden/copper-fern",
        "created_at": "2025-06-07T08:09:10+00:00",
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


def expected_tags(memory: dict[str, object]) -> list[str]:
    return sorted(str(tag).casefold() for tag in memory["tags"])


def assert_record_matches(
    record: dict[str, object], memory: dict[str, object], *, source_field: str
) -> None:
    expected = {
        "title": memory["title"],
        "content": memory["content"],
        "tags": expected_tags(memory),
        source_field: memory["source_url"],
        "created_at": memory["created_at"],
    }
    for field, value in expected.items():
        actual = record.get(field)
        if field == "tags" and isinstance(actual, list):
            actual = sorted(str(tag).casefold() for tag in actual)
        if actual != value:
            raise AssertionError(
                f"{memory['title']!r} {field} mismatch: expected {value!r}, got {actual!r}"
            )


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
                *[option for tag in memory["tags"] for option in ("--tag", tag)],
                "--source-url",
                memory["source_url"],
                "--created-at",
                memory["created_at"],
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
        if not isinstance(preview_payload, dict):
            raise AssertionError("Preview should return a JSON object")
        if (
            preview_payload.get("imported") is not False
            or preview_payload.get("imported_count") != 0
            or preview_payload.get("ids") != []
        ):
            raise AssertionError("Preview should report zero imports and no assigned IDs")
        preview_records = assert_payload_count(preview_payload, len(MEMORIES), "Preview")
        for memory in MEMORIES:
            matching = next(
                (record for record in preview_records if record.get("title") == memory["title"]),
                None,
            )
            if matching is None:
                raise AssertionError(f"Preview did not recognize {memory['title']!r}")
            assert_record_matches(matching, memory, source_field="source")

        preview_search = run_cli(
            restored_database,
            "search",
            MEMORIES[0]["query"],
            "--json",
        )
        if records_from_payload(json.loads(preview_search.stdout)):
            raise AssertionError("Preview unexpectedly wrote searchable memory records")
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
        if not isinstance(imported_payload, dict):
            raise AssertionError("Confirmed import should return a JSON object")
        if (
            imported_payload.get("imported") is not True
            or imported_payload.get("imported_count") != len(MEMORIES)
        ):
            raise AssertionError("Confirmed import should report imported=true")
        imported_ids = imported_payload.get("ids")
        if (
            not isinstance(imported_ids, list)
            or len(imported_ids) != len(MEMORIES)
            or any(not isinstance(memory_id, int) for memory_id in imported_ids)
            or len(set(imported_ids)) != len(MEMORIES)
        ):
            raise AssertionError("Confirmed import should return one integer ID per memory")
        print(f"Import result: restored {len(imported_records)} memories")

        if len(imported_ids) != len(imported_records):
            raise AssertionError("Import IDs do not match the imported record count")
        searched_ids: set[int] = set()
        for memory in MEMORIES:
            search = run_cli(
                restored_database,
                "search",
                memory["query"],
                "--json",
            )
            search_records = records_from_payload(json.loads(search.stdout))
            matched = next(
                (
                    record
                    for record in search_records
                    if record.get("title") == memory["title"]
                    and record.get("content") == memory["content"]
                ),
                None,
            )
            if matched is None:
                raise AssertionError(f"CLI search could not find {memory['title']!r}")
            assert_record_matches(matched, memory, source_field="source_url")

            reopened = run_cli(restored_database, "show", str(matched["id"]), "--json")
            reopened_record = json.loads(reopened.stdout)
            if not isinstance(reopened_record, dict):
                raise AssertionError("show should return a JSON memory record")
            assert_record_matches(reopened_record, memory, source_field="source_url")

            if int(matched["id"]) not in imported_ids:
                raise AssertionError("Search returned a memory ID absent from the import result")
            searched_ids.add(int(matched["id"]))
        if searched_ids != set(imported_ids):
            raise AssertionError("Search results do not cover every imported memory ID")
        print("Persistence result: fresh CLI processes verified search and show for every memory")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
