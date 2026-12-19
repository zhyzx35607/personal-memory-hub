import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from memory_hub.cli import main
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


def test_fts_tags_edit_and_delete(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memories.sqlite3")
    note = store.add("The staging deploy window is Tuesday at 10", tags=["work", "release"])

    found = store.search("staging deploy", tags=["work"], limit=10)
    assert [item["id"] for item in found] == [note["id"]]
    note_date = note["created_at"][:10]
    date_matches = store.search("staging", after=note_date, before=note_date)
    assert [item["id"] for item in date_matches] == [note["id"]]
    assert store.search("staging", before="1900-01-01") == []
    assert store.search("staging", tag="unknown") == []

    edited = store.edit(note["id"], content="The production review is Friday", tags=["work"])
    assert edited is not None
    assert store.search("staging") == []
    assert [item["id"] for item in store.search("production", tag="work")] == [note["id"]]

    assert store.delete(note["id"])
    assert store.get(note["id"]) is None
    assert store.search("production") == []


def test_cli_add_search_edit_delete_persist_between_processes(tmp_path: Path) -> None:
    database = tmp_path / "persistent.sqlite3"

    added = run_cli(database, "add", "The staging deploy is Tuesday", "--tag", "work", "--json")
    assert added.returncode == 0, added.stderr
    note_id = json.loads(added.stdout)["id"]
    shown_text = run_cli(database, "show", str(note_id))
    assert shown_text.returncode == 0
    assert "The staging deploy is Tuesday" in shown_text.stdout

    searched = run_cli(database, "search", "staging", "--tag", "work", "--json")
    assert searched.returncode == 0, searched.stderr
    assert json.loads(searched.stdout)[0]["id"] == note_id

    edited = run_cli(database, "edit", str(note_id), "The deploy window moved to Wednesday", "--json")
    assert edited.returncode == 0, edited.stderr
    shown = run_cli(database, "show", str(note_id), "--json")
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["content"] == "The deploy window moved to Wednesday"

    deleted = run_cli(database, "delete", str(note_id), "--json")
    assert deleted.returncode == 0, deleted.stderr
    assert json.loads(deleted.stdout) == {"id": note_id, "deleted": True}
    assert json.loads(run_cli(database, "search", "deploy", "--json").stdout) == []


def test_cli_search_keeps_expired_records_and_returns_expiry_date(tmp_path: Path) -> None:
    database = tmp_path / "expired-search.sqlite3"
    store = MemoryStore(database)
    record = store.add(
        "The archived migration decision remains searchable.",
        title="Archived migration",
        expires_on="2001-02-03",
    )
    store.close()

    searched = run_cli(database, "search", "archived migration", "--json")

    assert searched.returncode == 0, searched.stderr
    results = json.loads(searched.stdout)
    assert [result["id"] for result in results] == [record["id"]]
    assert results[0]["expires_on"] == "2001-02-03"

    displayed = run_cli(database, "search", "archived migration")

    assert displayed.returncode == 0, displayed.stderr
    assert "到期状态：已过期（到期日：2001-02-03）" in displayed.stdout


def test_cli_knowledge_links_report_missing_memories_and_duplicates(tmp_path: Path) -> None:
    database = tmp_path / "knowledge-links.sqlite3"
    store = MemoryStore(database)
    first = store.add("Start with the core concept.")
    second = store.add("Apply the concept to an example.")
    store.close()

    missing_first = run_cli(database, "links", "add", "999999", str(second["id"]))
    assert missing_first.returncode == 1
    assert "错误：没有找到记忆 #999999。" in missing_first.stderr

    missing_related = run_cli(database, "links", "add", str(first["id"]), "999999")
    assert missing_related.returncode == 1
    assert "错误：没有找到记忆 #999999。" in missing_related.stderr

    added = run_cli(
        database,
        "links",
        "add",
        str(first["id"]),
        str(second["id"]),
        "--description",
        "Read the concept first.",
    )
    assert added.returncode == 0, added.stderr

    duplicate = run_cli(database, "links", "add", str(first["id"]), str(second["id"]))
    assert duplicate.returncode == 2
    assert "错误：这两条记忆已经关联" in duplicate.stderr


def test_cli_portable_backup_preview_and_restore(tmp_path: Path) -> None:
    source_database = tmp_path / "source.sqlite3"
    target_database = tmp_path / "target.sqlite3"
    backup_file = tmp_path / "backup.jsonl"

    source = MemoryStore(source_database)
    source.add("Source record that will conflict", title="Source conflict")
    source.add("Source record that is new", title="New record", tags=["portable"])
    source.close()

    target = MemoryStore(target_database)
    target.add("Different record occupying source ID", title="Target record")
    target.close()

    exported = run_cli(source_database, "backup", "export", "--out", str(backup_file))
    assert exported.returncode == 0, exported.stderr
    assert backup_file.exists()
    backup_file.write_text(backup_file.read_text(encoding="utf-8") + "{bad json}\n", encoding="utf-8")

    previewed = run_cli(target_database, "backup", "preview", str(backup_file))
    assert previewed.returncode == 0, previewed.stderr
    assert "新增 1 条" in previewed.stdout
    assert "重复 0 条" in previewed.stdout
    assert "冲突 1 条" in previewed.stdout
    assert "无效 1 条" in previewed.stdout
    assert "Source conflict" in previewed.stdout

    restored = run_cli(
        target_database,
        "backup",
        "restore",
        str(backup_file),
        "--conflicts",
        "keep-both",
    )
    assert restored.returncode == 0, restored.stderr
    assert "备份恢复完成" in restored.stdout

    target = MemoryStore(target_database)
    assert target.get(1)["title"] == "Target record"
    assert {target.get(2)["title"], target.get(3)["title"]} == {
        "New record",
        "Source conflict",
    }
    target.close()


def test_cli_search_finds_chinese_substring_in_memory_content(tmp_path: Path) -> None:
    database = tmp_path / "chinese-search.sqlite3"
    content = "周五备份演练改用对象存储，并由陈静复核恢复结果"

    added = run_cli(database, "add", content, "--json")
    assert added.returncode == 0, added.stderr
    record = json.loads(added.stdout)
    assert record["id"] == 1

    searched = run_cli(database, "search", "对象存储", "--json")
    assert searched.returncode == 0, searched.stderr
    matches = json.loads(searched.stdout)
    assert [match["id"] for match in matches] == [record["id"]]
    assert "对象存储" in matches[0]["snippet"]

    shown = run_cli(database, "show", "1")
    assert shown.returncode == 0, shown.stderr
    assert content in shown.stdout


def test_cli_search_matches_body_and_tags_and_reports_no_hits(tmp_path: Path) -> None:
    database = tmp_path / "body-and-tag-search.sqlite3"
    store = MemoryStore(database)
    body_content = "The marigold planting schedule is ready."
    body_match = store.add(
        body_content,
        tags=["garden-notes"],
        created_at="2024-03-15T09:30:00",
    )
    tag_match = store.add("Water the south bed before noon.", tags=["marigold"])
    store.close()

    searched = run_cli(database, "search", "marigold")

    assert searched.returncode == 0, searched.stderr
    assert f"#{body_match['id']}" in searched.stdout
    assert f"#{tag_match['id']}" in searched.stdout
    assert body_content in searched.stdout
    assert "标签：garden-notes" in searched.stdout
    assert "标签：marigold" in searched.stdout
    assert "2024-03-15 09:30" in searched.stdout

    no_hits = run_cli(database, "search", "absent-keyword")

    assert no_hits.returncode == 0, no_hits.stderr
    assert "没有找到符合当前搜索条件的记忆。" in no_hits.stdout


def test_cli_search_combines_repeated_tags_and_inclusive_date_filters(tmp_path: Path) -> None:
    database = tmp_path / "combined-search-filters.sqlite3"
    store = MemoryStore(database)
    target = store.add(
        "周五对象存储迁移方案已由李明确认。",
        tags=["项目", "复核"],
        created_at="2024-03-15T09:30:00+00:00",
    )
    missing_tag = store.add(
        "对象存储草案等待补充复核标签。",
        tags=["项目"],
        created_at="2024-03-15T10:30:00+00:00",
    )
    outside_date = store.add(
        "对象存储迁移方案记录在日期范围外。",
        tags=["项目", "复核"],
        created_at="2024-03-14T09:30:00+00:00",
    )
    store.close()

    searched = run_cli(
        database,
        "search",
        "对象存储",
        "--tag",
        "项目",
        "--tag",
        "复核",
        "--after",
        "2024-03-15",
        "--before",
        "2024-03-15",
    )

    assert searched.returncode == 0, searched.stderr
    assert f"#{target['id']}" in searched.stdout
    assert f"#{missing_tag['id']}" not in searched.stdout
    assert f"#{outside_date['id']}" not in searched.stdout
    assert "周五对象存储迁移方案已由李明确认。" in searched.stdout

    no_hits = run_cli(
        database,
        "search",
        "对象存储",
        "--tag",
        "项目",
        "--tag",
        "复核",
        "--after",
        "2024-03-16",
        "--before",
        "2024-03-16",
    )

    assert no_hits.returncode == 0, no_hits.stderr
    assert "没有找到符合所选标签及其他搜索条件的记忆。" in no_hits.stdout


def test_cli_search_help_explains_full_text_and_search_scope(tmp_path: Path) -> None:
    help_text = run_cli(tmp_path / "search-help.sqlite3", "search", "--help")

    assert help_text.returncode == 0, help_text.stderr
    assert "标题、正文和标签" in help_text.stdout
    assert "完整正文" in help_text.stdout


def test_cli_search_text_displays_full_chinese_body_with_tags_and_fixed_time(
    tmp_path: Path,
) -> None:
    database = tmp_path / "chinese-search-snippet.sqlite3"
    content = "周五备份演练已经完成。" * 12 + "对象存储" + "恢复结果由陈静复核。" * 24
    store = MemoryStore(database)
    record = store.add(
        content,
        title="对象存储恢复演练",
        tags=["备份", "复核"],
        created_at="2024-03-15T09:30:00",
    )
    store.close()

    searched = run_cli(database, "search", "对象存储")

    assert searched.returncode == 0, searched.stderr
    assert f"#{record['id']}" in searched.stdout
    assert content in searched.stdout
    assert "标签：备份、复核" in searched.stdout
    assert "2024-03-15 09:30" in searched.stdout


def test_cli_search_text_displays_full_multiline_body(tmp_path: Path) -> None:
    database = tmp_path / "multiline-search-snippet.sqlite3"
    content = (
        "前置会议记录和背景说明。" * 8
        + "\n第二段继续记录对象存储切换方案。\n"
        + "第三段补充验证步骤。" * 8
    )
    store = MemoryStore(database)
    store.add(content, title="分段迁移记录")
    store.close()

    searched = run_cli(database, "search", "对象存储")

    assert searched.returncode == 0, searched.stderr
    assert content in searched.stdout


def test_cli_search_text_displays_full_body_when_hit_is_at_end(tmp_path: Path) -> None:
    database = tmp_path / "search-body-end.sqlite3"
    content = "历史背景和执行记录。" * 20 + "\n最后一段的命中词终点词"
    store = MemoryStore(database)
    record = store.add(content, title="末尾命中")
    store.close()

    searched = run_cli(database, "search", "终点词")

    assert searched.returncode == 0, searched.stderr
    assert f"#{record['id']}" in searched.stdout
    assert content in searched.stdout


def test_cli_correct_query_creates_version_and_researches(tmp_path: Path) -> None:
    database = tmp_path / "correct-memory.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "北岸步道东入口集合，出发前确认开放时间。",
        title="北岸步道安排",
        tags=["出行"],
        source_url="https://example.com/north-bank-trail",
    )
    store.close()
    corrected_content = "北岸步道西入口集合，出发前确认开放时间。"

    corrected = run_cli(
        database,
        "correct",
        "北岸步道",
        input_text=f"1\n{corrected_content}\n是\n",
    )

    assert corrected.returncode == 0, corrected.stderr
    assert f"[1] #{original['id']} 北岸步道安排" in corrected.stdout
    assert "原文预览" in corrected.stdout
    assert "候选更正预览" in corrected.stdout
    assert "已在搜索结果中找到更正后的记忆" in corrected.stdout

    searched = run_cli(database, "search", "西入口", "--json")
    assert searched.returncode == 0, searched.stderr
    matches = json.loads(searched.stdout)
    assert len(matches) == 1
    corrected_id = matches[0]["id"]
    assert corrected_id != original["id"]
    assert matches[0]["content"] == corrected_content
    assert matches[0]["tags"] == ["出行"]
    assert matches[0]["source_url"] == "https://example.com/north-bank-trail"

    old_record = json.loads(run_cli(database, "show", str(original["id"]), "--json").stdout)
    assert old_record["content"] == "北岸步道东入口集合，出发前确认开放时间。"

    current_search = run_cli(database, "search", "北岸步道", "--json")
    assert current_search.returncode == 0, current_search.stderr
    assert [record["id"] for record in json.loads(current_search.stdout)] == [corrected_id]

    history = run_cli(database, "history", str(original["id"]), "--json")
    assert history.returncode == 0, history.stderr
    json.loads(history.stdout)
    assert str(original["id"]) in history.stdout
    assert str(corrected_id) in history.stdout
    assert old_record["content"] in history.stdout
    assert corrected_content in history.stdout
    assert history.stdout.index(old_record["content"]) < history.stdout.index(corrected_content)


