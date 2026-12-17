import json
from datetime import date, timedelta

import pytest

from memory_hub.cli import main


def run_cli(database, capsys, *arguments):
    result = main(["--db", str(database), *arguments])
    captured = capsys.readouterr()
    return result, captured.out, captured.err


def test_cli_add_and_edit_expiry(capsys, tmp_path):
    database = tmp_path / "expiry-add-edit.sqlite3"
    added, output, error = run_cli(
        database,
        capsys,
        "add",
        "保留完整记录正文。",
        "--title",
        "到期记录",
        "--expires-on",
        "2035-04-05",
        "--json",
    )

    assert added == 0, error
    record = json.loads(output)
    assert record["id"] == 1
    assert record["expires_on"] == "2035-04-05"
    assert record["title"] == "到期记录"
    assert record["content"] == "保留完整记录正文。"

    edited, output, error = run_cli(
        database,
        capsys,
        "edit",
        "1",
        "--expires-on",
        "2036-06-07",
        "--json",
    )
    assert edited == 0, error
    assert json.loads(output)["expires_on"] == "2036-06-07"

    cleared, output, error = run_cli(
        database, capsys, "edit", "1", "--clear-expires-on", "--json"
    )
    assert cleared == 0, error
    assert json.loads(output)["expires_on"] is None


def test_cli_expiry_list_json_human_and_filters(capsys, tmp_path):
    database = tmp_path / "expiry-list.sqlite3"
    old_content = "已到期的完整正文第一行。\n已到期的完整正文第二行。"
    future_date = (date.today() + timedelta(days=5)).isoformat()
    future_content = "即将到期但不能截断的正文。" * 20
    far_future = "9999-12-31"

    for content, title, expires_on in (
        (old_content, "历史事项", "2001-02-03"),
        (future_content, "近期事项", future_date),
        ("遥远事项正文。", "遥远事项", far_future),
    ):
        added, _, error = run_cli(
            database, capsys, "add", content, "--title", title,
            "--expires-on", expires_on, "--json",
        )
        assert added == 0, error

    listed, output, error = run_cli(database, capsys, "expiry", "list", "--json")
    assert listed == 0, error
    all_records = json.loads(output)
    assert [record["id"] for record in all_records] == [1, 2, 3]
    assert all_records[0]["expires_on"] == "2001-02-03"
    assert all_records[0]["title"] == "历史事项"
    assert all_records[0]["content"] == old_content

    expired, output, error = run_cli(
        database, capsys, "expiry", "list", "--status", "expired", "--json"
    )
    assert expired == 0, error
    assert [record["id"] for record in json.loads(output)] == [1]

    upcoming, output, error = run_cli(
        database, capsys, "expiry", "list", "--status", "upcoming", "--within", "10", "--json"
    )
    assert upcoming == 0, error
    assert [record["id"] for record in json.loads(output)] == [2]

    dated, output, error = run_cli(
        database,
        capsys,
        "expiry",
        "list",
        "--from",
        "2001-02-03",
        "--to",
        "2001-02-03",
        "--json",
    )
    assert dated == 0, error
    assert [record["id"] for record in json.loads(output)] == [1]

    human, output, error = run_cli(
        database, capsys, "expiry", "list", "--status", "expired"
    )
    assert human == 0, error
    assert "#1" in output
    assert "到期日：2001-02-03" in output
    assert "已过期" in output
    assert "标题：历史事项" in output
    assert old_content in output


def test_cli_expiry_within_zero_includes_only_memories_due_today(capsys, tmp_path):
    database = tmp_path / "expiry-within-zero.sqlite3"
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    for title, expires_on in (("今日到期", today), ("明日到期", tomorrow)):
        added, _, error = run_cli(
            database,
            capsys,
            "add",
            title,
            "--title",
            title,
            "--expires-on",
            expires_on,
            "--json",
        )
        assert added == 0, error

    listed, output, error = run_cli(
        database,
        capsys,
        "expiry",
        "list",
        "--status",
        "upcoming",
        "--within",
        "0",
        "--json",
    )

    assert listed == 0, error
    assert [record["title"] for record in json.loads(output)] == ["今日到期"]


