"""End-to-end checks for local related-memory recommendations."""

from __future__ import annotations

import json
import re
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_detail_recommends_old_memories_and_can_hide_one(tmp_path: Path) -> None:
    database = tmp_path / "related-memories.sqlite3"
    store = MemoryStore(database)
    current = store.add(
        "为个人记忆库加入标签检索和中文相似记录回顾。",
        title="本地记忆检索方案",
        tags=["记忆库", "检索"],
        created_at="2026-01-10T12:00:00+00:00",
    )
    related = store.add(
        "为个人记忆库设计中文检索，结合标题、正文和标签找回相似记录。",
        title="记忆库内容检索方案",
        tags=["SQLite", "全文检索"],
        created_at="2025-07-02T09:30:00+00:00",
    )
    unrelated = store.add(
        "每周三检查阳台薄荷的土壤，干燥时再浇水。",
        title="阳台薄荷养护",
        tags=["园艺"],
        created_at="2025-07-01T09:30:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def request(path: str, method: str = "GET", payload: dict[str, object] | None = None) -> object:
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        message = Request(
            base + path,
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method=method,
        )
        with urlopen(message) as response:
            return json.load(response)

    try:
        with urlopen(f"{base}/records/{current['id']}") as response:
            detail_page = response.read().decode("utf-8")
        assert "相关记忆" in detail_page
        assert "打开原记忆" in detail_page
        assert "隐藏推荐" in detail_page
        assert "for (const value of memory.tags || [])" in detail_page
        assert "tag.textContent = `#${value}`;" in detail_page
        assert "open.href = `/records/${memory.id}`;" in detail_page

        related_path = f"/api/records/{current['id']}/related-memories"
        recommendations = request(related_path)["results"]
        assert recommendations
        match = next(item for item in recommendations if item["id"] == related["id"])
        assert match["title"] == "记忆库内容检索方案"
        assert match["created_at"].startswith("2025-07-02")
        assert match["match_summary"]
        assert match["tags"] == ["sqlite", "全文检索"]
        assert all(item["id"] != current["id"] for item in recommendations)
        assert all(item["id"] != unrelated["id"] for item in recommendations)

        href = re.search(r"open\.href = `([^`]+)`;", detail_page)
        assert href is not None
        detail_path = href.group(1).replace("${memory.id}", str(related["id"]))
        assert detail_path == f"/records/{related['id']}"
        with urlopen(f"{base}{detail_path}") as response:
            assert "related-memories" in response.read().decode("utf-8")
        original = request(f"/api/records/{related['id']}")
        assert original["content"] == related["content"]

        hidden = request(
            f"{related_path}/{related['id']}",
            "DELETE",
        )
        assert hidden["hidden"] is True
        remaining = request(related_path)["results"]
        assert all(item["id"] != related["id"] for item in remaining)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_single_memory_detail_has_no_recommendations(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "single-memory.sqlite3")
    only = store.add("只保存这一条记忆时不应产生推荐。", title="唯一记录")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(f"{base}/records/{only['id']}") as response:
            detail_page = response.read().decode("utf-8")
        with urlopen(f"{base}/api/records/{only['id']}/related-memories") as response:
            assert json.load(response)["results"] == []
        assert "暂时没有找到相关记忆。" in detail_page
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