def test_cli_correct_by_id_creates_version_and_copies_metadata(tmp_path: Path) -> None:
    database = tmp_path / "correct-by-id.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "The migration review is scheduled for Tuesday.",
        title="Migration review",
        tags=["work", "planning"],
        source_url="https://example.com/migration-review",
    )
    store.close()
    corrected_content = "The migration review is scheduled for Thursday."

    corrected = run_cli(
        database,
        "correct",
        "--id",
        str(original["id"]),
        input_text=f"{corrected_content}\n是\n",
    )

    assert corrected.returncode == 0, corrected.stderr
    assert "重新搜索" not in corrected.stdout
    searched = run_cli(database, "search", "Thursday", "--json")
    assert searched.returncode == 0, searched.stderr
    matches = json.loads(searched.stdout)
    assert len(matches) == 1
    corrected_id = matches[0]["id"]
    assert corrected_id != original["id"]
    assert matches[0]["content"] == corrected_content
    assert matches[0]["title"] == "Migration review"
    assert matches[0]["tags"] == ["planning", "work"]
    assert matches[0]["source_url"] == "https://example.com/migration-review"

    current_search = run_cli(database, "search", "migration review", "--json")
    assert current_search.returncode == 0, current_search.stderr
    assert [record["id"] for record in json.loads(current_search.stdout)] == [corrected_id]
    old_record = json.loads(run_cli(database, "show", str(original["id"]), "--json").stdout)
    assert old_record["content"] == "The migration review is scheduled for Tuesday."

    history = run_cli(database, "history", str(original["id"]), "--json")
    assert history.returncode == 0, history.stderr
    json.loads(history.stdout)
    assert str(original["id"]) in history.stdout
    assert str(corrected_id) in history.stdout
    assert old_record["content"] in history.stdout
    assert corrected_content in history.stdout

    human_history = run_cli(database, "history", str(original["id"]))
    assert human_history.returncode == 0, human_history.stderr
    assert "版本 1/2（已被取代）" in human_history.stdout
    assert f"后续由 #{corrected_id} 更正" in human_history.stdout
    assert "版本 2/2（当前版本）" in human_history.stdout
    assert f"更正自 #{original['id']}；当前版本" in human_history.stdout
    assert "来源网址：https://example.com/migration-review" in human_history.stdout
    assert "标签：planning、work" in human_history.stdout
    assert old_record["content"] in human_history.stdout
    assert corrected_content in human_history.stdout


