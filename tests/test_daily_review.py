"""按日回顾与周主题回顾的真实 HTTP 冒烟验证。"""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

from memory_hub.store import MemoryStore
from memory_hub.web import create_handler


def test_daily_and_weekly_review_pages_search_grouping_and_detail_links(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "daily-review.sqlite3")
    monday = store.add(
        "Project alpha release plan",
        title="发布方案",
        tags=["发布"],
        created_at="2025-03-03T09:00:00+00:00",
    )
    monday_other = store.add(
        "Reference material for the rollout",
        title="参考资料",
        tags=["资料"],
        created_at="2025-03-03T15:00:00+00:00",
    )
    friday = store.add(
        "Project alpha release retrospective",
        title="发布复盘",
        tags=["发布"],
        created_at="2025-03-07T12:00:00+00:00",
    )
    following_week = store.add(
        "Project alpha follow-up",
        title="后续工作",
        tags=["发布"],
        created_at="2025-03-10T12:00:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        daily_page = urlopen(base + "/daily-review?date=2025-03-03").read().decode("utf-8")
        assert "按日回顾" in daily_page
        assert 'name="date"' in daily_page

        weekly_page = urlopen(
            base + "/weekly-review?week_start=2025-03-03"
        ).read().decode("utf-8")
        assert "周回顾" in weekly_page

        query = urlencode({"date": "2025-03-03"})
        with urlopen(base + "/api/daily-review?" + query) as response:
            day = json.load(response)
        assert day["date"] == "2025-03-03"
        assert {item["id"] for item in day["items"]} == {monday["id"], monday_other["id"]}
        assert all(item["record_href"] == f"/records/{item['id']}" for item in day["items"])

        with urlopen(base + "/api/daily-review?" + query + "&q=alpha") as response:
            searched = json.load(response)
        assert [item["id"] for item in searched["items"]] == [monday["id"]]

        week_query = urlencode({"week_start": "2025-03-03"})
        with urlopen(base + "/api/weekly-review?" + week_query) as response:
            week = json.load(response)
        assert (week["after"], week["before"]) == ("2025-03-03", "2025-03-09")
        assert week["count"] == 3
        themes = {group["theme"]: group for group in week["groups"]}
        assert {item["id"] for item in themes["发布"]["items"]} == {
            monday["id"], friday["id"],
        }
        assert [item["id"] for item in themes["资料"]["items"]] == [monday_other["id"]]
        assert all(
            item["record_href"] == f"/records/{item['id']}"
            for group in week["groups"]
            for item in group["items"]
        )

        href = themes["发布"]["items"][0]["record_href"]
        with urlopen(base + href) as response:
            detail_page = response.read().decode("utf-8")
        assert "recordMatch" in detail_page
        with urlopen(base + f"/api/records/{monday['id']}") as response:
            detail = json.load(response)
        assert detail["title"] == "发布方案"
        assert detail["content"] == "Project alpha release plan"
        assert following_week["id"] not in {item["id"] for item in week["items"]}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
