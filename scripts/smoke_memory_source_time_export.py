#!/usr/bin/env python3
"""Smoke-check combined source, date, and keyword filtering for exports."""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

KEYWORD = "cobaltlaunchsmoke"
NO_MATCH_KEYWORD = "missinglaunchsmoke"
TAG = "smoke-source-time-export"
SOURCE = "launch-source"
AFTER = "2025-06-01"
BEFORE = "2025-06-03"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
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
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def _request_json(url: str) -> object:
    with urlopen(url, timeout=5) as response:
        if response.status != 200:
            raise AssertionError(f"HTTP request failed with status {response.status}")
        return json.load(response)


def _record_ids(records: object) -> set[int]:
    assert isinstance(records, list), records
    assert all(isinstance(record, dict) for record in records), records
    return {int(record["id"]) for record in records}


def _database_snapshot(database: Path) -> dict[str, tuple[tuple[object, ...], ...]]:
    with sqlite3.connect(database) as connection:
        snapshot = {}
        for table, ordering in (
            ("notes", "id"),
            ("tags", "id"),
            ("note_tags", "note_id, tag_id"),
        ):
            columns = tuple(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))
            rows = tuple(
                tuple(row)
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY {ordering}")
            )
            snapshot[table] = (columns, *rows)
        return snapshot


def _check_cli_exports(
    database: Path,
    output_directory: Path,
    expected_ids: set[int],
    fixtures: tuple[dict[str, object], ...],
    memory_ids: list[int],
) -> None:
    filters = (
        KEYWORD,
        "--source",
        SOURCE,
        "--after",
        AFTER,
        "--before",
        BEFORE,
    )
    json_path = output_directory / "cli-export.json"
    run_cli(database, "export", *filters, "--format", "json", "--out", str(json_path))
    json_records = json.loads(json_path.read_text(encoding="utf-8"))
    assert _record_ids(json_records) == expected_ids, json_records

    csv_path = output_directory / "cli-export.csv"
    run_cli(database, "export", *filters, "--format", "csv", "--out", str(csv_path))
    with csv_path.open(encoding="utf-8", newline="") as exported_file:
        reader = csv.DictReader(exported_file)
        csv_records = list(reader)
    assert reader.fieldnames == [
        "id",
        "title",
        "content",
        "tags",
        "source",
        "source_url",
        "source_file",
        "source_conversation_id",
        "source_conversation_branch",
        "created_at",
    ], reader.fieldnames
    assert {int(record["id"]) for record in csv_records} == expected_ids, csv_records
    first_csv_record = next(record for record in csv_records if int(record["id"]) == memory_ids[0])
    assert first_csv_record["content"] == fixtures[0]["content"], first_csv_record
    assert set(json.loads(first_csv_record["tags"])) == set(fixtures[0]["tags"]), first_csv_record

    empty_csv_path = output_directory / "cli-empty-export.csv"
    empty_result = run_cli(
        database,
        "export",
        NO_MATCH_KEYWORD,
        "--source",
        SOURCE,
        "--after",
        AFTER,
        "--before",
        BEFORE,
        "--format",
        "csv",
        "--out",
        str(empty_csv_path),
    )
    assert "没有找到符合条件的记忆。" in empty_result.stderr, empty_result.stderr
    with empty_csv_path.open(encoding="utf-8", newline="") as exported_file:
        empty_reader = csv.DictReader(exported_file)
        assert empty_reader.fieldnames is not None
        assert list(empty_reader) == []


