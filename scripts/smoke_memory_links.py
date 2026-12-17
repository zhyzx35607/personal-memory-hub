"""Run a real server smoke check for durable, bidirectional memory links."""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
STARTUP_TIMEOUT_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 30


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if value
    )
    return env


def run_cli(database: Path, *arguments: str) -> object:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return json.loads(result.stdout)


def request_json(
    base: str, path: str, method: str = "GET", payload: dict[str, object] | None = None
) -> object:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            assert response.status in (200, 201)
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path} returned HTTP {error.code}: {detail}") from error


def get_page(base: str, path: str) -> str:
    with urlopen(base + path, timeout=HTTP_TIMEOUT_SECONDS) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


def start_app(database: Path) -> tuple[subprocess.Popen[bytes], str]:
    process = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ],
        cwd=ROOT,
        env=environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    ready = select.select([process.stdout], [], [], STARTUP_TIMEOUT_SECONDS)[0]
    startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
    match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
    if match is None:
        stop_app(process)
        details = process.stderr.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"memory-hub server failed to start: {startup_line.strip()} {details.strip()}")
    base = f"http://127.0.0.1:{match.group(1)}"
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            details = process.stderr.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"memory-hub server exited during startup: {details.strip()}")
        try:
            request_json(base, "/api/search")
            return process, base
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)
    stop_app(process)
    details = process.stderr.read().decode("utf-8", errors="replace")
    raise RuntimeError(f"memory-hub server did not become ready: {details.strip()}")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def assert_link(base: str, memory_id: int, related_id: int, description: str) -> None:
    result = request_json(base, f"/api/records/{memory_id}/knowledge-links")
    links = result["links"]
    match = next((link for link in links if int(link["related_id"]) == related_id), None)
    assert match is not None, f"memory #{memory_id} does not show related memory #{related_id}"
    assert match["description"] == description
    assert match["title"], "related memory has no browsable title"


def assert_no_links(base: str, memory_id: int) -> None:
    result = request_json(base, f"/api/records/{memory_id}/knowledge-links")
    assert result["links"] == [], f"memory #{memory_id} still has a knowledge link"


def assert_browsable(base: str, memory_id: int) -> None:
    page = get_page(base, f"/records/{memory_id}")
    assert "knowledge-links" in page and "关联" in page


def main() -> None:
    with TemporaryDirectory(prefix="smoke-memory-links-") as directory:
        database = Path(directory) / "memory.sqlite3"
        first = run_cli(
            database,
            "add",
            "记忆链接烟雾验证：理解知识脉络的基础概念。",
            "--title",
            "知识脉络基础",
            "--json",
        )
        second = run_cli(
            database,
            "add",
            "记忆链接烟雾验证：把基础概念用于实际整理。",
            "--title",
            "整理实践",
            "--json",
        )
        first_id, second_id = int(first["id"]), int(second["id"])
        description = "先理解基础，再看整理实践。"
        run_cli(
            database,
            "links",
            "add",
            str(first_id),
            str(second_id),
            "--description",
            description,
            "--json",
        )

        server, base = start_app(database)
        try:
            assert_link(base, first_id, second_id, description)
            assert_link(base, second_id, first_id, description)
            assert_browsable(base, first_id)
            assert_browsable(base, second_id)
        finally:
            stop_app(server)

        server, base = start_app(database)
        try:
            assert_link(base, first_id, second_id, description)
            assert_link(base, second_id, first_id, description)
            removed = request_json(
                base,
                f"/api/records/{first_id}/knowledge-links/{second_id}",
                "DELETE",
            )
            assert removed["deleted"] is True
        finally:
            stop_app(server)

        server, base = start_app(database)
        try:
            assert_no_links(base, first_id)
            assert_no_links(base, second_id)
        finally:
            stop_app(server)

    print("记忆关联冒烟验证通过：CLI 创建、API 双向查看、删除及重启后的数据状态均正常。")


if __name__ == "__main__":
    main()
