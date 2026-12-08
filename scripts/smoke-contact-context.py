"""通过真实 CLI 服务核对联系人沟通记忆、待聊话题和回顾单。"""

from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from memory_hub.store import MemoryStore  # noqa: E402


def request_json(
    url: str, method: str = "GET", body: dict[str, object] | None = None
) -> object:
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = Request(
        url,
        data=payload,
        method=method,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    try:
        with urlopen(request, timeout=5) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {error.code} for {url}: {detail}") from error


def request_text(url: str) -> str:
    with urlopen(url, timeout=5) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


class RealWebApp:
    """Run the project CLI in a separate process, using its real HTTP server."""

    def __init__(self, database: Path):
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(ROOT / "src")
        environment["PYTHONUNBUFFERED"] = "1"
        self.process = subprocess.Popen(
            [
                sys.executable, "-m", "memory_hub", "--db", str(database), "serve",
                "--host", "127.0.0.1", "--port", "0",
            ],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        self.reader = threading.Thread(target=self._read_output, daemon=True)
        self.reader.start()
        self.base = self._wait_for_server()

    def _read_output(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines.put(line)

    def _wait_for_server(self) -> str:
        deadline = time.monotonic() + 15
        output: list[str] = []
        while time.monotonic() < deadline:
            if self.process.poll() is not None and self.lines.empty():
                break
            try:
                line = self.lines.get(timeout=0.2)
            except queue.Empty:
                continue
            output.append(line.rstrip())
            match = re.search(r"Memory Hub search: (http://127\.0\.0\.1:\d+)", line)
            if match:
                return match.group(1)
        self.close()
        raise RuntimeError("CLI 服务未能启动：" + "\n".join(output))

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        self.reader.join(timeout=2)


def assert_person_isolated(
    base: str, person_id: int, own_memories: list[dict[str, object]], other_memory_ids: list[int],
    own_topic: str, other_topic: str,
) -> dict[str, object]:
    person = request_json(f"{base}/api/people/{person_id}")
    assert isinstance(person, dict)
    memory_ids = [item["id"] for item in person["memories"]]
    expected_memory_ids = [memory["id"] for memory in own_memories]
    assert memory_ids == expected_memory_ids, memory_ids
    assert all(item["id"] not in other_memory_ids for item in person["memories"])
    assert [item["content"] for item in person["topics"]] == [own_topic]
    assert other_topic not in person["review_sheet"]
    for memory in person["memories"]:
        assert memory["source_ref"]["href"] == f"/records/{memory['id']}"
    return person


def main() -> None:
    with tempfile.TemporaryDirectory(
        prefix="memory-hub-contact-smoke-", dir=ROOT
    ) as directory:
        database = Path(directory) / "contacts.sqlite3"
        memories = MemoryStore(database)
        ada_early_memory = memories.add(
            "虚构记录：林岚介绍了海岸步道的路线，并答应下次带来地图。",
            title="海岸步道计划",
            created_at="2026-12-01T09:00:00+00:00",
        )
        ada_recent_memory = memories.add(
            "虚构记录：林岚后来确认步道入口正在施工，建议改走北侧路线。",
            title="步道入口更新",
            created_at="2026-12-04T09:00:00+00:00",
        )
        bo_memory = memories.add(
            "虚构记录：周屿正在学习陶艺，最近完成了一只蓝釉茶杯。",
            title="周末陶艺课",
            created_at="2026-12-03T14:30:00+00:00",
        )
        memories.close()

        app = RealWebApp(database)
        try:
            home_page = request_text(app.base + "/")
            assert 'href="/people"' in home_page and "联系人" in home_page
            people_page = request_text(app.base + "/people")
            assert "按姓名或别名查找联系人" in people_page
            assert "request('/api/people'" in people_page

            ada = request_json(
                app.base + "/api/people", "POST",
                {
                    "name": "林岚（虚构）", "display_name": "林岚",
                    "aliases": ["岚岚"], "remarks": "上次聊到海岸步道。",
                },
            )
            bo = request_json(
                app.base + "/api/people", "POST",
                {
                    "name": "周屿（虚构）", "display_name": "周屿",
                    "aliases": ["小屿"], "remarks": "喜欢陶艺和手作。",
                },
            )
            ada_id, bo_id = int(ada["id"]), int(bo["id"])

            matches = request_json(
                app.base + "/api/people?" + urlencode({"q": "岚岚"})
            )
            assert [int(person["id"]) for person in matches] == [ada_id]

            request_json(
                f"{app.base}/api/people/{ada_id}", "POST",
                {
                    "display_name": "林岚", "aliases": ["岚岚", "林同学"],
                    "remarks": "上次聊到海岸步道；记得问她路线是否开放。",
                },
            )
            for memory in (ada_early_memory, ada_recent_memory):
                search = request_json(
                    app.base + "/api/search?"
                    + urlencode({"q": memory["title"], "limit": "30"})
                )
                assert isinstance(search, dict)
                result = next(
                    item for item in search["results"] if int(item["id"]) == int(memory["id"])
                )
                request_json(
                    f"{app.base}/api/people/{ada_id}/link", "POST",
                    {"memory_id": result["id"]},
                )
            request_json(
                f"{app.base}/api/people/{bo_id}/link", "POST",
                {"memory_id": bo_memory["id"]},
            )

            ada_topic = request_json(
                f"{app.base}/api/people/{ada_id}/topics", "POST",
                {"content": "问问海岸步道最近是否开放。"},
            )
            ada_topic_id = int(ada_topic["id"])
            request_json(
                f"{app.base}/api/people/{ada_id}/topics/{ada_topic_id}", "POST",
                {"content": "问问海岸步道是否开放，并确认合适的出行日期。"},
            )
            request_json(
                f"{app.base}/api/people/{ada_id}/topics/{ada_topic_id}/complete", "POST", {},
            )
            request_json(
                f"{app.base}/api/people/{bo_id}/topics", "POST",
                {"content": "请周屿推荐适合初学者的陶艺工具。"},
            )

            ada_page = assert_person_isolated(
                app.base, ada_id, [ada_early_memory, ada_recent_memory], [int(bo_memory["id"])],
                "问问海岸步道是否开放，并确认合适的出行日期。",
                "请周屿推荐适合初学者的陶艺工具。",
            )
            bo_page = assert_person_isolated(
                app.base, bo_id, [bo_memory], [int(ada_early_memory["id"]), int(ada_recent_memory["id"])],
                "请周屿推荐适合初学者的陶艺工具。",
                "问问海岸步道是否开放，并确认合适的出行日期。",
            )
            assert ada_page["aliases"] == ["岚岚", "林同学"]
            assert ada_page["remarks"] == "上次聊到海岸步道；记得问她路线是否开放。"
            assert ada_page["topics"][0]["completed_at"]
            assert "问问海岸步道是否开放" not in ada_page["review_sheet"]
            assert "请周屿推荐适合初学者的陶艺工具。" in bo_page["review_sheet"]
            assert ada_early_memory["content"] in ada_page["review_sheet"]
            assert ada_recent_memory["content"] in ada_page["review_sheet"]
            assert ada_page["review_sheet"].index("海岸步道计划") < ada_page["review_sheet"].index("步道入口更新")
            assert bo_memory["content"] in bo_page["review_sheet"]

            for person_id in (ada_id, bo_id):
                page_html = request_text(f"{app.base}/people/{person_id}")
                assert "复制回顾单" in page_html
                assert "交流前回顾单" in page_html and "待聊话题" in page_html
                assert "request(`/api/people/${person.id}/topics`" in page_html
                assert "request(`/api/people/${person.id}/link`" in page_html
                assert "navigator.clipboard.writeText(sheetText.value)" in page_html
                assert "document.execCommand('copy')" in page_html
                assert "source.href = `/records/${memory.id}`;" in page_html
            for memory in (ada_early_memory, ada_recent_memory, bo_memory):
                person_page = ada_page if memory["id"] in {
                    ada_early_memory["id"], ada_recent_memory["id"]
                } else bo_page
                detail_path = next(
                    item["source_ref"]["href"]
                    for item in person_page["memories"]
                    if item["id"] == memory["id"]
                )
                with urlopen(app.base + detail_path, timeout=5) as response:
                    assert response.status == 200
                original = request_json(app.base + f"/api/records/{memory['id']}")
                assert original["content"] == memory["content"]
        finally:
            app.close()

        app = RealWebApp(database)
        try:
            ada_after_restart = assert_person_isolated(
                app.base, ada_id, [ada_early_memory, ada_recent_memory], [int(bo_memory["id"])],
                "问问海岸步道是否开放，并确认合适的出行日期。",
                "请周屿推荐适合初学者的陶艺工具。",
            )
            bo_after_restart = assert_person_isolated(
                app.base, bo_id, [bo_memory], [int(ada_early_memory["id"]), int(ada_recent_memory["id"])],
                "请周屿推荐适合初学者的陶艺工具。",
                "问问海岸步道是否开放，并确认合适的出行日期。",
            )
            assert ada_after_restart["remarks"] == "上次聊到海岸步道；记得问她路线是否开放。"
            assert ada_after_restart["aliases"] == ["岚岚", "林同学"]
            assert ada_after_restart["topics"][0]["completed_at"]
            assert ada_early_memory["content"] in ada_after_restart["review_sheet"]
            assert ada_recent_memory["content"] in ada_after_restart["review_sheet"]
            assert ada_after_restart["review_sheet"].index("海岸步道计划") < ada_after_restart["review_sheet"].index("步道入口更新")
            assert bo_memory["content"] in bo_after_restart["review_sheet"]
            assert "复制回顾单" in urlopen(
                app.base + f"/people/{ada_id}", timeout=5
            ).read().decode("utf-8")
            for memory in (ada_early_memory, ada_recent_memory, bo_memory):
                original = request_json(app.base + f"/api/records/{memory['id']}")
                assert original["content"] == memory["content"]
        finally:
            app.close()

    print(
        "联系人真实服务 smoke 检查通过：导航、别名查找、搜索关联、话题、回顾单与复制控件接线、"
        "原文跳转和重启读取均正常。"
    )


if __name__ == "__main__":
    main()
