"""CLI smoke checks for importing and reopening browser bookmarks."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from memory_hub.bookmark_import import import_bookmarks, parse_bookmarks, preview_bookmarks
from memory_hub.cli import build_parser
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]


def test_preview_builds_folder_tree_from_store_records() -> None:
    preview = preview_bookmarks(
        [
            {"title": "页面一", "url": "https://example.com/one", "folder_path": "工作/资料"},
            {"title": "页面二", "url": "https://example.com/two", "folders": ["工作", "稍后阅读"]},
        ]
    )

    assert preview["count"] == 2
    assert preview["unique_url_count"] == 2
    assert preview["duplicate_url_group_count"] == 0
    assert preview["duplicate_bookmark_count"] == 0
    assert preview["items"][0]["folders"] == ["工作", "资料"]
    assert preview["items"][0]["folder_path"] == "工作/资料"
    assert preview["folders"] == [
        {
            "name": "工作",
            "bookmark_count": 2,
            "children": [
                {"name": "资料", "bookmark_count": 1, "children": []},
                {"name": "稍后阅读", "bookmark_count": 1, "children": []},
            ],
        }
    ]


def test_parser_keeps_parent_folder_after_empty_or_anonymous_nested_list() -> None:
    documents = [
        '<DL><DT><H3>工作</H3><DL><DT><H3></H3><DL></DL>'
        '<DT><A HREF="https://example.com/empty-heading">空标题</A></DL></DL>',
        '<DL><DT><H3>工作</H3><DL><DT><DL></DL>'
        '<DT><A HREF="https://example.com/anonymous-list">匿名目录</A></DL></DL>',
    ]

    for document in documents:
        items = preview_bookmarks(document)["items"]
        assert len(items) == 1
        assert items[0]["folder_path"] == "工作"


def test_parser_reads_a_path_with_angle_brackets_and_html_with_leading_whitespace(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "收藏<导出>.html"
    archive.write_text(
        '<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><DT><A '
        'HREF="https://example.com/path">中文标题</A></DL>',
        encoding="utf-8",
    )

    assert parse_bookmarks(str(archive))[0]["title"] == "中文标题"
    assert parse_bookmarks("  \n" + archive.read_text(encoding="utf-8"))[0]["url"] == (
        "https://example.com/path"
    )


def test_preview_marks_invalid_urls_and_import_skips_them(tmp_path: Path) -> None:
    bookmarks = [
        {
            "title": "可安全打开的书签",
            "url": "https://example.com/valid",
            "folder_path": "工作/资料",
        },
        {"title": "非网页协议", "url": "javascript:alert(1)"},
        {"title": "错误端口", "url": "http://example.com:bad/page"},
        {"title": "主机名含空格", "url": "https://example .com/page"},
        {"title": "含反斜杠的主机", "url": "https://example.com\\@other.example/page"},
        {"title": "路径中含制表符", "url": "https://example.com/path\twith-tab"},
        {"title": "路径中含换行", "url": "https://example.com/path\nwith-newline"},
    ]

    preview = preview_bookmarks(bookmarks)
    assert (preview["count"], preview["valid_count"], preview["invalid_url_count"]) == (7, 1, 6)
    assert [item["valid"] for item in preview["items"]] == [
        True, False, False, False, False, False, False
    ]

    store = MemoryStore(tmp_path / "valid-bookmarks.sqlite3")
    imported = import_bookmarks(store, bookmarks)
    assert (imported["added"], imported["existing"], imported["skipped"]) == (1, 0, 6)
    results = store.search("可安全打开的书签", folder="工作/资料")
    assert len(results) == 1
    assert results[0]["source_url"] == "https://example.com/valid"
    store.close()


def test_bookmark_import_api_saves_searchable_tags(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "tagged-bookmarks.sqlite3")
    server = HTTPServer(("127.0.0.1", 0), create_handler(store))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/bookmarks/import",
            data=json.dumps({
                "html": '<DL><p><DT><A HREF="https://example.com/tagged">中文书签</A></DL>',
                "selected_indices": [0],
                "tags": ["待读"],
            }).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            imported = json.load(response)

        assert imported["added"] == 1
        results = store.search("中文", tags=["待读"])
        assert len(results) == 1
        assert results[0]["id"] == imported["items"][0]["id"]
        assert "待读" in results[0]["tags"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_duplicate_preview_matches_import_normalization(tmp_path: Path) -> None:
    bookmarks = [
        {"title": "大写域名和默认端口", "url": "https://EXAMPLE.com:443/page#first"},
        {"title": "去掉片段", "url": "https://example.com/page#second"},
        {"title": "IPv6 地址和端口", "url": "http://[::1]:8080/page"},
        {"title": "另一个 IPv6 地址", "url": "http://[::1:8080]/page"},
        {"title": "显式零端口", "url": "http://example.com:0/page"},
        {"title": "没有端口", "url": "http://example.com/page"},
    ]
    preview = preview_bookmarks(bookmarks)
    assert (
        preview["unique_url_count"],
        preview["duplicate_url_group_count"],
        preview["duplicate_bookmark_count"],
    ) == (5, 1, 1)

    store = MemoryStore(tmp_path / "url-normalization.sqlite3")
    imported = store.import_bookmarks(preview["items"])
    assert (imported["added"], imported["existing"]) == (5, 1)
    store.close()


def test_import_bookmarks_can_skip_preexisting_links_without_merging_metadata(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "skip-existing-bookmarks.sqlite3")
    existing, _ = store.add_bookmark(
        "已有标题", "https://example.com/page#saved", "旧目录"
    )
    entries = [
        {
            "title": "新标题",
            "url": "https://example.com/page#first",
            "folder_path": "新目录/嵌套",
        },
        {
            "title": "同批重复标题",
            "url": "https://example.com/page#second",
            "folder_path": "其他目录",
        },
        {
            "title": "新书签",
            "url": "https://example.net/new",
            "folder_path": "新目录",
        },
    ]

    skipped = store.import_bookmarks(entries, skip_existing=True)
    assert (skipped["added"], skipped["existing"], skipped["skipped_existing"]) == (1, 2, 2)
    assert len(skipped["ids"]) == 2
    saved_existing = store.get(existing["id"])
    assert saved_existing is not None
    assert saved_existing["bookmark_titles"] == ["已有标题"]
    assert saved_existing["folder_paths"] == ["旧目录"]

    merged = store.import_bookmarks(entries)
    assert (merged["added"], merged["existing"], merged["skipped_existing"]) == (0, 3, 0)
    updated_existing = store.get(existing["id"])
    assert updated_existing is not None
    assert updated_existing["bookmark_titles"] == ["已有标题", "新标题", "同批重复标题"]
    assert updated_existing["folder_paths"] == ["旧目录", "新目录/嵌套", "其他目录"]
    store.close()


def test_cli_help_headings_are_simplified_chinese() -> None:
    help_text = build_parser().format_help()
    assert "用法：" in help_text
    assert "位置参数:" in help_text
    assert "选项:" in help_text
    assert "usage:" not in help_text
    assert "positional arguments:" not in help_text
    assert "options:" not in help_text


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_import_bookmarks_preview_json_reports_url_validation_counts(tmp_path: Path) -> None:
    archive = tmp_path / "含无效网址的书签.html"
    archive.write_text(
        """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<DL><p>
  <DT><A HREF="https://example.com/valid">有效书签</A>
  <DT><A HREF="javascript:alert(1)">无效书签</A>
