"""Exercise read-only version history and diffs through the subprocess CLI."""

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
ORIGINAL = "versionhistory entrance notice.\nOpen at 08:00."
INTERMEDIATE = "versionhistory entrance notice.\nOpen at 09:00."
CURRENT = "versionhistory entrance notice.\nOpen at 10:00."
UNRELATED = "An independent entrance notice."


def run_cli(
    database: Path,
    *arguments: str,
    common_options_after: bool = False,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    database_options = ["--db", str(database)]
    command = [sys.executable, "-m", "memory_hub"]
    if common_options_after:
        command.extend([*arguments, *database_options])
    else:
        command.extend([*database_options, *arguments])
    return subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def create_history(database: Path) -> tuple[int, int, int, int]:
    store = MemoryStore(database)
    try:
        original = store.add(
            ORIGINAL,
            title="入口通知",
            tags=["出行"],
            source_url="https://example.org/entrance",
        )
        unrelated = store.add(
            UNRELATED,
            title="入口通知",
            tags=["出行"],
            source_url="https://example.org/entrance",
        )
        intermediate = store.create_correction(original["id"], INTERMEDIATE)
        assert intermediate is not None
        current = store.create_correction(intermediate["id"], CURRENT)
        assert current is not None
        return (
            int(original["id"]),
            int(intermediate["id"]),
            int(current["id"]),
            int(unrelated["id"]),
        )
    finally:
        store.close()


def test_history_from_any_version_is_ordered_scoped_and_read_only(tmp_path: Path) -> None:
    database = tmp_path / "history.sqlite3"
    original_id, intermediate_id, current_id, unrelated_id = create_history(database)
    before_queries = database.read_bytes()

    for version_id in (original_id, intermediate_id, current_id):
        result = run_cli(database, "--json", "history", str(version_id))

        assert result.returncode == 0, result.stderr
        history = json.loads(result.stdout)
        assert [version["id"] for version in history] == [
            original_id,
            intermediate_id,
            current_id,
        ]
        assert [version["content"] for version in history] == [ORIGINAL, INTERMEDIATE, CURRENT]
        assert [version["is_current"] for version in history] == [False, False, True]
        assert [version["supersedes_id"] for version in history] == [
            None,
            original_id,
            intermediate_id,
        ]
        assert UNRELATED not in result.stdout

    text = run_cli(database, "history", str(intermediate_id), common_options_after=True)
    assert text.returncode == 0, text.stderr
    assert "版本 1/3（已被取代）" in text.stdout
    assert "版本 3/3（当前版本）" in text.stdout
    assert "来源网址：https://example.org/entrance" in text.stdout
    assert "标签：出行" in text.stdout
    assert "创建时间：" in text.stdout
    assert "更正时间：" in text.stdout
    assert text.stdout.index(ORIGINAL) < text.stdout.index(INTERMEDIATE)
    assert text.stdout.index(INTERMEDIATE) < text.stdout.index(CURRENT)

    unrelated = run_cli(database, "history", str(unrelated_id), "--json")
    assert unrelated.returncode == 0, unrelated.stderr
    assert [version["id"] for version in json.loads(unrelated.stdout)] == [unrelated_id]
    assert ORIGINAL not in unrelated.stdout
    assert database.read_bytes() == before_queries


def test_history_follows_correction_links_when_timestamps_are_out_of_order(
    tmp_path: Path,
) -> None:
    database = tmp_path / "out-of-order-history.sqlite3"
    original_id, intermediate_id, current_id, _ = create_history(database)
    with sqlite3.connect(database) as connection:
        connection.executemany(
            "UPDATE notes SET created_at = ? WHERE id = ?",
            [
                ("2030-01-01T00:00:00+00:00", original_id),
                ("2020-01-01T00:00:00+00:00", intermediate_id),
                ("2010-01-01T00:00:00+00:00", current_id),
            ],
        )

    result = run_cli(database, "history", str(intermediate_id), "--json")

    assert result.returncode == 0, result.stderr
    history = json.loads(result.stdout)
    assert [version["id"] for version in history] == [
        original_id,
        intermediate_id,
        current_id,
    ]
    assert [version["is_current"] for version in history] == [False, False, True]

    text = run_cli(database, "history", str(original_id))

    assert text.returncode == 0, text.stderr
    assert "按更正顺序从旧到新" in text.stdout
    assert "版本 1/3（已被取代）" in text.stdout
    assert "版本 3/3（当前版本）" in text.stdout
    assert f"后续由 #{intermediate_id} 更正" in text.stdout
    assert f"后续由 #{current_id} 更正" in text.stdout
    assert text.stdout.index(ORIGINAL) < text.stdout.index(INTERMEDIATE)
    assert text.stdout.index(INTERMEDIATE) < text.stdout.index(CURRENT)

    correction = run_cli(database, "correct", "--id", str(original_id))

    assert correction.returncode != 0
    assert f"该版本已被取代；请更正当前版本 #{current_id}" in correction.stderr
    assert "Traceback" not in correction.stderr


def test_diff_compares_selected_nonadjacent_versions_in_json_and_text(tmp_path: Path) -> None:
    database = tmp_path / "diff.sqlite3"
    original_id, _, current_id, _ = create_history(database)
    before_queries = database.read_bytes()

    result = run_cli(
        database,
        "diff",
        str(original_id),
        str(current_id),
        "--json",
        common_options_after=True,
    )

    assert result.returncode == 0, result.stderr
    diff = json.loads(result.stdout)
    assert diff["before"]["id"] == original_id
    assert diff["before"]["content"] == ORIGINAL
    assert diff["before"]["is_current"] is False
    assert diff["after"]["id"] == current_id
    assert diff["after"]["content"] == CURRENT
    assert diff["after"]["is_current"] is True
    assert diff["current"]["id"] == current_id
    assert diff["changed"] is True
    assert "-Open at 08:00." in diff["unified_diff"]
    assert "+Open at 10:00." in diff["unified_diff"]

    text = run_cli(database, "diff", str(original_id), str(current_id))
    assert text.returncode == 0, text.stderr
    assert f"记忆正文差异：#{original_id} → #{current_id}" in text.stdout
    assert f"当前版本：#{current_id}" in text.stdout
    assert f"对比前：#{original_id}（已被取代）" in text.stdout
    assert f"对比后：#{current_id}（当前版本）" in text.stdout
    assert "-Open at 08:00." in text.stdout.splitlines()
    assert "+Open at 10:00." in text.stdout.splitlines()
    assert "Open at 09:00." not in text.stdout
    assert UNRELATED not in text.stdout
    assert database.read_bytes() == before_queries


def test_diff_supports_reverse_direction_without_mislabeling_version_age(tmp_path: Path) -> None:
    database = tmp_path / "reverse-diff.sqlite3"
    original_id, _, current_id, _ = create_history(database)

    result = run_cli(database, "diff", str(current_id), str(original_id))

    assert result.returncode == 0, result.stderr
    assert f"对比前：#{current_id}（当前版本）" in result.stdout
    assert f"对比后：#{original_id}（已被取代）" in result.stdout
    assert "-Open at 10:00." in result.stdout.splitlines()
    assert "+Open at 08:00." in result.stdout.splitlines()
    assert "较旧版本" not in result.stdout
    assert "较新版本" not in result.stdout


def test_diff_reports_unchanged_bodies_and_same_version(tmp_path: Path) -> None:
    database = tmp_path / "unchanged.sqlite3"
    _, _, current_id, _ = create_history(database)
    store = MemoryStore(database)
    try:
        unchanged = store.create_correction(current_id, CURRENT)
        assert unchanged is not None
        unchanged_id = int(unchanged["id"])
    finally:
        store.close()
    before_queries = database.read_bytes()

    for after_id in (current_id, unchanged_id):
        result = run_cli(database, "diff", str(current_id), str(after_id), "--json")

        assert result.returncode == 0, result.stderr
        diff = json.loads(result.stdout)
        assert diff["changed"] is False
        assert diff["unified_diff"] == []
        assert diff["current"]["id"] == unchanged_id
        text = run_cli(database, "diff", str(current_id), str(after_id))
        assert text.returncode == 0, text.stderr
        assert "两个版本的正文相同，没有差异。" in text.stdout
        assert "@@" not in text.stdout

    assert database.read_bytes() == before_queries


def test_diff_rejects_another_chain_even_when_source_and_title_match(tmp_path: Path) -> None:
    database = tmp_path / "unrelated.sqlite3"
    original_id, _, _, unrelated_id = create_history(database)
    before_query = database.read_bytes()

    result = run_cli(database, "diff", str(original_id), str(unrelated_id), "--json")

    assert result.returncode != 0
    assert "同一条记忆更正链" in result.stderr
    assert "Traceback" not in result.stderr
    assert ORIGINAL not in result.stdout
    assert UNRELATED not in result.stdout
    assert database.read_bytes() == before_query


@pytest.mark.parametrize(
    "arguments",
    [("history", "999999"), ("diff", "999999", "1"), ("diff", "1", "999999")],
)
def test_history_and_diff_report_missing_versions_without_writing(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    database = tmp_path / "missing-version.sqlite3"
    create_history(database)
    before_query = database.read_bytes()

    result = run_cli(database, *arguments)

    assert result.returncode != 0
    assert "未找到记忆 #999999" in result.stderr
    assert "Traceback" not in result.stderr
    assert database.read_bytes() == before_query


@pytest.mark.parametrize(
    "arguments",
    [
        ("history", "not-an-id"),
        ("history", "0"),
        ("diff", "not-an-id", "1"),
        ("diff", "1", "not-an-id"),
        ("diff", "-1", "1"),
        ("diff", "1", "0"),
    ],
)
def test_history_and_diff_reject_invalid_ids_before_opening_a_database(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    database = tmp_path / "must-not-be-created" / "memory.sqlite3"

    result = run_cli(database, *arguments)

    assert result.returncode == 2
    assert "记忆编号必须是正整数" in result.stderr
    assert "Traceback" not in result.stderr
    assert not database.parent.exists()


@pytest.mark.parametrize("arguments", [("history", "1"), ("diff", "1", "2")])
def test_history_and_diff_do_not_create_a_missing_database(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    database = tmp_path / "must-not-be-created" / "memory.sqlite3"

    result = run_cli(database, *arguments)

    assert result.returncode != 0
    assert "记忆数据库不存在" in result.stderr
    assert "Traceback" not in result.stderr
    assert not database.parent.exists()
