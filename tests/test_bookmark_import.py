"""Functional browser checks for bookmark preview, import, search, notes, and restart."""

from __future__ import annotations

import json
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from memory_hub.cli import main as cli_main
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

_HTML = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>书签</TITLE><H1>书签栏</H1><DL><p>
  <DT><H3>个人收藏</H3><DL><p>
    <DT><H3>阅读</H3><DL><p>
      <DT><A HREF="https://example.com/bookmark-guide">Bookmark Import Guide 中文</A>
    </DL><p>
    <DT><H3>稍后再看</H3><DL><p>
      <DT><A HREF="https://example.com/second-page">浏览器书签整理</A>
      <DT><A HREF="https://example.com/bookmark-guide">同一网址的重复书签</A>
    </DL><p>
  </DL><p>
</DL><p>
"""


def _start_server(database: Path) -> tuple[HTTPServer, Thread, str, MemoryStore]:
    store = MemoryStore(database)
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}", store


def _post(base: str, path: str, payload: dict[str, object]) -> dict[str, object]:
    request = Request(
        base + path,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request) as response:
        return json.load(response)


def _search(base: str, query: str, folder: str) -> list[dict[str, object]]:
    address = base + "/api/search?" + urlencode(
        {"q": query, "folder": folder, "timeline": "1", "limit": "20"}
    )
    with urlopen(address) as response:
        timeline = json.load(response)
    return [item for group in timeline["groups"] for item in group["results"]]


def test_browser_bookmark_import_search_notes_and_restart(tmp_path: Path) -> None:
    database = tmp_path / "bookmarks.sqlite3"
    server, thread, base, store = _start_server(database)
    try:
        with urlopen(base + "/") as response:
            page = response.read().decode("utf-8")
        assert "导入浏览器书签" in page
        assert "确认导入" in page

        preview = _post(base, "/api/bookmarks/preview", {"html": _HTML})
        assert preview["count"] == 3
        assert preview["bookmarks"][0]["folder_path"] == "个人收藏/阅读"

        imported = _post(base, "/api/bookmarks/import", {"html": _HTML})
        assert (imported["added"], imported["existing"]) == (2, 1)
        found = _search(base, "Bookmark Import Guide", "个人收藏/阅读")
        assert len(found) == 1
        record_id = found[0]["id"]
        updated = _post(base, f"/api/records/{record_id}/bookmark-note", {"note": "用于验证重启保留"})
        assert updated["bookmark_note"] == "用于验证重启保留"
        assert len(_search(base, "Bookmark Import Guide", "个人收藏/稍后再看")) == 1
        assert len(_search(base, "同一网址的重复书签", "个人收藏/稍后再看")) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()

    # Reopening the same database exercises the actual persisted import identity and note.
    server, thread, base, store = _start_server(database)
    try:
        repeated = _post(base, "/api/bookmarks/import", {"html": _HTML})
        assert (repeated["added"], repeated["existing"]) == (0, 3)
        found = _search(base, "Bookmark Import Guide", "个人收藏/阅读")
        assert len(found) == 1
        assert len(_search(base, "浏览器书签整理", "个人收藏/稍后再看")) == 1
        with urlopen(base + f"/api/records/{found[0]['id']}") as response:
            record = json.load(response)
        assert record["bookmark_note"] == "用于验证重启保留"
        assert record["source_url"] == "https://example.com/bookmark-guide"
        assert record["bookmark_titles"] == ["Bookmark Import Guide 中文", "同一网址的重复书签"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.close()


def test_cli_bookmark_preview_import_and_folder_search(tmp_path: Path, capsys) -> None:
    source = Path(__file__).resolve().parents[1] / "examples/bookmark_import/bookmarks.html"
    database = tmp_path / "cli-bookmarks.sqlite3"

    assert cli_main(["--db", str(database), "bookmark-import", str(source), "--preview"]) == 0
    assert "书签预览：共 4 条" in capsys.readouterr().out
    assert not database.exists()

    assert cli_main(["--db", str(database), "bookmark-import", str(source)]) == 0
    assert "新增 3 条，已存在 1 条" in capsys.readouterr().out
    assert cli_main([
        "--db", str(database), "search", "Python 教程", "--folder", "学习资料/开发文档/Python"
    ]) == 0
    output = capsys.readouterr().out
    assert "Python 教程：官方入门" in output
    assert "网页书签" in output
