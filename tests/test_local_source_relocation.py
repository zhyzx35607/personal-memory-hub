import json
import sqlite3
from pathlib import Path

from memory_hub.cli import main
from memory_hub.store import MemoryStore


def database_snapshot(database: Path) -> tuple[tuple[object, ...], ...]:
    with sqlite3.connect(database) as connection:
        note_columns = tuple(
            str(row[1])
            for row in connection.execute("PRAGMA table_info(notes)").fetchall()
        )
        notes = tuple(
            tuple(row)
            for row in connection.execute("SELECT * FROM notes ORDER BY id").fetchall()
        )
        tags = tuple(
            tuple(row)
            for row in connection.execute("SELECT id, name FROM tags ORDER BY id").fetchall()
        )
        note_tags = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT note_id, tag_id FROM note_tags ORDER BY note_id, tag_id"
            ).fetchall()
        )
        bookmark_folders = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT note_id, folder_path FROM bookmark_folders ORDER BY note_id, folder_path"
            ).fetchall()
        )
        knowledge_links = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT * FROM knowledge_links ORDER BY id"
            ).fetchall()
        )
    return note_columns, notes, tags, note_tags, bookmark_folders, knowledge_links


def notes_except_source_file(
    snapshot: tuple[tuple[object, ...], ...],
) -> tuple[tuple[object, ...], ...]:
    source_file_index = snapshot[0].index("source_file")
    return tuple(
        tuple(value for index, value in enumerate(note) if index != source_file_index)
        for note in snapshot[1]
    )


