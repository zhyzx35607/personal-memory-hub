"""Exercise topic handoff packs through the real CLI subprocess."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
KEYWORD = "topic-handoff-pytest-cedar-742"
NO_MATCH_KEYWORD = "missing-topic-handoff-pytest-cedar-742"
NO_MATCH_NOTICE = "没有找到符合条件的记忆。"


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
        timeout=30,
    )


def database_snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def unescape_markdown(value: str) -> str:
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", value)


def add_memory(
    store: MemoryStore,
    *,
    title: str,
    content: str,
    source_url: str,
    created_at: str,
) -> int:
    return int(
        store.add(
            content,
            title=title,
            source_url=source_url,
            created_at=created_at,
        )["id"]
    )


def seed_topic_memories(database: Path) -> dict[str, int]:
    store = MemoryStore(database)
    try:
        return {
            "release": add_memory(
                store,
                title="Selected release plan",
                content=f"Complete selected release plan for {KEYWORD}.",
                source_url="https://example.test/topic-handoff/release-plan",
                created_at="2026-12-01T09:30:00+00:00",
            ),
            "rollout": add_memory(
                store,
                title="Selected rollout checklist",
                content=f"Complete selected rollout checklist for {KEYWORD}.",
                source_url="https://example.test/topic-handoff/rollout-checklist",
                created_at="2026-12-02T14:45:10+00:00",
            ),
            "private": add_memory(
                store,
                title="Unselected private candidate",
                content=f"Private unselected candidate for {KEYWORD}.",
                source_url="https://example.test/topic-handoff/private-candidate",
                created_at="2026-12-03T20:05:30+00:00",
            ),
            "unrelated": add_memory(
                store,
                title="Unrelated note",
                content="Unrelated note that must never enter this topic pack.",
                source_url="https://example.test/topic-handoff/unrelated",
                created_at="2026-12-04T08:00:00+00:00",
            ),
        }
    finally:
        store.close()


def test_topic_pack_previews_candidates_without_exporting_or_mutating_database(
    tmp_path: Path,
) -> None:
    database = tmp_path / "topic-preview.sqlite3"
    output = tmp_path / "handoff" / "preview.md"
    identifiers = seed_topic_memories(database)
    before_preview = database_snapshot(database)

    preview = run_cli(database, "topic-pack", KEYWORD)

    assert preview.returncode == 0, preview.stderr
    assert str(identifiers["release"]) in preview.stdout
    assert str(identifiers["rollout"]) in preview.stdout
    assert str(identifiers["private"]) in preview.stdout
    assert "Selected release plan" in preview.stdout
    assert "Selected rollout checklist" in preview.stdout
    assert "Unselected private candidate" in preview.stdout
    assert "匹配片段（检索摘录，非摘要）" in preview.stdout
    assert "Unrelated note" not in preview.stdout
    assert not output.exists()
    assert database_snapshot(database) == before_preview


def test_topic_pack_exports_only_explicitly_selected_candidate_ids(
    tmp_path: Path,
) -> None:
    database = tmp_path / "topic-export.sqlite3"
    output = tmp_path / "handoff" / "selected-topic.md"
    identifiers = seed_topic_memories(database)
    before_export = database_snapshot(database)

    exported = run_cli(
        database,
        "topic-pack",
        KEYWORD,
        "--id",
        str(identifiers["release"]),
        "--id",
        str(identifiers["rollout"]),
        "--out",
        str(output),
    )

    assert exported.returncode == 0, exported.stderr
    assert output.is_file()
    markdown = unescape_markdown(output.read_text(encoding="utf-8"))
    for expected in (
        f"Complete selected release plan for {KEYWORD}.",
        f"Complete selected rollout checklist for {KEYWORD}.",
        "## Selected release plan",
        "## Selected rollout checklist",
        "https://example.test/topic-handoff/release-plan",
        "https://example.test/topic-handoff/rollout-checklist",
        "2026-12-01T09:30:00+00:00",
        "2026-12-02T14:45:10+00:00",
    ):
        assert expected in markdown
    assert "**ID：**" not in markdown
    assert "**ID:**" not in markdown
    assert "**标签：**" not in markdown
    assert "**Tags:**" not in markdown
    for excluded in (
        "Private unselected candidate",
        "https://example.test/topic-handoff/private-candidate",
        "Unrelated note that must never enter this topic pack.",
        "https://example.test/topic-handoff/unrelated",
    ):
        assert excluded not in markdown
    assert database_snapshot(database) == before_export


def test_topic_pack_rejects_selected_id_outside_candidates_without_export(
    tmp_path: Path,
) -> None:
    database = tmp_path / "topic-invalid-selection.sqlite3"
    output = tmp_path / "handoff" / "invalid-selection.md"
    identifiers = seed_topic_memories(database)
    before_export = database_snapshot(database)

    rejected = run_cli(
        database,
        "topic-pack",
        KEYWORD,
        "--id",
        str(identifiers["unrelated"]),
        "--out",
        str(output),
    )

    assert rejected.returncode != 0
    assert "invalid choice: 'topic-pack'" not in rejected.stderr
    assert rejected.stderr
    assert not output.exists()
    assert database_snapshot(database) == before_export


def test_topic_pack_requires_output_only_after_selection(tmp_path: Path) -> None:
    database = tmp_path / "topic-output-required.sqlite3"
    identifiers = seed_topic_memories(database)
    before_export = database_snapshot(database)

    selected_without_output = run_cli(
        database,
        "topic-pack",
        KEYWORD,
        "--id",
        str(identifiers["release"]),
    )

    assert selected_without_output.returncode == 2
    assert "请使用 --out 指定 Markdown 输出文件" in selected_without_output.stderr
    assert database_snapshot(database) == before_export


def test_topic_pack_no_match_reports_notice_without_export_or_mutation(
    tmp_path: Path,
) -> None:
    database = tmp_path / "topic-no-match.sqlite3"
    output = tmp_path / "handoff" / "no-match.md"
    seed_topic_memories(database)
    before_export = database_snapshot(database)

    no_match = run_cli(database, "topic-pack", NO_MATCH_KEYWORD)

    assert no_match.returncode == 0, no_match.stderr
    assert NO_MATCH_NOTICE in no_match.stdout + no_match.stderr
    assert "更换主题关键词后重试" in no_match.stdout
    assert not output.exists()
    assert database_snapshot(database) == before_export


def test_topic_pack_uses_corrected_memory_and_omits_outdated_fact(
    tmp_path: Path,
) -> None:
    database = tmp_path / "topic-corrected-memory.sqlite3"
    output = tmp_path / "handoff" / "corrected-topic.md"
    store = MemoryStore(database)
    original = store.add(
        "The cedar launch will happen at East Gate on Friday.",
        title="Cedar launch location",
        source_url="https://example.test/cedar-launch",
    )
    store.close()
    corrected_content = "The cedar launch will happen at West Gate on Friday."

    corrected = run_cli(
        database,
        "correct",
        "cedar launch",
        input_text=f"1\n{corrected_content}\n是\n",
    )

    assert corrected.returncode == 0, corrected.stderr
    assert "更正已保存。" in corrected.stdout

    preview = run_cli(database, "topic-pack", "cedar launch")
    assert preview.returncode == 0, preview.stderr
    assert corrected_content in preview.stdout
    assert "East Gate" not in preview.stdout

    current_store = MemoryStore(database)
    try:
        current_memories = current_store.search("cedar launch", limit=None)
    finally:
        current_store.close()
    assert len(current_memories) == 1
    assert current_memories[0]["id"] != original["id"]

    exported = run_cli(
        database,
        "topic-pack",
        "cedar launch",
        "--id",
        str(current_memories[0]["id"]),
        "--out",
        str(output),
    )
    assert exported.returncode == 0, exported.stderr
    markdown = unescape_markdown(output.read_text(encoding="utf-8"))
    assert corrected_content in markdown
    assert "East Gate" not in markdown

    outdated = run_cli(database, "topic-pack", "East Gate")
    assert outdated.returncode == 0, outdated.stderr
    assert NO_MATCH_NOTICE in outdated.stdout
