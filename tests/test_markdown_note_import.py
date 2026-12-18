from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
    )


def test_markdown_preview_is_read_only_and_import_preserves_relative_sources(
    tmp_path: Path,
) -> None:
    source = tmp_path / "markdown-notes"
    source.mkdir()
    (source / "中文主题.md").write_text(
        "# 中文主题\n正文中有唯一的预览导入检索词。\n", encoding="utf-8"
    )
    (source / "补充记录.md").write_text(
        "---\ntitle: 不应覆盖文件名\n---\n"
        "这篇没有一级标题，但有唯一的备用正文词。\n",
        encoding="utf-8",
    )
    store = MemoryStore(tmp_path / "markdown-preview.sqlite3")

    preview = store.preview_markdown(source)

    assert len(preview) == 2
    preview_by_name = {item["filename"]: item for item in preview}
    assert preview_by_name["中文主题.md"]["title"] == "中文主题"
    assert preview_by_name["补充记录.md"]["title"] == "补充记录"
    assert "# 中文主题\n正文中有唯一的预览导入检索词。" in preview_by_name["中文主题.md"]["content"]
    assert store.search("唯一的预览导入检索词") == []

    imported = store.import_markdown(source)

    assert len(imported) == 2
    imported_by_name = {item["filename"]: store.get(item["id"]) for item in imported}
    assert imported_by_name["中文主题.md"]["title"] == "中文主题"
    assert imported_by_name["补充记录.md"]["title"] == "补充记录"
    assert "# 中文主题\n正文中有唯一的预览导入检索词。" in imported_by_name["中文主题.md"]["content"]
    assert all(
        not Path(record["source_file"]).is_absolute()
        for record in imported_by_name.values()
    )
    assert str(source.resolve()) not in json.dumps(imported_by_name, ensure_ascii=False)
    store.close()


def test_markdown_preview_reports_unreadable_file_without_aborting_directory(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source = tmp_path / "notes"
    source.mkdir()
    (source / "可读.md").write_text("可读正文。", encoding="utf-8")
    unreadable = source / "不可读.md"
    unreadable.write_text("此内容不可读取。", encoding="utf-8")
    read_text = Path.read_text

    def read_text_with_one_failure(
        path: Path,
        *args: object,
        **kwargs: object,
    ) -> str:
        if path == unreadable:
            raise PermissionError("permission denied")
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text_with_one_failure)
    store = MemoryStore(tmp_path / "unreadable-preview.sqlite3")

    preview = store.preview_markdown(source)

    assert len(preview) == 2
    items = {item["filename"]: item for item in preview}
    assert set(items) == {"可读.md", "不可读.md"}
    assert items["可读.md"].get("error") in (None, "")
    assert items["不可读.md"].get("error")
    assert items["不可读.md"].get("title") is None
    store.close()


def test_markdown_preview_of_empty_directory_has_no_items(tmp_path: Path) -> None:
    source = tmp_path / "empty"
    source.mkdir()
    store = MemoryStore(tmp_path / "empty-preview.sqlite3")

    preview = store.preview_markdown(source)

    assert preview == []
    store.close()


def test_markdown_cli_preview_and_cancel_are_chinese_and_do_not_write(
    tmp_path: Path,
) -> None:
    source = tmp_path / "cli-notes"
    source.mkdir()
    (source / "决策.md").write_text(
        "# 周会决策\n取消确认测试独有内容词。\n", encoding="utf-8"
    )
    database = tmp_path / "markdown-cli-cancel.sqlite3"

    preview = run_cli(database, "import-markdown", str(source), "--preview-only")

    assert preview.returncode == 0, preview.stderr
    assert "预览" in preview.stdout
    assert "周会决策" in preview.stdout
    assert "文件：决策.md" in preview.stdout
    assert "preview" not in preview.stdout.lower()
    assert not database.exists()
    searched_after_preview = run_cli(database, "search", "取消确认测试独有内容词", "--json")
    assert searched_after_preview.returncode == 0, searched_after_preview.stderr
    assert json.loads(searched_after_preview.stdout) == []

    cancelled = run_cli(
        database,
        "import-markdown",
        str(source),
        input_text="否\n",
    )

    assert cancelled.returncode == 0, cancelled.stderr
    assert "确认" in cancelled.stdout
    assert "取消" in cancelled.stdout
    assert "周会决策" in cancelled.stdout
    searched_after_cancel = run_cli(database, "search", "取消确认测试独有内容词", "--json")
    assert searched_after_cancel.returncode == 0, searched_after_cancel.stderr
    assert json.loads(searched_after_cancel.stdout) == []