def test_preview_and_apply_relocate_only_existing_in_scope_local_sources(
    tmp_path: Path,
) -> None:
    database = tmp_path / "relocation.sqlite3"
    old_root = tmp_path / "old-library"
    new_root = tmp_path / "new-library"
    old_root.mkdir()

    absolute_target = new_root / "nested" / "absolute.md"
    relative_target = new_root / "nested" / "relative.md"
    absolute_target.parent.mkdir(parents=True)
    absolute_target.write_text("absolute target", encoding="utf-8")
    relative_target.write_text("relative target", encoding="utf-8")
    missing_source = old_root / "nested" / "missing.md"

    outside_source = old_root.with_name(f"{old_root.name}-archive") / "outside.md"
    outside_target = new_root.with_name(f"{new_root.name}-archive") / "outside.md"
    outside_source.parent.mkdir()
    outside_target.parent.mkdir()
    outside_source.write_text("outside source", encoding="utf-8")
    outside_target.write_text("prefix replacement must not reach here", encoding="utf-8")

    store = MemoryStore(database)
    absolute = store.add(
        "Keep every field while updating only the local source path.",
        title="Absolute historical path",
        tags=["relocation", "preserve"],
        people=["Ada Example"],
        project="Research",
        record_type="conversation",
        source_file=str(old_root / "nested" / "absolute.md"),
        source_conversation_id="conversation-17",
        source_conversation_branch="branch-a",
        conversation_messages=[{"role": "user", "content": "Keep this message."}],
        created_at="2024-03-04T05:06:07+00:00",
        occurrence_date="2024-03-04",
        expires_on="2030-03-04",
    )
    relative = store.add(
        "Relative paths from older records are also relocated.",
        title="Relative historical path",
        tags=["relocation"],
        source_file="nested/relative.md",
    )
    missing = store.add(
        "A missing destination must not alter this source.",
        source_file=str(missing_source),
    )
    outside = store.add(
        "A sibling directory sharing the old root prefix is out of scope.",
        source_file=str(outside_source),
    )
    webpage = store.add(
        "A webpage source is not a local source relocation.",
        source_url="https://example.test/article",
        source_file=str(old_root / "nested" / "absolute.md"),
    )
    webpage_only = store.add(
        "Web-only sources should also appear in the preview.",
        source_url="https://example.test/web-only",
    )
    windows_source = store.add(
        "Windows paths must not be interpreted as relative paths on POSIX.",
        source_file=r"C:\old-library\nested\windows.md",
    )
    traversal = store.add(
        "Relative paths cannot traverse outside the old root.",
        source_file="../outside.md",
    )
    store.add_knowledge_link(absolute["id"], relative["id"], "Preserve this relation.")
    store.close()

    before = database_snapshot(database)
    database_bytes_before_preview = database.read_bytes()
    preview_store = MemoryStore(database, read_only=True)
    try:
        preview = preview_store.preview_local_source_relocation(old_root, new_root)
    finally:
        preview_store.close()

    assert preview == [
        {
            "id": absolute["id"],
            "source_file": str(old_root / "nested" / "absolute.md"),
            "source_path_kind": "absolute",
            "target_file": str(absolute_target),
            "target_exists": True,
            "status": "ready",
            "reason": None,
        },
        {
            "id": relative["id"],
            "source_file": "nested/relative.md",
            "source_path_kind": "relative_identifier",
            "target_file": str(relative_target),
            "target_exists": True,
            "status": "ready",
            "reason": None,
        },
        {
            "id": missing["id"],
            "source_file": str(missing_source),
            "source_path_kind": "absolute",
            "target_file": str(new_root / "nested" / "missing.md"),
            "target_exists": False,
            "status": "missing",
            "reason": "目标文件不存在",
        },
        {
            "id": outside["id"],
            "source_file": str(outside_source),
            "source_path_kind": "absolute",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "来源路径不在旧目录内",
        },
        {
            "id": webpage["id"],
            "source_file": str(old_root / "nested" / "absolute.md"),
            "source_url": "https://example.test/article",
            "source_path_kind": "web",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "网页来源不属于本地来源，未迁移",
        },
        {
            "id": webpage_only["id"],
            "source_file": None,
            "source_url": "https://example.test/web-only",
            "source_path_kind": "web",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "网页来源不属于本地来源，未迁移",
        },
        {
            "id": windows_source["id"],
            "source_file": r"C:\old-library\nested\windows.md",
            "source_path_kind": "unsupported_windows",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "Windows 路径格式暂不支持迁移",
        },
        {
            "id": traversal["id"],
            "source_file": "../outside.md",
            "source_path_kind": "relative_identifier",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "来源相对路径包含 ..",
        },
    ]
    assert database.read_bytes() == database_bytes_before_preview
    assert database_snapshot(database) == before

    applying_store = MemoryStore(database)
    try:
        result = applying_store.apply_local_source_relocation(old_root, new_root)
    finally:
        applying_store.close()

    assert [item["status"] for item in result] == [
        "updated",
        "updated",
        "missing",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
    ]
    assert result[0]["reason"] == "已更新"
    assert result[1]["reason"] == "已更新"
    assert result[2]["reason"] == "目标文件不存在，未更新"

    after = database_snapshot(database)
    assert notes_except_source_file(after) == notes_except_source_file(before)
    assert after[2:] == before[2:]
    with sqlite3.connect(database) as connection:
        saved_sources = dict(
            connection.execute("SELECT id, source_file FROM notes ORDER BY id").fetchall()
        )
    assert saved_sources == {
        absolute["id"]: str(absolute_target),
        relative["id"]: str(relative_target),
        missing["id"]: str(missing_source),
        outside["id"]: str(outside_source),
        webpage["id"]: str(old_root / "nested" / "absolute.md"),
        webpage_only["id"]: None,
        windows_source["id"]: r"C:\old-library\nested\windows.md",
        traversal["id"]: "../outside.md",
    }


