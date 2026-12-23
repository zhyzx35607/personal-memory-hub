"""Smoke-check entity-scoped duplicate review through the real CLI."""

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
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def run_json(database: Path, *arguments: str) -> object:
    output = run_cli(database, *arguments, "--json")
    try:
        return json.loads(output)
    except json.JSONDecodeError as error:
        raise AssertionError(f"CLI did not return valid JSON: {output!r}") from error


def snapshot_database(database: Path) -> tuple[str, ...]:
    connection = sqlite3.connect(database)
    try:
        return tuple(connection.iterdump())
    finally:
        connection.close()


def add_record(
    database: Path,
    *,
    title: str,
    content: str,
    created_at: str,
    project: str | None = None,
    person: str | None = None,
    source_url: str,
) -> dict[str, object]:
    arguments = [
        "add",
        content,
        "--title",
        title,
        "--created-at",
        created_at,
        "--source-url",
        source_url,
    ]
    if project is not None:
        arguments.extend(("--project", project))
    if person is not None:
        arguments.extend(("--person", person))
    record = run_json(database, *arguments)
    assert isinstance(record, dict) and "id" in record, record
    return record


def list_groups(database: Path, entity: str) -> list[dict[str, object]]:
    groups = run_json(
        database,
        "duplicates",
        "list",
        "--entity",
        entity,
        "--threshold",
        "0.48",
    )
    assert isinstance(groups, list), groups
    assert all(isinstance(group, dict) for group in groups), groups
    return groups


def list_groups_text(database: Path, entity: str) -> str:
    return run_cli(
        database,
        "duplicates",
        "list",
        "--entity",
        entity,
        "--threshold",
        "0.48",
    )


def main() -> int:
    project = "Northstar Migration"
    first = {
        "title": "Northstar migration deployment plan",
        "content": (
            "The Northstar migration currently targets 12 services with a 99.95% "
            "availability objective. The deployment window is Thursday."
        ),
        "created_at": "2025-06-01T09:15:00+00:00",
        "source_url": "https://example.org/northstar-plan-v1",
    }
    second = {
        "title": "Northstar migration deployment plan",
        "content": (
            "The Northstar migration currently targets 14 services with a 99.90% "
            "availability objective. The deployment window is Friday."
        ),
        "created_at": "2025-06-10T14:45:00+00:00",
        "source_url": "https://example.org/northstar-plan-v2",
    }

    with TemporaryDirectory(prefix="memory-hub-review-") as directory:
        database = Path(directory) / "memories.sqlite3"
        first_record = add_record(database, project=project, **first)
        second_record = add_record(database, project=project, **second)
        add_record(
            database,
            title="Orchard irrigation sensor inventory",
            content="The maple orchard irrigation controller uses a spare humidity sensor.",
            created_at="2025-06-12T08:00:00+00:00",
            person="Taylor Morgan",
            source_url="https://example.org/orchard-sensors",
        )

        before_snapshot = snapshot_database(database)
        before_bytes = database.read_bytes()
        matching_groups = list_groups(database, project)
        assert len(matching_groups) == 1, matching_groups
        group = matching_groups[0]
        assert group.get("entity") == project, group
        records = group.get("records")
        assert isinstance(records, list) and len(records) == 2, group
        records_by_id = {int(record["id"]): record for record in records}
        expected = {
            int(first_record["id"]): first,
            int(second_record["id"]): second,
        }
        assert set(records_by_id) == set(expected), group
        for record_id, fixture in expected.items():
            record = records_by_id[record_id]
            for field in ("title", "content", "created_at", "source_url"):
                assert record.get(field) == fixture[field], (field, record, fixture)

        matching_text = list_groups_text(database, project)
        assert f'实体“{project}”的疑似重复/冲突组' in matching_text, matching_text
        for fixture in (first, second):
            for field in ("content", "created_at", "source_url"):
                assert fixture[field] in matching_text, matching_text

        existing_entity_without_candidates = list_groups(database, "Taylor Morgan")
        assert existing_entity_without_candidates == [], existing_entity_without_candidates
        existing_entity_text = list_groups_text(database, "Taylor Morgan")
        assert "实体“Taylor Morgan”有 1 条关联记忆" in existing_entity_text, existing_entity_text
        assert "但没有找到达到相似度阈值" in existing_entity_text, existing_entity_text

        absent_entity = list_groups(database, "Entity Not In Database")
        assert absent_entity == [], absent_entity
        absent_entity_text = list_groups_text(database, "Entity Not In Database")
        assert "没有找到关联实体“Entity Not In Database”的记忆" in absent_entity_text, absent_entity_text

        after_snapshot = snapshot_database(database)
        assert after_snapshot == before_snapshot, {
            "before": before_snapshot,
            "after": after_snapshot,
        }
        assert database.read_bytes() == before_bytes, "查询修改了输入数据库文件"

    print(
        "Memory review smoke check passed: JSON and text entity states, "
        "and read-only state."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