def test_cli_correct_by_id_rejects_superseded_version(tmp_path: Path) -> None:
    database = tmp_path / "correct-superseded.sqlite3"
    store = MemoryStore(database)
    original = store.add("The migration review is scheduled for Tuesday.")
    current = store.create_correction(original["id"], "The migration review is scheduled for Thursday.")
    store.close()
    assert current is not None

    corrected = run_cli(
        database,
        "correct",
        "--id",
        str(original["id"]),
        input_text="This should not be requested.\n是\n",
    )

    assert corrected.returncode == 1
    assert f"记忆 #{original['id']}：该版本已被取代" in corrected.stderr
    assert f"当前版本 #{current['id']}" in corrected.stderr
    assert "请输入更正后的正文" not in corrected.stdout


def test_cli_restore_version_help_shows_complete_history_diff_restore_example(
    tmp_path: Path,
) -> None:
    help_result = run_cli(tmp_path / "restore-help.sqlite3", "restore-version", "--help")

    assert help_result.returncode == 0, help_result.stderr
    assert "先只读预览当前版本与来源版本的正文差异" in help_result.stdout
    assert "history 120" in help_result.stdout
    assert "diff 120 121 123" in help_result.stdout
    assert "restore-version --id 123 --version 121" in help_result.stdout
    assert "确认无误后输入“是”" in help_result.stdout


