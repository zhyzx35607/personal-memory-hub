"""Exercise graph browsing through the real memory-hub subprocess CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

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


def test_links_browse_shows_multilevel_paths_as_json_and_text(tmp_path: Path) -> None:
    database = tmp_path / "memory-graph.sqlite3"
    store = MemoryStore(database)
    records = [
        store.add("Starting note", title="起点"),
        store.add("First linked note", title="第一层"),
        store.add("Second linked note", title="第二层"),
        store.add("Third linked note", title="第三层"),
    ]
    for source, target in zip(records, records[1:]):
        store.add_knowledge_link(source["id"], target["id"])
    store.close()

    start_id = records[0]["id"]
    first_id, second_id, third_id = (record["id"] for record in records[1:])
    json_result = run_cli(database, "links", "browse", str(start_id), "--json")

    assert json_result.returncode == 0, json_result.stderr
    assert json.loads(json_result.stdout) == [
        {"id": first_id, "title": "第一层", "depth": 1, "path": [start_id, first_id]},
        {
            "id": second_id,
            "title": "第二层",
            "depth": 2,
            "path": [start_id, first_id, second_id],
        },
    ]

    text_result = run_cli(database, "links", "browse", str(start_id), "--depth", "3")

    assert text_result.returncode == 0, text_result.stderr
    lines = text_result.stdout.splitlines()
    assert lines[0].startswith(f"#{first_id}  第一层")
    assert f"路径：#{start_id} → #{first_id}" in lines[0]
    assert lines[1].startswith(f"  #{second_id}  第二层")
    assert f"路径：#{start_id} → #{first_id} → #{second_id}" in lines[1]
    assert lines[2].startswith(f"    #{third_id}  第三层")
    assert f"路径：#{start_id} → #{first_id} → #{second_id} → #{third_id}" in lines[2]


def test_links_browse_reports_empty_graph_and_missing_root_in_chinese(
    tmp_path: Path,
) -> None:
    database = tmp_path / "empty-memory-graph.sqlite3"
    store = MemoryStore(database)
    root = store.add("Unlinked note", title="孤立记忆")
    store.close()

    empty_text = run_cli(database, "links", "browse", str(root["id"]))
    assert empty_text.returncode == 0, empty_text.stderr
    assert "没有关联记忆" in empty_text.stdout

    empty_json = run_cli(database, "links", "browse", str(root["id"]), "--json")
    assert empty_json.returncode == 0, empty_json.stderr
    assert json.loads(empty_json.stdout) == []

    missing = run_cli(database, "links", "browse", "999999")
    assert missing.returncode == 1
    assert "错误：没有找到记忆 #999999。" in missing.stderr
