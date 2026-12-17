import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from memory_hub import cli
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


def test_review_queue_lists_pending_memories_and_json(tmp_path: Path) -> None:
    database = tmp_path / "review-queue.sqlite3"
    store = MemoryStore(database)
    first = store.add("Review the release checklist", tags=["work", "release"])
    second = store.add("Try the new recipe", tags=["home"])
    store.mark_memory_reviewed(second["id"])
    store.close()

    listed = run_cli(database, "review-queue")
    assert listed.returncode == 0, listed.stderr
    assert f"记忆 #{first['id']}" in listed.stdout
    assert "正文：Review the release checklist" in listed.stdout
    assert "标签：release, work" in listed.stdout
    assert f"创建时间：{first['created_at']}" in listed.stdout
    assert "Try the new recipe" not in listed.stdout

    as_json = run_cli(database, "review-queue", "--json")
    assert as_json.returncode == 0, as_json.stderr
    records = json.loads(as_json.stdout)
    assert [record["id"] for record in records] == [first["id"]]


def test_review_queue_empty_state_is_chinese(tmp_path: Path) -> None:
    result = run_cli(tmp_path / "empty.sqlite3", "review-queue")

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "没有待整理的记忆。"


class _InteractiveStdin(StringIO):
    def isatty(self) -> bool:
        return True


def test_review_queue_interactively_keeps_or_removes_memories(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    database = tmp_path / "interactive-review-queue.sqlite3"
    store = MemoryStore(database)
    kept = store.add("Keep this memory")
    removed = store.add("Remove this memory")
    store.close()

    monkeypatch.setattr(cli.sys, "stdin", _InteractiveStdin("k\nr\n"))

    assert cli.main(["--db", str(database), "review-queue"]) == 0

    output = capsys.readouterr().out
    assert f"已保留记忆 #{kept['id']}" in output
    assert f"已删除记忆 #{removed['id']}" in output
    store = MemoryStore(database)
    assert store.get(kept["id"])["reviewed_at"] is not None
    assert store.get(removed["id"]) is None
    store.close()