def test_markdown_cli_yes_imports_searchable_note_with_chinese_output(tmp_path: Path) -> None:
    source = tmp_path / "yes-notes"
    source.mkdir()
    (source / "发布安排.md").write_text(
        "# 发布安排\n周三发布前检查离线恢复演练。\n", encoding="utf-8"
    )
    database = tmp_path / "markdown-cli-yes.sqlite3"

    imported = run_cli(database, "import-markdown", str(source), "--yes")

    assert imported.returncode == 0, imported.stderr
    assert "导入" in imported.stdout
    assert "发布安排" in imported.stdout
    assert "import" not in imported.stdout.lower()
    searched = run_cli(database, "search", "离线恢复演练", "--json")
    assert searched.returncode == 0, searched.stderr
    matches = json.loads(searched.stdout)
    assert len(matches) == 1
    assert matches[0]["title"] == "发布安排"
    assert "周三发布前检查离线恢复演练" in matches[0]["content"]


def test_markdown_diary_filename_sets_date_and_relative_source(tmp_path: Path) -> None:
    source = tmp_path / "diary"
    nested = source / "2026" / "12"
    nested.mkdir(parents=True)
    diary = nested / "2026-12-18-恢复演练.md"
    diary.write_text(
        "# 恢复演练\n今天完成了日记导入日期回归检查。\n", encoding="utf-8"
    )
    store = MemoryStore(tmp_path / "diary.sqlite3")

    imported = store.import_markdown(source)

    assert len(imported) == 1
    record = store.get(imported[0]["id"])
    assert record is not None
    assert record["occurrence_date"] == "2026-12-18"
    assert record["source_file"] == "2026/12/2026-12-18-恢复演练.md"
    store.close()


def test_markdown_import_is_idempotent_until_source_content_changes(tmp_path: Path) -> None:
    source = tmp_path / "diary"
    source.mkdir()
    diary = source / "2026-12-19-记录.md"
    diary.write_bytes("# 记录\r\n首次导入的唯一正文。\r\n".encode("utf-8"))
    original_source_bytes = diary.read_bytes()
    store = MemoryStore(tmp_path / "idempotent.sqlite3")

    first = store.import_markdown(source)
    assert len(first) == 1
    assert diary.read_bytes() == original_source_bytes
    assert len(store.search("首次导入的唯一正文")) == 1
    original_record = store.get(first[0]["id"])
    assert original_record is not None

    repeated = store.import_markdown(source)
    assert diary.read_bytes() == original_source_bytes
    assert len(store.search("首次导入的唯一正文")) == 1
    assert repeated[0].get("skipped") is True or repeated[0].get("status") == "skipped"

    diary.write_bytes("# 记录\r\n修改后的唯一正文。\r\n".encode("utf-8"))
    changed_source_bytes = diary.read_bytes()
    changed = store.import_markdown(source)
    assert diary.read_bytes() == changed_source_bytes
    assert changed[0]["id"] != first[0]["id"]
    assert store.get(first[0]["id"])["content"] == original_record["content"]
    assert len(store.search("首次导入的唯一正文")) == 1
    assert len(store.search("修改后的唯一正文")) == 1
    assert changed[0].get("changed") is True or changed[0].get("status") == "changed"
    store.close()


def test_markdown_cli_reimport_reports_skipped_and_changed_results(tmp_path: Path) -> None:
    source = tmp_path / "diary"
    source.mkdir()
    diary = source / "2026-12-20-记录.md"
    diary.write_text("# 记录\n首次命令行导入正文。\n", encoding="utf-8")
    database = tmp_path / "markdown-cli-reimport.sqlite3"

    first = run_cli(database, "import-markdown", str(source), "--yes")
    assert first.returncode == 0, first.stderr
    assert "成功 1 个" in first.stdout

    repeated = run_cli(database, "import-markdown", str(source), "--yes")
    assert repeated.returncode == 0, repeated.stderr
    assert "跳过 1 个" in repeated.stdout

    diary.write_text("# 记录\n修改后的命令行导入正文。\n", encoding="utf-8")
    changed = run_cli(database, "import-markdown", str(source), "--yes")
    assert changed.returncode == 0, changed.stderr
    assert "内容已变化" in changed.stdout
    assert "来源冲突" in changed.stdout
    assert "保留原记忆" in changed.stdout
    assert "首次命令行导入正文" in run_cli(
        database, "search", "首次命令行导入正文"
    ).stdout
    assert "修改后的命令行导入正文" in run_cli(
        database, "search", "修改后的命令行导入正文"
    ).stdout
