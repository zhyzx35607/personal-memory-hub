#!/usr/bin/env python3
"""通过真实 Web API 验证中文记忆检索、详情读取和 JSON 导出。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _request_json(
    base_url: str,
    path: str,
    method: str = "GET",
    payload: dict[str, object] | None = None,
) -> object:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(base_url + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json; charset=utf-8")
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def _check_record(record: object, expected: dict[str, object], context: str) -> None:
    if not isinstance(record, dict):
        raise AssertionError(f"{context}不是 JSON 对象：{record!r}")
    for field in ("title", "content"):
        if record.get(field) != expected[field]:
            raise AssertionError(f"{context}{field}不匹配：{record.get(field)!r}")
    if set(record.get("tags", [])) != set(expected["tags"]):
        raise AssertionError(f"{context}标签不匹配：{record.get('tags')!r}")


def _start_server(database: Path, environment: dict[str, str], port: int) -> subprocess.Popen[bytes]:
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
        stderr=None,
    )
    deadline = time.monotonic() + 30
    base_url = f"http://127.0.0.1:{port}"
    while True:
        if server.poll() is not None:
            raise RuntimeError("serve 命令提前退出")
        try:
            with urlopen(base_url + "/", timeout=1) as response:
                response.read(1)
            return server
        except (OSError, URLError):
            if time.monotonic() >= deadline:
                server.terminate()
                server.wait(timeout=5)
                raise RuntimeError("等待 serve 页面启动超时")
            time.sleep(0.1)


def _stop_server(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)


def main() -> int:
    query = "人工智能"
    matching_tag = "恢复验证"
    records = (
        {
            "title": "人工智能知识库恢复流程",
            "content": "人工智能知识库每日备份，恢复前先检查 SQLite 文件和标签索引。",
            "tags": (matching_tag, "知识库"),
        },
        {
            "title": "人工智能研究记录校验",
            "content": "人工智能研究记录恢复后，应核对正文、来源和中文标签。",
            "tags": (matching_tag, "研究"),
        },
        {
            "title": "人工智能临时记录",
            "content": "人工智能临时记录用于验证不符合标签条件的数据会被排除。",
            "tags": ("临时记录",),
        },
    )

    with tempfile.TemporaryDirectory(prefix="memory-hub-recovery-") as temporary_directory:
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
            identifiers: list[int] = []
            for record in records:
                captured = _request_json(
                    base_url,
                    "/api/inbox",
                    "POST",
                    {"content": record["content"]},
                )
                if not isinstance(captured, dict) or "id" not in captured:
                    raise AssertionError(f"收件箱 API 未返回编号：{captured!r}")
                promoted = _request_json(
                    base_url,
                    f"/api/inbox/{captured['id']}/promote",
                    "POST",
                    {"title": record["title"], "tags": list(record["tags"])},
                )
                if not isinstance(promoted, dict) or "id" not in promoted:
                    raise AssertionError(f"整理记忆 API 未返回编号：{promoted!r}")
                identifiers.append(int(promoted["id"]))

            matching_identifiers = set(identifiers[:2])
            search_query = urlencode({"q": query, "tag": matching_tag, "limit": "50"})
            search_result = _request_json(base_url, f"/api/search?{search_query}")
            if not isinstance(search_result, dict) or not isinstance(
                search_result.get("results"), list
            ):
                raise AssertionError(f"搜索 API 响应格式无效：{search_result!r}")
            search_identifiers = {
                int(result["id"])
                for result in search_result["results"]
                if isinstance(result, dict) and "id" in result
            }
            if search_identifiers != matching_identifiers:
                raise AssertionError(
                    f"检索结果编号不匹配：{search_identifiers!r} != {matching_identifiers!r}"
                )

            for identifier, expected in zip(identifiers[:2], records[:2], strict=True):
                detail = _request_json(base_url, f"/api/records/{identifier}")
                _check_record(detail, expected, "详情")

            export_query = urlencode(
                [("q", query), ("tag", matching_tag), ("format", "json")]
            )
            export_file = Path(temporary_directory) / "filtered-export.json"
            with urlopen(base_url + f"/api/export?{export_query}", timeout=3) as response:
                export_file.write_bytes(response.read())
            exported_records = json.loads(export_file.read_text(encoding="utf-8"))
            if not isinstance(exported_records, list):
                raise AssertionError(f"JSON 导出结果不是数组：{exported_records!r}")
            if len(exported_records) != 2:
                raise AssertionError(f"应导出两条记忆，实际导出 {len(exported_records)} 条")

            exported_by_id = {
                int(record["id"]): record
                for record in exported_records
                if isinstance(record, dict) and "id" in record
            }
            if set(exported_by_id) != matching_identifiers:
                raise AssertionError(f"导出编号不匹配：{set(exported_by_id)!r}")
            if identifiers[2] in exported_by_id:
                raise AssertionError("标签不匹配的记录不应包含在导出结果中")

            for identifier, expected in zip(identifiers[:2], records[:2], strict=True):
                _check_record(exported_by_id[identifier], expected, "导出")
        finally:
            _stop_server(server)

        restarted_server = _start_server(database, environment, port)
        try:
            restarted_search = _request_json(
                base_url,
                f"/api/search?{search_query}",
            )
            if not isinstance(restarted_search, dict) or not isinstance(
                restarted_search.get("results"), list
            ):
                raise AssertionError(f"重启后搜索 API 响应格式无效：{restarted_search!r}")
            restarted_identifiers = {
                int(result["id"])
                for result in restarted_search["results"]
                if isinstance(result, dict) and "id" in result
            }
            if restarted_identifiers != matching_identifiers:
                raise AssertionError(
                    f"重启后检索结果编号不匹配：{restarted_identifiers!r} != "
                    f"{matching_identifiers!r}"
                )
            for identifier, expected in zip(identifiers[:2], records[:2], strict=True):
                detail = _request_json(base_url, f"/api/records/{identifier}")
                _check_record(detail, expected, "重启后详情")
        finally:
            _stop_server(restarted_server)

    print("已通过真实 Web API 验证写入、检索、详情、JSON 导出，以及重启服务后的持久化读取。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
