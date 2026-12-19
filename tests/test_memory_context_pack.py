from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from memory_hub.memory_context_pack import filter_memories, render_memory_context_pack
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
    )


def memory_snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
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


def api_request(url: str) -> tuple[int, object]:
    try:
        with urlopen(Request(url, method="GET")) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


@pytest.fixture
def memory_pack_api(tmp_path: Path):
    store = MemoryStore(tmp_path / "memory-context-pack.sqlite3")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", store
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_filter_memories_includes_expiry_bounds_and_does_not_mutate_store(
    tmp_path: Path,
) -> None:
    database = tmp_path / "filtered-memories.sqlite3"
    store = MemoryStore(database)
    first = store.add(
        "Roadmap review at the inclusive start.",
        title="Start date",
        tags=["planning"],
        source_file="meeting-notes.md",
        expires_on="2025-06-01",
    )
    last = store.add(
        "Roadmap review at the inclusive end.",
        title="End date",
        tags=["planning"],
        source_file="meeting-notes.md",
        expires_on="2025-06-30",
    )
    store.add(
        "Roadmap review without an expiry.",
        tags=["planning"],
        source_file="meeting-notes.md",
    )
    store.add(
        "Roadmap review with another tag.",
        tags=["personal"],
        source_file="meeting-notes.md",
        expires_on="2025-06-15",
    )
    before = memory_snapshot(database)

    selected = filter_memories(
        store,
        keyword="roadmap",
        tag="planning",
        source="meeting",
        expires_from="2025-06-01",
        expires_to="2025-06-30",
    )

    assert {record["id"] for record in selected} == {first["id"], last["id"]}
    assert all(record["source"] == "meeting-notes.md" for record in selected)
    assert all(record["tags"] == ["planning"] for record in selected)
    assert memory_snapshot(database) == before
    store.close()


def test_expiry_filter_runs_before_search_limit(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "many-filtered-memories.sqlite3")
    target = store.add(
        "Capacity planning candidate.",
        expires_on="2025-06-15",
    )
    with sqlite3.connect(store.db_path) as connection:
        connection.executemany(
            """INSERT INTO notes(title, content, created_at, updated_at, expires_on)
               VALUES (NULL, ?, ?, ?, NULL)""",
            [
                (
                    "Capacity planning candidate.",
                    target["created_at"],
                    target["updated_at"],
                )
                for _ in range(501)
            ],
        )

    selected = filter_memories(
        store,
        keyword="capacity",
        expires_from="2025-06-01",
        expires_to="2025-06-30",
        limit=1,
    )

    assert [record["id"] for record in selected] == [target["id"]]
    store.close()


def test_context_pack_rendering_preserves_json_metadata_and_markdown_content() -> None:
    record = {
        "id": 7,
        "title": "Roadmap [draft] | #1",
        "content": "Roadmap details with **emphasis**.",
        "tags": ["planning", "team"],
        "source_file": "meeting-notes.md",
        "created_at": "2025-05-01T10:00:00+00:00",
        "updated_at": "2025-05-02T10:00:00+00:00",
        "expires_on": "2025-06-01",
    }

    json_output = render_memory_context_pack([record], "json")
    decoded = json.loads(json_output)
    assert decoded == [
        {
            "id": 7,
            "title": "Roadmap [draft] | #1",
            "content": "Roadmap details with **emphasis**.",
            "tags": ["planning", "team"],
            "record_type": None,
            "source": "meeting-notes.md",
            "source_url": None,
            "source_file": "meeting-notes.md",
            "source_conversation_id": None,
            "source_conversation_branch": None,
            "created_at": "2025-05-01T10:00:00+00:00",
            "updated_at": "2025-05-02T10:00:00+00:00",
            "expires_on": "2025-06-01",
        }
    ]

    markdown = render_memory_context_pack([record])
    assert r"## Roadmap \[draft\] \| \#1" in markdown
    assert r"**更新时间：** 2025\-05\-02T10:00:00\+00:00" in markdown
    assert r"**到期日期：** 2025\-06\-01" in markdown
    assert "Roadmap details with **emphasis**." in markdown
    assert "meeting\\-notes\\.md" in markdown
    assert json.loads(render_memory_context_pack([], "json")) == []
    assert "没有找到符合条件的记忆。" in render_memory_context_pack([])