</DL><p>
""",
        encoding="utf-8",
    )

    result = run_cli(tmp_path / "preview.sqlite3", "import-bookmarks", "preview", str(archive), "--json")
    assert result.returncode == 0, result.stderr
    preview = json.loads(result.stdout)
    assert (preview["preview_count"], preview["valid_count"], preview["invalid_url_count"]) == (2, 1, 1)
    assert [bookmark["valid"] for bookmark in preview["bookmarks"]] == [True, False]


def test_bookmark_preview_search_note_and_repeat_import(tmp_path: Path) -> None:
    archive = tmp_path / "浏览器书签.html"
    archive.write_text(
        """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<DL><p>
  <DT><H3>工作</H3>
  <DL><p>
    <DT><H3>资料</H3>
    <DL><p>
      <DT><H3>检索</H3>
      <DL><p>
        <DT><A HREF="https://example.com/bookmark-guide">人工智能基础知识</A>
      </DL><p>
      <DT><H3>稍后阅读</H3>
      <DL><p>
        <DT><A HREF="https://example.com/bookmark-guide">人工智能基础知识副本</A>
      </DL><p>
      <DT><H3>阅读</H3>
      <DL><p>
        <DT><A HREF="https://example.com/reading-list">中文阅读清单</A>
        <DT><A HREF="https://example.com/reading-list">阅读清单副本</A>
      </DL><p>
      <DT><H3>书签数</H3>
      <DL><p>
        <DT><A HREF="https://example.com/folder-name-collision">目录名与计数字段相同</A>
      </DL><p>
    </DL><p>
  </DL><p>
