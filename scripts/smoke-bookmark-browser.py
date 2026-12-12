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
PYTHON_FOLDER = "学习资料/稍后阅读"
PYTHON_TITLES = {
    "Python 3 官方文档",
    "Python 文档（从网页开发目录再次收藏）",
    "Python 文档（从稍后阅读再次收藏）",
}
MDN_TITLE = "MDN 中文文档"
MDN_URL = "https://developer.mozilla.org/zh-CN/"
PYTHON_URL = "https://docs.python.org/3/"
OSM_TITLE = "OpenStreetMap 地图"
OSM_URL = "https://www.openstreetmap.org/"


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


def selected_indices(page) -> list[int]:
    return page.locator("#bookmark-preview input[data-bookmark-index]:checked").evaluate_all(
        "items => items.map(item => Number(item.dataset.bookmarkIndex)).sort((a, b) => a - b)"
    )


def preview_and_select_all(page, *, expect_existing: bool) -> None:
    page.locator("#bookmark-file").set_input_files(str(BOOKMARKS))
    page.get_by_role("button", name="预览书签").click()
    preview = page.locator("#bookmark-preview")
    preview.get_by_text("选择文件夹和书签", exact=True).wait_for()
    assert preview.locator("input[data-bookmark-index]").count() == 5
    assert "共 5 条书签" in preview.inner_text()
    assert "1 组重复网址，多出 2 条重复收藏" in preview.inner_text()
    assert MDN_TITLE in preview.inner_text()
    assert "学习资料/网页开发" in preview.inner_text()
    assert "学习资料/稍后阅读" in preview.inner_text()
    assert selected_indices(page) == [0, 1, 2, 3, 4]

    if expect_existing:
        assert "已存在 5 个相同链接" in preview.inner_text()
        for index in range(5):
            item = preview.locator(f'input[data-bookmark-index="{index}"]').locator("xpath=..")
            assert "已存在" in item.inner_text()
    else:
        assert page.locator("#bookmark-skip-existing").is_checked()
        preview.locator('input[data-folder-path="生活与灵感"]').uncheck()
        assert selected_indices(page) == [0, 1, 2, 3]
        preview.locator('input[data-bookmark-index="4"]').check()
        assert selected_indices(page) == [0, 1, 2, 3, 4]
    assert page.locator("#bookmark-import-button").is_enabled()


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


def read_record(page, base: str, record_id: int) -> dict[str, object]:
    response = page.request.get(f"{base}/api/records/{record_id}")
    assert response.ok, f"读取记忆 {record_id} 失败：{response.status}"
    return response.json()


def verify_imported_metadata(page, base: str, imported: dict[str, object]) -> dict[str, int]:
    records = [read_record(page, base, int(record_id)) for record_id in imported["ids"]]
    records_by_url = {str(record["source_url"]): record for record in records}
    assert set(records_by_url) == {MDN_URL, PYTHON_URL, OSM_URL}
    assert len(records_by_url) == len(records) == 3

    python_record = records_by_url[PYTHON_URL]
    python_id = int(python_record["id"])
    assert python_record["title"] == "Python 3 官方文档"
    assert python_record["source_url"] == PYTHON_URL
    assert set(python_record["bookmark_titles"]) == PYTHON_TITLES
    assert set(python_record["folder_paths"]) == {
        "学习资料",
        "学习资料/网页开发",
        PYTHON_FOLDER,
    }

    mdn_record = records_by_url[MDN_URL]
    assert mdn_record["title"] == MDN_TITLE
    assert mdn_record["source_url"] == MDN_URL
    assert mdn_record["folder_paths"] == [FOLDER]
    osm_record = records_by_url[OSM_URL]
    assert osm_record["title"] == OSM_TITLE
    assert osm_record["source_url"] == OSM_URL
    assert osm_record["folder_paths"] == ["生活与灵感/城市散步"]
    return records_by_url


def search_and_open_source(
    page, base: str, query: str, folder: str, title: str, source_url: str
) -> None:
    page.goto(base)
    page.locator('input[name="q"]').fill(query)
    page.locator('input[name="folder"]').fill(folder)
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
                preview_and_select_all(page, expect_existing=False)
                first_import = import_selected_bookmarks(page)
                assert (first_import["added"], first_import["existing"]) == (3, 2)
                assert first_import["skipped_existing"] == 0
                assert len(first_import["ids"]) == 3
                assert page.locator("#results article.card").count() == 3
                ids_by_url = verify_imported_metadata(page, base, first_import)
                search_and_open_source(page, base, "MDN", FOLDER, MDN_TITLE, MDN_URL)
                search_and_open_source(
                    page, base, "Python", PYTHON_FOLDER, "Python 3 官方文档", PYTHON_URL
                )
                print(
                    "1. 真实首页上传并预览 5 条书签；验证目录/条目选择，导入新增 3 条、"
                    "合并 2 条重复项，并保存全部标题、原始链接和文件夹路径。"
                )

            with start_app(database) as base:
                page.goto(base)
                preview_and_select_all(page, expect_existing=True)
                repeated_import = import_selected_bookmarks(page)
                assert (repeated_import["added"], repeated_import["existing"]) == (0, 5)
                assert repeated_import["skipped_existing"] == 5
                assert set(repeated_import["ids"]) == set(ids_by_url.values())
                assert page.locator("#results article.card").count() == 3
                verify_imported_metadata(page, base, repeated_import)
                print("2. 服务重启后识别全部 5 条已有书签，跳过 5 条且不生成重复记忆。")

            with start_app(database) as base:
                page.goto(base)
                search_and_open_source(
                    page, base, "Python", PYTHON_FOLDER, "Python 3 官方文档", PYTHON_URL
                )
                assert set(verify_imported_metadata(page, base, repeated_import).values()) == set(
                    ids_by_url.values()
                )
                print("3. 再次重启后中文标题、3 个原始网址及各自文件夹路径仍可读取。")

            assert not diagnostics["console_errors"], diagnostics["console_errors"]
            assert not diagnostics["page_errors"], diagnostics["page_errors"]
            assert not diagnostics["http_5xx"], diagnostics["http_5xx"]
            print("4. Chromium 无 console.error、pageerror 或 HTTP 5xx。")
            browser.close()


if __name__ == "__main__":
    main()
