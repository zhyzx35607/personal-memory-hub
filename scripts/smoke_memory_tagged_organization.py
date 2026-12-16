#!/usr/bin/env python3
"""Smoke-check memory tag management through the CLI and HTTP API."""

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
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

QUERY = "taggedorganizationtoken"
TAG_ONE = "smoke-organization-planning"
TAG_TWO = "smoke-organization-research"
API_TAG = "smoke-organization-api"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if value
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def run_json(database: Path, *arguments: str) -> object:
    return json.loads(run_cli(database, *arguments, "--json"))


def result_ids(value: object) -> set[int]:
    assert isinstance(value, list), value
    assert all(isinstance(record, dict) and "id" in record for record in value), value
    return {int(record["id"]) for record in value}


def request_json(base_url: str, path: str, *, method: str = "GET", payload: object = None) -> object:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        f"{base_url}{path}",
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    with urlopen(request, timeout=5) as response:
        assert response.status == 200
        return json.load(response)


def run_smoke() -> None:
    from memory_hub.store import MemoryStore
    from memory_hub.web import create_handler

    with TemporaryDirectory(prefix="memory-hub-tagged-organization-") as directory:
        database = Path(directory) / "memories.sqlite3"
        store = MemoryStore(database)
        target = store.add(
            f"Primary note with {QUERY}.",
            title="Tagged organization target",
        )
        control = store.add(
            f"First-tag control note with {QUERY}.",
            title="First-tag control",
            tags=[TAG_ONE],
        )
        target_id = int(target["id"])
        both_tags = ("search", QUERY, "--tag", TAG_ONE, "--tag", TAG_TWO)
        added = run_json(database, "tag", "add", str(target_id), TAG_ONE, TAG_TWO)
        assert isinstance(added, dict) and set(added["tags"]) == {TAG_ONE, TAG_TWO}, added

        rendered = run_cli(database, *both_tags)
        assert "Tagged organization target" in rendered, rendered
        assert "First-tag control" not in rendered, rendered
        assert "标签：" in rendered and TAG_ONE in rendered and TAG_TWO in rendered, rendered

        server = HTTPServer(("127.0.0.1", 0), create_handler(store))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        try:
            api_added = request_json(
                base_url,
                f"/api/records/{target_id}/tags",
                method="POST",
                payload={"tags": [API_TAG]},
            )
            assert isinstance(api_added, dict)
            assert set(api_added["tags"]) >= {TAG_ONE, TAG_TWO, API_TAG}, api_added

            parameters = urlencode(
                [("q", QUERY), ("tag", TAG_ONE), ("tag", TAG_TWO)]
            )
            api_search = request_json(base_url, f"/api/search?{parameters}")
            assert isinstance(api_search, dict)
            assert result_ids(api_search.get("results")) == {target_id}, api_search
            api_result = api_search["results"][0]
            assert set(api_result["tags"]) >= {TAG_ONE, TAG_TWO, API_TAG}, api_result

            missing_tag_search = request_json(
                base_url,
                f"/api/search?{urlencode((('q', QUERY), ('tag', 'smoke-organization-missing')))}",
            )
            assert isinstance(missing_tag_search, dict)
            assert missing_tag_search["results"] == [], missing_tag_search
            assert (
                missing_tag_search["message"]
                == "没有找到符合所选标签及其他搜索条件的记忆。"
            ), missing_tag_search

            api_removed = request_json(
                base_url,
                f"/api/records/{target_id}/tags",
                method="DELETE",
                payload={"tags": [API_TAG]},
            )
            assert isinstance(api_removed, dict)
            assert set(api_removed["tags"]) == {TAG_ONE, TAG_TWO}, api_removed
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            store.close()
            assert not thread.is_alive(), "tag API server thread did not stop"

        removed = run_json(database, "tag", "remove", str(target_id), TAG_TWO)
        assert isinstance(removed, dict) and removed["tags"] == [TAG_ONE], removed
        after_removal = run_cli(database, *both_tags)
        assert "没有找到符合所选标签及其他搜索条件的记忆。" in after_removal, after_removal
        assert int(control["id"]) != target_id

    print("Tagged memory organization smoke passed for the CLI and HTTP API.")


if __name__ == "__main__":
    run_smoke()