def test_cli_restore_version_preview_cancel_validation_and_confirmation(
    tmp_path: Path,
) -> None:
    database = tmp_path / "restore-version.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "The museum opens at 8 a.m.",
        title="Museum hours",
        tags=["travel"],
        source_url="https://example.com/museum-hours",
    )
    current = store.create_correction(original["id"], "The museum opens at 9 a.m.")
    unrelated = store.add("The library opens at 10 a.m.")
    store.close()
    assert current is not None

    original_id = int(original["id"])
    current_id = int(current["id"])
    unrelated_id = int(unrelated["id"])
    before_cancel = database.read_bytes()

    cancelled = run_cli(
        database,
        "restore-version",
        "--id",
        str(current_id),
        "--version",
        str(original_id),
        input_text="否\n",
    )

    assert cancelled.returncode == 0, cancelled.stderr
    assert "恢复预览" in cancelled.stdout
    assert "The museum opens at 8 a.m." in cancelled.stdout
    assert "The museum opens at 9 a.m." in cancelled.stdout
    assert "来源网址：https://example.com/museum-hours" in cancelled.stdout
    assert "已取消恢复，记忆未修改。" in cancelled.stdout
    assert database.read_bytes() == before_cancel

    before_invalid = json.loads(
        run_cli(database, "history", str(original_id), "--json").stdout
    )
    invalid_calls = (
        (current_id, original_id + unrelated_id + 1000),
        (current_id, unrelated_id),
        (original_id, original_id),
    )
    for target_id, source_id in invalid_calls:
        invalid = run_cli(
            database,
            "restore-version",
            "--id",
            str(target_id),
            "--version",
            str(source_id),
            input_text="是\n",
        )
        assert invalid.returncode == 1
        assert "Traceback" not in invalid.stderr
        assert database.read_bytes() == before_cancel
        after_invalid = json.loads(
            run_cli(database, "history", str(original_id), "--json").stdout
        )
        assert after_invalid == before_invalid

    restored = run_cli(
        database,
        "restore-version",
        "--id",
        str(current_id),
        "--version",
        str(original_id),
        input_text="是\n",
    )

    assert restored.returncode == 0, restored.stderr
    assert "恢复已保存" in restored.stdout
    assert "已从来源版本" in restored.stdout
    assert f"来源版本 #{original_id}" in restored.stdout
    assert f"恢复记忆 #{current_id}" in restored.stdout
    after_restore = json.loads(
        run_cli(database, "history", str(original_id), "--json").stdout
    )
    assert f"新当前版本编号为 #{after_restore[-1]['id']}" in restored.stdout
    assert [record["id"] for record in after_restore] == [
        original_id,
        current_id,
        after_restore[-1]["id"],
    ]
    assert [record["content"] for record in after_restore] == [
        "The museum opens at 8 a.m.",
        "The museum opens at 9 a.m.",
        "The museum opens at 8 a.m.",
    ]
    assert after_restore[-1]["supersedes_id"] == current_id
    assert [record["is_current"] for record in after_restore] == [False, False, True]


