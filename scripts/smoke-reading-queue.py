"""Run a real CLI and web-server smoke check for reading queue workflows."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
ENVIRONMENT = os.environ.copy()
ENVIRONMENT["PYTHONPATH"] = str(ROOT / "src")


def run_cli(database: Path, *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=ENVIRONMENT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def start_server(database: Path, port: int) -> subprocess.Popen[bytes]:
    server = subprocess.Popen(
        [sys.executable, "-m", "memory_hub", "serve", "--db", str(database),
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=ENVIRONMENT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("memory-hub 网页服务启动失败")
        try:
            with urlopen(base, timeout=2) as response:
                if response.status == 200:
                    return server
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)
    server.terminate()
    server.wait(timeout=5)
    raise RuntimeError("memory-hub 网页服务未能及时启动")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    server.wait(timeout=10)


def get_json(url: str) -> object:
    with urlopen(url, timeout=3) as response:
        return json.load(response)


def main() -> None:
    with TemporaryDirectory(prefix="memory-hub-reading-queue-") as directory:
        database = Path(directory) / "memories.sqlite3"
        record = json.loads(run_cli(database, "add", "Smoke test saved memory",
                                    "--title", "Reading queue smoke", "--json"))
        identifier = record["id"]

        added = json.loads(run_cli(database, "reading", "add", str(identifier), "--json"))
        assert added["memory_id"] == identifier
        assert added["status"] == "todo"

        updated = json.loads(run_cli(
            database, "reading", "update", str(identifier), "--status", "阅读中",
            "--progress", "35", "--review", "值得继续阅读。", "--json",
        ))
        assert updated["status"] == "reading"
        assert updated["progress"] == 35
        assert updated["review"] == "值得继续阅读。"

        listed = json.loads(run_cli(
            database, "reading", "list", "--status", "阅读中", "--json",
        ))
        assert [item["memory_id"] for item in listed] == [identifier]
        assert listed[0]["progress"] == 35

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        server = start_server(database, port)
        base = f"http://127.0.0.1:{port}"
        try:
            with urlopen(f"{base}/records/{identifier}", timeout=3) as response:
                page = response.read().decode("utf-8")
                assert response.status == 200
                assert "保存清单进度" in page
                assert "queueSummary.textContent" in page
                assert "阅读进度 ${item.progress ?? 0}%" in page
                assert "editForm.elements.review.value = item.review || ''" in page
            with urlopen(f"{base}/reading-queue?status=reading", timeout=3) as response:
                queue_page = response.read().decode("utf-8")
                assert response.status == 200
                assert "筛选状态" in queue_page
                assert "reading: '阅读中'" in queue_page
                assert "metadata.textContent" in queue_page
                assert "if (item.review)" in queue_page
                assert "review.textContent = item.review" in queue_page
            queue_items = get_json(f"{base}/api/reading-queue?status=reading")
            assert [item["memory_id"] for item in queue_items] == [identifier]
            assert queue_items[0]["progress"] == 35
            assert queue_items[0]["review"] == "值得继续阅读。"
        finally:
            stop_server(server)

    print("待读清单真实 CLI、网页及服务 API 烟雾验证通过。")


if __name__ == "__main__":
    main()
