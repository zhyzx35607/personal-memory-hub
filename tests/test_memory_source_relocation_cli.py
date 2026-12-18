from pathlib import Path

from memory_hub import cli
from memory_hub.store import MemoryStore


def test_relocate_sources_preview_reports_zero_when_all_targets_are_missing(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "missing-targets.sqlite3"
    old_root = tmp_path / "old-sources"
    new_root = tmp_path / "new-sources"
    store = MemoryStore(database)
    record = store.add("缺失目标来源。", source_file=str(old_root / "missing.md"))
    store.close()

    result = cli.main([
        "--db",
        str(database),
        "relocate-sources",
        "--old-root",
        str(old_root),
        "--new-root",
        str(new_root),
    ])

    assert result == 0
    output = capsys.readouterr().out
    assert "可迁移 0 条，未迁移 1 条" in output
    assert f"#{record['id']}" in output
    assert "失败原因：目标文件不存在" in output


def test_relocate_sources_summary_excludes_missing_and_skipped_records(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "mixed-targets.sqlite3"
    old_root = tmp_path / "old-sources"
    new_root = tmp_path / "new-sources"
    new_root.mkdir()
    (new_root / "ready.md").write_text("ready", encoding="utf-8")
    store = MemoryStore(database)
    store.add("Ready target.", source_file=str(old_root / "ready.md"))
    store.add("Missing target.", source_file=str(old_root / "missing.md"))
    store.add("Unsupported Windows path.", source_file=r"C:\legacy\source.md")
    store.close()

    result = cli.main([
        "--db",
        str(database),
        "relocate-sources",
        "--old-root",
        str(old_root),
        "--new-root",
        str(new_root),
    ])

    assert result == 0
    output = capsys.readouterr().out
    assert "可迁移 1 条，未迁移 2 条" in output
    assert "状态：跳过" in output
    assert "Windows 路径格式暂不支持迁移" in output
