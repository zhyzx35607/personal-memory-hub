"""Run an HTTP-level bookmark import, search, note, and restart smoke flow."""

from __future__ import annotations

import json
import tempfile
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]
BOOKMARKS = ROOT / "examples" / "bookmark_import" / "bookmarks.html"


def request_json(base: str, path: str, payload: dict[str, object] | None = None) -> object:
    request = Request(
        base + path,
        data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    with urlopen(request) as response:
        return json.load(response)


def start_app(database: Path) -> tuple[HTTPServer, Thread, MemoryStore, str]:
    store = MemoryStore(database)
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, store, f"http://127.0.0.1:{server.server_port}"


def stop_app(server: HTTPServer, thread: Thread, store: MemoryStore) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)
    store.close()


def search(base: str, query: str, folder: str) -> list[dict[str, object]]:
    parameters = urlencode({"q": query, "folder": folder, "timeline": "1"})
    result = request_json(base, "/api/search?" + parameters)
    return [
        item
        for group in result["groups"]
        for item in group["results"]
    ]


def main() -> None:
    html_text = BOOKMARKS.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="memory-hub-bookmarks-") as directory:
        database = Path(directory) / "memory.db"
        server, thread, store, base = start_app(database)
        try:
            preview = request_json(base, "/api/bookmarks/preview", {"html": html_text})
            assert preview["count"] > 0
            print(f"1. 预览完成：识别 {preview['count']} 条网页书签。")

            imported = request_json(base, "/api/bookmarks/import", {"html": html_text})
            assert imported["added"] > 0
            assert imported["added"] + imported["existing"] == preview["count"]
            print(f"2. 首次导入：新增 {imported['added']} 条，已存在 {imported['existing']} 条。")

            folder = "学习资料/开发文档/Python"
            matches = search(base, "Python 教程", folder)
            assert len(matches) == 1, f"期望标题和文件夹筛选找到 1 条，实际 {len(matches)} 条"
            record_id = int(matches[0]["id"])
            record = request_json(base, f"/api/records/{record_id}")
            assert record["source_url"].startswith("https://")
            note = request_json(
                base,
                f"/api/records/{record_id}/bookmark-note",
                {"note": "冒烟流程备注：复习后继续看官方教程。"},
            )
            assert note["bookmark_note"] == "冒烟流程备注：复习后继续看官方教程。"
            with urlopen(base + f"/records/{record_id}") as response:
                detail_page = response.read().decode("utf-8")
            assert "打开原网页" in detail_page and "record.source_url" in detail_page
            print(f"3. 搜索、文件夹筛选、详情备注和原网址链接通过：{record['source_url']}")
        finally:
            stop_app(server, thread, store)

        server, thread, store, base = start_app(database)
        try:
            repeated = request_json(base, "/api/bookmarks/import", {"html": html_text})
            assert repeated["added"] == 0
            assert repeated["existing"] == preview["count"]
            matches = search(base, "Python 教程", folder)
            assert len(matches) == 1, f"重启重导后结果重复：找到 {len(matches)} 条"
            record = request_json(base, f"/api/records/{matches[0]['id']}")
            assert record["bookmark_note"] == "冒烟流程备注：复习后继续看官方教程。"
            print(
                f"4. 重启后再次导入：新增 {repeated['added']} 条，已存在 {repeated['existing']} 条；"
                "备注保留，搜索仍只有 1 条。"
            )
        finally:
            stop_app(server, thread, store)


if __name__ == "__main__":
    main()
