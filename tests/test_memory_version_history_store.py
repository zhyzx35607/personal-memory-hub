import sqlite3
from pathlib import Path

import pytest

from memory_hub.store import MemoryStore


def test_version_history_and_selected_body_diff_are_available_read_only(
    tmp_path: Path,
) -> None:
    database = tmp_path / "version-history.sqlite3"
    writer = MemoryStore(database)
    original = writer.add("Plan the launch.\nNotify the team.")
    first_correction = writer.create_correction(
        original["id"], "Plan the launch.\nNotify the support team."
    )
    assert first_correction is not None
    current = writer.create_correction(
        first_correction["id"], "Plan the launch.\nNotify the whole team."
    )
    assert current is not None
    writer.close()
    database_before_queries = database.read_bytes()

    reader = MemoryStore(database, read_only=True)
    history = reader.version_history(first_correction["id"])

    assert [version["id"] for version in history] == [
        original["id"],
        first_correction["id"],
        current["id"],
    ]
    assert [version["is_current"] for version in history] == [False, False, True]

    for version_id in (original["id"], current["id"]):
        assert reader.version_history(version_id) == history

    diff = reader.version_diff(original["id"], current["id"])
    assert diff == {
        "before": history[0],
        "after": history[2],
        "current": history[2],
        "changed": True,
        "unified_diff": [
            f"--- #{original['id']}",
            f"+++ #{current['id']}",
            "@@ -1,2 +1,2 @@",
            " Plan the launch.",
            "-Notify the team.",
            "+Notify the whole team.",
        ],
    }
    assert reader.version_history("not-an-id") == []
    assert reader.version_history(999999) == []
    assert reader.version_diff("not-an-id", current["id"]) is None
    assert reader.version_diff(original["id"], "not-an-id") is None
    assert reader.version_diff(999999, current["id"]) is None
    assert reader.version_diff(original["id"], 999999) is None
    reader.close()
    assert database.read_bytes() == database_before_queries


def test_version_diff_supports_reverse_and_unchanged_versions() -> None:
    store = MemoryStore(":memory:")
    original = store.add("First line.\nOld detail.")
    correction = store.create_correction(original["id"], "First line.\nNew detail.")
    assert correction is not None
    current = store.create_correction(correction["id"], correction["content"])
    assert current is not None

    reverse = store.version_diff(correction["id"], original["id"])
    assert reverse is not None
    assert reverse["changed"] is True
    assert reverse["before"]["id"] == correction["id"]
    assert reverse["after"]["id"] == original["id"]
    assert reverse["current"]["id"] == current["id"]
    assert "-New detail." in reverse["unified_diff"]
    assert "+Old detail." in reverse["unified_diff"]

    unchanged = store.version_diff(correction["id"], current["id"])
    assert unchanged is not None
    assert unchanged["changed"] is False
    assert unchanged["unified_diff"] == []

    same = store.version_diff(original["id"], original["id"])
    assert same is not None
    assert same["changed"] is False
    assert same["unified_diff"] == []
    store.close()


def test_version_diff_rejects_an_independent_memory_with_matching_metadata() -> None:
    store = MemoryStore(":memory:")
    original = store.add(
        "Shared text.", title="Shared title", source_url="https://example.org/shared"
    )
    unrelated = store.add(
        "Shared text.", title="Shared title", source_url="https://example.org/shared"
    )

    with pytest.raises(ValueError, match="同一条记忆更正链"):
        store.version_diff(original["id"], unrelated["id"])

    assert [version["id"] for version in store.version_history(original["id"])] == [
        original["id"]
    ]
    assert [version["id"] for version in store.version_history(unrelated["id"])] == [
        unrelated["id"]
    ]
    store.close()


@pytest.mark.parametrize(
    ("before_content", "after_content"),
    [("", "Non-empty body."), ("Non-empty body.", "")],
)
def test_version_diff_supports_empty_bodies(
    tmp_path: Path, before_content: str, after_content: str
) -> None:
    database = tmp_path / "empty-body-diff.sqlite3"
    writer = MemoryStore(database)
    original = writer.add("Original body.")
    correction = writer.create_correction(original["id"], "Corrected body.")
    assert correction is not None
    writer.close()

    connection = sqlite3.connect(database)
    with connection:
        connection.executemany(
            "UPDATE notes SET content = ? WHERE id = ?",
            [(before_content, original["id"]), (after_content, correction["id"])],
        )
    connection.close()

    reader = MemoryStore(database, read_only=True)
    diff = reader.version_diff(original["id"], correction["id"])

    assert diff is not None
    assert diff["before"]["content"] == before_content
    assert diff["after"]["content"] == after_content
    assert diff["changed"] is True
    assert diff["unified_diff"][:2] == [
        f"--- #{original['id']}",
        f"+++ #{correction['id']}",
    ]
    body_lines = diff["unified_diff"][2:]
    assert any(line.startswith("-") for line in body_lines) is bool(before_content)
    assert any(line.startswith("+") for line in body_lines) is bool(after_content)
    reader.close()


@pytest.mark.parametrize(
    ("before_content", "after_content"),
    [
        ("First line.\nLast line.", "First line.\nLast line.\n"),
        ("First line.\nLast line.\n", "First line.\nLast line."),
        ("First line.\r\nLast line.", "First line.\nLast line."),
        ("First line.\nLast line.", "First line.\r\nLast line."),
    ],
)
def test_version_diff_preserves_line_ending_only_changes(
    tmp_path: Path, before_content: str, after_content: str
) -> None:
    database = tmp_path / "line-endings.sqlite3"
    writer = MemoryStore(database)
    original = writer.add("Original body.")
    correction = writer.create_correction(original["id"], "Corrected body.")
    assert correction is not None
    writer.close()

    connection = sqlite3.connect(database)
    with connection:
        connection.executemany(
            "UPDATE notes SET content = ? WHERE id = ?",
            [(before_content, original["id"]), (after_content, correction["id"])],
        )
    connection.close()

    reader = MemoryStore(database, read_only=True)
    diff = reader.version_diff(original["id"], correction["id"])

    assert diff is not None
    assert diff["before"]["content"] == before_content
    assert diff["after"]["content"] == after_content
    assert diff["changed"] is True
    assert diff["unified_diff"]
    assert diff["unified_diff"][:2] == [
        f"--- #{original['id']}",
        f"+++ #{correction['id']}",
    ]
    assert any(line.startswith("-") for line in diff["unified_diff"][2:])
    assert any(line.startswith("+") for line in diff["unified_diff"][2:])
    assert all("\r" not in line for line in diff["unified_diff"])
    if "\r" in before_content:
        assert any(
            line.startswith("-") and line.endswith("\\r")
            for line in diff["unified_diff"][2:]
        )
    if "\r" in after_content:
        assert any(
            line.startswith("+") and line.endswith("\\r")
            for line in diff["unified_diff"][2:]
        )
    reader.close()
