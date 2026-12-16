import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
CSV_FIELDS = (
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
)


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def database_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with sqlite3.connect(database) as connection:
        notes = tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        tags = tuple(
            tuple(row)
            for row in connection.execute(
                """SELECT note_tags.note_id, tags.name
                   FROM note_tags JOIN tags ON tags.id = note_tags.tag_id
                   ORDER BY note_tags.note_id, tags.name"""
            ).fetchall()
        )
    return notes, tags


def test_export_filters_keyword_source_and_inclusive_date_range_as_json_and_csv(
    tmp_path: Path,
) -> None:
    database = tmp_path / "filtered-export.sqlite3"
    store = MemoryStore(database)
    first_boundary = store.add(
        "Launch checklist: verify the backup before release.",
        title="Opening boundary",
        tags=["release", "review"],
        source_file="Slack launch planning.txt",
        source_url="https://example.test/launch/checklist",
        source_conversation_id="launch-42",
        source_conversation_branch="branch-1",
        created_at="2025-04-12T09:30:00+00:00",
    )
    last_boundary = store.add(
        "Launch review: confirm the deployment window.",
        title="Closing boundary",
        tags=["release"],
        source_file="Slack release review.txt",
        created_at="2025-04-14T16:45:00+00:00",
    )
    store.add(
        "Launch checklist outside the start date.",
        source_file="Slack launch planning.txt",
        created_at="2025-04-11T12:00:00+00:00",
    )
    store.add(
        "Launch checklist outside the end date.",
        source_file="Slack launch planning.txt",
        created_at="2025-04-15T12:00:00+00:00",
    )
    store.add(
        "Launch checklist from another source.",
        source_file="Email launch planning.txt",
        created_at="2025-04-13T12:00:00+00:00",
    )
    store.add(
        "A Slack note about an unrelated topic.",
        source_file="Slack team notes.txt",
        created_at="2025-04-13T12:00:00+00:00",
    )
    store.close()
    before_export = database_snapshot(database)
    filters = (
        "launch",
        "--source",
        "slack",
        "--after",
        "2025-04-12",
        "--before",
        "2025-04-14",
    )

    json_export = run_cli(database, "export", *filters, "--format", "json")

    assert json_export.returncode == 0, json_export.stderr
    assert json_export.stderr == ""
    json_records = json.loads(json_export.stdout)
    assert {record["id"] for record in json_records} == {
        first_boundary["id"],
        last_boundary["id"],
    }
    first_json_record = next(
        record for record in json_records if record["id"] == first_boundary["id"]
    )
    last_json_record = next(
        record for record in json_records if record["id"] == last_boundary["id"]
    )
    assert first_json_record == {
        "id": first_boundary["id"],
        "title": "Opening boundary",
        "content": first_boundary["content"],
        "tags": ["release", "review"],
        "source": "https://example.test/launch/checklist",
        "source_url": "https://example.test/launch/checklist",
        "source_file": "Slack launch planning.txt",
        "source_conversation_id": "launch-42",
        "source_conversation_branch": "branch-1",
        "created_at": "2025-04-12T09:30:00+00:00",
    }
    assert last_json_record["created_at"] == "2025-04-14T16:45:00+00:00"

    csv_destination = tmp_path / "filtered-export.csv"
    csv_export = run_cli(
        database,
        "export",
        *filters,
        "--format",
        "csv",
        "--out",
        str(csv_destination),
    )

    assert csv_export.returncode == 0, csv_export.stderr
    with csv_destination.open(encoding="utf-8", newline="") as csv_file:
        csv_reader = csv.DictReader(csv_file)
        assert tuple(csv_reader.fieldnames or ()) == CSV_FIELDS
        csv_records = list(csv_reader)
    assert {int(record["id"]) for record in csv_records} == {
        first_boundary["id"],
        last_boundary["id"],
    }
    first_csv_record = next(
        record for record in csv_records if int(record["id"]) == first_boundary["id"]
    )
    last_csv_record = next(
        record for record in csv_records if int(record["id"]) == last_boundary["id"]
    )
    assert first_csv_record["content"] == first_boundary["content"]
    assert json.loads(first_csv_record["tags"]) == ["release", "review"]
    assert first_csv_record["source"] == "https://example.test/launch/checklist"
    assert first_csv_record["source_file"] == "Slack launch planning.txt"
    assert first_csv_record["source_conversation_id"] == "launch-42"
    assert first_csv_record["source_conversation_branch"] == "branch-1"
    assert first_csv_record["created_at"] == "2025-04-12T09:30:00+00:00"
    assert last_csv_record["created_at"] == "2025-04-14T16:45:00+00:00"
    assert database_snapshot(database) == before_export


def test_export_empty_json_stdout_and_csv_file_remain_machine_readable(
    tmp_path: Path,
) -> None:
    database = tmp_path / "empty-export.sqlite3"
    store = MemoryStore(database)
    store.add("A memory that does not match the selected keyword.")
    store.close()

    json_export = run_cli(database, "export", "missing phrase", "--format", "json")

    assert json_export.returncode == 0, json_export.stderr
    assert json.loads(json_export.stdout) == []
    assert "没有找到符合条件的记忆。" in json_export.stderr

    csv_stdout_export = run_cli(
        database,
        "export",
        "missing phrase",
        "--format",
        "csv",
    )

    assert csv_stdout_export.returncode == 0, csv_stdout_export.stderr
    assert "没有找到符合条件的记忆。" in csv_stdout_export.stderr
    csv_stdout_reader = csv.reader(io.StringIO(csv_stdout_export.stdout))
    assert next(csv_stdout_reader) == list(CSV_FIELDS)
    assert list(csv_stdout_reader) == []

    csv_destination = tmp_path / "empty-export.csv"
    csv_export = run_cli(
        database,
        "export",
        "missing phrase",
        "--format",
        "csv",
        "--out",
        str(csv_destination),
    )

    assert csv_export.returncode == 0, csv_export.stderr
    assert "没有找到符合条件的记忆。" in csv_export.stderr
    with csv_destination.open(encoding="utf-8", newline="") as csv_file:
        csv_reader = csv.reader(csv_file)
        assert next(csv_reader) == list(CSV_FIELDS)
        assert list(csv_reader) == []