@pytest.mark.parametrize(
    "confirmation_response", ["否", "", None, "是"], ids=["cancel", "empty", "eof", "confirm"],
)
def test_cli_restore_version_json_previews_before_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    confirmation_response: str | None,
) -> None:
    database = tmp_path / "restore-version-json.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "The museum opens at 8 a.m.",
        title="Museum hours",
        tags=["travel"],
        source_url="https://example.com/museum-hours",
    )
    current = store.create_correction(original["id"], "The museum opens at 9 a.m.")
    store.close()
    assert current is not None

    original_id = int(original["id"])
    current_id = int(current["id"])
    before_confirmation = database.read_bytes()
    confirmation_previews: list[str] = []

    def confirm_restore() -> str:
        captured = capsys.readouterr()
        assert captured.out == ""
        confirmation_previews.append(captured.err)
        prompt = "确认恢复请输入“是”；其他输入或直接回车将取消："
        assert captured.err.endswith(prompt)
        for preview_line in (
            f"恢复预览：当前版本 #{current_id} → 来源版本 #{original_id}",
            f"恢复来源版本 #{original_id}：Museum hours",
            "正文：The museum opens at 8 a.m.",
            "来源网址：https://example.com/museum-hours",
            "标签：travel",
            "差异标记：- 为当前版本正文，+ 为恢复来源版本正文。",
            "-The museum opens at 9 a.m.",
            "+The museum opens at 8 a.m.",
        ):
            assert captured.err.index(preview_line) < captured.err.index(prompt)
        assert database.read_bytes() == before_confirmation
        if confirmation_response is None:
            raise EOFError
        return confirmation_response

    monkeypatch.setattr("builtins.input", confirm_restore)

    exit_code = main([
        "--db", str(database), "restore-version",
        "--id", str(current_id), "--version", str(original_id), "--json",
    ])

    assert exit_code == 0
    assert len(confirmation_previews) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["preview"]["current_id"] == current_id
    assert result["preview"]["source_version_id"] == original_id
    assert "-The museum opens at 9 a.m." in result["preview"]["diff"]["unified_diff"]
    assert "+The museum opens at 8 a.m." in result["preview"]["diff"]["unified_diff"]
    if confirmation_response != "是":
        assert result["cancelled"] is True
        assert "已取消恢复，记忆未修改。" in captured.err
        assert database.read_bytes() == before_confirmation
        return

    assert captured.err == ""
    assert result["restored"] is True
    assert result["current_id"] == current_id
    assert result["source_version_id"] == original_id
    assert result["new_version_id"] == result["record"]["id"]
    assert result["record"]["content"] == original["content"]
    assert result["record"]["supersedes_id"] == current_id
    store = MemoryStore(database, read_only=True)
    try:
        history = store.version_history(original_id)
    finally:
        store.close()
    assert [record["id"] for record in history] == [
        original_id, current_id, result["new_version_id"],
    ]
    assert [record["is_current"] for record in history] == [False, False, True]


def test_cli_correct_confirmation_can_cancel_without_changing_record(tmp_path: Path) -> None:
    database = tmp_path / "cancel-correction.sqlite3"
    store = MemoryStore(database)
    original = store.add(
        "北岸步道东入口集合。",
        title="北岸步道安排",
        tags=["出行"],
        source_url="https://example.com/north-bank-trail",
    )
    store.close()

    cancelled = run_cli(
        database,
        "correct",
        "北岸步道",
        input_text="1\n北岸步道西入口集合。\n\n",
    )

    assert cancelled.returncode == 0, cancelled.stderr
    assert "已取消更正，记忆未修改。" in cancelled.stdout
    shown = run_cli(database, "show", str(original["id"]), "--json")
    assert shown.returncode == 0, shown.stderr
    unchanged = json.loads(shown.stdout)
    assert unchanged["content"] == "北岸步道东入口集合。"
    assert unchanged["tags"] == ["出行"]
    assert unchanged["source_url"] == "https://example.com/north-bank-trail"
    unchanged_search = run_cli(database, "search", "北岸步道", "--json")
    assert unchanged_search.returncode == 0, unchanged_search.stderr
    assert [record["id"] for record in json.loads(unchanged_search.stdout)] == [original["id"]]
    assert json.loads(run_cli(database, "search", "西入口", "--json").stdout) == []


def test_cli_correct_only_updates_the_selected_database(tmp_path: Path) -> None:
    selected_database = tmp_path / "selected.sqlite3"
    other_database = tmp_path / "other.sqlite3"
    original_content = "The migration review is scheduled for Tuesday."
    selected_store = MemoryStore(selected_database)
    selected = selected_store.add(original_content, tags=["work"])
    selected_store.close()
    other_store = MemoryStore(other_database)
    other = other_store.add(original_content, tags=["work"])
    other_store.close()

    assert selected["id"] == other["id"]
    corrected_content = "The migration review is scheduled for Thursday."
    corrected = run_cli(
        selected_database,
        "correct",
        "migration review",
        input_text=f"1\n{corrected_content}\n是\n",
    )

    assert corrected.returncode == 0, corrected.stderr
    assert "更正已保存。" in corrected.stdout
    selected_record = run_cli(selected_database, "show", str(selected["id"]), "--json")
    other_record = run_cli(other_database, "show", str(other["id"]), "--json")
    assert selected_record.returncode == 0, selected_record.stderr
    assert other_record.returncode == 0, other_record.stderr
    assert json.loads(selected_record.stdout)["content"] == original_content
    assert json.loads(other_record.stdout)["content"] == original_content
    selected_search = run_cli(selected_database, "search", "Thursday", "--json")
    other_search = run_cli(other_database, "search", "Thursday", "--json")
    assert selected_search.returncode == 0, selected_search.stderr
    assert other_search.returncode == 0, other_search.stderr
    selected_matches = json.loads(selected_search.stdout)
    assert len(selected_matches) == 1
    assert selected_matches[0]["id"] != selected["id"]
    assert selected_matches[0]["content"] == corrected_content
    assert json.loads(other_search.stdout) == []


