from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from memory_hub.store import MemoryStore
from memory_hub.topic_import import (
    apply_topic_import,
    load_topic_pack,
    preview_topic_import,
)


def _snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def _write_pack(path: Path, records: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _record(
    memory_id: int,
    content: str,
    *,
    supersedes_id: int | None = None,
    is_current: bool = True,
    **metadata: object,
) -> dict[str, object]:
    return {
        "id": memory_id,
        "title": f"标题 {memory_id}",
        "content": content,
        "tags": ["topic-import"],
        "source_url": None,
        "source_file": None,
        "source_conversation_id": None,
        "source_conversation_branch": None,
        "created_at": "2025-02-03T04:05:06+00:00",
        "updated_at": "2025-02-04T05:06:07+00:00",
        "supersedes_id": supersedes_id,
        "is_current": is_current,
        **metadata,
    }


def _load(path: Path) -> list[dict[str, object]]:
    return load_topic_pack(path)


def test_topic_import_preview_does_not_write_to_database(tmp_path: Path) -> None:
    database = tmp_path / "preview.sqlite3"
    pack_path = _write_pack(
        tmp_path / "preview.json",
        [_record(41, "Preview should not persist this unique phrase.")],
    )
    store = MemoryStore(database)
    before = _snapshot(database)

    preview = preview_topic_import(store, _load(pack_path))

    assert preview
    assert _snapshot(database) == before
    assert store.search("Preview should not persist this unique phrase") == []
    store.close()


def test_topic_import_preserves_source_metadata_and_timestamps(tmp_path: Path) -> None:
    database = tmp_path / "metadata.sqlite3"
    pack_path = _write_pack(
        tmp_path / "metadata.json",
        [
            _record(
                51,
                "Imported metadata should be searchable.",
                source_url="https://example.test/imported-source",
                source_file="notes/source.md",
                source_conversation_id="conversation-51",
                source_conversation_branch="branch-2",
            )
        ],
    )
    store = MemoryStore(database)

    apply_topic_import(store, _load(pack_path))

    matches = store.search("Imported metadata should be searchable", tags=["topic-import"])
    assert len(matches) == 1
    imported = store.get(matches[0]["id"])
    assert imported is not None
    assert imported["title"] == "标题 51"
    assert imported["source_url"] == "https://example.test/imported-source"
    assert imported["source_file"] == "notes/source.md"
    assert imported["source_conversation_id"] == "conversation-51"
    assert imported["source_conversation_branch"] == "branch-2"
    assert imported["created_at"] == "2025-02-03T04:05:06+00:00"
    assert imported["updated_at"] == "2025-02-04T05:06:07+00:00"
    store.close()


def test_topic_import_remaps_full_correction_chain_to_target_ids(tmp_path: Path) -> None:
    database = tmp_path / "corrections.sqlite3"
    pack_path = _write_pack(
        tmp_path / "corrections.json",
        [
            _record(100, "Original imported correction-chain text.", is_current=False),
            _record(
                101,
                "First correction imported correction-chain text.",
                supersedes_id=100,
                is_current=False,
            ),
            _record(
                102,
                "Final imported correction-chain text.",
                supersedes_id=101,
            ),
        ],
    )
    store = MemoryStore(database)
    unrelated = store.add("Unrelated note occupying target ID 1.", tags=["other"])

    apply_topic_import(store, _load(pack_path))

    imported = {
        str(record["content"]): record
        for record in store.search("imported correction-chain text", tags=["topic-import"])
    }
    original = store.search(
        "Original imported correction-chain text",
        tags=["topic-import"],
        include_superseded=True,
    )[0]
    first_correction = store.search(
        "First correction imported correction-chain text",
        tags=["topic-import"],
        include_superseded=True,
    )[0]
    final_correction = imported["Final imported correction-chain text."]

    assert unrelated["id"] not in {original["id"], first_correction["id"], final_correction["id"]}
    assert original["id"] != 100
    assert first_correction["id"] != 101
    assert final_correction["id"] != 102
    assert first_correction["supersedes_id"] == original["id"]
    assert final_correction["supersedes_id"] == first_correction["id"]
    assert store.search("imported correction-chain text", tags=["topic-import"]) == [
        final_correction
    ]
    store.close()


def test_current_only_topic_pack_does_not_keep_dangling_correction_id(
    tmp_path: Path,
) -> None:
    database = tmp_path / "current-only.sqlite3"
    pack_path = _write_pack(
        tmp_path / "current-only.json",
        [_record(800, "Current-only correction is still importable.", supersedes_id=799)],
    )
    store = MemoryStore(database)

    apply_topic_import(store, _load(pack_path))

    imported = store.search("Current-only correction is still importable", tags=["topic-import"])
    assert len(imported) == 1
    assert imported[0]["supersedes_id"] is None
    store.close()


def test_reimport_is_idempotent_and_conflicts_are_reported_without_overwrite(
    tmp_path: Path,
) -> None:
    database = tmp_path / "idempotent.sqlite3"
    pack_path = _write_pack(
        tmp_path / "idempotent.json",
        [_record(901, "Original imported content remains unchanged.")],
    )
    store = MemoryStore(database)
    pack = _load(pack_path)

    apply_topic_import(store, pack)
    after_first_import = _snapshot(database)
    apply_topic_import(store, pack)

    assert _snapshot(database) == after_first_import
    assert len(store.search("Original imported content remains unchanged", tags=["topic-import"])) == 1

    conflicting_pack = [
        _record(901, "Conflicting replacement must not overwrite imported content."),
        _record(902, "A duplicate ID in the same package must be reported.", is_current=False),
        _record(902, "Conflicting duplicate package entry.", is_current=False),
        _record(903, "", is_current=True),
    ]
    _write_pack(pack_path, conflicting_pack)
    before_conflict = _snapshot(database)
    preview = preview_topic_import(store, _load(pack_path))
    preview_text = json.dumps(preview, ensure_ascii=False).lower()
    apply_topic_import(store, _load(pack_path))

    assert "901" in preview_text and "902" in preview_text and "903" in preview_text
    assert any(word in preview_text for word in ("conflict", "冲突", "error", "错误", "invalid", "无效"))
    assert store.get(store.search("Original imported content remains unchanged", tags=["topic-import"])[0]["id"])[
        "content"
    ] == "Original imported content remains unchanged."
    assert store.search("Conflicting replacement must not overwrite imported content", tags=["topic-import"]) == []
    assert _snapshot(database) == before_conflict
    store.close()
