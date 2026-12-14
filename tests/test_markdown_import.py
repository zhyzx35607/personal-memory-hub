"""Checks Markdown export parsing and confirmed searchable imports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from memory_hub.markdown_bundle import render_bundle
from memory_hub.markdown_import import import_memories, parse_markdown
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


def test_parse_markdown_unescapes_metadata_and_keeps_body_headings() -> None:
    markdown = (
        "# Memory Export\n"
        "\n"
        "## A \\#1: Trail \\_Plan\\_\n"
        "\n"
        "- **ID:** source\\-17\n"
        "- **Created:** 2024\\-02\\-03T04:05:06+00:00\n"
        "- **Tags:** weekend, outdoor\\*notes\n"
        "- **Source:** https://example.com/trails/north\\-shore?ref=map\n"
        "\n"
        "### Content\n"
        "\n"
        "The route note contains migrationtokenquartz.\n"
        "\n"
        "## Preparation\n"
        "Bring water and a paper map.\n"
        "\n"
        "### Day 1\n"
        "Walk the northern trail.\n"
    )

    records = parse_markdown(markdown)

    assert records == [
        {
            "id": "source-17",
            "title": "A #1: Trail _Plan_",
            "created_at": "2024-02-03T04:05:06+00:00",
            "tags": ["weekend", "outdoor*notes"],
            "source": "https://example.com/trails/north-shore?ref=map",
            "content": (
                "The route note contains migrationtokenquartz.\n"
                "\n"
                "## Preparation\n"
                "Bring water and a paper map.\n"
                "\n"
                "### Day 1\n"
                "Walk the northern trail."
            ),
        }
    ]


def test_parse_markdown_handles_bom_crlf_and_multiple_records() -> None:
    markdown = (
        "\ufeff# Memory Export\r\n"
        "\r\n"
        "## First \\# note\r\n"
        "\r\n"
        "- **ID:** exported\\-1\r\n"
        "- **Created:** 2024\\-02\\-03T04:05:06+00:00\r\n"
        "- **Tags:** weekend, trail\\*notes\r\n"
        "- **Source:** https://example.com/trail\\-one\r\n"
        "\r\n"
        "### Content\r\n"
        "\r\n"
        "The first body keeps migrationtokenquartz.\r\n"
        "\r\n"
        "## Route details\r\n"
        "Several paths cross the ridge.\r\n"
        "\r\n"
        "## Second note\r\n"
        "\r\n"
        "- **ID:** exported\\-2\r\n"
        "- **Tags:** archive\r\n"
        "\r\n"
        "### Content\r\n"
        "\r\n"
        "The second body remains separate."
    )

    records = parse_markdown(markdown)

    assert records == [
        {
            "id": "exported-1",
            "title": "First # note",
            "created_at": "2024-02-03T04:05:06+00:00",
            "tags": ["weekend", "trail*notes"],
            "source": "https://example.com/trail-one",
            "content": (
                "The first body keeps migrationtokenquartz.\r\n"
                "\r\n"
                "## Route details\r\n"
                "Several paths cross the ridge."
            ),
        },
        {
            "id": "exported-2",
            "title": "Second note",
            "content": "The second body remains separate.",
            "tags": ["archive"],
        },
    ]


def test_import_memories_preserves_content_metadata_sources_and_searchability(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "api-import.sqlite3")
    records = [
        {
            "id": "exported-1",
            "title": "Trail observation",
            "content": "The field journal mentions migrationtokenquartz today.",
            "tags": ["outside", "field-notes"],
            "created_at": "2024-02-03T04:05:06+00:00",
            "source": "https://example.com/trails/field-notes",
        },
        {
            "id": "exported-2",
            "title": "Notebook scan",
            "content": "The scan records a blue jay by the river.",
            "tags": ["archive"],
            "source": "field-notes/blue-jay.md",
        },
    ]

    imported = import_memories(store, records)

    assert imported == {"count": 2, "ids": [1, 2]}
    first = store.get(imported["ids"][0])
    second = store.get(imported["ids"][1])
    assert first is not None
    assert first["title"] == "Trail observation"
    assert first["content"] == records[0]["content"]
    assert first["tags"] == ["field-notes", "outside"]
    assert first["created_at"] == records[0]["created_at"]
    assert first["source_url"] == records[0]["source"]
    assert first["source_file"] is None
    assert second is not None
    assert second["source_file"] == records[1]["source"]
    assert second["source_url"] is None
    assert [item["id"] for item in store.search("migrationtokenquartz")] == [first["id"]]


def test_bundle_parser_round_trips_metadata_notes_and_bookmarks(tmp_path: Path) -> None:
    source_store = MemoryStore(tmp_path / "bundle-source.sqlite3")
    note = source_store.add(
        "A searchable bundle body.",
        tags=["research", "reading"],
        title="Research note",
        source_url="https://example.com/research",
    )
    bookmark = source_store.add_bookmark(
        "Reference page", "https://example.com/reference", folder_path="Reading/Design"
    )[0]
    source_store.save_bookmark_note(bookmark["id"], "Review this before the meeting.")
    markdown = render_bundle(
        [source_store.get(note["id"]), source_store.get(bookmark["id"])],
        notes={note["id"]: "Keep the decision visible."},
        title="Research bundle",
    )

    records = parse_markdown(markdown)
    assert records[0] == {
        "title": "Research note",
        "content": (
            "### 本次导出备注\n\nKeep the decision visible.\n\nA searchable bundle body."
        ),
        "tags": ["reading", "research"],
        "source": "https://example.com/research",
    }
    assert records[1] == {
        "title": "Reference page",
        "content": "### 书签备注\n\nReview this before the meeting.",
        "tags": [],
        "source": "https://example.com/reference",
        "folder_path": "Reading/Design",
    }

    target_store = MemoryStore(tmp_path / "bundle-target.sqlite3")
    imported = import_memories(target_store, records)
    imported_bookmark = target_store.get(imported["ids"][1])
    assert imported_bookmark is not None
    assert imported_bookmark["content"] == records[1]["content"]
    assert imported_bookmark["source_url"] == "https://example.com/reference"
    assert imported_bookmark["folder_path"] == "Reading/Design"


def test_import_empty_bundle_bookmark_uses_its_source_as_content(tmp_path: Path) -> None:
    source_store = MemoryStore(tmp_path / "empty-bookmark-source.sqlite3")
    bookmark = source_store.add_bookmark(
        "Bookmark without a note", "https://example.com/empty", folder_path="Reading"
    )[0]
    records = parse_markdown(render_bundle([source_store.get(bookmark["id"])]))
    assert records[0]["content"] == ""

    target_store = MemoryStore(tmp_path / "empty-bookmark-target.sqlite3")
    imported = import_memories(target_store, records)
    saved = target_store.get(imported["ids"][0])
    assert saved is not None
    assert saved["content"] == "https://example.com/empty"
    assert saved["source_url"] == "https://example.com/empty"


def test_bundle_body_metadata_like_lines_do_not_replace_record_metadata() -> None:
    markdown = (
        "# Knowledge bundle\n\n"
        "## One note\n"
        "标签：original\n"
        "原始链接：https://example.com/original\n\n"
        "### 内容\n\n"
        "A body line.\n\n"
        "标签：body text\n"
        "原始链接：https://example.com/body\n"
    )

    records = parse_markdown(markdown)

    assert records[0]["tags"] == ["original"]
    assert records[0]["source"] == "https://example.com/original"
    assert records[0]["content"] == (
        "A body line.\n\n标签：body text\n原始链接：https://example.com/body"
    )


@pytest.mark.parametrize(
    "markdown",
    [
        "",
        "# Other document\n\n## Heading\n\nText\n",
        "# Memory Export\n\n## Missing identifier\n\n### Content\n\nBody\n",
        (
            "# Memory Export\n\n"
            "## First record\n\n"
            "- **ID:** first\n\n"
            "### Content\n\nFirst body\n\n"
            "## Later record missing identifier\n\n"
            "- **Created:** 2024\\-02\\-03T04:05:06+00:00\n\n"
            "### Content\n\nSecond body\n"
        ),
    ],
)
def test_parse_markdown_rejects_empty_or_malformed_exports(markdown: str) -> None:
    with pytest.raises(ValueError):
        parse_markdown(markdown)


def test_cli_preview_does_not_write_until_yes_and_imported_body_is_searchable(
    tmp_path: Path,
) -> None:
    database = tmp_path / "cli-import.sqlite3"
    markdown_path = tmp_path / "memory-export.md"
    body = "Remember migrationtokenquartz when checking the old footbridge."
    markdown_path.write_text(
        "# Memory Export\n\n"
        "## Footbridge note\n\n"
        "- **ID:** exported-91\n"
        "- **Created:** 2024\\-02\\-03T04:05:06+00:00\n"
        "- **Tags:** walks\n\n"
        "### Content\n\n"
        f"{body}\n",
        encoding="utf-8",
    )

    preview = run_cli(database, "import-markdown", str(markdown_path), "--json")

    assert preview.returncode == 0, preview.stderr
    preview_payload = json.loads(preview.stdout)
    preview_text = json.dumps(preview_payload, ensure_ascii=False)
    assert "Footbridge note" in preview_text
    assert body in preview_text
    assert MemoryStore(database).search("migrationtokenquartz") == []

    applied = run_cli(
        database,
        "import-markdown",
        str(markdown_path),
        "--yes",
        "--json",
    )

    assert applied.returncode == 0, applied.stderr
    saved = MemoryStore(database).search("migrationtokenquartz")
    assert len(saved) == 1
    assert saved[0]["title"] == "Footbridge note"
    assert saved[0]["content"] == body
    assert saved[0]["tags"] == ["walks"]
    assert saved[0]["created_at"] == "2024-02-03T04:05:06+00:00"


@pytest.mark.parametrize("prefix", ["", "\n\n"])
def test_cli_rejects_malformed_export_without_importing_it_as_legacy_markdown(
    tmp_path: Path, prefix: str
) -> None:
    database = tmp_path / "malformed-export.sqlite3"
    markdown_path = tmp_path / "malformed-export.md"
    markdown_path.write_text(
        prefix
        + "# Memory Export\n\n"
        "## Missing identifier\n\n"
        "### Content\n\n"
        "Malformed content mentions malformedimportquartz.\n",
        encoding="utf-8",
    )

    imported = run_cli(
        database,
        "import-markdown",
        str(markdown_path),
        "--yes",
        "--json",
    )

    assert imported.returncode != 0
    assert MemoryStore(database).search("malformedimportquartz") == []


def test_cli_legacy_markdown_directory_import_keeps_preview_and_frontmatter(
    tmp_path: Path,
) -> None:
    database = tmp_path / "legacy-directory.sqlite3"
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "deployment.md").write_text(
        "---\ntitle: Deployment notes\ntags: [work, release]\n---\n"
        "# Deployments\nThe staging window is Tuesday; keep legacyquartz searchable.\n",
        encoding="utf-8",
    )
    (notes / "garden.md").write_text(
        "# Garden note\nThe copper fern grows beside the old greenhouse.\n",
        encoding="utf-8",
    )

    preview = run_cli(database, "import-markdown", str(notes), "--json")

    assert preview.returncode == 0, preview.stderr
    preview_payload = json.loads(preview.stdout)
    assert preview_payload["preview_count"] == 2
    assert {record["title"] for record in preview_payload["preview"]} == {
        "Deployment notes",
        "Garden note",
    }
    assert MemoryStore(database).search("legacyquartz") == []

    applied = run_cli(database, "import-markdown", str(notes), "--yes", "--json")

    assert applied.returncode == 0, applied.stderr
    assert json.loads(applied.stdout)["imported_count"] == 2
    restored = MemoryStore(database).search("legacyquartz")
    assert len(restored) == 1
    assert restored[0]["title"] == "Deployment notes"
    assert restored[0]["tags"] == ["release", "work"]


def test_cli_export_markdown_roundtrips_standard_markdown_export(
    tmp_path: Path,
) -> None:
    source_database = tmp_path / "standard-export.sqlite3"
    destination_database = tmp_path / "standard-import.sqlite3"
    markdown_path = tmp_path / "standard-export.md"
    original_content = (
        "The field journal mentions standardroundtripquartz.\n\n"
        "## Observation\nThe eagle circled twice."
    )
    original = MemoryStore(source_database).add(
        original_content,
        tags=["outside", "field-notes"],
        title="Trail #1: _Observation_",
        created_at="2024-02-03T04:05:06+00:00",
        source_url="https://example.com/trails/north-shore",
    )

    exported = run_cli(
        source_database,
        "export",
        "--id",
        str(original["id"]),
        "--format",
        "markdown",
        "--out",
        str(markdown_path),
    )

    assert exported.returncode == 0, exported.stderr
    assert markdown_path.is_file()
    imported = run_cli(
        destination_database,
        "import-markdown",
        str(markdown_path),
        "--yes",
        "--json",
    )

    assert imported.returncode == 0, imported.stderr
    assert json.loads(imported.stdout)["imported_count"] == 1
    saved = MemoryStore(destination_database).search("standardroundtripquartz")
    assert len(saved) == 1
    assert saved[0]["title"] == "Trail #1: _Observation_"
    assert saved[0]["content"] == original_content
    assert saved[0]["tags"] == ["field-notes", "outside"]
    assert saved[0]["created_at"] == "2024-02-03T04:05:06+00:00"
    assert saved[0]["source_url"] == "https://example.com/trails/north-shore"


def test_cli_export_markdown_bundle_roundtrips_through_import(
    tmp_path: Path,
) -> None:
    source_database = tmp_path / "bundle-export.sqlite3"
    destination_database = tmp_path / "bundle-import.sqlite3"
    markdown_path = tmp_path / "memory-bundle.md"
    original_content = "The bundle note mentions bundleroundtripquartz."
    original = MemoryStore(source_database).add(
        original_content,
        tags=["archive", "research"],
        title="Research notebook",
        source_url="https://example.com/notebooks/research",
    )

    exported = run_cli(
        source_database,
        "export-markdown",
        str(original["id"]),
        "--out",
        str(markdown_path),
    )

    assert exported.returncode == 0, exported.stderr
    assert markdown_path.is_file()
    imported = run_cli(
        destination_database,
        "import-markdown",
        str(markdown_path),
        "--yes",
        "--json",
    )

    assert imported.returncode == 0, imported.stderr
    assert json.loads(imported.stdout)["imported_count"] == 1
    saved = MemoryStore(destination_database).search("bundleroundtripquartz")
    assert len(saved) == 1
    assert saved[0]["title"] == "Research notebook"
    assert saved[0]["content"] == original_content
    assert saved[0]["tags"] == ["archive", "research"]
    assert saved[0]["source_url"] == "https://example.com/notebooks/research"