def test_cli_add_saves_an_explicit_record_time_for_historical_memories(tmp_path: Path) -> None:
    database = tmp_path / "historical-memories.sqlite3"

    added = run_cli(
        database,
        "add",
        "那年今天的旅行记录",
        "--tag",
        "旅行",
        "--created-at",
        "2018-06-12T09:30:00+08:00",
        "--json",
    )

    assert added.returncode == 0, added.stderr
    record = json.loads(added.stdout)
    assert record["created_at"] == "2018-06-12T09:30:00+08:00"
    assert record["tags"] == ["旅行"]


def test_cli_on_this_day_defaults_to_historical_same_day_and_uses_snippets(
    tmp_path: Path,
) -> None:
    database = tmp_path / "on-this-day.sqlite3"
    long_content = "这是一段很长的历史记录正文，用于确认回顾结果只展示摘要。" * 20

    records = {}
    for key, content, created_at in (
        (
            "historical",
            long_content,
            "2020-06-12T09:00:00+00:00",
        ),
        (
            "current_year",
            "今年的同日记录",
            "2026-06-12T09:00:00+00:00",
        ),
        (
            "future_year",
            "未来年的同日记录",
            "2027-06-12T09:00:00+00:00",
        ),
        (
            "adjacent_date",
            "相邻日期的记录",
            "2020-06-13T09:00:00+00:00",
        ),
    ):
        arguments = [
            "add",
            content,
            "--title",
            key,
            "--created-at",
            created_at,
        ]
        if key == "historical":
            arguments.extend(("--tag", "旅行", "--tag", "照片"))
        added = run_cli(database, *arguments, "--json")
        assert added.returncode == 0, added.stderr
        records[key] = json.loads(added.stdout)

    reviewed = run_cli(
        database,
        "on-this-day",
        "--date",
        "2026-06-12",
        "--json",
    )

    assert reviewed.returncode == 0, reviewed.stderr
    payload = json.loads(reviewed.stdout)
    assert payload["date"] == "2026-06-12"
    assert payload["count"] == 1
    assert [group["year"] for group in payload["groups"]] == [2020]
    items = [item for group in payload["groups"] for item in group["items"]]
    assert [item["id"] for item in items] == [records["historical"]["id"]]
    match = items[0]
    assert set(payload) == {"date", "count", "groups"}
    assert set(match) == {"id", "title", "effective_date", "snippet", "tags"}
    assert match["effective_date"] == "2020-06-12"
    assert match["title"] == "historical"
    assert match["tags"] == ["旅行", "照片"]
    assert "content" not in match
    assert match["snippet"].startswith(long_content[:100])
    assert len(match["snippet"]) < len(long_content)
    assert records["current_year"]["id"] not in {item["id"] for item in items}
    assert records["future_year"]["id"] not in {item["id"] for item in items}
    assert records["adjacent_date"]["id"] not in {item["id"] for item in items}

    displayed = run_cli(database, "on-this-day", "--date", "2026-06-12")

    assert displayed.returncode == 0, displayed.stderr
    assert "historical" in displayed.stdout
    assert match["snippet"] in displayed.stdout
    assert "标签" in displayed.stdout
    assert "旅行" in displayed.stdout
    assert "照片" in displayed.stdout
    assert long_content not in displayed.stdout
    assert f"memory-hub show {records['historical']['id']}" in displayed.stdout

    empty = run_cli(database, "on-this-day", "--date", "2026-07-01")

    assert empty.returncode == 0, empty.stderr
    assert "未找到 2026-07-01 之前年份的往年今日记忆。" in empty.stdout


def test_cli_on_this_day_matches_historical_february_29_records(
    tmp_path: Path,
) -> None:
    database = tmp_path / "on-this-day-leap-day.sqlite3"
    records = {}
    for key, content, created_at in (
        ("historical", "闰日历史记录", "2020-02-29T09:00:00+00:00"),
        ("current_year", "今年的闰日记录", "2024-02-29T09:00:00+00:00"),
        ("adjacent_date", "相邻日期记录", "2020-03-01T09:00:00+00:00"),
    ):
        added = run_cli(
            database,
            "add",
            content,
            "--title",
            key,
            "--created-at",
            created_at,
            "--json",
        )
        assert added.returncode == 0, added.stderr
        records[key] = json.loads(added.stdout)

    reviewed = run_cli(
        database,
        "on-this-day",
        "--date",
        "2024-02-29",
        "--json",
    )

    assert reviewed.returncode == 0, reviewed.stderr
    payload = json.loads(reviewed.stdout)
    items = [item for group in payload["groups"] for item in group["items"]]
    assert payload["count"] == 1
    assert [item["id"] for item in items] == [records["historical"]["id"]]
    assert items[0]["effective_date"] == "2020-02-29"
    assert records["current_year"]["id"] not in {item["id"] for item in items}
    assert records["adjacent_date"]["id"] not in {item["id"] for item in items}


