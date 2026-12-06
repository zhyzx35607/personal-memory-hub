from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from memory_hub.store import MemoryStore
from memory_hub.web_capture import capture_url, save_page


class _ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/article":
            body = (
                "<html><head><title>Practical Moss Gardening</title></head><body>"
                "<nav>Subscribe now and browse our menu</nav><main><article>"
                "<h1>Growing moss in shaded gardens</h1><p>"
                "Moss can thrive in damp shade with gentle watering and careful soil preparation. "
                "It creates a durable, low growing surface for quiet garden paths."
                "</p></article></main></body></html>"
            )
        else:
            body = "<html><title>Login</title><body>Sign in to continue.</body></html>"
        encoded = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        return


def _serve_article() -> tuple[HTTPServer, Thread, str]:
    server = HTTPServer(("127.0.0.1", 0), _ArticleHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def test_extract_rejects_unreadable_and_saves_searchable_snapshot_with_note(tmp_path: Path) -> None:
    server, thread, base = _serve_article()
    try:
        with pytest.raises(ValueError, match="public web pages"):
            capture_url(base + "/article")
        page = capture_url(base + "/article", allow_local=True)
        assert page["title"] == "Practical Moss Gardening"
        assert "gentle watering" in page["text"]
        assert "Subscribe now" not in page["text"]
        with pytest.raises(ValueError, match="readable article text"):
            capture_url(base + "/unreadable", allow_local=True)

        store = MemoryStore(tmp_path / "capture.sqlite3")
        memory = save_page(store, page, note="Try this for the courtyard", tags=["garden"])
        saved = store.get(memory["id"])
        assert saved is not None
        assert saved["record_type"] == "note"
        assert saved["source_url"] == base + "/article"
        assert saved["created_at"] == page["captured_at"]
        assert "Personal note:\nTry this for the courtyard" in saved["content"]
        assert "Readable text snapshot:" in saved["content"]
        assert [item["id"] for item in store.search("gentle watering", tag="garden")] == [memory["id"]]
        assert [item["id"] for item in store.search("courtyard")] == [memory["id"]]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
