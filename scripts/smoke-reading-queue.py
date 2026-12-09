"""Run a real CLI and web-server smoke check for reading queue workflows."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from http.server import HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import URLError
from urllib.request import Request, urlopen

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


def request_json(url: str, method: str, payload: dict[str, object]) -> object:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def smoke_in_memory_http_server() -> None:
    from memory_hub.store import MemoryStore
    from memory_hub.web import create_handler

    store = MemoryStore(":memory:")
    record = store.add("真实内存数据库记录", title="内存清单烟雾验证")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    server.timeout = 2
    base = f"http://127.0.0.1:{server.server_port}"
    client_finished = Event()
    client_errors: list[BaseException] = []

    def exercise_api() -> None:
        try:
            added = request_json(
                f"{base}/api/reading-queue", "POST", {"memory_id": record["id"]}
            )
            assert added["memory_id"] == record["id"]
            assert added["status"] == "todo"

            read = get_json(f"{base}/api/reading-queue/{record['id']}")
            assert read["title"] == "内存清单烟雾验证"

            updated = request_json(
                f"{base}/api/reading-queue/{record['id']}",
                "PATCH",
                {"status": "reading", "progress": 60, "review": "内存数据库更新成功。"},
            )
            assert updated["status"] == "reading"
            assert updated["progress"] == 60
            assert updated["review"] == "内存数据库更新成功。"

            listed = get_json(f"{base}/api/reading-queue?status=reading")
            assert [item["memory_id"] for item in listed] == [record["id"]]
        except BaseException as error:
            client_errors.append(error)
        finally:
            client_finished.set()

    client = Thread(target=exercise_api, daemon=True)
    client.start()
    try:
        for _ in range(4):
            server.handle_request()
            if client_finished.is_set():
                break
        client.join(timeout=5)
        assert not client.is_alive(), "内存数据库 API 客户端未完成"
        if client_errors:
            raise client_errors[0]
        assert store.get(record["id"])["title"] == "内存清单烟雾验证"
        assert store.add("清单操作后的写入仍可用")["content"] == "清单操作后的写入仍可用"
    finally:
        server.server_close()
        client.join(timeout=5)
        store.close()


def main() -> None:
    smoke_in_memory_http_server()
    with TemporaryDirectory(prefix="memory-hub-reading-queue-") as directory:
        database = Path(directory) / "memories.sqlite3"
        record = json.loads(run_cli(database, "add", "Smoke test saved memory",
                                    "--title", "Reading queue smoke", "--json"))
        identifier = record["id"]

        added = json.loads(run_cli(database, "reading", "add", str(identifier), "--json"))
        assert added["memory_id"] == identifier
        assert added["status"] == "todo"

        updated = json.loads(run_cli(
            database, "reading", "update", str(identifier), "--status", "reading",
            "--progress", "35", "--review", "值得继续阅读。", "--json",
        ))
        assert updated["status"] == "reading"
        assert updated["progress"] == 35
        assert updated["review"] == "值得继续阅读。"

        listed = json.loads(run_cli(
            database, "reading", "list", "--status", "reading", "--json",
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
            with urlopen(f"{base}/reading-queue?status=reading", timeout=3) as response:
                queue_page = response.read().decode("utf-8")
                assert response.status == 200
                assert "筛选状态" in queue_page
            queue_items = get_json(f"{base}/api/reading-queue?status=reading")
            assert [item["memory_id"] for item in queue_items] == [identifier]
            assert queue_items[0]["progress"] == 35
            assert queue_items[0]["review"] == "值得继续阅读。"
        finally:
            stop_server(server)

    print("待读清单真实 CLI、网页及内存数据库 API 烟雾验证通过。")


if __name__ == "__main__":
    main()