def test_relocate_sources_cli_previews_without_writing_and_requires_confirmation(
    capsys, tmp_path: Path
) -> None:
    database = tmp_path / "relocation-cli.sqlite3"
    old_root = tmp_path / "cli-old"
    new_root = tmp_path / "cli-new"
    old_root.mkdir()
    target = new_root / "document.md"
    target.parent.mkdir(parents=True)
    target.write_text("new document", encoding="utf-8")
    missing_source = old_root / "missing.md"

    store = MemoryStore(database)
    ready = store.add("CLI preview target exists.", source_file=str(old_root / "document.md"))
    missing = store.add("CLI confirmation should leave this alone.", source_file=str(missing_source))
    store.close()

    original_snapshot = database_snapshot(database)
    original_bytes = database.read_bytes()
    preview_status = main(
        [
            "--db",
            str(database),
            "relocate-sources",
            "--old-root",
            str(old_root),
            "--new-root",
            str(new_root),
            "--json",
        ]
    )
    preview_output = capsys.readouterr()

    assert preview_status == 0
    assert preview_output.err == ""
    preview_payload = json.loads(preview_output.out)
    assert preview_payload["confirmed"] is False
    assert "按 --old-root 下的相对路径解释" in preview_payload["relative_source_note"]
    assert [item["id"] for item in preview_payload["preview"]] == [ready["id"], missing["id"]]
    assert [item["status"] for item in preview_payload["preview"]] == ["ready", "missing"]
    assert "result" not in preview_payload
    assert database_snapshot(database) == original_snapshot
    assert database.read_bytes() == original_bytes

    confirmation_status = main(
        [
            "--db",
            str(database),
            "relocate-sources",
            "--old-root",
            str(old_root),
            "--new-root",
            str(new_root),
            "--confirm",
            "--json",
        ]
    )
    confirmation_output = capsys.readouterr()

    assert confirmation_status == 0
    assert confirmation_output.err == ""
    confirmation_payload = json.loads(confirmation_output.out)
    assert confirmation_payload["confirmed"] is True
    assert [item["status"] for item in confirmation_payload["result"]] == [
        "updated",
        "missing",
    ]
    with sqlite3.connect(database) as connection:
        saved_sources = dict(
            connection.execute("SELECT id, source_file FROM notes ORDER BY id").fetchall()
        )
    assert saved_sources == {
        ready["id"]: str(target),
        missing["id"]: str(missing_source),
    }


def test_basename_relative_path_relocates_and_windows_path_is_skipped(
    tmp_path: Path,
) -> None:
    database = tmp_path / "legacy-paths.sqlite3"
    old_root = tmp_path / "old-library"
    new_root = tmp_path / "new-library"
    old_root.mkdir()

    basename_target = new_root / "legacy.md"
    basename_target.parent.mkdir(parents=True)
    basename_target.write_text("legacy target", encoding="utf-8")

    store = MemoryStore(database)
    basename = store.add(
        "A basename-only legacy identifier is rooted at the old directory.",
        source_file="legacy.md",
    )
    windows = store.add(
        "A Windows path cannot be interpreted safely on this platform.",
        source_file=r"C:\old-library\nested\windows.md",
    )
    store.close()

    preview_store = MemoryStore(database, read_only=True)
    try:
        preview = preview_store.preview_local_source_relocation(old_root, new_root)
    finally:
        preview_store.close()

    assert preview == [
        {
            "id": basename["id"],
            "source_file": "legacy.md",
            "source_path_kind": "relative_identifier",
            "target_file": str(basename_target),
            "target_exists": True,
            "status": "ready",
            "reason": None,
        },
        {
            "id": windows["id"],
            "source_file": r"C:\old-library\nested\windows.md",
            "source_path_kind": "unsupported_windows",
            "target_file": None,
            "target_exists": None,
            "status": "skipped",
            "reason": "Windows 路径格式暂不支持迁移",
        },
    ]

    applying_store = MemoryStore(database)
    try:
        result = applying_store.apply_local_source_relocation(old_root, new_root)
    finally:
        applying_store.close()

    assert [item["status"] for item in result] == ["updated", "skipped"]
    with sqlite3.connect(database) as connection:
        saved_sources = dict(
            connection.execute("SELECT id, source_file FROM notes ORDER BY id").fetchall()
        )
    assert saved_sources == {
        basename["id"]: str(basename_target),
        windows["id"]: r"C:\old-library\nested\windows.md",
    }
