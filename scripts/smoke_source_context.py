"""Exercise source-context through the real Memory Hub CLI."""

from __future__ import annotations

import json
import os
import re
import selectors
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SHARED_SOURCE = "https://example.com/source-context/shared"
OTHER_SOURCE = "https://example.com/source-context/other"
NO_SOURCE_MESSAGE = "该记忆没有来源信息，无法查找同源记录。"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


def add_note(
    database: Path,
    content: str,
    title: str,
    source_url: str | None = None,
) -> int:
    arguments = ["add", content, "--title", title, "--json"]
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    record = json.loads(run_cli(database, *arguments).stdout)
    return int(record["id"])


def search_ids(database: Path, query: str) -> list[int]:
    result = run_cli(database, "search", query, "--json")
    return [int(record["id"]) for record in json.loads(result.stdout)]


def record_snapshot(database: Path) -> tuple[tuple[object, ...], ...]:
    """Read all SQLite records and schema without changing the database."""
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "ORDER BY type, name"
            )
        )
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        records = []
        for (table_name,) in tables:
            quoted_name = str(table_name).replace('"', '""')
            rows = connection.execute(f'SELECT * FROM "{quoted_name}"').fetchall()
            records.append(
                (table_name, tuple(sorted((tuple(row) for row in rows), key=repr)))
            )
        return (schema, *records)
    finally:
        connection.close()


def check_context(
    database: Path,
    memory_id: int,
    *,
    required: tuple[str, ...],
    forbidden: tuple[str, ...] = (),
) -> str:
    before = record_snapshot(database)
    output = run_cli(database, "source-context", str(memory_id)).stdout
    after = record_snapshot(database)

    assert after == before, "source-context changed SQLite records or schema"
    for text in required:
        assert text in output, f"source-context output omitted {text!r}:\n{output}"
    for text in forbidden:
        assert text not in output, f"source-context output included {text!r}:\n{output}"
    return output


def check_context_json(
    database: Path,
    memory_id: int,
    *,
    expected_ids: set[int],
    source_value: str | None,
) -> dict[str, object]:
    before = record_snapshot(database)
    output = run_cli(database, "source-context", str(memory_id), "--json").stdout
    after = record_snapshot(database)

    assert after == before, "source-context --json changed SQLite records or schema"
    context = json.loads(output)
    assert context["source_field"] == ("source_url" if source_value else None)
    assert context["source_value"] == source_value
    records = context["records"]
    assert {int(record["id"]) for record in records} == expected_ids
    if source_value is None:
        assert context["message"] == NO_SOURCE_MESSAGE
    return context


def check_show(
    database: Path,
    memory_id: int,
    *,
    title: str,
    content: str,
) -> None:
    before = record_snapshot(database)
    output = run_cli(database, "show", str(memory_id), "--json").stdout
    after = record_snapshot(database)

    assert after == before, "show changed SQLite records or schema"
    record = json.loads(output)
    assert int(record["id"]) == memory_id
    assert record["title"] == title
    assert record["content"] == content


@contextmanager
def running_server(database: Path) -> Iterator[str]:
    """Launch the real CLI server on an ephemeral localhost port."""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["PYTHONUNBUFFERED"] = "1"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "serve",
            "--port",
            "0",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert process.stdout is not None
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    startup_output: list[str] = []
    base_url: str | None = None
    deadline = time.monotonic() + 10
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            events = selector.select(timeout=max(0, deadline - time.monotonic()))
            if not events:
                break
            line = process.stdout.readline()
            if not line:
                break
            startup_output.append(line)
            match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
            if match:
                base_url = f"http://127.0.0.1:{match.group(1)}"
                break

        if base_url is None:
            raise RuntimeError(
                "serve did not announce its listening address:\n"
                + "".join(startup_output)
            )
        yield base_url
    finally:
        selector.close()
        if process.poll() is None:
            process.terminate()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()


def check_http_context(
    database: Path,
    base_url: str,
    memory_id: int,
) -> dict[str, object]:
    before = record_snapshot(database)
    with urlopen(
        f"{base_url}/api/memories/{memory_id}/source-context", timeout=5
    ) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == "application/json"
        context = json.load(response)
    after = record_snapshot(database)

    assert after == before, "HTTP source-context changed SQLite records or schema"
    return context