def test_context_pack_markdown_labels_missing_source_in_chinese() -> None:
    markdown = render_memory_context_pack(
        [{"id": 8, "title": "Unattributed note", "content": "Keep this context."}]
    )

    assert "- **来源：** 未记录" in markdown


def test_cli_saves_and_reuses_filters_as_read_only_json(tmp_path: Path) -> None:
    database = tmp_path / "cli-memories.sqlite3"
    store = MemoryStore(database)
    matching = store.add(
        "Roadmap for the research team.",
        title="Research roadmap",
        tags=["research"],
        source_url="https://example.test/roadmap",
        expires_on="2025-06-30",
    )
    store.add(
        "Roadmap with the wrong tag.",
        tags=["personal"],
        source_url="https://example.test/roadmap",
        expires_on="2025-06-30",
    )
    config_path = tmp_path / "filters.json"
    before = memory_snapshot(database)
    store.close()

    saved = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "roadmap",
        "--tag",
        "research",
        "--source",
        "example.test",
        "--expires-from",
        "2025-06-01",
        "--expires-to",
        "2025-06-30",
        "--limit",
        "5",
        "--format",
        "json",
        "--save-config",
        str(config_path),
    )

    assert saved.returncode == 0, saved.stderr
    expected_config = {
        "keyword": "roadmap",
        "tag": "research",
        "source": "example.test",
        "expires_from": "2025-06-01",
        "expires_to": "2025-06-30",
        "limit": 5,
    }
    assert json.loads(config_path.read_text(encoding="utf-8")) == expected_config
    saved_records = json.loads(saved.stdout)
    assert [record["id"] for record in saved_records] == [matching["id"]]
    assert saved_records[0]["source"] == "https://example.test/roadmap"
    assert saved_records[0]["expires_on"] == "2025-06-30"

    loaded = run_cli(
        database,
        "pack",
        "--load-config",
        str(config_path),
        "--format",
        "json",
    )

    assert loaded.returncode == 0, loaded.stderr
    assert json.loads(loaded.stdout) == saved_records
    assert memory_snapshot(database) == before

    overwritten = run_cli(
        database,
        "memory",
        "pack",
        "--load-config",
        str(config_path),
        "--out",
        str(config_path),
    )

    assert overwritten.returncode == 2
    assert "输出文件不能与筛选条件文件相同" in overwritten.stderr
    assert json.loads(config_path.read_text(encoding="utf-8")) == expected_config


def test_cli_previews_and_exports_copyable_markdown_with_source_and_empty_hint(
    tmp_path: Path,
) -> None:
    database = tmp_path / "markdown-context-pack.sqlite3"
    store = MemoryStore(database)
    memory = store.add(
        "Calibration notes for the river sensor.",
        title="River sensor notes",
        source_url="https://source.test/river-sensor",
    )
    before = memory_snapshot(database)
    store.close()

    preview = run_cli(database, "memory", "pack", "--keyword", "river sensor")

    assert preview.returncode == 0, preview.stderr
    assert f"- **ID：** {memory['id']}" in preview.stdout
    assert "- **来源（网址）：** https://source\\.test/river\\-sensor" in preview.stdout
    assert "Calibration notes for the river sensor." in preview.stdout

    output_path = tmp_path / "river-sensor-context.md"
    exported = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "river sensor",
        "--out",
        str(output_path),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = output_path.read_text(encoding="utf-8")
    assert f"- **ID：** {memory['id']}" in markdown
    assert "- **来源（网址）：** https://source\\.test/river\\-sensor" in markdown
    assert "Calibration notes for the river sensor." in markdown
    assert memory_snapshot(database) == before

    empty = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "missing-river-context",
    )

    assert empty.returncode == 0, empty.stderr
    assert "没有找到符合条件的记忆。" in empty.stdout


