from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import unquote
from urllib.request import Request, urlopen

import pytest

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_selected_memories_preview_and_download_same_markdown_bundle(tmp_path) -> None:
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
    no_source = store.add(
        "Keep the source information when it becomes available.",
        title="无来源记忆",
    )
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.1), daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/search?q=migration&limit=10") as response:
            results = json.load(response)["results"]
        search_ids = [record["id"] for record in results]
        assert set(search_ids) == {first["id"], second["id"]}
        selected_ids = [second["id"], first["id"], no_source["id"]]
        payload = {
            "title": "迁移资料",
            "ids": selected_ids,
            "notes": {
                str(first["id"]): "保留原有归档习惯。",
                str(second["id"]): "导入后抽查记录。",
            },
        }

        request = Request(
            base + "/api/markdown-bundle/preview",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            preview = json.load(response)
            assert response.headers["Content-Type"].startswith("application/json")

        assert preview["ids"] == selected_ids
        assert preview["markdown"].index("## 迁移清单") < preview["markdown"].index("## 归档方案")
        assert preview["markdown"].index("## 归档方案") < preview["markdown"].index("## 无来源记忆")
        assert "来源：未记录" in preview["markdown"]

        request = Request(
            base + "/api/markdown-bundle",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            markdown = response.read().decode("utf-8")
            assert response.headers["Content-Type"].startswith("text/markdown")
            disposition = response.headers["Content-Disposition"]

        assert "attachment" in disposition
        assert "迁移资料.md" in unquote(disposition)
        assert markdown == preview["markdown"]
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
            "来源：未记录",
        ):
            assert expected in markdown

        invalid_request = Request(
            base + "/api/markdown-bundle/preview",
            data=json.dumps({"ids": [first["id"], first["id"]]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(HTTPError) as error:
            urlopen(invalid_request)
        assert error.value.code == 400
        assert "不能重复" in json.load(error.value)["error"]

        missing_request = Request(
            base + "/api/markdown-bundle",
            data=json.dumps({"ids": [999999]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(HTTPError) as error:
            urlopen(missing_request)
        assert error.value.code == 404
        assert "找不到记忆 #999999" in json.load(error.value)["error"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_handoff_http_api_uses_default_title_when_omitted(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memories.sqlite3")
    memory = store.add("用于验证默认交接标题的内容。", title="交接记录")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.1), daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    payload = json.dumps({"ids": [memory["id"]]}).encode("utf-8")
    try:
        preview_request = Request(
            base + "/api/markdown-bundle/preview",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(preview_request) as response:
            preview = json.load(response)

        download_request = Request(
            base + "/api/markdown-bundle",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(download_request) as response:
            downloaded_markdown = response.read().decode("utf-8")

        assert preview["markdown"].startswith("# 个人记忆交接文档\n")
        assert downloaded_markdown == preview["markdown"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
