"""Exercise installed CLI commands and a real ``memory-hub serve`` process."""

from __future__ import annotations

import json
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
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BOOKMARKS = ROOT / "examples" / "bookmark_import" / "bookmarks.html"
FOLDER = "学习资料/网页开发"
NOTE = "冒烟流程备注：复习后继续看官方教程。"


def run_cli(database: Path, *arguments: str) -> object:
    environment = os.environ.copy()
    source_path = str(ROOT / "src")
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (source_path, environment.get("PYTHONPATH", "")) if value
    )
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments, "--json"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def request_json(base: str, path: str, payload: dict[str, object] | None = None) -> object:
    request = Request(
        base + path,
        data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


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
                request_json(base, "/api/search")
                break
            except URLError:
                if time.monotonic() >= deadline:
                    process.send_signal(signal.SIGINT)
                    try:
                        _, error_output = process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        _, error_output = process.communicate()
                    raise AssertionError(f"等待服务启动超时：{error_output}")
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


def search(base: str, query: str = "", folder: str = "") -> list[dict[str, object]]:
    parameters = urlencode({"q": query, "folder": folder, "timeline": "1"})
    result = request_json(base, "/api/search?" + parameters)
    return [item for group in result["groups"] for item in group["results"]]


def main() -> None:
    html_text = BOOKMARKS.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="memory-hub-bookmarks-", dir=ROOT) as directory:
        cli_database = Path(directory) / "cli.db"
        preview = run_cli(cli_database, "import-bookmarks", "preview", str(BOOKMARKS))
        legacy_preview = run_cli(cli_database, "bookmark-import", str(BOOKMARKS), "--preview")
        assert preview["count"] == legacy_preview["preview_count"] == 5
        assert (
            preview["unique_url_count"],
            preview["duplicate_url_group_count"],
            preview["duplicate_bookmark_count"],
        ) == (3, 1, 2)
        assert preview["items"] == legacy_preview["bookmarks"]
        assert preview["items"][1]["folder_path"] == FOLDER
        assert not cli_database.exists(), "预览不应创建数据库"
        imported = run_cli(cli_database, "import-bookmarks", "apply", str(BOOKMARKS))
        assert (imported["added"], imported["existing"]) == (3, 2)
        repeated = run_cli(cli_database, "bookmark-import", str(BOOKMARKS))
        assert (repeated["added"], repeated["existing"]) == (0, 5)
        matches = run_cli(cli_database, "search", "Python", "--folder", FOLDER)
        assert len(matches) == 1
        print("1. CLI 两个入口预览一致，中文多层目录正确，预览未写库；导入为 3/2，重导为 0/5。")

        database = Path(directory) / "web.db"
        with start_app(database) as base:
            with urlopen(base + "/", timeout=10) as response:
                page = response.read().decode("utf-8")
            assert 'href="#bookmark-import"' in page
            assert 'id="bookmark-import"' in page
            assert 'id="bookmark-file" type="file"' in page
            assert "预览书签" in page and "确认导入" in page
            assert "bookmarkFile.addEventListener('change'" in page
            assert "bookmarkPreviewButton.addEventListener('click'" in page
            assert "const html = await file.text();" in page
            assert "bookmarkRequest('/api/bookmarks/preview', html)" in page
            assert "bookmarkImportButton.addEventListener('click'" in page
            assert "bookmarkRequest('/api/bookmarks/import', html)" in page
            assert "renderBookmarkPreview(preview)" in page
            assert "sourceHref = item.source_action?.href || `/records/${item.id}`" in page

            preview = request_json(base, "/api/bookmarks/preview", {"html": html_text})
            assert preview["count"] == 5
            assert (
                preview["unique_url_count"],
                preview["duplicate_url_group_count"],
                preview["duplicate_bookmark_count"],
            ) == (3, 1, 2)
            assert "重复网址" in page
            assert preview["items"][1]["folder_path"] == FOLDER
            assert preview["items"][4]["folder_path"] == "生活与灵感/城市散步"
            imported = request_json(base, "/api/bookmarks/import", {"html": html_text})
            assert (imported["added"], imported["existing"]) == (3, 2)
            assert len(search(base, "Python")) == 1
            assert len(search(base, folder=FOLDER)) == 2
            matches = search(base, "Python", FOLDER)
            assert len(matches) == 1
            record_id = int(matches[0]["id"])
            title_matches = search(base, "Python 3 官方文档", FOLDER)
            assert [int(item["id"]) for item in title_matches] == [record_id]
            record = request_json(base, f"/api/records/{record_id}")
            assert record["source_url"] == "https://docs.python.org/3/"
            saved = request_json(
                base, f"/api/records/{record_id}/bookmark-note", {"content": NOTE}
            )
            assert saved["bookmark_note"] == NOTE
            with urlopen(base + f"/records/{record_id}", timeout=10) as response:
                assert response.status == 200
                detail_page = response.read().decode("utf-8")
            assert "打开原网页" in detail_page
            assert "open.textContent = '打开原网页';" in detail_page
            assert "open.href = record.source_url;" in detail_page
            assert "open.target = '_blank';" in detail_page
            assert "open.rel = 'noopener noreferrer';" in detail_page
            assert "/bookmark-note" in detail_page
            assert saved["source_url"] == "https://docs.python.org/3/"
            print("2. Web 预览和导入为 3/2；关键词、目录筛选、备注保存，以及详情页原网址链接绑定通过。")

        with start_app(database) as base:
            matches = search(base, "Python", FOLDER)
            assert [record["id"] for record in matches] == [record_id]
            record = request_json(base, f"/api/records/{record_id}")
            assert record["bookmark_note"] == NOTE
            assert record["source_url"] == "https://docs.python.org/3/"
            assert FOLDER in record["folder_paths"]
            repeated = request_json(base, "/api/bookmarks/import", {"html": html_text})
            assert (repeated["added"], repeated["existing"]) == (0, 5)
            assert len(search(base, "Python", FOLDER)) == 1
            assert request_json(base, f"/api/records/{record_id}")["bookmark_note"] == NOTE
            print("3. 服务停止后重启，原网址、目录、备注均保留；再次导入为 0/5，搜索结果无重复。")


if __name__ == "__main__":
    main()
