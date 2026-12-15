from __future__ import annotations

import json
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from memory_hub import web
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_context_card_api_search_preview_and_markdown_export(tmp_path) -> None:
    store = MemoryStore(tmp_path / "context-card-api.sqlite3")
    first = store.add("First selected context body.", title="First context")
    unselected = store.add("First context body that will stay out.", title="Other context")
    second = store.add("Second selected context body.", title="Second context")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Content-Type": "application/json"}
    try:
        with urlopen(base + "/api/context-cards/search?q=context&limit=3") as response:
            search = json.load(response)
        assert search["query"] == "context"
        assert {memory["id"] for memory in search["results"]} == {
            first["id"], unselected["id"], second["id"],
        }

        body = json.dumps({
            "memory_ids": [second["id"], first["id"], second["id"]],
            "title": "交接上下文",
        }).encode()
        preview_request = Request(
            base + "/api/context-cards/preview", data=body, headers=headers,
        )
        with urlopen(preview_request) as response:
            preview = json.load(response)

        assert preview["memory_ids"] == [second["id"], first["id"]]
        assert preview["title"] == "交接上下文"
        markdown = preview["markdown"]
        assert markdown.startswith("# 交接上下文\n")
        assert markdown.index("## Second context") < markdown.index("## First context")
        assert "Second selected context body." in markdown
        assert "First selected context body." in markdown
        assert "First context body that will stay out." not in markdown
        assert "**记忆编号：**" in markdown
        assert "### 正文" in markdown

        assert preview["preview_token"]

        unconfirmed_request = Request(
            base + "/api/context-cards/export",
            data=json.dumps({"preview_token": preview["preview_token"]}).encode(),
            headers=headers,
        )
        try:
            urlopen(unconfirmed_request)
        except HTTPError as error:
            assert error.code == 400
            assert "明确确认" in json.load(error)["error"]
        else:
            raise AssertionError("export must require explicit confirmation")

        export_request = Request(
            base + "/api/context-cards/export",
            data=json.dumps({
                "preview_token": preview["preview_token"],
                "confirmed": True,
            }).encode(),
            headers=headers,
        )
        with urlopen(export_request) as response:
            assert response.headers.get_content_type() == "text/markdown"
            assert response.read().decode("utf-8") == markdown

        with urlopen(base + "/api/search?q=context") as response:
            still_searchable = json.load(response)
        assert len(still_searchable["results"]) == 3
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_context_card_api_requires_a_current_preview_token(tmp_path, monkeypatch) -> None:
    store = MemoryStore(tmp_path / "context-card-api-preview-expired.sqlite3")
    memory = store.add("Selected context body.", title="Selected context")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Content-Type": "application/json"}
    try:
        export_payload = json.dumps({"preview_token": "invalid", "confirmed": True}).encode()
        invalid_request = Request(
            base + "/api/context-cards/export", data=export_payload, headers=headers,
        )
        try:
            urlopen(invalid_request)
        except HTTPError as error:
            assert error.code == 400
            assert "预览不存在或已过期" in json.load(error)["error"]
        else:
            raise AssertionError("export must require a current preview")

        monkeypatch.setattr(web, "_CONTEXT_CARD_PREVIEW_TTL_SECONDS", -1)
        preview_request = Request(
            base + "/api/context-cards/preview",
            data=json.dumps({"memory_ids": [memory["id"]]}).encode(),
            headers=headers,
        )
        with urlopen(preview_request) as response:
            preview = json.load(response)
        expired_request = Request(
            base + "/api/context-cards/export",
            data=json.dumps({
                "preview_token": preview["preview_token"],
                "confirmed": True,
            }).encode(),
            headers=headers,
        )
        try:
            urlopen(expired_request)
        except HTTPError as error:
            assert error.code == 400
            assert "预览不存在或已过期" in json.load(error)["error"]
        else:
            raise AssertionError("expired preview must be rejected")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_context_card_api_validates_selections_and_search_parameters(tmp_path) -> None:
    store = MemoryStore(tmp_path / "context-card-api-errors.sqlite3")
    store.add("A searchable context.", title="Searchable context")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        for path in (
            "/api/context-cards/search?q=",
            "/api/context-cards/search?q=context&unknown=value",
        ):
            try:
                urlopen(base + path)
            except HTTPError as error:
                assert error.code == 400
                assert "error" in json.load(error)
            else:
                raise AssertionError(f"expected bad request for {path}")

        for memory_ids in ([], [True], [0], [999]):
            request = Request(
                base + "/api/context-cards/preview",
                data=json.dumps({"memory_ids": memory_ids}).encode(),
                headers={"Content-Type": "application/json"},
            )
            try:
                urlopen(request)
            except HTTPError as error:
                assert error.code == 400
                assert "error" in json.load(error)
            else:
                raise AssertionError(f"expected bad request for {memory_ids}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
