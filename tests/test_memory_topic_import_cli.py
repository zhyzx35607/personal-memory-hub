from __future__ import annotations

import json
from pathlib import Path

import pytest

from memory_hub import cli
from memory_hub.store import MemoryStore


def _record(memory_id: int, content: str, **metadata: object) -> dict[str, object]:
    return {
        "id": memory_id,
        "title": f"主题记忆 {memory_id}",
        "content": content,
        "tags": ["发布复盘", "迁移"],
        "source_url": "https://example.test/topic-import",
        "source_file": "notes/topic.md",
        "source_conversation_id": "conversation-topic",
        "source_conversation_branch": "branch-1",
        **metadata,
    }


def _write_pack(path: Path, records: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    return path


def test_topic_import_preview_of_missing_database_is_read_only_and_json_is_detailed(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "not-created" / "memory.sqlite3"
    pack_path = _write_pack(
        tmp_path / "topic.json",
        [_record(41, "预览中的完整正文。")],
    )

    result = cli.main(
        ["--db", str(database), "import-topic", "preview", str(pack_path), "--json"]
    )

    assert result == 0
    assert not database.exists()
    assert not database.parent.exists()
    payload = json.loads(capsys.readouterr().out)
    assert payload["records"][0]["status"] == "new"
    assert payload["records"][0]["record"] == _record(41, "预览中的完整正文。")


def test_topic_import_command_is_registered_with_chinese_help(capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["import-topic", "--help"])

    assert exit_info.value.code == 0
    output = capsys.readouterr().out
    assert "preview" in output
    assert "apply" in output
    assert "预览主题记忆包" in output
    assert "导入主题记忆包" in output


def test_topic_import_text_preview_shows_chinese_summary_and_record_details(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "not-created" / "memory.sqlite3"
    pack_path = _write_pack(
        tmp_path / "topic.json",
        [_record(42, "文本预览要展示的完整主题正文。")],
    )

    result = cli.main(
        ["--db", str(database), "import-topic", "preview", str(pack_path)]
    )

    assert result == 0
    assert not database.exists()
    assert not database.parent.exists()
    output = capsys.readouterr().out
    assert "主题记忆包预览：新记录 1 条，已存在 0 条，冲突 0 条，无法导入 0 条。" in output
    assert "记录详情：" in output
    assert "#42 [新记录] 主题记忆 42" in output
    assert "文本预览要展示的完整主题正文。" in output
    assert "标签：发布复盘, 迁移" in output
    assert "来源：https://example.test/topic-import；notes/topic.md" in output


def test_topic_import_apply_prints_conflict_and_unimportable_record_details(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "memory.sqlite3"
    store = MemoryStore(database)
    store.close()
    pack_path = _write_pack(
        tmp_path / "invalid-topic.json",
        [
            _record(51, "重复编号正文甲。"),
            _record(51, "重复编号正文乙。"),
            _record(52, "", title="无法导入的空正文"),
        ],
    )

    result = cli.main(
        ["--db", str(database), "import-topic", "apply", str(pack_path)]
    )

    assert result == 0
    output = capsys.readouterr().out
    assert "冲突 2 条" in output
    assert "无法导入 1 条" in output
    assert "冲突和无法导入记录详情" in output
    assert "重复编号正文甲。" in output
    assert "重复编号正文乙。" in output
    assert "标签：发布复盘, 迁移" in output
    assert "来源：https://example.test/topic-import；notes/topic.md" in output
    assert "主题包内存在重复 id" in output
    assert "无法导入的空正文" in output
    assert "content 不能为空且必须是文本" in output


def test_topic_import_apply_imports_records(tmp_path: Path) -> None:
    database = tmp_path / "memory.sqlite3"
    pack_path = _write_pack(
        tmp_path / "valid-topic.json",
        [_record(61, "明确应用后导入的主题正文。")],
    )

    result = cli.main(
        ["--db", str(database), "import-topic", "apply", str(pack_path)]
    )

    assert result == 0
    store = MemoryStore(database, read_only=True)
    try:
        matches = store.search("明确应用后导入的主题正文", tags=["发布复盘"])
        assert len(matches) == 1
        assert matches[0]["source_url"] == "https://example.test/topic-import"
    finally:
        store.close()
