from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _start_server(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop_server(server: HTTPServer, thread: Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def _get_json(url: str) -> dict[str, object]:
    with urlopen(url) as response:
        return json.load(response)


def _get_error(url: str, status: int) -> dict[str, object]:
    try:
        _get_json(url)
    except HTTPError as error:
        assert error.code == status
        return json.load(error)
    raise AssertionError(f"expected HTTP {status} for {url}")


def test_version_diff_api_returns_cli_shaped_diff_and_is_read_only(tmp_path) -> None:
    database = tmp_path / "version-diff-api.sqlite3"
    store = MemoryStore(database)
    before = store.add(
        "第一行：会议安排。\n第二行：旧时间 09:00。",
        title="中文计划",
        source_url="https://example.org/old",
    )
    after = store.create_correction(
        before["id"], "第一行：会议安排。\n第二行：新时间 10:00。"
    )
    assert after is not None
    current = store.create_correction(after["id"], str(after["content"]))
    assert current is not None
    server, thread, base = _start_server(store)
    database_before_requests = database.read_bytes()
    try:
        result = _get_json(
            f"{base}/api/records/{before['id']}/version-diff"
            f"?before={before['id']}&after={after['id']}"
        )

        assert result["memory_id"] == before["id"]
        assert result["before"]["id"] == before["id"]
        assert result["after"]["id"] == after["id"]
        assert result["current"]["id"] == current["id"]
        assert result["changed"] is True
        assert " 第一行：会议安排。" in result["unified_diff"]
        assert "-第二行：旧时间 09:00。" in result["unified_diff"]
        assert "+第二行：新时间 10:00。" in result["unified_diff"]
        assert set(result) == {
            "memory_id",
            "before",
            "after",
            "current",
            "changed",
            "unified_diff",
        }

        unchanged = _get_json(
            f"{base}/api/records/{before['id']}/version-diff"
            f"?before={after['id']}&after={current['id']}"
        )
        assert after["id"] != current["id"]
        assert unchanged["changed"] is False
        assert unchanged["unified_diff"] == []
        assert unchanged["before"]["id"] != unchanged["after"]["id"]
        assert unchanged["before"]["content"] == unchanged["after"]["content"]
        assert unchanged["message"] == "两个版本的正文相同，没有差异。"
    finally:
        _stop_server(server, thread)
        store.close()

    assert database.read_bytes() == database_before_requests


def test_version_diff_api_handles_missing_and_cross_memory_versions(tmp_path) -> None:
    store = MemoryStore(tmp_path / "version-diff-api-errors.sqlite3")
    original = store.add("指定记忆正文。")
    correction = store.create_correction(original["id"], "指定记忆的新正文。")
    unrelated = store.add("独立记忆的秘密正文。")
    assert correction is not None
    server, thread, base = _start_server(store)
    try:
        missing_memory = _get_error(
            f"{base}/api/records/999999/version-diff?before=1&after=2", 404
        )
        assert "找不到记忆" in str(missing_memory["error"])

        missing_version = _get_error(
            f"{base}/api/records/{original['id']}/version-diff"
            f"?before=999999&after={correction['id']}",
            404,
        )
        assert "找不到版本" in str(missing_version["error"])
        assert "独立记忆的秘密正文" not in json.dumps(missing_version, ensure_ascii=False)

        cross_memory_version = _get_error(
            f"{base}/api/records/{original['id']}/version-diff"
            f"?before={original['id']}&after={unrelated['id']}",
            400,
        )
        assert "不属于指定记忆" in str(cross_memory_version["error"])
        assert "同一条记忆更正链" in str(cross_memory_version["error"])
        assert "独立记忆的秘密正文" not in json.dumps(
            cross_memory_version, ensure_ascii=False
        )
    finally:
        _stop_server(server, thread)
        store.close()


def test_version_diff_api_strictly_validates_query_parameters(tmp_path) -> None:
    store = MemoryStore(tmp_path / "version-diff-api-parameters.sqlite3")
    before = store.add("版本正文。")
    after = store.create_correction(before["id"], "更正正文。")
    assert after is not None
    server, thread, base = _start_server(store)
    endpoint = f"{base}/api/records/{before['id']}/version-diff"
    try:
        invalid_queries = (
            "",
            f"before={before['id']}",
            f"after={after['id']}",
            f"before={before['id']}&before={before['id']}&after={after['id']}",
            f"before={before['id']}&after={after['id']}&extra=1",
            f"before=0&after={after['id']}",
            f"before={before['id']}&after=-1",
            f"before=x&after={after['id']}",
            f"before=9223372036854775808&after={after['id']}",
            f"before={before['id']}&after=%2",
            "before=x&after=y&extra=1&fourth=1&fifth=1&sixth=1&seventh=1&eighth=1&ninth=1",
        )
        for query in invalid_queries:
            error = _get_error(f"{endpoint}?{query}", 400)
            assert error.get("error")
            assert any("\u4e00" <= character <= "\u9fff" for character in str(error["error"]))
        oversized_memory = _get_error(
            f"{base}/api/records/9223372036854775808/version-diff"
            f"?before={before['id']}&after={after['id']}",
            400,
        )
        assert "记忆编号" in oversized_memory["error"]
    finally:
        _stop_server(server, thread)
        store.close()
