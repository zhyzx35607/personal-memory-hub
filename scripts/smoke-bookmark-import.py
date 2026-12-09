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
            assert "选择文件夹和书签" in page
            assert "跳过已存在的相同链接" in page
            assert "bookmark_ids" in page

            preview = request_json(base, "/api/bookmarks/preview", {"html": html_text})
            assert preview["count"] == 5
            assert (
                preview["unique_url_count"],
                preview["duplicate_url_group_count"],
                preview["duplicate_bookmark_count"],
            ) == (3, 1, 2)
            assert preview["items"][1]["folder_path"] == FOLDER
            assert preview["items"][4]["folder_path"] == "生活与灵感/城市散步"
            assert [item["existing"] for item in preview["items"]] == [
                False, False, False, False, False
            ]

            selected = [1, 2]
            imported = request_json(
                base,
                "/api/bookmarks/import",
                {
                    "html": html_text,
                    "selected_indices": selected,
                    "skip_existing": False,
                },
            )
            assert (imported["added"], imported["existing"]) == (2, 0)
            assert len(imported["ids"]) == 2
            assert len(search(base, folder="生活与灵感")) == 0
            assert len(search(base, "Python")) == 1
            assert len(search(base, folder=FOLDER)) == 2
            matches = search(base, "Python", FOLDER)
            assert len(matches) == 1
            record_id = int(matches[0]["id"])
            title_matches = search(base, "Python 文档 从网页开发目录再次收藏", FOLDER)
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

            refreshed_preview = request_json(
                base, "/api/bookmarks/preview", {"html": html_text}
            )
            assert [item["existing"] for item in refreshed_preview["items"]] == [
                True, True, True, True, False
            ]
            repeated = request_json(
                base,
                "/api/bookmarks/import",
                {
                    "html": html_text,
                    "selected_indices": [0, 1, 2, 3, 4],
                    "skip_existing": True,
                },
            )
            assert repeated["added"] == 1
            assert repeated["skipped_existing"] == 4
            assert len(repeated["ids"]) == 3
            assert len(search(base, "OpenStreetMap", "生活与灵感/城市散步")) == 1
            assert len(search(base, "Python", FOLDER)) == 1
            print("2. Web 子目录选择导入 2 条；已有网址标记准确，跳过已有项后仅新增 1 条。")

        with start_app(database) as base:
            matches = search(base, "Python", FOLDER)
            assert [record["id"] for record in matches] == [record_id]
            record = request_json(base, f"/api/records/{record_id}")
            assert record["bookmark_note"] == NOTE
            assert record["source_url"] == "https://docs.python.org/3/"
            assert FOLDER in record["folder_paths"]
            all_results = search(base)
            bookmark_results = [item for item in all_results if item["record_type"] == "bookmark"]
            assert len(bookmark_results) == 3
            assert len(search(base, "Python", FOLDER)) == 1
            assert request_json(base, f"/api/records/{record_id}")["bookmark_note"] == NOTE
            print("3. 服务重启后原网址、目录、备注仍保留，书签搜索结果无重复。")


if __name__ == "__main__":
    main()
