"""Smoke the installed CLI and running API with an explicitly local article."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ARTICLE_TEXT = (
    "The carmine zephyr protocol stores an orchid index for offline field notes. "
    "This sentence is deliberately distinctive for the memory search smoke."
)
PERSONAL_NOTE = "Compare this snapshot with my field notebook next week."


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = (
            "<!doctype html><html><head><title>Orchid field notes</title></head><body>"
            "<nav>Unrelated navigation</nav><main><article><h1>Orchid field notes</h1>"
            f"<p>{ARTICLE_TEXT}</p></article></main><footer>Unrelated footer</footer></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def installed_cli() -> Path:
    """Install this checkout's CLI in the task TMPDIR and return its entry point."""
    tmpdir = Path(os.environ.get("TMPDIR", "/tmp"))
    environment = tmpdir / "venv"
    executable = environment / "bin" / "memory-hub"
    python = environment / "bin" / "python"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "--no-deps", "--editable", str(ROOT)],
        check=True,
    )
    return executable


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def get_json(url: str) -> object:
    with urlopen(url, timeout=3) as response:
        return json.load(response)


def wait_for_api(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("memory-hub serve exited before accepting requests")
        try:
            get_json(base_url + "/api/search")
            return
        except (URLError, TimeoutError, OSError, json.JSONDecodeError):
            time.sleep(0.1)
    raise RuntimeError("memory-hub API did not start")


def main() -> None:
    cli = installed_cli()
    with TemporaryDirectory(prefix="memory-hub-web-capture-") as directory:
        database = Path(directory) / "capture.sqlite3"
        article_server = HTTPServer(("127.0.0.1", 0), ArticleHandler)
        article_thread = threading.Thread(target=article_server.serve_forever, daemon=True)
        article_thread.start()
        article_url = f"http://127.0.0.1:{article_server.server_port}/article"
        article_stopped = False

        def stop_article_server() -> None:
            nonlocal article_stopped
            if article_stopped:
                return
            article_server.shutdown()
            article_server.server_close()
            article_thread.join(timeout=2)
            article_stopped = True

        api_port = free_port()
        api_url = f"http://127.0.0.1:{api_port}"
        api = subprocess.Popen(
            [str(cli), "serve", "--db", str(database), "--host", "127.0.0.1", "--port", str(api_port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            wait_for_api(api, api_url)
            capture = subprocess.run(
                [
                    str(cli), "--db", str(database), "capture-url", article_url,
                    "--note", PERSONAL_NOTE, "--tag", "field-notes", "--yes",
                    "--development-mode", "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            output = json.loads(capture.stdout)
            preview = output["preview"]
            saved = output.get("memory")
            assert output["saved"] is True
            assert saved is not None
            assert preview["source_url"] == article_url
            assert saved["source_url"] == article_url
            assert saved["title"] == "Orchid field notes"
            assert "snapshot" in saved["content"].casefold()
            assert ARTICLE_TEXT in saved["content"]
            assert PERSONAL_NOTE in saved["content"]
            assert "field-notes" in saved["tags"]

            page = urlopen(api_url + "/capture", timeout=3).read().decode("utf-8")
            assert "Capture page" in page
            api_preview_request = Request(
                api_url + "/api/capture-url/preview",
                data=json.dumps({"url": article_url, "development_mode": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(api_preview_request, timeout=5) as response:
                api_preview = json.load(response)
            assert api_preview["title"] == "Orchid field notes"
            assert ARTICLE_TEXT in api_preview["text"]

            api_save_request = Request(
                api_url + "/api/capture-url",
                data=json.dumps({
                    "url": article_url,
                    "note": PERSONAL_NOTE,
                    "tags": ["api-smoke"],
                    "development_mode": True,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(api_save_request, timeout=5) as response:
                api_saved = json.load(response)
            assert api_saved["source_url"] == article_url
            assert PERSONAL_NOTE in api_saved["content"]
            assert "api-smoke" in api_saved["tags"]

            stop_article_server()

            query = urlencode({"q": "carmine zephyr protocol orchid index"})
            result = get_json(api_url + "/api/search?" + query)
            matches = result["results"]
            assert any(item["id"] == saved["id"] for item in matches)
            assert any(item["id"] == api_saved["id"] for item in matches)

            searched = subprocess.run(
                [str(cli), "--db", str(database), "search", "carmine zephyr protocol orchid index", "--json"],
                check=True,
                capture_output=True,
                text=True,
            )
            records = json.loads(searched.stdout)
            found = next(item for item in records if item["id"] == saved["id"])
            assert ARTICLE_TEXT in found["content"]
            print("Web capture smoke passed: CLI capture, API preview/save/search, and persisted snapshot search.")
        finally:
            stop_article_server()
            api.terminate()
            api.wait(timeout=10)


if __name__ == "__main__":
    main()
