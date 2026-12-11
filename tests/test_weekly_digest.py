"""周报页面与 CLI 的端到端功能检查。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def _start_server(store: MemoryStore) -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop_server(server: HTTPServer, thread: Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def test_weekly_digest_filters_and_exports_original_links(tmp_path: Path) -> None:
    database = tmp_path / "weekly.sqlite3"
    store = MemoryStore(database)
    bookmark = store.add(
        "网页摘要",
        tags=["reading", "design"],
        title="无障碍设计指南",
        record_type="bookmark",
        source_url="https://example.com/accessibility-guide",
        created_at="2025-03-04T12:00:00+00:00",
    )
    store.save_bookmark_note(bookmark["id"], "先复用可访问性检查表。")
    note = store.add(
        "记录发布前的检查项。",
        tags=["reading"],
        title="发布检查笔记",
        source_url="https://example.com/release-checklist",
        created_at="2025-03-05T12:00:00+00:00",
    )
    store.add(
        "另一个标签",
        tags=["later"],
        title="稍后阅读",
        record_type="bookmark",
        source_url="https://example.com/later",
        created_at="2025-03-05T12:00:00+00:00",
    )
    store.add(
        "早于范围",
        tags=["reading"],
        title="上周网页",
        record_type="bookmark",
        source_url="https://example.com/last-week",
        created_at="2025-02-28T12:00:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        page = urlopen(base + "/weekly-digest").read().decode("utf-8")
        assert 'name="after"' in page and 'name="before"' in page
        assert "下载 Markdown" in page

        query = urlencode(
            [
                ("after", "2025-03-01"),
                ("before", "2025-03-07"),
                ("tag", "reading"),
            ]
        )
        with urlopen(base + "/api/weekly-digest?" + query) as response:
            digest = json.load(response)
        assert {item["id"] for item in digest["entries"]} == {bookmark["id"], note["id"]}
        assert "先复用可访问性检查表。" in digest["markdown"]
        assert "记录发布前的检查项。" in digest["markdown"]
        assert "https://example.com/accessibility-guide" in digest["markdown"]
        assert "https://example.com/release-checklist" in digest["markdown"]
        assert "https://example.com/last-week" not in digest["markdown"]

        filtered_query = query + "&type=bookmark"
        with urlopen(base + "/api/weekly-digest?" + filtered_query) as response:
            filtered = json.load(response)
        assert [item["id"] for item in filtered["entries"]] == [bookmark["id"]]

        markdown_query = filtered_query + "&format=markdown"
        with urlopen(base + "/api/weekly-digest?" + markdown_query) as response:
            downloaded = response.read().decode("utf-8")
        assert "无障碍设计指南" in downloaded
        assert "https://example.com/accessibility-guide" in downloaded
        assert "先复用可访问性检查表。" in downloaded
        assert "发布检查笔记" not in downloaded
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    destination = tmp_path / "知识周报.md"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    exported = subprocess.run(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "weekly-digest",
            "--from",
            "2025-03-01",
            "--to",
            "2025-03-07",
            "--type",
            "bookmark",
            "--tag",
            "reading",
            "--out",
            str(destination),
        ],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "无障碍设计指南" in markdown
    assert "https://example.com/accessibility-guide" in markdown
    assert "先复用可访问性检查表。" in markdown
    assert "发布检查笔记" not in markdown
    store.close()


def test_weekly_report_is_editable_persistent_and_links_to_memories(tmp_path: Path) -> None:
    database = tmp_path / "saved-weekly-report.sqlite3"
    store = MemoryStore(database)
    note = store.add(
        "确定先完成简化版原型。",
        title="原型决定",
        tags=["产品", "决策"],
        people=["林敏"],
        created_at="2025-03-03T09:00:00+00:00",
    )
    bookmark = store.add(
        "需要对照现有研究。",
        title="用户研究资料",
        tags=["产品", "研究"],
        people=["林敏", "陈宁"],
        record_type="bookmark",
        source_url="https://example.com/research",
        created_at="2025-03-04T09:00:00+00:00",
    )
    store.add(
        "下周事项不应进入本周报。",
        title="下周跟进",
        tags=["产品"],
        created_at="2025-03-10T09:00:00+00:00",
    )
    server, thread, base = _start_server(store)
    query = urlencode({"after": "2025-03-03", "before": "2025-03-09"})
    try:
        with urlopen(base + "/api/weekly-digest?" + query) as response:
            digest = json.load(response)
        assert {item["id"] for item in digest["items"]} == {note["id"], bookmark["id"]}
        assert digest["tag_summary"][0] == {"name": "产品", "count": 2}
        assert digest["people_summary"] == [
            {"name": "林敏", "count": 2},
            {"name": "陈宁", "count": 1},
        ]

        edited_content = (
            "本周先交付原型，并安排研究资料复核。\n\n"
            f"- 原记忆：[原型决定](/records/{note['id']})\n"
            f"- 原记忆：[用户研究资料](/records/{bookmark['id']})"
        )
        request = Request(
            base + "/api/weekly-reports",
            data=json.dumps(
                {
                    "after": "2025-03-03",
                    "before": "2025-03-09",
                    "title": "产品周报",
                    "content": edited_content,
                    "memory_ids": [note["id"], bookmark["id"]],
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            saved = json.load(response)
        assert saved["content"] == edited_content
        assert saved["memory_ids"] == [note["id"], bookmark["id"]]
        assert [entry["id"] for entry in saved["entries"]] == [note["id"], bookmark["id"]]
    finally:
        _stop_server(server, thread)
        store.close()

    # Reopen the same SQLite file through a fresh store and HTTP application.
    reopened_store = MemoryStore(database)
    server, thread, base = _start_server(reopened_store)
    try:
        with urlopen(base + "/api/weekly-reports?" + query) as response:
            reopened = json.load(response)["report"]
        assert reopened["title"] == "产品周报"
        assert reopened["content"] == edited_content
        assert f"/records/{note['id']}" in reopened["content"]
        assert f"/records/{bookmark['id']}" in reopened["content"]
        assert reopened["memory_ids"] == [note["id"], bookmark["id"]]
        assert [entry["id"] for entry in reopened["entries"]] == [note["id"], bookmark["id"]]

        # The saved entry ids are the real detail routes exposed by the app.
        for memory_id, expected_title in (
            (note["id"], "原型决定"),
            (bookmark["id"], "用户研究资料"),
        ):
            with urlopen(f"{base}/records/{memory_id}") as response:
                detail_page = response.read().decode("utf-8")
            assert "recordMatch" in detail_page
            with urlopen(f"{base}/api/records/{memory_id}") as response:
                detail = json.load(response)
            assert detail["id"] == memory_id
            assert detail["title"] == expected_title
    finally:
        _stop_server(server, thread)
        reopened_store.close()
