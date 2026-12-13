"""Use Chromium to review similar memories through the real web interface."""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from playwright.sync_api import sync_playwright
except ImportError as error:
    raise SystemExit("缺少 Playwright，请先运行：uv sync --locked --group dev") from error

ROOT = Path(__file__).resolve().parents[1]


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if value
    )
    return env


def run_cli(database: Path, *arguments: str) -> object:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return json.loads(result.stdout)


def request_json(
    base: str, path: str, method: str = "GET", payload: dict[str, object] | None = None
) -> object:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=5) as response:
            assert response.status in (200, 201)
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path} 返回 HTTP {error.code}: {detail}") from error


def start_app(database: Path) -> tuple[subprocess.Popen[bytes], str]:
    process = subprocess.Popen(
        [
            sys.executable, "-u", "-m", "memory_hub", "--db", str(database), "serve",
            "--host", "127.0.0.1", "--port", "0",
        ],
        cwd=ROOT,
        env=environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    startup_line = ""
    try:
        ready = select.select([process.stdout], [], [], 30)[0]
        startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
        match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
        if match is None:
            raise RuntimeError("未收到网页服务地址")

        base = f"http://127.0.0.1:{match.group(1)}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("网页服务进程提前退出")
            try:
                request_json(base, "/api/search")
                return process, base
            except (URLError, TimeoutError, OSError):
                time.sleep(0.1)
        raise RuntimeError("网页服务未能及时响应")
    except BaseException as error:
        # Every failed startup path must stop and reap the child before reading pipes.
        stop_app(process)
        details = process.stderr.read().decode("utf-8", errors="replace").strip()
        process.stdout.close()
        process.stderr.close()
        if isinstance(error, Exception):
            raise RuntimeError(
                f"memory-hub 网页服务启动失败：{startup_line.strip()} {details} ({error})"
            ) from error
        raise


def stop_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()


def matching_groups(groups: list[dict[str, object]], ids: set[int]) -> bool:
    return any(
        {int(record["id"]) for record in group["records"]} == ids
        for group in groups
    )


def main() -> None:
    success_lines: list[str] = []
    with TemporaryDirectory(prefix=".smoke-duplicate-review-", dir=ROOT) as directory:
        database = Path(directory) / "memory.db"
        first = run_cli(
            database,
            "add",
            "Each Friday, rotate the archive backup and verify a restore from the saved copy.",
            "--title", "Friday archive backup runbook",
            "--tag", "field-notes",
            "--source-url", "https://example.com/backup-runbook",
            "--json",
        )
        second = run_cli(
            database,
            "add",
            "On Friday, rotate the archive backup and verify restoring the saved copy.",
            "--title", "Archive backup Friday checklist",
            "--tag", "backup-checklist",
            "--source-url", "https://example.com/restore-checklist",
            "--json",
        )
        other_first = run_cli(
            database,
            "add",
            "Each Monday, review the launch checklist and confirm the project owner before sending the update.",
            "--title", "Monday launch review",
            "--tag", "team-meeting",
            "--source-url", "https://example.com/launch-review",
            "--json",
        )
        other_second = run_cli(
            database,
            "add",
            "On Monday, review the launch checklist and confirm the project owner before sharing the update.",
            "--title", "Launch checklist Monday review",
            "--tag", "release-review",
            "--source-url", "https://example.com/launch-checklist",
            "--json",
        )
        first_id, second_id = int(first["id"]), int(second["id"])
        other_ids = {int(other_first["id"]), int(other_second["id"])}
        primary_ids = {first_id, second_id}
        success_lines.append(
            f"临时 SQLite：创建 4 条相近记忆；合并组 #{first_id}/#{second_id}，"
            f"分别保留组 #{other_first['id']}/#{other_second['id']}。"
        )

        server, base = start_app(database)
        diagnostics: dict[str, list[str]] = {
            "console.error": [],
            "pageerror": [],
            "HTTP errors": [],
            "requestfailed": [],
        }
        try:
            with sync_playwright() as playwright:
                launch_options: dict[str, object] = {"headless": True}
                executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                if executable:
                    launch_options["executable_path"] = executable
                browser = playwright.chromium.launch(**launch_options)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.set_default_timeout(10000)
                    page.on(
                        "console",
                        lambda message: diagnostics["console.error"].append(
                            f"{message.text} ({message.location.get('url', '')})"
                        )
                        if message.type == "error"
                        else None,
                    )
                    page.on("pageerror", lambda error: diagnostics["pageerror"].append(str(error)))
                    page.on(
                        "requestfailed",
                        lambda request: diagnostics["requestfailed"].append(
                            f"{request.url}: {request.failure}"
                        ),
                    )
                    page.on(
                        "response",
                        lambda response: diagnostics["HTTP errors"].append(
                            f"{response.status} {response.url}"
                        )
                        if response.status >= 400
                        else None,
                    )

                    page.goto(base + "/duplicates", wait_until="networkidle")
                    page.get_by_role("heading", name="相似记忆审阅").wait_for()
                    page.locator("#status").get_by_text("找到 2 组相似记忆").wait_for()
                    groups = page.locator("#groups > .group")
                    assert groups.count() == 2, "网页中应显示两组相似候选"
                    primary_group = groups.filter(has_text="Friday archive backup runbook")
                    keep_group = groups.filter(has_text="Monday launch review")
                    assert primary_group.count() == 1, "网页中未找到周五备份候选组"
                    assert keep_group.count() == 1, "网页中未找到周一发布候选组"

                    expected_records = (
                        (primary_group, (first, second)),
                        (keep_group, (other_first, other_second)),
                    )
                    for group, records in expected_records:
                        displayed_contents = set(group.locator("pre.content").all_text_contents())
                        expected_contents = {str(record["content"]) for record in records}
                        assert displayed_contents == expected_contents, (
                            "网页未显示候选记忆的完整原文",
                            displayed_contents,
                        )
                        displayed_sources = "\n".join(group.locator(".source").all_text_contents())
                        for record in records:
                            assert str(record["source_url"]) in displayed_sources
                        assert group.locator(".excerpt").count() == 2
                    success_lines.append(
                        "Chromium 打开 /duplicates：网页显示两组候选，逐条核对四份完整原文、"
                        "相似片段和来源网址。"
                    )

                    page.locator("#duplicate-search").fill("archive backup Friday")
                    page.get_by_role("button", name="筛选候选").click()
                    page.locator("#status").get_by_text("找到 1 组相似记忆").wait_for()
                    assert page.locator("#groups > .group").count() == 1
                    assert page.locator("#groups").get_by_text(
                        "Friday archive backup runbook"
                    ).count() == 1
                    page.locator("#duplicate-search").fill("")
                    page.locator("#duplicate-tag").fill("field-notes")
                    page.get_by_role("button", name="筛选候选").click()
                    page.locator("#status").get_by_text("找到 1 组相似记忆").wait_for()
                    assert page.locator("#groups > .group").count() == 1
                    assert page.locator("#groups").get_by_text(
                        "Friday archive backup runbook"
                    ).count() == 1
                    page.locator("#duplicate-tag").fill("")
                    page.get_by_role("button", name="筛选候选").click()
                    page.locator("#status").get_by_text("找到 2 组相似记忆").wait_for()
                    success_lines.append(
                        "网页筛选：使用搜索框和标签框分别筛选后均只显示目标候选，再恢复全部两组。"
                    )

                    keep_group = page.locator("#groups > .group").filter(
                        has_text="Monday launch review"
                    )
                    keep_group.get_by_role("button", name="分别保留这些条目").click()
                    page.locator("#status").get_by_text("已标记为分别保留").wait_for()
                    assert page.locator("#groups > .group").count() == 1
                    assert page.locator("#groups").get_by_text(
                        "Friday archive backup runbook"
                    ).count() == 1

                    page.goto(base, wait_until="networkidle")
                    search_form = page.locator("#search")
                    search_form.locator('[name="q"]').fill(
                        "launch checklist Monday project owner"
                    )
                    search_form.get_by_role("button", name="搜索时间线").click()
                    page.locator("#status").get_by_text("2 条结果").wait_for()
                    kept_links = page.locator("#results article.card a[href^='/records/']")
                    kept_hrefs = set(
                        kept_links.evaluate_all(
                            "links => links.map(link => new URL(link.href).pathname)"
                        )
                    )
                    expected_kept_hrefs = {f"/records/{record_id}" for record_id in other_ids}
                    assert kept_hrefs == expected_kept_hrefs, (kept_hrefs, expected_kept_hrefs)
                    for record in (other_first, other_second):
                        detail = request_json(base, f"/api/records/{record['id']}")
                        assert detail["content"] == record["content"]
                    success_lines.append(
                        "Chromium 点击“分别保留这些条目”：该组退出待审列表；经首页搜索表单复搜，"
                        "两条原文均仍可检索且未改写。"
                    )

                    final_content = (
                        "Every Friday, rotate the archive backup and verify a restore from the saved copy. "
                        "Use the restore checklist when validating recovery."
                    )
                    page.goto(base + "/duplicates", wait_until="networkidle")
                    page.locator("#status").get_by_text("找到 1 组相似记忆").wait_for()
                    primary_group = page.locator("#groups > .group").filter(
                        has_text="Friday archive backup runbook"
                    )
                    primary_group.locator("textarea").fill(final_content)
                    primary_group.get_by_role("button", name="确认合并").click()
                    page.locator("#status").get_by_text("已合并").wait_for()
                    merged_result = page.locator("#groups > .merged-result")
                    merged_result.get_by_text("合并完成").wait_for()
                    assert final_content in merged_result.locator("pre.content").inner_text()
                    result_text = merged_result.inner_text()
                    assert "已保留 2 条原始来源信息" in result_text
                    assert "Friday archive backup runbook" in result_text
                    assert "Archive backup Friday checklist" in result_text
                    assert "https://example.com/backup-runbook" in result_text
                    assert "https://example.com/restore-checklist" in result_text
                    success_lines.append(
                        "Chromium 点击“确认合并”：网页展示最终正文和两条原始来源，包含两份原文标题及来源网址。"
                    )

                    detail = request_json(base, f"/api/records/{first_id}")
                    assert detail["content"] == final_content
                    assert {"field-notes", "backup-checklist"} <= set(detail["tags"])
                    source_text = json.dumps(detail["merged_sources"], ensure_ascii=False)
                    assert "https://example.com/backup-runbook" in source_text
                    assert "https://example.com/restore-checklist" in source_text
                    assert first["content"] in source_text and second["content"] in source_text
                    assert {int(source["id"]) for source in detail["merged_sources"]} == primary_ids

                    page.goto(base, wait_until="networkidle")
                    search_form = page.locator("#search")
                    search_form.locator('[name="q"]').fill("archive backup Friday")
                    search_form.get_by_role("button", name="搜索时间线").click()
                    page.locator("#status").get_by_text("1 条结果").wait_for()
                    search_links = page.locator("#results article.card a[href^='/records/']")
                    search_hrefs = set(
                        search_links.evaluate_all(
                            "links => links.map(link => new URL(link.href).pathname)"
                        )
                    )
                    assert search_hrefs == {f"/records/{first_id}"}, search_hrefs
                    remaining = request_json(base, "/api/duplicates")
                    assert not matching_groups(remaining, primary_ids)
                    assert not matching_groups(remaining, other_ids)
                    success_lines.append(
                        f"Chromium 经首页搜索表单重新检索：仅返回合并后的 #{first_id}；"
                        "API 独立核对两份来源原文、来源网址及标签均保留。"
                    )
                    assert not any(diagnostics.values()), diagnostics
                finally:
                    browser.close()
        finally:
            stop_app(server)

    print("相似记忆审阅真实网页端到端烟雾验证：")
    for line in success_lines:
        print(f"- {line}")
    print("- 浏览器诊断：console.error=0，pageerror=0，HTTP errors=0。")
    print("- 通过：Chromium 实际操作真实 memory-hub serve 网页，无 mock；临时 SQLite 已清理。")


if __name__ == "__main__":
    main()