</DL><p>
""",
        encoding="utf-8",
    )
    database = tmp_path / "memory.sqlite3"

    preview = run_cli(database, "import-bookmarks", "preview", str(archive), "--json")
    assert preview.returncode == 0, preview.stderr
    preview_data = json.loads(preview.stdout)
    assert preview_data["count"] == 5
    assert preview_data["unique_url_count"] == 3
    assert preview_data["duplicate_url_group_count"] == 2
    assert preview_data["duplicate_bookmark_count"] == 2
    resources = preview_data["folders"][0]["children"][0]
    collision_folder = next(folder for folder in resources["children"] if folder["name"] == "书签数")
    assert collision_folder["bookmark_count"] == 1
    assert preview_data["items"][0]["folder_path"] == "工作/资料/检索"
    assert preview_data["items"][0]["title"] == "人工智能基础知识"

    imported = run_cli(database, "import-bookmarks", "apply", str(archive), "--json")
    assert imported.returncode == 0, imported.stderr
    import_data = json.loads(imported.stdout)
    assert (import_data["added"], import_data["existing"]) == (3, 2)
    bookmark_id = next(
        item["id"] for item in import_data["items"] if item["title"] == "人工智能基础知识"
    )

    found = run_cli(
        database, "search", "智能", "--folder", "工作/资料/检索", "--json"
    )
    assert found.returncode == 0, found.stderr
    results = json.loads(found.stdout)
    assert len(results) == 1
    assert results[0]["id"] == bookmark_id

    duplicate_path = run_cli(
        database, "search", "智能", "--folder", "工作/资料/稍后阅读", "--json"
    )
    assert duplicate_path.returncode == 0, duplicate_path.stderr
    assert [item["id"] for item in json.loads(duplicate_path.stdout)] == [bookmark_id]

    detail = run_cli(database, "show", str(bookmark_id), "--json")
    assert detail.returncode == 0, detail.stderr
    record = json.loads(detail.stdout)
    assert record["source_url"] == "https://example.com/bookmark-guide"
    assert record["folder_path"] == "工作/资料/检索"
    assert record["folder_paths"] == ["工作/资料/检索", "工作/资料/稍后阅读"]

    edited = run_cli(database, "edit", str(bookmark_id), "用于查找书签的个人备注", "--json")
    assert edited.returncode == 0, edited.stderr
    edited_record = json.loads(edited.stdout)
    assert edited_record["bookmark_note"] == ""
    assert edited_record["content"] == "用于查找书签的个人备注"

    repeated = run_cli(database, "import-bookmarks", "apply", str(archive), "--json")
    assert repeated.returncode == 0, repeated.stderr
    repeated_data = json.loads(repeated.stdout)
    assert (repeated_data["added"], repeated_data["existing"]) == (0, 5)

    reopened = run_cli(database, "show", str(bookmark_id), "--json")
    assert reopened.returncode == 0, reopened.stderr
    reopened_record = json.loads(reopened.stdout)
    assert reopened_record["bookmark_note"] == "用于查找书签的个人备注"
    assert "备注：用于查找书签的个人备注" in reopened_record["content"]
    assert reopened_record["source_url"] == "https://example.com/bookmark-guide"
    assert reopened_record["folder_paths"] == ["工作/资料/检索", "工作/资料/稍后阅读"]

    repeated_search = run_cli(database, "search", "智能", "--json")
    assert repeated_search.returncode == 0, repeated_search.stderr
    assert [item["id"] for item in json.loads(repeated_search.stdout)] == [bookmark_id]


def test_bookmark_import_migrates_legacy_metadata_and_skips_bad_existing_url(
    tmp_path: Path,
) -> None:
    database = tmp_path / "legacy-bookmarks.sqlite3"
    store = MemoryStore(database)
    legacy, _ = store.add_bookmark("原始标题", "https://example.com/legacy")
    invalid, _ = store.add_bookmark("历史异常网址", "https://example.com/invalid")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE notes SET folder_path = '', bookmark_folder = ?,
                   bookmark_folders_json = ?, bookmark_titles_json = ?,
                   bookmark_note = '', content = ? WHERE id = ?""",
            (
                "历史/目录",
                json.dumps(["其他/目录"], ensure_ascii=False),
                json.dumps(["旧标题别名"], ensure_ascii=False),
                "手写的旧备注",
                legacy["id"],
            ),
        )
        connection.execute(
            "UPDATE notes SET source_url = 'https://' WHERE id = ?", (invalid["id"],)
        )
    store.close()

    store = MemoryStore(database)
    migrated = store.get(legacy["id"])
    assert migrated is not None
    assert migrated["folder_paths"] == ["历史/目录", "其他/目录"]
    assert migrated["bookmark_titles"] == ["原始标题", "旧标题别名"]
    assert migrated["bookmark_note"] == "手写的旧备注"
    assert [item["id"] for item in store.search("旧标题别名", folder="历史/目录")] == [
        legacy["id"]
    ]

    imported = store.import_bookmarks(
        [
            {
                "title": "新标题别名",
                "url": "https://EXAMPLE.com/legacy#section",
                "folders": ["新目录", "子目录"],
            }
        ]
    )
    assert (imported["added"], imported["existing"]) == (0, 1)
    assert imported["items"][0]["id"] == legacy["id"]
    updated, added = store.add_bookmark(
        "包装器别名", "https://example.com/legacy", "包装器目录"
    )
    assert not added
    assert updated["folder_paths"] == ["历史/目录", "其他/目录", "新目录/子目录", "包装器目录"]
    assert updated["bookmark_titles"] == [
        "原始标题", "旧标题别名", "新标题别名", "包装器别名"
    ]
    assert updated["bookmark_note"] == "手写的旧备注"

    saved = store.save_bookmark_note(legacy["id"], "更新后的备注")
    assert saved is not None
    assert saved["bookmark_note"] == "更新后的备注"
    assert "备注：更新后的备注" in saved["content"]
    store.close()

    reopened = MemoryStore(database)
    reopened_record = reopened.get(legacy["id"])
    assert reopened_record is not None
    assert reopened_record["bookmark_note"] == "更新后的备注"
    assert reopened_record["folder_paths"] == updated["folder_paths"]
    assert reopened_record["bookmark_titles"] == updated["bookmark_titles"]
    assert len(reopened.search("包装器别名", folder="包装器目录")) == 1
    reopened.close()
