#!/usr/bin/env python3
"""Replay a private, end-to-end memory write/search/restart recovery check."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from smoke_memory_recovery import ROOT, _free_port, _request_json, _start_server, _stop_server


def _check_content(record: object, expected_content: str) -> None:
    if not isinstance(record, dict) or record.get("content") != expected_content:
        raise AssertionError("full record content did not match")


def main() -> int:
    keyword = "青杉恢复演练"
    title = "青杉恢复验证记录"
    content = "青杉恢复演练：先写入中文正文，再检索并验证重启后的完整内容。"

    with tempfile.TemporaryDirectory(prefix="memory-hub-ci-recovery-") as temporary_directory:
        database = Path(temporary_directory) / "memories.sqlite3"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        environment["PYTHONUTF8"] = "1"
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(database, environment, port)
        try:
            captured = _request_json(base_url, "/api/inbox", "POST", {"content": content})
            if not isinstance(captured, dict) or "id" not in captured:
                raise AssertionError("write endpoint did not return an item id")
            promoted = _request_json(
                base_url,
                f"/api/inbox/{captured['id']}/promote",
                "POST",
                {"title": title, "tags": ["CI恢复验证"]},
            )
            if not isinstance(promoted, dict) or "id" not in promoted:
                raise AssertionError("promotion endpoint did not return a record id")
            record_id = int(promoted["id"])

            query = urlencode({"q": keyword, "limit": "50"})
            search = _request_json(base_url, f"/api/search?{query}")
            if not isinstance(search, dict) or not isinstance(search.get("results"), list):
                raise AssertionError("search endpoint returned an invalid response")
            if not any(
                isinstance(result, dict) and result.get("id") == record_id
                for result in search["results"]
            ):
                raise AssertionError("keyword search did not find the written record")
            _check_content(_request_json(base_url, f"/api/records/{record_id}"), content)
        finally:
            _stop_server(server)

        restarted_server = _start_server(database, environment, port)
        try:
            _check_content(
                _request_json(base_url, f"/api/records/{record_id}"),
                content,
            )
        finally:
            _stop_server(restarted_server)

    print("CI memory recovery smoke passed (record contents redacted).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
