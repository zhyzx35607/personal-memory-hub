"""使用真实 Chromium 验证书签导入网页流程。"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

try:
    from playwright.sync_api import sync_playwright
except ImportError as error:
    raise SystemExit(
        "此冒烟流程需要项目开发依赖：uv sync --locked --group dev；"
        "请将 PLAYWRIGHT_BROWSERS_PATH 指向已有 Chromium 缓存，无需下载浏览器。"
    ) from error

ROOT = Path(__file__).resolve().parents[1]
BOOKMARKS = ROOT / "examples" / "bookmark_import" / "bookmarks.html"
FOLDER = "学习资料/网页开发"
FIRST_TITLE = "MDN 中文文档"
SECOND_TITLE = "Python 文档（从网页开发目录再次收藏）"
FIRST_URL = "https://developer.mozilla.org/zh-CN/"
SECOND_URL = "https://docs.python.org/3/"


@contextmanager
def start_app(database: Path):
    environment = os.environ.copy()
    source_path = str(ROOT / "src")
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (source_path, environment.get("PYTHONPATH", "")) if value
    )
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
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
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            if process.poll() is not None:
                raise AssertionError(f"服务启动失败：{process.communicate()[1]}")
            try:
                with urlopen(base + "/", timeout=2):
                    break
            except URLError:
                if time.monotonic() >= deadline:
                    raise AssertionError("等待个人记忆库服务启动超时")
                time.sleep(0.05)
        yield base
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()


def preview_and_select_folder(page, *, leave_duplicate: bool) -> None:
    page.locator("#bookmark-file").set_input_files(str(BOOKMARKS))
    page.get_by_role("button", name="预览书签").click()
    preview = page.locator("#bookmark-preview")
    preview.get_by_text("选择文件夹和书签", exact=True).wait_for()
    assert preview.locator("input[data-bookmark-index]").count() == 5
    assert preview.locator('input[data-folder-path="学习资料"]').is_checked()

    preview.locator('input[data-folder-path="学习资料"]').uncheck()
    preview.locator('input[data-folder-path="生活与灵感"]').uncheck()
    preview.locator(f'input[data-folder-path="{FOLDER}"]').check()
    if not leave_duplicate:
        preview.locator('input[data-bookmark-index="2"]').uncheck()

    selected = preview.locator("input[data-bookmark-index]:checked").evaluate_all(
        "items => items.map(item => Number(item.dataset.bookmarkIndex)).sort((a, b) => a - b)"
    )
    expected = [1, 2] if leave_duplicate else [1]
    assert selected == expected, f"所选书签不正确：{selected}"
    assert FOLDER in preview.inner_text()


def import_selected_bookmarks(page) -> dict[str, object]:
    with page.expect_response(
        lambda response: response.url.endswith("/api/bookmarks/import")
        and response.request.method == "POST"
    ) as response_event:
        page.get_by_role("button", name="确认导入").click()
    result = response_event.value.json()
    page.wait_for_url(lambda url: bool(parse_qs(urlsplit(url).query).get("bookmark_ids")))
    page.get_by_role("heading", name="本次导入的书签").wait_for()
    return result


def search_and_open_source(page, query: str, title: str, source_url: str) -> None:
    page.locator('input[name="q"]').fill(query)
    page.locator('input[name="folder"]').fill(FOLDER)
    page.get_by_role("button", name="搜索时间线").click()
    page.get_by_role("heading", name=title).wait_for()
    assert page.locator("#results article.card").count() == 1
    page.get_by_role("link", name="打开来源记录").click()
    page.get_by_role("heading", name=title).wait_for()
    original_link = page.get_by_role("link", name="打开原网页")
    assert original_link.get_attribute("href") == source_url
    with page.expect_popup() as popup_event:
        original_link.click()
    popup = popup_event.value
    popup.wait_for_url(source_url)
    popup.wait_for_load_state("domcontentloaded")
    assert popup.url == source_url
    assert popup.title() == "本地拦截的原始网页"
    popup.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="bookmark-browser-smoke-") as temp_dir:
        database = Path(temp_dir) / "bookmarks.db"
        with sync_playwright() as playwright:
            launch_options = {"headless": True}
            chromium_executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            if chromium_executable:
                launch_options["executable_path"] = chromium_executable
            browser = playwright.chromium.launch(**launch_options)
            context = browser.new_context()
            context.route(
                "https://**/*",
                lambda route: route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<!doctype html><title>本地拦截的原始网页</title>",
                ),
            )
            diagnostics: dict[str, list[str]] = {
                "console_errors": [],
                "page_errors": [],
                "http_5xx": [],
            }

            def track_page(tracked_page) -> None:
                tracked_page.on(
                    "console",
                    lambda message: diagnostics["console_errors"].append(message.text)
                    if message.type == "error"
                    else None,
                )
                tracked_page.on(
                    "pageerror",
                    lambda error: diagnostics["page_errors"].append(str(error)),
                )
                tracked_page.on(
                    "response",
                    lambda response: diagnostics["http_5xx"].append(
                        f"{response.status} {response.url}"
                    )
                    if response.status >= 500
                    else None,
                )

            page = context.new_page()
            track_page(page)
            context.on(
                "page",
                lambda opened_page: track_page(opened_page) if opened_page != page else None,
            )

            with start_app(database) as base:
                page.goto(base)
                preview_and_select_folder(page, leave_duplicate=False)
                first_import = import_selected_bookmarks(page)
                assert (first_import["added"], first_import["existing"]) == (1, 0)
                assert len(first_import["ids"]) == 1
                assert page.locator("#results article.card").count() == 1
                search_and_open_source(page, "MDN", FIRST_TITLE, FIRST_URL)
                print("1. Chromium 只导入网页开发文件夹中的所选书签，并从搜索结果打开原网址。")

            with start_app(database) as base:
                page.goto(base)
                preview_and_select_folder(page, leave_duplicate=True)
                preview = page.locator("#bookmark-preview")
                existing_item = preview.locator('input[data-bookmark-index="1"]').locator("xpath=..")
                new_item = preview.locator('input[data-bookmark-index="2"]').locator("xpath=..")
                assert "已存在" in existing_item.inner_text()
                assert "已存在" not in new_item.inner_text()
                assert page.locator("#bookmark-skip-existing").is_checked()
                second_import = import_selected_bookmarks(page)
                assert (second_import["added"], second_import["existing"]) == (1, 1)
                assert second_import["skipped_existing"] == 1
                assert len(second_import["ids"]) == 2
                assert page.locator("#results article.card").count() == 2
                search_and_open_source(page, "Python", SECOND_TITLE, SECOND_URL)
                print("2. 服务重启后识别已有链接，跳过 1 条并新增 1 条，搜索结果可打开新书签原网址。")

            with start_app(database) as base:
                page.goto(base)
                page.locator('input[name="q"]').fill("Python")
                page.locator('input[name="folder"]').fill(FOLDER)
                page.get_by_role("button", name="搜索时间线").click()
                page.get_by_role("heading", name=SECOND_TITLE).wait_for()
                assert page.locator("#results article.card").count() == 1
                print("3. 再次重启后新书签仍可通过现有搜索找到。")

            assert not diagnostics["console_errors"], diagnostics["console_errors"]
            assert not diagnostics["page_errors"], diagnostics["page_errors"]
            assert not diagnostics["http_5xx"], diagnostics["http_5xx"]
            print("4. 浏览器无 console.error、pageerror 或 HTTP 5xx。")
            browser.close()


if __name__ == "__main__":
    main()
