#!/usr/bin/env python3
"""Exercise filtered context-pack exports through the real CLI and SQLite."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode != expected_returncode:
        raise AssertionError(
            f"CLI command returned {result.returncode}, expected {expected_returncode}: "
            f"{' '.join(command)}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def add_memory(
    database: Path,
    *,
    title: str,
    content: str,
    tags: tuple[str, ...],
    source_url: str | None,
    expires_on: str,
) -> int:
    arguments = [
        "add",
        content,
        "--title",
        title,
        "--expires-on",
        expires_on,
        "--json",
    ]
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    for tag in tags:
        arguments.extend(("--tag", tag))
    result = run_cli(database, *arguments)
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
        records = []
        for (table_name,) in tables:
            quoted_name = str(table_name).replace('"', '""')
            rows = connection.execute(f'SELECT * FROM "{quoted_name}"').fetchall()
            records.append(
                (table_name, tuple(sorted((tuple(row) for row in rows), key=repr)))
            )
        return (schema, *records)
    finally:
        connection.close()


def _records_from_json(result: subprocess.CompletedProcess[str]) -> list[dict[str, Any]]:
    records = json.loads(result.stdout)
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise AssertionError(f"Expected a JSON list of memories, got {records!r}")
    return records


def main() -> int:
    target_content = "river sensor calibration notes for field smoke test"
    with tempfile.TemporaryDirectory(prefix="memory-context-pack-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        markdown_path = temporary_path / "filtered-context.md"
        config_path = temporary_path / "filters.json"

        target_id = add_memory(
            database,
            title="Field observation guide",
            content=target_content,
            tags=("contextpacksmoke", "weather"),
            source_url="https://source.test/fieldguide",
            expires_on="2035-04-15",
        )
        add_memory(
            database,
            title="Wrong source guide",
            content=target_content,
            tags=("contextpacksmoke",),
            source_url="https://other.test/fieldguide",
            expires_on="2035-04-15",
        )
        add_memory(
            database,
            title="Wrong tag guide",
            content=target_content,
            tags=("weather",),
            source_url="https://source.test/fieldguide",
            expires_on="2035-04-15",
        )
        add_memory(
            database,
            title="Wrong keyword guide",
            content="photography lens development checklist",
            tags=("contextpacksmoke",),
            source_url="https://source.test/fieldguide",
            expires_on="2035-04-15",
        )
        add_memory(
            database,
            title="Wrong expiry guide",
            content=target_content,
            tags=("contextpacksmoke",),
            source_url="https://source.test/fieldguide",
            expires_on="2035-05-01",
        )
        add_memory(
            database,
            title="Missing source guide",
            content=target_content + "; source-less metadata smoke marker",
            tags=("contextpacksmoke",),
            source_url=None,
            expires_on="2035-04-15",
        )

        filters = (
            "--keyword",
            "river sensor",
            "--tag",
            "contextpacksmoke",
            "--source",
            "source.test",
            "--expires-from",
            "2035-04-01",
            "--expires-to",
            "2035-04-30",
            "--limit",
            "5",
        )
        before_exports = database_snapshot(database)

        markdown_result = run_cli(
            database,
            "memory",
            "pack",
            *filters,
            "--save-config",
            str(config_path),
            "--out",
            str(markdown_path),
        )
        markdown = markdown_path.read_text(encoding="utf-8")
        for expected in (
            "## Field observation guide",
            "- **ID：** " + str(target_id),
            target_content,
            r"https://source\.test/fieldguide",
            "contextpacksmoke",
            "weather",
            "2035\\-04\\-15",
        ):
            if expected not in markdown:
                raise AssertionError(f"Markdown pack omitted {expected!r}:\n{markdown}")
        for excluded_title in (
            "Wrong source guide",
            "Wrong tag guide",
            "Wrong keyword guide",
            "Wrong expiry guide",
            "Missing source guide",
        ):
            if excluded_title in markdown:
                raise AssertionError(f"Markdown pack unexpectedly included {excluded_title!r}")
        if "已导出记忆上下文包" not in markdown_result.stdout:
            raise AssertionError(f"CLI did not confirm Markdown output: {markdown_result.stdout!r}")

        saved_config = json.loads(config_path.read_text(encoding="utf-8"))
        expected_config = {
            "expires_from": "2035-04-01",
            "expires_to": "2035-04-30",
            "keyword": "river sensor",
            "limit": 5,
            "source": "source.test",
            "tag": "contextpacksmoke",
        }
        if saved_config != expected_config:
            raise AssertionError(f"Saved filters differ from expected values: {saved_config!r}")

        json_result = run_cli(
            database,
            "memory",
            "pack",
            "--load-config",
            str(config_path),
            "--format",
            "json",
        )
        json_records = _records_from_json(json_result)
        if [int(record["id"]) for record in json_records] != [target_id]:
            raise AssertionError(f"JSON pack returned unexpected memories: {json_records!r}")
        target = json_records[0]
        for field, expected in (
            ("title", "Field observation guide"),
            ("content", target_content),
            ("source_url", "https://source.test/fieldguide"),
            ("expires_on", "2035-04-15"),
        ):
            if target.get(field) != expected:
                raise AssertionError(f"JSON pack {field} mismatch: {target.get(field)!r}")
        if target.get("tags") != ["contextpacksmoke", "weather"]:
            raise AssertionError(f"JSON pack lost tag metadata: {target.get('tags')!r}")

        empty_result = run_cli(
            database,
            "memory",
            "pack",
            "--keyword",
            "no-such-context-pack-smoke-keyword",
        )
        if "没有找到符合条件的记忆。" not in empty_result.stdout:
            raise AssertionError(f"Empty Markdown result omitted Chinese notice: {empty_result.stdout!r}")

        empty_json_result = run_cli(
            database,
            "memory",
            "pack",
            "--keyword",
            "no-such-context-pack-smoke-keyword",
            "--format",
            "json",
        )
        if _records_from_json(empty_json_result):
            raise AssertionError("Empty JSON pack unexpectedly returned memories")
        if "没有找到符合条件的记忆。" not in empty_json_result.stderr:
            raise AssertionError("Empty JSON result omitted the Chinese notice")

        missing_source_result = run_cli(
            database,
            "memory",
            "pack",
            "--keyword",
            "source-less metadata smoke marker",
            "--out",
            str(markdown_path),
        )
        missing_source_markdown = markdown_path.read_text(encoding="utf-8")
        if "## Missing source guide" not in missing_source_markdown:
            raise AssertionError(
                f"Source-less memory was not exported: {missing_source_markdown!r}"
            )
        if "- **来源（" in missing_source_markdown:
            raise AssertionError(
                f"Markdown included an empty source field: {missing_source_markdown!r}"
            )
        if "已导出记忆上下文包" not in missing_source_result.stdout:
            raise AssertionError(
                f"CLI did not confirm source-less Markdown output: {missing_source_result.stdout!r}"
            )

        invalid_result = run_cli(
            database,
            "memory",
            "pack",
            "--limit",
            "0",
            expected_returncode=2,
        )
        if "结果数量必须在 1 到 500 之间" not in invalid_result.stderr:
            raise AssertionError(f"Invalid limit omitted Chinese error: {invalid_result.stderr!r}")

        if database_snapshot(database) != before_exports:
            raise AssertionError("Filtering and context-pack exports changed the SQLite database")

        print("Memory context-pack smoke passed against the CLI and temporary SQLite database.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