def test_cli_expiry_review_filters_and_handles_each_interactive_action(
    capsys, monkeypatch, tmp_path
):
    database = tmp_path / "expiry-review.sqlite3"
    records = [
        ("范围之前的正文", "范围之前", "2020-01-01"),
        ("需要完整展示的第一行。\n第二行也必须展示。", "保留事项", "2020-01-02"),
        ("删除操作只针对本条。", "删除事项", "2020-01-03"),
        ("跳过后仍应保留到期日。", "跳过事项", "2020-01-04"),
        ("退出时展示的当前事项。", "退出事项", "2020-01-05"),
        ("退出后不应展示详情。", "后续事项", "2020-01-06"),
        ("未到期事项正文。", "未来事项", "9999-12-31"),
    ]
    for content, title, expires_on in records:
        added, _, error = run_cli(
            database,
            capsys,
            "add",
            content,
            "--title",
            title,
            "--expires-on",
            expires_on,
            "--json",
        )
        assert added == 0, error

    answers = iter(("不支持", "保留", "删除", "跳过", "退出"))
    prompts = []

    def answer(prompt):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    reviewed, output, error = run_cli(
        database,
        capsys,
        "expiry",
        "review",
        "--status",
        "expired",
        "--from",
        "2020-01-02",
        "--to",
        "2020-01-06",
    )

    assert reviewed == 0, error
    assert "到期复核候选（5 条）" in output
    assert "#1  到期日" not in output
    assert "#7  到期日" not in output
    assert "需要完整展示的第一行。\n第二行也必须展示。" in output
    assert "退出时展示的当前事项。" in output
    assert "退出后不应展示详情。" not in output
    assert "无效选项" in output
    assert "已保留记忆 #2" in output
    assert "已删除记忆 #3" in output
    assert "已跳过记忆 #4" in output
    assert "到期复核已退出" in output
    assert len(prompts) == 5

    kept, kept_output, kept_error = run_cli(database, capsys, "show", "2", "--json")
    assert kept == 0, kept_error
    kept_record = json.loads(kept_output)
    assert kept_record["content"] == records[1][0]
    assert kept_record["expires_on"] is None

    deleted, _, deleted_error = run_cli(database, capsys, "show", "3", "--json")
    assert deleted == 1
    assert "not found" in deleted_error

    skipped, skipped_output, skipped_error = run_cli(database, capsys, "show", "4", "--json")
    assert skipped == 0, skipped_error
    skipped_record = json.loads(skipped_output)
    assert skipped_record["content"] == records[3][0]
    assert skipped_record["expires_on"] == "2020-01-04"

    quit_item, quit_output, quit_error = run_cli(database, capsys, "show", "5", "--json")
    assert quit_item == 0, quit_error
    assert json.loads(quit_output)["expires_on"] == "2020-01-05"

    after_quit, after_quit_output, after_quit_error = run_cli(
        database, capsys, "show", "6", "--json"
    )
    assert after_quit == 0, after_quit_error
    assert json.loads(after_quit_output)["expires_on"] == "2020-01-06"


def test_cli_expiry_review_defaults_to_next_thirty_days(capsys, monkeypatch, tmp_path):
    database = tmp_path / "expiry-review-default.sqlite3"
    within_window = (date.today() + timedelta(days=30)).isoformat()
    beyond_window = (date.today() + timedelta(days=31)).isoformat()
    for title, expires_on in (("窗口内事项", within_window), ("窗口外事项", beyond_window)):
        added, _, error = run_cli(
            database,
            capsys,
            "add",
            title,
            "--title",
            title,
            "--expires-on",
            expires_on,
        )
        assert added == 0, error

    monkeypatch.setattr("builtins.input", lambda _: "跳过")
    reviewed, output, error = run_cli(database, capsys, "expiry", "review")

    assert reviewed == 0, error
    assert "到期复核候选（1 条）" in output
    assert "窗口内事项" in output
    assert "窗口外事项" not in output


def test_cli_edit_expiry_options_are_mutually_exclusive(capsys, tmp_path):
    database = tmp_path / "expiry-exclusive.sqlite3"

    with pytest.raises(SystemExit) as error:
        main([
            "--db",
            str(database),
            "edit",
            "1",
            "--expires-on",
            "2035-04-05",
            "--clear-expires-on",
        ])

    assert error.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_cli_expiry_help_uses_chinese_labels(capsys):
    with pytest.raises(SystemExit) as error:
        main(["expiry", "list", "--help"])

    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "用法：" in help_text
    assert "到期状态" in help_text
    assert "未来指定天数内到期" in help_text
