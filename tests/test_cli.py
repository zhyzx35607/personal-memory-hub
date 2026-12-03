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


def test_fts_tags_edit_and_delete(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memories.sqlite3")
    note = store.add("The staging deploy window is Tuesday at 10", tags=["work", "release"])

    found = store.search("staging deploy", tags=["work"], limit=10)
    assert [item["id"] for item in found] == [note["id"]]
    note_date = note["created_at"][:10]
    date_matches = store.search("staging", after=note_date, before=note_date)
    assert [item["id"] for item in date_matches] == [note["id"]]
    assert store.search("staging", before="1900-01-01") == []
    assert store.search("staging", tag="unknown") == []

    edited = store.edit(note["id"], content="The production review is Friday", tags=["work"])
    assert edited is not None
    assert store.search("staging") == []
    assert [item["id"] for item in store.search("production", tag="work")] == [note["id"]]

    assert store.delete(note["id"])
    assert store.get(note["id"]) is None
    assert store.search("production") == []


def test_cli_add_search_edit_delete_persist_between_processes(tmp_path: Path) -> None:
    database = tmp_path / "persistent.sqlite3"

    added = run_cli(database, "add", "The staging deploy is Tuesday", "--tag", "work", "--json")
    assert added.returncode == 0, added.stderr
    note_id = json.loads(added.stdout)["id"]
    shown_text = run_cli(database, "show", str(note_id))
    assert shown_text.returncode == 0
    assert "The staging deploy is Tuesday" in shown_text.stdout

    searched = run_cli(database, "search", "staging", "--tag", "work", "--json")
    assert searched.returncode == 0, searched.stderr
    assert json.loads(searched.stdout)[0]["id"] == note_id

    edited = run_cli(database, "edit", str(note_id), "The deploy window moved to Wednesday", "--json")
    assert edited.returncode == 0, edited.stderr
    shown = run_cli(database, "show", str(note_id), "--json")
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["content"] == "The deploy window moved to Wednesday"

    deleted = run_cli(database, "delete", str(note_id), "--json")
    assert deleted.returncode == 0, deleted.stderr
    assert json.loads(deleted.stdout) == {"id": note_id, "deleted": True}
    assert json.loads(run_cli(database, "search", "deploy", "--json").stdout) == []


def test_cli_timeline_search_filters_linked_records(tmp_path: Path) -> None:
    database = tmp_path / "timeline.sqlite3"
    store = MemoryStore(database)
    match = store.add("The launch decision is to ship Friday", tags=["release"], title="Launch decision",
                      people=["Ada"], project="demo")
    nearby = store.add("Review the launch checklist", title="Launch checklist", project="demo")

    searched = run_cli(database, "search", "launch decision", "--project", "demo", "--person", "Ada",
                       "--tag", "release", "--timeline", "--json")

    assert searched.returncode == 0, searched.stderr
    payload = json.loads(searched.stdout)
    assert payload["count"] == 1
    card = payload["groups"][0]["results"][0]
    assert card["id"] == match["id"]
    assert card["matched_terms"] == ["launch", "decision"]
    assert card["source_action"]["href"] == f"/records/{match['id']}"
    assert card["neighbors"][0]["id"] == nearby["id"]


def test_markdown_import_keeps_body_and_reads_frontmatter(tmp_path: Path) -> None:
    source = tmp_path / "notes"
    source.mkdir()
    (source / "deploy.md").write_text(
        "---\ntitle: Deployment notes\ntags: [work, release]\n---\n"
        "# Deployments\nThe staging window is Tuesday.\n",
        encoding="utf-8",
    )
    store = MemoryStore(tmp_path / "import.sqlite3")

    imported = store.import_markdown(source)

    assert len(imported) == 1
    assert imported[0]["title"] == "Deployment notes"
    assert imported[0]["tags"] == ["release", "work"]
    assert "# Deployments" in imported[0]["content"]
    assert [item["id"] for item in store.search("Tuesday")] == [imported[0]["id"]]
