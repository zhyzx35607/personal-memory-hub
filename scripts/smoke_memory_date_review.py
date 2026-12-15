#!/usr/bin/env python3
"""Exercise date review, timeline filtering, and persistence through a real server."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from memory_hub.store import MemoryStore  # noqa: E402

ON_THIS_DAY_FIELDS = {"date", "mode", "count", "groups"}
TIMELINE_FIELDS = {"query", "basis", "count", "groups"}


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is None:
        server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)


def _start_server(
    database: Path,
    environment: dict[str, str],
    port: int,
    log_path: Path,
) -> subprocess.Popen[bytes]:
    command = [
        sys.executable,
        "-m",
        "memory_hub",
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--db",
        str(database),
    ]
    with log_path.open("ab") as log_file:
        server = subprocess.Popen(
            command,
            cwd=ROOT,
            env=environment,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            log = log_path.read_text(encoding="utf-8", errors="replace")
            raise RuntimeError(f"serve 命令提前退出，日志内容如下\n{log}")
        try:
            with urlopen(base_url + "/", timeout=1) as response:
                if response.status == 200:
                    return server
        except (OSError, URLError):
            time.sleep(0.1)

    _stop_server(server)
    log = log_path.read_text(encoding="utf-8", errors="replace")
    raise RuntimeError(f"等待 serve 页面启动超时，日志内容如下\n{log}")


def _request_json(url: str) -> dict[str, object]:
    with urlopen(url, timeout=5) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise AssertionError(f"期望 JSON 对象，收到 {result!r}")
    return result


def _assert_fields(
    response: dict[str, object], expected: set[str], context: str
) -> None:
    actual = set(response)
    if actual != expected:
        raise AssertionError(f"{context}响应字段变化：{actual!r} != {expected!r}")


def _records(response: dict[str, object]) -> list[dict[str, object]]:
    groups = response.get("groups")
    if not isinstance(groups, list):
        raise AssertionError(f"groups 不是数组：{groups!r}")
    records: list[dict[str, object]] = []
    for group in groups:
        if not isinstance(group, dict):
            raise AssertionError(f"分组不是 JSON 对象：{group!r}")
        items = group.get("items", group.get("results"))
        if not isinstance(items, list):
            raise AssertionError(f"分组记录不是数组：{items!r}")
        for item in items:
            if not isinstance(item, dict):
                raise AssertionError(f"记录不是 JSON 对象：{item!r}")
            records.append(item)
    return records


def _run_timeline_cli(
    database: Path,
    environment: dict[str, str],
    after: str,
    before: str,
    tag: str,
) -> dict[str, object]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "timeline",
            "--after",
            after,
            "--before",
            before,
            "--tag",
            tag,
            "--format",
            "json",
        ],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"timeline CLI 退出码为 {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise AssertionError(f"timeline CLI 未返回 JSON 对象：{payload!r}")
    return payload


def _add(
    store: MemoryStore,
    *,
    title: str,
    created_at: str,
    tag: str,
) -> dict[str, object]:
    return store.add(
        f"Smoke fixture content for {title}.",
        title=title,
        tags=[tag],
        created_at=created_at,
    )


def _date_query(
    *,
    selected_date: str,
    mode: str = "day",
    tag: str | None = None,
    timezone_name: str | None = None,
) -> str:
    parameters: list[tuple[str, str]] = [("date", selected_date), ("mode", mode)]
    if tag:
        parameters.append(("tag", tag))
    if timezone_name:
        parameters.append(("timezone", timezone_name))
    return urlencode(parameters)


def main() -> int:
    today = datetime.now(timezone.utc).date().isoformat()
    today_tag = "smoke-date-today"
    week_tag = "smoke-date-week"
    range_tag = "smoke-date-range"
    timezone_tag = "smoke-date-timezone"

    with TemporaryDirectory(prefix="memory-hub-date-review-") as temporary:
        root = Path(temporary)
        database = root / "memories.sqlite3"
        server_log = root / "server.log"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
        )
        environment["PYTHONUTF8"] = "1"
        environment["TZ"] = "UTC"

        store = MemoryStore(database)
        today_record = _add(
            store,
            title="Today date review fixture",
            created_at=f"{today}T09:15:00+00:00",
            tag=today_tag,
        )
        week_records = [
            _add(
                store,
                title="Annual week start",
                created_at="2019-12-29T09:00:00+00:00",
                tag=week_tag,
            ),
            _add(
                store,
                title="Annual week end",
                created_at="2020-01-04T09:00:00+00:00",
                tag=week_tag,
            ),
        ]
        _add(
            store,
            title="Annual week outside after",
            created_at="2020-01-05T09:00:00+00:00",
            tag=week_tag,
        )
        _add(
            store,
            title="Annual week outside before",
            created_at="2019-12-28T09:00:00+00:00",
            tag=week_tag,
        )
        range_records = [
            _add(
                store,
                title="Explicit range first day",
                created_at="2024-03-01T09:00:00+00:00",
                tag=range_tag,
            ),
            _add(
                store,
                title="Explicit range middle day",
                created_at="2024-03-03T09:00:00+00:00",
                tag=range_tag,
            ),
            _add(
                store,
                title="Explicit range last day",
                created_at="2024-03-05T09:00:00+00:00",
                tag=range_tag,
            ),
        ]
        _add(
            store,
            title="Explicit range outside before",
            created_at="2024-02-29T09:00:00+00:00",
            tag=range_tag,
        )
        _add(
            store,
            title="Explicit range outside after",
            created_at="2024-03-06T09:00:00+00:00",
            tag=range_tag,
        )
        timezone_record = _add(
            store,
            title="Timezone boundary fixture",
            created_at="2020-06-11T12:30:00+00:00",
            tag=timezone_tag,
        )
        store.close()

        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(database, environment, port, server_log)
        try:
            today_url = base_url + "/api/on-this-day?" + urlencode(
                [("mode", "day"), ("tag", today_tag), ("timezone", "UTC")]
            )
            today_review = _request_json(today_url)
            _assert_fields(today_review, ON_THIS_DAY_FIELDS, "今日回顾")
            if (today_review["date"], today_review["mode"], today_review["count"]) != (
                today,
                "day",
                1,
            ):
                raise AssertionError(f"今日回顾数据不匹配：{today_review!r}")
            today_items = _records(today_review)
            if [item.get("id") for item in today_items] != [today_record["id"]]:
                raise AssertionError(f"今日回顾记录不匹配：{today_items!r}")
            if today_items[0].get("content") != today_record["content"]:
                raise AssertionError("今日回顾没有返回完整正文")

            week_url = base_url + "/api/on-this-day?" + _date_query(
                selected_date="2020-01-01",
                mode="week",
                tag=week_tag,
                timezone_name="UTC",
            )
            week_review = _request_json(week_url)
            _assert_fields(week_review, ON_THIS_DAY_FIELDS, "跨年七日回顾")
            week_items = _records(week_review)
            expected_week_ids = {int(record["id"]) for record in week_records}
            if week_review["count"] != 2 or {
                int(item["id"]) for item in week_items
            } != expected_week_ids:
                raise AssertionError(f"跨年七日回顾包含错误记录：{week_review!r}")
            if {str(item["effective_date"]) for item in week_items} != {
                "2019-12-29",
                "2020-01-04",
            }:
                raise AssertionError(f"跨年七日回顾日期不匹配：{week_items!r}")

            explicit_query = urlencode(
                [
                    ("tag", range_tag),
                    ("after", "2024-03-01"),
                    ("before", "2024-03-05"),
                    ("basis", "capture"),
                ]
            )
            timeline = _request_json(base_url + "/api/timeline?" + explicit_query)
            _assert_fields(timeline, TIMELINE_FIELDS, "指定日期范围时间线")
            timeline_items = _records(timeline)
            expected_range_ids = {int(record["id"]) for record in range_records}
            if timeline["basis"] != "capture" or timeline["count"] != 3:
                raise AssertionError(f"指定日期范围时间线计数或依据错误：{timeline!r}")
            if {int(item["id"]) for item in timeline_items} != expected_range_ids:
                raise AssertionError(f"指定日期范围时间线编号不匹配：{timeline!r}")
            if {str(item["effective_date"]) for item in timeline_items} != {
                "2024-03-01",
                "2024-03-03",
                "2024-03-05",
            }:
                raise AssertionError(f"指定日期范围时间线日期不匹配：{timeline!r}")

            cli_timeline = _run_timeline_cli(
                database,
                environment,
                after="2024-03-01",
                before="2024-03-05",
                tag=range_tag,
            )
            _assert_fields(cli_timeline, TIMELINE_FIELDS, "timeline CLI")
            if cli_timeline != timeline:
                raise AssertionError(
                    f"CLI 和 REST 时间线结果不同：{cli_timeline!r} != {timeline!r}"
                )

            timezone_utc = _request_json(
                base_url
                + "/api/on-this-day?"
                + _date_query(
                    selected_date="2020-06-11",
                    tag=timezone_tag,
                    timezone_name="UTC",
                )
            )
            timezone_local = _request_json(
                base_url
                + "/api/on-this-day?"
                + _date_query(
                    selected_date="2020-06-12",
                    tag=timezone_tag,
                    timezone_name="Pacific/Kiritimati",
                )
            )
            timezone_utc_wrong_day = _request_json(
                base_url
                + "/api/on-this-day?"
                + _date_query(
                    selected_date="2020-06-12",
                    tag=timezone_tag,
                    timezone_name="UTC",
                )
            )
            timezone_local_wrong_day = _request_json(
                base_url
                + "/api/on-this-day?"
                + _date_query(
                    selected_date="2020-06-11",
                    tag=timezone_tag,
                    timezone_name="Pacific/Kiritimati",
                )
            )
            for label, result in (
                ("UTC 时区边界", timezone_utc),
                ("基里巴斯时区边界", timezone_local),
                ("UTC 错误日期", timezone_utc_wrong_day),
                ("基里巴斯错误日期", timezone_local_wrong_day),
            ):
                _assert_fields(result, ON_THIS_DAY_FIELDS, label)
            if timezone_utc["count"] != 1 or timezone_local["count"] != 1:
                raise AssertionError("时区边界记录未匹配到对应本地日期")
            if timezone_utc_wrong_day["count"] != 0 or timezone_local_wrong_day["count"] != 0:
                raise AssertionError("时区边界记录出现在错误的本地日期")
            if _records(timezone_utc)[0].get("id") != timezone_record["id"]:
                raise AssertionError("UTC 日期未返回预期时区边界记录")
            if _records(timezone_local)[0].get("id") != timezone_record["id"]:
                raise AssertionError("基里巴斯日期未返回预期时区边界记录")

            empty_review = _request_json(
                base_url
                + "/api/on-this-day?"
                + _date_query(
                    selected_date="1984-11-07",
                    tag=today_tag,
                    timezone_name="UTC",
                )
            )
            _assert_fields(empty_review, ON_THIS_DAY_FIELDS, "空日期回顾")
            if empty_review["count"] != 0 or empty_review["groups"] != []:
                raise AssertionError(f"空日期回顾响应不为空：{empty_review!r}")

            empty_timeline = _request_json(
                base_url
                + "/api/timeline?"
                + urlencode(
                    [
                        ("after", "1984-11-01"),
                        ("before", "1984-11-30"),
                        ("basis", "capture"),
                    ]
                )
            )
            _assert_fields(empty_timeline, TIMELINE_FIELDS, "空日期范围时间线")
            if empty_timeline["count"] != 0 or empty_timeline["groups"] != []:
                raise AssertionError(f"空日期范围时间线响应不为空：{empty_timeline!r}")

            detail_before_restart = _request_json(
                base_url + f"/api/records/{range_records[1]['id']}"
            )
            required_detail_fields = {
                "id",
                "title",
                "content",
                "tags",
                "created_at",
                "updated_at",
            }
            if not required_detail_fields <= set(detail_before_restart):
                raise AssertionError(
                    f"记录详情缺少稳定字段：{detail_before_restart!r}"
                )
            expected_detail_content = (
                f"Smoke fixture content for {range_records[1]['title']}."
            )
            if detail_before_restart["content"] != expected_detail_content:
                raise AssertionError("按编号打开的 API 详情没有返回完整正文")
            if detail_before_restart["created_at"] != range_records[1]["created_at"]:
                raise AssertionError("记录读取前 created_at 已变化")

            cli_detail = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "memory_hub",
                    "--db",
                    str(database),
                    "show",
                    str(range_records[1]["id"]),
                ],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
                check=False,
            )
            if cli_detail.returncode != 0:
                raise RuntimeError(
                    f"按编号打开的 CLI 详情退出码为 {cli_detail.returncode}\n"
                    f"stdout:\n{cli_detail.stdout}\nstderr:\n{cli_detail.stderr}"
                )
            if expected_detail_content not in cli_detail.stdout:
                raise AssertionError("按编号打开的 CLI 详情没有返回完整正文")

            snapshots = {
                "today": today_review,
                "week": week_review,
                "timeline": timeline,
                "empty_review": empty_review,
                "empty_timeline": empty_timeline,
                "timezone_utc": timezone_utc,
                "timezone_local": timezone_local,
            }
        finally:
            _stop_server(server)

        restarted_server = _start_server(database, environment, port, server_log)
        try:
            restarted_today_url = base_url + "/api/on-this-day?" + _date_query(
                selected_date=today,
                tag=today_tag,
                timezone_name="UTC",
            )
            restarted_snapshots = {
                "today": _request_json(restarted_today_url),
                "week": _request_json(week_url),
                "timeline": _request_json(base_url + "/api/timeline?" + explicit_query),
                "empty_review": _request_json(
                    base_url
                    + "/api/on-this-day?"
                    + _date_query(
                        selected_date="1984-11-07",
                        tag=today_tag,
                        timezone_name="UTC",
                    )
                ),
                "empty_timeline": _request_json(
                    base_url
                    + "/api/timeline?"
                    + urlencode(
                        [
                            ("after", "1984-11-01"),
                            ("before", "1984-11-30"),
                            ("basis", "capture"),
                        ]
                    )
                ),
                "timezone_utc": _request_json(
                    base_url
                    + "/api/on-this-day?"
                    + _date_query(
                        selected_date="2020-06-11",
                        tag=timezone_tag,
                        timezone_name="UTC",
                    )
                ),
                "timezone_local": _request_json(
                    base_url
                    + "/api/on-this-day?"
                    + _date_query(
                        selected_date="2020-06-12",
                        tag=timezone_tag,
                        timezone_name="Pacific/Kiritimati",
                    )
                ),
            }
            for name, initial_response in snapshots.items():
                _assert_fields(
                    restarted_snapshots[name],
                    set(initial_response),
                    f"重启后的{name}",
                )
                if restarted_snapshots[name] != initial_response:
                    raise AssertionError(
                        f"服务重启前后{name}响应不同："
                        f"{initial_response!r} != {restarted_snapshots[name]!r}"
                    )

            detail_after_restart = _request_json(
                base_url + f"/api/records/{range_records[1]['id']}"
            )
            if detail_after_restart != detail_before_restart:
                raise AssertionError("服务重启前后记录详情字段或值发生变化")
            if (
                detail_after_restart["created_at"] != range_records[1]["created_at"]
                or detail_after_restart["updated_at"] != detail_before_restart["updated_at"]
            ):
                raise AssertionError("服务重启前后记录时间戳发生变化")

            restarted_cli_timeline = _run_timeline_cli(
                database,
                environment,
                after="2024-03-01",
                before="2024-03-05",
                tag=range_tag,
            )
            if restarted_cli_timeline != cli_timeline:
                raise AssertionError("服务重启前后 timeline CLI 响应发生变化")
        finally:
            _stop_server(restarted_server)

    print(
        "Memory date review smoke check passed: today, cross-year seven-day window, "
        "explicit date range, timezone boundary, empty results, CLI/API parity, "
        "stable response fields, timestamps, and restart persistence."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
