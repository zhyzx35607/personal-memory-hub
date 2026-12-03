"""End-to-end checks for searchable conversation imports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from memory_hub.conversation_import import load_conversations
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


def test_jsonl_preview_selection_search_and_open_context(tmp_path: Path) -> None:
    database = tmp_path / "jsonl.sqlite3"
    archive = ROOT / "examples" / "conversations.jsonl"

    preview = run_cli(database, "import-chat", "preview", str(archive))
    assert preview.returncode == 0, preview.stderr
    assert "sensor-planning  Garden sensor planning" in preview.stdout
    assert "unicode-recipe  Tea and citrus" in preview.stdout
    assert "user: Let's save the phrase: 今日は柚子茶" in preview.stdout
    conversations = load_conversations(archive)
    unicode_conversation = conversations[1]
    assert all("create_time" not in message for message in unicode_conversation["messages"])

    applied = run_cli(
        database,
        "import-chat",
        "apply",
        str(archive),
        "--conversation",
        "sensor-planning",
        "--conversation",
        "unicode-recipe",
        "--json",
    )
    assert applied.returncode == 0, applied.stderr
    summary = json.loads(applied.stdout)
    assert summary["imported_count"] == 2
    assert len(MemoryStore(database).search("basil bed")) == 1

    found = run_cli(database, "search", "rainy afternoon", "--json")
    assert found.returncode == 0, found.stderr
    card = json.loads(found.stdout)[0]
    assert card["title"] == "Tea and citrus"
    opened = run_cli(database, "show", str(card["id"]), "--json")
    assert opened.returncode == 0, opened.stderr
    record = json.loads(opened.stdout)
    assert "user:\nLet's save the phrase: 今日は柚子茶を飲みます" in record["content"]
    assert "[None]" not in record["content"]

    selected_database = tmp_path / "selected.sqlite3"
    selected = run_cli(
        selected_database,
        "import-chat",
        "apply",
        str(archive),
        "--conversation",
        "unicode-recipe",
        "--json",
    )
    assert selected.returncode == 0, selected.stderr
    assert json.loads(selected.stdout)["imported_count"] == 1
    assert MemoryStore(selected_database).search("basil bed") == []


def test_chatgpt_branch_preview_apply_search_and_open_context(tmp_path: Path) -> None:
    database = tmp_path / "chatgpt.sqlite3"
    archive = ROOT / "examples" / "chatgpt-export.json"

    preview = run_cli(database, "import-chat", "preview", str(archive))
    assert preview.returncode == 0, preview.stderr
    assert "branch assistant-current (current)" in preview.stdout
    assert "branch assistant-alternative" in preview.stdout

    applied = run_cli(
        database,
        "import-chat",
        "apply",
        str(archive),
        "--conversation",
        "chatgpt-demo-branch",
        "--branch",
        "chatgpt-demo-branch=assistant-alternative",
        "--json",
    )
    assert applied.returncode == 0, applied.stderr
    summary = json.loads(applied.stdout)
    memory_id = summary["conversations"][0]["memory_id"]

    found = run_cli(database, "search", "Rainmark casing easier clean", "--json")
    assert found.returncode == 0, found.stderr
    assert json.loads(found.stdout)[0]["id"] == memory_id
    opened = run_cli(database, "show", str(memory_id), "--json")
    assert opened.returncode == 0, opened.stderr
    content = json.loads(opened.stdout)["content"]
    assert "Branch: assistant-alternative" in content
    assert "[2025-03-01T08:05:00+00:00] assistant" in content
    assert "Choose the Rainmark sensor" in content
    assert "Choose the Fieldnote sensor" not in content
