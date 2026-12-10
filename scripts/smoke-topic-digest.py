#!/usr/bin/env python3
"""用真实 SQLite 数据验证主题摘要的 Web 创建、编辑、搜索和重启恢复。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from memory_hub.store import MemoryStore  # noqa: E402


def _port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _request(
    base: str,
    path: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
) -> tuple[object, int]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json; charset=utf-8"} if data is not None else {},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        content = response.read().decode("utf-8")
        if "application/json" in response.headers.get("Content-Type", ""):
            return json.loads(content), response.status
        return content, response.status


def _start_server(database: Path, port: int) -> subprocess.Popen[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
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
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if server.poll() is not None:
            output = server.communicate()[1]
            raise RuntimeError(f"memory-hub serve exited before accepting requests:\n{output}")
        try:
            _request(base, "/")
            return server
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.1)
    _stop_server(server)
    raise RuntimeError("memory-hub serve did not start")


def _stop_server(server: subprocess.Popen[str]) -> None:
    if server.poll() is None:
        server.terminate()
    try:
        server.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.communicate(timeout=5)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix=".topic-digest-smoke-", dir=ROOT) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        memories = MemoryStore(database)
        newer = memories.add(
            "Mara 确认河岸路线需要补充饮水点和入口说明。",
            title="河岸路线确认",
            tags=["步道计划", "旅行"],
            people=["Mara"],
            created_at="2026-11-12T09:00:00+00:00",
        )
        older = memories.add(
            "Mara 与 Jin 决定首版地图只覆盖北岸，并标出公交站。",
            title="首版地图范围",
            tags=["步道计划", "项目背景"],
            people=["Mara", "Jin"],
            created_at="2026-11-05T09:00:00+00:00",
        )
        extra = memories.add(
            "记录一条稍后用于编辑引用列表的志愿者核对事项。",
            title="志愿者核对事项",
            tags=["步道计划"],
            people=["Jin"],
            created_at="2026-11-15T09:00:00+00:00",
        )
        untouched = memories.add(
            "这条与步道摘要无关的记忆不应出现在选择结果。",
            title="其他主题",
            tags=["家庭"],
            people=["Lin"],
            created_at="2026-11-08T09:00:00+00:00",
        )
        originals = {
            int(memory["id"]): {
                "title": memory["title"],
                "content": memory["content"],
                "tags": memory["tags"],
                "people": memory["people"],
            }
            for memory in (newer, older, extra, untouched)
        }
        memories.close()

        port = _port()
        base = f"http://127.0.0.1:{port}"
        server = _start_server(database, port)
        try:
            page, _ = _request(base, "/")
            assert isinstance(page, str)
            assert "选择记忆" in page and "用已选记忆创建摘要" in page

            tag_results, _ = _request(
                base,
                "/api/search?" + urllib.parse.urlencode({"tag": "步道计划", "limit": "20"}),
            )
            selected = {int(item["id"]) for item in tag_results["results"]}
            assert selected == {int(newer["id"]), int(older["id"]), int(extra["id"])}
            person_results, _ = _request(
                base,
                "/api/search?" + urllib.parse.urlencode({"person": "Mara", "limit": "20"}),
            )
            assert {int(item["id"]) for item in person_results["results"]} >= {
                int(newer["id"]), int(older["id"])
            }

            digest, _ = _request(
                base,
                "/api/topic-digests",
                method="POST",
                body={"title": "步道计划主题摘要", "memory_ids": [newer["id"], older["id"]]},
            )
            digest_id = int(digest["id"])
            generated_body = str(digest["body"])
            older_link = f"/records/{older['id']}"
            newer_link = f"/records/{newer['id']}"
            assert older_link in generated_body and newer_link in generated_body
            assert generated_body.index(older_link) < generated_body.index(newer_link)

            edited_body = (
                "## 已核实的执行安排\n\n"
                f"先按北岸范围完善路线，再安排志愿者检查现场标识。"
                "模板标记 __TITLE__ 和 __MEMORIES__ 应作为正文原样保存。\n\n"
                f"[首版范围]({older_link}) [现场核对](/records/{extra['id']})"
            )
            edited, _ = _request(
                base,
                f"/api/topic-digests/{digest_id}",
                method="PUT",
                body={
                    "title": "步道计划主题摘要（已编辑） __BODY__",
                    "body": edited_body,
                    "memory_ids": [older["id"], extra["id"]],
                },
            )
            assert edited["title"] == "步道计划主题摘要（已编辑） __BODY__"
            assert edited["body"] == edited_body
            assert edited["memory_ids"] == [older["id"], extra["id"]]
            assert {memory["href"] for memory in edited["memories"]} == {
                older_link, f"/records/{extra['id']}"
            }
            for memory in edited["memories"]:
                source_page, _ = _request(base, memory["href"])
                assert isinstance(source_page, str)

            detail_page, _ = _request(base, f"/topic-digests/{digest_id}")
            assert isinstance(detail_page, str)
            assert 'value="步道计划主题摘要（已编辑） __BODY__"' in detail_page
            assert "模板标记 __TITLE__ 和 __MEMORIES__ 应作为正文原样保存。" in detail_page
        finally:
            _stop_server(server)

        server = _start_server(database, port)
        try:
            saved, _ = _request(
                base,
                "/api/topic-digests?" + urllib.parse.urlencode({"q": "已核实的执行安排"}),
            )
            assert [item["id"] for item in saved] == [digest_id]
            restored, _ = _request(base, f"/api/topic-digests/{digest_id}")
            assert restored["title"] == "步道计划主题摘要（已编辑） __BODY__"
            assert restored["body"] == edited_body
            assert restored["memory_ids"] == [older["id"], extra["id"]]
            assert {memory["href"] for memory in restored["memories"]} == {
                f"/records/{older['id']}", f"/records/{extra['id']}"
            }

            for memory_id, expected in originals.items():
                record, _ = _request(base, f"/api/records/{memory_id}")
                assert {key: record[key] for key in expected} == expected
        finally:
            _stop_server(server)

    print("主题摘要真实 SQLite 冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
