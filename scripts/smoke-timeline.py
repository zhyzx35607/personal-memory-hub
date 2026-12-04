"""Exercise timeline capture, persistence, API filtering, and Markdown export."""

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
from urllib.request import Request, urlopen

CLI = Path(sys.executable).parent / "memory-hub"


def run_cli(database: Path, *arguments: str) -> str:
    result = subprocess.run(
        [str(CLI), "--db", str(database), *arguments],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def request_json(url: str, *, payload: dict[str, object] | None = None) -> object:
    request = None
    if payload is not None:
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with urlopen(request or url, timeout=2) as response:
        return json.load(response)


def start_server(database: Path, port: int) -> subprocess.Popen[bytes]:
    environment = os.environ.copy()
    server = subprocess.Popen(
        [str(CLI), "serve", "--db", str(database), "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("memory-hub serve exited before accepting requests")
        try:
            request_json(base + "/api/timeline")
            return server
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)
    server.terminate()
    server.wait(timeout=5)
    raise RuntimeError("memory-hub serve did not start")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    server.wait(timeout=10)


def main() -> None:
    if not CLI.is_file():
        raise RuntimeError(f"installed memory-hub executable not found at {CLI}")

    with TemporaryDirectory(prefix="memory-hub-timeline-") as directory:
        root = Path(directory)
        database = root / "timeline.sqlite3"
        export_path = root / "year-in-review.md"
        first = json.loads(run_cli(
            database, "add", "A weekend beside the sea", "--title", "Coastal weekend",
            "--tag", "year-in-review", "--json",
        ))
        second = json.loads(run_cli(
            database, "add", "The first day at the new studio", "--title", "New studio",
            "--tag", "year-in-review", "--json",
        ))
        first_capture_day = first["created_at"][:10]
        run_cli(database, "edit", str(first["id"]), "--occurrence-date", "2018-02-03")
        run_cli(database, "edit", str(second["id"]), "--occurrence-date", "2019-04-05")

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        server = start_server(database, port)
        stop_server(server)
        server = start_server(database, port)
        base = f"http://127.0.0.1:{port}"
        try:
            occurrence = request_json(
                base + "/api/timeline?tag=year-in-review&basis=occurrence&after=2018-01-01&before=2018-12-31"
            )
            assert occurrence["count"] == 1
            assert occurrence["groups"][0]["date"] == "2018-02-03"
            assert occurrence["groups"][0]["results"][0]["id"] == first["id"]
            assert occurrence["groups"][0]["results"][0]["source_action"]["href"] == f"/records/{first['id']}"

            capture = request_json(
                base + f"/api/timeline?tag=year-in-review&basis=capture&after={first_capture_day}&before={first_capture_day}"
            )
            assert capture["count"] == 2
            assert {group["date"] for group in capture["groups"]} == {first_capture_day}
        finally:
            stop_server(server)

        run_cli(
            database, "timeline", "--tag", "year-in-review", "--basis", "occurrence",
            "--after", "2018-01-01", "--before", "2019-12-31", "--format", "markdown",
            "--out", str(export_path),
        )
        markdown = export_path.read_text(encoding="utf-8")
        assert markdown.index(f"/records/{first['id']}") < markdown.index(f"/records/{second['id']}")
        assert "## 2018-02-03" in markdown and "## 2019-04-05" in markdown

    print("Timeline smoke check passed.")


if __name__ == "__main__":
    main()
