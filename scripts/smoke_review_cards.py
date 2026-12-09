#!/usr/bin/env python3
"""启动真实应用，验证复习卡页面、操作和 SQLite 持久化。"""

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
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REVIEW_PAGE = "/review"


def request(url: str, payload: dict[str, object] | None = None) -> tuple[int, bytes]:
    data = json.dumps(payload).encode() if payload is not None else None
    call = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urlopen(call, timeout=3) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def json_request(url: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    status, body = request(url, payload)
    if status < 200 or status >= 300:
        raise AssertionError(f"请求失败（HTTP {status}）：{body.decode(errors='replace')}")
    return json.loads(body)


def json_list_request(url: str) -> list[dict[str, object]]:
    status, body = request(url)
    if status < 200 or status >= 300:
        raise AssertionError(f"请求失败（HTTP {status}）：{body.decode(errors='replace')}")
    result = json.loads(body)
    assert isinstance(result, list)
    return result


def start_app(database: Path, env: dict[str, str]) -> tuple[subprocess.Popen[bytes], str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-u",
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
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("应用未能启动")
        try:
            request(base_url + "/")
            return process, base_url
        except (URLError, TimeoutError):
            time.sleep(0.1)
    process.terminate()
    process.wait(timeout=3)
    raise AssertionError("应用启动超时")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> int:
    env = os.environ.copy()
    source_path = str(ROOT / "src")
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (source_path, env.get("PYTHONPATH", "")))
    )
    with tempfile.TemporaryDirectory(prefix="memory-hub-review-") as temporary:
        database = Path(temporary) / "memory.db"
        created = subprocess.run(
            [
                sys.executable,
                "-m",
                "memory_hub",
                "--db",
                str(database),
                "add",
                "每周三下午恢复最近一份备份，并核对文件数量和校验值。",
                "--title",
                "每周备份演练",
                "--json",
            ],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        memory = json.loads(created.stdout)
        memory_id = memory["id"]
        process, base_url = start_app(database, env)
        try:
            detail_status, detail_body = request(f"{base_url}/records/{memory_id}")
            assert detail_status == 200
            detail = detail_body.decode()
            for label in ("创建复习卡", "问题", "答案", "暂停", "删除"):
                assert label in detail, f"记忆详情缺少控件：{label}"

            review_status, review_body = request(base_url + REVIEW_PAGE)
            assert review_status == 200, "今日复习页面不可访问"
            review_page = review_body.decode()
            for label in ("今日复习", "翻面", "记住了", "再看一次", "status-filter", "查看来源内容"):
                assert label in review_page, f"今日复习页面缺少控件：{label}"
            assert "/records/${card.note_id}" in review_page, "复习卡页面没有来源记忆链接"

            today = json_request(base_url + "/api/review-cards/today")
            assert today["due_count"] == 0
            created_card = json_request(
                base_url + "/api/review-cards",
                {
                    "note_id": memory_id,
                    "excerpt": "核对文件数量和校验值",
                    "question": "备份恢复后要核对哪两项？",
                    "answer": "文件数量和校验值。",
                },
            )["card"]
            card_id = created_card["id"]
            assert created_card["note_id"] == memory_id

            due = json_request(base_url + "/api/review-cards/today")
            assert due["due_count"] == 1 and due["cards"][0]["id"] == card_id
            assert due["cards"][0]["excerpt"] == "核对文件数量和校验值"
            assert due["cards"][0]["answer"] == "文件数量和校验值。"
            filtered = json_list_request(base_url + "/api/review-cards?status=due")
            assert len(filtered) == 1 and filtered[0]["id"] == card_id
            assert filtered[0]["source_content"] == "每周三下午恢复最近一份备份，并核对文件数量和校验值。"

            # 到期队列中的“翻面”在页面端显示答案，评分通过正式 API 保存。
            reviewed = json_request(
                f"{base_url}/api/review-cards/{card_id}/answer", {"remembered": True}
            )["card"]
            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            assert reviewed["review_count"] == 1
            assert reviewed["interval_days"] == 1
            assert reviewed["due_on"] == tomorrow

            refreshed = json_request(base_url + "/api/review-cards/today")
            assert refreshed["due_count"] == 0
            assert refreshed["next_due_on"] == tomorrow
            scheduled = json_list_request(base_url + "/api/review-cards?status=scheduled")
            assert any(card["id"] == card_id and card["status"] == "scheduled" for card in scheduled)
            saved = json_request(f"{base_url}/api/review-cards/{card_id}")
            assert saved["due_on"] == tomorrow and saved["review_count"] == 1
            source_status, _ = request(f"{base_url}/records/{saved['note_id']}")
            assert source_status == 200

            managed = json_request(
                base_url + "/api/review-cards",
                {
                    "note_id": memory_id,
                    "excerpt": "最近一份备份",
                    "question": "恢复时使用哪份备份？",
                    "answer": "最近一份备份。",
                },
            )["card"]
            edited = json_request(
                f"{base_url}/api/review-cards/{managed['id']}",
                {"question": "恢复时选哪份备份？", "answer": "最近一份备份。"},
            )["card"]
            assert edited["question"] == "恢复时选哪份备份？"
            paused = json_request(
                f"{base_url}/api/review-cards/{managed['id']}/pause", {"paused": True}
            )["card"]
            assert paused["paused"] is True
            paused_cards = json_list_request(base_url + "/api/review-cards?status=paused")
            assert any(card["id"] == managed["id"] for card in paused_cards)
            assert json_request(base_url + "/api/review-cards/today")["due_count"] == 0
            resumed = json_request(
                f"{base_url}/api/review-cards/{managed['id']}/pause", {"paused": False}
            )["card"]
            assert resumed["paused"] is False
            relearned = json_request(
                f"{base_url}/api/review-cards/{managed['id']}/answer", {"remembered": False}
            )["card"]
            assert relearned["review_count"] == 0 and relearned["due_on"] == tomorrow

            disposable = json_request(
                base_url + "/api/review-cards",
                {
                    "note_id": memory_id,
                    "excerpt": "临时恢复副本",
                    "question": "确认后删除什么？",
                    "answer": "临时恢复副本。",
                },
            )["card"]
            delete_request = Request(
                f"{base_url}/api/review-cards/{disposable['id']}", method="DELETE"
            )
            with urlopen(delete_request) as response:
                assert json.load(response)["deleted"] is True

            cli = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "memory_hub",
                    "--db",
                    str(database),
                    "cards",
                    "today",
                    "--json",
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            assert json.loads(cli.stdout)["next_due_on"] == tomorrow
        finally:
            stop_app(process)

        process, base_url = start_app(database, env)
        try:
            persisted = json_request(f"{base_url}/api/review-cards/{card_id}")
            assert persisted["due_on"] == tomorrow
            assert persisted["review_count"] == 1
            assert persisted["note_id"] == memory_id
            persisted_again = json_request(f"{base_url}/api/review-cards/{managed['id']}")
            assert persisted_again["review_count"] == 0
            assert persisted_again["due_on"] == tomorrow
            sqlite = sqlite3.connect(database)
            try:
                row = sqlite.execute(
                    "SELECT review_count, interval_days, due_on, note_id "
                    "FROM review_cards WHERE id = ?",
                    (card_id,),
                ).fetchone()
            finally:
                sqlite.close()
            assert row == (1, 1, tomorrow, memory_id)
            source_status, _ = request(f"{base_url}/records/{memory_id}")
            assert source_status == 200
        finally:
            stop_app(process)

    print("复习卡烟雾检查通过：页面、翻面评分、SQLite 持久化和来源记忆均正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
