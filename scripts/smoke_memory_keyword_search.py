"""Smoke-check keyword search filters and useful result context end to end."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from http.server import HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

KEYWORD = "cedarcontexttoken"
TAG = "smoke-keyword-context"
AFTER = "2025-04-10"
BEFORE = "2025-04-20"
SOURCE_URL = "https://example.org/keyword-context"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def check_context(results: object, expected_id: int, expected_content: str) -> None:
    assert isinstance(results, list) and len(results) == 1, results
    result = results[0]
    assert isinstance(result, dict), result
    assert int(result["id"]) == expected_id, result
    snippet = result.get("snippet")
    assert isinstance(snippet, str) and KEYWORD in snippet, result
    assert "命中前标记" in snippet and "命中后标记" in snippet, result
    assert snippet != expected_content, "search should return an excerpt, not the full body"
    assert result.get("created_at") == "2025-04-12T12:30:00+00:00", result
    assert TAG in result.get("tags", []), result


def snapshot_records(database: Path) -> tuple[list[tuple], list[tuple], list[tuple]]:
    connection = sqlite3.connect(database)
    try:
        return (
            connection.execute("SELECT * FROM notes ORDER BY id").fetchall(),
            connection.execute("SELECT * FROM tags ORDER BY id").fetchall(),
            connection.execute(
                "SELECT * FROM note_tags ORDER BY note_id, tag_id"
            ).fetchall(),
        )
    finally:
        connection.close()


def run_smoke() -> None:
    from memory_hub.store import MemoryStore
    from memory_hub.web import create_handler

    background = "背景材料保留在完整记忆中，不应全部出现在搜索片段里。 " * 20
    matching_content = (
        f"{background}命中前标记 {KEYWORD} 命中后标记。{background}"
    )
    fixtures = (
        {
            "content": matching_content,
            "title": "雪松关键词上下文",
            "tag": TAG,
            "created_at": "2025-04-12T12:30:00+00:00",
            "source_url": SOURCE_URL,
        },
        {
            "content": "同一来源中未命中关键词的背景记录。",
            "title": "同源背景记录",
            "tag": "smoke-source-context",
            "created_at": "2025-04-13T12:30:00+00:00",
            "source_url": SOURCE_URL,
        },
        {
            "content": f"另一条带关键词 {KEYWORD} 的记录，不属于目标标签。",
            "title": "其他标签记录",
            "tag": "smoke-other-tag",
            "created_at": "2025-04-12T12:30:00+00:00",
        },
        {
            "content": f"较早记录包含关键词 {KEYWORD}，但日期不在筛选范围。",
            "title": "日期范围之外",
            "tag": TAG,
            "created_at": "2025-04-02T12:30:00+00:00",
        },
        {
            "content": "同标签和日期范围内，但正文没有目标关键词。",
            "title": "无关键词记录",
            "tag": TAG,
            "created_at": "2025-04-15T12:30:00+00:00",
        },
        {
            "content": "这条记录仅通过标签命中检索词。",
            "title": "仅标签命中",
            "tag": KEYWORD,
            "created_at": "2025-04-16T12:30:00+00:00",
        },
    )

    with TemporaryDirectory(prefix="memory-hub-keyword-search-") as directory:
        database = Path(directory) / "memories.sqlite3"
        memory_ids = []
        for fixture in fixtures:
            record = json.loads(
                run_cli(
                    database,
                    "add",
                    fixture["content"],
                    "--title",
                    fixture["title"],
                    "--tag",
                    fixture["tag"],
                    "--created-at",
                    fixture["created_at"],
                    *(
                        ["--source-url", fixture["source_url"]]
                        if fixture.get("source_url")
                        else []
                    ),
                    "--json",
                )
            )
            memory_ids.append(int(record["id"]))

        store = MemoryStore(database)
        before_snapshot = snapshot_records(database)

        filtered_arguments = (
            "search",
            KEYWORD,
            "--tag",
            TAG,
            "--after",
            AFTER,
            "--before",
            BEFORE,
        )
        cli_results = json.loads(run_cli(database, *filtered_arguments, "--json"))
        check_context(cli_results, memory_ids[0], matching_content)
        text_results = run_cli(database, *filtered_arguments)
        assert "标题：雪松关键词上下文" in text_results, text_results
        assert "命中片段：" in text_results and KEYWORD in text_results, text_results
        assert "2025-04-12 12:30 UTC" in text_results, text_results
        assert f"标签：{TAG}" in text_results, text_results
        keyword_results = json.loads(run_cli(database, "search", KEYWORD, "--json"))
        tag_only_result = next(
            (result for result in keyword_results if int(result["id"]) == memory_ids[-1]),
            None,
        )
        assert tag_only_result is not None, keyword_results
        assert tag_only_result.get("matched_fields") == ["tags"], tag_only_result
        assert KEYWORD in tag_only_result.get("tags", []), tag_only_result
        tag_only_output = run_cli(database, "search", KEYWORD)
        assert f"#{memory_ids[-1]}" in tag_only_output, tag_only_output
        assert f"标签：{KEYWORD}" in tag_only_output, tag_only_output
        assert f"命中片段：标签：{KEYWORD}" in tag_only_output, tag_only_output
        no_results = run_cli(database, "search", "missingkeyword-smoke-token")
        assert "没有找到符合当前搜索条件的记忆。" in no_results, no_results

        server = HTTPServer(("127.0.0.1", 0), create_handler(store))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            parameters = urlencode(
                {"q": KEYWORD, "tag": TAG, "after": AFTER, "before": BEFORE}
            )
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/search?{parameters}",
                timeout=5,
            ) as response:
                assert response.status == 200
                search = json.load(response)
            assert search.get("query") == KEYWORD, search
            check_context(search.get("results"), memory_ids[0], matching_content)
            source_action = search["results"][0].get("source_context_action")
            assert source_action and source_action.get("href"), search
            with urlopen(
                f"http://127.0.0.1:{server.server_port}{source_action['href']}", timeout=5
            ) as response:
                source_context = json.load(response)
            assert memory_ids[1] in [item["id"] for item in source_context["records"]]

            empty_query = urlencode({"q": "missingkeyword-smoke-token"})
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/search?{empty_query}",
                timeout=5,
            ) as response:
                empty_search = json.load(response)
            assert empty_search.get("results") == [], empty_search
            assert empty_search.get("message") == "没有找到符合搜索条件的记忆。", empty_search

            after_snapshot = snapshot_records(database)
            assert after_snapshot == before_snapshot, {
                "before": before_snapshot,
                "after": after_snapshot,
            }
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            store.close()
            assert not thread.is_alive(), "search API server thread did not stop"

    assert not Path(directory).exists(), "temporary database directory was not removed"


if __name__ == "__main__":
    run_smoke()
    print("关键词记忆检索冒烟验证通过。")
