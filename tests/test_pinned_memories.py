from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def _run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def _request(url: str, method: str = "GET") -> object:
    request = Request(url, method=method)
    with urlopen(request) as response:
        return json.load(response)


def test_cli_can_pin_unpin_and_list_memories(tmp_path: Path) -> None:
    database = tmp_path / "pinned-cli.sqlite3"
    first = _run_cli(database, "add", "First pinned memory", "--json")
    second = _run_cli(database, "add", "Second pinned memory", "--json")
    first_id = json.loads(first.stdout)["id"]
    second_id = json.loads(second.stdout)["id"]

    assert json.loads(_run_cli(database, "pinned", "--json").stdout) == []
    assert _run_cli(database, "pinned").stdout.strip() == "暂无已固定的记忆。"

    pinned_first = _run_cli(database, "pin", str(first_id), "--json")
    assert pinned_first.returncode == 0, pinned_first.stderr
    first_record = json.loads(pinned_first.stdout)
    assert first_record["id"] == first_id
    assert first_record["pinned"] is True
    assert first_record["pinned_at"]

    assert _run_cli(database, "pin", str(second_id)).returncode == 0
    listed = _run_cli(database, "pinned", "--json")
    assert listed.returncode == 0, listed.stderr
    assert [(record["id"], record["content"]) for record in json.loads(listed.stdout)] == [
        (first_id, "First pinned memory"),
        (second_id, "Second pinned memory"),
    ]

    readable = _run_cli(database, "pinned")
    assert f"#{first_id} First pinned memory" in readable.stdout
    assert f"#{second_id} Second pinned memory" in readable.stdout

    unpinned = _run_cli(database, "unpin", str(first_id), "--json")
    assert unpinned.returncode == 0, unpinned.stderr
    assert json.loads(unpinned.stdout)["pinned"] is False
    assert [record["id"] for record in json.loads(
        _run_cli(database, "pinned", "--json").stdout
    )] == [second_id]

    missing = _run_cli(database, "pin", "999999")
    assert missing.returncode == 1
    assert "未找到记忆 #999999。" in missing.stderr


def test_web_api_can_pin_unpin_and_list_memories(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "pinned-api.sqlite3")
    first = store.add("First pinned API memory")
    second = store.add("Second pinned API memory")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    try:
        assert _request(base + "/api/pinned-memories") == []

        pinned_first = _request(base + f"/api/records/{first['id']}/pin", "POST")
        assert pinned_first["id"] == first["id"]
        assert pinned_first["pinned"] is True
        first_pinned_at = pinned_first["pinned_at"]

        _request(base + f"/api/records/{second['id']}/pin", "POST")
        repeated_pin = _request(base + f"/api/records/{first['id']}/pin", "POST")
        assert repeated_pin["pinned_at"] == first_pinned_at

        listed = _request(base + "/api/pinned-memories")
        assert [(record["id"], record["content"]) for record in listed] == [
            (first["id"], first["content"]),
            (second["id"], second["content"]),
        ]

        unpinned = _request(base + f"/api/records/{first['id']}/pin", "DELETE")
        assert unpinned["id"] == first["id"]
        assert unpinned["pinned"] is False
        assert [record["id"] for record in _request(base + "/api/pinned-memories")] == [
            second["id"]
        ]

        for method in ("POST", "DELETE"):
            try:
                _request(base + "/api/records/999999/pin", method)
            except HTTPError as error:
                assert error.code == 404
            else:
                raise AssertionError(f"{method} on an unknown memory should return 404")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
