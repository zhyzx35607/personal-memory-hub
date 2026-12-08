"""CLI smoke checks for importing and reopening browser bookmarks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    resources = preview_data["folders"][0]["children"][0]
    collision_folder = next(folder for folder in resources["children"] if folder["name"] == "书签数")
    assert collision_folder["bookmark_count"] == 1
    assert preview_data["items"][0]["folder_path"] == "工作/资料/检索"
    assert preview_data["items"][0]["title"] == "人工智能基础知识"

    imported = run_cli(database, "import-bookmarks", "apply", str(archive), "--json")
    assert imported.returncode == 0, imported.stderr
    import_data = json.loads(imported.stdout)
    assert (import_data["added"], import_data["existing"]) == (4, 1)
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
    assert json.loads(edited.stdout)["content"] == "用于查找书签的个人备注"

    repeated = run_cli(database, "import-bookmarks", "apply", str(archive), "--json")
    assert repeated.returncode == 0, repeated.stderr
    repeated_data = json.loads(repeated.stdout)
    assert (repeated_data["added"], repeated_data["existing"]) == (0, 5)

    reopened = run_cli(database, "show", str(bookmark_id), "--json")
    assert reopened.returncode == 0, reopened.stderr
    reopened_record = json.loads(reopened.stdout)
    assert reopened_record["content"] == "用于查找书签的个人备注"
    assert reopened_record["source_url"] == "https://example.com/bookmark-guide"
    assert reopened_record["folder_paths"] == ["工作/资料/检索", "工作/资料/稍后阅读"]

    repeated_search = run_cli(database, "search", "智能", "--json")
    assert repeated_search.returncode == 0, repeated_search.stderr
    assert [item["id"] for item in json.loads(repeated_search.stdout)] == [bookmark_id]
