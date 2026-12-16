import json
from pathlib import Path

from memory_hub import cli
from memory_hub.store import MemoryStore


def make_source_records(database: Path) -> tuple[dict[str, object], dict[str, object]]:
    store = MemoryStore(database)
    try:
        earlier = store.add(
            "来源中的第一条正文。",
            source_file="chat-export.json",
            created_at="2026-05-01T09:00:00+00:00",
        )
        hit = store.add(
            "这是当前命中记录的正文。",
            source_file="chat-export.json",
            created_at="2026-05-01T09:30:00+00:00",
        )
        return earlier, hit
    finally:
        store.close()


def test_source_context_displays_matching_records_and_marks_current_hit(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "source-context.sqlite3"
    earlier, hit = make_source_records(database)

    result = cli.main(["source-context", str(hit["id"]), "--db", str(database)])

    assert result == 0
    output = capsys.readouterr().out
    assert f"来源上下文（记忆 #{hit['id']}）" in output
    assert "来源字段：source_file" in output
    assert "来源值：chat-export.json" in output
    assert f"#{earlier['id']}" in output
    assert f"【当前命中项】 #{hit['id']}" in output
    assert "时间：2026-05-01T09:00:00+00:00" in output
    assert "时间：2026-05-01T09:30:00+00:00" in output
    assert "正文：来源中的第一条正文。" in output
    assert "正文：这是当前命中记录的正文。" in output
    assert f"详情：memory-hub show {earlier['id']}" in output
    assert f"详情：memory-hub show {hit['id']}" in output
    assert output.count("【当前命中项】") == 1

    store = MemoryStore(database)
    try:
        assert store.get(hit["id"]) == hit
    finally:
        store.close()


def test_source_context_json_returns_the_store_context(tmp_path: Path, capsys) -> None:
    database = tmp_path / "source-context-json.sqlite3"
    _, hit = make_source_records(database)
    store = MemoryStore(database)
    expected = store.source_context(hit["id"])
    store.close()

    result = cli.main([
        "--db", str(database), "source-context", str(hit["id"]), "--json",
    ])

    assert result == 0
    assert json.loads(capsys.readouterr().out) == expected


def test_source_context_without_source_shows_chinese_hint_and_hit(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "no-source.sqlite3"
    store = MemoryStore(database)
    hit = store.add(
        "没有来源信息的记忆正文。",
        created_at="2026-05-02T10:00:00+00:00",
    )
    store.close()

    result = cli.main(["source-context", str(hit["id"]), "--db", str(database)])

    assert result == 0
    output = capsys.readouterr().out
    assert "该记忆没有来源信息，无法查找同源记录。" in output
    assert f"【当前命中项】 #{hit['id']}" in output
    assert "时间：2026-05-02T10:00:00+00:00" in output
    assert "正文：没有来源信息的记忆正文。" in output


def test_source_context_json_without_source_includes_chinese_message(
    tmp_path: Path, capsys
) -> None:
    database = tmp_path / "no-source-json.sqlite3"
    store = MemoryStore(database)
    hit = store.add("无来源正文。")
    store.close()

    result = cli.main([
        "source-context", str(hit["id"]), "--json", "--db", str(database),
    ])

    assert result == 0
    output = json.loads(capsys.readouterr().out)
    assert output["source_field"] is None
    assert output["source_value"] is None
    assert output["records"][0]["id"] == hit["id"]
    assert output["message"] == "该记忆没有来源信息，无法查找同源记录。"


def test_source_context_missing_id_reports_chinese_error(tmp_path: Path, capsys) -> None:
    database = tmp_path / "missing-source-context.sqlite3"

    result = cli.main(["source-context", "29", "--db", str(database)])

    assert result == 1
    assert "未找到编号为 29 的记忆。" in capsys.readouterr().err


def test_search_text_result_shows_source_context_command(capsys) -> None:
    cli._print_search_result(
        [{
            "id": 12,
            "content": "有来源的记忆",
            "source_file": "archive.json",
            "tags": [],
            "created_at": "2026-05-01T09:00:00+00:00",
            "title": None,
        }],
        json_output=False,
        timeline=False,
    )

    assert "查看来源上下文：memory-hub source-context 12" in capsys.readouterr().out
