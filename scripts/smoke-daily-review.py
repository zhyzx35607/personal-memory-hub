"""通过实际 serve 命令检查日期回顾网页和 API。"""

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
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _request_json(url: str) -> dict[str, object]:
    with urlopen(url, timeout=3) as response:
        return json.load(response)


def _add_memory(
    database: Path,
    content: str,
    title: str,
    tags: list[str],
    environment: dict[str, str],
) -> dict[str, object]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "--db",
        str(database),
        "--json",
        "add",
        content,
        "--title",
        title,
    ]
    for tag in tags:
        command.extend(("--tag", tag))
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix=".daily-review-smoke-", dir=ROOT) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        deployment = _add_memory(
            database,
            "Prepare the deployment checklist for Friday.",
            "Deployment checklist",
            ["work", "release"],
            environment,
        )
        research = _add_memory(
            database,
            "Compare the research notes before the design review.",
            "Research notes",
            ["research"],
            environment,
        )
        outside_week = _add_memory(
            database,
            "Archive last week's decision record.",
            "Previous week decision",
            ["work"],
            environment,
        )
        with sqlite3.connect(database) as connection:
            connection.executemany(
                "UPDATE notes SET created_at = ? WHERE id = ?",
                [
                    ("2026-12-08T09:00:00+00:00", deployment["id"]),
                    ("2026-12-10T14:00:00+00:00", research["id"]),
                    ("2026-12-06T16:00:00+00:00", outside_week["id"]),
                ],
            )

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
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
        try:
            deadline = time.monotonic() + 10
            while True:
                if server.poll() is not None:
                    raise RuntimeError("serve 命令提前退出")
                try:
                    with urlopen(base + "/", timeout=1) as response:
                        response.read(1)
                    break
                except (OSError, URLError):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待 serve 页面启动超时")
                    time.sleep(0.1)

            with urlopen(base + "/", timeout=3) as response:
                home_page = response.read().decode("utf-8")
            assert 'href="/daily-review"' in home_page
            assert 'href="/weekly-review"' in home_page

            day_query = urlencode({"date": "2026-12-08", "q": "deployment"})
            with urlopen(f"{base}/daily-review?{day_query}", timeout=3) as response:
                daily_page = response.read().decode("utf-8")
            assert "按日回顾" in daily_page
            assert 'name="date"' in daily_page
            assert "搜索当天记忆" in daily_page
            daily = _request_json(f"{base}/api/daily-review?{day_query}")
            assert daily["count"] == 1
            assert daily["items"][0]["id"] == deployment["id"]

            next_day_query = urlencode({"date": "2026-12-10"})
            next_day = _request_json(f"{base}/api/daily-review?{next_day_query}")
            assert [item["id"] for item in next_day["items"]] == [research["id"]]

            weekly_query = urlencode({"week_start": "2026-12-07"})
            with urlopen(f"{base}/weekly-review?{weekly_query}", timeout=3) as response:
                weekly_page = response.read().decode("utf-8")
            assert "每周回顾" in weekly_page
            weekly = _request_json(f"{base}/api/weekly-review?{weekly_query}")
            assert weekly["count"] == 2
            themes = {group["theme"] for group in weekly["groups"]}
            assert {"work", "release", "research"}.issubset(themes)
            review_items = [item for group in weekly["groups"] for item in group["items"]]
            deployment_summary = next(item for item in review_items if item["id"] == deployment["id"])
            assert deployment_summary["record_href"] == f"/records/{deployment['id']}"
            with urlopen(base + str(deployment_summary["record_href"]), timeout=3) as response:
                detail_page = response.read().decode("utf-8")
            assert "recordMatch" in detail_page
            record = _request_json(f"{base}/api/records/{deployment['id']}")
            assert record["title"] == "Deployment checklist"
            assert "Prepare the deployment checklist" in record["content"]
            assert str(outside_week["id"]) not in {
                str(item["id"]) for item in weekly["items"]
            }
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    print("日视图、周主题回顾和原记忆详情跳转均已通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