def _check_api(
    server: HTTPServer,
    expected_ids: set[int],
    fixtures: tuple[dict[str, object], ...],
    memory_ids: list[int],
) -> None:
    base_url = f"http://127.0.0.1:{server.server_port}"
    filters = {
        "q": KEYWORD,
        "source": SOURCE,
        "after": AFTER,
        "before": BEFORE,
        "tag": TAG,
    }

    search = _request_json(f"{base_url}/api/search?{urlencode(filters)}")
    assert isinstance(search, dict), search
    assert search.get("query") == KEYWORD, search
    assert _record_ids(search.get("results")) == expected_ids, search

    json_records = _request_json(
        f"{base_url}/api/export?{urlencode({**filters, 'format': 'json'})}"
    )
    assert _record_ids(json_records) == expected_ids, json_records
    assert isinstance(json_records, list)
    first_record = next(record for record in json_records if int(record["id"]) == memory_ids[0])
    assert first_record["content"] == fixtures[0]["content"], first_record
    assert first_record["source"] == fixtures[0]["source_url"], first_record
    assert first_record["source_url"] == fixtures[0]["source_url"], first_record
    assert set(first_record["tags"]) == set(fixtures[0]["tags"]), first_record
    assert first_record["created_at"] == fixtures[0]["created_at"], first_record

    with urlopen(
        f"{base_url}/api/export?{urlencode({**filters, 'format': 'csv'})}", timeout=5
    ) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == "text/csv"
        assert "memory-export.csv" in response.headers.get("Content-Disposition", "")
        csv_text = response.read().decode("utf-8")
    reader = csv.DictReader(io.StringIO(csv_text))
    csv_records = list(reader)
    assert reader.fieldnames == [
        "id",
        "title",
        "content",
        "tags",
        "source",
        "source_url",
        "source_file",
        "source_conversation_id",
        "source_conversation_branch",
        "created_at",
    ], reader.fieldnames
    assert {int(record["id"]) for record in csv_records} == expected_ids, csv_records
    first_csv_record = next(record for record in csv_records if int(record["id"]) == memory_ids[0])
    assert first_csv_record["content"] == fixtures[0]["content"], first_csv_record
    assert first_csv_record["source"] == fixtures[0]["source_url"], first_csv_record
    assert set(json.loads(first_csv_record["tags"])) == set(fixtures[0]["tags"]), first_csv_record

    no_match_filters = {**filters, "q": NO_MATCH_KEYWORD}
    no_match_search = _request_json(f"{base_url}/api/search?{urlencode(no_match_filters)}")
    assert isinstance(no_match_search, dict), no_match_search
    assert no_match_search.get("results") == [], no_match_search
    assert no_match_search.get("message") == "没有找到符合所选标签及其他搜索条件的记忆。", no_match_search

    no_match_json = _request_json(
        f"{base_url}/api/export?{urlencode({**no_match_filters, 'format': 'json'})}"
    )
    assert no_match_json == [], no_match_json
    with urlopen(
        f"{base_url}/api/export?{urlencode({**no_match_filters, 'format': 'csv'})}", timeout=5
    ) as response:
        empty_csv = response.read().decode("utf-8")
    empty_reader = csv.DictReader(io.StringIO(empty_csv))
    assert empty_reader.fieldnames is not None
    assert list(empty_reader) == []


def run_smoke() -> None:
    from memory_hub.store import MemoryStore
    from memory_hub.web import create_handler

    fixtures: tuple[dict[str, object], ...] = (
        {
            "content": "Prepare cobaltlaunchsmoke plan, with comma.\nReview the release list.",
            "title": "Launch at the lower date boundary",
            "source_url": "https://example.test/releases/launch-source-start",
            "created_at": "2025-06-01T00:00:00+00:00",
            "tags": (TAG, "release, planning"),
        },
        {
            "content": "Review the cobaltlaunchsmoke checklist with the team.",
            "title": "Launch at the upper date boundary",
            "source_url": "https://example.test/releases/launch-source-end",
            "created_at": "2025-06-03T23:59:59+00:00",
            "tags": (TAG,),
        },
        {
            "content": "Cobaltlaunchsmoke note from an unrelated source.",
            "title": "Wrong source",
            "source_url": "https://example.test/reports/other-source",
            "created_at": "2025-06-02T12:00:00+00:00",
            "tags": (TAG,),
        },
        {
            "content": "Cobaltlaunchsmoke note before the selected date range.",
            "title": "Before date range",
            "source_url": "https://example.test/releases/launch-source-before",
            "created_at": "2025-05-31T23:59:59+00:00",
            "tags": (TAG,),
        },
        {
            "content": "Cobaltlaunchsmoke note after the selected date range.",
            "title": "After date range",
            "source_url": "https://example.test/releases/launch-source-after",
            "created_at": "2025-06-04T00:00:00+00:00",
            "tags": (TAG,),
        },
        {
            "content": "Review the launch plan without the target token.",
            "title": "Wrong keyword",
            "source_url": "https://example.test/releases/launch-source-no-keyword",
            "created_at": "2025-06-02T14:00:00+00:00",
            "tags": (TAG,),
        },
    )

    with TemporaryDirectory(prefix="memory-source-time-export-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database = temporary_path / "memories.sqlite3"
        memory_ids = []
        for fixture in fixtures:
            arguments = [
                "add",
                str(fixture["content"]),
                "--title",
                str(fixture["title"]),
                "--source-url",
                str(fixture["source_url"]),
                "--created-at",
                str(fixture["created_at"]),
            ]
            for tag in fixture["tags"]:
                arguments.extend(("--tag", tag))
            added = run_cli(database, *arguments, "--json")
            record = json.loads(added.stdout)
            memory_ids.append(int(record["id"]))

        expected_ids = {memory_ids[0], memory_ids[1]}
        store = MemoryStore(database)
        server = HTTPServer(("127.0.0.1", 0), create_handler(store))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            before_snapshot = _database_snapshot(database)
            _check_cli_exports(database, temporary_path, expected_ids, fixtures, memory_ids)
            _check_api(server, expected_ids, fixtures, memory_ids)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            store.close()
            assert not thread.is_alive(), "export API server thread did not stop"
        after_snapshot = _database_snapshot(database)
        assert before_snapshot == after_snapshot, "export/search mutated memory or tag tables"

    assert not temporary_path.exists(), "temporary database directory was not removed"


if __name__ == "__main__":
    run_smoke()
    print("来源、日期与关键词记忆导出冒烟验证通过。")
