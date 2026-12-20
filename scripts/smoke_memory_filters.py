"""Smoke-check combined memory search filters through the CLI and HTTP API."""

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
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

QUERY = "smokefiltercedarproof"
TAG = "smoke-memory-filter"
SOURCE = "filter-alpha"
AFTER = "2025-05-10"
BEFORE = "2025-05-12"
EMPTY_TAG = "smoke-memory-filter-absent"
EMPTY_MESSAGE = "没有找到符合所选标签及其他搜索条件的记忆。"


def run_cli(
    database: Path, *arguments: str, expected_returncode: int = 0
) -> subprocess.CompletedProcess[str]:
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
        timeout=30,
    )
    if result.returncode != expected_returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}): expected exit "
            f"{expected_returncode}, got {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def logical_snapshot(database: Path) -> dict[str, tuple[tuple[object, ...], ...]]:
    with sqlite3.connect(database) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE '%_fts%' ORDER BY name"
        ).fetchall()
        snapshot: dict[str, tuple[tuple[object, ...], ...]] = {}
        for (name,) in tables:
            quoted_name = '"' + str(name).replace('"', '""') + '"'
            rows = connection.execute(f"SELECT * FROM {quoted_name}").fetchall()
            snapshot[str(name)] = tuple(sorted((tuple(row) for row in rows), key=repr))
        return snapshot


