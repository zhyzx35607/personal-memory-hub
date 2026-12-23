#!/usr/bin/env python3
"""通过真实入口和服务重启，验证记忆正文与原始来源持久化。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from smoke_memory_recovery import ROOT, _free_port, _request_json, _start_server, _stop_server


def _check_record(record: object, content: str, source_url: str, context: str) -> None:
    if not isinstance(record, dict):
        raise AssertionError(f"{context}返回的记录格式无效")
    if record.get("content") != content or record.get("source_url") != source_url:
        raise AssertionError(f"{context}未保留原始正文和来源网址")


def _check_inbox(
    item: object, content: str, source: str, source_url: str, context: str
) -> None:
    _check_record(item, content, source_url, context)
    if item.get("source") != source:
        raise AssertionError(f"{context}未保留原始来源标记")


def _tool_json(result: object) -> object:
    if getattr(result, "isError", False):
        raise AssertionError("MCP 工具执行失败")
    content = getattr(result, "content", None)
    if not content or content[0].type != "text":
        raise AssertionError("MCP 工具未返回文本结果")
    try:
        return json.loads(content[0].text)
    except json.JSONDecodeError:
        raise AssertionError("MCP 工具返回的内容不是有效 JSON") from None


def _check_cli(database: Path, record_id: int, content: str, source_url: str) -> None:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "show",
            str(record_id),
            "--json",
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise AssertionError(f"命令行详情读取失败（退出码：{result.returncode}）")
    try:
        record = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise AssertionError("命令行详情返回的内容不是有效 JSON") from None
    _check_record(record, content, source_url, "命令行详情读取")


async def _check_mcp(database: Path, record_id: int, content: str, source_url: str) -> None:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "memory_hub", "mcp"],
        env=environment,
    )
    with open(os.devnull, "w", encoding="utf-8") as error_log:
        async with stdio_client(parameters, errlog=error_log) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                _check_record(
                    _tool_json(await session.call_tool("get", {"note_id": record_id})),
                    content,
                    source_url,
                    "MCP 详情读取",
                )


def main() -> int:
    keyword = "青杉来源恢复演练"
    title = "青杉来源恢复验证记录"
    content = "青杉来源恢复演练：验证记录正文和来源网址可跨入口读取。"
    source = "持续集成恢复验证"
    source_url = "https://example.test/recovery/source-record"

    with tempfile.TemporaryDirectory(prefix="memory-hub-ci-recovery-") as directory:
        database = Path(directory) / "memories.sqlite3"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        environment["PYTHONUTF8"] = "1"
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(database, environment, port)
        try:
            captured = _request_json(
                base_url,
                "/api/inbox",
                "POST",
                {"content": content, "source": source, "source_url": source_url},
            )
            if not isinstance(captured, dict) or "id" not in captured:
                raise AssertionError("收件箱写入接口未返回条目编号")
            inbox_id = int(captured["id"])
            _check_inbox(captured, content, source, source_url, "收件箱写入接口")
            promoted = _request_json(
                base_url,
                f"/api/inbox/{inbox_id}/promote",
                "POST",
                {"title": title, "tags": ["CI恢复验证"]},
            )
            if not isinstance(promoted, dict) or "id" not in promoted:
                raise AssertionError("整理记忆接口未返回记录编号")
            record_id = int(promoted["id"])
            _check_record(promoted, content, source_url, "收件箱整理接口")
            _check_cli(database, record_id, content, source_url)
            asyncio.run(
                asyncio.wait_for(_check_mcp(database, record_id, content, source_url), timeout=30)
            )

            search = _request_json(
                base_url,
                f"/api/search?{urlencode({'q': keyword, 'limit': '50'})}",
            )
            if not isinstance(search, dict) or not isinstance(search.get("results"), list):
                raise AssertionError("搜索接口返回的响应格式无效")
            if not any(
                isinstance(result, dict) and result.get("id") == record_id
                for result in search["results"]
            ):
                raise AssertionError("关键词搜索未找到写入的记录")
            _check_record(
                _request_json(base_url, f"/api/records/{record_id}"),
                content,
                source_url,
                "记录详情接口",
            )
        finally:
            _stop_server(server)

        restarted_server = _start_server(database, environment, port)
        try:
            _check_inbox(
                _request_json(base_url, f"/api/inbox/{inbox_id}"),
                content,
                source,
                source_url,
                "重启后的原始收件箱详情接口",
            )
            restarted_search = _request_json(
                base_url,
                f"/api/search?{urlencode({'q': keyword, 'limit': '50'})}",
            )
            if not isinstance(restarted_search, dict) or not isinstance(
                restarted_search.get("results"), list
            ):
                raise AssertionError("重启后的搜索接口返回的响应格式无效")
            if not any(
                isinstance(result, dict) and result.get("id") == record_id
                for result in restarted_search["results"]
            ):
                raise AssertionError("重启后关键词搜索未找到写入的记录")
            _check_record(
                _request_json(base_url, f"/api/records/{record_id}"),
                content,
                source_url,
                "重启后的记录详情接口",
            )
        finally:
            _stop_server(restarted_server)

    print(
        "已通过真实 API 写入与检索、CLI/MCP 读取，以及重启后原始来源和正文一致性验证"
        "（未输出正文）。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
