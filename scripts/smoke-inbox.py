"""通过实际 serve 命令检查快速收集箱保存、整理、搜索和丢弃流程。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _request_json(url: str, method: str = "GET", payload: object | None = None) -> object:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix=".inbox-smoke-", dir=ROOT) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "memory_hub",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--db",
                str(database),
            ],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                if server.poll() is not None:
                    raise RuntimeError("serve 命令提前退出")
                try:
                    with urlopen(base + "/", timeout=1) as response:
                        response.read(1)
                    break
                except (OSError, URLError):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待 serve 页面启动超时")
                    time.sleep(0.1)

            with urlopen(base + "/", timeout=3) as response:
                home_page = response.read().decode("utf-8")
            assert 'href="/inbox"' in home_page

            note = _request_json(
                base + "/api/inbox",
                "POST",
                {"content": "Review cedar migration before release"},
            )
            link = _request_json(
                base + "/api/inbox",
                "POST",
                {"content": "https://example.com/cedar-migration"},
            )
            assert note["status"] == link["status"] == "open"
            assert link["source_url"] == "https://example.com/cedar-migration"

            # A fresh page and GET request simulate returning to the inbox after capture.
            with urlopen(base + "/inbox", timeout=3) as response:
                inbox_page = response.read().decode("utf-8")
            assert "快速收集箱" in inbox_page
            listed = _request_json(base + "/api/inbox?status=open&limit=10")
            assert {item["id"] for item in listed} >= {note["id"], link["id"]}
            summary = _request_json(base + "/api/inbox/summary")
            assert summary["open_count"] == 2
            assert {item["id"] for item in summary["recent"]} >= {note["id"], link["id"]}

            edited = _request_json(
                base + f"/api/inbox/{note['id']}/edit",
                "POST",
                {"content": "Review cedar migration checklist before release"},
            )
            assert "checklist" in edited["content"]
            memory = _request_json(
                base + f"/api/inbox/{note['id']}/promote",
                "POST",
                {"title": "Cedar migration checklist", "tags": ["release"]},
            )
            assert memory["title"] == "Cedar migration checklist"
            results = _request_json(base + "/api/search?q=cedar+migration+checklist")
            assert any(item["id"] == memory["id"] for item in results["results"])

            discarded_item = _request_json(
                base + "/api/inbox",
                "POST",
                {"content": "Discard this temporary inbox capture"},
            )
            discarded = _request_json(
                base + f"/api/inbox/{discarded_item['id']}/discard", "POST", {}
            )
            assert discarded == {"deleted": True}
            try:
                _request_json(base + f"/api/inbox/{discarded_item['id']}")
            except HTTPError as error:
                assert error.code == 404
            else:
                raise AssertionError("discarded inbox item should not be found")
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    print("真实服务已保存文本和链接、整理并搜索记忆，也验证了丢弃流程。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
