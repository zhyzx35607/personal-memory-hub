"""Smoke the imported conversation through the search and browser record routes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "examples" / "conversation_import" / "conversations.json"


def test_imported_chatgpt_is_searchable_and_readable_in_browser(tmp_path: Path) -> None:
    database = tmp_path / "conversation-browser.sqlite3"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    imported = subprocess.run(
        [
            sys.executable, "-m", "memory_hub", "--db", str(database), "import-chatgpt",
            str(ARCHIVE), "--branch", "demo-garden-sensor=garden-assistant-current", "--json",
        ],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert imported.returncode == 0, imported.stderr
    result = json.loads(imported.stdout)
    assert result["imported_count"] == 2
    attachment_memory_id = next(
        item["memory_id"]
        for item in result["conversations"]
        if item["conversation_id"] == "demo-weekly-review"
    )

    store = MemoryStore(database)
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/search?q=ORCHID4917") as response:
            matches = json.load(response)["results"]
        assert len(matches) == 1
        hit = matches[0]
        assert hit["title"] == "温室传感器讨论"
        assert hit["source_conversation_id"] == "demo-garden-sensor"
        assert hit["source_conversation_branch"] == "garden-assistant-current"
        assert hit["source_action"]["href"] == f"/records/{hit['id']}#message-3"
        assert hit["conversation_messages"][-1]["role"] == "assistant"
        assert "ORCHID4917" in hit["conversation_messages"][-1]["content"]
        assert "雨痕传感器" not in json.dumps(hit["conversation_messages"], ensure_ascii=False)

        with urlopen(base + f"/api/records/{hit['id']}") as response:
            detail = json.load(response)
        assert [message["role"] for message in detail["conversation_messages"]] == [
            "user", "assistant", "user", "assistant",
        ]
        timestamps = [message["create_time"] for message in detail["conversation_messages"]]
        assert timestamps == sorted(timestamps)

        with urlopen(base + f"/api/records/{attachment_memory_id}") as response:
            attachment_record = json.load(response)
        attachment_message = attachment_record["conversation_messages"][-1]
        assert attachment_message["content"] == ""
        assert attachment_message["has_attachments"] is True

        with urlopen(base + f"/records/{hit['id']}") as response:
            page = response.read().decode("utf-8")
        assert "打开完整对话" in page
        assert "appendTranscript(article, record.conversation_messages" in page
        assert "for (const message of messages || [])" in page
        assert "entry.id = `message-${index}`" in page
        assert "message.has_attachments" in page
        assert "包含附件，附件内容未导入" in page
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