def check_http_search_context(
    database: Path,
    base_url: str,
    query: str,
    memory_id: int,
) -> tuple[dict[str, object], dict[str, object]]:
    before = record_snapshot(database)
    with urlopen(f"{base_url}/api/search?q={quote(query)}", timeout=5) as response:
        search = json.load(response)
    assert record_snapshot(database) == before, "HTTP search changed database records"

    result = next(
        (item for item in search["results"] if int(item["id"]) == memory_id),
        None,
    )
    assert result is not None, "HTTP search omitted the CLI search hit"
    action = result.get("source_context_action")
    assert action == {
        "label": "查看同源记录",
        "href": f"/api/memories/{memory_id}/source-context",
    }, f"HTTP search omitted its source-context action: {result}"

    with urlopen(base_url + action["href"], timeout=5) as response:
        context = json.load(response)
    assert record_snapshot(database) == before, "HTTP source-context changed database records"
    return search, context


def main() -> None:
    with TemporaryDirectory(prefix="memory-hub-source-context-") as directory:
        root = Path(directory)
        first_database = root / "first.sqlite3"
        second_database = root / "second.sqlite3"

        first_hit_content = "松针命中词只在这条目标正文中出现。"
        first_hit_title = "松针命中标题"
        first_sibling_content = "同一来源的未命中正文应随上下文展开。"
        first_sibling_title = "同源背景标题"
        first_added_hit = add_note(
            first_database,
            first_hit_content,
            first_hit_title,
            SHARED_SOURCE,
        )
        first_sibling = add_note(
            first_database,
            first_sibling_content,
            first_sibling_title,
            SHARED_SOURCE,
        )
        add_note(
            first_database,
            "其他来源正文隔离标记 OTHER_SOURCE_ONLY。",
            "异源标题",
            OTHER_SOURCE,
        )
        no_source = add_note(
            first_database,
            "无来源搜索标记：这条记忆没有来源元数据。",
            "无来源标题",
        )

        second_hit_content = "海星隔离词只属于第二数据库。"
        second_hit_title = "第二库命中标题"
        second_sibling_content = "第二数据库同来源的未命中背景正文。"
        second_sibling_title = "第二库背景标题"
        for index in range(5):
            add_note(
                second_database,
                f"第二数据库编号偏移记录 {index}。",
                f"第二数据库编号偏移标题 {index}",
                OTHER_SOURCE,
            )
        second_added_hit = add_note(
            second_database,
            second_hit_content,
            second_hit_title,
            SHARED_SOURCE,
        )
        second_sibling = add_note(
            second_database,
            second_sibling_content,
            second_sibling_title,
            SHARED_SOURCE,
        )

        first_search_ids = search_ids(first_database, "松针命中词")
        second_search_ids = search_ids(second_database, "海星隔离词")
        assert first_search_ids == [first_added_hit]
        assert second_search_ids == [second_added_hit]
        first_hit = first_search_ids[0]
        second_hit = second_search_ids[0]
        assert {first_hit, first_sibling}.isdisjoint(
            {second_hit, second_sibling}
        ), "the database fixtures must use distinct same-source record IDs"
        assert search_ids(first_database, "海星隔离词") == [], (
            "search returned a record from the other database"
        )
        assert search_ids(second_database, "松针命中词") == [], (
            "search returned a record from the other database"
        )

        first_output = check_context(
            first_database,
            first_hit,
            required=(
                f"#{first_hit}",
                first_hit_title,
                first_hit_content,
                first_sibling_title,
                first_sibling_content,
                "【当前命中项】",
                f"详情：memory-hub show {first_hit}",
            ),
            forbidden=(
                "OTHER_SOURCE_ONLY",
                "异源标题",
                "第二库命中标题",
                second_hit_content,
                second_sibling_title,
                second_sibling_content,
            ),
        )
        marker_position = first_output.index("【当前命中项】")
        title_position = first_output.index(f"标题：{first_hit_title}")
        content_position = first_output.index(f"正文：{first_hit_content}")
        assert marker_position < title_position < content_position, (
            "the current-hit marker should identify the matching record"
        )

        check_context(
            first_database,
            no_source,
            required=(NO_SOURCE_MESSAGE,),
        )

        check_context(
            second_database,
            second_hit,
            required=(
                f"#{second_hit}",
                second_hit_title,
                second_hit_content,
                second_sibling_title,
                second_sibling_content,
                "【当前命中项】",
                f"详情：memory-hub show {second_hit}",
            ),
            forbidden=(
                "松针命中标题",
                "同一来源的未命中正文应随上下文展开。",
                "同源背景标题",
                "OTHER_SOURCE_ONLY",
            ),
        )

        first_context = check_context_json(
            first_database,
            first_hit,
            expected_ids={first_hit, first_sibling},
            source_value=SHARED_SOURCE,
        )
        first_context_text = json.dumps(first_context, ensure_ascii=False)
        assert first_hit_content in first_context_text
        assert first_sibling_content in first_context_text
        assert "OTHER_SOURCE_ONLY" not in first_context_text
        assert second_hit_content not in first_context_text
        assert second_sibling_content not in first_context_text
        assert second_sibling_title not in first_context_text

        second_context = check_context_json(
            second_database,
            second_hit,
            expected_ids={second_hit, second_sibling},
            source_value=SHARED_SOURCE,
        )
        second_context_text = json.dumps(second_context, ensure_ascii=False)
        assert second_hit_content in second_context_text
        assert second_sibling_content in second_context_text
        assert first_hit_content not in second_context_text
        assert first_sibling_content not in second_context_text
        assert first_sibling_title not in second_context_text

        check_context_json(
            first_database,
            no_source,
            expected_ids={no_source},
            source_value=None,
        )

        check_show(
            first_database,
            first_hit,
            title=first_hit_title,
            content=first_hit_content,
        )
        check_show(
            second_database,
            second_hit,
            title=second_hit_title,
            content=second_hit_content,
        )

        with running_server(first_database) as first_base_url:
            first_http_search, first_http_context = check_http_search_context(
                first_database,
                first_base_url,
                "松针命中词",
                first_hit,
            )
            first_http_text = json.dumps(first_http_context, ensure_ascii=False)
            assert first_http_context["source_value"] == SHARED_SOURCE
            assert {
                int(record["id"]) for record in first_http_context["records"]
            } == {first_hit, first_sibling}
            assert first_hit_content in first_http_text
            assert first_sibling_content in first_http_text
            assert "OTHER_SOURCE_ONLY" not in first_http_text
            assert second_hit_content not in first_http_text
            assert second_sibling_content not in first_http_text
            assert second_sibling_title not in first_http_text
            first_http_search_text = json.dumps(first_http_search, ensure_ascii=False)
            assert first_hit_content in first_http_search_text
            assert second_hit_content not in first_http_search_text

            no_source_http_context = check_http_context(
                first_database,
                first_base_url,
                no_source,
            )
            assert no_source_http_context["message"] == NO_SOURCE_MESSAGE
            assert [
                int(record["id"]) for record in no_source_http_context["records"]
            ] == [no_source]
            with urlopen(
                f"{first_base_url}/api/search?q={quote('无来源搜索标记')}", timeout=5
            ) as response:
                no_source_search = json.load(response)
            no_source_result = next(
                item
                for item in no_source_search["results"]
                if int(item["id"]) == no_source
            )
            assert "source_context_action" not in no_source_result

        with running_server(second_database) as second_base_url:
            second_http_search, second_http_context = check_http_search_context(
                second_database,
                second_base_url,
                "海星隔离词",
                second_hit,
            )
            second_http_text = json.dumps(second_http_context, ensure_ascii=False)
            assert second_http_context["source_value"] == SHARED_SOURCE
            assert {
                int(record["id"]) for record in second_http_context["records"]
            } == {second_hit, second_sibling}
            assert second_hit_content in second_http_text
            assert second_sibling_content in second_http_text
            assert first_hit_content not in second_http_text
            assert first_sibling_content not in second_http_text
            assert first_sibling_title not in second_http_text
            second_http_search_text = json.dumps(second_http_search, ensure_ascii=False)
            assert second_hit_content in second_http_search_text
            assert first_hit_content not in second_http_search_text

    print("同源上下文冒烟检查通过")


if __name__ == "__main__":
    main()
