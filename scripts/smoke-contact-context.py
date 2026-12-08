#!/usr/bin/env python3
"""启动真实应用，验证联系人沟通回顾、记忆来源和重启持久化。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
HTTP = build_opener(ProxyHandler({}))


def request(url: str, payload: dict[str, object] | None = None) -> tuple[int, bytes]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    call = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with HTTP.open(call, timeout=10) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def json_request(url: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    status, body = request(url, payload)
    if status < 200 or status >= 300:
        raise AssertionError(f"请求失败（HTTP {status}）：{body.decode(errors='replace')}")
    return json.loads(body)


def run_cli(database: Path, env: dict[str, str], *arguments: str) -> dict[str, object]:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments, "--json"],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def start_app(database: Path, env: dict[str, str]) -> tuple[subprocess.Popen[bytes], str]:
    first_port = 20_000 + os.getpid() % 10_000
    for attempt in range(500):
        port = 20_000 + ((first_port - 20_000 + attempt * 137) % 10_000)
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
            break
        except OSError:
            continue
    else:
        raise AssertionError("找不到可用的本地端口")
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
        except (OSError, TimeoutError):
            time.sleep(0.1)
    stop_app(process)
    raise AssertionError("应用启动超时")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def verify_contact_page(base_url: str, contact_id: int) -> str:
    status, body = request(f"{base_url}/contacts/{contact_id}")
    assert status == 200, "联系人页面不可访问"
    page = body.decode("utf-8")
    for marker in (
        'name="notes"',
        "contact.notes",
        "contact.memories",
        "memory.source_ref?.href",
        "navigator.clipboard.writeText(value)",
        "document.execCommand('copy')",
        "copyBrief.addEventListener('click'",
        "contact.topics",
        "topic.done ? '恢复为待聊' : '标记已聊'",
        "`/api/contacts/${contact.id}/brief`",
    ):
        assert marker in page, f"联系人页面缺少回顾功能：{marker}"
    return page


def main() -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(ROOT / "src"), env.get("PYTHONPATH", "")))
    )
    with tempfile.TemporaryDirectory(prefix="memory-hub-contact-smoke-") as temporary:
        database = Path(temporary) / "memory.db"
        lan_memory = run_cli(
            database,
            env,
            "add",
            "林岚希望下次演示先看无障碍流程，再讨论上线节奏。",
            "--title",
            "林岚演示偏好 LanMarker",
        )
        ye_memory = run_cli(
            database,
            env,
            "add",
            "周野正在整理社区活动场地清单，周末会确认投影设备。",
            "--title",
            "周野活动准备 YeMarker",
        )
        lan_id = int(lan_memory["id"])
        ye_id = int(ye_memory["id"])
        process, base_url = start_app(database, env)
        try:
            page_status, page_body = request(base_url + "/contacts")
            assert page_status == 200
            assert "联系人" in page_body.decode("utf-8")
            search_page = request(base_url + "/")
            assert search_page[0] == 200 and b"/contacts?memory_id=" in search_page[1]

            lan = json_request(
                base_url + "/api/contacts",
                {
                    "name": "林岚",
                    "aliases": ["岚岚"],
                    "notes": "偏好先看清晰的演示安排。",
                },
            )
            ye = json_request(
                base_url + "/api/contacts",
                {
                    "name": "周野",
                    "aliases": ["阿野"],
                    "notes": "最近在筹备周末的社区活动。",
                },
            )
            lan_contact_id = int(lan["id"])
            ye_contact_id = int(ye["id"])

            edited = json_request(
                f"{base_url}/api/contacts/{lan_contact_id}",
                {
                    "name": "林岚",
                    "aliases": ["岚岚", "Lan"],
                    "notes": "偏好先看无障碍演示安排，再讨论上线节奏。",
                },
            )
            assert edited["notes"] == "偏好先看无障碍演示安排，再讨论上线节奏。"
            assert set(edited["aliases"]) == {"岚岚", "Lan"}

            lan_search = json_request(
                base_url + "/api/search?" + urlencode({"q": "LanMarker"})
            )["results"]
            ye_search = json_request(
                base_url + "/api/search?" + urlencode({"q": "YeMarker"})
            )["results"]
            assert [item["id"] for item in lan_search] == [lan_id]
            assert [item["id"] for item in ye_search] == [ye_id]
            json_request(
                f"{base_url}/api/contacts/{lan_contact_id}/memories", {"memory_id": lan_id}
            )
            json_request(
                f"{base_url}/api/contacts/{ye_contact_id}/memories", {"memory_id": ye_id}
            )
            lan_updated = json_request(
                f"{base_url}/api/contacts/{lan_contact_id}/topics",
                {"text": "下次确认演示时长是否足够。"},
            )
            lan_topic_id = lan_updated["topics"][0]["id"]
            json_request(
                f"{base_url}/api/contacts/{lan_contact_id}/topics/{lan_topic_id}",
                {"done": True},
            )
            json_request(
                f"{base_url}/api/contacts/{ye_contact_id}/topics",
                {"text": "询问周末活动的投影设备是否就绪。"},
            )

            for contact_id, own_memory_id, expected_open_text, other_text in (
                (lan_contact_id, lan_id, None, "周末活动的投影设备"),
                (ye_contact_id, ye_id, "询问周末活动的投影设备是否就绪。", "演示时长"),
            ):
                person = json_request(f"{base_url}/api/contacts/{contact_id}")
                memory_ids = [int(memory["id"]) for memory in person["memories"]]
                assert memory_ids == [own_memory_id], "联系人记忆被混在一起"
                source = person["memories"][0]["source_ref"]["href"]
                assert source == f"/records/{own_memory_id}"
                original_status, original_body = request(base_url + source)
                assert b"/contacts?memory_id=" in original_body
                original = json_request(base_url + f"/api{source}")
                expected_content = (
                    lan_memory["content"] if own_memory_id == lan_id else ye_memory["content"]
                )
                assert original_status == 200 and original["content"] == expected_content, (
                    "来源链接没有打开原始记忆："
                    f"页面 HTTP {original_status}，原文内容 {original.get('content')!r}"
                )
                topics = person["topics"]
                assert all(other_text not in topic["text"] for topic in topics)
                if expected_open_text:
                    assert any(
                        topic["text"] == expected_open_text and not topic["done"]
                        for topic in topics
                    )
                else:
                    assert all(topic["done"] for topic in topics)
                brief = json_request(f"{base_url}/api/contacts/{contact_id}/brief")["markdown"]
                assert person["memories"][0]["content"] in brief
                assert source in brief
                assert other_text not in brief
                if expected_open_text:
                    assert expected_open_text in brief
                else:
                    assert "下次确认演示时长是否足够。" not in brief
                verify_contact_page(base_url, contact_id)

            lan_topics = json_request(f"{base_url}/api/contacts/{lan_contact_id}")["topics"]
            completed = next(topic for topic in lan_topics if topic["id"] == lan_topic_id)
            assert completed["done"], "标记已聊没有保存完成状态"
            assert any(topic["text"] == "询问周末活动的投影设备是否就绪。" for topic in
                       json_request(f"{base_url}/api/contacts/{ye_contact_id}")["topics"])
        finally:
            stop_app(process)

        process, base_url = start_app(database, env)
        try:
            for contact_id, own_memory_id, expected_remark, open_topic in (
                (lan_contact_id, lan_id, "偏好先看无障碍演示安排，再讨论上线节奏。", None),
                (ye_contact_id, ye_id, "最近在筹备周末的社区活动。", "询问周末活动的投影设备是否就绪。"),
            ):
                person = json_request(f"{base_url}/api/contacts/{contact_id}")
                assert person["notes"] == expected_remark
                assert [memory["id"] for memory in person["memories"]] == [own_memory_id]
                assert person["memories"][0]["source_ref"]["href"] == (
                    f"/records/{own_memory_id}"
                )
                if open_topic:
                    assert any(
                        topic["text"] == open_topic and not topic["done"]
                        for topic in person["topics"]
                    )
                else:
                    assert person["topics"] and all(topic["done"] for topic in person["topics"])
                brief = json_request(f"{base_url}/api/contacts/{contact_id}/brief")["markdown"]
                assert f"/records/{own_memory_id}" in brief
                verify_contact_page(base_url, contact_id)
            lan_topics = json_request(f"{base_url}/api/contacts/{lan_contact_id}")["topics"]
            assert all(topic["done"] for topic in lan_topics)
        finally:
            stop_app(process)

    print("联系人回顾烟雾检查通过：双联系人隔离、备注编辑、话题状态、原文链接与重启持久化均正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
