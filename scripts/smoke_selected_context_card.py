#!/usr/bin/env python3
"""Verify context-card CLI and API exports use only explicitly selected memories."""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SEARCH_TOKEN = "smokeselectedcontextcardapi20261215"
SELECTED_CREATED_AT = "2024-06-15T10:20:30.123456+08:00"
PRIVATE_CREATED_AT = "2021-02-03T04:05:06-07:00"
PRIVATE_MARKER = "PRIVATE_CONTEXT_CARD_BODY_MARKER"


def request(url: str, method: str = "GET", body: dict[str, object] | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    call = Request(url, data=data, method=method)
    if data is not None:
        call.add_header("Content-Type", "application/json")
    try:
        with urlopen(call, timeout=3) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def json_request(url: str, body: dict[str, object] | None = None) -> dict[str, object]:
    status, payload = request(url, "POST" if body is not None else "GET", body)
    if status < 200 or status >= 300:
        raise AssertionError(f"请求失败（HTTP {status}）：{payload.decode(errors='replace')}")
    return json.loads(payload)


def run_cli(env: dict[str, str], database: Path, *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def start_app(database: Path, env: dict[str, str]) -> tuple[subprocess.Popen[bytes], str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20
    last_status = 0
    last_error = "尚未收到 HTTP 响应"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("应用未能启动")
        try:
            status, _ = request(base + "/")
            last_status = status
            if status == 200:
                return process, base
        except (URLError, TimeoutError) as error:
            last_error = str(error)
        time.sleep(0.1)
    process.terminate()
    process.wait(timeout=5)
    raise AssertionError(f"应用启动超时（HTTP {last_status}，{last_error}）")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def database_snapshot(database: Path) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(sorted(connection.iterdump()))


def assert_only_selected_content(
    markdown: str,
    *,
    selected_id: int,
    selected_created_at: str,
    private_id: int,
    private_content: str,
) -> None:
    assert f"**记忆编号：** #{selected_id}" in markdown
    assert selected_created_at in markdown
    assert f"**记忆编号：** #{private_id}" not in markdown
    assert PRIVATE_MARKER not in markdown
    assert private_content not in markdown
    assert "Unselected private context sample" not in markdown


def temporary_parent() -> Path:
    requested = Path(tempfile.gettempdir()).resolve()
    try:
        requested.relative_to(ROOT.resolve())
    except ValueError:
        return requested
    raise RuntimeError("TMPDIR 必须位于仓库目录之外")


def main() -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(ROOT / "src"), env.get("PYTHONPATH", "")))
    )
    with tempfile.TemporaryDirectory(
        prefix="memory-hub-context-card-", dir=temporary_parent()
    ) as temporary:
        directory = Path(temporary)
        database = directory / "memory.sqlite3"
        selected_content = f"Selected body for {SEARCH_TOKEN} with an export marker."
        private_content = f"Unselected private body for {SEARCH_TOKEN}: {PRIVATE_MARKER}."
        selected = json.loads(
            run_cli(
                env,
                database,
                "add",
                selected_content,
                "--title",
                "Selected context smoke sample",
                "--created-at",
                SELECTED_CREATED_AT,
                "--json",
            )
        )
        private = json.loads(
            run_cli(
                env,
                database,
                "add",
                private_content,
                "--title",
                "Unselected private context sample",
                "--created-at",
                PRIVATE_CREATED_AT,
                "--json",
            )
        )
        selected_id = int(selected["id"])
        private_id = int(private["id"])
        assert selected["created_at"] == SELECTED_CREATED_AT
        assert private["created_at"] == PRIVATE_CREATED_AT

        process, base = start_app(database, env)
        try:
            before_requests = database_snapshot(database)

            query = urlencode({"q": SEARCH_TOKEN, "limit": "50"})
            search = json_request(f"{base}/api/context-cards/search?{query}")
            assert database_snapshot(database) == before_requests, (
                "context-card 搜索请求修改了数据库"
            )
            results = search["results"]
            result_ids = {int(memory["id"]) for memory in results}
            assert {selected_id, private_id} <= result_ids, (
                "context-card 查询未同时返回已选和未选的样例"
            )

            selection = {"memory_ids": [selected_id], "title": "API selected context card"}
            preview = json_request(base + "/api/context-cards/preview", selection)
            assert database_snapshot(database) == before_requests, (
                "context-card 预览请求修改了数据库"
            )
            assert preview["memory_ids"] == [selected_id]
            api_preview = str(preview["markdown"])
            assert "API selected context card" in api_preview
            assert_only_selected_content(
                api_preview,
                selected_id=selected_id,
                selected_created_at=SELECTED_CREATED_AT,
                private_id=private_id,
                private_content=private_content,
            )

            unconfirmed_status, unconfirmed_body = request(
                base + "/api/context-cards/export",
                "POST",
                {"preview_token": preview["preview_token"]},
            )
            assert unconfirmed_status == 400, (
                "API 导出未确认时应拒绝："
                f"HTTP {unconfirmed_status} {unconfirmed_body.decode(errors='replace')}"
            )
            assert database_snapshot(database) == before_requests, (
                "未确认的 context-card 导出请求修改了数据库"
            )
            export_status, api_exported = request(
                base + "/api/context-cards/export",
                "POST",
                {"preview_token": preview["preview_token"], "confirmed": True},
            )
            assert database_snapshot(database) == before_requests, (
                "context-card 导出请求修改了数据库"
            )
            assert export_status == 200, (
                f"context-card API 导出失败（HTTP {export_status}）："
                f"{api_exported.decode(errors='replace')}"
            )
            api_markdown = api_exported.decode("utf-8")
            assert api_markdown == api_preview
            api_output = directory / "api-context-card.md"
            api_output.write_text(api_markdown, encoding="utf-8")
            api_read_back = api_output.read_text(encoding="utf-8")
            assert api_read_back == api_markdown
            assert_only_selected_content(
                api_read_back,
                selected_id=selected_id,
                selected_created_at=SELECTED_CREATED_AT,
                private_id=private_id,
                private_content=private_content,
            )

            before_cli = database_snapshot(database)
            cli_output = directory / "cli-context-card.md"
            cli_result = json.loads(
                run_cli(
                    env,
                    database,
                    "context-card",
                    SEARCH_TOKEN,
                    "--id",
                    str(selected_id),
                    "--title",
                    "CLI selected context card",
                    "--out",
                    str(cli_output),
                    "--yes",
                    "--json",
                )
            )
            cli_match_ids = {int(memory["id"]) for memory in cli_result["matches"]}
            assert {selected_id, private_id} <= cli_match_ids, (
                "context-card CLI 查询未同时返回已选和未选的样例"
            )
            assert cli_result["memory_ids"] == [selected_id]
            cli_markdown = str(cli_result["markdown"])
            cli_read_back = cli_output.read_text(encoding="utf-8")
            assert cli_read_back == cli_markdown
            assert "CLI selected context card" in cli_read_back
            assert_only_selected_content(
                cli_read_back,
                selected_id=selected_id,
                selected_created_at=SELECTED_CREATED_AT,
                private_id=private_id,
                private_content=private_content,
            )
            after_cli = database_snapshot(database)
            if after_cli != before_cli:
                changed_before = set(before_cli) - set(after_cli)
                changed_after = set(after_cli) - set(before_cli)
                print("Removed dump statements:", sorted(changed_before))
                print("Added dump statements:", sorted(changed_after))
                raise AssertionError("context-card CLI 查询或导出修改了数据库")

            after_requests = database_snapshot(database)
            assert after_requests == before_requests, (
                "context-card 查询、预览或导出请求修改了数据库"
            )
        finally:
            stop_app(process)

    print(
        "上下文卡烟雾检查通过：CLI 和 API 按明确 ID 预览、导出，仅含已选样例，"
        "编号与原始时间一致，导出文件读回一致且请求未修改数据库。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
