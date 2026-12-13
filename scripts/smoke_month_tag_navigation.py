"""用临时数据库、真实 CLI 服务和 Chromium 验证时间线月份与标签导航。"""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from calendar import monthrange
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import Page, expect, sync_playwright
except ImportError as error:
    raise SystemExit("缺少 Playwright，请先安装开发依赖：uv sync --locked --group dev") from error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

FILTERS = {"q": "河岸步道", "tag": "旅行", "basis": "capture"}
SAMPLES = (
    ("2025-06-15", "旅行", "去年夏天", "第一次走完河岸步道。"),
    ("2025-12-20", "摄影", "冬日晨雾", "在河岸步道拍摄晨雾。"),
    ("2026-05-31", "旅行", "五月出发", "从河岸步道西门出发。"),
    ("2026-06-01", "旅行", "六月初的渡口", "沿河岸步道抵达老渡口。"),
    ("2026-06-10", "摄影", "桥边取景", "在河岸步道拍摄石桥倒影。"),
    ("2026-06-18", "旅行", "林间散步", "穿过松林来到山顶。"),
    ("2026-06-30", "旅行", "六月末的晚霞", "在河岸步道东段看晚霞。"),
    ("2026-07-01", "旅行", "七月重游", "骑车再访河岸步道。"),
)


def seed(database: Path) -> dict[str, dict[str, object]]:
    from memory_hub.reading_queue.store import ReadingQueueStore
    from memory_hub.store import MemoryStore

    store = MemoryStore(database)
    try:
        records = {
            day: store.add(content, title=title, tags=[tag], created_at=f"{day}T10:00:00+00:00")
            for day, tag, title, content in SAMPLES
        }
        queue = ReadingQueueStore(memory_store=store)
        for record in records.values():
            queue.add(record["id"])
        return records
    finally:
        store.close()


@contextmanager
def serve(database: Path):
    command = [
        sys.executable, "-m", "memory_hub", "--db", str(database),
        "serve", "--host", "127.0.0.1", "--port", "0",
    ]
    print("启动命令：", shlex.join(command), flush=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUNBUFFERED": "1"}
    log = database.with_suffix(".log")
    with log.open("wb") as output:
        server = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT
        )
        try:
            deadline = time.monotonic() + 20
            while server.poll() is None and time.monotonic() < deadline:
                match = re.search(r"http://127\.0\.0\.1:\d+", log.read_text(encoding="utf-8"))
                if match:
                    print("服务 URL：", match.group(), flush=True)
                    yield match.group()
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("服务启动失败或超时：" + log.read_text(encoding="utf-8"))
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
            print("服务退出码：", server.returncode)
        if server.returncode:
            raise RuntimeError(log.read_text(encoding="utf-8"))


def check_view(page: Page, filters: dict[str, str], records: list[dict[str, object]]) -> None:
    status = page.locator("#timeline-status")
    if records:
        expect(status).to_have_text(f"{len(records)} 条记忆")
    else:
        expect(status).to_contain_text("没有找到符合这些筛选条件的记忆")
    assert urlsplit(page.url).path == "/timeline"
    assert dict(parse_qsl(urlsplit(page.url).query)) == filters, page.url
    for name in ("q", "tag", "basis", "after", "before"):
        field = page.locator(f'#timeline-filters [name="{name}"]')
        expect(field).to_have_value(filters.get(name, ""))
    expect(page.locator("#timeline-month")).to_have_value(filters.get("month", ""))
    cards = page.locator("#timeline-results article")
    expect(cards).to_have_count(len(records))
    paths = cards.locator('a[href^="/records/"]').evaluate_all("links => links.map(a => a.pathname)")
    expected = [f"/records/{record['id']}" for record in records]
    assert paths == expected, (paths, expected)
    print(f"{filters} → {paths}")


def jump(page: Page, month: str, records: list[dict[str, object]]) -> dict[str, str]:
    last_day = monthrange(*map(int, month.split("-")))[1]
    filters = {**FILTERS, "month": month, "after": f"{month}-01", "before": f"{month}-{last_day}"}
    page.locator("#timeline-month").fill(month)
    page.locator("#jump-month").click()
    check_view(page, filters, records)
    chips = page.locator("#timeline-active-filters")
    expect(chips).to_contain_text("标签：旅行")
    expect(chips).to_contain_text("关键词：河岸步道")
    return filters


def download(page: Page, filters: dict[str, str], fmt: str) -> str:
    with page.expect_download() as event:
        page.locator(f"#timeline-export-{fmt}").click()
    file = event.value
    url = urlsplit(file.url)
    assert url.path == "/api/export", file.url
    expected = {key: value for key, value in filters.items() if key != "month"}
    assert dict(parse_qsl(url.query)) == {**expected, "format": fmt}, file.url
    return file.path().read_text(encoding="utf-8")