def test_memory_pack_uses_corrected_memory_and_omits_outdated_fact(tmp_path: Path) -> None:
    database = tmp_path / "corrected-memory-context-pack.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "The planning team meets at East Gate on Friday.",
        title="Planning meetup",
        tags=["planning"],
        source_url="https://example.test/planning-meetup",
    )
    store.close()
    corrected_content = "The planning team meets at West Gate on Friday."

    corrected = run_cli(
        database,
        "correct",
        "planning team meets",
        input_text=f"1\n{corrected_content}\n是\n",
    )

    assert corrected.returncode == 0, corrected.stderr
    assert "更正已保存。" in corrected.stdout

    current_pack = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "West Gate",
        "--format",
        "json",
    )
    assert current_pack.returncode == 0, current_pack.stderr
    current_records = json.loads(current_pack.stdout)
    assert len(current_records) == 1
    assert current_records[0]["id"] != original["id"]
    assert current_records[0]["content"] == corrected_content
    assert current_records[0]["tags"] == ["planning"]
    assert current_records[0]["source_url"] == "https://example.test/planning-meetup"

    outdated_pack = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "East Gate",
        "--format",
        "json",
    )
    assert outdated_pack.returncode == 0, outdated_pack.stderr
    assert json.loads(outdated_pack.stdout) == []


@pytest.mark.parametrize(
    "config_text",
    [
        "not json",
        "[]",
        '{"unknown": true}',
        '{"limit": true}',
        '{"expires_from": "2025-02-30"}',
    ],
)
def test_cli_rejects_invalid_saved_filters_without_mutating_database(
    tmp_path: Path, config_text: str
) -> None:
    database = tmp_path / "invalid-config.sqlite3"
    store = MemoryStore(database)
    store.add("Roadmap to preserve.", tags=["planning"], expires_on="2025-06-01")
    before = memory_snapshot(database)
    store.close()
    config_path = tmp_path / "invalid.json"
    config_path.write_text(config_text, encoding="utf-8")

    result = run_cli(database, "memory", "pack", "--load-config", str(config_path))

    assert result.returncode == 2
    assert "错误：" in result.stderr
    if config_text == "not json":
        assert "筛选条件文件不是有效的 JSON" in result.stderr
    assert memory_snapshot(database) == before


def test_cli_reports_empty_json_result_in_chinese_without_corrupting_json(
    tmp_path: Path,
) -> None:
    database = tmp_path / "empty-json.sqlite3"
    result = run_cli(
        database,
        "memory",
        "pack",
        "--keyword",
        "no-such-memory-context-pack",
        "--format",
        "json",
    )

    assert result.returncode == 0
    assert json.loads(result.stdout) == []
    assert "没有找到符合条件的记忆。" in result.stderr


@pytest.mark.parametrize(
    "arguments",
    [
        ("--limit", "0"),
        ("--expires-from", "2025-02-30"),
        ("--expires-from", "2025-06-30", "--expires-to", "2025-06-01"),
        ("--tag", " "),
    ],
)
def test_cli_rejects_invalid_filters_without_mutating_database(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    database = tmp_path / "invalid-filter.sqlite3"
    store = MemoryStore(database)
    store.add("Roadmap to preserve.", tags=["planning"], expires_on="2025-06-01")
    before = memory_snapshot(database)
    store.close()

    result = run_cli(database, "pack", *arguments)

    assert result.returncode == 2
    assert memory_snapshot(database) == before


def test_memory_pack_api_filters_exports_json_and_rejects_bad_ranges(
    memory_pack_api,
) -> None:
    base, store = memory_pack_api
    first = store.add(
        "Roadmap review at the inclusive start.",
        title="Start date",
        tags=["planning"],
        source_file="meeting-notes.md",
        expires_on="2025-06-01",
    )
    last = store.add(
        "Roadmap review at the inclusive end.",
        title="End date",
        tags=["planning"],
        source_file="meeting-notes.md",
        expires_on="2025-06-30",
    )
    store.add(
        "Roadmap review without an expiry.",
        tags=["planning"],
        source_file="meeting-notes.md",
    )
    database = Path(store.db_path)
    before = memory_snapshot(database)
    query = urlencode(
        {
            "keyword": "roadmap",
            "tag": "planning",
            "source": "meeting",
            "expires_from": "2025-06-01",
            "expires_to": "2025-06-30",
            "format": "json",
        }
    )

    status, records = api_request(f"{base}/api/memory-pack?{query}")

    assert status == 200
    assert {record["id"] for record in records} == {first["id"], last["id"]}
    assert all(record["source"] == "meeting-notes.md" for record in records)
    assert memory_snapshot(database) == before

    status, error = api_request(
        f"{base}/api/memory-pack?{urlencode({'expires_from': '2025-06-30', 'expires_to': '2025-06-01'})}"
    )
    assert status == 400
    assert "error" in error

