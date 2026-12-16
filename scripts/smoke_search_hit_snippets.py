"""Exercise search-hit snippets through the real Memory Hub CLI and HTTP API."""

from __future__ import annotations

import argparse
import json
import os
import re
import selectors
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
QUERY = "晨星片段检索词"
AFTER = "2026-01-01"
BEFORE = "2026-12-31"
SHARED_TAG = "smoke-hit-shared"
TARGET_TAG = "smoke-hit-target"
PEER_TAG = "smoke-hit-peer"
OLD_TAG = "smoke-hit-old"


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    executable_path = os.pathsep.join(
        part for part in (str(Path(sys.executable).parent), environment.get("PATH", "")) if part
    )
    cli = shutil.which("memory-hub", path=executable_path)
    if cli is None:
        raise RuntimeError("Install the project first so the memory-hub CLI is available")
    result = subprocess.run(
        [cli, "--db", str(database), *arguments],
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
    *,
    title: str,
    content: str,
    tags: tuple[str, ...],
    created_at: str,
    source_url: str,
) -> int:
    arguments = ["add", content, "--title", title, "--created-at", created_at]
    for tag in tags:
        arguments.extend(("--tag", tag))
    arguments.extend(("--source-url", source_url, "--json"))
    record = json.loads(run_cli(database, *arguments).stdout)
    return int(record["id"])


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


def search_options(
    *,
    tags: tuple[str, ...] = (),
    after: str | None = None,
    before: str | None = None,
) -> list[str]:
    options: list[str] = []
    for tag in tags:
        options.extend(("--tag", tag))
    if after:
        options.extend(("--after", after))
    if before:
        options.extend(("--before", before))
    return options


def checked_cli_search(
    database: Path,
    *,
    tags: tuple[str, ...] = (),
    after: str | None = None,
    before: str | None = None,
) -> list[dict[str, object]]:
    before_snapshot = record_snapshot(database)
    output = run_cli(
        database,
        "search",
        QUERY,
        *search_options(tags=tags, after=after, before=before),
        "--json",
    ).stdout
    assert record_snapshot(database) == before_snapshot, "CLI search changed database records"
    records = json.loads(output)
    assert isinstance(records, list), f"CLI search returned an invalid response: {records!r}"
    return records


def validate_snippets(
    results: list[dict[str, object]],
    *,
    expected_ids: set[int],
    content_by_id: dict[int, str],
    marker_by_id: dict[int, str],
) -> None:
    result_ids = {int(result["id"]) for result in results}
    assert result_ids == expected_ids, f"unexpected search result IDs: {result_ids!r}"

    for result in results:
        memory_id = int(result["id"])
        content = content_by_id[memory_id]
        assert result.get("content") == content, (
            f"search result #{memory_id} changed the existing content field"
        )
        snippet = result.get("snippet")
        assert isinstance(snippet, str) and snippet, (
            f"search result #{memory_id} has no snippet: {result!r}"
        )
        assert QUERY in snippet, f"snippet for #{memory_id} omitted the hit: {snippet!r}"
        assert snippet != content, f"search result #{memory_id} returned the full body as snippet"

        excerpt = snippet
        if excerpt.startswith("…"):
            excerpt = excerpt[1:]
        if excerpt.endswith("…"):
            excerpt = excerpt[:-1]
        assert excerpt in content, (
            f"snippet for #{memory_id} is not an excerpt of that record's body: {snippet!r}"
        )

        for other_id, marker in marker_by_id.items():
            if other_id != memory_id:
                assert marker not in snippet, (
                    f"snippet for #{memory_id} leaked text from record #{other_id}"
                )


def checked_http_search(
    database: Path,
    base_url: str,
    *,
    tags: tuple[str, ...] = (),
    after: str | None = None,
    before: str | None = None,
) -> list[dict[str, object]]:
    parameters: list[tuple[str, str]] = [("q", QUERY)]
    parameters.extend(("tag", tag) for tag in tags)
    if after:
        parameters.append(("after", after))
    if before:
        parameters.append(("before", before))
    before_snapshot = record_snapshot(database)
    with urlopen(f"{base_url}/api/search?{urlencode(parameters)}", timeout=5) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == "application/json"
        search = json.load(response)
    assert record_snapshot(database) == before_snapshot, "HTTP search changed database records"
    assert search.get("query") == QUERY, f"HTTP search echoed the wrong query: {search!r}"
    results = search.get("results")
    assert isinstance(results, list), f"HTTP search returned an invalid response: {search!r}"
    return results