def test_cli_on_this_day_rejects_invalid_date_removed_mode_and_timezone(
    tmp_path: Path,
) -> None:
    database = tmp_path / "on-this-day-errors.sqlite3"

    invalid_date = run_cli(database, "on-this-day", "--date", "2026-02-30")
    assert invalid_date.returncode == 2
    assert "日期必须采用 YYYY-MM-DD 格式" in invalid_date.stderr

    invalid_mode = run_cli(database, "on-this-day", "--mode", "day")
    assert invalid_mode.returncode == 2
    assert "unrecognized arguments" in invalid_mode.stderr
    assert "--mode" in invalid_mode.stderr

    invalid_timezone = run_cli(
        database,
        "on-this-day",
        "--date",
        "2026-06-12",
        "--timezone",
        "Mars/Olympus_Mons",
    )
    assert invalid_timezone.returncode == 2
    assert "错误：时区必须是有效的 IANA 时区名称" in invalid_timezone.stderr


def test_cli_exports_selected_memories_to_markdown(tmp_path: Path) -> None:
    database = tmp_path / "markdown-bundle.sqlite3"
    destination = tmp_path / "archive" / "selected.md"
    store = MemoryStore(database)
    first = store.add(
        "The project should launch in May.", title="Launch timing", tags=["project", "plan"],
        source_url="https://example.com/launch",
    )
    second = store.add(
        "Keep the migration checklist with the release notes.", title="Migration checklist",
        tags=["release"], source_url="https://example.com/migration",
    )

    exported = run_cli(
        database,
        "export-markdown", str(first["id"]), str(second["id"]), "--out", str(destination),
        "--title", "本地归档",
        "--note", f'{first["id"]}=Discussed with the team',
        "--note", f'{second["id"]}=Review before launch', "--json",
    )

    assert exported.returncode == 0, exported.stderr
    assert json.loads(exported.stdout) == {
        "path": str(destination), "ids": [first["id"], second["id"]], "count": 2,
    }
    markdown = destination.read_text(encoding="utf-8")
    assert markdown.startswith("# 本地归档\n")
    assert markdown.index("Launch timing") < markdown.index("Migration checklist")
    assert "https://example.com/launch" in markdown
    assert "https://example.com/migration" in markdown
    assert "project" in markdown and "release" in markdown
    assert "Discussed with the team" in markdown
    assert "Review before launch" in markdown


def test_cli_duplicate_review_merge_search_and_keep(tmp_path: Path) -> None:
    database = tmp_path / "duplicates.sqlite3"
    store = MemoryStore(database)
    first = store.add(
        "Rotate the archive backup each Friday and verify a restore from the saved copy.",
        title="Friday archive backup",
        tags=["operations"],
        source_url="https://example.com/backup-runbook",
    )
    second = store.add(
        "Each Friday, rotate the archive backup and verify restoring the saved copy.",
        title="Archive backup on Friday",
        tags=["backup"],
        source_url="https://example.com/restore-checklist",
    )
    keep_first = store.add(
        "The product review meeting is held each Monday morning in room Cedar.",
        title="Monday product review",
        source_url="https://example.com/product-review",
    )
    keep_second = store.add(
        "Every Monday morning, hold the product review meeting in room Cedar.",
        title="Product review on Monday",
        source_url="https://example.com/meeting-room",
    )

    listed = run_cli(database, "duplicates", "list", "--json")
    assert listed.returncode == 0, listed.stderr
    groups = json.loads(listed.stdout)
    matching_group = next(
        group for group in groups
        if {record["id"] for record in group["records"]} >= {first["id"], second["id"]}
    )
    listed_records = {record["id"]: record for record in matching_group["records"]}
    assert "saved copy" in listed_records[first["id"]]["content"]
    assert listed_records[second["id"]]["source_url"] == "https://example.com/restore-checklist"

    final_content = (
        "Every Friday, rotate the archive backup and verify a restore from the saved copy. "
        "Use the restore checklist when validating recovery."
    )
    merged = run_cli(
        database,
        "duplicates", "merge", str(first["id"]), str(second["id"]),
        "--content", final_content, "--json",
    )
    assert merged.returncode == 0, merged.stderr
    merge_result = json.loads(merged.stdout)
    merged_record = merge_result["record"]
    assert merged_record["id"] == first["id"]
    assert merged_record["content"] == final_content
    merged_sources = json.dumps(merge_result["merged_sources"])
    assert "https://example.com/backup-runbook" in merged_sources
    assert "https://example.com/restore-checklist" in merged_sources
    assert "Rotate the archive backup each Friday" in merged_sources
    assert "Each Friday, rotate the archive backup" in merged_sources
    assert merge_result["merged_ids"] == [second["id"]]
    shown_after_merge = run_cli(database, "show", str(first["id"]))
    assert shown_after_merge.returncode == 0, shown_after_merge.stderr
    assert "Rotate the archive backup each Friday" in shown_after_merge.stdout
    assert "Each Friday, rotate the archive backup" in shown_after_merge.stdout
    assert "https://example.com/backup-runbook" in shown_after_merge.stdout
    assert "https://example.com/restore-checklist" in shown_after_merge.stdout
    searched = run_cli(database, "search", "archive Friday backup", "--json")
    assert searched.returncode == 0, searched.stderr
    assert [record["id"] for record in json.loads(searched.stdout)] == [first["id"]]

    kept = run_cli(
        database, "duplicates", "keep", str(keep_first["id"]), str(keep_second["id"]), "--json"
    )
    assert kept.returncode == 0, kept.stderr
    assert [item["id"] for item in json.loads(kept.stdout)["kept"]] == [
        keep_first["id"], keep_second["id"]
    ]
    assert run_cli(database, "show", str(keep_first["id"]), "--json").returncode == 0
    assert run_cli(database, "show", str(keep_second["id"]), "--json").returncode == 0
    after_keep = run_cli(database, "duplicates", "list", "--json")
    assert after_keep.returncode == 0, after_keep.stderr
    assert not any(
        {record["id"] for record in group["records"]} >= {keep_first["id"], keep_second["id"]}
        for group in json.loads(after_keep.stdout)
    )
    kept_search = run_cli(database, "search", "product review Monday morning", "--json")
    assert kept_search.returncode == 0, kept_search.stderr
    assert {record["id"] for record in json.loads(kept_search.stdout)} >= {
        keep_first["id"], keep_second["id"]
    }