def exercise(page: Page, base: str, database: Path, screenshots: Path) -> None:
    records = seed(database)
    page.goto(base)
    page.get_by_role("link", name="时间线", exact=True).click()
    check_view(page, {"basis": "occurrence"}, list(records.values()))
    form = page.locator("#timeline-filters")
    form.locator('[name="q"]').fill(FILTERS["q"])
    form.locator('[name="tag"]').fill(FILTERS["tag"])
    form.locator('[name="basis"]').select_option(FILTERS["basis"])
    form.get_by_role("button", name="查看时间线").click()
    june = [records["2026-06-01"], records["2026-06-30"]]
    check_view(page, FILTERS, [records["2025-06-15"], records["2026-05-31"], *june, records["2026-07-01"]])
    jump(page, "2025-06", [records["2025-06-15"]])
    filters = jump(page, "2026-06", june)
    page.screenshot(path=screenshots / "filtered.png", full_page=True)

    target = june[0]
    link = page.locator(f'#timeline-results a[href="/records/{target["id"]}"]')
    link.evaluate("link => link.scrollIntoView({block: 'center'})")
    position = page.evaluate("window.scrollY")
    assert position > 0, "无法验证非零滚动位置"
    link.click()
    expect(page.get_by_role("heading", name=target["title"], exact=True)).to_be_visible()
    detail = urlsplit(page.url)
    assert detail.path == f"/records/{target['id']}"
    return_to = parse_qs(detail.query)["return_to"][0]
    destination = urlsplit(return_to)
    assert destination.path == "/timeline"
    assert dict(parse_qsl(destination.query)) == {**filters, "scroll": str(position)}, return_to
    back = page.get_by_role("link", name="返回时间线")
    expect(back).to_have_attribute("href", return_to)
    page.screenshot(path=screenshots / "detail.png", full_page=True)
    back.click()
    check_view(page, filters, june)
    page.wait_for_function("y => Math.abs(window.scrollY - y) <= 2", arg=position)
    print(f"详情返回：筛选与滚动位置 {position}px 已恢复")
    page.screenshot(path=screenshots / "restored.png")

    markdown = download(page, filters, "markdown")
    exported = json.loads(download(page, filters, "json"))
    ids = sorted(record["id"] for record in june)
    assert sorted(int(value) for value in re.findall(r"(?m)^- \*\*ID:\*\* (\d+)$", markdown)) == ids
    assert sorted(record["id"] for record in exported) == ids
    for record in june:
        assert record["title"] in markdown and record["content"] in markdown
        item = next(item for item in exported if item["id"] == record["id"])
        for key in ("title", "content", "tags"):
            assert item[key] == record[key], item
    print(f"Markdown 和 JSON 下载内容匹配记忆编号 {ids}")

    empty = jump(page, "2025-12", [])
    page.screenshot(path=screenshots / "empty.png", full_page=True)
    page.get_by_role("button", name="清除标签：旅行").click()
    del empty["tag"]
    check_view(page, empty, [records["2025-12-20"]])
    page.get_by_role("button", name="清除全部筛选").click()
    check_view(page, {"basis": "occurrence"}, list(records.values()))
    expect(page.locator("#timeline-active-filters")).to_be_empty()
    page.screenshot(path=screenshots / "cleared.png", full_page=True)


def main() -> None:
    screenshots = Path(tempfile.mkdtemp(prefix="month-tag-screenshots-"))
    print("截图保留目录：", screenshots, flush=True)
    errors: dict[str, list[str]] = {"console.error": [], "pageerror": [], "HTTP errors": []}
    with tempfile.TemporaryDirectory(prefix="month-tag-db-") as directory, sync_playwright() as pw:
        database = Path(directory) / "memories.sqlite3"
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        try:
            browser = pw.chromium.launch(headless=True, executable_path=executable)
        except PlaywrightError as error:
            raise SystemExit(
                "无法启动 Chromium，请检查 PLAYWRIGHT_BROWSERS_PATH 缓存或设置 "
                f"PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH 指向可执行文件。\n{error}"
            ) from error
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 600})
            page.set_default_timeout(10000)
            page.route("**/favicon.ico", lambda route: route.fulfill(status=204))
            page.on(
                "console",
                lambda msg: errors["console.error"].append(
                    f"{msg.text} ({msg.location})"
                ) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            page.on(
                "response",
                lambda response: errors["HTTP errors"].append(f"{response.status} {response.url}")
                if response.status >= 400 else None,
            )
            with serve(database) as base:
                exercise(page, base, database, screenshots)
                assert not any(errors.values()), errors
        finally:
            browser.close()
            print("浏览器诊断：", json.dumps(errors, ensure_ascii=False))
            for path in sorted(screenshots.glob("*.png")):
                print("截图：", path)
    print("月份和标签导航浏览器冒烟通过。")


if __name__ == "__main__":
    main()
