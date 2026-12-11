"""真实 HTTP 与 SQLite 流程：创建卡片、复习后重启并恢复掌握状态。"""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def _request(url: str, method: str = "GET", body: object | None = None) -> object:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with urlopen(request) as response:
        return json.load(response)


def _expect_bad_request(url: str, body: object) -> dict[str, object]:
    try:
        _request(url, "POST", body)
    except HTTPError as error:
        assert error.code == 400
        return json.load(error)
    raise AssertionError("预期请求被拒绝")


def _start(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop(server: HTTPServer, thread: Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def test_review_card_http_flow_survives_application_restart(tmp_path: Path) -> None:
    database = tmp_path / "flashcards.sqlite3"
    store = MemoryStore(database)
    note = store.add(
        "SQLite 用事务保证一组数据库操作要么全部成功，要么全部回滚。",
        tags=["数据库"],
        title="SQLite 事务",
        source_url="https://example.org/sqlite-transactions",
    )
    server, thread, base = _start(store)
    try:
        page = urlopen(base + "/review").read().decode("utf-8")
        assert "复习卡片" in page and "翻面查看答案" in page
        assert 'id="status-filter"' in page and "查看来源内容" in page
        tagged_page = urlopen(base + "/review?tag=" + quote("数据库")).read().decode("utf-8")
        assert 'id="tag-filter"' in tagged_page
        assert "new URLSearchParams(location.search).get('tag')" in tagged_page
        detail = urlopen(base + f"/records/{note['id']}").read().decode("utf-8")
        assert "创建复习卡" in detail and "保存修改" in detail and "删除卡片" in detail
        source = _request(base + f"/api/records/{note['id']}")
        assert source["content"].startswith("SQLite 用事务")

        created = _request(
            base + "/api/review-cards",
            "POST",
            {
                "note_id": note["id"],
                "excerpt": "SQLite 用事务保证操作全部成功或全部回滚。",
                "question": "SQLite 事务提供什么保证？",
                "answer": "一组操作要么全部成功，要么全部回滚。",
            },
        )["card"]
        assert created["note_id"] == note["id"]
        assert created["due_on"] == created["created_at"][:10]
        card_detail = _request(base + f"/api/review-cards/{created['id']}")
        assert card_detail["source_content"] == note["content"]
        assert card_detail["source_url"] == "https://example.org/sqlite-transactions"

        edited = _request(
            base + f"/api/review-cards/{created['id']}",
            "POST",
            {
                "excerpt": "事务中的操作共同提交或回滚。",
                "question": "SQLite 事务如何保证原子性？",
                "answer": "事务中的操作要么全部提交，要么全部回滚。",
            },
        )["card"]
        assert edited["question"] == "SQLite 事务如何保证原子性？"
        assert edited["answer"] == "事务中的操作要么全部提交，要么全部回滚。"

        today = _request(base + "/api/review-cards/today")
        assert today["due_count"] == 1
        assert today["cards"][0]["question"] == "SQLite 事务如何保证原子性？"
        due = _request(base + "/api/review-cards?status=due")
        assert [card["id"] for card in due] == [created["id"]]
        tagged_due = _request(
            base + "/api/review-cards?status=due&tag=" + quote("数据库")
        )
        assert [card["id"] for card in tagged_due] == [created["id"]]
        assert tagged_due[0]["tags"] == ["数据库"]
        assert _request(base + "/api/review-card-tags") == ["数据库"]
        assert _request(base + "/api/review-cards?status=due&tag=" + quote("无关标签")) == []
        reviewed = _request(
            base + f"/api/review-cards/{created['id']}/answer",
            "POST",
            {"remembered": True},
        )["card"]
        assert reviewed["review_count"] == 1
        assert reviewed["interval_days"] == 1
        upcoming = _request(base + "/api/review-cards?status=upcoming")
        assert [card["id"] for card in upcoming] == [created["id"]]
        assert "已到期" in _expect_bad_request(
            base + f"/api/review-cards/{created['id']}/answer", {"remembered": True}
        )["error"]

        paused_card = _request(
            base + "/api/review-cards",
            "POST",
            {
                "note_id": note["id"],
                "excerpt": "事务操作",
                "question": "操作失败时如何处理？",
                "answer": "整体回滚。",
            },
        )["card"]
        _request(base + f"/api/review-cards/{paused_card['id']}/pause", "POST", {"paused": True})
        paused = _request(base + "/api/review-cards?status=paused")
        assert [card["id"] for card in paused] == [paused_card["id"]]
        assert "已到期" in _expect_bad_request(
            base + f"/api/review-cards/{paused_card['id']}/answer", {"remembered": True}
        )["error"]
        deleted = _request(
            base + f"/api/review-cards/{paused_card['id']}", "DELETE"
        )
        assert deleted["deleted"] is True
        assert _request(base + "/api/review-cards?status=paused") == []
    finally:
        _stop(server, thread)
        store.close()

    # Reopen the same on-disk database through a fresh application/store instance.
    reopened_store = MemoryStore(database)
    reopened_server, reopened_thread, reopened_base = _start(reopened_store)
    try:
        restored = _request(
            reopened_base + f"/api/review-cards?note_id={note['id']}"
        )[0]
        assert restored["id"] == created["id"]
        assert restored["question"] == "SQLite 事务如何保证原子性？"
        assert restored["answer"] == "事务中的操作要么全部提交，要么全部回滚。"
        assert restored["excerpt"] == "事务中的操作共同提交或回滚。"
        assert restored["review_count"] == 1
        assert restored["interval_days"] == 1
        assert restored["due_on"] == reviewed["due_on"]
        assert _request(reopened_base + "/api/review-cards/today")["due_count"] == 0
    finally:
        _stop(reopened_server, reopened_thread)
        reopened_store.close()
