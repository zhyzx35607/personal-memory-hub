#!/usr/bin/env python3
"""启动真实应用并验证复习卡及 SQLite 记录在重启后仍可读取。"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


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
            status, _ = request(base + "/review")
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


def main() -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(ROOT / "src"), env.get("PYTHONPATH", "")))
    )
    with tempfile.TemporaryDirectory(prefix="memory-hub-cards-", dir=ROOT) as temporary:
        database = Path(temporary) / "memory.sqlite3"
        created = subprocess.run(
            [
                sys.executable,
                "-m",
                "memory_hub",
                "--db",
                str(database),
                "add",
                "SQLite 事务会让一组操作全部成功，或全部回滚。",
                "--title",
                "SQLite 事务",
                "--tag",
                "知识点",
                "--json",
            ],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        note_id = json.loads(created.stdout)["id"]
        process, base = start_app(database, env)
        try:
            detail_status, detail = request(f"{base}/records/{note_id}")
            assert detail_status == 200 and "创建复习卡" in detail.decode("utf-8")
            tag_query = urlencode({"tag": "知识点"})
            page_status, page = request(f"{base}/review?{tag_query}")
            assert page_status == 200
            for label in (
                "复习卡片",
                "翻面查看答案",
                "记住了",
                "再看一次",
                "复习状态",
                "来源标签",
            ):
                assert label in page.decode("utf-8"), f"复习页缺少操作：{label}"
            assert "new URLSearchParams(location.search).get('tag')" in page.decode("utf-8")
            assert "/records/${card.note_id}" in page.decode("utf-8")

            card = json_request(
                base + "/api/review-cards",
                {
                    "note_id": note_id,
                    "excerpt": "一组操作全部成功，或全部回滚",
                    "question": "SQLite 事务保证什么？",
                    "answer": "一组操作全部成功，或全部回滚。",
                },
            )["card"]
            assert card["note_id"] == note_id and card["tags"] == ["知识点"]
            source_page_status, _ = request(f"{base}/records/{card['note_id']}")
            assert source_page_status == 200, "卡片关联的来源记忆无法打开"
            due = json_request(base + "/api/review-cards?status=due")
            assert [item["id"] for item in due] == [card["id"]]
            tagged = json_request(f"{base}/api/review-cards?{tag_query}")
            assert [item["id"] for item in tagged] == [card["id"]]
            untagged = json_request(
                f"{base}/api/review-cards?{urlencode({'tag': '无关标签'})}"
            )
            assert untagged == []
            assert "/records/${card.note_id}" in page.decode("utf-8")

            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            reviewed = json_request(
                f"{base}/api/review-cards/{card['id']}/answer", {"remembered": True}
            )["card"]
            assert reviewed["review_count"] == 1 and reviewed["due_on"] == tomorrow
            upcoming = json_request(base + "/api/review-cards?status=upcoming")
            assert [item["id"] for item in upcoming] == [card["id"]]
        finally:
            stop_app(process)

        process, base = start_app(database, env)
        try:
            restored = json_request(f"{base}/api/review-cards/{card['id']}")
            assert restored["question"] == "SQLite 事务保证什么？"
            assert restored["review_count"] == 1 and restored["due_on"] == tomorrow
            assert restored["status"] == "scheduled"
            source_status, source = request(f"{base}/api/records/{restored['note_id']}")
            assert source_status == 200 and "全部回滚" in json.loads(source)["content"]
            with sqlite3.connect(database) as connection:
                row = connection.execute(
                    "SELECT review_count, interval_days, due_on FROM review_cards WHERE id = ?",
                    (card["id"],),
                ).fetchone()
            assert row == (1, 1, tomorrow)

            cli = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "memory_hub",
                    "--db",
                    str(database),
                    "cards",
                    "list",
                    "--status",
                    "upcoming",
                    "--json",
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            assert card["id"] in [item["id"] for item in json.loads(cli.stdout)["cards"]]
        finally:
            stop_app(process)

    print("复习卡烟雾检查通过：真实服务创建卡片、标签筛选、复习状态保存、来源记忆回看及重启持久化均正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