def get_json(url: str) -> tuple[int, dict[str, object]]:
    try:
        with urlopen(url, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


def result_ids(results: object) -> list[int]:
    assert isinstance(results, list), results
    return [int(result["id"]) for result in results]


def timeline_records(timeline: object) -> list[dict[str, object]]:
    assert isinstance(timeline, dict), timeline
    groups = timeline.get("groups")
    assert isinstance(groups, list), timeline
    records: list[dict[str, object]] = []
    for group in groups:
        assert isinstance(group, dict), group
        results = group.get("results")
        assert isinstance(results, list), group
        records.extend(results)
    return records


def run_smoke() -> None:
    from memory_hub.store import MemoryStore
    from memory_hub.web import create_handler

    fixtures = (
        {
            "title": "筛选下界记录",
            "created_at": "2025-05-10T00:00:00+00:00",
            "source_url": "https://example.test/filter-alpha/lower",
            "tag": TAG,
            "content": f"下界命中 {QUERY}。",
        },
        {
            "title": "筛选最新记录",
            "created_at": "2025-05-12T23:59:59+00:00",
            "source_url": "https://example.test/filter-alpha/newest",
            "tag": TAG,
            "content": f"最新命中 {QUERY}。",
        },
        {
            "title": "筛选中间记录",
            "created_at": "2025-05-11T12:00:00+00:00",
            "source_url": "https://example.test/filter-alpha/middle",
            "tag": TAG,
            "content": f"中间命中 {QUERY}。",
        },
        {
            "title": "筛选范围之前",
            "created_at": "2025-05-09T23:59:59+00:00",
            "source_url": "https://example.test/filter-alpha/before",
            "tag": TAG,
            "content": f"过早命中 {QUERY}。",
        },
        {
            "title": "筛选范围之后",
            "created_at": "2025-05-13T00:00:00+00:00",
            "source_url": "https://example.test/filter-alpha/after",
            "tag": TAG,
            "content": f"过晚命中 {QUERY}。",
        },
        {
            "title": "其他来源记录",
            "created_at": "2025-05-11T13:00:00+00:00",
            "source_url": "https://example.test/filter-beta/other-source",
            "tag": TAG,
            "content": f"来源不匹配 {QUERY}。",
        },
        {
            "title": "其他标签记录",
            "created_at": "2025-05-11T14:00:00+00:00",
            "source_url": "https://example.test/filter-alpha/other-tag",
            "tag": "smoke-memory-filter-other",
            "content": f"标签不匹配 {QUERY}。",
        },
        {
            "title": "关键词不匹配记录",
            "created_at": "2025-05-11T15:00:00+00:00",
            "source_url": "https://example.test/filter-alpha/no-query",
            "tag": TAG,
            "content": "来源、标签和日期匹配，但没有检索词。",
        },
    )

    with TemporaryDirectory(prefix="memory-hub-filter-search-") as directory:
        database = Path(directory) / "memories.sqlite3"
        store = MemoryStore(database)
        try:
            fixture_ids: dict[str, int] = {}
            for fixture in fixtures:
                record = store.add(
                    str(fixture["content"]),
                    tags=[str(fixture["tag"])],
                    title=str(fixture["title"]),
                    source_url=str(fixture["source_url"]),
                    created_at=str(fixture["created_at"]),
                )
                fixture_ids[str(fixture["title"])] = int(record["id"])

            middle_original_id = fixture_ids["筛选中间记录"]
            middle_correction = store.create_correction(
                middle_original_id, f"中间更正命中 {QUERY}。"
            )
            assert middle_correction is not None
            middle_correction_id = int(middle_correction["id"])
            with sqlite3.connect(database) as connection:
                connection.execute(
                    "UPDATE notes SET created_at = ? WHERE id = ?",
                    ("2025-05-11T12:00:00+00:00", middle_correction_id),
                )

            history_record = store.add(
                "筛选过程中应保持不变的历史记录。",
                title="历史记录快照",
                created_at="2025-05-11T09:00:00+00:00",
            )
            history_update = store.create_correction(
                history_record["id"], "筛选过程中应保持不变的更正版本。"
            )
            assert history_update is not None
            history_before = store.version_history(history_record["id"])
            handler = create_handler(store)
            before_snapshot = logical_snapshot(database)

            filtered_arguments = (
                "search",
                QUERY,
                "--tag",
                TAG,
                "--source",
                SOURCE,
                "--after",
                AFTER,
                "--before",
                BEFORE,
            )
            cli_results = json.loads(
                run_cli(database, *filtered_arguments, "--json").stdout
            )
            expected_ids = [
                fixture_ids["筛选最新记录"],
                middle_correction_id,
                fixture_ids["筛选下界记录"],
            ]
            assert result_ids(cli_results) == expected_ids, cli_results

            timeline_arguments = (
                "search",
                QUERY,
                "--timeline",
                "--tag",
                TAG,
                "--source",
                SOURCE,
                "--after",
                AFTER,
                "--before",
                BEFORE,
            )
            cli_timeline = json.loads(
                run_cli(database, *timeline_arguments, "--json").stdout
            )
            cli_timeline_records = timeline_records(cli_timeline)
            assert result_ids(cli_timeline_records) == expected_ids, cli_timeline
            assert [group["date"] for group in cli_timeline["groups"]] == [
                "2025-05-12",
                "2025-05-11",
                "2025-05-10",
            ], cli_timeline
            corrected_cli_record = next(
                record
                for record in cli_timeline_records
                if record["id"] == middle_correction_id
            )
            assert QUERY in str(corrected_cli_record["content"]), corrected_cli_record
            assert corrected_cli_record["source_url"] == (
                "https://example.test/filter-alpha/middle"
            ), corrected_cli_record
            assert corrected_cli_record["updated_at"], corrected_cli_record
            assert corrected_cli_record["supersedes_id"] == middle_original_id, (
                corrected_cli_record
            )
            cli_timeline_text = run_cli(database, *timeline_arguments)
            assert (
                f"版本历史：memory-hub history {middle_correction_id}"
                in cli_timeline_text.stdout
            ), cli_timeline_text.stdout

            empty_cli_timeline = json.loads(
                run_cli(
                    database,
                    "search",
                    QUERY,
                    "--timeline",
                    "--tag",
                    EMPTY_TAG,
                    "--source",
                    SOURCE,
                    "--after",
                    AFTER,
                    "--before",
                    BEFORE,
                    "--json",
                ).stdout
            )
            assert empty_cli_timeline.get("count") == 0, empty_cli_timeline
            assert empty_cli_timeline.get("groups") == [], empty_cli_timeline

            empty_cli = run_cli(
                database,
                "search",
                QUERY,
                "--tag",
                EMPTY_TAG,
                "--source",
                SOURCE,
                "--after",
                AFTER,
                "--before",
                BEFORE,
            )
            assert EMPTY_MESSAGE in empty_cli.stdout, empty_cli.stdout

            invalid_cli_date = run_cli(
                database,
                "search",
                QUERY,
                "--after",
                "2025-02-30",
                expected_returncode=2,
            )
            assert "日期必须采用 YYYY-MM-DD 格式" in invalid_cli_date.stderr, (
                invalid_cli_date.stderr
            )
            invalid_cli_timeline_date = run_cli(
                database,
                "search",
                QUERY,
                "--timeline",
                "--after",
                "2025-02-30",
                expected_returncode=2,
            )
            assert "日期必须采用 YYYY-MM-DD 格式" in invalid_cli_timeline_date.stderr, (
                invalid_cli_timeline_date.stderr
            )

            server = HTTPServer(("127.0.0.1", 0), handler)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base_url = f"http://127.0.0.1:{server.server_port}/api/search?"
                parameters = urlencode(
                    {
                        "q": QUERY,
                        "tag": TAG,
                        "source": SOURCE,
                        "after": AFTER,
                        "before": BEFORE,
                    }
                )
                status, search = get_json(base_url + parameters)
                assert status == 200, search
                assert search.get("query") == QUERY, search
                assert result_ids(search.get("results")) == expected_ids, search

                search_timeline_parameters = urlencode(
                    {
                        "q": QUERY,
                        "tag": TAG,
                        "source": SOURCE,
                        "after": AFTER,
                        "before": BEFORE,
                        "timeline": "1",
                    }
                )
                status, search_timeline = get_json(
                    base_url + search_timeline_parameters
                )
                assert status == 200, search_timeline
                assert result_ids(timeline_records(search_timeline)) == expected_ids, (
                    search_timeline
                )

                timeline_url = (
                    f"http://127.0.0.1:{server.server_port}/api/timeline?"
                )
                status, timeline = get_json(timeline_url + parameters)
                assert status == 200, timeline
                api_timeline_records = timeline_records(timeline)
                assert result_ids(api_timeline_records) == expected_ids, timeline
                assert [group["date"] for group in timeline["groups"]] == [
                    "2025-05-12",
                    "2025-05-11",
                    "2025-05-10",
                ], timeline
                corrected_api_record = next(
                    record
                    for record in api_timeline_records
                    if record["id"] == middle_correction_id
                )
                assert QUERY in str(corrected_api_record["content"]), corrected_api_record
                assert corrected_api_record["source_url"] == (
                    "https://example.test/filter-alpha/middle"
                ), corrected_api_record
                assert corrected_api_record["updated_at"], corrected_api_record
                assert corrected_api_record["supersedes_id"] == middle_original_id, (
                    corrected_api_record
                )
                assert corrected_api_record.get("source_action"), corrected_api_record

                empty_timeline_parameters = urlencode(
                    {
                        "q": QUERY,
                        "tag": EMPTY_TAG,
                        "source": SOURCE,
                        "after": AFTER,
                        "before": BEFORE,
                    }
                )
                status, empty_timeline = get_json(
                    timeline_url + empty_timeline_parameters
                )
                assert status == 200, empty_timeline
                assert empty_timeline.get("count") == 0, empty_timeline
                assert empty_timeline.get("groups") == [], empty_timeline
                assert empty_timeline.get("message") == EMPTY_MESSAGE, empty_timeline

                empty_parameters = urlencode(
                    {
                        "q": QUERY,
                        "tag": EMPTY_TAG,
                        "source": SOURCE,
                        "after": AFTER,
                        "before": BEFORE,
                    }
                )
                status, empty_search = get_json(base_url + empty_parameters)
                assert status == 200, empty_search
                assert empty_search.get("results") == [], empty_search
                assert empty_search.get("message") == EMPTY_MESSAGE, empty_search

                invalid_parameters = urlencode(
                    {"q": QUERY, "after": "2025-02-30"}
                )
                status, invalid_search = get_json(base_url + invalid_parameters)
                assert status == 400, invalid_search
                assert "日期格式须为 YYYY-MM-DD" in str(
                    invalid_search.get("error", "")
                ), invalid_search

                invalid_timeline_parameters = urlencode(
                    {"q": QUERY, "after": "2025-02-30"}
                )
                status, invalid_timeline = get_json(
                    timeline_url + invalid_timeline_parameters
                )
                assert status == 400, invalid_timeline
                assert "日期格式须为 YYYY-MM-DD" in str(
                    invalid_timeline.get("error", "")
                ), invalid_timeline

                assert store.version_history(history_record["id"]) == history_before
                after_snapshot = logical_snapshot(database)
                assert after_snapshot == before_snapshot, {
                    "before": before_snapshot,
                    "after": after_snapshot,
                }
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                assert not thread.is_alive(), "search API server thread did not stop"
        finally:
            store.close()

    assert not Path(directory).exists(), "temporary database directory was not removed"


if __name__ == "__main__":
    run_smoke()
    print("记忆筛选冒烟验证通过。")
