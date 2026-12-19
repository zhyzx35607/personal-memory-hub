"""Focused checks for memory archive, search visibility, and restore behavior."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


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


def test_archive_column_migrates_legacy_notes_as_active(tmp_path: Path) -> None:
    database = tmp_path / "legacy-archive.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO notes(title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (
                "Legacy archive migration",
                "Keep this legacy memory searchable",
                "2024-01-01T00:00:00+00:00",
                "2024-01-01T00:00:00+00:00",
            ),
        )

    store = MemoryStore(database)
    migrated = store.get(1)

    assert migrated is not None
    assert migrated["content"] == "Keep this legacy memory searchable"
    assert migrated["archived_at"] is None
    assert [record["id"] for record in store.search("legacy searchable")] == [1]
    assert store.search("legacy searchable", archive_status="archived") == []


def test_markdown_archive_deduplicates_records_within_one_import(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "markdown-archive-dedup.sqlite3")
    records = [
        {
            "title": "Repeated archive entry",
            "content": "The same exported memory appears twice.",
            "tags": ["archive"],
            "created_at": "2025-06-10T12:00:00+00:00",
            "source_file": "notes/repeated.md",
        }
    ] * 2

    results = store.import_markdown_archive(records)

    assert [result["status"] for result in results] == ["added", "skipped"]
    assert len(store.search("same exported memory")) == 1


def test_archive_combines_keyword_tag_and_inclusive_date_filters(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "archive-filters.sqlite3")
    first = store.add(
        "Releaseplan starts at the first boundary.",
        title="Launch preparation",
        tags=["operations", "release"],
        created_at="2025-06-10T12:00:00+00:00",
    )
    last = store.add(
        "Releaseplan ends at the last boundary.",
        title="Launch follow-up",
        tags=["operations", "release"],
        created_at="2025-06-12T12:00:00+00:00",
    )
    store.add(
        "Releaseplan has a different tag.",
        tags=["personal"],
        created_at="2025-06-11T12:00:00+00:00",
    )
    outside = store.add(
        "Releaseplan falls outside the date range.",
        tags=["operations", "release"],
        created_at="2025-06-13T12:00:00+00:00",
    )
    store.add(
        "A matching tag and date but a different keyword.",
        tags=["operations", "release"],
        created_at="2025-06-11T12:00:00+00:00",
    )

    archived = store.archive_memories(
        query="releaseplan",
        tags=["operations", "release"],
        after="2025-06-10",
        before="2025-06-12",
    )

    assert {record["id"] for record in archived} == {first["id"], last["id"]}
    for record, original in ((archived[0], first), (archived[1], last)):
        assert record["content"] == original["content"]
        assert set(record["tags"]) == set(original["tags"])
        assert record["archived_at"]
    assert store.archive_memories(
        query="releaseplan",
        tags=["operations", "release"],
        after="2025-06-10",
        before="2025-06-12",
    ) == []

    archived_ids = {first["id"], last["id"]}
    assert {
        record["id"]
        for record in store.search(
            "releaseplan", tags=["operations", "release"], archive_status="archived"
        )
    } == archived_ids
    assert {
        record["id"]
        for record in store.search(
            "releaseplan", tags=["operations", "release"], archive_status="active"
        )
    } == {outside["id"]}
    assert {
        record["id"]
        for record in store.search("releaseplan", archive_status="all")
    } == {first["id"], last["id"], 3, 4}
    assert {
        record["id"]
        for record in store.list_archived(
            query="releaseplan",
            tags=["operations", "release"],
            after="2025-06-10",
            before="2025-06-12",
        )
    } == archived_ids


def test_keyword_search_can_match_tags_when_archiving(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "archive-tag-keyword.sqlite3")
    tagged = store.add("A plain body without the searched term.", tags=["retention-plan"])
    store.add("An unrelated note.", tags=["other"])

    assert [record["id"] for record in store.search("retention")] == [tagged["id"]]
    archived = store.archive_memories(query="retention", tags=["retention-plan"])

    assert [record["id"] for record in archived] == [tagged["id"]]
    assert [record["id"] for record in store.search(
        "retention", archive_status="archived"
    )] == [tagged["id"]]


def test_archive_requires_an_effective_filter(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "archive-filter-required.sqlite3")
    record = store.add("This record must remain active.")

    with pytest.raises(ValueError, match="at least one filter"):
        store.archive_memories()
    with pytest.raises(ValueError, match="at least one filter"):
        store.archive_memories(query="  \t ", tags=(tag for tag in [" ", "\t"]))

    assert store.get(record["id"])["archived_at"] is None


def test_timeline_filters_archive_status(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "archive-timeline.sqlite3")
    archived = store.add("Timeline archive target", created_at="2025-06-10T12:00:00+00:00")
    active = store.add("Timeline active target", created_at="2025-06-11T12:00:00+00:00")
    store.archive_memories(query="archive target")

    def result_ids(archive_status: str) -> set[int]:
        timeline = store.search_timeline(archive_status=archive_status)
        return {
            int(record["id"])
            for group in timeline["groups"]
            for record in group["results"]
        }

    assert result_ids("archived") == {int(archived["id"])}
    assert result_ids("active") == {int(active["id"])}
    assert result_ids("all") == {int(archived["id"]), int(active["id"])}


@pytest.mark.parametrize("archive_status", [None, "active", "archived", "all"])
def test_timeline_neighbors_obey_archive_status_before_limiting(
    tmp_path: Path, archive_status: str | None
) -> None:
    store = MemoryStore(tmp_path / "archive-timeline-neighbors.sqlite3")
    names = (
        "active_before", "archived_before", "active_target", "archived_target",
        "active_after", "archived_after",
    )
    records = {
        name: store.add(
            f"{'Needle ' if name.endswith('target') else ''}{name.replace('_', ' ')}",
            tags=["archived-neighbor"] if name.startswith("archived") else [],
            created_at=f"2025-06-{day:02d}T12:00:00+00:00",
        )
        for day, name in enumerate(names, start=10)
    }
    store.archive_memories(tags=["archived-neighbor"])

    if archive_status == "all":
        expected_neighbors = {
            "active_target": ["archived_before", "archived_target"],
            "archived_target": ["active_target", "active_after"],
        }
    elif archive_status == "archived":
        expected_neighbors = {"archived_target": ["archived_before", "archived_after"]}
    else:
        expected_neighbors = {"active_target": ["active_before", "active_after"]}

    archive_options = {} if archive_status is None else {"archive_status": archive_status}
    timeline = store.search_timeline("needle", **archive_options)
    cards = {
        record["id"]: record
        for group in timeline["groups"]
        for record in group["results"]
    }

    assert timeline["count"] == len(expected_neighbors)
    assert set(cards) == {records[name]["id"] for name in expected_neighbors}
    for target, neighbors in expected_neighbors.items():
        assert [neighbor["id"] for neighbor in cards[records[target]["id"]]["neighbors"]] == [
            records[name]["id"] for name in neighbors
        ]


def test_restore_deduplicates_ids_and_repeated_or_empty_operations_are_noops(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "archive-restore.sqlite3")
    first = store.add("First restore target", tags=["restore-batch"])
    second = store.add("Second restore target", tags=["restore-batch"])
    archived = store.archive_memories(tags=["restore-batch"])

    assert {record["id"] for record in archived} == {first["id"], second["id"]}
    assert store.restore_memories(
        [str(first["id"]), first["id"], second["id"], "missing", "invalid"]
    ) == [store.get(first["id"]), store.get(second["id"])]
    assert store.restore_memories([first["id"], second["id"]]) == []
    assert store.restore_memories([]) == []
    assert store.archive_memories(tags=["missing-tag"]) == []

    rearchived = store.archive_memories(tags=["restore-batch"])
    assert {record["id"] for record in rearchived} == {first["id"], second["id"]}
    assert store.archive_memories(tags=["restore-batch"]) == []


def test_archive_cli_json_counts_and_export_visibility(tmp_path: Path) -> None:
    database = tmp_path / "archive-cli.sqlite3"
    store = MemoryStore(database)
    archived_record = store.add(
        "Quasarvault contains archived-only details.",
        title="Quasarvault archive",
        tags=["retention"],
    )
    active_record = store.add(
        "The active checklist remains available for export.",
        title="Active checklist",
        tags=["operations"],
    )
    store.close()

    def export_markdown(filename: str) -> str:
        destination = tmp_path / filename
        result = run_cli(database, "export", "--format", "markdown", "--out", str(destination))
        assert result.returncode == 0, result.stderr
        return destination.read_text(encoding="utf-8")

    original_markdown = export_markdown("before-archive.md")
    assert archived_record["content"] in original_markdown
    assert active_record["content"] in original_markdown

    archived = run_cli(database, "archive", "--keyword", "quasarvault", "--json")
    assert archived.returncode == 0, archived.stderr
    archived_payload = json.loads(archived.stdout)
    assert archived_payload["count"] == 1
    assert [record["id"] for record in archived_payload["records"]] == [
        archived_record["id"]
    ]
    assert archived_payload["records"][0]["content"] == archived_record["content"]
    assert archived_payload["records"][0]["tags"] == ["retention"]
    assert archived_payload["records"][0]["archived_at"]

    repeated = run_cli(database, "archive", "--keyword", "quasarvault", "--json")
    assert repeated.returncode == 0, repeated.stderr
    assert json.loads(repeated.stdout) == {"count": 0, "records": []}

    listed = run_cli(database, "archived", "--keyword", "quasarvault", "--json")
    assert listed.returncode == 0, listed.stderr
    listed_payload = json.loads(listed.stdout)
    assert listed_payload["count"] == 1
    assert [record["id"] for record in listed_payload["records"]] == [
        archived_record["id"]
    ]

    exported = run_cli(database, "export", "--format", "json")
    assert exported.returncode == 0, exported.stderr
    exported_records = json.loads(exported.stdout)
    assert [record["id"] for record in exported_records] == [active_record["id"]]

    archived_markdown = export_markdown("after-archive.md")
    assert archived_record["content"] not in archived_markdown
    assert archived_record["title"] not in archived_markdown
    assert active_record["content"] in archived_markdown

    active_search = run_cli(database, "search", "checklist", "--json")
    assert active_search.returncode == 0, active_search.stderr
    assert [record["id"] for record in json.loads(active_search.stdout)] == [
        active_record["id"]
    ]

    restored = run_cli(database, "restore", str(archived_record["id"]), "--json")
    assert restored.returncode == 0, restored.stderr
    assert json.loads(restored.stdout) == {"count": 1, "records": [archived_record]}

    restored_markdown = export_markdown("after-restore.md")
    assert archived_record["content"] in restored_markdown
    assert active_record["content"] in restored_markdown


def test_archive_restore_cli_noops_and_partial_restore_preserve_records(tmp_path: Path) -> None:
    database = tmp_path / "archive-cli-noops.sqlite3"
    for arguments, message in (
        (("archive", "--tag", "restore-batch"), "没有记忆被归档"),
        (("restore", "999999"), "没有记忆被恢复"),
    ):
        empty = run_cli(database, *arguments)
        assert empty.returncode == 0, empty.stderr
        assert message in empty.stdout
        assert "0 条" in empty.stdout

    store = MemoryStore(database)
    first = store.add(
        "First restore target retains 中文 and **Markdown**.\nA second line.",
        title="First restore target",
        tags=["restore-batch", "中文"],
        people=["Morgan"],
        project="Archive preservation",
        source_url="https://example.test/first?item=1",
        folder_path="Projects/Archive",
        created_at="2025-06-10T12:00:00+00:00",
    )
    second = store.add(
        "Second restore target must stay archived during partial restoration.",
        title="Second restore target",
        tags=["restore-batch"],
        source_file="archive-source.md",
        created_at="2025-06-11T12:00:00+00:00",
    )
    active = store.add("An already active record must remain unchanged.", tags=["active"])
    store.close()

    archived = run_cli(database, "archive", "--tag", "restore-batch")
    assert archived.returncode == 0, archived.stderr
    assert "已归档 2 条记忆" in archived.stdout

    repeated_archive = run_cli(database, "archive", "--tag", "restore-batch")
    assert repeated_archive.returncode == 0, repeated_archive.stderr
    assert "没有记忆被归档" in repeated_archive.stdout
    assert "0 条" in repeated_archive.stdout

    partial = run_cli(
        database, "restore", str(first["id"]), str(first["id"]), str(active["id"]),
        "999999", "--json",
    )
    assert partial.returncode == 0, partial.stderr
    assert json.loads(partial.stdout) == {"count": 1, "records": [first]}

    current = MemoryStore(database)
    assert current.get(first["id"]) == first
    assert current.get(active["id"]) == active
    second_archived = current.get(second["id"])
    assert second_archived is not None
    assert second_archived["archived_at"]
    assert second_archived == {**second, "archived_at": second_archived["archived_at"]}
    assert [record["id"] for record in current.list_archived()] == [second["id"]]

    repeated_restore = run_cli(database, "restore", str(first["id"]), str(first["id"]))
    assert repeated_restore.returncode == 0, repeated_restore.stderr
    assert "没有记忆被恢复" in repeated_restore.stdout
    assert "0 条" in repeated_restore.stdout

    remaining = run_cli(database, "restore", str(second["id"]), str(second["id"]), "--json")
    assert remaining.returncode == 0, remaining.stderr
    assert json.loads(remaining.stdout) == {"count": 1, "records": [second]}

    repeated_json = run_cli(database, "restore", str(second["id"]), "--json")
    assert repeated_json.returncode == 0, repeated_json.stderr
    assert json.loads(repeated_json.stdout) == {"count": 0, "records": []}
    assert current.list_archived() == []
    originals = [first, second, active]
    assert [current.get(record["id"]) for record in originals] == originals
    assert {record["id"] for record in current.search(archive_status="all")} == {
        record["id"] for record in originals
    }
    current.close()


def test_archive_cli_rejects_inverted_date_range_without_changing_records(tmp_path: Path) -> None:
    database = tmp_path / "archive-cli-invalid-range.sqlite3"
    store = MemoryStore(database)
    active = store.add(
        "Keep the active record unchanged.",
        tags=["active"],
        created_at="2025-06-11T12:00:00+00:00",
    )
    archived = store.add(
        "Keep the archived record unchanged.",
        tags=["already-archived"],
        created_at="2025-06-10T12:00:00+00:00",
    )
    store.archive_memories(tags=["already-archived"])
    before = [store.get(record["id"]) for record in (active, archived)]
    store.close()

    result = run_cli(database, "archive", "--after", "2025-06-12", "--before", "2025-06-10")

    assert result.returncode != 0
    assert "--after" in result.stderr
    assert "--before" in result.stderr
    assert "不能晚于" in result.stderr
    current = MemoryStore(database)
    assert [current.get(record["id"]) for record in (active, archived)] == before
    assert {record["id"] for record in current.search(archive_status="all")} == {
        active["id"], archived["id"],
    }
    current.close()


def test_timeline_cli_accepts_archive_status(tmp_path: Path) -> None:
    database = tmp_path / "archive-timeline-cli.sqlite3"
    store = MemoryStore(database)
    archived = store.add("Timeline archived CLI record", created_at="2025-06-10T12:00:00+00:00")
    active = store.add("Timeline active CLI record", created_at="2025-06-11T12:00:00+00:00")
    store.archive_memories(query="archived CLI")
    store.close()

    archived_result = run_cli(
        database, "search", "timeline", "--timeline", "--archive-status", "archived", "--json"
    )
    assert archived_result.returncode == 0, archived_result.stderr
    archived_payload = json.loads(archived_result.stdout)
    assert {
        record["id"]
        for group in archived_payload["groups"]
        for record in group["results"]
    } == {archived["id"]}

    active_result = run_cli(
        database, "search", "timeline", "--timeline", "--archive-status", "active", "--json"
    )
    assert active_result.returncode == 0, active_result.stderr
    active_payload = json.loads(active_result.stdout)
    assert {
        record["id"]
        for group in active_payload["groups"]
        for record in group["results"]
    } == {active["id"]}
