"""End-to-end checks for local related-memory recommendations."""

from __future__ import annotations

import json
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
        "SQLite 搜索应结合标题、正文和标签，并显示相关记录的匹配摘要。",
        title="记忆库标签搜索记录",
        tags=["记忆库", "检索"],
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

        related_path = f"/api/records/{current['id']}/related-memories"
        recommendations = request(related_path)["results"]
        assert recommendations
        match = next(item for item in recommendations if item["id"] == related["id"])
        assert match["title"] == "记忆库标签搜索记录"
        assert match["created_at"].startswith("2025-07-02")
        assert match["match_summary"]
        assert all(item["id"] != current["id"] for item in recommendations)
        assert all(item["id"] != unrelated["id"] for item in recommendations)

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
