"""通过实际 serve 命令检查日期回顾网页和 API。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from memory_hub.store import MemoryStore  # noqa: E402


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _start_server(
    database: Path, environment: dict[str, str], port: int
) -> subprocess.Popen[bytes]:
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
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("serve 命令提前退出")
        try:
            with urlopen(base + "/", timeout=1) as response:
                if response.status == 200:
                    return server
        except (OSError, URLError):
            time.sleep(0.1)
    _stop_server(server)
    raise RuntimeError("等待 serve 页面启动超时")


def _stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is None:
        server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)


def _request_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
) -> dict[str, object]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def _add_memory(
    store: MemoryStore,
    content: str,
    title: str,
    tags: list[str],
    created_at: str,
) -> dict[str, object]:
    return store.add(
        content,
        title=title,
        tags=tags,
        created_at=created_at,
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix=".daily-review-smoke-", dir=ROOT) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        today = datetime.now(timezone.utc).date()
        store = MemoryStore(database)
        deployment = _add_memory(
            store,
            "Review the current release plan and confirm the next deployment step.",
            "近期发布计划",
            ["work", "release"],
            f"{today.isoformat()}T09:00:00+00:00",
        )
        unorganized = _add_memory(
            store,
            "Capture an untagged thought that should be organized during review.",
            "待整理想法",
            [],
            f"{(today - timedelta(days=10)).isoformat()}T10:00:00+00:00",
        )
        aged_unorganized = _add_memory(
            store,
            "Revisit this untagged note while it is still in the unorganized group.",
            "久远未标记的记忆",
            [],
            f"{(today - timedelta(days=60)).isoformat()}T10:00:00+00:00",
        )
        old_memory = _add_memory(
            store,
            "Revisit the original research decision from several weeks ago.",
            "旧研究决定",
            ["research"],
            f"{(today - timedelta(days=45)).isoformat()}T10:00:00+00:00",
        )
        old_candidates = [
            _add_memory(
                store,
                f"Review old archived decision {index}.",
                f"旧候选记忆 {index}",
                ["archive"],
                f"{(today - timedelta(days=50 + index)).isoformat()}T10:00:00+00:00",
            )
            for index in range(6)
        ]
        research = _add_memory(
            store,
            "Compare the research notes before the design review.",
            "研究笔记",
            ["research"],
            f"{today.isoformat()}T14:00:00+00:00",
        )
        outside_week = _add_memory(
            store,
            "Archive last week's decision record.",
            "上周决定",
            ["work"],
            f"{(today - timedelta(days=today.weekday() + 1)).isoformat()}T16:00:00+00:00",
        )
        store.close()

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        server = _start_server(database, environment, port)
        try:
            with urlopen(base + "/", timeout=3) as response:
                home_page = response.read().decode("utf-8")
            assert 'href="/today-review"' in home_page
            assert 'href="/daily-review"' in home_page
            assert 'href="/weekly-review"' in home_page

            with urlopen(base + "/today-review", timeout=3) as response:
                today_page = response.read().decode("utf-8")
            assert "今日回顾" in today_page
            assert "标签（用逗号分隔）" in today_page
            assert "简短备注" in today_page
            assert "本次已回顾" in today_page

            daily_review = _request_json(f"{base}/api/daily-review/today")
            sections = {section["key"]: section for section in daily_review["sections"]}
            assert daily_review["date"] == today.isoformat()
            recent_ids = {item["id"] for item in sections["recent"]["items"]}
            unorganized_ids = {item["id"] for item in sections["unorganized"]["items"]}
            older_ids = {item["id"] for item in sections["older"]["items"]}
            assert deployment["id"] in recent_ids
            assert unorganized["id"] in unorganized_ids
            old_candidate_ids = {
                old_memory["id"], *(memory["id"] for memory in old_candidates)
            }
            assert older_ids
            assert older_ids <= old_candidate_ids
            unorganized_ids = {item["id"] for item in sections["unorganized"]["items"]}
            assert aged_unorganized["id"] in unorganized_ids
            assert daily_review["completed_count"] == 0
            assert daily_review["total_count"] >= 3
            deployment_card = next(
                item
                for section in sections.values()
                for item in section["items"]
                if item["id"] == deployment["id"]
            )
            assert deployment_card["record_href"] == f"/records/{deployment['id']}"
            with urlopen(base + deployment_card["record_href"], timeout=3) as response:
                detail_page = response.read().decode("utf-8")
            assert "recordMatch" in detail_page
            detail = _request_json(f"{base}/api{deployment_card['record_href']}")
            assert detail["title"] == "近期发布计划"
            assert "current release plan" in detail["content"]

            _request_json(
                f"{base}/api/daily-review/today/{aged_unorganized['id']}",
                method="PUT",
                body={"tags": ["organized"], "reviewed": True},
            )
            refreshed = _request_json(f"{base}/api/daily-review/today")
            refreshed_sections = {
                section["key"]: section for section in refreshed["sections"]
            }
            retained = {
                item["id"] for item in refreshed_sections["unorganized"]["items"]
            }
            assert aged_unorganized["id"] in retained
            assert refreshed["completed_count"] == 1
            assert refreshed["completed_count"] <= refreshed["total_count"]

            updated = _request_json(
                f"{base}/api/daily-review/today/{deployment['id']}",
                method="PUT",
                body={
                    "tags": ["work", "daily-review"],
                    "note": "已确认发布顺序，等待周五执行。",
                    "reviewed": True,
                },
            )
            assert updated["reviewed"] is True
            assert updated["tags"] == ["daily-review", "work"]
            assert updated["review_note"] == "已确认发布顺序，等待周五执行。"
            refreshed = _request_json(f"{base}/api/daily-review/today")
            refreshed_items = [
                item
                for section in refreshed["sections"]
                for item in section["items"]
            ]
            saved = next(item for item in refreshed_items if item["id"] == deployment["id"])
            assert saved["tags"] == ["daily-review", "work"]
            assert saved["review_note"] == "已确认发布顺序，等待周五执行。"
            assert saved["reviewed"] is True
            assert refreshed["completed_count"] == 2

            _stop_server(server)
            port = _free_port()
            base = f"http://127.0.0.1:{port}"
            server = _start_server(database, environment, port)
            persisted = _request_json(f"{base}/api/daily-review/today")
            assert persisted["completed_count"] == 2
            persisted_sections = {
                section["key"]: section for section in persisted["sections"]
            }
            persisted_unorganized_ids = {
                item["id"] for item in persisted_sections["unorganized"]["items"]
            }
            assert aged_unorganized["id"] in persisted_unorganized_ids
            persisted_items = [
                item
                for section in persisted["sections"]
                for item in section["items"]
            ]
            persisted_deployment = next(
                item for item in persisted_items if item["id"] == deployment["id"]
            )
            assert persisted_deployment["tags"] == ["daily-review", "work"]
            assert persisted_deployment["review_note"] == "已确认发布顺序，等待周五执行。"
            assert persisted_deployment["reviewed"] is True

            day_query = urlencode({"date": today.isoformat(), "q": "release"})
            with urlopen(f"{base}/daily-review?{day_query}", timeout=3) as response:
                daily_page = response.read().decode("utf-8")
            assert "按日回顾" in daily_page
            assert 'name="date"' in daily_page
            assert "搜索当天记忆" in daily_page
            daily = _request_json(f"{base}/api/daily-review?{day_query}")
            assert daily["count"] == 1
            assert daily["items"][0]["id"] == deployment["id"]

            next_day_query = urlencode({"date": today.isoformat()})
            next_day = _request_json(f"{base}/api/daily-review?{next_day_query}")
            assert {item["id"] for item in next_day["items"]} == {
                deployment["id"], research["id"]
            }

            week_start = today - timedelta(days=today.weekday())
            weekly_query = urlencode({"week_start": week_start.isoformat()})
            with urlopen(f"{base}/weekly-review?{weekly_query}", timeout=3) as response:
                weekly_page = response.read().decode("utf-8")
            assert "每周回顾" in weekly_page
            weekly = _request_json(f"{base}/api/weekly-review?{weekly_query}")
            assert weekly["count"] == 2
            themes = {group["theme"] for group in weekly["groups"]}
            assert {"work", "research", "daily-review"}.issubset(themes)
            review_items = [item for group in weekly["groups"] for item in group["items"]]
            deployment_summary = next(item for item in review_items if item["id"] == deployment["id"])
            assert deployment_summary["record_href"] == f"/records/{deployment['id']}"
            with urlopen(base + str(deployment_summary["record_href"]), timeout=3) as response:
                detail_page = response.read().decode("utf-8")
            assert "recordMatch" in detail_page
            record = _request_json(f"{base}/api/records/{deployment['id']}")
            assert record["title"] == "近期发布计划"
            assert "current release plan" in record["content"]
            assert str(old_memory["id"]) not in {
                str(item["id"]) for item in weekly["items"]
            }
            assert str(outside_week["id"]) not in {
                str(item["id"]) for item in weekly["items"]
            }
        finally:
            _stop_server(server)

    print("今日回顾编辑持久化、按日/周回顾和记忆详情跳转均已通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
