"""Run the bookmark import flow in a real Chromium browser using optional Playwright."""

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
from urllib.request import urlopen

try:
    from playwright.sync_api import sync_playwright
except ImportError as error:
    raise SystemExit(
        "此冒烟流程需要可选依赖 Playwright：pip install playwright && playwright install chromium"
    ) from error

ROOT = Path(__file__).resolve().parents[1]
BOOKMARKS = ROOT / "examples" / "bookmark_import" / "bookmarks.html"
FOLDER = "学习资料/网页开发"
QUERY = "Python"
NOTE = "浏览器真实交互冒烟备注：复习后继续看官方教程。"
SOURCE_URL = "https://docs.python.org/3/"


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


def import_file(page, file: Path = BOOKMARKS) -> None:
    page.locator("#bookmark-file").set_input_files(str(file))
    page.get_by_role("button", name="预览书签").click()
    preview = page.locator("#bookmark-preview")
    preview.get_by_text("文件夹层级", exact=True).wait_for()
    preview_text = preview.inner_text()
    assert "学习资料" in preview_text and FOLDER in preview_text
    assert "共 5 条书签" in preview_text and "重复网址 1 组" in preview_text
    page.get_by_role("button", name="确认导入").click()


def import_mixed_validity_file(page, base: str, file: Path) -> None:
    page.goto(base)
    page.locator("#bookmark-file").set_input_files(str(file))
    page.get_by_role("button", name="预览书签").click()
    preview = page.locator("#bookmark-preview")
    preview.get_by_text("共 3 条书签，其中 1 条有效、2 条网址无效", exact=False).wait_for()
    assert preview.get_by_text("无效网址，将跳过", exact=False).count() == 2
    page.get_by_role("button", name="确认导入").click()
    page.get_by_text(
        "导入完成：新增 1 条，已存在 0 条，跳过无效网址 2 条。", exact=True
    ).wait_for()


def search_bookmark(page) -> None:
    page.locator('input[name="q"]').fill(QUERY)
    page.locator('input[name="folder"]').fill(FOLDER)
    page.get_by_role("button", name="搜索时间线").click()
    page.get_by_role("heading", name="Python 3 官方文档").wait_for()
    assert page.locator("#results article.card").count() == 1


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="bookmark-browser-smoke-", dir=ROOT) as temp_dir:
        database = Path(temp_dir) / "bookmarks.db"
        mixed_file = Path(temp_dir) / "mixed-validity-bookmarks.html"
        mixed_file.write_text(
            """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<DL><p>
  <DT><A HREF="https://example.com/mixed-valid">混合文件中的有效网页</A>
  <DT><A HREF="javascript:alert(1)">混合文件中的脚本网址</A>
  <DT><A HREF="http://example.com:bad/page">混合文件中的错误端口</A>
</DL><p>
""",
            encoding="utf-8",
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context()
            # Fulfill the destination locally so the click navigates to the right URL without
            # relying on the external site being available during the smoke run.
            context.route(
                "https://docs.python.org/**",
                lambda route: route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<!doctype html><title>已拦截原网址</title>",
                ),
            )
            page = context.new_page()
            with start_app(database) as base:
                page.goto(base)
                import_file(page)
                page.get_by_text("导入完成：新增 3 条，已存在 2 条", exact=False).wait_for()
                search_bookmark(page)
                page.get_by_role("link", name="打开来源记录").click()
                page.get_by_role("heading", name="Python 3 官方文档").wait_for()
                page.locator('textarea[name="note"]').fill(NOTE)
                page.get_by_role("button", name="保存备注").click()
                page.get_by_text("书签备注已保存。", exact=True).wait_for()
                original_link = page.get_by_role("link", name="打开原网页")
                assert original_link.get_attribute("href") == SOURCE_URL
                with page.expect_popup() as popup_event:
                    original_link.click()
                popup = popup_event.value
                popup.wait_for_url(SOURCE_URL)
                popup.wait_for_load_state("domcontentloaded")
                assert popup.url == SOURCE_URL
                assert popup.title() == "已拦截原网址"
                popup.close()
                import_mixed_validity_file(page, base, mixed_file)
                page.locator('input[name="q"]').fill("混合文件中的有效网页")
                page.locator('input[name="folder"]').fill("")
                page.get_by_role("button", name="搜索时间线").click()
                page.get_by_role("heading", name="混合文件中的有效网页").wait_for()
                assert page.locator("#results article.card").count() == 1
                print("1. Chromium 完成书签文件选择、预览、导入、搜索、备注保存和原网址打开；无效项被跳过、有效项写入。")

            with start_app(database) as base:
                page.goto(base)
                import_file(page)
                page.get_by_text("导入完成：新增 0 条，已存在 5 条", exact=False).wait_for()
                search_bookmark(page)
                page.get_by_role("link", name="打开来源记录").click()
                page.get_by_role("heading", name="Python 3 官方文档").wait_for()
                assert page.locator('textarea[name="note"]').input_value() == NOTE
                assert page.get_by_role("link", name="打开原网页").get_attribute("href") == SOURCE_URL
                assert page.locator("#results article.card").count() == 0
                print("2. 重启后页面重导为新增 0、已存在 5；备注保留，重复搜索没有膨胀。")
            browser.close()


if __name__ == "__main__":
    main()
