"""Smoke-check search-hit snippets through the real CLI and HTTP API."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]
QUERY = "晨星片段检索词"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        (str(ROOT / "src"), environment.get("PYTHONPATH", ""))
    )
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"CLI command failed ({' '.join(arguments)}):\n{result.stderr}")
    return result.stdout


def check_results(
    results: list[dict[str, object]],
    content_by_id: dict[int, str],
    marker_by_id: dict[int, str],
) -> None:
    assert {int(result["id"]) for result in results} == set(content_by_id)
    for result in results:
        memory_id = int(result["id"])
        content = content_by_id[memory_id]
        snippet = result.get("snippet")
        assert isinstance(snippet, str) and QUERY in snippet, result
        assert snippet != content
        excerpt = snippet.removeprefix("…").removesuffix("…")
        assert excerpt in content, f"snippet for #{memory_id} came from another record"
        assert marker_by_id[memory_id] in content
        assert all(
            marker not in snippet
            for other_id, marker in marker_by_id.items()
            if other_id != memory_id
        ), f"snippet for #{memory_id} leaked another record's text"


def run_smoke() -> None:
    markers = {1: "SOURCE_ONE_ONLY", 2: "SOURCE_TWO_ONLY"}
    background = "背景说明保留在原始记忆中，但不包含搜索词。\n" * 20
    contents = {
        1: f"{markers[1]}\n{background}尾部命中：{QUERY}。目标记录结束。",
        2: f"{markers[2]} 开头命中：{QUERY}。另一条记录开始。\n{background}",
    }

    with TemporaryDirectory(prefix="memory-hub-search-snippets-") as directory:
        database = Path(directory) / "memories.sqlite3"
        memory_ids = {}
        for expected_id, content in contents.items():
            record = json.loads(
                run_cli(
                    database,
                    "add",
                    content,
                    "--title",
                    f"来源 {expected_id}",
                    "--source-url",
                    f"https://example.com/source-{expected_id}",
                    "--json",
                )
            )
            memory_ids[expected_id] = int(record["id"])
        content_by_id = {memory_ids[index]: content for index, content in contents.items()}
        marker_by_id = {memory_ids[index]: marker for index, marker in markers.items()}

        cli_results = json.loads(run_cli(database, "search", QUERY, "--json"))
        assert isinstance(cli_results, list)
        check_results(cli_results, content_by_id, marker_by_id)
        rendered = run_cli(database, "search", QUERY)
        assert rendered.count("命中片段：") == len(contents)
        assert QUERY in rendered and all(content not in rendered for content in contents.values())

        store = MemoryStore(database)
        server = HTTPServer(("127.0.0.1", 0), create_handler(store))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            query = urlencode({"q": QUERY})
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/search?{query}") as response:
                assert response.status == 200
                search = json.load(response)
            assert search.get("query") == QUERY
            api_results = search.get("results")
            assert isinstance(api_results, list)
            check_results(api_results, content_by_id, marker_by_id)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            store.close()


if __name__ == "__main__":
    run_smoke()
    print("Search hit snippet smoke check passed.")
