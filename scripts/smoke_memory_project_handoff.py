#!/usr/bin/env python3
"""Smoke-check a fictional person/project handoff through the real CLI."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PERSON = "Mira Sol"
PROJECT = "Lumen Atlas"
EXPECTED_SUMMARY = "2 linked memories from 2026-01-15 to 2026-01-18."
FIXTURES = (
    {
        "content": (
            "Mira 批准了 Lumen Atlas 的启动计划，并安排了第一个研究里程碑。"
        ),
        "title": "Lumen Atlas 启动计划",
        "created_at": "2026-01-15T09:00:00+00:00",
        "source_url": "https://example.test/notes/lumen-kickoff",
        "source_file": None,
    },
    {
        "content": (
            "Mira 整理了 Lumen Atlas 下一轮研究周期的交接检查清单。"
        ),
        "title": "Lumen Atlas 交接清单",
        "created_at": "2026-01-18T14:30:00+00:00",
        "source_url": None,
        "source_file": "lumen-atlas-handoff.md",
    },
)


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )


def sqlite_dump(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(connection.iterdump())


def add_fixtures(database: Path) -> list[dict[str, Any]]:
    records = []
    for fixture in FIXTURES:
        arguments = [
            "--json",
            "add",
            str(fixture["content"]),
            "--title",
            str(fixture["title"]),
            "--person",
            PERSON,
            "--project",
            PROJECT,
            "--created-at",
            str(fixture["created_at"]),
        ]
        source_url = fixture["source_url"]
        source_file = fixture["source_file"]
        if source_url is not None:
            arguments.extend(("--source-url", str(source_url)))
        if source_file is not None:
            arguments.extend(("--source-file", str(source_file)))
        result = run_cli(database, *arguments)
        record = json.loads(result.stdout)
        assert isinstance(record, dict)
        assert isinstance(record.get("id"), int)
        records.append(record)
    return records


def profile_query(database: Path, name: str, kind: str) -> dict[str, Any]:
    result = run_cli(
        database,
        "profile",
        "--name",
        name,
        "--kind",
        kind,
        "--json",
    )
    profile = json.loads(result.stdout)
    assert isinstance(profile, dict)
    return profile


def verify_profile(profile: dict[str, Any], kind: str, records: list[dict[str, Any]]) -> None:
    assert profile["kind"] == kind
    expected_name = PERSON if kind == "person" else PROJECT
    assert profile["name"] == expected_name
    assert profile["canonical_name"] == expected_name
    assert profile["summary"] == EXPECTED_SUMMARY
    assert len(profile["facts"]) == 2
    assert len(profile["memories"]) == 2
    assert len(profile["timeline"]) == 2
    assert len(profile["sources"]) == 2
    assert [memory["id"] for memory in profile["facts"]] == [
        record["id"] for record in records
    ]
    assert profile["facts"] == profile["memories"] == profile["timeline"]

    for memory, fixture, added_record in zip(profile["memories"], FIXTURES, records):
        assert memory["id"] == added_record["id"]
        assert memory["title"] == fixture["title"]
        assert memory["content"] == fixture["content"]
        assert memory["created_at"] == fixture["created_at"]
        assert memory["people"] == [PERSON]
        assert memory["projects"] == [PROJECT]
        assert memory["source_ref"] == {
            "label": f"Memory #{memory['id']}",
            "href": f"/records/{memory['id']}",
        }
        assert memory["source_url"] == fixture["source_url"]
        assert memory["source_file"] == fixture["source_file"]

    expected_sources = [
        {
            "memory_id": memory["id"],
            "href": f"/records/{memory['id']}",
            "url": fixture["source_url"],
        }
        for memory, fixture in zip(profile["memories"], FIXTURES)
    ]
    assert profile["sources"] == expected_sources
    assert {
        source["memory_id"]: source["href"] for source in profile["sources"]
    } == {
        memory["id"]: memory["source_ref"]["href"] for memory in profile["memories"]
    }


def verify_exports(database: Path, records: list[dict[str, Any]]) -> None:
    from memory_hub.profiles import ProfileStore

    profiles = ProfileStore(database)
    try:
        for name, kind in ((PERSON, "person"), (PROJECT, "project")):
            profile = profiles.get(name, kind)
            assert profile is not None
            verify_profile(profile, kind, records)

            exported_json = profiles.export(name, kind, format="json")
            assert isinstance(exported_json, dict)
            assert exported_json == profile

            exported_markdown = profiles.export(name, kind, format="markdown")
            assert isinstance(exported_markdown, str)
            assert f"# {'Person' if kind == 'person' else 'Project'}: {name}" in exported_markdown
            assert EXPECTED_SUMMARY in exported_markdown
            for record in records:
                assert f"/records/{record['id']}" in exported_markdown
            assert "https://example.test/notes/lumen-kickoff" in exported_markdown
            assert "lumen-atlas-handoff.md" not in exported_markdown
    finally:
        profiles.close()


def run_smoke() -> None:
    with TemporaryDirectory(prefix="memory-project-handoff-") as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        records = add_fixtures(database)

        from memory_hub.profiles import ProfileStore

        profiles = ProfileStore(database)
        profiles.close()
        before_bytes = database.read_bytes()
        before_dump = sqlite_dump(database)

        for name, kind in ((PERSON, "person"), (PROJECT, "project")):
            first = profile_query(database, name, kind)
            second = profile_query(database, name, kind)
            assert first == second
            verify_profile(first, kind, records)

        verify_exports(database, records)

        assert database.read_bytes() == before_bytes
        assert sqlite_dump(database) == before_dump


if __name__ == "__main__":
    try:
        run_smoke()
    except (AssertionError, OSError, sqlite3.Error, subprocess.CalledProcessError, ValueError) as error:
        print(f"FAIL: project handoff smoke check failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    print("PASS: project handoff profile smoke check")