def test_cli_timeline_search_filters_linked_records(tmp_path: Path) -> None:
    database = tmp_path / "timeline.sqlite3"
    store = MemoryStore(database)
    match = store.add("The launch decision is to ship Friday", tags=["release"], title="Launch decision",
                      people=["Ada"], project="demo")
    nearby = store.add("Review the launch checklist", title="Launch checklist", project="demo")

    searched = run_cli(database, "search", "launch decision", "--project", "demo", "--person", "Ada",
                       "--tag", "release", "--timeline", "--json")

    assert searched.returncode == 0, searched.stderr
    payload = json.loads(searched.stdout)
    assert payload["count"] == 1
    card = payload["groups"][0]["results"][0]
    assert card["id"] == match["id"]
    assert card["matched_terms"] == ["launch", "decision"]
    assert card["source_action"]["href"] == f"/records/{match['id']}"
    assert card["neighbors"][0]["id"] == nearby["id"]


def test_markdown_import_keeps_body_and_reads_frontmatter(tmp_path: Path) -> None:
    source = tmp_path / "notes"
    source.mkdir()
    (source / "deploy.md").write_text(
        "---\ntitle: Deployment notes\ntags: [work, release]\n---\n"
        "# Deployments\nThe staging window is Tuesday.\n",
        encoding="utf-8",
    )
    store = MemoryStore(tmp_path / "import.sqlite3")

    imported = store.import_markdown(source)

    assert len(imported) == 1
    assert imported[0]["title"] == "Deployments"
    assert imported[0]["tags"] == ["release", "work"]
    assert "# Deployments" in imported[0]["content"]
    assert [item["id"] for item in store.search("Tuesday")] == [imported[0]["id"]]


def test_capture_review_promote_and_search(tmp_path: Path) -> None:
    database = tmp_path / "inbox.sqlite3"

    captured = run_cli(database, "capture", "Decide on the new backup policy", "--tag", "work", "--json")
    assert captured.returncode == 0, captured.stderr
    item = json.loads(captured.stdout)
    assert item["status"] == "open"
    assert item["tags"] == ["work"]

    review = run_cli(database, "review", "--date", "today", "--json")
    assert review.returncode == 0, review.stderr
    assert [entry["id"] for entry in json.loads(review.stdout)] == [item["id"]]

    promoted = run_cli(database, "review", "--date", "today", "--promote", str(item["id"]), "--json")
    assert promoted.returncode == 0, promoted.stderr
    memory = json.loads(promoted.stdout)["memory"]
    assert memory["content"] == "Decide on the new backup policy"
    assert memory["tags"] == ["work"]

    searched = run_cli(database, "search", "new backup policy", "--tag", "work", "--json")
    assert searched.returncode == 0, searched.stderr
    assert json.loads(searched.stdout)[0]["id"] == memory["id"]


def test_capture_reads_stdin_and_keeps_source_metadata(tmp_path: Path) -> None:
    database = tmp_path / "stdin.sqlite3"
    captured = run_cli(
        database,
        "capture",
        "-",
        "--source",
        "meeting",
        "--source-url",
        "https://example.com/notes",
        "--json",
        input_text="Ask Morgan about the migration plan\n",
    )

    assert captured.returncode == 0, captured.stderr
    item = json.loads(captured.stdout)
    assert item["content"] == "Ask Morgan about the migration plan"
    assert item["source"] == "meeting"
    assert item["source_url"] == "https://example.com/notes"


def test_cli_review_edits_tags_archives_and_captures_urls(tmp_path: Path) -> None:
    database = tmp_path / "review-actions.sqlite3"
    captured = run_cli(
        database, "capture", "https://example.com/backup-guide", "--tag", "reading", "--json"
    )
    assert captured.returncode == 0, captured.stderr
    item = json.loads(captured.stdout)
    assert item["source_url"] == "https://example.com/backup-guide"

    edited = run_cli(
        database, "review", "--date", "today", "--edit", str(item["id"]), "Keep this backup guide"
    )
    assert edited.returncode == 0, edited.stderr
    tagged = run_cli(
        database, "review", "--date", "today", "--tag", str(item["id"]), "reading", "work", "--json"
    )
    assert tagged.returncode == 0, tagged.stderr
    assert json.loads(tagged.stdout)["tags"] == ["reading", "work"]

    archived = run_cli(database, "review", "--date", "today", "--archive", str(item["id"]), "--json")
    assert archived.returncode == 0, archived.stderr
    assert json.loads(archived.stdout)["status"] == "archived"
    remaining = run_cli(database, "review", "--date", "today", "--json")
    assert remaining.returncode == 0, remaining.stderr
    assert json.loads(remaining.stdout) == []
