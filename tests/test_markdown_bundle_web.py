from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.parse import unquote
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_search_selected_memories_download_as_markdown_bundle(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memories.sqlite3")
    first = store.add(
        "Migration decision: keep the archive in local storage.",
        title="归档方案",
        tags=["迁移", "决策"],
        source_url="https://example.com/archive-plan",
    )
    second = store.add(
        "Migration checklist: verify each imported record.",
        title="迁移清单",
        tags=["迁移", "检查"],
        source_url="https://example.com/migration-checklist",
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.1), daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/search?q=migration&limit=10") as response:
            results = json.load(response)["results"]
        selected_ids = [record["id"] for record in results]
        assert set(selected_ids) == {first["id"], second["id"]}

        request = Request(
            base + "/api/markdown-bundle",
            data=json.dumps({
                "title": "迁移资料",
                "ids": selected_ids,
                "notes": {
                    str(first["id"]): "保留原有归档习惯。",
                    str(second["id"]): "导入后抽查记录。",
                },
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            markdown = response.read().decode("utf-8")
            assert response.headers["Content-Type"].startswith("text/markdown")
            disposition = response.headers["Content-Disposition"]

        assert "attachment" in disposition
        assert "迁移资料.md" in unquote(disposition)
        for expected in (
            "# 迁移资料",
            "## 归档方案",
            "标签：决策、迁移",
            "保留原有归档习惯。",
            "Migration decision: keep the archive in local storage.",
            "https://example.com/archive-plan",
            "## 迁移清单",
            "标签：检查、迁移",
            "导入后抽查记录。",
            "Migration checklist: verify each imported record.",
            "https://example.com/migration-checklist",
        ):
            assert expected in markdown
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
