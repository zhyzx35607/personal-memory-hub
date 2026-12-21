"""按日回顾与周主题回顾的真实 HTTP 冒烟验证。"""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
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


def test_weekly_review_markdown_export_preserves_memory_metadata_and_content(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "weekly-review-markdown.sqlite3")
    record = store.add(
        "原始 Markdown：**不要改写**。\n第二行继续保留。",
        title="发布方案",
        tags=["发布", "设计"],
        source_url="https://example.test/release-plan",
        source_file="notes/release-plan.md",
        source_conversation_id="conversation-42",
        source_conversation_branch="branch-a",
        created_at="2025-03-05T09:30:00+00:00",
    )

    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        page = urlopen(base + "/weekly-review?week_start=2025-03-03").read().decode("utf-8")
        assert 'id="weekly-review-export"' in page
        assert 'href="/api/weekly-review?format=markdown"' in page
        assert "exportParameters.set('format', 'markdown')" in page

        markdown_query = urlencode(
            {"week_start": "2025-03-03", "format": "markdown"}
        )
        with urlopen(base + "/api/weekly-review?" + markdown_query) as response:
            markdown = response.read().decode("utf-8")
            assert response.headers.get_content_type() == "text/markdown"
            assert response.headers.get_content_charset() == "utf-8"
            assert response.headers.get("Content-Disposition") == (
                'attachment; filename="weekly-review.md"; '
                "filename*=UTF-8''weekly-review.md"
            )
        assert "# 每周记忆回顾" in markdown
        assert "回顾日期：2025-03-03 至 2025-03-09（含首尾）" in markdown
        assert "共 1 条记忆" in markdown
        assert "## 发布 · 1" in markdown
        assert "## 设计 · 1" in markdown
        assert "### 发布方案" in markdown
        assert f"- **ID：** {record['id']}" in markdown
        assert f"/records/{record['id']}" in markdown
        assert "- **记录时间：** 2025-03-05T09:30:00+00:00" in markdown
        assert "- **标签：** 发布、设计" in markdown
        assert "- **来源网址：** https://example.test/release-plan" in markdown
        assert "- **来源文件：** notes/release-plan.md" in markdown
        assert "- **来源对话：** conversation-42" in markdown
        assert "- **来源对话分支：** branch-a" in markdown
        assert "原始 Markdown：**不要改写**。\n第二行继续保留。" in markdown
        assert markdown.endswith("\n")

        with urlopen(base + "/api/weekly-review?week_start=2025-03-03") as response:
            review = json.load(response)
        assert review["count"] == 1
        assert review["items"][0]["content"] == record["content"]

        empty_query = urlencode(
            {"week_start": "2025-03-12", "format": "markdown"}
        )
        with urlopen(base + "/api/weekly-review?" + empty_query) as response:
            empty_markdown = response.read().decode("utf-8")
        assert "共 0 条记忆" in empty_markdown
        assert "本周没有找到匹配的记忆。" in empty_markdown

        try:
            urlopen(base + "/api/weekly-review?week_start=not-a-date&format=markdown")
        except HTTPError as error:
            assert error.code == 400
            assert error.headers.get_content_type() == "application/json"
            assert "YYYY-MM-DD" in json.load(error)["error"]
        else:
            raise AssertionError("invalid week_start should return HTTP 400")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()