def check_show(database: Path, memory_id: int, content: str) -> None:
    before_snapshot = record_snapshot(database)
    output = run_cli(database, "show", str(memory_id), "--json").stdout
    assert record_snapshot(database) == before_snapshot, "show changed database records"
    record = json.loads(output)
    assert int(record["id"]) == memory_id
    assert record["content"] == content, f"show changed the original body for #{memory_id}"


def check_cli_rendered_search(database: Path, memory_id: int, content: str) -> None:
    before_snapshot = record_snapshot(database)
    output = run_cli(database, "search", QUERY).stdout
    assert record_snapshot(database) == before_snapshot, "CLI search changed database records"
    assert f"#{memory_id}" in output, f"CLI omitted result #{memory_id}: {output!r}"
    assert "命中片段：" in output and QUERY in output, (
        f"CLI did not render the hit snippet: {output!r}"
    )
    assert f"查看全文：memory-hub show {memory_id}" in output
    assert content not in output, "CLI search printed the complete long body"


@contextmanager
def running_server(database: Path) -> Iterator[str]:
    """Launch the real CLI server on an ephemeral localhost port."""
    environment = os.environ.copy()
    executable_path = os.pathsep.join(
        part for part in (str(Path(sys.executable).parent), environment.get("PATH", "")) if part
    )
    cli = shutil.which("memory-hub", path=executable_path)
    if cli is None:
        raise RuntimeError("Install the project first so the memory-hub CLI is available")
    environment["PYTHONUNBUFFERED"] = "1"
    process = subprocess.Popen(
        [
            cli,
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
                "serve did not announce its listening address:\n" + "".join(startup_output)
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


def run_smoke() -> None:
    target_marker = "TARGET_SOURCE_ONLY_61"
    peer_marker = "PEER_SOURCE_ONLY_84"
    old_marker = "OLD_SOURCE_ONLY_29"
    target_prefix = "\n".join(
        f"第 {index:02d} 行：目标来源的多行背景说明，保留完整正文且不包含检索词。"
        for index in range(1, 16)
    )
    target_content = (
        f"{target_marker}\n{target_prefix}\n"
        f"最终一行尾部命中：{QUERY}。这是目标记录正文的结尾。"
    )
    peer_content = (
        f"{peer_marker} 来自另一来源的开头命中：{QUERY}。\n"
        + "\n".join(
            f"另一来源的多行正文第 {index:02d} 行，内容仅属于第二条记录。"
            for index in range(1, 16)
        )
    )
    old_content = (
        f"{old_marker} 过期记录同样包含 {QUERY}，但日期范围之外。\n"
        + "\n".join(
            f"旧记录背景行 {index:02d}，保留用于验证过期内容的隔离。"
            for index in range(1, 16)
        )
    )
    content_by_id: dict[int, str] = {}
    marker_by_id: dict[int, str] = {}

    with TemporaryDirectory(prefix="memory-hub-search-hit-snippets-") as directory:
        database = Path(directory) / "memories.sqlite3"
        target_id = add_note(
            database,
            title="目标来源尾部命中",
            content=target_content,
            tags=(SHARED_TAG, TARGET_TAG),
            created_at="2026-06-15T12:00:00+00:00",
            source_url="https://example.com/search-snippets/target",
        )
        peer_id = add_note(
            database,
            title="另一来源开头命中",
            content=peer_content,
            tags=(SHARED_TAG, PEER_TAG),
            created_at="2026-06-16T12:00:00+00:00",
            source_url="https://example.com/search-snippets/peer",
        )
        old_id = add_note(
            database,
            title="日期范围外的命中",
            content=old_content,
            tags=(OLD_TAG,),
            created_at="2025-06-15T12:00:00+00:00",
            source_url="https://example.com/search-snippets/old",
        )
        content_by_id.update(
            {target_id: target_content, peer_id: peer_content, old_id: old_content}
        )
        marker_by_id.update(
            {target_id: target_marker, peer_id: peer_marker, old_id: old_marker}
        )

        all_ids = {target_id, peer_id, old_id}
        in_range_ids = {target_id, peer_id}
        all_cli_results = checked_cli_search(database)
        validate_snippets(
            all_cli_results,
            expected_ids=all_ids,
            content_by_id=content_by_id,
            marker_by_id=marker_by_id,
        )
        target_result = next(result for result in all_cli_results if int(result["id"]) == target_id)
        target_snippet = str(target_result["snippet"])
        assert target_snippet.startswith("…"), "late body hit should include preceding context"
        assert target_snippet.endswith("这是目标记录正文的结尾。"), (
            "tail-hit snippet should retain the end of the original body"
        )

        tagged_cli_results = checked_cli_search(database, tags=(SHARED_TAG,))
        validate_snippets(
            tagged_cli_results,
            expected_ids=in_range_ids,
            content_by_id=content_by_id,
            marker_by_id=marker_by_id,
        )
        target_tag_cli_results = checked_cli_search(database, tags=(TARGET_TAG,))
        validate_snippets(
            target_tag_cli_results,
            expected_ids={target_id},
            content_by_id=content_by_id,
            marker_by_id=marker_by_id,
        )
        date_cli_results = checked_cli_search(database, after=AFTER, before=BEFORE)
        validate_snippets(
            date_cli_results,
            expected_ids=in_range_ids,
            content_by_id=content_by_id,
            marker_by_id=marker_by_id,
        )
        filtered_cli_results = checked_cli_search(
            database,
            tags=(SHARED_TAG,),
            after=AFTER,
            before=BEFORE,
        )
        validate_snippets(
            filtered_cli_results,
            expected_ids=in_range_ids,
            content_by_id=content_by_id,
            marker_by_id=marker_by_id,
        )

        with running_server(database) as base_url:
            all_http_results = checked_http_search(database, base_url)
            validate_snippets(
                all_http_results,
                expected_ids=all_ids,
                content_by_id=content_by_id,
                marker_by_id=marker_by_id,
            )
            tagged_http_results = checked_http_search(
                database, base_url, tags=(SHARED_TAG,)
            )
            validate_snippets(
                tagged_http_results,
                expected_ids=in_range_ids,
                content_by_id=content_by_id,
                marker_by_id=marker_by_id,
            )
            target_tag_http_results = checked_http_search(
                database, base_url, tags=(TARGET_TAG,)
            )
            validate_snippets(
                target_tag_http_results,
                expected_ids={target_id},
                content_by_id=content_by_id,
                marker_by_id=marker_by_id,
            )
            date_http_results = checked_http_search(
                database, base_url, after=AFTER, before=BEFORE
            )
            validate_snippets(
                date_http_results,
                expected_ids=in_range_ids,
                content_by_id=content_by_id,
                marker_by_id=marker_by_id,
            )
            filtered_http_results = checked_http_search(
                database,
                base_url,
                tags=(SHARED_TAG,),
                after=AFTER,
                before=BEFORE,
            )
            validate_snippets(
                filtered_http_results,
                expected_ids=in_range_ids,
                content_by_id=content_by_id,
                marker_by_id=marker_by_id,
            )

        check_cli_rendered_search(database, target_id, target_content)
        check_show(database, target_id, target_content)
        check_show(database, peer_id, peer_content)
        check_show(database, old_id, old_content)


def bootstrap() -> int:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("--bootstrap requires uv; install uv or run the script in the project environment")

    temporary_root = Path(os.environ.get("TMPDIR", "/tmp"))
    environment = os.environ.copy()
    environment["UV_PROJECT_ENVIRONMENT"] = str(
        temporary_root / "memory-hub-search-hit-snippets-venv"
    )
    environment["UV_CACHE_DIR"] = str(
        temporary_root / "memory-hub-search-hit-snippets-uv-cache"
    )
    sync_result = subprocess.run(
        [uv, "sync", "--locked", "--group", "dev"],
        cwd=ROOT,
        env=environment,
        check=False,
    )
    if sync_result.returncode != 0:
        return sync_result.returncode
    return subprocess.run(
        [uv, "run", "--locked", "python", str(Path(__file__))],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="install the locked development environment with uv before running",
    )
    arguments = parser.parse_args()
    if arguments.bootstrap:
        return bootstrap()

    run_smoke()
    print("Search hit snippet smoke check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
